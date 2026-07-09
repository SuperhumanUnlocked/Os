# ---
# Header_Standard: "V1.4"
# Title: "SQLiteResultStore — execution result capture (BL-103)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Stores.SQLiteResultStore"
# FilePath: "Gepetto/M2/flow/stores/sqlite_result_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   SQLite backend capturing /execute results for reload-survivable chat
#   (BL-103). Identity is the composite (client_slot, correlation_id); row
#   lifecycle is pending -> completed with TTL derived from expires_at. Owns
#   no DDL — the execution_results table is provisioned via Persistence
#   Framework migration 005_execution_results.sql against access.db.
# DocID: "c9d0e1f2a3b4567890123456789012de"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""SQLiteResultStore — SQLite backend for execution result capture (BL-103).

Schema ownership: the execution_results table is created by Persistence
Framework migration 005_execution_results.sql against access.db. This module
owns no DDL.

Semantic owner: M2 Flow — transient operational capture, not audit/governance.
Sole writer of the table.

SQLite version requirement: 3.35+ (for the RETURNING clause used in
expire_overdue). Enforced as a hard assertion at __init__ time.

Connection strategy, timestamp mechanism, and expire_overdue are mirrored from
the sqlite_pending_store.py precedent (UTC ISO-8601 via _utc_now()/_iso();
per-call connection; RETURNING). Lifecycle here is simpler: only two stored
statuses (pending, completed); 'expired' is DERIVED at read time from
expires_at and hard-deleted by expire_overdue().
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

# SQLite version requirement — RETURNING (used by expire_overdue) is available
# from SQLite 3.35 (2021-03). Python 3.11+ ships SQLite >= 3.37.
_MIN_SQLITE = (3, 35, 0)

# TTL for a captured result, pending or completed (concept D4: 1 hour).
RESULT_TTL_SECONDS = 3600

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """Single UTC-now source; now_utc on time-sensitive methods is a test seam (prod passes None)."""
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    """Render an aware datetime as UTC ISO-8601 for SQL. Mirrors the pending-store mechanism."""
    return dt.isoformat()


@dataclass(frozen=True)
class ExecutionResultRecord:
    """A read view of an execution_results row, with derived is_expired.

    is_expired is computed against a caller-supplied (or now-UTC) instant using
    the same string-comparison semantics as the SQL: a row is expired once
    expires_at < now (expires_at is the LAST valid moment).
    """

    client_slot: str
    correlation_id: str
    kind: Optional[str]
    status: str
    payload_json: Optional[str]
    created_at: str
    expires_at: str
    is_expired: bool


class SQLiteResultStore:
    """SQLite backend for execution result capture (BL-103 AP-2)."""

    def __init__(self, db_file: Path | str):
        """Initialise against an existing access.db (execution_results table
        provisioned by Persistence migration 005_execution_results.sql).

        Raises RuntimeError if runtime SQLite < 3.35 — expire_overdue needs the
        RETURNING clause.
        """
        if sqlite3.sqlite_version_info < _MIN_SQLITE:
            raise RuntimeError(
                f"SQLiteResultStore requires SQLite >= "
                f"{'.'.join(str(p) for p in _MIN_SQLITE)} because "
                f"expire_overdue uses RETURNING; runtime SQLite is "
                f"{sqlite3.sqlite_version}."
            )
        self.db_file = Path(db_file)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Per-call connection (mirrors sqlite_pending_store._connect).

        isolation_level=None puts the connection in autocommit mode; all
        methods here are single-statement, so per-statement autocommit is
        sufficient and no explicit BEGIN/COMMIT is needed. PRAGMAs are not set
        here — journal_mode=WAL is established once by Persistence bootstrap and
        persists; timeout=5.0 is the busy_timeout for multi-process WAL contention.
        """
        conn = sqlite3.connect(
            self.db_file,
            check_same_thread=False,
            timeout=5.0,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def upsert_pending(
        self,
        client_slot: str,
        correlation_id: str,
        kind: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> None:
        """Arm (or re-arm) a pending row for the composite key.

        Upsert on (client_slot, correlation_id): a fresh send re-arms
        status=pending with new created_at/expires_at and clears any prior
        payload (D5, retry-safe — never a PK collision). A completed row is
        reset back to pending by a re-send with the same key.
        """
        now = now_utc if now_utc is not None else _utc_now()
        created = _iso(now)
        expires = _iso(now + timedelta(seconds=RESULT_TTL_SECONDS))
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO execution_results "
                "(client_slot, correlation_id, kind, status, payload_json, "
                "created_at, expires_at) "
                "VALUES (?, ?, ?, 'pending', NULL, ?, ?) "
                "ON CONFLICT(client_slot, correlation_id) DO UPDATE SET "
                "kind=excluded.kind, status='pending', payload_json=NULL, "
                "created_at=excluded.created_at, expires_at=excluded.expires_at",
                (client_slot, correlation_id, kind, created, expires),
            )

    def complete(
        self,
        client_slot: str,
        correlation_id: str,
        payload_json: Optional[str],
        kind: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> None:
        """Mark the composite key completed with its payload (idempotent, LWW).

        On an existing (pending or completed) row: status=completed + payload,
        created_at preserved; kind is set when given (else the prior kind is
        kept). With NO prior row: fail-open (D8) — the pending insert may have
        failed at send, so completion still captures by inserting a completed
        row with the given kind. expires_at is REFRESHED to now + TTL either way:
        the TTL counts from result availability (matches the 1h "result expired"
        UX). payload_json is opaque to the store.
        """
        now = now_utc if now_utc is not None else _utc_now()
        created = _iso(now)
        expires = _iso(now + timedelta(seconds=RESULT_TTL_SECONDS))
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO execution_results "
                "(client_slot, correlation_id, kind, status, payload_json, "
                "created_at, expires_at) "
                "VALUES (?, ?, ?, 'completed', ?, ?, ?) "
                "ON CONFLICT(client_slot, correlation_id) DO UPDATE SET "
                "status='completed', payload_json=excluded.payload_json, "
                "kind=COALESCE(excluded.kind, execution_results.kind), "
                "expires_at=excluded.expires_at",
                (client_slot, correlation_id, kind, payload_json, created, expires),
            )

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def get(
        self,
        client_slot: str,
        correlation_id: str,
        now_utc: Optional[datetime] = None,
    ) -> Optional[ExecutionResultRecord]:
        """Composite lookup ONLY (D9 — never by correlation_id alone).

        Returns the row with a derived is_expired (expires_at < now), or None.
        Expiry is computed, not filtered: an expired-but-not-yet-purged row is
        still returned with is_expired=True so the caller can decide.
        """
        now_iso = _iso(now_utc if now_utc is not None else _utc_now())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT client_slot, correlation_id, kind, status, "
                "payload_json, created_at, expires_at "
                "FROM execution_results "
                "WHERE client_slot=? AND correlation_id=?",
                (client_slot, correlation_id),
            ).fetchone()
        if row is None:
            return None
        return ExecutionResultRecord(
            client_slot=row["client_slot"],
            correlation_id=row["correlation_id"],
            kind=row["kind"],
            status=row["status"],
            payload_json=row["payload_json"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            is_expired=row["expires_at"] < now_iso,
        )

    # ------------------------------------------------------------------
    # Maintenance
    # ------------------------------------------------------------------

    def expire_overdue(
        self,
        now_utc: Optional[datetime] = None,
    ) -> list[tuple[str, str]]:
        """Hard-delete all rows past expires_at (single atomic DELETE + RETURNING).

        Returns the list of (client_slot, correlation_id) purged. Best-effort
        maintenance: any failure is logged and swallowed — it must NEVER
        propagate to a request path (this may be invoked opportunistically).
        """
        now_iso = _iso(now_utc if now_utc is not None else _utc_now())
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    "DELETE FROM execution_results WHERE expires_at < ? "
                    "RETURNING client_slot, correlation_id",
                    (now_iso,),
                )
                return [(r["client_slot"], r["correlation_id"]) for r in cur.fetchall()]
        except Exception:
            logger.warning("execution_results expire_overdue failed", exc_info=True)
            return []
