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

import json
import logging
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

# Truncation contract for result_json (TQ-2 v1.5).
# FIELD_MAX:    per-string-field hard cap, suffix included.
# TOTAL_MAX:    serialised-result defensive backstop.
# TRUNC_SUFFIX: appended to truncated strings; itself fits inside FIELD_MAX.
FIELD_MAX = 1000
TOTAL_MAX = 2000
TRUNC_SUFFIX = "... [truncated]"

logger = logging.getLogger(__name__)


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


def _truncate_field(value: str) -> str:
    """Truncate a string to FIELD_MAX including TRUNC_SUFFIX.

    Caller is responsible for the len(value) > FIELD_MAX precheck.
    Always returns a string of length exactly FIELD_MAX.
    """
    cut = FIELD_MAX - len(TRUNC_SUFFIX)
    return value[:cut] + TRUNC_SUFFIX


def _serialise_details(
    details: dict[str, Any],
    *,
    audit_keys: tuple[str, ...],
) -> str:
    """Field-truncation pipeline for result_json (TQ-2 v1.5).

    Process:
      1. Truncate each top-level string field whose length exceeds
         FIELD_MAX. Non-string fields and dict/list values pass through
         unchanged (top-level string truncation only — deep walking is
         out of scope per TQ-2).
      2. If any truncation occurred, set details["truncated"] = True
         and emit ONE aggregate warning.
      3. json.dumps with ensure_ascii=False.
      4. Defensive backstop: if serialised result exceeds TOTAL_MAX,
         replace with a minimal fallback dict that preserves audit
         timestamps (executed_at / failed_at) from the original input.
         Emit a separate warning for the total-fallback case.

    The function mutates its `details` argument in place. Callers that
    must not mutate the input are responsible for copying first.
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

    # Total-Backstop. Field-truncation didn't bring the result under
    # TOTAL_MAX (e.g. a very large number of fields). Build a minimal
    # fallback dict that preserves audit timestamps if the original
    # carried them.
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
            client_root_at_request=row["client_root_at_request"],
        )

    # ------------------------------------------------------------------
    # PendingStore — implemented in AP-4b-1
    # ------------------------------------------------------------------

    def create(self, request: PendingWriteRequest) -> None:
        """Insert a new pending record (status='pending').

        Maps sqlite3.IntegrityError on PK collision to
        DuplicateRequestError per the PendingStore contract.
        """
        # AP-4a: new records MUST carry the request-time client-root snapshot
        # (app-layer NOT-NULL). The DB column is nullable only so legacy rows
        # may stay NULL -> the Hub drift-gate reads NULL as
        # client_root_unverifiable. A created row can never lack the snapshot.
        if not request.client_root_at_request:
            raise ValueError(
                "client_root_at_request must be a non-empty string "
                f"(request_id={request.request_id!r})"
            )

        sql = (
            "INSERT INTO pending_writes ("
            "request_id, client_id, action, path, payload_hash, "
            "payload_bytes, preview, target_pre_hash, status, "
            "created_at, expires_at, client_root_at_request"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)"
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
            request.client_root_at_request,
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
        """Transition pending -> approved (TQ-6 two-statement pattern).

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

                # Step 1: try-approve (pending AND not expired)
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

                # Step 2: try-expire (pending AND already expired)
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

                # Step 3: inspect actual state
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
        """Transition pending -> rejected (TQ-6 two-statement pattern).

        See PendingStore.reject for contract. Structurally identical to
        approve() — same expires_at enforcement, same two-statement
        pattern, same EXPIRED semantics.

        Reason persistence (R2-mini, AP-4b-2):
        If `reason` is provided, it is wrapped as {"reason": reason}
        and serialised via json.dumps. No length cap is applied in this
        slice — AP-4b-3 routes this through the canonical field-truncation
        pipeline (FIELD_MAX=1000, TOTAL_MAX=2000, TRUNC_SUFFIX). Current
        real-world reasons are constant short strings (e.g.
        WORKSPACE_ROOT_CHANGE_REJECT_REASON, 26 chars), so the missing
        cap has no operational impact until 4b-3 lands.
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

                # Step 1: try-reject (pending AND not expired)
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

                # Step 2: try-expire (pending AND already expired) —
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

                # Step 3: inspect actual state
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

        resolved_at is NOT modified — TQ-2 invariant: resolved_at marks
        the FIRST non-pending transition (set by approve()) and is
        preserved across approved -> executed.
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
    ) -> ApprovalResult:
        """Transition approved -> failed.

        Wraps `error` + `failure_class` into
        ``{"error": <str>, "failed_at": <iso>, "failure_class": <str>}``
        and serialises via the field-truncation pipeline. Stored
        result_json is always valid JSON.

        resolved_at is NOT modified — TQ-2 invariant (see mark_executed).
        """
        details = {
            "error": error,
            "failed_at": _iso(_utc_now()),
            "failure_class": failure_class,
        }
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

        Both methods perform the same SQL shape (approved -> target,
        only result_json + status change; resolved_at/resolved_by are
        PRESERVED per TQ-2). Differences live above this call.
        """
        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")

                # Single UPDATE: only status + result_json change.
                # resolved_at/resolved_by are intentionally NOT touched.
                cur = conn.execute(
                    "UPDATE pending_writes "
                    "SET status=?, result_json=? "
                    "WHERE request_id=? AND status='approved'",
                    (target_status, result_json, request_id),
                )
                if cur.rowcount == 1:
                    conn.execute("COMMIT")
                    return ApprovalResult.SUCCESS

                # Inspect actual state to classify the race-loss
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
        """
        # Lazy-expire trigger; return value intentionally discarded
        self.expire_overdue()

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
