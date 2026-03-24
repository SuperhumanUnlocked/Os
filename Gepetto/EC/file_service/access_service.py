# ---
# Header_Standard: "V1.4"
# Title: "Access Service Main Module"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Core"
# FilePath: "Gepetto/EC/file_service/access_service.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Main access service module with request dispatch, config loading,
#   session-gate logic, and audit logging. Orchestrates SessionManager and PolicyEngine.
# DocID: "acc1000005e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.SessionManager"
#   - "Gepetto.M2.Policy.PolicyEngine"
#   - "Gepetto.M2.Identity.Stores"
#   - "Gepetto.M2.Flow.ConfirmationHub"
#   - "Gepetto.EC.FileService.WriteExecutor"
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""
Access Service - Central Filesystem Governance

Purpose: Request dispatch with session-gate and policy evaluation
Dependencies: session_manager.py, policy_engine.py, config YAMLs
Run: python access_service.py --test-config (for testing)
Error Handling: Returns structured responses, logs all operations

Request Flow:
1. Client request arrives (client_id, action, path)
2. Resolve client_id → client_type
3. IF external + read: Check session (return session_required if missing)
4. Evaluate policy via PolicyEngine
5. Return decision: allow, deny, require_confirmation, session_required
6. Log operation to audit log

Example:
  request("claude_desktop", "read", "workspace/Status.md")
  → No session: {"status": "session_required", "session_id": "sess_abc"}
  → With session: {"status": "allow", "content": "..."}
"""

import yaml
import os
import sys
import json
import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, Tuple, Literal, Any
from dataclasses import dataclass

# Cross-domain imports: M2 components (Governance)
from Gepetto.M2.identity.session_manager import SessionManager
from Gepetto.M2.policy.policy_engine import PolicyEngine
from Gepetto.M2.identity.stores.sqlite_session_store import SQLiteSessionStore
from Gepetto.M2.identity.stores.sqlite_session_request_store import SQLiteSessionRequestStore
from Gepetto.M2.audit_logger import AuditLogger
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub

# Same-domain imports: EC/file_service components (S1)
from .file_ops import FileOperations, ClientLimits
from .write_executor import WriteExecutor


# ============================================================================
# Access Decision (Step 0 - Core Gatekeeper)
# ============================================================================

DecisionStatus = Literal[
    "allow",
    "denied",
    "session_required",
    "pending_confirmation",
    "error",
]


@dataclass
class AccessDecision:
    """
    Central access decision result.
    
    Returned by AccessService.check_access() to provide a deterministic
    decision that adapters translate into responses.
    """
    status: DecisionStatus
    client_id: str
    client_type: str
    action: str
    path: str
    reason: Optional[str] = None
    request_id: Optional[str] = None
    expires_at: Optional[str] = None
    meta: Optional[Dict[str, Any]] = None


class AccessService:
    """
    Central Access Service orchestrator
    """
    
    def __init__(self, config_dir: str = None, policies_dir: str = None):
        """
        Initialize Access Service
        
        Args:
            config_dir: Path to config directory (default: ./config)
            policies_dir: Path to MK/policies/ directory (default: auto-resolve)
                          Resolution order: parameter → ENV → relative fallback
        """
        if config_dir is None:
            config_dir = os.path.join(os.path.dirname(__file__), 'config')
        
        self.config_dir = config_dir
        
        # Policy directory resolution (Phase 2.20):
        # 1. Explicit parameter (tests, DI)
        # 2. ENV override (deployment portability)
        # 3. Fallback: relative to config_dir (production default)
        if policies_dir:
            self.policies_dir = str(policies_dir)
        elif os.environ.get('GEPETTO_POLICIES_DIR'):
            self.policies_dir = os.environ['GEPETTO_POLICIES_DIR']
        else:
            self.policies_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(config_dir))),
                'MK', 'policies'
            )
        
        # Load configuration
        self.service_config = self._load_yaml('service.yaml')
        self.clients_config = self._load_yaml('clients.yaml', from_policies=True)
        self.zones_config = self._load_yaml('zones.yaml', from_policies=True)
        
        # Extract workspace root: ENV override > service.yaml (Phase 2.10 portability)
        workspace_root_str = (
            os.environ.get('GEPETTO_WORKSPACE_ROOT')
            or self.service_config.get('workspace', {}).get('root', '')
        )
        if not workspace_root_str:
            raise ValueError(
                "workspace.root not configured. "
                "Create config/service.yaml from service.yaml.template "
                "or set GEPETTO_WORKSPACE_ROOT environment variable."
            )
        self.workspace_root = Path(workspace_root_str)
        session_timeout = self.service_config['sessions']['timeout_minutes']
        
        # Data directory setup (BEFORE component init)
        # relative to config_dir parent (not code location!)
        # This makes paths testable - tests can use temp config_dir
        config_path = Path(config_dir)
        data_dir = config_path.parent / "data"
        data_dir.mkdir(exist_ok=True)
        
        # Initialize components with SQLite (WP-2.7)
        db_file = data_dir / "access.db"
        self.session_store = SQLiteSessionStore(db_file)
        self.session_request_store = SQLiteSessionRequestStore(db_file)
        self.session_manager = SessionManager(self.session_store, session_timeout)
        
        # Startup cleanup (Gemini recommendation)
        cleaned_exec = self.session_request_store.cleanup_old_executed(hours=24)
        if cleaned_exec > 0:
            print(f"[AccessService] Startup: cleaned {cleaned_exec} old executed_requests")
        
        cleaned_sessions = self.session_store.cleanup_expired(datetime.now())
        if cleaned_sessions > 0:
            print(f"[AccessService] Startup: cleaned {cleaned_sessions} expired sessions")
        
        self.policy_engine = PolicyEngine(
            self.zones_config['zones'],
            self.clients_config['clients'],
            str(self.workspace_root)
        )
        
        # Initialize file operations (ACCESS-2)
        self.file_ops = FileOperations(self.workspace_root)
        
        # Initialize audit logger (ACCESS-3)
        audit_log_path = config_path.parent / self.service_config['logging']['audit_log_path']
        audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        self.audit_logger = AuditLogger(audit_log_path)
        
        # Initialize write executor (ACCESS-3)
        self.write_executor = WriteExecutor(
            workspace_root=self.workspace_root,
            file_ops=self.file_ops,
            audit_logger=self.audit_logger
        )
        
        # Initialize confirmation hub (ACCESS-3)
        queue_file = data_dir / "pending_queue.jsonl"
        payload_dir = data_dir / "pending_payloads"
        payload_dir.mkdir(exist_ok=True)
        
        self.confirmation_hub = ConfirmationHub(
            queue_file=queue_file,
            payload_dir=payload_dir,
            workspace_root=self.workspace_root,
            config=self.service_config,
            write_executor=self.write_executor,
            audit_logger=self.audit_logger
        )
        
        # Store DB file path for client settings (WP 3.3b)
        self.db_file = db_file
        self._init_client_settings()
        
        # Store raw config for adapters (ACCESS-2)
        self.config = type('Config', (), {
            'clients': self.clients_config['clients'],
            'zones': self.zones_config['zones'],
            'raw': self.service_config
        })()
        
        # Legacy audit log path (for old-style logging)
        self.audit_log_path = str(audit_log_path)
        
        # Ensure data directory exists
        os.makedirs(os.path.dirname(self.audit_log_path), exist_ok=True)
    
    def _load_yaml(self, filename: str, from_policies: bool = False) -> Dict:
        """Load YAML configuration file.
        
        Args:
            filename: YAML filename to load
            from_policies: If True, load from MK/policies/ instead of config/
        """
        base_dir = self.policies_dir if from_policies else self.config_dir
        path = os.path.join(base_dir, filename)
        with open(path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)
    
    def _update_workspace_root_in_config(self, new_root: str) -> None:
        """
        Update workspace.root in active service.yaml.
        
        INVARIANTS:
        - Only modifies service.yaml (NOT .example)
        - Removes 'allowed_roots' if present
        - Handles empty YAML files (safe_load → None)
        """
        config_path = os.path.join(self.config_dir, 'service.yaml')
        
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}  # Handle None!
        
        config.setdefault('workspace', {})
        config['workspace']['root'] = new_root
        config['workspace'].pop('allowed_roots', None)  # Cleanup
        
        with open(config_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)
    
    def reload_config(self) -> None:
        """
        Reload ALL config files and reinitialize workspace-root-dependent components.
        
        FULL RELOAD (Phase 2.10c.3):
        - Reloads service.yaml, clients.yaml, zones.yaml
        - ENV-first root resolution (consistent with __init__)
        - Re-instantiates WriteExecutor (no stale file_ops references)
        - Re-wires ConfirmationHub (preserves in-flight queue state)
        """
        # 1. Reload ALL config files (not just service.yaml)
        self.service_config = self._load_yaml('service.yaml')
        self.clients_config = self._load_yaml('clients.yaml', from_policies=True)
        self.zones_config = self._load_yaml('zones.yaml', from_policies=True)
        
        old_root = self.workspace_root
        
        # 2. ENV-first root resolution (consistent with __init__)
        root_str = (
            os.environ.get('GEPETTO_WORKSPACE_ROOT')
            or self.service_config.get('workspace', {}).get('root', '')
        )
        
        try:
            self.workspace_root = Path(root_str).resolve()
        except Exception:
            # Fallback: Use raw path if resolve() fails (UNC edge case)
            self.workspace_root = Path(root_str)
        
        # 3. Re-instantiate all file-I/O components (no stale references)
        self.policy_engine = PolicyEngine(
            self.zones_config['zones'],
            self.clients_config['clients'],
            str(self.workspace_root)
        )
        
        self.file_ops = FileOperations(self.workspace_root)
        
        self.write_executor = WriteExecutor(
            workspace_root=self.workspace_root,
            file_ops=self.file_ops,
            audit_logger=self.audit_logger
        )
        
        # Re-wire ConfirmationHub (NOT re-instantiated: preserves queue state)
        self.confirmation_hub.workspace_root = self.workspace_root
        self.confirmation_hub.write_executor = self.write_executor
        
        # 4. Audit log
        self.audit_logger.log_sync(
            client_id="system",
            action="config_reload",
            path="",
            result="success",
            event="config_reloaded",
            old_root=str(old_root),
            new_root=str(self.workspace_root)
        )
    
    def apply_workspace_root_change(self, new_root: str) -> Dict[str, Any]:
        """
        Apply workspace root change and invalidate all sessions/requests.
        
        CRITICAL INVARIANT (WP-2.7):
        1. Increment root_revision (DB first = master)
        2. Delete ALL active sessions
        3. Delete ALL pending session requests
        4. Update workspace_root (in-memory)
        5. Persist config (secondary)
        6. Log audit trail
        
        Args:
            new_root: New workspace root (must be absolute path)
        
        Returns:
            dict with change summary
        
        Raises:
            ValueError: If new_root invalid or not absolute
            RuntimeError: If critical error during state update
        """
        # 1. Validate
        new_root_path = Path(new_root)
        if not new_root_path.is_absolute():
            raise ValueError(f"Root must be absolute path: {new_root}")
        
        try:
            new_root_path = new_root_path.resolve()
        except Exception as e:
            raise ValueError(f"Path resolution failed: {e}")
        
        if not new_root_path.exists():
            raise ValueError(f"Root does not exist: {new_root}")
        
        if not new_root_path.is_dir():
            raise ValueError(f"Root is not a directory: {new_root}")
        
        old_root = str(self.workspace_root)
        new_root_resolved = str(new_root_path)
        new_revision = None
        sessions_deleted = 0
        requests_deleted = 0
        
        try:
            # DB operations first (DB is master state)
            # 2. Increment revision
            new_revision = self.session_store.increment_root_revision()
            
            # 3. Delete ALL sessions
            sessions_deleted = self.session_store.delete_all_sessions()
            
            # 4. Delete ALL session requests
            requests_deleted = self.session_request_store.delete_all_requests()
            
            # 5. Update workspace_root (in-memory)
            self.workspace_root = new_root_path
            
            # 6. Persist config (secondary, best-effort)
            try:
                self._update_workspace_root_in_config(new_root_resolved)
            except Exception as cfg_err:
                import logging
                logging.warning(f"Config persist failed (non-critical): {cfg_err}")
            
            # 7. Update ENV so reload_config() reads the new root (not the startup ENV override)
            os.environ['GEPETTO_WORKSPACE_ROOT'] = new_root_resolved
            
            # 8. Reload config → reinitializes file_ops, policy_engine, write_executor, confirmation_hub
            self.reload_config()
            
        except Exception as e:
            # CRITICAL: DB state may be inconsistent with RAM
            import logging
            logging.critical(
                f"CRITICAL ERROR during workspace_root_change: {e}\n"
                f"  old_root: {old_root}\n"
                f"  new_root: {new_root_resolved}\n"
                f"  revision: {new_revision}\n"
                f"  sessions_deleted: {sessions_deleted}\n"
                f"  requests_deleted: {requests_deleted}\n"
                f"  ACTION REQUIRED: Check DB state and restart service!"
            )
            raise RuntimeError(
                f"Critical error during root change: {e}. "
                f"Service restart required!"
            ) from e
        
        # 9. Audit log for the root change itself (non-critical, best-effort)
        #    (reload_config() already logs a separate 'config_reload' event)
        try:
            self.audit_logger.log_sync(
                client_id="admin",
                action="workspace_root_change",
                path=new_root_resolved,
                result="success",
                event="workspace_root_changed",
                old_root=old_root,
                new_root=new_root_resolved,
                root_revision=new_revision,
                sessions_revoked=sessions_deleted,
                requests_cleared=requests_deleted
            )
        except Exception as audit_err:
            import logging
            logging.warning(f"Audit log failed for root change: {audit_err}")
        
        return {
            "status": "ok",
            "old_root": old_root,
            "new_root": new_root_resolved,
            "root_revision": new_revision,
            "sessions_revoked": sessions_deleted,
            "requests_cleared": requests_deleted
        }
    
    def _is_within_workspace(self, requested_path: str) -> Tuple[bool, Optional[Path], str]:
        """
        Check if requested path is within workspace root.
        
        CRITICAL SECURITY:
        - Handles path traversal attacks (../../)
        - Handles symlinks (resolve both paths)
        - Handles Windows drive letters (C: vs D:)
        - Handles UNC paths (\\\\server\\share - may have empty drive)
        
        Args:
            requested_path: Path from client (relative or absolute)
            
        Returns:
            (is_valid, resolved_path, error_msg)
            
        Examples:
            >>> _is_within_workspace("workspace/Status.md")
            (True, Path("D:/ai/workspace/Status.md"), "")
            
            >>> _is_within_workspace("../../Windows/System32")
            (False, Path("C:/Windows/System32"), "path outside workspace root")
            
            >>> _is_within_workspace("C:\\\\other")  # Different drive
            (False, Path("C:/other"), "path on different drive: C: != D:")
        """
        try:
            # 1. Convert to absolute
            req_path = Path(requested_path)
            
            if not req_path.is_absolute():
                # Relative path: join with workspace root
                abs_path = (self.workspace_root / req_path).resolve()
            else:
                # Absolute path: resolve directly
                abs_path = req_path.resolve()
            
            # 2. Resolve workspace root (handles symlinks in root path)
            workspace_resolved = self.workspace_root.resolve()
            
            # 3. WINDOWS: Check drive letters match
            # UNC paths may have empty drive - handle gracefully
            if hasattr(abs_path, 'drive') and hasattr(workspace_resolved, 'drive'):
                abs_drive = abs_path.drive.lower() if abs_path.drive else ""
                ws_drive = workspace_resolved.drive.lower() if workspace_resolved.drive else ""
                
                # One has drive, other doesn't - DENY
                if bool(abs_drive) != bool(ws_drive):
                    return (
                        False,
                        abs_path,
                        f"path drive mismatch: '{abs_drive}' vs '{ws_drive}'"
                    )
                
                # Both have drives but different - DENY
                if abs_drive and ws_drive and abs_drive != ws_drive:
                    return (
                        False,
                        abs_path,
                        f"path on different drive: {abs_drive} != {ws_drive}"
                    )
            
            # 4. Boundary check
            try:
                abs_path.relative_to(workspace_resolved)
                return (True, abs_path, "")
            except ValueError:
                return (False, abs_path, "path outside workspace root")
                
        except Exception as e:
            return (False, None, f"path resolution failed: {e}")
    
    # ========================================================================
    # Client Settings DB (WP 3.3b — AD-3.15)
    # ========================================================================
    
    def _init_client_settings(self):
        """
        Create client_settings table and seed from clients.yaml.
        
        DB-wins: existing rows are never overwritten by YAML.
        Only inserts new clients that don't yet have a DB row.
        """
        conn = sqlite3.connect(str(self.db_file))
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS client_settings (
                    client_id          TEXT PRIMARY KEY,
                    read_auto_approve  INTEGER DEFAULT 0,
                    write_auto_approve INTEGER DEFAULT 0,
                    updated_at         TEXT NOT NULL,
                    updated_by         TEXT DEFAULT 'system'
                )
            """)
            conn.commit()
            
            # Seed from clients.yaml (DB-wins: skip existing rows)
            clients = self.clients_config.get('clients', {})
            now = datetime.now().isoformat()
            for cid, cdata in clients.items():
                confirmation = cdata.get('confirmation', {})
                read_auto = 1 if confirmation.get('read') == 'auto' else 0
                write_auto = 1 if confirmation.get('write') == 'auto' else 0
                conn.execute(
                    "INSERT OR IGNORE INTO client_settings "
                    "(client_id, read_auto_approve, write_auto_approve, updated_at, updated_by) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (cid, read_auto, write_auto, now, 'yaml_seed')
                )
            conn.commit()
        finally:
            conn.close()
    
    def _get_write_auto_approve(self, client_id: str) -> bool:
        """
        Check if client has write auto-approve enabled.
        
        Fallback chain: DB → clients.yaml confirmation → default False (fail closed).
        """
        # Try DB first
        conn = sqlite3.connect(str(self.db_file))
        try:
            row = conn.execute(
                "SELECT write_auto_approve FROM client_settings WHERE client_id = ?",
                (client_id,)
            ).fetchone()
            if row is not None:
                return bool(row[0])
        finally:
            conn.close()
        
        # Fallback: clients.yaml
        clients = self.clients_config.get('clients', {})
        cdata = clients.get(client_id, {})
        confirmation = cdata.get('confirmation', {})
        return confirmation.get('write') == 'auto'
    
    def _get_read_auto_approve(self, client_id: str) -> bool:
        """
        Check if client has read auto-approve enabled.
        
        Fallback chain: DB → clients.yaml confirmation → default False (fail closed).
        """
        conn = sqlite3.connect(str(self.db_file))
        try:
            row = conn.execute(
                "SELECT read_auto_approve FROM client_settings WHERE client_id = ?",
                (client_id,)
            ).fetchone()
            if row is not None:
                return bool(row[0])
        finally:
            conn.close()
        
        # Fallback: clients.yaml
        clients = self.clients_config.get('clients', {})
        cdata = clients.get(client_id, {})
        confirmation = cdata.get('confirmation', {})
        return confirmation.get('read') == 'auto'
    
    def get_all_client_settings(self) -> list:
        """
        Get all client settings for API/UI.
        Returns list of dicts with client_id, read_auto_approve, write_auto_approve.
        """
        conn = sqlite3.connect(str(self.db_file))
        try:
            rows = conn.execute(
                "SELECT client_id, read_auto_approve, write_auto_approve, "
                "updated_at, updated_by FROM client_settings ORDER BY client_id"
            ).fetchall()
            return [
                {
                    "client_id": r[0],
                    "read_auto_approve": bool(r[1]),
                    "write_auto_approve": bool(r[2]),
                    "updated_at": r[3],
                    "updated_by": r[4],
                }
                for r in rows
            ]
        finally:
            conn.close()
    
    def update_client_settings(
        self, client_id: str, read_auto_approve: bool = None,
        write_auto_approve: bool = None, updated_by: str = "ui"
    ) -> bool:
        """
        Update client approval settings. Returns True if row was updated.
        Only updates fields that are not None.
        """
        conn = sqlite3.connect(str(self.db_file))
        try:
            # Check client exists
            row = conn.execute(
                "SELECT 1 FROM client_settings WHERE client_id = ?",
                (client_id,)
            ).fetchone()
            if not row:
                return False
            
            updates = []
            params = []
            if read_auto_approve is not None:
                updates.append("read_auto_approve = ?")
                params.append(1 if read_auto_approve else 0)
            if write_auto_approve is not None:
                updates.append("write_auto_approve = ?")
                params.append(1 if write_auto_approve else 0)
            
            if not updates:
                return True  # Nothing to update
            
            updates.append("updated_at = ?")
            params.append(datetime.now().isoformat())
            updates.append("updated_by = ?")
            params.append(updated_by)
            params.append(client_id)
            
            conn.execute(
                f"UPDATE client_settings SET {', '.join(updates)} WHERE client_id = ?",
                params
            )
            conn.commit()
            return True
        finally:
            conn.close()
    
    # ========================================================================
    # Core Gatekeeper (Step 0 - Central Access Control)
    # ========================================================================
    
    def check_access(self, client_id: str, action: str, path: str) -> AccessDecision:
        """
        Central access control gatekeeper.
        
        Performs all governance checks and returns a deterministic decision.
        Adapters MUST use this method instead of calling policy/session directly.
        
        Args:
            client_id: Client identifier (e.g., 'claude_desktop', 'spark_llm')
            action: Action type (granular: 'list', 'read_preview', 'read_tail', 'read_range', 'write', 'append', 'edit')
            path: Relative path from workspace root
        
        Returns:
            AccessDecision with status and metadata
        
        Decision Flow:
            0. Workspace boundary check (HARD DENY outside root)
            0.5 File existence + type check (BEFORE session gate!)
            1. Client exists?
            2. Session gate (external + read_* and list)
            3. Policy evaluation (ALL actions; deny is terminal)
            4. Write/Append/Edit → pending_confirmation (only if policy does not deny)
            5. Read allowed → allow
        """
        # 0) WORKSPACE BOUNDARY CHECK (before all other checks)
        is_valid, resolved_path, error_msg = self._is_within_workspace(path)
        
        if not is_valid:
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type="unknown",  # Don't lookup yet
                action=action,
                path=path,
                reason=f"workspace_boundary_violation: {error_msg}"
            )
        
        # 0.5) FILE EXISTENCE + TYPE CHECK (before session gate!)
        # Prevents session requests for non-existent paths
        if action in ("read_preview", "read_tail", "read_range"):
            if not resolved_path.exists():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type="unknown",
                    action=action,
                    path=path,
                    reason="file_not_found"
                )
            if not resolved_path.is_file():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type="unknown",
                    action=action,
                    path=path,
                    reason="not_a_file"
                )
        
        if action in ("list", "tree", "search_content"):
            if not resolved_path.exists():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type="unknown",
                    action=action,
                    path=path,
                    reason="path_not_found"
                )
            if not resolved_path.is_dir():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type="unknown",
                    action=action,
                    path=path,
                    reason="not_a_directory"
                )
        
        # For edit/append/delete: require file exists
        if action in ("edit", "append", "delete"):
            if not resolved_path.exists():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type="unknown",
                    action=action,
                    path=path,
                    reason="file_not_found"
                )
            if not resolved_path.is_file():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type="unknown",
                    action=action,
                    path=path,
                    reason="not_a_file"
                )
        
        # 1) Check if client exists
        # Support both dict (canonical) and list (legacy) formats
        clients = self.clients_config['clients']
        
        if isinstance(clients, dict):
            # Dict format (canonical): {"gepetto_ui": {"type": "local_remote"}, ...}
            client = clients.get(client_id)
            if client:
                # Add 'id' for consistency with list format
                client = {**client, 'id': client_id}
        else:
            # List format (legacy): [{"id": "gepetto_ui", "type": "local_remote"}, ...]
            # WARN: Legacy format detected - governance clarity demands migration
            import logging
            logging.warning(
                f"Legacy list format detected in clients.yaml. "
                f"Migrate to dict format: clients: {{client_id: {{type: ...}}}}. "
                f"Legacy support will be removed in future versions."
            )
            client = next((c for c in clients if c.get('id') == client_id), None)
        
        if not client:
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type="unknown",
                action=action,
                path=path,
                reason="unknown_client"
            )
        
        client_type = client['type']
        
        # 2) Read gate (ALL client types — INV-4 Unified Client Model)
        #    read_auto_approve=True  → skip gate entirely
        #    read_auto_approve=False → external: session workflow, local/admin: denied
        if action in ("read_preview", "read_tail", "read_range", "list", "tree", "search_content", "read") and not self._get_read_auto_approve(client_id):
            if client_type == "external":
                # External: session gate — create request, wait for approval
                current_revision = self.session_store.get_current_root_revision()
                session_id = self.session_manager.check_session(client_id, current_revision)
                if not session_id:
                    req = self.session_request_store.upsert(
                        client_id=client_id,
                        source_ip="unknown",  # TODO: Pass from adapter context
                        scopes=["read"],
                        reason="MCP read operation"
                    )
                    return AccessDecision(
                        status="session_required",
                        client_id=client_id,
                        client_type=client_type,
                        action=action,
                        path=path,
                        reason="no_active_session_pending_approval",
                        meta={
                            "request_created": True,
                            "requested_at": req.requested_at.isoformat()
                        }
                    )
                # Refresh session activity
                self.session_manager.refresh_session(client_id)
            else:
                # Local/admin: read not auto-approved → denied
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="read_not_auto_approved"
                )
        
        # 3) Policy evaluation (ALL actions; deny is terminal)
        policy_decision = self.policy_engine.evaluate(client_id, action, path)
        
        if policy_decision == "deny":
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type=client_type,
                action=action,
                path=path,
                reason="policy_deny"
            )
        
        # 4) Write/Append/Edit/Delete → auto-approve or pending_confirmation (WP 3.3b)
        if action in ("write", "append", "edit", "delete"):
            if self._get_write_auto_approve(client_id):
                return AccessDecision(
                    status="allow",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="write_auto_approved"
                )
            else:
                return AccessDecision(
                    status="pending_confirmation",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="writes_require_confirmation"
                )
        
        # 5) Read operation allowed
        return AccessDecision(
            status="allow",
            client_id=client_id,
            client_type=client_type,
            action=action,
            path=path
        )
    
    def get_client_limits(self, client_id: str):
        """
        Get client limits for file operations.
        
        Args:
            client_id: Client identifier
        
        Returns:
            ClientLimits object or None if client not found
        """
        client = self.clients_config['clients'].get(client_id)
        if not client:
            return None
        
        limits_config = client.get('limits', {})
        return ClientLimits(
            max_lines=limits_config.get('max_lines', 150),
            max_bytes=limits_config.get('max_bytes', 15000),
            allow_full_file=limits_config.get('allow_full_file', False)
        )
    
    # ========================================================================
    # Legacy Request Handler (kept for backward compatibility)
    # ========================================================================
    
    def handle_request(
        self,
        client_id: str,
        action: str,
        path: str
    ) -> Tuple[str, Optional[Dict]]:
        """
        Handle access request with session-gate and policy evaluation
        
        Args:
            client_id: Client identifier
            action: Action type ("read", "write", "append")
            path: Relative path from workspace_root
            
        Returns:
            Tuple of (decision, metadata)
            decision: "allow", "deny", "require_confirmation", "session_required"
            metadata: Additional info (session_id, reason, etc.)
        """
        # Get client type
        client = self.clients_config['clients'].get(client_id)
        if not client:
            self._log_request(client_id, action, path, "denied", "unknown_client")
            return ("deny", {"reason": "Unknown client"})
        
        client_type = client['type']
        
        # Session-Gate: Check if external client requires session for read
        if action == "read" and self.session_manager.requires_session(client_type):
            current_revision = self.session_store.get_current_root_revision()
            session_id = self.session_manager.check_session(client_id, current_revision)
            
            if not session_id:
                # Create pending session
                new_session_id = self.session_manager.create_session(client_id, current_revision)
                self._log_request(client_id, action, path, "session_required", new_session_id)
                
                return ("session_required", {
                    "session_id": new_session_id,
                    "message": "Read session required. Awaiting admin approval.",
                    "client_id": client_id
                })
            
            # Refresh session activity
            self.session_manager.refresh_session(client_id)
        
        # Evaluate policy
        decision = self.policy_engine.evaluate(client_id, action, path)
        
        # Log request
        self._log_request(client_id, action, path, decision, None)
        
        # Return decision
        if decision == "deny":
            return ("deny", {"reason": "Policy denied access", "path": path, "action": action})
        elif decision == "require_confirmation":
            return ("require_confirmation", {
                "message": f"{action.capitalize()} operation requires confirmation",
                "path": path,
                "action": action
            })
        else:
            return ("allow", {"path": path, "action": action})
    
    def _log_request(
        self,
        client_id: str,
        action: str,
        path: str,
        result: str,
        metadata: Optional[str]
    ) -> None:
        """
        Log request to audit log
        
        Args:
            client_id: Client identifier
            action: Action type
            path: Requested path
            result: Request result
            metadata: Additional metadata (session_id, etc.)
        """
        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "client_id": client_id,
            "action": action,
            "path": path,
            "result": result
        }
        
        if metadata:
            log_entry["metadata"] = metadata
        
        # Append to JSONL log
        try:
            with open(self.audit_log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(log_entry) + '\n')
        except Exception as e:
            print(f"ERROR: Failed to write audit log: {e}", file=sys.stderr)
    
    def get_workspace_root(self) -> str:
        """Get current workspace root"""
        return str(self.workspace_root)
    
    def get_active_sessions(self) -> list:
        """Get list of active sessions"""
        return self.session_manager.list_active_sessions()
    
    def cleanup_expired_sessions(self) -> int:
        """Clean up expired sessions"""
        return self.session_manager.cleanup_expired_sessions()


def test_config_loading():
    """Test configuration loading"""
    print("=== Access Service Config Test ===\n")
    
    try:
        service = AccessService()
        
        print(f"✅ Service Config Loaded")
        print(f"   Workspace Root: {service.workspace_root}")
        print(f"   Session Timeout: {service.service_config['sessions']['timeout_minutes']} minutes")
        
        print(f"\n✅ Clients Loaded: {len(service.clients_config['clients'])} clients")
        for client_id in service.clients_config['clients'].keys():
            client = service.clients_config['clients'][client_id]
            print(f"   - {client_id}: {client['type']}")
        
        print(f"\n✅ Zones Loaded: {len(service.zones_config['zones'])} zones")
        for zone in service.zones_config['zones'][:5]:  # Show first 5
            print(f"   - {zone['name']}: {zone['path_prefix'] or '(default)'}")
        
        print(f"\n✅ Policy Engine Initialized")
        print(f"   Zone Count: {len(service.policy_engine.zones)}")
        
        print(f"\n✅ Session Manager Initialized")
        print(f"   Store Type: {type(service.session_store).__name__}")
        
        print(f"\n✅ Write Components Initialized (ACCESS-3)")
        print(f"   WriteExecutor: {type(service.write_executor).__name__}")
        print(f"   ConfirmationHub: {type(service.confirmation_hub).__name__}")
        print(f"   AuditLogger: {type(service.audit_logger).__name__}")
        
        print("\n=== All Config Tests Passed ===")
        return True
        
    except Exception as e:
        print(f"\n❌ Config Test Failed: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    # Test mode
    if len(sys.argv) > 1 and sys.argv[1] == "--test-config":
        success = test_config_loading()
        sys.exit(0 if success else 1)
    
    print("Access Service (ACCESS-3)")
    print("Usage: python access_service.py --test-config")
