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
expire_overdue and purge_terminal_older_than). Enforced at __init__ time by
delegating to the Persistence framework's single floor definition
(``Gepetto.persistence.require_sqlite_floor``) — this module no longer states
a version number of its own.

Retention (PL ruling 2026-08-24): terminal rows are hard-deleted once they
have been terminal for longer than RETENTION_DAYS. Pending rows are NEVER
age-deleted. See purge_terminal_older_than for the full policy statement.

Connection strategy: per-call context manager (mirrors the existing
identity/stores pattern, see sqlite_session_store.py / sqlite_session_
request_store.py). Connection-level PRAGMAs are NOT set here — the
Persistence Framework bootstrap establishes journal_mode=WAL at DB
open time, and that setting persists. The per-call timeout=5.0 is the
busy_timeout=5000ms requirement for multi-process WAL contention.

_connect() duplicates the identity-store pattern; de-duplication is deferred.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from Gepetto.M2.flow.stores.pending_store import (
    ApprovalResult,
    DuplicateRequestError,
    PendingFingerprint,
    PendingMove,
    PendingWriteRecord,
    PendingWriteRequest,
)
from Gepetto.persistence import require_sqlite_floor

# ---------------------------------------------------------------------------
# Retention policy — PL ruling 2026-08-24 (BL-133 AP-4.5)
# ---------------------------------------------------------------------------
# A terminal row is deleted once it has been terminal for longer than this.
# A PENDING row is never age-deleted, at any age: stale pendings are owned by
# expire_overdue, which turns them into `expired` (terminal) and starts this
# clock. `approved` is likewise never age-deleted — it is in-flight, not
# terminal, and is owned by pending_maintenance.reconcile_stale_approved.
RETENTION_DAYS = 3

# The terminal states, as the store itself defines them: list_active() reads
# "non-terminal" positively as (pending, approved), so terminal is exactly the
# complement. The ruling names "applied/rejected/expired"; `applied` is the
# ruling's word for this schema's `executed`, and `failed` is terminal by the
# same definition (a failed row is resolved and never transitions again).
TERMINAL_STATUSES = ("executed", "rejected", "expired", "failed")

# Truncation contract for result_json.
# FIELD_MAX:    per-string-field hard cap, suffix included.
# TOTAL_MAX:    serialised-result defensive backstop.
# TRUNC_SUFFIX: appended to truncated strings; itself fits inside FIELD_MAX.
FIELD_MAX = 1000
TOTAL_MAX = 2000
TRUNC_SUFFIX = "... [truncated]"

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """Single UTC-now source; now_utc on time-sensitive methods is a test seam (prod passes None)."""
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    """Render an aware datetime as UTC ISO-8601 for SQL. Naive inputs are treated as UTC; caller ensures intent."""
    return dt.isoformat()


def _truncate_field(value: str) -> str:
    """Truncate to exactly FIELD_MAX (suffix included). Caller does the >FIELD_MAX precheck."""
    cut = FIELD_MAX - len(TRUNC_SUFFIX)
    return value[:cut] + TRUNC_SUFFIX


def _serialise_details(
    details: dict[str, Any],
    *,
    audit_keys: tuple[str, ...],
) -> str:
    """Field-truncation pipeline for result_json.

    Two stages: (1) truncate each top-level string field over FIELD_MAX
    (top-level strings only — no deep walking; non-string/nested values
    pass through), set details["truncated"]=True if any was cut; (2) if the
    serialised result still exceeds TOTAL_MAX, replace with a minimal
    fallback dict preserving the audit timestamps (executed_at/failed_at).
    Each stage emits one warning. Mutates `details` in place — callers that
    must not mutate copy first.
    """
    any_truncated = False
    for key, value in list(details.items()):
        if isinstance(value, str) and len(value) > FIELD_MAX:
            details[key] = _truncate_field(value)
            any_truncated = True

    if any_truncated:
        details["truncated"] = True
        logger.warning(
            "pending_writes result_json field-truncation applied: "
            "one or more top-level string fields exceeded FIELD_MAX=%d",
            FIELD_MAX,
        )

    serialised = json.dumps(details, ensure_ascii=False)
    if len(serialised) <= TOTAL_MAX:
        return serialised

    # Total-Backstop: field-truncation didn't reach TOTAL_MAX; build a
    # minimal fallback preserving audit timestamps if present.
    fallback: dict[str, Any] = {
        "error": "result metadata exceeded max size",
        "truncated": True,
    }
    for key in audit_keys:
        if key in details:
            fallback[key] = details[key]

    logger.warning(
        "pending_writes result_json total-fallback applied: "
        "serialised result exceeded TOTAL_MAX=%d after field-truncation",
        TOTAL_MAX,
    )
    return json.dumps(fallback, ensure_ascii=False)


def _as_int(value: Optional[bool]) -> Optional[int]:
    """SQLite has no boolean type; None stays None (not recorded)."""
    return None if value is None else int(value)


def _fingerprint_columns(
    fingerprint: "Optional[PendingFingerprint]",
) -> tuple[Any, Any, Any, Any]:
    """One endpoint's four columns, all NULL when it was never observed."""
    if fingerprint is None:
        return (None, None, None, None)
    return (
        fingerprint.dev,
        fingerprint.ino,
        fingerprint.size,
        fingerprint.mtime_ns,
    )


def _move_columns(move: "Optional[PendingMove]") -> tuple[Any, ...]:
    """The eleven Move columns, in INSERT order. All NULL for a single-path row."""
    if move is None:
        return (None,) * 11
    return (
        move.destination_path,
        _as_int(move.overwrite),
        _as_int(move.destination_was_present),
        *_fingerprint_columns(move.source),
        *_fingerprint_columns(move.destination),
    )


class SQLitePendingStore:
    """SQLite backend for PendingStore.

    Conforms structurally to the PendingStore Protocol (duck typing, no
    explicit inheritance — the chosen contract style).
    """

    def __init__(self, db_file: Path | str):
        """Initialise against an existing access.db (pending_writes table
        provisioned by Persistence migration 002_pending_writes.sql).

        Raises SQLiteVersionError if runtime SQLite is below the framework
        floor — expire_overdue and purge_terminal_older_than both need the
        RETURNING clause. The floor value and the error live in
        Gepetto.persistence so migrations and stores cannot drift apart;
        SQLiteVersionError is a RuntimeError, so the previously documented
        exception type still holds for callers.
        """
        require_sqlite_floor("SQLitePendingStore")
        self.db_file = Path(db_file)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Connection context manager — per-call open/close.

        Intentional divergence from the identity stores: isolation_level=None
        puts the connection in SQLite-autocommit mode and yields explicit
        BEGIN/COMMIT/ROLLBACK control. The state-machine transitions need an
        explicit BEGIN IMMEDIATE that Python's default sqlite3 wrapper would
        interfere with.

        Conventions in this store:
          - Single-statement methods (create, get) rely on per-statement
            autocommit and do NOT call commit() explicitly.
          - Multi-statement state transitions MUST wrap their work in an
            explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK block.

        PRAGMAs are not set here: journal_mode=WAL is established once by
        Persistence Framework bootstrap and persists across connections.
        timeout=5.0 is the busy_timeout=5000ms for multi-process WAL contention.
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
    def _fingerprint(row: sqlite3.Row, endpoint: str) -> Optional[PendingFingerprint]:
        """Rehydrate one endpoint's fingerprint, or None when it was not recorded.

        All four columns move together: a partially-written fingerprint is not
        a value to reconstruct, it is a corrupt row, and reading it as a
        half-known identity would let an approval compare against a fiction.
        """
        parts = (
            row[f"{endpoint}_dev"],
            row[f"{endpoint}_ino"],
            row[f"{endpoint}_size"],
            row[f"{endpoint}_mtime_ns"],
        )
        if all(part is None for part in parts):
            return None
        if any(part is None for part in parts):
            raise ValueError(
                f"pending_writes row {row['request_id']!r} has a partial "
                f"{endpoint} fingerprint"
            )
        dev, ino, size, mtime_ns = parts
        return PendingFingerprint(
            dev=str(dev), ino=str(ino), size=int(size), mtime_ns=int(mtime_ns)
        )

    @classmethod
    def _move(cls, row: sqlite3.Row) -> Optional[PendingMove]:
        """Rehydrate the Move endpoints, or None for a single-path row.

        `destination_path` is the discriminator: a row is a Move iff it is set.
        """
        if row["destination_path"] is None:
            return None
        source = cls._fingerprint(row, "source")
        if source is None:
            raise ValueError(
                f"pending_writes row {row['request_id']!r} is a move without a "
                "source fingerprint"
            )
        return PendingMove(
            destination_path=row["destination_path"],
            overwrite=bool(row["overwrite"]),
            destination_was_present=bool(row["destination_was_present"]),
            source=source,
            destination=cls._fingerprint(row, "destination"),
        )

    @classmethod
    def _row_to_record(cls, row: sqlite3.Row) -> PendingWriteRecord:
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
            client_root_at_request=row["client_root_at_request"],
            move=cls._move(row),
            preview_truncated=(
                None if row["preview_truncated"] is None
                else bool(row["preview_truncated"])
            ),
        )

    # ------------------------------------------------------------------
    # PendingStore — create / get
    # ------------------------------------------------------------------

    def create(self, request: PendingWriteRequest) -> None:
        """Insert a new pending record. Maps IntegrityError (PK collision) to DuplicateRequestError per contract."""
        # New records MUST carry the request-time client-root snapshot
        # (app-layer NOT-NULL). The DB column is nullable only so legacy rows
        # may stay NULL -> the Hub drift-gate reads NULL as
        # client_root_unverifiable. A created row can never lack the snapshot.
        if not request.client_root_at_request:
            raise ValueError(
                "client_root_at_request must be a non-empty string "
                f"(request_id={request.request_id!r})"
            )

        move = request.move
        sql = (
            "INSERT INTO pending_writes ("
            "request_id, client_id, action, path, payload_hash, "
            "payload_bytes, preview, preview_truncated, target_pre_hash, "
            "status, created_at, expires_at, client_root_at_request, "
            "destination_path, overwrite, destination_was_present, "
            "source_dev, source_ino, source_size, source_mtime_ns, "
            "destination_dev, destination_ino, destination_size, "
            "destination_mtime_ns"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, "
            "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        params = (
            request.request_id,
            request.client_id,
            request.action,
            request.path,
            request.payload_hash,
            request.payload_bytes,
            request.preview,
            _as_int(request.preview_truncated),
            request.target_pre_hash,
            request.created_at,
            request.expires_at,
            request.client_root_at_request,
            *_move_columns(move),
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
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pending_writes WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        return self._row_to_record(row) if row is not None else None

    # ------------------------------------------------------------------
    # PendingStore — state transitions
    # ------------------------------------------------------------------

    def approve(
        self,
        request_id: str,
        resolved_by: str,
        now_utc: Optional[datetime] = None,
    ) -> ApprovalResult:
        """Transition pending -> approved (two-statement pattern).

        See PendingStore.approve for contract. Implementation enforces
        `expires_at >= now_utc` inside the same BEGIN IMMEDIATE that
        performs the transition; an expired-pending record is moved to
        'expired' in the same transaction and the call returns EXPIRED.

        Vertragsdefinition: `expires_at >= now_utc` means a record whose
        expires_at exactly equals now_utc is still approvable. The
        'expires_at' column holds the LAST valid moment, not the first
        invalid moment. Do not silently change this to '>'.
        """
        now = now_utc if now_utc is not None else _utc_now()
        now_iso = _iso(now)

        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")

                cur = conn.execute(
                    "UPDATE pending_writes SET status='approved', "
                    "resolved_at=?, resolved_by=? "
                    "WHERE request_id=? AND status='pending' "
                    "AND expires_at >= ?",
                    (now_iso, resolved_by, request_id, now_iso),
                )
                if cur.rowcount == 1:
                    conn.execute("COMMIT")
                    return ApprovalResult.SUCCESS

                cur = conn.execute(
                    "UPDATE pending_writes SET status='expired', "
                    "resolved_at=?, resolved_by='system' "
                    "WHERE request_id=? AND status='pending' "
                    "AND expires_at < ?",
                    (now_iso, request_id, now_iso),
                )
                if cur.rowcount == 1:
                    conn.execute("COMMIT")
                    return ApprovalResult.EXPIRED

                row = conn.execute(
                    "SELECT status FROM pending_writes WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                conn.execute("COMMIT")

                if row is None:
                    return ApprovalResult.NOT_FOUND
                return ApprovalResult.NOT_PENDING

            except Exception:
                conn.execute("ROLLBACK")
                raise

    def reject(
        self,
        request_id: str,
        resolved_by: str,
        reason: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> ApprovalResult:
        """Transition pending -> rejected (two-statement pattern).

        See PendingStore.reject for contract. Structurally identical to
        approve() — same expires_at enforcement, two-statement pattern, and
        EXPIRED semantics.

        A non-None reason is stored as {"reason": reason} via direct
        json.dumps (no field-truncation pipeline here, unlike
        mark_executed/mark_failed); real reasons are short constant strings,
        so no length cap is needed.
        """
        now = now_utc if now_utc is not None else _utc_now()
        now_iso = _iso(now)

        result_json = (
            json.dumps({"reason": reason}, ensure_ascii=False)
            if reason is not None
            else None
        )

        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")

                cur = conn.execute(
                    "UPDATE pending_writes SET status='rejected', "
                    "resolved_at=?, resolved_by=?, result_json=? "
                    "WHERE request_id=? AND status='pending' "
                    "AND expires_at >= ?",
                    (now_iso, resolved_by, result_json, request_id, now_iso),
                )
                if cur.rowcount == 1:
                    conn.execute("COMMIT")
                    return ApprovalResult.SUCCESS

                # reason is intentionally NOT persisted on an expire path;
                # the expiration is system-driven, not a rejection.
                cur = conn.execute(
                    "UPDATE pending_writes SET status='expired', "
                    "resolved_at=?, resolved_by='system' "
                    "WHERE request_id=? AND status='pending' "
                    "AND expires_at < ?",
                    (now_iso, request_id, now_iso),
                )
                if cur.rowcount == 1:
                    conn.execute("COMMIT")
                    return ApprovalResult.EXPIRED

                row = conn.execute(
                    "SELECT status FROM pending_writes WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                conn.execute("COMMIT")

                if row is None:
                    return ApprovalResult.NOT_FOUND
                return ApprovalResult.NOT_PENDING

            except Exception:
                conn.execute("ROLLBACK")
                raise

    def mark_executed(
        self,
        request_id: str,
        details: dict[str, Any],
    ) -> ApprovalResult:
        """Transition approved -> executed.

        Caller's dict is NOT mutated (shallow copy on entry). The store
        sets `executed_at` (UTC ISO-8601) if absent. Field-truncation
        and JSON serialisation are handled internally; stored
        result_json is always valid JSON.

        resolved_at is NOT modified: it marks the FIRST non-pending
        transition (set by approve()) and is preserved across
        approved -> executed.
        """
        # Caller-immutable: shallow copy before any mutation
        details = dict(details)
        details.setdefault("executed_at", _iso(_utc_now()))

        result_json = _serialise_details(details, audit_keys=("executed_at",))
        return self._transition_from_approved(
            request_id=request_id,
            target_status="executed",
            result_json=result_json,
        )

    def mark_failed(
        self,
        request_id: str,
        error: str,
        *,
        failure_class: str,
        effect_unknown: bool = False,
        reason_code: Optional[str] = None,
    ) -> ApprovalResult:
        """Transition approved -> failed.

        Wraps `error` + `failure_class` into
        ``{"error": <str>, "failed_at": <iso>, "failure_class": <str>}``
        and serialises via the field-truncation pipeline. Stored
        result_json is always valid JSON. A specific ``reason_code`` is
        stored beside those fields when the caller has one; it does not
        replace ``failure_class`` or the human-readable ``error``.

        effect_unknown (default False): when True, an ``"effect_unknown": true``
        marker rides in result_json. Set by the post-approval executor-exception
        path when a mutation may have partially applied; pre-mutation failures
        (payload/target integrity) leave it False — they provably never touched
        the target.

        resolved_at is NOT modified (see mark_executed).
        """
        details = {
            "error": error,
            "failed_at": _iso(_utc_now()),
            "failure_class": failure_class,
        }
        if reason_code:
            details["reason_code"] = reason_code
        if effect_unknown:
            details["effect_unknown"] = True
        result_json = _serialise_details(details, audit_keys=("failed_at",))
        return self._transition_from_approved(
            request_id=request_id,
            target_status="failed",
            result_json=result_json,
        )

    def _transition_from_approved(
        self,
        *,
        request_id: str,
        target_status: str,
        result_json: str,
    ) -> ApprovalResult:
        """Shared transition for mark_executed / mark_failed.

        Same SQL shape (approved -> target; only result_json + status
        change, resolved_at/resolved_by PRESERVED). Differences live above
        this call.
        """
        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")

                # Only status + result_json change; resolved_at/resolved_by intentionally NOT touched.
                cur = conn.execute(
                    "UPDATE pending_writes "
                    "SET status=?, result_json=? "
                    "WHERE request_id=? AND status='approved'",
                    (target_status, result_json, request_id),
                )
                if cur.rowcount == 1:
                    conn.execute("COMMIT")
                    return ApprovalResult.SUCCESS

                row = conn.execute(
                    "SELECT status FROM pending_writes WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                conn.execute("COMMIT")

                if row is None:
                    return ApprovalResult.NOT_FOUND
                return ApprovalResult.NOT_APPROVED

            except Exception:
                conn.execute("ROLLBACK")
                raise

    def expire_overdue(
        self,
        now_utc: Optional[datetime] = None,
    ) -> list[str]:
        """Bulk transition pending -> expired for all overdue records.

        Single atomic UPDATE with RETURNING. Read-side optimisation
        only — write-side methods (approve, reject) enforce expiry
        independently and do not rely on this method having been called.

        Returns the list of request_ids that were transitioned by this
        call. Callers responsible for downstream cleanup (e.g. payload
        file deletion) consume the returned list.
        """
        now = now_utc if now_utc is not None else _utc_now()
        now_iso = _iso(now)

        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE pending_writes "
                "SET status='expired', resolved_at=?, resolved_by='system' "
                "WHERE status='pending' AND expires_at < ? "
                "RETURNING request_id",
                (now_iso, now_iso),
            )
            return [row["request_id"] for row in cur.fetchall()]

    def purge_terminal_older_than(
        self,
        now_utc: Optional[datetime] = None,
        retention_days: int = RETENTION_DAYS,
    ) -> list[str]:
        """Hard-delete terminal records older than the retention window.

        Policy (PL ruling 2026-08-24, BL-133 AP-4.5):

          * A row in a TERMINAL state (executed / rejected / expired / failed)
            is deleted once it has been terminal for more than
            ``retention_days``.
          * A PENDING row is NEVER age-deleted, at any age. Stale pendings are
            owned by ``expire_overdue``, which turns them into ``expired`` —
            that transition, not the row's age, starts the retention clock.
          * An APPROVED row is likewise never age-deleted: it is in-flight,
            not terminal (``list_active`` defines non-terminal as pending OR
            approved), and belongs to
            ``pending_maintenance.reconcile_stale_approved``.

        Age is measured from ``COALESCE(resolved_at, created_at)`` — "how long
        has this been finished", not "how long since it was created". Every
        terminal transition sets ``resolved_at`` (and it is preserved across
        approved -> executed/failed), so the COALESCE is a guard for rows
        predating that invariant rather than a normal path. It is also the
        conservative choice: ``resolved_at >= created_at``, so this never
        deletes anything earlier than a created_at-based rule would.

        Single atomic DELETE with RETURNING, mirroring ``expire_overdue``.
        Returns the deleted request_ids so a caller can drop anything keyed on
        them; payload files are already removed at transition time, and
        ``pending_maintenance.sweep_orphan_payloads`` remains the backstop for
        any that were not.
        """
        now = now_utc if now_utc is not None else _utc_now()
        cutoff_iso = _iso(now - timedelta(days=retention_days))

        placeholders = ", ".join("?" for _ in TERMINAL_STATUSES)
        with self._connect() as conn:
            cur = conn.execute(
                f"DELETE FROM pending_writes "
                f"WHERE status IN ({placeholders}) "
                f"AND COALESCE(resolved_at, created_at) < ? "
                f"RETURNING request_id",
                (*TERMINAL_STATUSES, cutoff_iso),
            )
            return [row["request_id"] for row in cur.fetchall()]

    def list_by_status(
        self,
        status: str,
        client_id: Optional[str] = None,
    ) -> list[PendingWriteRecord]:
        """Return all records in the given status, optionally filtered by client.

        Pure read — does NOT invoke expire_overdue. Callers that need
        lazy-expiry semantics use list_active() instead.
        """
        if client_id is None:
            sql = (
                "SELECT * FROM pending_writes WHERE status=? "
                "ORDER BY created_at"
            )
            params: tuple[Any, ...] = (status,)
        else:
            sql = (
                "SELECT * FROM pending_writes "
                "WHERE status=? AND client_id=? "
                "ORDER BY created_at"
            )
            params = (status, client_id)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_record(row) for row in rows]

    def list_active(
        self,
        client_id: Optional[str] = None,
    ) -> list[PendingWriteRecord]:
        """Return all non-terminal records (pending or approved).

        Triggers expire_overdue() before reading so that lazily-overdue
        records are not reported as active. Expired request_ids from
        the trigger are intentionally discarded — callers that need
        them for downstream cleanup (e.g. payload-file deletion) must
        invoke expire_overdue() directly.

        Active status filter is positive (pending OR approved), not a
        negation against terminal states. Adding a new non-terminal
        status in the future will require this filter to be extended.

        Retention runs here too, immediately after the expire trigger. This is
        the store's existing lazy-maintenance point and the only one on a live
        code path, so hooking retention here keeps the policy zero-ops — no
        scheduler, no daemon, no startup-only window. Ordering is deliberate:
        expire_overdue first, so a row that just became `expired` is measured
        from that moment and cannot be deleted in the same pass. Both return
        values are discarded; this method's contract is the active list.
        """
        # Lazy-expire trigger; return value intentionally discarded
        self.expire_overdue()
        # Ruled retention sweep; return value intentionally discarded
        self.purge_terminal_older_than()

        if client_id is None:
            sql = (
                "SELECT * FROM pending_writes "
                "WHERE status IN ('pending', 'approved') "
                "ORDER BY created_at"
            )
            params: tuple[Any, ...] = ()
        else:
            sql = (
                "SELECT * FROM pending_writes "
                "WHERE status IN ('pending', 'approved') AND client_id=? "
                "ORDER BY created_at"
            )
            params = (client_id,)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_record(row) for row in rows]
