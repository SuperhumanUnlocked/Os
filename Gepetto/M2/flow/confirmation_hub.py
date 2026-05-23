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
import uuid
import warnings
from typing import Optional, Dict, List

from Gepetto.M2.flow.stores.pending_store import (
    ApprovalResult,
    PendingWriteRequest,
)
from Gepetto.M2.flow.stores.sqlite_pending_store import SQLitePendingStore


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

    def reload(self) -> None:
        """No-op stub retained for HTTP/MCP adapter call-site compatibility.

        Pre-BL-05X this method reloaded JSONL-backed state into the in-memory
        dict. With SQLite as the single source of truth and lazy-expire on
        every list_active() call, no reload is needed. The HTTP and MCP
        adapter call sites (http_endpoints_ops_pending.py and
        mcp_adapter.py) are removed in AP-7; this method itself is removed
        in AP-8.
        """
        return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create_request(self,
                       client_id: str,
                       action: str,
                       path: str,
                       content: Optional[str],
                       target_pre_hash: Optional[str] = None) -> str:
        """
        Create a pending write/append/edit/delete request.

        Args:
            client_id: Client requesting the operation
            action: "write", "append", "edit", or "delete"
            path: Target path (workspace-relative)
            content: Payload content (None for delete)
            target_pre_hash: Optional hash of current target file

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

    def get_request(self, request_id: str) -> Optional[Dict]:
        """
        Get a single request by ID.

        Returns metadata without payload content (for Ops API).
        Used by HTTP Ops endpoints to get requesting_client_id for the
        Actor≠Actor gate.

        Args:
            request_id: Request ID to retrieve

        Returns:
            Request dict with metadata (no payload content)
            None if request not found
        """
        record = self.store.get(request_id)
        if record is None:
            return None
        return self._record_to_detail_dict(record)

    def approve_request(self, request_id: str, approved_by: str = "admin") -> Dict:
        """
        Approve and execute a pending request.

        Args:
            request_id: Request ID to approve
            approved_by: Who approved (for audit)

        Returns:
            {"status": "success", "result": {...}}  on success
            {"status": "error", "reason": "..."}    on any failure

        Process:
            1. Fetch record from store; verify it exists and is pending
            2. Verify payload_hash (payload file unchanged?)
            3. Optional: Verify target_pre_hash (target file unchanged?)
            4. store.approve(...) — transitions pending → approved
               (atomic, expiry-aware)
            5. WriteExecutor.execute()
            6. store.mark_executed(...) or store.mark_failed(...)
            7. Cleanup payload on terminal state

        Integrity checks (return error BEFORE store.approve):
            - payload_hash mismatch → reason="payload_modified", payload cleaned
            - target_pre_hash mismatch → reason="target_modified", payload cleaned
              (BL-05X behavioural drift: legacy kept payload "for retry"; no
              retry workflow exists, so payload is cleaned for symmetry.)
        """
        record = self.store.get(request_id)
        if record is None:
            return {"status": "error", "reason": f"Request not found: {request_id}"}
        if record.status != "pending":
            return {"status": "error", "reason": f"Request not pending: {record.status}"}

        # Verify payload integrity (skip for payload-less actions like delete)
        if record.payload_hash is not None:
            payload_file = self.payload_dir / f"{request_id}.txt"
            if not self._verify_hash(payload_file, record.payload_hash):
                # Payload modified → reject via store, cleanup payload
                self.store.reject(
                    request_id,
                    resolved_by="system",
                    reason="payload_modified",
                )
                self._cleanup_payload(request_id)
                return {"status": "error", "reason": "Payload hash mismatch (file modified)"}

        # Optional: Verify target integrity
        if record.target_pre_hash:
            # Validate path first (CRITICAL!)
            try:
                from Gepetto.EC.file_service.file_ops import FileOperations
                file_ops = FileOperations(self.workspace_root)
                target_path = file_ops.validate_and_resolve_path(record.path)
            except Exception as e:
                return {"status": "error", "reason": f"Path validation failed: {e}"}

            if target_path.exists():
                if not self._verify_hash(target_path, record.target_pre_hash):
                    # Target modified → reject via store, cleanup payload
                    # (BL-05X behavioural drift, see method docstring)
                    self.store.reject(
                        request_id,
                        resolved_by="system",
                        reason="target_modified",
                    )
                    self._cleanup_payload(request_id)
                    return {"status": "error", "reason": "Target file changed since request (retry with new request)"}

        # Transition pending → approved (atomic, expiry-aware)
        approve_result = self.store.approve(request_id, resolved_by=approved_by)
        if approve_result is not ApprovalResult.SUCCESS:
            return self._map_failure(approve_result, request_id, action="approve")

        # Execute the operation. WriteExecutor consumes the same dict shape
        # that the legacy 'created_event' carried; build it from the record.
        created_event = self._record_to_executor_event(record)
        result = self.write_executor.execute(created_event)

        if result.get("status") == "success":
            details = {
                "written_bytes": result.get("bytes_written") or result.get("bytes_deleted") or 0,
                "target_hash_after": result.get("target_hash_after"),
                "result": result,
            }
            self.store.mark_executed(request_id, details)
            # Cleanup payload on success
            self._cleanup_payload(request_id)
            return {"status": "success", "result": result}
        else:
            self.store.mark_failed(
                request_id,
                error=str(result.get("reason") or result.get("error") or "execution_failed"),
            )
            # Cleanup payload on failed execution too (BL-05X TQ-3 contract)
            self._cleanup_payload(request_id)
            return {"status": "error", "result": result}

    def reject_request(self, request_id: str, reason: Optional[str] = None) -> Dict:
        """
        Reject a pending request.

        Args:
            request_id: Request ID to reject
            reason: Optional rejection reason

        Returns:
            {"status": "success"} on success
            {"status": "error", "reason": "..."} on failure

        Process:
            1. store.reject(...) — transitions pending → rejected (atomic)
            2. Cleanup payload file
        """
        result = self.store.reject(
            request_id,
            resolved_by="admin",
            reason=reason,
        )
        if result is not ApprovalResult.SUCCESS:
            return self._map_failure(result, request_id, action="reject")

        self._cleanup_payload(request_id)
        return {"status": "success"}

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
    def _map_failure(result: ApprovalResult, request_id: str, *, action: str) -> Dict:
        """Map non-SUCCESS ApprovalResult into the legacy dict-error shape.

        The legacy reason strings are preserved for HTTP/MCP-callsite
        compatibility. BL-05Y will replace this with OperationResult.
        """
        if result is ApprovalResult.NOT_FOUND:
            return {"status": "error", "reason": f"Request not found: {request_id}"}
        if result is ApprovalResult.NOT_PENDING:
            return {"status": "error", "reason": f"Request not pending: {request_id}"}
        if result is ApprovalResult.NOT_APPROVED:
            return {"status": "error", "reason": f"Request not approved: {request_id}"}
        if result is ApprovalResult.EXPIRED:
            return {"status": "error", "reason": f"Request expired: {request_id}"}
        # Defensive fallback (should never happen)
        return {"status": "error", "reason": f"{action} failed: {result}"}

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

    def _record_to_executor_event(self, record) -> Dict:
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
        }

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
