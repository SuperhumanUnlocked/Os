# ---
# Header_Standard: "V1.4"
# Title: "SQLitePendingStore — SQLite-backed PendingStore implementation"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Stores.SQLitePendingStore"
# FilePath: "Gepetto/M2/flow/stores/sqlite_pending_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   SQLite backend for the PendingStore contract. Owns no DDL — the
#   pending_writes table is provisioned via Persistence Framework
#   migration 002_pending_writes.sql against access.db.
# DocID: "b8c9d0e1f2a3456789012345678901cd"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
SQLitePendingStore — SQLite-backed implementation of PendingStore.

Schema ownership: the pending_writes table is created by Persistence
Framework migration 002_pending_writes.sql against access.db. This
module owns no DDL.

SQLite version requirement: 3.35+ (for the RETURNING clause used in
expire_overdue). Enforced as a hard assertion at __init__ time with an
explicit error message.

Connection strategy: per-call context manager (mirrors the existing
identity/stores pattern, see sqlite_session_store.py / sqlite_session_
request_store.py). Connection-level PRAGMAs are NOT set here — the
Persistence Framework bootstrap establishes journal_mode=WAL at DB
open time, and that setting persists. The per-call timeout=5.0
corresponds to TQ-4's busy_timeout=5000ms requirement.

DRY note: _connect() duplicates patterns also found in the two identity
stores. De-duplication is deferred to BL-05W (see BL-05X concept §4).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from Gepetto.M2.flow.stores.pending_store import (
    ApprovalResult,
    DuplicateRequestError,
    PendingWriteRecord,
    PendingWriteRequest,
)

# SQLite version requirement — RETURNING (used by expire_overdue) is
# available from SQLite 3.35 (released 2021-03). Python 3.11+ ships
# with SQLite >= 3.37 in its built-in sqlite3 module.
_MIN_SQLITE = (3, 35, 0)


def _utc_now() -> datetime:
    """Single source of UTC-aware 'now' for the store.

    All timestamps produced by SQLitePendingStore flow through this
    helper. Tests inject a fixed datetime via the now_utc parameter on
    time-sensitive methods; production code passes None and the store
    uses this helper.
    """
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    """Render a datetime as UTC ISO-8601 string for SQL comparison.

    Inputs are expected to be timezone-aware. Naive datetimes are
    treated as UTC (the store does not silently convert them; callers
    that pass naive datetimes are responsible for ensuring the value
    is intended as UTC).
    """
    return dt.isoformat()


class SQLitePendingStore:
    """SQLite backend for PendingStore.

    Conforms structurally to the PendingStore Protocol defined in
    pending_store.py. Not declared via 'PendingStore' inheritance
    because Protocol-based duck typing is the contract style chosen
    in the BL-05X concept.
    """

    def __init__(self, db_file: Path | str):
        """Initialise the store against an existing access.db.

        Args:
            db_file: Path to access.db. The pending_writes table is
                expected to exist (provisioned by Persistence Framework
                migration 002_pending_writes.sql via AP-3).

        Raises:
            RuntimeError: if the runtime sqlite3 module is built
                against SQLite < 3.35 — the RETURNING clause used in
                expire_overdue would not be supported.
        """
        if sqlite3.sqlite_version_info < _MIN_SQLITE:
            raise RuntimeError(
                f"SQLitePendingStore requires SQLite >= "
                f"{'.'.join(str(p) for p in _MIN_SQLITE)} because "
                f"expire_overdue uses RETURNING; runtime SQLite is "
                f"{sqlite3.sqlite_version}."
            )
        self.db_file = Path(db_file)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Connection context manager — per-call open/close.

        Pattern mirrors the existing identity stores in shape, but with
        one intentional divergence: isolation_level=None. This puts the
        connection into SQLite-autocommit mode and yields explicit
        BEGIN/COMMIT/ROLLBACK control to the caller. The PendingStore is
        a state machine; multi-statement transitions (TQ-6 approve/reject
        two-statement pattern) require an explicit BEGIN IMMEDIATE that
        Python's default sqlite3 wrapper would interfere with.

        Conventions inside this store:
          - Single-statement methods (create, get) rely on per-statement
            SQLite autocommit and do NOT call commit() explicitly.
          - Multi-statement state transitions MUST wrap their work in
            an explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK block.

        This divergence from identity/stores/ is intentional and
        documented. BL-05W will decide whether to lift this style into
        a shared store convention or keep PendingStore as the outlier.

        PRAGMAs are not set here: journal_mode=WAL is established once
        by Persistence Framework bootstrap and persists across
        connections. timeout=5.0 enforces TQ-4's busy_timeout=5000ms
        requirement for multi-process WAL contention.
        """
        conn = sqlite3.connect(
            self.db_file,
            check_same_thread=False,
            timeout=5.0,
            isolation_level=None,  # explicit BEGIN/COMMIT control
        )
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Row mapping
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> PendingWriteRecord:
        """Map a sqlite3.Row to a PendingWriteRecord."""
        return PendingWriteRecord(
            request_id=row["request_id"],
            client_id=row["client_id"],
            action=row["action"],
            path=row["path"],
            payload_hash=row["payload_hash"],
            payload_bytes=row["payload_bytes"],
            preview=row["preview"],
            target_pre_hash=row["target_pre_hash"],
            status=row["status"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            resolved_at=row["resolved_at"],
            resolved_by=row["resolved_by"],
            result_json=row["result_json"],
        )

    # ------------------------------------------------------------------
    # PendingStore — implemented in AP-4b-1
    # ------------------------------------------------------------------

    def create(self, request: PendingWriteRequest) -> None:
        """Insert a new pending record (status='pending').

        Maps sqlite3.IntegrityError on PK collision to
        DuplicateRequestError per the PendingStore contract.
        """
        sql = (
            "INSERT INTO pending_writes ("
            "request_id, client_id, action, path, payload_hash, "
            "payload_bytes, preview, target_pre_hash, status, "
            "created_at, expires_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)"
        )
        params = (
            request.request_id,
            request.client_id,
            request.action,
            request.path,
            request.payload_hash,
            request.payload_bytes,
            request.preview,
            request.target_pre_hash,
            request.created_at,
            request.expires_at,
        )
        try:
            with self._connect() as conn:
                conn.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            raise DuplicateRequestError(
                f"pending_writes record already exists: "
                f"request_id={request.request_id!r}"
            ) from exc

    def get(self, request_id: str) -> Optional[PendingWriteRecord]:
        """Fetch a single record by request_id, or None if missing."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pending_writes WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        return self._row_to_record(row) if row is not None else None

    # ------------------------------------------------------------------
    # PendingStore — to be implemented in AP-4b-2 .. AP-4b-4
    # ------------------------------------------------------------------

    def approve(
        self,
        request_id: str,
        resolved_by: str,
        now_utc: Optional[datetime] = None,
    ) -> ApprovalResult:
        raise NotImplementedError("approve is implemented in AP-4b-2")

    def reject(
        self,
        request_id: str,
        resolved_by: str,
        reason: str,
        now_utc: Optional[datetime] = None,
    ) -> ApprovalResult:
        raise NotImplementedError("reject is implemented in AP-4b-2")

    def mark_executed(
        self,
        request_id: str,
        details: dict[str, Any],
    ) -> ApprovalResult:
        raise NotImplementedError("mark_executed is implemented in AP-4b-3")

    def mark_failed(
        self,
        request_id: str,
        error: str,
    ) -> ApprovalResult:
        raise NotImplementedError("mark_failed is implemented in AP-4b-3")

    def expire_overdue(
        self,
        now_utc: Optional[datetime] = None,
    ) -> list[str]:
        raise NotImplementedError("expire_overdue is implemented in AP-4b-4")

    def list_by_status(
        self,
        status: str,
        client_id: Optional[str] = None,
    ) -> list[PendingWriteRecord]:
        raise NotImplementedError("list_by_status is implemented in AP-4b-4")

    def list_active(
        self,
        client_id: Optional[str] = None,
    ) -> list[PendingWriteRecord]:
        raise NotImplementedError("list_active is implemented in AP-4b-4")
