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
#   Manages pending write/append requests with governance-grade integrity.
#   Event-based state machine with append-only JSONL persistence and hash verification.
# DocID: "c4d5e6f7a8b9012345678901abcdef23"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""
Confirmation Hub - Pending Write Request Management

Manages the lifecycle of pending write/append operations with:
- Event-based JSONL persistence (append-only, restart-safe)
- Payload integrity verification (SHA256 hash)
- Optional target pre-hash for race condition prevention
- Cleanup policies: success → delete payload, error → keep for debug
- State machine with invalid sequence detection
"""

from pathlib import Path
from datetime import datetime, timezone, timedelta
import json
import hashlib
from typing import Optional, Dict, List
import warnings


class ConfirmationHub:
    """
    Manages pending write/append requests with governance-grade integrity.
    
    Event-based state machine with append-only JSONL persistence.
    Orchestrates WriteExecutor for approved operations.
    """
    
    def __init__(self,
                 queue_file: Path,
                 payload_dir: Path,
                 workspace_root: Path,
                 config: dict,
                 write_executor,  # WriteExecutor instance
                 audit_logger):   # AuditLogger instance
        """
        Initialize ConfirmationHub.
        
        Args:
            queue_file: Path to pending_queue.jsonl
            payload_dir: Directory for temp payload files
            workspace_root: Workspace root for validation
            config: Service configuration (timeout etc.)
            write_executor: WriteExecutor instance
            audit_logger: AuditLogger instance
        """
        self.queue_file = queue_file
        self.payload_dir = payload_dir
        self.workspace_root = workspace_root
        # Defensive config loading with fallback default
        confirmations_config = config.get('confirmations', {})
        self.timeout_minutes = confirmations_config.get('default_timeout_minutes', 60)
        self.write_executor = write_executor
        self.audit = audit_logger
        
        # Ensure directories exist
        self.payload_dir.mkdir(parents=True, exist_ok=True)
        self.queue_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Load current state from JSONL events
        self.state = self._load_queue()
    
    def reload(self):
        """
        Reload pending requests from JSONL (hot-reload for multi-process scenarios).
        
        Use when:
        - HTTP adapter needs fresh state after MCP created requests
        - Before approve/reject to ensure latest state
        
        NOTE: MCP and HTTP adapter run in separate processes.
        Reload ensures JSONL-backed pending state is fresh.
        
        Design: Fail-soft (returns empty state on error, no exception).
        """
        try:
            self.state = self._load_queue()
        except Exception as e:
            # Fail-soft: Log warning, reset to empty state
            warnings.warn(f"Failed to reload pending queue: {e}")
            self.state = {}
    
    def create_request(self,
                      client_id: str,
                      action: str,
                      path: str,
                      content: Optional[str],
                      target_pre_hash: Optional[str] = None) -> str:
        """
        Create a pending write/append request.
        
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
            2. Store content in temp file (payload_dir/request_id.txt)
            3. Calculate payload_hash
            4. Generate preview (first 200 chars)
            5. Write "created" event to JSONL
            6. Update in-memory state
        """
        import uuid
        request_id = f"req_{uuid.uuid4().hex[:12]}"
        
        # Store payload in temp file (only if content provided)
        if content is not None:
            payload_file = self.payload_dir / f"{request_id}.txt"
            payload_file.write_text(content, encoding='utf-8')
            payload_hash = self._calculate_hash(payload_file)
            preview = content[:200] if len(content) > 200 else content
            payload_bytes = len(content.encode('utf-8'))
            payload_file_rel = str(payload_file.relative_to(self.workspace_root.parent))
        else:
            payload_file = None
            payload_hash = None
            preview = None
            payload_bytes = 0
            payload_file_rel = None
        
        # Calculate expiry
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(minutes=self.timeout_minutes)
        
        # Write "created" event
        event = {
            "event": "created",
            "request_id": request_id,
            "timestamp": now.isoformat(),
            "client_id": client_id,
            "action": action,
            "path": path,
            "payload_file": payload_file_rel,
            "payload_hash": payload_hash,
            "payload_bytes": payload_bytes,
            "preview": preview,
            "target_pre_hash": target_pre_hash,
            "expires_at": expires_at.isoformat()
        }
        
        self._write_event(event)
        
        # Update state
        self.state[request_id] = {
            "status": "pending",
            "created_event": event
        }
        
        return request_id
    
    def get_pending_requests(self, client_id: Optional[str] = None) -> List[Dict]:
        """
        List pending requests.
        
        Args:
            client_id: Optional filter by client
        
        Returns:
            List of request dicts with current state
        """
        requests = []
        
        for request_id, request_state in self.state.items():
            if request_state["status"] != "pending":
                continue
            
            created = request_state["created_event"]
            
            if client_id and created["client_id"] != client_id:
                continue
            
            requests.append({
                "request_id": request_id,
                "status": "pending",
                "client_id": created["client_id"],
                "action": created["action"],
                "path": created["path"],
                "created_at": created["timestamp"],
                "expires_at": created["expires_at"],
                "preview": created["preview"]
            })
        
        return requests
    
    def get_request(self, request_id: str) -> Optional[Dict]:
        """
        Get a single pending request by ID.
        
        Returns metadata without payload content (for Ops API).
        Used by HTTP Ops endpoints to get requesting_client_id for Actor≠Actor gate.
        
        Args:
            request_id: Request ID to retrieve
        
        Returns:
            Request dict with metadata (no payload content)
            None if request not found
        """
        if request_id not in self.state:
            return None
        
        request = self.state[request_id]
        created = request["created_event"]
        
        return {
            "request_id": request_id,
            "status": request["status"],
            "client_id": created["client_id"],  # requesting_client_id for gate
            "action": created["action"],
            "path": created["path"],
            "payload_hash": created["payload_hash"],
            "target_pre_hash": created.get("target_pre_hash"),
            "created_at": created["timestamp"],
            "expires_at": created["expires_at"],
            "payload_bytes": created["payload_bytes"]
        }
    
    def approve_request(self, request_id: str, approved_by: str = "admin") -> Dict:
        """
        Approve and execute a pending request.
        
        Args:
            request_id: Request ID to approve
            approved_by: Who approved (for audit)
        
        Returns:
            {"status": "success"/"error", "result": {...}}
        
        Process:
            1. Load request from state
            2. Verify status == pending
            3. Verify payload_hash (payload file unchanged?)
            4. Optional: Verify target_pre_hash (target file unchanged?)
            5. Execute operation via WriteExecutor
            6. Write events AFTER execution:
               - success: approved + executed, cleanup payload
               - error: execution_failed, KEEP payload for debug
        
        Integrity Checks:
            - payload_hash mismatch → reject, reason="payload_modified"
            - target_pre_hash mismatch → reject, reason="target_modified"
        """
        if request_id not in self.state:
            return {"status": "error", "reason": f"Request not found: {request_id}"}
        
        request = self.state[request_id]
        
        if request["status"] != "pending":
            return {"status": "error", "reason": f"Request not pending: {request['status']}"}
        
        created = request["created_event"]
        
        # Verify payload integrity (skip for payload-less actions like delete)
        if created["payload_file"] is not None:
            payload_file = Path(created["payload_file"])
            if not payload_file.is_absolute():
                payload_file = self.workspace_root.parent / payload_file
            
            expected_hash = created["payload_hash"]
            
            if not self._verify_hash(payload_file, expected_hash):
                # Payload modified → reject
                self._write_event({
                    "event": "rejected",
                    "request_id": request_id,
                    "timestamp": self._now().isoformat(),
                    "reason": "payload_modified",
                    "rejected_by": "system"
                })
                self.state[request_id]["status"] = "rejected"
                self.state[request_id]["reason"] = "payload_modified"
                self._cleanup_payload(request_id)
                
                return {"status": "error", "reason": "Payload hash mismatch (file modified)"}
        
        # Optional: Verify target integrity
        target_pre_hash = created.get("target_pre_hash")
        if target_pre_hash:
            # Validate path first (CRITICAL!)
            try:
                from Gepetto.EC.file_service.file_ops import FileOperations
                file_ops = FileOperations(self.workspace_root)
                target_path = file_ops.validate_and_resolve_path(created["path"])
            except Exception as e:
                return {"status": "error", "reason": f"Path validation failed: {e}"}
            
            if target_path.exists():
                if not self._verify_hash(target_path, target_pre_hash):
                    # Target modified → reject (but keep payload for retry)
                    self._write_event({
                        "event": "rejected",
                        "request_id": request_id,
                        "timestamp": self._now().isoformat(),
                        "reason": "target_modified",
                        "rejected_by": "system"
                    })
                    self.state[request_id]["status"] = "rejected"
                    self.state[request_id]["reason"] = "target_modified"
                    # Payload NOT cleaned (for retry)
                    
                    return {"status": "error", "reason": "Target file changed since request (retry with new request)"}
        
        # Execute operation
        result = self.write_executor.execute(created)
        
        # Write events AFTER execution (atomicity!)
        now = self._now()
        
        if result["status"] == "success":
            # Success: approved + executed
            self._write_event({
                "event": "approved",
                "request_id": request_id,
                "timestamp": now.isoformat(),
                "approved_by": approved_by
            })
            self._write_event({
                "event": "executed",
                "request_id": request_id,
                "timestamp": now.isoformat(),
                "result": result
            })
            
            # Update state
            self.state[request_id]["status"] = "executed"
            self.state[request_id]["result"] = result
            
            # Cleanup payload only on success
            self._cleanup_payload(request_id)
            
            # Audit log (SYNC!)
            self.audit.log_sync(
                client_id=created["client_id"],
                action=created["action"],
                path=created["path"],
                result="executed",
                request_id=request_id,
                bytes_written=result.get("bytes_written")
            )
            
            return {"status": "success", "result": result}
        
        else:
            # Execution failed
            self._write_event({
                "event": "execution_failed",
                "request_id": request_id,
                "timestamp": now.isoformat(),
                "approved_by": approved_by,
                "result": result
            })
            
            # Update state
            self.state[request_id]["status"] = "execution_failed"
            self.state[request_id]["result"] = result
            
            # Payload NOT cleaned (for debug/retry)
            
            # Audit log (SYNC!)
            self.audit.log_sync(
                client_id=created["client_id"],
                action=created["action"],
                path=created["path"],
                result="execution_failed",
                request_id=request_id,
                error=result.get("error")
            )
            
            return {"status": "error", "result": result}
    
    def reject_request(self, request_id: str, reason: Optional[str] = None) -> Dict:
        """
        Reject a pending request.
        
        Args:
            request_id: Request ID to reject
            reason: Optional rejection reason
        
        Returns:
            {"status": "success"/"error"}
        
        Process:
            1. Write "rejected" event
            2. Cleanup payload file
            3. Update state
        """
        if request_id not in self.state:
            return {"status": "error", "reason": f"Request not found: {request_id}"}
        
        request = self.state[request_id]
        
        if request["status"] != "pending":
            return {"status": "error", "reason": f"Request not pending: {request['status']}"}
        
        # Write "rejected" event
        self._write_event({
            "event": "rejected",
            "request_id": request_id,
            "timestamp": self._now().isoformat(),
            "reason": reason or "manually_rejected",
            "rejected_by": "admin"
        })
        
        # Update state
        self.state[request_id]["status"] = "rejected"
        self.state[request_id]["reason"] = reason or "manually_rejected"
        
        # Cleanup payload
        self._cleanup_payload(request_id)
        
        return {"status": "success"}
    
    def cleanup_expired_requests(self) -> int:
        """
        Mark expired requests as expired and cleanup payloads.
        
        Returns:
            Number of expired requests
        
        Process:
            1. Filter requests with expires_at < now
            2. Write "expired" events
            3. Cleanup temp payload files
        """
        now = self._now()
        expired_count = 0
        
        for request_id, request in list(self.state.items()):
            if request["status"] != "pending":
                continue
            
            created = request["created_event"]
            expires_at = datetime.fromisoformat(created["expires_at"])
            
            if now >= expires_at:
                # Write "expired" event
                self._write_event({
                    "event": "expired",
                    "request_id": request_id,
                    "timestamp": now.isoformat()
                })
                
                # Update state
                self.state[request_id]["status"] = "expired"
                
                # Cleanup payload
                self._cleanup_payload(request_id)
                
                expired_count += 1
        
        return expired_count
    
    # ============================================================================
    # Private Helper Methods
    # ============================================================================
    
    def _write_event(self, event: Dict) -> None:
        """
        Append event to JSONL (append-only).
        
        Args:
            event: Event dict to append
        """
        with self.queue_file.open('a', encoding='utf-8') as f:
            f.write(json.dumps(event) + '\n')
    
    def _load_queue(self) -> Dict:
        """
        Reconstruct current state from JSONL events.
        
        Returns:
            {request_id: {"status": "...", "created_event": {...}, ...}}
        
        State Machine Rules:
            1. created → pending
            2. created → approved → executed → done
            3. created → approved → execution_failed → failed
            4. created → rejected → done
            5. created → expired → done
        
        Invalid Sequences (log warning, skip):
            - executed without approved
            - approved after rejected/expired
            - duplicate created for same request_id
        """
        if not self.queue_file.exists():
            return {}
        
        state = {}
        
        for line in self.queue_file.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                # Skip corrupted line
                warnings.warn(f"Corrupted JSONL line in {self.queue_file}")
                continue
            
            request_id = event.get("request_id")
            if not request_id:
                continue
            
            event_type = event.get("event")
            
            if event_type == "created":
                if request_id in state:
                    # Duplicate created → warning, skip
                    warnings.warn(f"Duplicate 'created' event for {request_id}")
                    continue
                
                state[request_id] = {
                    "status": "pending",
                    "created_event": event
                }
            
            elif event_type == "approved":
                if request_id not in state:
                    # Orphan approved → warning, skip
                    warnings.warn(f"Orphan 'approved' event for {request_id}")
                    continue
                
                if state[request_id]["status"] in ["rejected", "expired", "executed"]:
                    # Invalid: approved after final state
                    warnings.warn(f"Invalid 'approved' after {state[request_id]['status']} for {request_id}")
                    continue
                
                state[request_id]["status"] = "approved"
                state[request_id]["approved_at"] = event["timestamp"]
                state[request_id]["approved_by"] = event.get("approved_by")
            
            elif event_type == "executed":
                if request_id not in state:
                    warnings.warn(f"Orphan 'executed' event for {request_id}")
                    continue
                
                if state[request_id].get("status") != "approved":
                    # Invalid: executed without approved
                    warnings.warn(f"Invalid 'executed' without 'approved' for {request_id}")
                    continue
                
                state[request_id]["status"] = "executed"
                state[request_id]["result"] = event.get("result")
            
            elif event_type == "execution_failed":
                if request_id not in state:
                    warnings.warn(f"Orphan 'execution_failed' event for {request_id}")
                    continue
                
                state[request_id]["status"] = "execution_failed"
                state[request_id]["result"] = event.get("result")
            
            elif event_type == "rejected":
                if request_id not in state:
                    warnings.warn(f"Orphan 'rejected' event for {request_id}")
                    continue
                
                state[request_id]["status"] = "rejected"
                state[request_id]["reason"] = event.get("reason")
            
            elif event_type == "expired":
                if request_id not in state:
                    warnings.warn(f"Orphan 'expired' event for {request_id}")
                    continue
                
                state[request_id]["status"] = "expired"
        
        return state
    
    def _calculate_hash(self, file_path: Path) -> str:
        """
        Calculate SHA256 hash of file content.
        
        Args:
            file_path: Path to file
        
        Returns:
            Hash string in format "sha256:<hex>"
        """
        sha256 = hashlib.sha256()
        with file_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"
    
    def _verify_hash(self, file_path: Path, expected_hash: str) -> bool:
        """
        Verify file hash matches expected.
        
        Args:
            file_path: Path to file
            expected_hash: Expected hash in format "sha256:<hex>"
        
        Returns:
            True if hash matches, False otherwise
        """
        if not file_path.exists():
            return False
        actual_hash = self._calculate_hash(file_path)
        return actual_hash == expected_hash
    
    def _cleanup_payload(self, request_id: str) -> None:
        """
        Delete temp payload file.
        
        Args:
            request_id: Request ID
        """
        if request_id not in self.state:
            return
        
        created = self.state[request_id]["created_event"]
        
        if created["payload_file"] is None:
            return  # No payload to clean (e.g., delete action)
        
        payload_file = Path(created["payload_file"])
        
        if not payload_file.is_absolute():
            payload_file = self.workspace_root.parent / payload_file
        
        if payload_file.exists():
            try:
                payload_file.unlink()
            except Exception as e:
                warnings.warn(f"Failed to cleanup payload {payload_file}: {e}")
    
    def _now(self) -> datetime:
        """
        Current UTC datetime.
        
        Returns:
            Current datetime in UTC
        """
        return datetime.now(timezone.utc)
