---
Header_Standard: "V1.4"
Title: "WP-2.4-ACCESS-3 – Confirmation Flow + Admin CLI"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Services.Access"
FilePath: "workspace/WP-2.4-ACCESS-3.md"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Specification for ACCESS-3: Confirmation Flow and Admin CLI for write operations
  with governance-grade integrity checks, event-based persistence, and secure execution.
DocID: "b3c4d5e6f7a8901234567890abcdef12"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
  - "pip:pyyaml@6.0.1"
  - "pip:fastmcp@2.14.0"
---

# WP-2.4-ACCESS-3 – Confirmation Flow + Admin CLI

**Version:** 1.0.0  
**Date:** 2025-12-12  
**Status:** ✅ Ready for Implementation (ChatGPT-reviewed & hardened)

---

## 0. Executive Summary

**ACCESS-3** implementiert den Confirmation Flow für Write-Operationen mit **Governance-Grade Integrity**. Dieser Work Package verwandelt den Access Service von einem Read-Only-System in ein vollständiges Filesystem-Governance-System.

**Kernprinzipien:**
- **Hub/Executor Separation:** Governance-Logik ≠ File-Operation
- **Event-Based Persistence:** Append-only JSONL, keine In-Place-Updates
- **Payload Integrity:** Hash-Verification vor Execution
- **Target Integrity:** Optional pre-hash für Race-Condition-Prevention
- **MCP Security:** Write-Tools IMMER pending/denied, niemals direct execution
- **Audit-First:** Synchrones Logging für Governance-Events

**Dependencies:**
- ✅ ACCESS-1 (Core + Policy + Session) COMPLETE
- ✅ ACCESS-2 (MCP Read-Tools) COMPLETE

---

## 1. Goals & Non-Goals

### 1.1 Goals

| ID | Goal |
|----|------|
| G1 | Pending-Queue für Write-Operationen (write, append) |
| G2 | Admin CLI für Request-Management (list, show, approve, reject) |
| G3 | Payload Integrity via hash-verification |
| G4 | Target Integrity via optional pre-hash |
| G5 | Event-based persistence (restart-safe) |
| G6 | Hub/Executor architectural separation |
| G7 | MCP write-tools integration |
| G8 | Timeout-based auto-rejection |

### 1.2 Non-Goals

| ID | Non-Goal | Grund |
|----|----------|-------|
| NG1 | UI for confirmations | → Phase 2.6 |
| NG2 | Batch approval | → Future Improvement |
| NG3 | Interactive CLI mode | → Future Improvement |
| NG4 | Session approval | → Separate WP (ACCESS-2 handled sessions) |
| NG5 | Concurrent write locks | → Future Improvement |
| NG6 | Retry mechanism | → Future Improvement |

---

## 2. Architecture Overview

### 2.1 Component Diagram

```
┌─────────────────────────────────────────────┐
│ MCP Adapter (access_write/access_append)   │
│ - Policy Check via PolicyEngine            │
│ - Path validation (CRITICAL!)              │
│ - Create Pending Request                    │
│ - Return pending_confirmation/denied        │
│ - SYNC Audit Log                            │
└──────────────────┬──────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────┐
│ ConfirmationHub                             │
│ ┌─────────────────────────────────────────┐ │
│ │ State Machine:                          │ │
│ │ - create_request()                      │ │
│ │ - approve_request()                     │ │
│ │ - reject_request()                      │ │
│ │ - cleanup_expired()                     │ │
│ │                                         │ │
│ │ Event Rules (State Guards):             │ │
│ │ - Orphan detection                      │ │
│ │ - Duplicate prevention                  │ │
│ │ - Invalid sequence rejection            │ │
│ └─────────────────────────────────────────┘ │
│ ┌─────────────────────────────────────────┐ │
│ │ Persistence:                            │ │
│ │ - JSONL append-only events              │ │
│ │ - Temp files for payloads               │ │
│ │ - Hash integrity verification           │ │
│ │ - Payload cleanup policy                │ │
│ └─────────────────────────────────────────┘ │
└──────────────────┬──────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────┐
│ WriteExecutor                               │
│ - Payload hash validation                   │
│ - Target pre-hash validation (optional)     │
│ - Path validation (via file_ops)            │
│ - Calls file_ops.write_file/append_file     │
│ - Returns structured result                 │
└──────────────────┬──────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────┐
│ file_ops.py                                 │
│ - validate_and_resolve_path()               │
│ - write_file() / append_file()              │
│ - Path escape prevention                    │
│ - UTF-8 handling                            │
└─────────────────────────────────────────────┘
```

**Why Separation?**
- **Hub:** Governance logic (policy-aware, audit-logged, MCP-agnostic)
- **Executor:** File operations (reusable, testable, clean)
- **Later:** HTTP, UI, Epoptis use Hub, not directly file_ops

---

## 3. Component Specifications

### 3.1 ConfirmationHub

**File:** `Gepetto/services/access/confirmation_hub.py`

#### 3.1.1 Responsibilities

1. **State Machine:** Request lifecycle management
2. **Persistence:** Append-only JSONL events
3. **Integrity:** Hash verification (payload + optional target)
4. **Orchestration:** Calls WriteExecutor after approval
5. **Cleanup:** Payload file management (success/error policy)

#### 3.1.2 Class Definition

```python
from pathlib import Path
from datetime import datetime, timezone, timedelta
import json
import hashlib
from typing import Optional, Dict, List
from .write_executor import WriteExecutor
from .audit_logger import AuditLogger

class ConfirmationHub:
    """
    Manages pending write/append requests with governance-grade integrity.
    
    Event-based state machine with append-only JSONL persistence.
    """
    
    def __init__(self,
                 queue_file: Path,
                 payload_dir: Path,
                 workspace_root: Path,
                 config: dict,
                 write_executor: WriteExecutor,
                 audit_logger: AuditLogger):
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
        self.timeout_minutes = config['confirmations']['default_timeout_minutes']
        self.write_executor = write_executor
        self.audit = audit_logger
        
        # Ensure directories exist
        self.payload_dir.mkdir(parents=True, exist_ok=True)
        self.queue_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Load current state
        self.state = self._load_queue()
    
    def create_request(self,
                      client_id: str,
                      action: str,
                      path: str,
                      content: str,
                      target_pre_hash: Optional[str] = None) -> str:
        """
        Create a pending write/append request.
        
        Args:
            client_id: Client requesting the operation
            action: "write" or "append"
            path: Target path (workspace-relative)
            content: Payload content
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
        
        # Store payload in temp file
        payload_file = self.payload_dir / f"{request_id}.txt"
        payload_file.write_text(content, encoding='utf-8')
        
        # Calculate payload hash
        payload_hash = self._calculate_hash(payload_file)
        
        # Generate preview
        preview = content[:200] if len(content) > 200 else content
        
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
            "payload_file": str(payload_file.relative_to(self.workspace_root.parent)),
            "payload_hash": payload_hash,
            "payload_bytes": len(content),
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
        
        # Verify payload integrity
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
            self._cleanup_payload(request_id)
            
            return {"status": "error", "reason": "Payload hash mismatch (file modified)"}
        
        # Optional: Verify target integrity
        target_pre_hash = created.get("target_pre_hash")
        if target_pre_hash:
            # Validate path first (CRITICAL!)
            try:
                from .file_ops import FileOperations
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
                    # Payload NOT cleaned (for retry)
                    
                    return {"status": "error", "reason": "Target file changed since request (retry with new request)"}
        
        # Execute operation
        result = self.write_executor.execute(created)
        
        # Write events AFTER execution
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
        
        for request_id, request in self.state.items():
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
                
                # Cleanup payload
                self._cleanup_payload(request_id)
                
                expired_count += 1
        
        return expired_count
    
    # Private helper methods
    
    def _write_event(self, event: Dict) -> None:
        """Append event to JSONL (append-only)."""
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
                continue
            
            request_id = event.get("request_id")
            if not request_id:
                continue
            
            event_type = event.get("event")
            
            if event_type == "created":
                if request_id in state:
                    # Duplicate created → warning, skip
                    import warnings
                    warnings.warn(f"Duplicate 'created' event for {request_id}")
                    continue
                
                state[request_id] = {
                    "status": "pending",
                    "created_event": event
                }
            
            elif event_type == "approved":
                if request_id not in state:
                    # Orphan approved → warning, skip
                    import warnings
                    warnings.warn(f"Orphan 'approved' event for {request_id}")
                    continue
                
                if state[request_id]["status"] in ["rejected", "expired", "executed"]:
                    # Invalid: approved after final state
                    import warnings
                    warnings.warn(f"Invalid 'approved' after {state[request_id]['status']}")
                    continue
                
                state[request_id]["status"] = "approved"
                state[request_id]["approved_at"] = event["timestamp"]
                state[request_id]["approved_by"] = event.get("approved_by")
            
            elif event_type == "executed":
                if request_id not in state:
                    import warnings
                    warnings.warn(f"Orphan 'executed' event for {request_id}")
                    continue
                
                if state[request_id].get("status") != "approved":
                    # Invalid: executed without approved
                    import warnings
                    warnings.warn(f"Invalid 'executed' without 'approved' for {request_id}")
                    continue
                
                state[request_id]["status"] = "executed"
                state[request_id]["result"] = event.get("result")
            
            elif event_type == "execution_failed":
                if request_id not in state:
                    import warnings
                    warnings.warn(f"Orphan 'execution_failed' event for {request_id}")
                    continue
                
                state[request_id]["status"] = "execution_failed"
                state[request_id]["result"] = event.get("result")
            
            elif event_type == "rejected":
                if request_id not in state:
                    import warnings
                    warnings.warn(f"Orphan 'rejected' event for {request_id}")
                    continue
                
                state[request_id]["status"] = "rejected"
                state[request_id]["reason"] = event.get("reason")
            
            elif event_type == "expired":
                if request_id not in state:
                    import warnings
                    warnings.warn(f"Orphan 'expired' event for {request_id}")
                    continue
                
                state[request_id]["status"] = "expired"
        
        return state
    
    def _calculate_hash(self, file_path: Path) -> str:
        """Calculate SHA256 hash of file content."""
        sha256 = hashlib.sha256()
        with file_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"
    
    def _verify_hash(self, file_path: Path, expected_hash: str) -> bool:
        """Verify file hash matches expected."""
        if not file_path.exists():
            return False
        actual_hash = self._calculate_hash(file_path)
        return actual_hash == expected_hash
    
    def _cleanup_payload(self, request_id: str) -> None:
        """Delete temp payload file."""
        if request_id not in self.state:
            return
        
        created = self.state[request_id]["created_event"]
        payload_file = Path(created["payload_file"])
        
        if not payload_file.is_absolute():
            payload_file = self.workspace_root.parent / payload_file
        
        if payload_file.exists():
            payload_file.unlink()
    
    def _now(self) -> datetime:
        """Current UTC datetime."""
        return datetime.now(timezone.utc)
```

---

### 3.2 WriteExecutor

**File:** `Gepetto/services/access/write_executor.py`

#### 3.2.1 Responsibilities

1. **Payload Validation:** Hash verification
2. **Target Validation:** Optional pre-hash check
3. **Path Validation:** Via file_ops (CRITICAL!)
4. **Execution:** Calls file_ops.write_file/append_file
5. **Result:** Returns structured result

#### 3.2.2 Class Definition

```python
from pathlib import Path
from typing import Dict
from .file_ops import FileOperations
from .audit_logger import AuditLogger

class WriteExecutor:
    """
    Executes approved write/append operations with integrity checks.
    
    Separated from ConfirmationHub for clean architecture.
    """
    
    def __init__(self,
                 workspace_root: Path,
                 file_ops: FileOperations,
                 audit_logger: AuditLogger):
        """
        Initialize WriteExecutor.
        
        Args:
            workspace_root: Workspace root path
            file_ops: FileOperations instance
            audit_logger: AuditLogger instance
        """
        self.workspace_root = workspace_root
        self.file_ops = file_ops
        self.audit = audit_logger
    
    def execute(self, request: Dict) -> Dict:
        """
        Execute approved write/append operation.
        
        Args:
            request: Created event dict with:
                - action: "write" or "append"
                - path: Target path (workspace-relative)
                - payload_file: Temp file with content
                - payload_hash: Expected hash
                - target_pre_hash: Optional expected target hash
        
        Returns:
            {
                "status": "success" | "error",
                "bytes_written": int (on success),
                "error": str (on error)
            }
        
        Process:
            1. Validate and resolve path (via file_ops)
            2. Read content from payload_file
            3. Execute file_ops.write_file() or append_file()
            4. Return result
        
        Note:
            Payload and target hash verification happen in ConfirmationHub.
            This executor assumes hashes are already verified.
        """
        action = request["action"]
        path = request["path"]
        payload_file = Path(request["payload_file"])
        
        if not payload_file.is_absolute():
            payload_file = self.workspace_root.parent / payload_file
        
        try:
            # Validate path (CRITICAL - prevents path traversal!)
            target_path = self.file_ops.validate_and_resolve_path(path)
            
            # Read content from payload
            content = payload_file.read_text(encoding='utf-8')
            
            # Execute operation
            if action == "write":
                result = self.file_ops.write_file(path, content)
            elif action == "append":
                result = self.file_ops.append_file(path, content)
            else:
                return {
                    "status": "error",
                    "error": f"Unknown action: {action}"
                }
            
            return {
                "status": "success",
                "bytes_written": len(content.encode('utf-8'))
            }
        
        except Exception as e:
            return {
                "status": "error",
                "error": str(e)
            }
```

---

### 3.3 MCP Write-Tools

**File:** `Gepetto/services/access/adapters/mcp_adapter.py` (Extension)

#### 3.3.1 New Tools

```python
@mcp.tool()
async def access_write(path: str, content: str) -> dict:
    """
    Überschreibt eine Datei komplett (requires confirmation).
    
    Args:
        path: Relativer Pfad zum Workspace-Root
        content: Neuer Dateiinhalt
    
    Returns:
        {
            "status": "pending_confirmation" | "denied",
            "request_id": "req_...",  (nur bei pending)
            "message": "...",
            "expires_in_minutes": 60
        }
    
    Security:
        - IMMER nur pending oder denied
        - NIEMALS direct execution (auch nicht für admin!)
        - Approval nur via lokale CLI (access_admin.py)
    
    Integrity:
        - target_pre_hash wird gesetzt wenn file existiert
    """
    client_id = os.getenv("ACCESS_CLIENT_ID")
    
    # Policy Check
    decision = policy_engine.evaluate(client_id, "write", path)
    
    if decision == "deny":
        # Audit (SYNC!)
        audit_logger.log_sync(
            client_id=client_id,
            action="write",
            path=path,
            result="denied",
            reason="policy_deny"
        )
        
        return {
            "status": "denied",
            "reason": f"Write to {path} not allowed for {client_id}",
            "path": path
        }
    
    # decision == "require_confirmation" (oder "allow")
    # MCP schreibt NIEMALS direkt, auch nicht für admin!
    
    # Validate path (CRITICAL!)
    try:
        from ..file_ops import FileOperations
        file_ops = FileOperations(workspace_root)
        target_path = file_ops.validate_and_resolve_path(path)
    except Exception as e:
        # Path validation failed
        audit_logger.log_sync(
            client_id=client_id,
            action="write",
            path=path,
            result="denied",
            reason=f"path_validation_failed: {e}"
        )
        
        return {
            "status": "denied",
            "reason": f"Invalid path: {e}",
            "path": path
        }
    
    # Calculate target_pre_hash if file exists
    target_pre_hash = None
    if target_path.exists():
        import hashlib
        sha256 = hashlib.sha256()
        with target_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        target_pre_hash = f"sha256:{sha256.hexdigest()}"
    
    # Create Pending Request
    request_id = confirmation_hub.create_request(
        client_id=client_id,
        action="write",
        path=path,
        content=content,
        target_pre_hash=target_pre_hash
    )
    
    # Audit (SYNC!)
    audit_logger.log_sync(
        client_id=client_id,
        action="write",
        path=path,
        result="pending",
        request_id=request_id
    )
    
    return {
        "status": "pending_confirmation",
        "request_id": request_id,
        "message": f"Write to {path} requires confirmation. Use access_admin to approve.",
        "path": path,
        "expires_in_minutes": 60
    }


@mcp.tool()
async def access_append(path: str, content: str) -> dict:
    """
    Hängt Content an eine Datei an (requires confirmation).
    
    Args:
        path: Relativer Pfad zum Workspace-Root
        content: Anzuhängender Content
    
    Returns:
        Wie access_write
    
    Security:
        Wie access_write
    
    Integrity:
        - target_pre_hash wird IMMER gesetzt (append MUSS Basis kennen!)
        - Append zu nicht-existenter Datei → denied
    """
    client_id = os.getenv("ACCESS_CLIENT_ID")
    
    # Policy Check
    decision = policy_engine.evaluate(client_id, "append", path)
    
    if decision == "deny":
        audit_logger.log_sync(
            client_id=client_id,
            action="append",
            path=path,
            result="denied",
            reason="policy_deny"
        )
        
        return {
            "status": "denied",
            "reason": f"Append to {path} not allowed for {client_id}",
            "path": path
        }
    
    # Validate path (CRITICAL!)
    try:
        from ..file_ops import FileOperations
        file_ops = FileOperations(workspace_root)
        target_path = file_ops.validate_and_resolve_path(path)
    except Exception as e:
        audit_logger.log_sync(
            client_id=client_id,
            action="append",
            path=path,
            result="denied",
            reason=f"path_validation_failed: {e}"
        )
        
        return {
            "status": "denied",
            "reason": f"Invalid path: {e}",
            "path": path
        }
    
    # Append requires existing file
    if not target_path.exists():
        audit_logger.log_sync(
            client_id=client_id,
            action="append",
            path=path,
            result="denied",
            reason="file_not_exists"
        )
        
        return {
            "status": "denied",
            "reason": f"Cannot append to non-existent file: {path}",
            "path": path
        }
    
    # Calculate target_pre_hash (REQUIRED for append!)
    import hashlib
    sha256 = hashlib.sha256()
    with target_path.open('rb') as f:
        while chunk := f.read(8192):
            sha256.update(chunk)
    target_pre_hash = f"sha256:{sha256.hexdigest()}"
    
    # Create Pending Request
    request_id = confirmation_hub.create_request(
        client_id=client_id,
        action="append",
        path=path,
        content=content,
        target_pre_hash=target_pre_hash
    )
    
    # Audit (SYNC!)
    audit_logger.log_sync(
        client_id=client_id,
        action="append",
        path=path,
        result="pending",
        request_id=request_id
    )
    
    return {
        "status": "pending_confirmation",
        "request_id": request_id,
        "message": f"Append to {path} requires confirmation. Use access_admin to approve.",
        "path": path,
        "expires_in_minutes": 60
    }
```

---

### 3.4 Admin CLI

**File:** `Gepetto/services/access/access_admin.py`

#### 3.4.1 Commands

```bash
# Pending Requests Management
python access_admin.py list                        # Pending Requests auflisten
python access_admin.py list --client <id>          # Gefiltert nach Client
python access_admin.py show <request_id>           # Details + Preview (200 chars)
python access_admin.py show-payload <request_id>   # Full Content (bis 200KB)
python access_admin.py show-context <request_id>   # Target tail + Payload head (für append)
python access_admin.py approve <request_id>        # Request genehmigen
python access_admin.py reject <request_id> --reason "..."  # Ablehnen

# Cleanup
python access_admin.py cleanup                     # Expired Requests aufräumen

# Sessions (unchanged from ACCESS-2)
python access_admin.py sessions                    # Aktive Sessions auflisten
```

#### 3.4.2 Implementation Sketch

```python
#!/usr/bin/env python3
"""
Access Service Admin CLI

Commands:
  list              List pending requests
  show <id>         Show request details (preview)
  show-payload <id> Show full payload content
  show-context <id> Show append context (target tail + payload head)
  approve <id>      Approve and execute request
  reject <id>       Reject request
  cleanup           Cleanup expired requests
  sessions          Show active sessions
"""

import argparse
import sys
from pathlib import Path
from datetime import datetime, timezone

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from access.confirmation_hub import ConfirmationHub
from access.session_manager import SessionManager
from access.config_loader import ConfigLoader

def cmd_list(hub: ConfirmationHub, args):
    """List pending requests."""
    requests = hub.get_pending_requests(client_id=args.client)
    
    if not requests:
        print("No pending requests.")
        return
    
    print("Pending Requests:")
    print(f"{'ID':<14} | {'Client':<16} | {'Action':<6} | {'Path':<30} | {'Age':<8} | {'Expires'}")
    print("-" * 100)
    
    now = datetime.now(timezone.utc)
    
    for req in requests:
        created_at = datetime.fromisoformat(req["created_at"])
        expires_at = datetime.fromisoformat(req["expires_at"])
        
        age_seconds = (now - created_at).total_seconds()
        age_str = f"{int(age_seconds // 60)}m ago" if age_seconds < 3600 else f"{int(age_seconds // 3600)}h ago"
        
        expires_seconds = (expires_at - now).total_seconds()
        expires_str = f"in {int(expires_seconds // 60)}m" if expires_seconds > 0 else "EXPIRED"
        
        path_short = req["path"][:30] if len(req["path"]) <= 30 else req["path"][:27] + "..."
        
        print(f"{req['request_id']:<14} | {req['client_id']:<16} | {req['action']:<6} | {path_short:<30} | {age_str:<8} | {expires_str}")
    
    print(f"\nUse 'access_admin.py show <id>' for details")

def cmd_show(hub: ConfirmationHub, args):
    """Show request details with preview."""
    request_id = args.request_id
    
    if request_id not in hub.state:
        print(f"Error: Request {request_id} not found")
        sys.exit(1)
    
    request = hub.state[request_id]
    created = request["created_event"]
    
    print(f"Request Details:")
    print(f"  ID:         {request_id}")
    print(f"  Client:     {created['client_id']}")
    print(f"  Action:     {created['action']}")
    print(f"  Path:       {created['path']}")
    print(f"  Created:    {created['timestamp']}")
    print(f"  Expires:    {created['expires_at']}")
    print(f"  Status:     {request['status']}")
    print()
    print(f"Content Preview (first 200 chars):")
    print("---")
    print(created['preview'])
    print("---")
    print()
    print(f"Payload Hash:   {created['payload_hash']}")
    print(f"Target Hash:    {created.get('target_pre_hash', 'None')}")
    print(f"Payload Size:   {created['payload_bytes']} bytes")
    print()
    print("Commands:")
    print(f"  Full Content: access_admin.py show-payload {request_id}")
    if created['action'] == 'append':
        print(f"  Context:      access_admin.py show-context {request_id}")
    print(f"  Approve:      access_admin.py approve {request_id}")
    print(f"  Reject:       access_admin.py reject {request_id} --reason \"...\"")

def cmd_show_payload(hub: ConfirmationHub, args):
    """Show full payload content."""
    request_id = args.request_id
    
    if request_id not in hub.state:
        print(f"Error: Request {request_id} not found")
        sys.exit(1)
    
    request = hub.state[request_id]
    created = request["created_event"]
    
    payload_file = Path(created["payload_file"])
    if not payload_file.is_absolute():
        payload_file = hub.workspace_root.parent / payload_file
    
    if not payload_file.exists():
        print(f"Error: Payload file not found: {payload_file}")
        sys.exit(1)
    
    content = payload_file.read_text(encoding='utf-8')
    
    print(f"Request {request_id} - Full Payload:")
    print("─" * 80)
    print(content)
    print("─" * 80)
    print()
    print(f"Payload Size: {created['payload_bytes']} bytes")
    print(f"Payload Hash: {created['payload_hash']}")

def cmd_show_context(hub: ConfirmationHub, args):
    """Show append context (target tail + payload head)."""
    request_id = args.request_id
    
    if request_id not in hub.state:
        print(f"Error: Request {request_id} not found")
        sys.exit(1)
    
    request = hub.state[request_id]
    created = request["created_event"]
    
    if created['action'] != 'append':
        print(f"Error: show-context only valid for append requests")
        sys.exit(1)
    
    # Read target tail
    from ..file_ops import FileOperations
    file_ops = FileOperations(hub.workspace_root)
    target_path = file_ops.validate_and_resolve_path(created["path"])
    
    if not target_path.exists():
        print(f"Error: Target file not found: {created['path']}")
        sys.exit(1)
    
    target_lines = target_path.read_text(encoding='utf-8').splitlines()
    target_tail = '\n'.join(target_lines[-20:]) if len(target_lines) > 20 else '\n'.join(target_lines)
    
    # Read payload head
    payload_file = Path(created["payload_file"])
    if not payload_file.is_absolute():
        payload_file = hub.workspace_root.parent / payload_file
    
    payload_lines = payload_file.read_text(encoding='utf-8').splitlines()
    payload_head = '\n'.join(payload_lines[:20]) if len(payload_lines) > 20 else '\n'.join(payload_lines)
    
    print(f"Request {request_id} - Append Context:")
    print()
    print("Current Target (last 20 lines):")
    print("─" * 80)
    print(target_tail)
    print("─" * 80)
    print()
    print("Payload to Append (first 20 lines):")
    print("─" * 80)
    print(payload_head)
    print("─" * 80)
    print()
    print("Combined Result Preview:")
    print("The payload will be appended AFTER the current target content.")

def cmd_approve(hub: ConfirmationHub, args):
    """Approve and execute request."""
    request_id = args.request_id
    
    result = hub.approve_request(request_id, approved_by="admin")
    
    if result["status"] == "success":
        print(f"✅ Request {request_id} approved and executed successfully.")
        print(f"   Bytes written: {result['result']['bytes_written']}")
    else:
        print(f"❌ Error: {result.get('reason', 'Unknown error')}")
        if "result" in result and "error" in result["result"]:
            print(f"   Details: {result['result']['error']}")

def cmd_reject(hub: ConfirmationHub, args):
    """Reject request."""
    request_id = args.request_id
    reason = args.reason
    
    result = hub.reject_request(request_id, reason=reason)
    
    if result["status"] == "success":
        print(f"✅ Request {request_id} rejected.")
        if reason:
            print(f"   Reason: {reason}")
    else:
        print(f"❌ Error: {result.get('reason', 'Unknown error')}")

def cmd_cleanup(hub: ConfirmationHub, args):
    """Cleanup expired requests."""
    count = hub.cleanup_expired_requests()
    print(f"✅ Cleaned up {count} expired request(s).")

def cmd_sessions(session_manager: SessionManager, args):
    """Show active sessions."""
    sessions = session_manager.get_active_sessions()
    
    if not sessions:
        print("No active sessions.")
        return
    
    print("Active Sessions:")
    print(f"{'Session ID':<18} | {'Client':<16} | {'Started':<20} | {'Expires'}")
    print("-" * 80)
    
    for session in sessions:
        print(f"{session['session_id']:<18} | {session['client_id']:<16} | {session['started_at']:<20} | {session['expires_at']}")

def main():
    parser = argparse.ArgumentParser(description="Access Service Admin CLI")
    subparsers = parser.add_subparsers(dest="command", help="Command to execute")
    
    # list
    list_parser = subparsers.add_parser("list", help="List pending requests")
    list_parser.add_argument("--client", help="Filter by client ID")
    
    # show
    show_parser = subparsers.add_parser("show", help="Show request details")
    show_parser.add_argument("request_id", help="Request ID")
    
    # show-payload
    payload_parser = subparsers.add_parser("show-payload", help="Show full payload")
    payload_parser.add_argument("request_id", help="Request ID")
    
    # show-context
    context_parser = subparsers.add_parser("show-context", help="Show append context")
    context_parser.add_argument("request_id", help="Request ID")
    
    # approve
    approve_parser = subparsers.add_parser("approve", help="Approve request")
    approve_parser.add_argument("request_id", help="Request ID")
    
    # reject
    reject_parser = subparsers.add_parser("reject", help="Reject request")
    reject_parser.add_argument("request_id", help="Request ID")
    reject_parser.add_argument("--reason", help="Rejection reason")
    
    # cleanup
    cleanup_parser = subparsers.add_parser("cleanup", help="Cleanup expired requests")
    
    # sessions
    sessions_parser = subparsers.add_parser("sessions", help="Show active sessions")
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        sys.exit(1)
    
    # Load config and initialize components
    config_loader = ConfigLoader()
    config = config_loader.load()
    
    workspace_root = Path(config['workspace']['root'])
    queue_file = Path("Gepetto/services/access/data/pending_queue.jsonl")
    payload_dir = Path("Gepetto/services/access/data/pending_payloads")
    
    from access.write_executor import WriteExecutor
    from access.file_ops import FileOperations
    from access.audit_logger import AuditLogger
    
    audit_logger = AuditLogger(Path("Gepetto/services/access/data/access_log.jsonl"))
    file_ops = FileOperations(workspace_root)
    write_executor = WriteExecutor(workspace_root, file_ops, audit_logger)
    
    hub = ConfirmationHub(
        queue_file=queue_file,
        payload_dir=payload_dir,
        workspace_root=workspace_root,
        config=config,
        write_executor=write_executor,
        audit_logger=audit_logger
    )
    
    # Execute command
    if args.command == "list":
        cmd_list(hub, args)
    elif args.command == "show":
        cmd_show(hub, args)
    elif args.command == "show-payload":
        cmd_show_payload(hub, args)
    elif args.command == "show-context":
        cmd_show_context(hub, args)
    elif args.command == "approve":
        cmd_approve(hub, args)
    elif args.command == "reject":
        cmd_reject(hub, args)
    elif args.command == "cleanup":
        cmd_cleanup(hub, args)
    elif args.command == "sessions":
        from access.session_manager import SessionManager
        session_manager = SessionManager(
            Path("Gepetto/services/access/data/sessions.json"),
            config
        )
        cmd_sessions(session_manager, args)

if __name__ == "__main__":
    main()
```

---

## 4. Data Formats

### 4.1 JSONL Event Format

**File:** `data/pending_queue.jsonl`

```jsonl
{"event": "created", "request_id": "req_abc123", "timestamp": "2025-12-12T10:00:00Z", "client_id": "claude_desktop", "action": "write", "path": "workspace/test.md", "payload_file": "Gepetto/services/access/data/pending_payloads/req_abc123.txt", "payload_hash": "sha256:a1b2c3...", "payload_bytes": 1234, "preview": "# Test\nFirst 200 chars...", "target_pre_hash": "sha256:e5f6g7...", "expires_at": "2025-12-12T11:00:00Z"}
{"event": "approved", "request_id": "req_abc123", "timestamp": "2025-12-12T10:15:00Z", "approved_by": "admin"}
{"event": "executed", "request_id": "req_abc123", "timestamp": "2025-12-12T10:15:01Z", "result": {"status": "success", "bytes_written": 1234}}
```

### 4.2 Payload Temp Files

**Location:** `data/pending_payloads/req_<id>.txt`

**Content:** UTF-8 encoded file content

---

## 5. Testing Strategy

### 5.1 Unit Tests (Target: +22 Tests = 95 Total)

**confirmation_hub.py (10 Tests):**
- ✅ create_request → JSONL event + temp file created
- ✅ approve_request success → executes, cleans payload
- ✅ approve_request with payload_hash mismatch → rejects, cleans payload
- ✅ approve_request with target_pre_hash mismatch → rejects, KEEPS payload
- ✅ reject_request → updates state, cleans payload
- ✅ cleanup_expired → marks expired, cleans payloads
- ✅ _load_queue → reconstructs state from events
- ✅ _load_queue with orphan events → warnings logged, skipped
- ✅ duplicate request_id → prevented
- ✅ JSONL append-only (no in-place edits)

**write_executor.py (5 Tests):**
- ✅ execute write → calls file_ops.write_file
- ✅ execute append → calls file_ops.append_file
- ✅ path validation via file_ops
- ✅ file_ops error propagation
- ✅ UTF-8 content handling

**mcp_adapter.py Write-Tools (5 Tests):**
- ✅ access_write with external client → pending
- ✅ access_write with admin client → pending (kein direct exec!)
- ✅ access_write to denied zone → denied
- ✅ access_append with external client → pending
- ✅ access_append to non-existent file → denied
- ✅ target_pre_hash calculation correct

**access_admin.py CLI (4 Tests - MINIMUM!):**
- ✅ list command → parses JSONL, shows pending only
- ✅ show command → displays created fields correctly
- ✅ approve command → changes state + triggers execution
- ✅ reject command → changes state, no execution

### 5.2 Integration Tests (Target: +5 Tests)

- ✅ End-to-End: MCP write → Pending → Approve → File exists, content correct
- ✅ End-to-End: MCP write → Pending → Reject → File not exists
- ✅ End-to-End: MCP write → Pending → Timeout → Auto-rejected
- ✅ Payload modified before approve → Reject with payload_modified reason
- ✅ Target modified before append approve → Reject with target_modified reason, payload kept

### 5.3 Tests NOT in V1 (Marked as TODO)

- ❌ Concurrent writes (kein File Lock in v1)
- ❌ Race conditions (später)
- ❌ Stress test (1000+ pending requests)

---

## 6. Smoke Test Sequence

```
Setup:
  - Access Service läuft
  - MCP Adapter aktiv (mit write-tools)
  - Claude Desktop connected

Test 1: Write Pending
  Claude> access_write("workspace/ACCESS3-SMOKETEST.md", "# Smoke Test\nLine 1\nLine 2")
  Expected: {"status": "pending_confirmation", "request_id": "req_..."}

Test 2: Pending List
  Terminal> python access_admin.py list
  Expected: req_... visible, status=pending

Test 3: Show Preview
  Terminal> python access_admin.py show req_...
  Expected: Preview (200 chars), payload_hash, target_hash visible

Test 4: Show Full Payload
  Terminal> python access_admin.py show-payload req_...
  Expected: Complete content "# Smoke Test\nLine 1\nLine 2"

Test 5: Approve
  Terminal> python access_admin.py approve req_...
  Expected: "✅ Request approved and executed successfully"

Test 6: Verify File
  PowerShell> cat workspace/ACCESS3-SMOKETEST.md
  Expected: "# Smoke Test\nLine 1\nLine 2"

Test 7: Verify JSONL Events
  PowerShell> cat Gepetto/services/access/data/pending_queue.jsonl | Select-String req_...
  Expected: created → approved → executed events

Test 8: Verify Payload Cleanup
  PowerShell> Test-Path Gepetto/services/access/data/pending_payloads/req_...txt
  Expected: False (cleaned after success)

Test 9: Cleanup Test File
  PowerShell> rm workspace/ACCESS3-SMOKETEST.md

Test 10: Append Pending
  Claude> access_append("workspace/Status.md", "\n## Test Append Section")
  Expected: {"status": "pending_confirmation", "request_id": "req_..."}

Test 11: Show Context
  Terminal> python access_admin.py show-context req_...
  Expected: Target tail (last 20 lines) + Payload head (first 20 lines)

Test 12: Reject
  Terminal> python access_admin.py reject req_... --reason "Test rejection"
  Expected: "✅ Request rejected"

Test 13: Verify No Change
  PowerShell> Select-String "Test Append Section" workspace/Status.md
  Expected: No match (append was rejected)

Test 14: Verify Payload Cleanup After Reject
  PowerShell> Test-Path Gepetto/services/access/data/pending_payloads/req_...txt
  Expected: False (cleaned after reject)
```

---

## 7. Deployment & Operations

### 7.1 Directory Setup

```powershell
# Create directories
New-Item -ItemType Directory -Force -Path "D:\ai\Gepetto\services\access\data\pending_payloads"

# Verify
Test-Path "D:\ai\Gepetto\services\access\data\pending_queue.jsonl"
Test-Path "D:\ai\Gepetto\services\access\data\pending_payloads"
```

### 7.2 Service Integration

```python
# In access_service.py main()

# Initialize WriteExecutor
write_executor = WriteExecutor(
    workspace_root=workspace_root,
    file_ops=file_ops,
    audit_logger=audit_logger
)

# Initialize ConfirmationHub
confirmation_hub = ConfirmationHub(
    queue_file=Path("Gepetto/services/access/data/pending_queue.jsonl"),
    payload_dir=Path("Gepetto/services/access/data/pending_payloads"),
    workspace_root=workspace_root,
    config=config,
    write_executor=write_executor,
    audit_logger=audit_logger
)

# Pass to MCP Adapter
mcp_adapter = MCPAdapter(
    policy_engine=policy_engine,
    session_manager=session_manager,
    confirmation_hub=confirmation_hub,  # NEW
    file_ops=file_ops,
    audit_logger=audit_logger,
    workspace_root=workspace_root
)
```

---

## 8. Estimated Effort

| Task | Effort | Notes |
|------|--------|-------|
| `confirmation_hub.py` | 2h | Event-based JSONL + integrity checks |
| `write_executor.py` | 0.5h | Clean separation from Hub |
| `access_admin.py` CLI | 2h | argparse + formatting + show-payload/context |
| MCP Write-Tools | 0.5h | Integration + path validation |
| Unit Tests | 2h | 22 neue Tests |
| Integration Tests | 1h | 5 End-to-End Tests |
| Smoke Testing | 0.5h | Manual verification |
| **Total** | **8.5h** | ~3 Sessions |

---

## 9. Definition of Done

| # | Checkpoint | Verification |
|---|------------|--------------|
| 1 | Approve/Execute atomic | Code review: events AFTER execution |
| 2 | Payload cleanup nur bei success | Test: exec error → payload exists |
| 3 | Path validation für alle Ops | Code: Kein `root / path` ohne validate |
| 4 | target_pre_hash Policy klar | Test: write existing file → hash set |
| 5 | State Machine Regeln enforced | Test: Invalid sequence → warning |
| 6 | Audit sync für Governance | Code: log_sync() verwendet |
| 7 | CLI Tests: mindestens 4 | pytest count >= 4 CLI tests |
| 8 | Kein stdout in MCP | Code: AuditLogger validates stream |
| 9 | 95+ Tests passing | pytest -v |
| 10 | Smoke Test erfolgreich | All 14 steps green |
| 11 | Code Review clean | Kein TODO/FIXME für Security |
| 12 | No MCP direct execution | Test: admin via MCP → pending |

---

## 10. Critical Security Rules

1. **MCP ist external channel:** Auch "admin" über MCP → nur pending/denied
2. **payload_hash ist MINIMUM:** Kein Approve ohne Hash-Verify
3. **target_pre_hash für append:** Verhindert append auf falsche Basis
4. **Path validation IMMER:** Kein `workspace_root / path` ohne file_ops validation
5. **Kein stdout in MCP:** Audit nur File + optional stderr
6. **Hub/Executor Separation:** Governance ≠ Execution
7. **Event-based Persistence:** Append-only JSONL, keine In-Place-Updates
8. **Payload cleanup Policy:** Nur bei success löschen, bei error behalten

---

## 11. Implementation Checklist

**Vor dem Coden:**
- [ ] file_ops.py hat `validate_and_resolve_path()` oder ich baue es
- [ ] AuditLogger.log_sync() existiert oder ich erweitere mit flush
- [ ] State Machine Regeln in Code-Kommentar dokumentiert

**Während Coden:**
- [ ] Jedes `workspace_root / path` → validate_and_resolve_path
- [ ] Jedes audit log → log_sync oder flush
- [ ] Keine print/stdout in MCP code
- [ ] Payload cleanup nur bei success
- [ ] Events NACH execution schreiben
- [ ] AuditLogger stream check != stdout

**Nach Coden:**
- [ ] CLI hat 4+ Tests
- [ ] Edge Case Tests (payload modified, target modified)
- [ ] Code Review: Kein TODO/FIXME für Security
- [ ] Smoke Test dokumentiert und erfolgreich

---

## 12. Open Questions (Resolved)

| ID | Question | Decision |
|----|----------|----------|
| Q1 | Content Storage | ✅ Payload as temp file (restart-safe) |
| Q2 | Approval Integrity | ✅ payload_hash + target_pre_hash MINIMUM |
| Q3 | Approve/Execute Atomic | ✅ Events AFTER execution |
| Q4 | Payload Cleanup Policy | ✅ Only on success, keep on error |
| Q5 | State Machine Rules | ✅ Explicit validation, warnings on invalid |

---

**Version History:**

| Version | Date | Changes |
|---------|------|---------|
| 1.0.0 | 2025-12-12 | Initial spec (ChatGPT-reviewed & hardened) |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-12
