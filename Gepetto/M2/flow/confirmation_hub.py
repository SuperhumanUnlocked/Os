# ---
# Header_Standard: "V1.4"
# Title: "Confirmation Hub - Pending Write Request Management"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ConfirmationHub"
# FilePath: "Gepetto/M2/flow/confirmation_hub.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Manages pending write/append/edit/delete requests with governance-grade
#   integrity. SQLite-backed state machine via SQLitePendingStore with
#   hash-verified payload integrity. Public API preserved (dict returns);
#   ApprovalResult enum mapped internally.
# DocID: "c4d5e6f7a8b9012345678901abcdef23"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""
Confirmation Hub - Pending Write Request Management

Manages the lifecycle of pending write/append/edit/delete operations with:
- SQLite-backed state machine via SQLitePendingStore (BL-05X)
- Payload integrity verification (SHA256 hash)
- Optional target pre-hash for race condition prevention
- Cleanup policy: every terminal-state record (rejected/expired/executed/
  failed) gets its payload file deleted
"""

from pathlib import Path
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
import uuid
import warnings
from typing import Optional, Dict, List, Tuple

from Gepetto.M2.flow.stores.pending_store import (
    ApprovalResult,
    PendingWriteRequest,
)
from Gepetto.M2.flow.stores.sqlite_pending_store import SQLitePendingStore
from Gepetto.M2.flow.validation_outcome import ValidationOutcome
from Gepetto.M2.flow.operation_result import FailureClass, OperationResult


# --- BL-060 AP-4a: ConfirmationHub drift-gate reject reasons ------------------
# AI orientation. Three reasons cover "the per-client workspace root is not in
# a state where this pending write may execute". They live in DIFFERENT layers
# and are intentionally NOT unified into one string:
#   rejected_workspace_change  (EC, access_service) -- PROACTIVE pending
#       rejection during the per-client root-change sweep (push, change-time).
#   client_root_changed        (Hub, here)          -- APPROVAL-TIME snapshot
#       mismatch: the request-time root no longer equals the current root
#       (pull, defensive backstop).
#   client_root_unverifiable   (Hub, here)          -- no comparison value:
#       a legacy row with a NULL snapshot, or no current root supplied at
#       approval.
# The Hub MUST NOT import the EC constant -- that would create a Hub->EC import
# the layering forbids. Complementary reasons across layers, not one
# single-string truth to merge (sigma-pivot: no consumer distinguishes-then-
# unifies them yet; revisit only when an Epoptis event contract needs it).
CLIENT_ROOT_CHANGED_REASON = "client_root_changed"
CLIENT_ROOT_UNVERIFIABLE_REASON = "client_root_unverifiable"


def _normalize_root(root: str) -> str:
    """Lexical root normalisation for the drift-gate string compare.

    normcase + normpath only -- purely lexical, NO filesystem access and NO
    PathResolver (the Hub stays M2-only). Removes false-positive
    client_root_changed from cosmetic differences (slash direction, case on
    Windows, trailing separator); a genuine root change still compares unequal.
    """
    return os.path.normcase(os.path.normpath(root))


class ConfirmationHub:
    """
    Manages pending write/append/edit/delete requests with governance-grade
    integrity.

    SQLite-backed state machine (via SQLitePendingStore) with payload-hash
    verification. Public methods return dicts in the legacy shape — the
    underlying ApprovalResult enum is mapped to {"status": "success"|"error",
    "reason": ...} so callers (HTTP/MCP adapters) need no changes in this BL.
    BL-05Y will replace dict-returns with structured OperationResult.
    """

    def __init__(self,
                 db_file: Path,
                 payload_dir: Path,
                 workspace_root: Path,
                 config: dict,
                 write_executor):  # WriteExecutor instance
        """
        Initialize ConfirmationHub.

        Args:
            db_file: Path to access.db (SQLite); pending_writes table
                provisioned via Persistence Framework migration
                002_pending_writes.sql.
            payload_dir: Directory for temp payload files.
            workspace_root: Workspace root for validation.
            config: Service configuration (timeout etc.).
            write_executor: WriteExecutor instance.
        """
        self.db_file = db_file
        self.payload_dir = payload_dir
        self.workspace_root = workspace_root
        # Defensive config loading with fallback default
        confirmations_config = config.get('confirmations', {})
        self.timeout_minutes = confirmations_config.get('default_timeout_minutes', 60)
        self.write_executor = write_executor

        # Ensure payload directory exists
        self.payload_dir.mkdir(parents=True, exist_ok=True)

        # SQLite-backed pending store
        self.store = SQLitePendingStore(db_file)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create_request(self,
                       client_id: str,
                       action: str,
                       path: str,
                       content: Optional[str],
                       target_pre_hash: Optional[str] = None,
                       *,
                       client_root_at_request: str) -> str:
        """
        Create a pending write/append/edit/delete request.

        Args:
            client_id: Client requesting the operation
            action: "write", "append", "edit", or "delete"
            path: Target path (workspace-relative)
            content: Payload content (None for delete)
            target_pre_hash: Optional hash of current target file
            client_root_at_request: Per-client workspace root at request time
                (BL-060 AP-4a). Snapshot for the approval-time drift-gate;
                keyword-only and required — every caller must supply it.

        Returns:
            request_id

        Process:
            1. Generate request_id
            2. Store content in temp file (payload_dir/<request_id>.txt)
            3. Calculate payload_hash
            4. Generate preview (first 200 chars)
            5. Insert pending_writes row via store.create()
        """
        request_id = f"req_{uuid.uuid4().hex[:12]}"

        # Store payload in temp file (only if content provided)
        if content is not None:
            payload_file = self.payload_dir / f"{request_id}.txt"
            payload_file.write_text(content, encoding='utf-8')
            payload_hash = self._calculate_hash(payload_file)
            preview = content[:200] if len(content) > 200 else content
            payload_bytes = len(content.encode('utf-8'))
        else:
            payload_hash = None
            preview = None
            payload_bytes = 0

        # Timestamps (UTC ISO-8601)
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
            target_pre_hash=target_pre_hash,
            created_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            client_root_at_request=client_root_at_request,
        ))

        return request_id

    def get_pending_requests(self, client_id: Optional[str] = None) -> List[Dict]:
        """
        List pending requests (status == 'pending').

        Args:
            client_id: Optional filter by client

        Returns:
            List of request dicts with current state. Empty list if none.
        """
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
        record.result_json via the _record_terminal_fields helper (BL-05Y
        AP-4b Revision F); the helper is tolerant of malformed/missing
        JSON and yields (None, None) in those cases.

        Used by HTTP Ops endpoints to get requesting_client_id for the
        Actor≠Actor gate. Adapter-level diagnostics (payload_hash, paths,
        etc.) live in details when present.

        Args:
            request_id: Request ID to retrieve

        Returns:
            OperationResult. operation="get" always; outcome is set only for
            terminal states.
        """
        record = self.store.get(request_id)
        if record is None:
            return OperationResult(
                operation="get",
                outcome="not_found",
                request_id=request_id,
            )

        # Outcome is terminal-only on the Read-Path. Pending/approved records
        # are not yet terminal — the operation has no outcome yet (BL-05Y AP-4b
        # Revision F clarification). For terminal states, outcome mirrors
        # current_status. Unknown statuses fall through to "failed" defensively.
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
            },
        )

    def approve_request(self, request_id: str, approved_by: str = "admin", *, current_client_root: str) -> OperationResult:
        """
        Approve and execute a pending request.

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

        BL-05X TQ-3 ordering (AP-2b correction): store.approve runs FIRST,
        then validation. This ensures hash-mismatch and path-validation failures
        terminate the record via store.mark_failed (terminal status "failed"),
        not via store.reject on a pending record. See concept v1.6 §5.1.

        Process:
            1. Fetch record. Missing → not_found.
            2. store.approve(...) atomically transitions pending → approved
               (or returns NOT_PENDING / EXPIRED / NOT_FOUND).
            3. _verify_payload_hash. Failure → store.mark_failed,
               cleanup payload, return outcome=failed/integrity.
            4. _verify_target_pre_hash. Failure → store.mark_failed,
               cleanup payload, return outcome=failed (integrity or domain
               per ValidationOutcome.failure_class).
            5. WriteExecutor.execute(). Success → store.mark_executed +
               cleanup payload, return outcome=executed. Failure →
               store.mark_failed + cleanup payload, return outcome=failed/domain.
        """
        # 1. Fetch record (cheap not_found check before touching store.approve)
        record = self.store.get(request_id)
        if record is None:
            return OperationResult(
                operation="approve",
                outcome="not_found",
                request_id=request_id,
            )

        # 1b. AP-4a drift-gate (BL-060 §3.3) -- runs BEFORE store.approve so a
        #     boundary drift is a deterministic REJECTION (status 'rejected',
        #     not 'failed'): a request whose per-client root moved since
        #     creation was never valid to approve. Lexical-normalised string
        #     compare only -- no PathResolver, no filesystem, no EC import (the
        #     Hub stays M2-only). Rare in normal operation (the EC root-change
        #     sweep proactively rejects pendings at change-time with
        #     'rejected_workspace_change'); this is the approval-time backstop
        #     plus the sole path for the legacy/unverifiable case. Reuses
        #     reject_request: the approve attempt deterministically results in
        #     a rejection; consumers key on outcome='rejected', not operation
        #     (which is 'reject' here). No inline store.reject/cleanup dup.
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

        # 2. Atomic transition pending → approved (BL-05X TQ-3: approve FIRST)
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
            # Defensive: any other unexpected enum value
            return OperationResult(
                operation="approve",
                outcome="failed",
                request_id=request_id,
                failure_class="domain",
                reason=f"Unexpected store result: {approve_result}",
            )

        # 3. Validate payload hash (record now in 'approved' state)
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

        # 4. Validate target pre-hash + path domain validation
        target_check = self._verify_target_pre_hash(record)
        if not target_check.ok:
            self.store.mark_failed(
                request_id,
                error=target_check.reason or "target_or_path_invalid",
                failure_class=target_check.failure_class,
            )
            self._cleanup_payload(request_id)
            return OperationResult(
                operation="approve",
                outcome="failed",
                request_id=request_id,
                current_status="failed",
                failure_class=target_check.failure_class,
                reason=target_check.reason,
                details=dict(target_check.details),
            )

        # 5. Execute via WriteExecutor
        created_event = self._record_to_executor_event(record, current_client_root)
        result = self.write_executor.execute(created_event)

        if result.get("status") == "success":
            executed_details = {
                "written_bytes": result.get("bytes_written") or result.get("bytes_deleted") or 0,
                "target_hash_after": result.get("target_hash_after"),
                "executor_status": "success",
            }
            self.store.mark_executed(request_id, executed_details)
            self._cleanup_payload(request_id)
            # Re-read record to surface accurate resolved_by/_at on the result.
            # Symmetric to the reject_request SUCCESS path: the store is the
            # single source of truth for terminal-state diagnostics, including
            # the actual approving actor passed via store.approve(resolved_by=).
            # (BL-05Y AP-4a IST-Revision D: Hub-API truth-flow symmetry.)
            fresh = self.store.get(request_id)
            if fresh is None:
                # Should not happen post-mark_executed; defensive fallback.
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

        # Executor reported failure (domain-level: business logic refused write)
        executor_reason = str(
            result.get("reason") or result.get("error") or "execution_failed"
        )
        self.store.mark_failed(
            request_id,
            error=executor_reason,
            failure_class="domain",
        )
        self._cleanup_payload(request_id)
        # Re-read record for resolved_by/_at on the failed-terminal result.
        fresh = self.store.get(request_id)
        failed_details = {
            "executor_status": result.get("status"),
            "executor_reason": executor_reason,
        }
        if fresh is None:
            # Defensive fallback.
            return OperationResult(
                operation="approve",
                outcome="failed",
                request_id=request_id,
                current_status="failed",
                failure_class="domain",
                reason=executor_reason,
                details=failed_details,
            )
        return self._record_to_operation_result(
            fresh,
            operation="approve",
            outcome="failed",
            failure_class="domain",
            reason=executor_reason,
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

        Args:
            request_id: Request ID to reject
            reason: Optional rejection reason
            rejected_by: Client identifier of the rejecting actor.
                Default "admin" preserved for backwards compatibility;
                HTTP/MCP adapters should pass the actual approving client_id
                so OperationResult.resolved_by reflects truth, not a hardcoded
                placeholder. (BL-05Y AP-4a IST-Revision D.)

        Returns:
            OperationResult. operation="reject".
            On SUCCESS: outcome="rejected", current_status="rejected".
            On NOT_FOUND: outcome="not_found", current_status=None.
            On NOT_PENDING: outcome="not_pending" with current_status + resolved_by/_at
                from a follow-up store.get() (so race-lost callers see who won).
                If the record vanished between transition and get: outcome="not_found".
            On EXPIRED: outcome="expired", current_status="expired".

        Process:
            1. store.reject(...) — transitions pending → rejected (atomic)
            2. Cleanup payload file on SUCCESS
            3. Map ApprovalResult to OperationResult
        """
        result = self.store.reject(
            request_id,
            resolved_by=rejected_by,
            reason=reason,
        )

        if result is ApprovalResult.SUCCESS:
            self._cleanup_payload(request_id)
            # Re-read record to surface accurate current_status + resolved_*.
            record = self.store.get(request_id)
            if record is None:
                # Should not happen post-SUCCESS; defensive fallback.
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

        # Defensive: NOT_APPROVED should never come back from store.reject
        return OperationResult(
            operation="reject",
            outcome="failed",
            request_id=request_id,
            failure_class="domain",
            reason=f"Unexpected store result: {result}",
        )

    def cleanup_expired_requests(self) -> int:
        """
        Bulk-expire overdue pending requests and clean up their payloads.

        Returns:
            Number of requests expired by this call.

        Process:
            1. store.expire_overdue() — bulk transitions pending → expired
            2. For each expired request_id, delete the payload file
        """
        expired_ids = self.store.expire_overdue()
        for request_id in expired_ids:
            self._cleanup_payload(request_id)
        return len(expired_ids)

    # ------------------------------------------------------------------
    # Internal mapping helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _record_to_pending_dict(record) -> Dict:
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
        }

    @staticmethod
    def _record_to_detail_dict(record) -> Dict:
        """Map a PendingWriteRecord to the legacy get_request dict."""
        return {
            "request_id": record.request_id,
            "status": record.status,
            "client_id": record.client_id,
            "action": record.action,
            "path": record.path,
            "payload_hash": record.payload_hash,
            "target_pre_hash": record.target_pre_hash,
            "created_at": record.created_at,
            "expires_at": record.expires_at,
            "payload_bytes": record.payload_bytes,
        }

    def _record_terminal_fields(
        self,
        record,
    ) -> Tuple[Optional[str], Optional[FailureClass]]:
        """Reconstruct terminal (reason, failure_class) from record.result_json.

        BL-05Y AP-4b Revision F: the Read-Path must surface what the Write-Path
        produced. Rejected records carry ``{"reason": <str>}``; failed records
        carry ``{"error": <str>, "failed_at": <iso>, "failure_class": <str>}``.
        For any other status (pending/approved/executed/expired) both fields
        are None.

        Read-Path is tolerant: missing/malformed ``result_json`` yields
        ``(None, None)`` rather than raising. Pre-AP-4b legacy ``failed``
        records lack ``failure_class`` in the persisted JSON; they read as
        ``failure_class=None``. New records always carry it (Store contract).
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

        # status == "failed"
        reason = payload.get("error")
        failure_class = payload.get("failure_class")
        return (
            reason if isinstance(reason, str) else None,
            failure_class if failure_class in ("domain", "integrity") else None,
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

        Mechanical record enrichment only — callers decide operation, outcome,
        failure_class, reason and details semantically. This helper just
        copies record fields and parses ISO-string timestamps to datetime.

        Parses record.resolved_at (ISO string from store) to datetime via
        datetime.fromisoformat(). A None resolved_at stays None. A malformed
        ISO string propagates ValueError as system/data corruption per §5.1.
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
        it from a PendingWriteRecord. payload_file is set to the on-disk
        path; WriteExecutor reads it from there.
        """
        if record.payload_hash is not None:
            payload_file_rel = str(
                (self.payload_dir / f"{record.request_id}.txt").relative_to(
                    self.workspace_root.parent
                )
            )
        else:
            payload_file_rel = None

        return {
            "request_id": record.request_id,
            "client_id": record.client_id,
            "action": record.action,
            "path": record.path,
            "payload_file": payload_file_rel,
            "payload_hash": record.payload_hash,
            "payload_bytes": record.payload_bytes,
            "preview": record.preview,
            "target_pre_hash": record.target_pre_hash,
            "expires_at": record.expires_at,
            # BL-060 AP-4a carrier: the validated current per-client root
            # (== the request-time snapshot, the drift-gate just confirmed it).
            # Additive -- the still-stateful WriteExecutor ignores this until
            # AP-4b makes it resolve the target path against this root.
            "current_client_root": current_client_root,
        }

    # ------------------------------------------------------------------
    # Validation helpers (AP-2b — return ValidationOutcome, no exceptions)
    # ------------------------------------------------------------------

    def _verify_payload_hash(self, record) -> ValidationOutcome:
        """Verify the on-disk payload file matches the recorded hash.

        Returns ValidationOutcome(ok) for payload-less actions (delete) or
        when the hash matches. Returns failure with failure_class='integrity'
        on mismatch.

        System errors (OSError, PermissionError on file read) propagate as
        Python exceptions per concept v1.6 §5.1 — they are not converted
        into ValidationOutcome failures.
        """
        # Payload-less actions (delete) have no hash to verify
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

    def _verify_target_pre_hash(self, record) -> ValidationOutcome:
        """Verify the target file (if recorded) matches the recorded pre-hash.

        Three sub-cases:
        - No target_pre_hash recorded → ok (no check requested)
        - Path validation fails on domain grounds → path_invalid (domain)
        - Target file absent at approve time → ok (race window between
          record-time and approve-time; recorded behaviour preserved)
        - Hash mismatch → target_modified (integrity)

        System errors (OSError on file read) propagate as Python exceptions.
        Path-validation exceptions are caught and classified as domain-level
        path_invalid; OSError-type exceptions from os.path internals are
        NOT caught (they propagate to HTTP 500 path per concept §5.1).
        """
        if not record.target_pre_hash:
            return ValidationOutcome(status="ok")

        # Domain path validation — validate_and_resolve_path raises on
        # workspace-boundary violations; we classify those as path_invalid.
        try:
            from Gepetto.EC.file_service.file_ops import FileOperations
            file_ops = FileOperations(self.workspace_root)
            target_path = file_ops.validate_and_resolve_path(record.path)
        except (OSError, PermissionError):
            # System-level path errors propagate — per §5.1
            raise
        except Exception as e:
            return ValidationOutcome(
                status="path_invalid",
                failure_class="domain",
                reason=f"Path validation failed: {e}",
                details={"path": record.path},
            )

        if not target_path.exists():
            # Race window: target was present when recorded, gone by approve.
            # Recorded behaviour preserves this as ok (proceed with write).
            return ValidationOutcome(status="ok")

        actual = self._calculate_hash(target_path)
        if actual != record.target_pre_hash:
            return ValidationOutcome(
                status="target_modified",
                failure_class="integrity",
                reason="Target file changed since request (retry with new request)",
                details={
                    "expected": record.target_pre_hash,
                    "actual": actual,
                    "path": str(target_path),
                },
            )

        return ValidationOutcome(status="ok")

    # ------------------------------------------------------------------
    # Private payload + hash helpers (unchanged from legacy)
    # ------------------------------------------------------------------

    def _calculate_hash(self, file_path: Path) -> str:
        """SHA256 hash of file content, format 'sha256:<hex>'."""
        sha256 = hashlib.sha256()
        with file_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"

    def _verify_hash(self, file_path: Path, expected_hash: str) -> bool:
        """Verify file hash matches expected."""
        if not file_path.exists():
            return False
        return self._calculate_hash(file_path) == expected_hash

    def _cleanup_payload(self, request_id: str) -> None:
        """Delete temp payload file deterministically by request_id."""
        payload_file = self.payload_dir / f"{request_id}.txt"
        if payload_file.exists():
            try:
                payload_file.unlink()
            except Exception as e:
                warnings.warn(f"Failed to cleanup payload {payload_file}: {e}")

    @staticmethod
    def _now() -> datetime:
        """Current UTC datetime."""
        return datetime.now(timezone.utc)
