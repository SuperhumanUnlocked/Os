"""Confirmation Hub — pending write/append/edit/delete/move request lifecycle.

Cleanup policy: every terminal-state record (rejected/expired/executed/failed)
has its payload file deleted.
"""

import hashlib
import json
import os
import uuid
import warnings
from dataclasses import astuple
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from os_organism.M2.flow.operation_result import FailureClass, OperationResult
from os_organism.M2.flow.stores.pending_store import (
    ApprovalResult,
    PendingFingerprint,
    PendingMove,
    PendingWriteRequest,
)
from os_organism.M2.flow.stores.sqlite_pending_store import SQLitePendingStore
from os_organism.M2.flow.validation_outcome import ValidationOutcome
from os_organism.M2.policy.capability_gate import PendingRef

# Drift-gate reject reasons. Three reasons cover "the per-client workspace root
# is not in a state where this pending write may execute"; they live in
# DIFFERENT layers and are intentionally NOT unified:
#   rejected_workspace_change  (EC, access_service) -- PROACTIVE rejection
#       during the per-client root-change sweep (push, change-time).
#   client_root_changed        (Hub, here)          -- APPROVAL-TIME snapshot
#       mismatch: request-time root != current root (pull, defensive backstop).
#   client_root_unverifiable   (Hub, here)          -- no comparison value:
#       legacy row with NULL snapshot, or no current root supplied at approval.
# The Hub MUST NOT import the EC constant -- that Hub->EC import is forbidden by
# layering. Complementary reasons across layers; no consumer needs them merged.
CLIENT_ROOT_CHANGED_REASON = "client_root_changed"
CLIENT_ROOT_UNVERIFIABLE_REASON = "client_root_unverifiable"

# Fallback when a manual reject carries no operator-supplied reason: a human
# declined via the UI, which IS the reason. A specific reason passed through the
# request body wins over this default.
OPERATOR_REJECT_REASON = "operator_rejected"

# Gate refusals at approval time that mean "the owner's current root cannot be
# read" -- answered with the drift-gate's own unverifiable token, exactly as
# before the gate (owner gone / unoccupied / unbound -> no current root).
_ROOT_UNREADABLE_DENIALS = frozenset({
    "unknown_client", "unoccupied_slot", "no_workspace_assigned",
})

# failure_class for a post-approval executor RAISE (DD-2). A free string in
# result_json, deliberately NOT added to the operation_result.FailureClass
# Literal (that is the domain-vs-integrity recovery hint, not a fault cause);
# always carries effect_unknown.
EXECUTOR_EXCEPTION_AFTER_APPROVAL = "EXECUTOR_EXCEPTION_AFTER_APPROVAL"

# Closed OperationResult.FailureClass. An executor token outside this pair
# is a specific refusal, not a class: persisted as reason_code, reported
# as domain. FileOps reasons stay out of the literal.
_CLOSED_FAILURE_CLASS = frozenset({"domain", "integrity"})

# Reason for the read-path projection of a stale 'approved' row: get_request
# presents it terminal WITHOUT a DB write (physical terminalization is the EC
# reaper's single-owner job). Reason is hub-local because the Hub must not
# import the EC reaper's string (Hub->EC forbidden by layering).
STALE_APPROVED_PROJECTION_REASON = "stale_approved_execution_unreconciled"


def _normalize_root(root: str) -> str:
    """Lexical root normalisation for the drift-gate string compare.

    normcase + normpath only -- purely lexical, NO filesystem access and NO
    PathResolver (the Hub stays M2-only). Removes false-positive
    client_root_changed from cosmetic differences (slash direction, case on
    Windows, trailing separator); a genuine root change still compares unequal.
    """
    return os.path.normcase(os.path.normpath(root))


# Canonical owner of the confirmation-request timeout. Previously this value
# arrived through a service.yaml dict (confirmations.default_timeout_minutes)
# whose only production writer always set 60; BL-132 AP-2A retired that file and
# made the default explicit here. This module is the single place it lives.
DEFAULT_CONFIRMATION_TIMEOUT_MINUTES = 60


class ConfirmationHub:
    """SQLite-backed state machine for pending write/append/edit/delete requests, with payload-hash integrity."""

    def __init__(self,
                 db_file: Path,
                 payload_dir: Path,
                 write_executor,  # WriteExecutor instance
                 *,
                 timeout_minutes: int = DEFAULT_CONFIRMATION_TIMEOUT_MINUTES,
                 stale_approved_grace_seconds: Optional[int] = None):
        """Initialize the hub. db_file's pending_writes table is provisioned
        via Persistence migration 002_pending_writes.sql.

        timeout_minutes (keyword-only): confirmation-request timeout; defaults to
        this module's DEFAULT_CONFIRMATION_TIMEOUT_MINUTES.

        stale_approved_grace_seconds (keyword-only): the stale-approved window,
        injected by AccessService (the composition root) so the Hub does NOT
        import the EC reaper's constant (Hub->EC forbidden). When None (direct
        construction without the value, e.g. unit tests that do not exercise the
        projection), the read-path stale projection is disabled and get_request
        keeps its plain pending/approved behavior -- there is deliberately no
        Hub-side default (the single canonical default lives in
        pending_maintenance.DEFAULT_STALE_APPROVED_GRACE_SECONDS).
        """
        self.db_file = db_file
        self.payload_dir = payload_dir
        self.timeout_minutes = timeout_minutes
        self._stale_approved_grace_seconds = stale_approved_grace_seconds
        self.write_executor = write_executor
        # The capability gate approvals re-enter (BL-165 D1). Bound by the
        # composition root (OperationRouter.compose); an unbound Hub executes
        # nothing.
        self._gate = None

        self.payload_dir.mkdir(parents=True, exist_ok=True)

        self.store = SQLitePendingStore(db_file)

    def bind_gate(self, gate) -> None:
        """Bind the capability gate every operator approval re-enters."""
        self._gate = gate

    # Public API.

    def create_request(self,
                       client_id: str,
                       action: str,
                       path: str,
                       content: Optional[str],
                       target_pre_hash: Optional[str] = None,
                       *,
                       preview: Optional[str] = None,
                       preview_truncated: Optional[bool] = None,
                       client_root_at_request: str) -> str:
        """Create a pending request; returns the request_id (str).

        content is None for delete. client_root_at_request (keyword-only,
        required) snapshots the per-client root for the approval-time
        drift-gate.

        `preview` is the operator-facing projection, supplied ALREADY PROJECTED
        by the Router (BL-084 AP-2). The Hub stores it verbatim and computes no
        preview of its own, for two reasons. Layering: projecting it needs the
        UTF-8 truncation primitive, which lives in EC, and this module must not
        import EC (see the drift-gate note above). Correctness: one projection
        site means one cut -- the pre-AP-2 `content[:200]` was a second,
        character-based slicing that bounded nothing on a byte budget and, for
        an edit, showed a prefix of the file instead of the change.

        A caller that supplies none gets none. There is deliberately no
        fallback to slicing `content`: a silent second rule is the thing this
        parameter exists to remove.

        `preview_truncated` says whether that projection CUT anything. AP-2
        computed it and handed it to the requester only, so the operator -- the
        one actually deciding on the preview -- was shown a possibly-cut diff
        with nothing saying so. It is stored, never derived: the Hub holds the
        cut text and the byte budget that produced it is the Router's.
        """
        request_id = f"req_{uuid.uuid4().hex[:12]}"

        if content is not None:
            # BL-084 AP-1 M3. Three defects in one line, all fixed by making the
            # BYTES the object of record:
            #
            #   write_text translated "\n" to os.linesep, so a CRLF payload was
            #   stored with doubled terminators and an LF one arrived as CRLF --
            #   the approved write then did not reproduce the bytes the edit had
            #   materialized, silently, on the one path where a human had
            #   explicitly approved what they were shown.
            #
            #   payload_hash was computed by RE-READING the file just written,
            #   so it certified the translated on-disk bytes rather than the
            #   caller's content. The corruption happened upstream of the
            #   integrity check and the check could never see it.
            #
            #   payload_bytes was counted from `content` while the file on disk
            #   held a different number of bytes.
            #
            # Encoding once and hashing that in-memory object closes all three:
            # there is exactly one byte sequence, and the length, the hash and
            # the file are all statements about it.
            payload = content.encode('utf-8')
            payload_file = self.payload_dir / f"{request_id}.txt"
            payload_file.write_bytes(payload)
            payload_hash = self._hash_bytes(payload)
            payload_bytes = len(payload)
        else:
            payload_hash = None
            preview = None
            preview_truncated = None
            payload_bytes = 0

        now = self._now()
        expires_at = now + timedelta(minutes=self.timeout_minutes)

        self.store.create(PendingWriteRequest(
            request_id=request_id,
            client_id=client_id,
            action=action,
            path=path,
            payload_hash=payload_hash,
            payload_bytes=payload_bytes,
            preview=preview,
            preview_truncated=preview_truncated,
            target_pre_hash=target_pre_hash,
            created_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            client_root_at_request=client_root_at_request,
        ))

        return request_id

    def create_move_request(self,
                            client_id: str,
                            *,
                            source_path: str,
                            destination_path: str,
                            overwrite: bool,
                            destination_was_present: bool,
                            source_fingerprint: Tuple[str, str, int, int],
                            destination_fingerprint: Optional[
                                Tuple[str, str, int, int]
                            ],
                            client_root_at_request: str) -> str:
        """Create ONE pending Move request over BOTH endpoints; returns request_id.

        Its own constructor rather than another optional argument on
        `create_request`, because a Move is not a write with an extra field:
        it has no payload, no payload hash and no `target_pre_hash`, and the
        state it is authorized against is a pair of endpoint fingerprints
        rather than one file's bytes. Folding it in would have made four of
        create_request's parameters mean "leave this empty, it is a Move".

        Existing `path` holds the SOURCE, so every consumer that reads a
        pending row's path -- the list projection, the ownership gate, the
        approval audit -- keeps working without knowing Move exists.

        Fingerprints arrive as plain (dev, ino, size, mtime_ns) tuples. The Hub
        stays M2-only (see the drift-gate note above): the EC type that
        produced them is the Router's to hold, and a stored record must not
        depend on it.

        One request means one approval. There is deliberately no path that
        creates two rows for the two endpoints -- an operator approving a Move
        approves both ends of it, which is the invariant this row exists to
        keep.
        """
        request_id = f"req_{uuid.uuid4().hex[:12]}"
        now = self._now()
        expires_at = now + timedelta(minutes=self.timeout_minutes)

        self.store.create(PendingWriteRequest(
            request_id=request_id,
            client_id=client_id,
            action="move",
            path=source_path,
            # A Move moves bytes it never reads: no payload staged, nothing to
            # hash, and `target_pre_hash` stays NULL by design (concept D5).
            payload_hash=None,
            payload_bytes=0,
            preview=None,
            preview_truncated=None,
            target_pre_hash=None,
            created_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            client_root_at_request=client_root_at_request,
            move=PendingMove(
                destination_path=destination_path,
                overwrite=overwrite,
                destination_was_present=destination_was_present,
                source=PendingFingerprint(*source_fingerprint),
                destination=(
                    PendingFingerprint(*destination_fingerprint)
                    if destination_fingerprint is not None else None
                ),
            ),
        ))

        return request_id

    def get_pending_requests(self, client_id: Optional[str] = None) -> List[Dict]:
        """List pending requests (status=='pending') as dicts; optional client_id filter."""
        records = self.store.list_by_status("pending", client_id=client_id)
        return [self._record_to_pending_dict(r) for r in records]

    def get_request(self, request_id: str) -> OperationResult:
        """
        Get a single request by ID as OperationResult.

        Returns OperationResult with current_status reflecting the DB row.
        Outcome is terminal-only: populated for terminal states (executed /
        rejected / expired / failed); None for pending / approved records
        (the operation has not produced an outcome yet). Missing records
        return outcome="not_found" with current_status=None.

        Terminal reason and failure_class are reconstructed from
        record.result_json via the _record_terminal_fields helper; the helper is tolerant of malformed/missing
        JSON and yields (None, None) in those cases.

        Used by HTTP Ops endpoints to get requesting_client_id for the
        Actor≠Actor gate. Adapter-level diagnostics (payload_hash, paths,
        etc.) live in details when present.
        """
        record = self.store.get(request_id)
        if record is None:
            return OperationResult(
                operation="get",
                outcome="not_found",
                request_id=request_id,
            )

        # Read-path stale-approved projection (no-write): a row
        # stranded at 'approved' past the injected grace is presented as
        # terminal 'failed' so a polling consumer stops instead of hanging,
        # WITHOUT mutating the DB. Physical terminalization is the EC startup
        # reaper's single-owner job -- writing here would make the MCP process
        # reconcile too and break that discipline. Disabled when no grace was
        # injected (self._stale_approved_grace_seconds is None).
        if record.status == "approved" and self._is_stale_approved(record):
            return OperationResult(
                operation="get",
                outcome="failed",
                request_id=request_id,
                current_status="failed",
                reason=STALE_APPROVED_PROJECTION_REASON,
                failure_class="domain",
                details={
                    "stale_approved": True,
                    "physically_terminalized": False,
                    "client_id": record.client_id,
                    "action": record.action,
                    "path": record.path,
                },
            )

        terminal_status_to_outcome = {
            "rejected": "rejected",
            "expired": "expired",
            "executed": "executed",
            "failed": "failed",
        }
        if record.status in ("pending", "approved"):
            outcome = None
        else:
            outcome = terminal_status_to_outcome.get(record.status, "failed")
        reason, failure_class = self._record_terminal_fields(record)
        return self._record_to_operation_result(
            record,
            operation="get",
            outcome=outcome,
            failure_class=failure_class,
            reason=reason,
            details={
                "client_id": record.client_id,
                "action": record.action,
                "path": record.path,
                "payload_hash": record.payload_hash,
                "target_pre_hash": record.target_pre_hash,
                "created_at": record.created_at,
                "expires_at": record.expires_at,
                "payload_bytes": record.payload_bytes,
                # The operator decides on the detail view, so the two things
                # AP-2 left on the requester's side -- the preview and whether
                # it was cut -- have to reach it too.
                "preview": record.preview,
                "preview_truncated": record.preview_truncated,
                **self._move_fields(record),
            },
        )

    def approve_request(self, request_id: str, approved_by: str = "admin") -> OperationResult:
        """
        Approve and execute a pending request -- only after the capability gate
        re-authorized the REQUESTER for the record's own action
        (``gate.authorize(PendingRef)``, BL-165 D1: a pending request is
        approval of intent, not a durable authorization). A gate refusal closes
        the request as rejected and nothing executes; the requester's current
        root for the drift-gate is the one the gate just read.

        Returns OperationResult. operation="approve". Outcomes:
          - "executed":     full success (approved + executed + marked_executed)
          - "failed":       integrity (hash mismatch) or domain (path/executor failure)
                            after the record was transitioned via store.approve;
                            record is now terminal-failed
          - "not_found":    record absent at approve attempt
          - "not_pending":  race lost (someone else resolved first); current_status
                            + resolved_by/_at populated from store.get
          - "expired":      record was pending but past expires_at; store.approve
                            transitioned it to expired

        Ordering invariant: store.approve runs FIRST, then validation — so
        hash-mismatch and path-validation failures terminate via
        store.mark_failed (status "failed"), never via store.reject on a
        still-pending record.
        """
        record = self.store.get(request_id)
        if record is None:
            return OperationResult(
                operation="approve",
                outcome="not_found",
                request_id=request_id,
            )
        if self._gate is None:
            raise RuntimeError("ConfirmationHub: no capability gate bound; approvals are refused")

        decision = self._gate.authorize(PendingRef(request_id, record.client_id))
        if decision.status == "denied":
            reason = decision.reason.value
            return self.reject_request(
                request_id,
                reason=(
                    CLIENT_ROOT_UNVERIFIABLE_REASON
                    if reason in _ROOT_UNREADABLE_DENIALS else reason
                ),
                rejected_by=approved_by,
            )
        current_client_root = decision.workspace_root

        # Drift-gate runs BEFORE store.approve so a boundary drift is a
        #     deterministic REJECTION (status 'rejected', not 'failed'): a
        #     request whose per-client root moved since creation was never
        #     valid to approve. Lexical string compare only -- no PathResolver,
        #     no filesystem, no EC import (Hub stays M2-only). The EC
        #     root-change sweep proactively rejects pendings at change-time
        #     ('rejected_workspace_change'); this is the approval-time backstop
        #     plus the sole path for the legacy/unverifiable case. Reuses
        #     reject_request (consumers key on outcome='rejected', not
        #     operation, which is 'reject' here).
        if not record.client_root_at_request or not current_client_root:
            return self.reject_request(
                request_id,
                reason=CLIENT_ROOT_UNVERIFIABLE_REASON,
                rejected_by=approved_by,
            )
        if _normalize_root(record.client_root_at_request) != _normalize_root(
            current_client_root
        ):
            return self.reject_request(
                request_id,
                reason=CLIENT_ROOT_CHANGED_REASON,
                rejected_by=approved_by,
            )

        approve_result = self.store.approve(request_id, resolved_by=approved_by)

        if approve_result is ApprovalResult.NOT_FOUND:
            return OperationResult(
                operation="approve",
                outcome="not_found",
                request_id=request_id,
            )

        if approve_result is ApprovalResult.NOT_PENDING:
            # Race lost. Re-read for resolved_by/_at diagnostics.
            fresh = self.store.get(request_id)
            if fresh is None:
                return OperationResult(
                    operation="approve",
                    outcome="not_found",
                    request_id=request_id,
                    reason="Request disappeared after transition conflict",
                )
            return self._record_to_operation_result(
                fresh,
                operation="approve",
                outcome="not_pending",
            )

        if approve_result is ApprovalResult.EXPIRED:
            fresh = self.store.get(request_id)
            if fresh is None:
                return OperationResult(
                    operation="approve",
                    outcome="expired",
                    request_id=request_id,
                    current_status="expired",
                )
            return self._record_to_operation_result(
                fresh,
                operation="approve",
                outcome="expired",
            )

        if approve_result is not ApprovalResult.SUCCESS:
            return OperationResult(
                operation="approve",
                outcome="failed",
                request_id=request_id,
                failure_class="domain",
                reason=f"Unexpected store result: {approve_result}",
            )

        payload_check = self._verify_payload_hash(record)
        if not payload_check.ok:
            self.store.mark_failed(
                request_id,
                error=payload_check.reason or "payload_modified",
                failure_class=payload_check.failure_class,
            )
            self._cleanup_payload(request_id)
            return OperationResult(
                operation="approve",
                outcome="failed",
                request_id=request_id,
                current_status="failed",
                failure_class=payload_check.failure_class,
                reason=payload_check.reason,
                details=dict(payload_check.details),
            )

        # Execute via WriteExecutor (owns the resolve → target pre-hash →
        #    mutate ordering, pre-hash check adjacent to the mutation). The
        #    executor returns a classified failure (integrity / domain); the
        #    mapping below turns it into the failed/<class> response shape.
        created_event = self._record_to_executor_event(record, current_client_root)
        # DD-2 terminal-on-exception. HARD INVARIANT: no DB transaction spans
        # this file-I/O call (each store method owns its own connection). The
        # row is already 'approved'; an unhandled raise would strand it there
        # and hang every consumer -- catch it, land terminal 'failed' with
        # effect_unknown. (Returned error dicts are handled below; this net is
        # only for the raised path.)
        try:
            result = self.write_executor.execute_from_event(created_event)
        except Exception as exc:
            executor_reason = f"{type(exc).__name__}: {exc}"
            self.store.mark_failed(
                request_id,
                error=executor_reason,
                failure_class=EXECUTOR_EXCEPTION_AFTER_APPROVAL,
                effect_unknown=True,
            )
            self._cleanup_payload(request_id)
            fresh = self.store.get(request_id)
            failed_details = {
                "executor_status": "exception",
                "executor_reason": executor_reason,
                "effect_unknown": True,
            }
            if fresh is None:
                return OperationResult(
                    operation="approve",
                    outcome="failed",
                    request_id=request_id,
                    current_status="failed",
                    failure_class=EXECUTOR_EXCEPTION_AFTER_APPROVAL,
                    reason=executor_reason,
                    details=failed_details,
                )
            return self._record_to_operation_result(
                fresh,
                operation="approve",
                outcome="failed",
                failure_class=EXECUTOR_EXCEPTION_AFTER_APPROVAL,
                reason=executor_reason,
                details=failed_details,
            )

        if result.get("status") == "success":
            executed_details = {
                "written_bytes": result.get("bytes_written") or result.get("bytes_deleted") or 0,
                "target_hash_after": result.get("target_hash_after"),
                "executor_status": "success",
            }
            if record.move is not None:
                # A Move writes no bytes, so the byte count above says nothing
                # about it. What the approval actually produced is the pair of
                # endpoints and whether a file was replaced -- record that, or
                # the audit trail of an approved Move is a zero.
                executed_details.update({
                    "source": result.get("source"),
                    "destination": result.get("destination"),
                    "replaced": result.get("replaced"),
                    "case_only": result.get("case_only"),
                })
            self.store.mark_executed(request_id, executed_details)
            self._cleanup_payload(request_id)
            # Re-read record to surface accurate resolved_by/_at: the store is
            # the single source of truth for terminal-state diagnostics,
            # including the actual approving actor passed via
            # store.approve(resolved_by=). Symmetric to reject_request SUCCESS.
            fresh = self.store.get(request_id)
            if fresh is None:
                return OperationResult(
                    operation="approve",
                    outcome="executed",
                    request_id=request_id,
                    current_status="executed",
                    details=executed_details,
                )
            return self._record_to_operation_result(
                fresh,
                operation="approve",
                outcome="executed",
                details=executed_details,
            )

        # Executor reported failure. failure_class is 'integrity' for a
        # target pre-hash mismatch and 'domain' for a path or other closed
        # refusal. A token outside that pair (mixed_newlines) is not a
        # FailureClass: the row stores domain plus that token, and the
        # human message stays in error / executor_reason.
        executor_message = str(
            result.get("reason") or result.get("error") or "execution_failed"
        )
        raw_class = result.get("failure_class") or "domain"
        specific_reason = None
        if raw_class not in _CLOSED_FAILURE_CLASS:
            token = result.get("reason_code")
            specific_reason = token if isinstance(token, str) and token else str(raw_class)
            stored_class = "domain"
            reported_reason = specific_reason
        else:
            stored_class = raw_class
            reported_reason = executor_message
        self.store.mark_failed(
            request_id,
            error=executor_message,
            failure_class=stored_class,
            reason_code=specific_reason,
        )
        self._cleanup_payload(request_id)
        fresh = self.store.get(request_id)
        failed_details = {
            "executor_status": result.get("status"),
            "executor_reason": executor_message,
        }
        if result.get("details"):
            failed_details.update(result["details"])
        if fresh is None:
            return OperationResult(
                operation="approve",
                outcome="failed",
                request_id=request_id,
                current_status="failed",
                failure_class=stored_class,
                reason=reported_reason,
                details=failed_details,
            )
        return self._record_to_operation_result(
            fresh,
            operation="approve",
            outcome="failed",
            failure_class=stored_class,
            reason=reported_reason,
            details=failed_details,
        )

    def reject_request(
        self,
        request_id: str,
        reason: Optional[str] = None,
        rejected_by: str = "admin",
    ) -> OperationResult:
        """
        Reject a pending request.

        rejected_by defaults to "admin" (legacy placeholder); HTTP/MCP adapters
        pass the actual rejecting client_id so OperationResult.resolved_by
        reflects truth.

        Returns:
            OperationResult. operation="reject".
            On SUCCESS: outcome="rejected", current_status="rejected".
            On NOT_FOUND: outcome="not_found", current_status=None.
            On NOT_PENDING: outcome="not_pending" with current_status + resolved_by/_at
                from a follow-up store.get() (so race-lost callers see who won).
                If the record vanished between transition and get: outcome="not_found".
            On EXPIRED: outcome="expired", current_status="expired".
        """
        # A missing reason means a human declined via the UI without text.
        reason = reason or OPERATOR_REJECT_REASON
        result = self.store.reject(
            request_id,
            resolved_by=rejected_by,
            reason=reason,
        )

        if result is ApprovalResult.SUCCESS:
            self._cleanup_payload(request_id)
            record = self.store.get(request_id)
            if record is None:
                return OperationResult(
                    operation="reject",
                    outcome="rejected",
                    request_id=request_id,
                    current_status="rejected",
                )
            return self._record_to_operation_result(
                record,
                operation="reject",
                outcome="rejected",
                reason=reason,
            )

        if result is ApprovalResult.NOT_FOUND:
            return OperationResult(
                operation="reject",
                outcome="not_found",
                request_id=request_id,
            )

        if result is ApprovalResult.NOT_PENDING:
            # Race lost — fetch record so caller sees who/when resolved it.
            record = self.store.get(request_id)
            if record is None:
                return OperationResult(
                    operation="reject",
                    outcome="not_found",
                    request_id=request_id,
                    reason="Request disappeared after transition conflict",
                )
            return self._record_to_operation_result(
                record,
                operation="reject",
                outcome="not_pending",
            )

        if result is ApprovalResult.EXPIRED:
            # store.reject transitioned an expired-pending record to expired.
            record = self.store.get(request_id)
            if record is None:
                return OperationResult(
                    operation="reject",
                    outcome="expired",
                    request_id=request_id,
                    current_status="expired",
                )
            return self._record_to_operation_result(
                record,
                operation="reject",
                outcome="expired",
            )

        return OperationResult(
            operation="reject",
            outcome="failed",
            request_id=request_id,
            failure_class="domain",
            reason=f"Unexpected store result: {result}",
        )

    def cleanup_expired_requests(self) -> int:
        """Bulk-expire overdue pending requests, delete their payloads; returns the count expired."""
        expired_ids = self.store.expire_overdue()
        for request_id in expired_ids:
            self._cleanup_payload(request_id)
        return len(expired_ids)

    # Internal mapping helpers.

    @staticmethod
    def _move_fields(record) -> Dict:
        """The Move half of a pending projection; all None for a single-path row.

        Always the same keys, so a consumer reads one shape and asks whether
        `destination_path` is set rather than whether a key exists.
        """
        move = record.move
        if move is None:
            return {
                "destination_path": None,
                "overwrite": None,
                "destination_was_present": None,
            }
        return {
            "destination_path": move.destination_path,
            "overwrite": move.overwrite,
            "destination_was_present": move.destination_was_present,
        }

    @classmethod
    def _record_to_pending_dict(cls, record) -> Dict:
        """Map a PendingWriteRecord to the legacy get_pending_requests dict."""
        return {
            "request_id": record.request_id,
            "status": record.status,
            "client_id": record.client_id,
            "action": record.action,
            "path": record.path,
            "created_at": record.created_at,
            "expires_at": record.expires_at,
            "preview": record.preview,
            "preview_truncated": record.preview_truncated,
            **cls._move_fields(record),
        }

    def _record_terminal_fields(
        self,
        record,
    ) -> Tuple[Optional[str], Optional[FailureClass]]:
        """Reconstruct terminal (reason, failure_class) from record.result_json.

        Rejected records carry ``{"reason": <str>}``; failed records carry
        ``{"error": <str>, "failed_at": <iso>, "failure_class": <str>}``.
        A failed record may also carry ``reason_code``: the specific
        refusal token. That token becomes the reconstructed reason; the
        human text stays in ``error``. Any other status yields (None, None).
        Tolerant: missing/malformed result_json yields (None, None) rather
        than raising. Legacy failed records without failure_class read as
        None; new records always carry it.
        """
        if record.status not in ("rejected", "failed"):
            return None, None

        try:
            payload = json.loads(record.result_json or "{}")
        except (json.JSONDecodeError, TypeError):
            return None, None
        if not isinstance(payload, dict):
            return None, None

        if record.status == "rejected":
            reason = payload.get("reason")
            return (reason if isinstance(reason, str) else None), None

        reason = payload.get("error")
        failure_class = payload.get("failure_class")
        reason_code = payload.get("reason_code")
        if isinstance(reason_code, str) and reason_code:
            reason = reason_code
        return (
            reason if isinstance(reason, str) else None,
            failure_class if failure_class in _CLOSED_FAILURE_CLASS else None,
        )

    def _record_to_operation_result(
        self,
        record,
        *,
        operation,
        outcome,
        failure_class=None,
        reason=None,
        details=None,
    ) -> OperationResult:
        """Mechanically map a PendingWriteRecord to OperationResult.

        Record enrichment only — callers decide operation/outcome/
        failure_class/reason/details semantically. Parses record.resolved_at
        (ISO string) to datetime; None stays None; a malformed string
        propagates ValueError as data corruption.
        """
        resolved_at_dt = None
        if record.resolved_at:
            resolved_at_dt = datetime.fromisoformat(record.resolved_at)

        return OperationResult(
            operation=operation,
            outcome=outcome,
            request_id=record.request_id,
            current_status=record.status,
            resolved_by=record.resolved_by,
            resolved_at=resolved_at_dt,
            reason=reason,
            failure_class=failure_class,
            details=details or {},
        )

    def _record_to_executor_event(self, record, current_client_root) -> Dict:
        """Build the dict shape WriteExecutor consumes from a record.

        WriteExecutor expects the legacy 'created_event' dict — this builds
        it from a PendingWriteRecord. payload_file is the absolute on-disk
        path (the Hub owns payload_dir; the executor reads it directly).
        """
        if record.payload_hash is not None:
            payload_file_abs = str(self.payload_dir / f"{record.request_id}.txt")
        else:
            payload_file_abs = None

        move = record.move
        return {
            "request_id": record.request_id,
            "client_id": record.client_id,
            "action": record.action,
            "path": record.path,
            "payload_file": payload_file_abs,
            "payload_hash": record.payload_hash,
            "payload_bytes": record.payload_bytes,
            "preview": record.preview,
            "target_pre_hash": record.target_pre_hash,
            "expires_at": record.expires_at,
            # Move endpoints as plain scalars. The executor rebuilds its own
            # plan object from these and then re-establishes every one of them
            # against the live filesystem -- they are what was APPROVED, never
            # state to act on. None for every other action.
            "destination_path": move.destination_path if move else None,
            "overwrite": move.overwrite if move else None,
            "destination_was_present": (
                move.destination_was_present if move else None
            ),
            "source_fingerprint": (
                astuple(move.source) if move else None
            ),
            "destination_fingerprint": (
                astuple(move.destination)
                if move is not None and move.destination is not None else None
            ),
            # Carrier for the validated current per-client root (== the
            # request-time snapshot the drift-gate just confirmed); the
            # WriteExecutor resolves the target path against this root.
            "current_client_root": current_client_root,
        }

    # Validation helpers (return ValidationOutcome, no exceptions).

    def _verify_payload_hash(self, record) -> ValidationOutcome:
        """Verify the on-disk payload file matches the recorded hash.

        Returns ValidationOutcome(ok) for payload-less actions (delete) or a
        hash match; failure_class='integrity' on mismatch. System errors
        (OSError/PermissionError on read) propagate as exceptions, not
        ValidationOutcome failures.
        """
        if record.payload_hash is None:
            return ValidationOutcome(status="ok")

        payload_file = self.payload_dir / f"{record.request_id}.txt"
        if not payload_file.exists():
            return ValidationOutcome(
                status="payload_modified",
                failure_class="integrity",
                reason="Payload hash mismatch (file modified)",
                details={
                    "expected": record.payload_hash,
                    "actual": None,
                    "payload_file": str(payload_file),
                },
            )

        actual = self._calculate_hash(payload_file)
        if actual != record.payload_hash:
            return ValidationOutcome(
                status="payload_modified",
                failure_class="integrity",
                reason="Payload hash mismatch (file modified)",
                details={
                    "expected": record.payload_hash,
                    "actual": actual,
                    "payload_file": str(payload_file),
                },
            )

        return ValidationOutcome(status="ok")

    # Private payload + hash helpers.

    def _calculate_hash(self, file_path: Path) -> str:
        """SHA256 of the payload FILE's bytes, format 'sha256:<hex>'.

        Verification side only. The creation side hashes the in-memory bytes
        (`_hash_bytes`) so nothing is certified by a re-read; this re-reads on
        purpose, because detecting on-disk tampering is the entire job.

        Keeps the 'sha256:<hex>' spelling deliberately. The target-identity
        token was unified to bare hex in M0 because approval and auto-execute
        had to share one check; payload_hash answers a different question
        (is the blob I am holding the blob I stored?), is persisted under that
        spelling, and had no second implementation to reconcile with.
        """
        sha256 = hashlib.sha256()
        with file_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"

    @staticmethod
    def _hash_bytes(payload: bytes) -> str:
        """SHA256 of payload bytes already in memory, format 'sha256:<hex>'.

        The creation-side twin of _calculate_hash, and deliberately NOT a
        re-read: a hash taken from the file just written certifies whatever the
        write did to the bytes, including a translation the caller never asked
        for. Same spelling, so the two compare directly in _verify_payload_hash.
        """
        return f"sha256:{hashlib.sha256(payload).hexdigest()}"

    def _cleanup_payload(self, request_id: str) -> None:
        """Delete temp payload file deterministically by request_id."""
        payload_file = self.payload_dir / f"{request_id}.txt"
        if payload_file.exists():
            try:
                payload_file.unlink()
            except Exception as e:
                warnings.warn(
                    f"Failed to cleanup payload {payload_file}: {e}", stacklevel=3
                )

    def _is_stale_approved(self, record) -> bool:
        """True if `record` is stranded at 'approved' past the injected grace.

        Staleness = now - resolved_at > stale_approved_grace_seconds. resolved_at
        is the approve-time stamp (set by store.approve on the pending->approved
        hop; preserved across later transitions) -- the IST seam, no new column.
        Returns False when: no grace was injected (projection disabled), the
        status is not 'approved', resolved_at is missing/malformed (a corrupt
        timestamp must never drive a projection), or the age is within grace.
        Pure read -- never mutates.
        """
        if self._stale_approved_grace_seconds is None:
            return False
        if record.status != "approved" or not record.resolved_at:
            return False
        try:
            resolved = datetime.fromisoformat(record.resolved_at)
        except (ValueError, TypeError):
            return False
        if resolved.tzinfo is None:
            resolved = resolved.replace(tzinfo=timezone.utc)
        age = self._now() - resolved
        return age > timedelta(seconds=self._stale_approved_grace_seconds)

    @staticmethod
    def _now() -> datetime:
        """Current UTC datetime."""
        return datetime.now(timezone.utc)
