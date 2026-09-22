# ---
# Header_Standard: "V1.4"
# Title: "PendingStore Contract — Pending Write Approval Storage"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Stores.PendingStore"
# FilePath: "Gepetto/M2/flow/stores/pending_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Storage contract for pending write approvals. Defines the PendingStore
#   Protocol, the ApprovalResult enum, request/record dataclasses, and the
#   DuplicateRequestError exception. Backend-agnostic; the SQLite backend
#   lives in sqlite_pending_store.py.
# DocID: "a7b8c9d0e1f2345678901234567890ab"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
PendingStore Contract — storage interface for pending write approvals.

Defines the public surface for any backend that stores pending write
requests and drives them through the approval/execution state machine.

State machine (allowed transitions):

    pending  -> approved | rejected | expired
    approved -> executed | failed

Terminal states: rejected, expired, executed, failed.

All timestamps stored by an implementation MUST be UTC ISO-8601 strings.
The `now_utc` parameter on time-sensitive methods (approve, reject,
expire_overdue) is a test seam: production callers pass None and the
backend uses its internal clock. Tests inject a fixed UTC datetime for
deterministic time-based assertions.

The `result_json` field on stored records MUST always be valid JSON.
Backends are responsible for serialising structured metadata internally
(see mark_executed / mark_failed) and for enforcing field-level
truncation before serialisation, so that callers never have to think
about JSON validity.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Optional, Protocol


class ApprovalResult(Enum):
    """Outcome of a state-transition attempt on the PendingStore.

    SUCCESS       — transition applied; the record is now in the target state.
    NOT_PENDING   — approve/reject lost the race: record exists but is not
                    in 'pending' state any more.
    NOT_APPROVED  — mark_executed/mark_failed lost the race: record exists
                    but is not in 'approved' state.
    NOT_FOUND     — no record with the given request_id.
    EXPIRED       — approve/reject was attempted on a pending record whose
                    expires_at has passed; the record has been transitioned
                    to 'expired' by this call (no approval/rejection took
                    place).
    """

    SUCCESS = "success"
    NOT_PENDING = "not_pending"
    NOT_APPROVED = "not_approved"
    NOT_FOUND = "not_found"
    EXPIRED = "expired"


class DuplicateRequestError(Exception):
    """Raised by create() when a record with the same request_id already exists.

    Part of the PendingStore public API: callers must be prepared to handle
    this exception regardless of which backend implementation is in use.
    """


@dataclass(frozen=True)
class PendingFingerprint:
    """One Move endpoint's identity + mtime, as the store carries it.

    Declared HERE, in plain scalars, rather than imported from EC's
    `MoveFingerprint`: this layer and the ConfirmationHub above it are M2-only
    by rule, and a stored record must not depend on the filesystem type that
    produced it. The Router converts at the one boundary that may see both.

    `dev` and `ino` are STRINGS. Not stylistic: an observed Windows volume
    serial exceeds a signed 64-bit integer, so an integer column would
    misrepresent it.
    """

    dev: str
    ino: str
    size: int
    mtime_ns: int


@dataclass(frozen=True)
class PendingMove:
    """The second endpoint of a pending Move, and the state it was authorized against.

    ONE optional object rather than eleven parallel optional fields, because
    eleven-or-none is the only valid combination and a shape that can express
    "three of them" is a shape someone will eventually produce. A record is a
    Move iff this is present.

    `destination` is None exactly when `destination_was_present` is False --
    absence recorded as absence, never a placeholder fingerprint.
    """

    destination_path: str
    overwrite: bool
    destination_was_present: bool
    source: PendingFingerprint
    destination: Optional[PendingFingerprint] = None

    def __post_init__(self) -> None:
        if self.destination_was_present != (self.destination is not None):
            raise ValueError(
                "destination fingerprint must be present exactly when "
                f"destination_was_present is True (got present="
                f"{self.destination_was_present}, fingerprint="
                f"{self.destination is not None})"
            )


@dataclass(frozen=True)
class PendingWriteRequest:
    """Input shape for PendingStore.create().

    All timestamp fields are UTC ISO-8601 strings. The store does not
    rewrite or normalise these on insert; callers are responsible for
    producing UTC.

    `path` is the target for a single-path action and the SOURCE for a Move;
    `move` carries everything the second endpoint needs.
    """

    request_id: str
    client_id: str
    action: str
    path: str
    payload_hash: Optional[str]
    payload_bytes: int
    preview: Optional[str]
    target_pre_hash: Optional[str]
    created_at: str
    expires_at: str
    client_root_at_request: str
    # Both default to None so every existing construction site stays valid:
    # a write/append/edit/delete has no second endpoint, and a caller that
    # does not know whether its preview was cut says so by not claiming.
    move: Optional[PendingMove] = None
    preview_truncated: Optional[bool] = None


@dataclass(frozen=True)
class PendingWriteRecord:
    """Read shape returned by PendingStore.get() / list_*() methods.

    Mirrors the pending_writes table schema, except that the eleven Move
    columns are rehydrated into one `move` object -- the table is flat because
    SQLite is, not because the record wants to be.

    `result_json` is the raw JSON string as stored (always valid JSON);
    callers deserialise on demand via json.loads().
    """

    request_id: str
    client_id: str
    action: str
    path: str
    payload_hash: Optional[str]
    payload_bytes: int
    preview: Optional[str]
    target_pre_hash: Optional[str]
    status: str
    created_at: str
    expires_at: str
    resolved_at: Optional[str]
    resolved_by: Optional[str]
    result_json: Optional[str]
    client_root_at_request: Optional[str] = None
    # Move rows only; None for every other action and for pre-006 rows.
    move: Optional[PendingMove] = None
    # None means "never recorded" (pre-006 row), which is NOT the same as
    # "not truncated" -- an operator screen must be able to tell those apart.
    preview_truncated: Optional[bool] = None


class PendingStore(Protocol):
    """Storage contract for pending write approvals.

    Backends must be transaction-safe under concurrent access (SQLite WAL
    + busy_timeout is the reference implementation). Each transition
    method is its own transaction; the approve/reject two-statement
    pattern (try-approve, then try-expire) runs inside a single
    BEGIN IMMEDIATE transaction.

    Lazy expiration is a read-side optimisation only. Write-side
    methods (approve, reject) MUST enforce expires_at directly in their
    own SQL predicates and cannot rely on prior expire_overdue() execution.
    """

    def create(self, request: PendingWriteRequest) -> None:
        """Insert a new pending record.

        Raises:
            DuplicateRequestError: if a record with request.request_id
                already exists.
        """
        ...

    def approve(
        self,
        request_id: str,
        resolved_by: str,
        now_utc: Optional[datetime] = None,
    ) -> ApprovalResult:
        """Transition pending -> approved.

        Enforces `expires_at >= now_utc` atomically inside one
        BEGIN IMMEDIATE transaction. If the record is pending but
        already expired, it is transitioned to 'expired' in the same
        step and the call returns ApprovalResult.EXPIRED — no approval
        takes place.

        Args:
            request_id: Target record.
            resolved_by: Actor performing the approval; written to
                resolved_by on success.
            now_utc: Test seam. Production callers pass None and the
                backend uses its internal clock.

        Returns:
            SUCCESS, EXPIRED, NOT_PENDING, or NOT_FOUND.
        """
        ...

    def reject(
        self,
        request_id: str,
        resolved_by: str,
        reason: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> ApprovalResult:
        """Transition pending -> rejected.

        Same expires_at enforcement as approve(): an expired pending
        record is transitioned to 'expired' and the call returns
        ApprovalResult.EXPIRED.

        Reason is optional: callers may reject without supplying one
        (typical for operator UI-driven rejects, where the HTTP
        endpoint does not expose a reason body). When None, the
        backend writes NULL to result_json. When non-None, the backend
        serialises {"reason": reason} as valid JSON. "No reason" and
        "any reason" carry semantically distinct audit information and
        must remain distinguishable — do not synthesise a default
        reason in any layer.

        Args:
            request_id: Target record.
            resolved_by: Actor performing the rejection.
            reason: Optional free-form rejection reason. Backends store
                it in result_json if present, NULL otherwise.
            now_utc: Test seam (see approve()).

        Returns:
            SUCCESS, EXPIRED, NOT_PENDING, or NOT_FOUND.
        """
        ...

    def mark_executed(
        self,
        request_id: str,
        details: dict[str, Any],
    ) -> ApprovalResult:
        """Transition approved -> executed.

        The store serialises `details` to result_json internally. Callers
        pass a structured dict; field-level truncation and JSON
        serialisation are the store's responsibility.

        Args:
            request_id: Target record.
            details: Execution metadata. Expected keys include
                written_bytes, target_hash_after, executed_at. The
                store may add executed_at if missing. The caller's
                dict is NOT mutated.

        Returns:
            SUCCESS, NOT_APPROVED, or NOT_FOUND.
        """
        ...

    def mark_failed(
        self,
        request_id: str,
        error: str,
        *,
        failure_class: str,
        reason_code: Optional[str] = None,
    ) -> ApprovalResult:
        """Transition approved -> failed.

        The store wraps error + failure_class into a dict shaped
        ``{"error": <error>, "failed_at": <iso>, "failure_class":
        <failure_class>}`` and serialises to result_json internally.
        When ``reason_code`` is set, that token is stored beside those
        fields under its own key. It is not a second failure class.

        Args:
            request_id: Target record.
            error: Short error message. Long messages are truncated by
                the store before serialisation.
            failure_class: Keyword-only, mandatory. Hub-level failure
                classification (``"domain"`` or ``"integrity"``) preserved
                across persistence so terminal-record reads can reconstruct
                ``OperationResult.failure_class``. No default — every Hub
                call-site knows the class semantically.
            reason_code: Optional specific refusal token. Omitted from
                result_json when absent, so older rows stay unchanged.

        Returns:
            SUCCESS, NOT_APPROVED, or NOT_FOUND.
        """
        ...

    def expire_overdue(
        self,
        now_utc: Optional[datetime] = None,
    ) -> list[str]:
        """Bulk transition pending -> expired for all overdue records.

        Read-side optimisation only. Write-side methods (approve, reject)
        enforce expiry independently in their SQL predicates and do not
        rely on this method having been called.

        Args:
            now_utc: Test seam (see approve()).

        Returns:
            List of request_ids that were transitioned to 'expired' by
            this call. Empty list if nothing was overdue.
        """
        ...

    def purge_terminal_older_than(
        self,
        now_utc: Optional[datetime] = None,
        retention_days: int = 3,
    ) -> list[str]:
        """Hard-delete terminal records older than the retention window.

        Ruled retention (PL 2026-08-24): a row in a TERMINAL state
        (executed / rejected / expired / failed) is deleted once it has been
        terminal for more than ``retention_days``. A PENDING row is NEVER
        age-deleted — stale pendings belong to ``expire_overdue``. An APPROVED
        row is never age-deleted either; it is in-flight, not terminal.

        Backends measure age from the resolution time, falling back to
        creation time for rows predating that invariant.

        Args:
            now_utc:        Test seam (see approve()).
            retention_days: Window; the backend's own constant is the default.

        Returns:
            List of request_ids deleted by this call. Empty list if nothing
            was old enough.
        """
        ...

    def get(self, request_id: str) -> Optional[PendingWriteRecord]:
        """Fetch a single record by request_id, or None if missing."""
        ...

    def list_by_status(
        self,
        status: str,
        client_id: Optional[str] = None,
    ) -> list[PendingWriteRecord]:
        """Return all records in the given status, optionally filtered by client.

        Read-side method. Backends may but need not invoke expire_overdue
        before returning (implementation choice).
        """
        ...

    def list_active(
        self,
        client_id: Optional[str] = None,
    ) -> list[PendingWriteRecord]:
        """Return all non-terminal records (pending or approved).

        Backends invoke expire_overdue() before returning so that
        lazily-overdue records are not reported as active. This is the
        primary read path that triggers lazy expiration, and therefore also
        where a backend runs the ruled retention sweep
        (``purge_terminal_older_than``) — after the expire trigger, so a
        freshly expired row is never deleted in the same pass.
        """
        ...
