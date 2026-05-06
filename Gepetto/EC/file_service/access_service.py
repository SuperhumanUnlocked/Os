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
#   session-gate logic, and audit logging. Orchestrates SessionManager,
#   ConfirmationHub, and per-client governance via MKStore. BL-046 Slice 1
#   C-2: reads client state from MKStore (MK/governance.db); clients.yaml
#   no longer loaded. BL-051 AP-11a: PolicyEngine code path retired —
#   per-client governance (workspace_root, read/write_auto_approve) is
#   the sole authorization surface.
# Version: "2.0.0"
# DocID: "acc1000005e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.SessionManager"
#   - "Gepetto.M2.Identity.Stores"
#   - "Gepetto.M2.Flow.ConfirmationHub"
#   - "Gepetto.EC.FileService.WriteExecutor"
#   - "Gepetto.MK.Governance.Store"
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""
Access Service - Central Filesystem Governance

Purpose: Request dispatch with session-gate and per-client governance
Dependencies: session_manager.py, MKStore, config YAMLs
Run: python access_service.py --test-config (for testing)
Error Handling: Returns structured responses, logs all operations

Request Flow:
1. Client request arrives (client_id, action, path)
2. Resolve client_id → client_type via MKStore
3. IF external + read: Check session (return session_required if missing)
4. Apply per-client governance (workspace_root + auto-approve flags)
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
import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, Tuple, Literal, Any
from dataclasses import dataclass

# Cross-domain imports: M2 components (Governance)
from Gepetto.M2.identity.session_manager import SessionManager
from Gepetto.M2.identity.stores.sqlite_session_store import SQLiteSessionStore
from Gepetto.M2.identity.stores.sqlite_session_request_store import SQLiteSessionRequestStore
from Gepetto.M2.audit_logger import AuditLogger
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub

# Cross-domain imports: MK governance (read-only, BL-046 Slice 1 C-2)
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling

# Same-domain imports: EC/file_service components (S1)
from .file_ops import FileOperations, ClientLimits
from .write_executor import WriteExecutor


# ============================================================================
# Constants
# ============================================================================

# Grace period after a session_request was denied. Within this window,
# repeated check_access calls return denied/session_request_recently_denied
# instead of creating a fresh pending request. After the grace period, the
# stale denied row is cleaned up and a new pending request is created.
# Prevents the deny -> re-pend -> deny -> re-pend infinite loop (F2).
SESSION_REQUEST_DENY_GRACE_SECONDS = 60


# Whitelist of action verbs accepted by check_access. Defense-in-depth
# fence (BL-051 AP-11a): unknown actions return denied with reason
# 'unknown_action'. Replaces the implicit denial that PolicyEngine's
# _ACTION_MAP provided pre-AP-11a. Keep in sync with the action branches
# below (read family, list/tree/search_content, write/append/edit/delete).
VALID_ACTIONS = frozenset({
    "read",
    "read_preview",
    "read_tail",
    "read_range",
    "list",
    "tree",
    "search_content",
    "write",
    "append",
    "edit",
    "delete",
})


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


# BL-051 AP-6: canonical reason string for ConfirmationHub pending requests
# rejected as a side-effect of a per-client workspace_root change. Mirrors
# Concept v0.8.4 §2.5 (Gemini-Pass-1 #4) which prescribes the status value
# ``rejected_workspace_change`` for those rejections.
WORKSPACE_ROOT_CHANGE_REJECT_REASON = "rejected_workspace_change"


class WorkspaceRootValidationError(ValueError):
    """
    Raised by ``apply_workspace_root_change_for_client`` when the
    proposed ``new_root`` is structurally invalid (does not exist on
    disk, is not a directory, or fails to resolve).

    Carries a structured ``reason`` code separate from the human-readable
    ``message``, so HTTP adapters can translate to a stable 400-body
    contract: ``{"error": "<reason>", "message": "<message>"}``.

    Reason codes (BL-051 AP-10.5b):
      - ``workspace_root_not_found``     - path does not exist on disk
      - ``workspace_root_not_directory`` - path exists but is not a directory
      - ``workspace_root_invalid``       - resolver failure (UNC edge,
                                           permission denied, etc.)

    Subclass of ``ValueError`` for backward compatibility with callers
    that catch ``ValueError`` from ``apply_workspace_root_change_for_client``
    (e.g. existing slot/display_name validation).
    """

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass
class AccessDecision:
    """
    Central access decision result.
    
    Returned by AccessService.check_access() to provide a deterministic
    decision that adapters translate into responses.

    Diagnostics fields (BL-051 AP-10.5b F6/F7) carry resolver context
    so callers can distinguish file-not-found-because-deleted from
    file-not-found-because-root-changed without re-running the resolver:
        resolved_path:           absolute, canonicalised path the
                                 resolver produced (None when the
                                 resolver did not run, e.g. unknown
                                 client / unoccupied slot).
        client_workspace_root:   the per-client root the resolver used
                                 (DB value at decision time, not the
                                 process-global self.workspace_root).
        requested_path_kind:     'relative' or 'absolute' — describes
                                 how the input path was interpreted.
    All three are set on BOTH success and failure when resolver info
    is available; they remain None for identity-only failure paths.

    Approval-axis fields (BL-051 AP-10.5b F1) describe HOW the decision
    was reached, separate from WHAT the decision was (status). Both are
    orthogonal: a successful read may be `auto+approved`, `session+approved`,
    or `workflow+approved` — the same status, three different paths.
        approval_mode:    'auto'     — bypassed approval workflow
                          'session'  — served by an active read-session
                          'workflow' — went through pending approval
                                       (request created, approved, rejected,
                                       or denied within grace window)
                          'none'     — no approval pathway applies (deny
                                       happened before any approval logic,
                                       e.g. unknown_client, policy_deny,
                                       boundary violation, file_not_found)
        approval_outcome: 'approved' — access granted
                          'denied'   — access refused (incl. operator deny
                                       within grace window for read sessions)
                          'rejected' — ConfirmationHub-specific: operator
                                       actively rejected a pending
                                       write-confirmation. Set ONLY by the
                                       MCP adapter after polling resolves
                                       to a `rejected` request status.
                          'pending'  — awaiting operator decision
                                       (session_required or pending_confirmation)
    Both fields are None for AccessDecisions where the approval axis is
    not yet meaningful (identity-only failures above the approval logic).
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
    resolved_path: Optional[str] = None
    client_workspace_root: Optional[str] = None
    requested_path_kind: Optional[str] = None
    approval_mode: Optional[str] = None
    approval_outcome: Optional[str] = None


class AccessService:
    """
    Central Access Service orchestrator
    """
    
    def __init__(
        self,
        config_dir: str = None,
        policies_dir: str = None,
        mk_db_path: str = None,
    ):
        """
        Initialize Access Service
        
        Args:
            config_dir:   Path to config directory (default: ./config)
            policies_dir: Path to MK/policies/ directory (default: auto-resolve)
                          Resolution order: parameter → ENV → relative fallback
            mk_db_path:   Path to MK/governance.db (default: repo-relative).
                          Resolution order: parameter → repo-relative default.
                          No ENV override (BL-046 Slice 1 C-2: matches the
                          pattern used by EC/registry/store.py — parameter
                          override for tests/DI, module-relative default for
                          production).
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
        
        # MK governance DB resolution (BL-046 Slice 1 C-2):
        # 1. Explicit parameter (tests, DI)
        # 2. Repo-relative default: <repo>/Gepetto/MK/governance/data/governance.db
        # No ENV override — the canonical location is fixed by the MK package
        # layout, identical to EC/registry/data/registry.db.
        if mk_db_path:
            self.mk_db_path = Path(mk_db_path)
        else:
            # access_service.py sits at
            # <repo>/Gepetto/EC/file_service/access_service.py
            # so parents[2] == <repo>/Gepetto.
            self.mk_db_path = (
                Path(__file__).resolve().parents[2]
                / "MK" / "governance" / "data" / "governance.db"
            )
        
        # Load YAML configuration.
        # clients.yaml is no longer loaded (C-2): MKStore is the source of
        # truth for client identity, authz flags, approvals, and limits.
        # The file stays on disk until E-1 but AccessService ignores it.
        # zones.yaml is no longer loaded (BL-051 AP-11a): per-client
        # governance via MKStore replaces zone-based policy evaluation.
        self.service_config = self._load_yaml('service.yaml')
        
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
        
        # MKStore — read-only typed access to MK/governance.db
        # (BL-046 Slice 1 C-2). Sole authorization surface for per-client
        # workspace_root and auto-approve flags (BL-051 AP-11a: PolicyEngine
        # code path retired).
        self.mk_store = MKStore(self.mk_db_path)
        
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
        
        # access.db still holds sessions + session_requests (+ legacy
        # client_settings table until E-1 drops it). Kept accessible
        # for MCPAdapter via session_store / session_request_store.
        self.db_file = db_file
        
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
        Reload config files and reinitialize workspace-root-dependent components.
        
        FULL RELOAD (BL-046 Slice 1 C-2):
        - Reloads service.yaml (clients.yaml removed in C-2,
          zones.yaml removed in BL-051 AP-11a)
        - ENV-first root resolution (consistent with __init__)
        - Re-instantiates WriteExecutor (no stale file_ops references)
        - Re-wires ConfirmationHub (preserves in-flight queue state)
        
        MKStore is NOT rebuilt: the governance DB path does not change
        through config reload, and MKStore holds no cached state.
        """
        # 1. Reload config files (clients.yaml removed in C-2,
        # zones.yaml removed in BL-051 AP-11a)
        self.service_config = self._load_yaml('service.yaml')
        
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
            
            # 8. Reload config → reinitializes file_ops, write_executor, confirmation_hub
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
    
    def apply_workspace_root_change_for_client(
        self,
        slot_id: str,
        new_root: str,
        *,
        actor: str = "admin",
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Apply a per-client workspace_root change (BL-051 AP-6).

        Replaces the legacy global ``apply_workspace_root_change`` for the
        per-client surface. Side-effects are scoped to the target slot:
        sessions and pending requests of OTHER clients are untouched.

        Idempotent: when ``new_root`` already equals ``client.workspace_root``
        the call short-circuits before any session/pending invalidation
        (Concept §2.4 querschnitt #1, no-side-effect rule).

        Side-effect order on a real change (Concept §2.5):
          1. ``GovernanceTooling.set_workspace_root`` writes the new root.
          2. Pending **write-confirmation** requests in ConfirmationHub
             (per-client) are rejected with reason
             ``WORKSPACE_ROOT_CHANGE_REJECT_REASON``. Audit-trail is
             preserved via ``ConfirmationHub.reject_request``.
          3. Pending **read-session-approval** requests in
             ``session_request_store`` are deleted (no per-record reject
             API exists; PRIMARY KEY is ``client_id``).
          4. The active session in ``session_store`` is deleted.
          5. An audit event is logged with ``correlation_id`` for
             cross-system traceability (Concept §2.4 querschnitt #2).

        ``self.workspace_root`` (global) is intentionally NOT touched —
        per-client roots live in ``governance.db.clients.workspace_root``
        and ``check_access`` reads them from there.

        Args:
            slot_id: Target slot ID (one of the seven canonical slots).
            new_root: New workspace root for this slot. Validated by
                     ``GovernanceTooling.set_workspace_root`` (rejects
                     empty / whitespace-only strings).
            actor: Logical operator name written to ``updated_by``.
            correlation_id: Optional ``X-Correlation-Id`` value, threaded
                           through to the audit event.

        Returns:
            Dict summarising the change. Keys:
                status: ``"ok"`` | ``"noop"``
                slot_id: echo of the input
                old_root: previous value (may be ``None``)
                new_root: applied value (echo of the input)
                pending_writes_rejected: count of ConfirmationHub
                    requests rejected.
                session_requests_cleared: ``0`` or ``1`` (one row max
                    per client by schema).
                sessions_revoked: ``0`` or ``1``.
                correlation_id: echo of the input (or ``None``).

        Raises:
            ValueError: ``slot_id`` is unknown, unoccupied, or
                       ``new_root`` is empty / whitespace-only
                       (propagated from ``GovernanceTooling``).
            WorkspaceRootValidationError: ``new_root`` is structurally
                       invalid. Subclass of ``ValueError``. Carries a
                       ``reason`` code:
                         - ``workspace_root_not_found``
                         - ``workspace_root_not_directory``
                         - ``workspace_root_invalid``
                       Validation runs BEFORE the idempotency check and
                       BEFORE any side-effect (no session/pending
                       invalidation, no DB write) — an invalid root is
                       rejected even when it equals ``client.workspace_root``
                       (idempotency must not preserve a broken root).
        """
        client = self.mk_store.get_client(slot_id)
        if client is None:
            raise ValueError(f"unknown slot: {slot_id}")
        if client.display_name is None:
            raise ValueError(f"slot is unoccupied (no display_name): {slot_id}")

        # F5 (BL-051 AP-10.5b): Eager path validation BEFORE idempotency
        # check and BEFORE side-effects. An invalid new_root must never
        # be persisted, even if it equals the current value (idempotency
        # must not preserve a broken root, e.g. a directory deleted on
        # disk after initial set).
        try:
            resolved = Path(new_root).expanduser().resolve(strict=False)
        except OSError as e:
            raise WorkspaceRootValidationError(
                reason="workspace_root_invalid",
                message=f"Workspace root path could not be resolved: {new_root} ({e})",
            )
        if not resolved.exists():
            raise WorkspaceRootValidationError(
                reason="workspace_root_not_found",
                message=f"Workspace root path does not exist: {new_root}",
            )
        if not resolved.is_dir():
            raise WorkspaceRootValidationError(
                reason="workspace_root_not_directory",
                message=f"Workspace root path is not a directory: {new_root}",
            )

        old_root = client.workspace_root

        # Idempotency: same value → noop, no side-effects.
        if old_root == new_root:
            return {
                "status": "noop",
                "slot_id": slot_id,
                "old_root": old_root,
                "new_root": new_root,
                "pending_writes_rejected": 0,
                "session_requests_cleared": 0,
                "sessions_revoked": 0,
                "correlation_id": correlation_id,
            }

        # 1. Write the new root via the canonical MK schreib-Surface.
        tooling = GovernanceTooling(self.mk_db_path)
        tooling.set_workspace_root(slot_id, new_root, actor=actor)

        # 2. Reject pending write-confirmation requests for this client.
        # ``reject_request`` writes a JSONL ``rejected`` event and
        # cleans the payload file — audit trail preserved.
        pending = self.confirmation_hub.get_pending_requests(client_id=slot_id)
        pending_writes_rejected = 0
        for req in pending:
            result = self.confirmation_hub.reject_request(
                req["request_id"],
                reason=WORKSPACE_ROOT_CHANGE_REJECT_REASON,
            )
            if result.get("status") == "success":
                pending_writes_rejected += 1

        # 3. Drop pending read-session-approval requests for this client.
        # SQLiteSessionRequestStore has no per-record reject API; the
        # PK is client_id, so delete() is the canonical surface.
        existing_request = self.session_request_store.get(slot_id)
        if existing_request is not None:
            self.session_request_store.delete(slot_id)
            session_requests_cleared = 1
        else:
            session_requests_cleared = 0

        # 4. Drop the active session for this client (if any).
        existing_session = self.session_store.get(slot_id)
        if existing_session is not None:
            self.session_store.delete(slot_id)
            sessions_revoked = 1
        else:
            sessions_revoked = 0

        # 5. Audit event (best-effort, non-critical).
        try:
            self.audit_logger.log_sync(
                client_id=actor,
                action="workspace_root_change_for_client",
                path=new_root,
                result="success",
                event="workspace_root_changed_for_client",
                slot_id=slot_id,
                old_root=old_root,
                new_root=new_root,
                pending_writes_rejected=pending_writes_rejected,
                session_requests_cleared=session_requests_cleared,
                sessions_revoked=sessions_revoked,
                correlation_id=correlation_id,
            )
        except Exception as audit_err:
            import logging
            logging.warning(
                f"Audit log failed for per-client root change: {audit_err}"
            )

        return {
            "status": "ok",
            "slot_id": slot_id,
            "old_root": old_root,
            "new_root": new_root,
            "pending_writes_rejected": pending_writes_rejected,
            "session_requests_cleared": session_requests_cleared,
            "sessions_revoked": sessions_revoked,
            "correlation_id": correlation_id,
        }
    
    def preview_workspace_root_change_for_client(
        self,
        slot_id: str,
        proposed_root: str,
    ) -> "WorkspaceRootChangePreviewDTO":
        """Preview the side-effects of a per-client workspace_root change.

        Read-only: no DB writes, no session/pending invalidation. Returns
        a :class:`WorkspaceRootChangePreviewDTO` describing exactly what
        the corresponding ``apply_workspace_root_change_for_client`` call
        would invalidate, across the three orthogonal pending-state
        stores (Concept §2.5, AP-6 extension):

          1. Active session in ``SessionStore`` (PRIMARY KEY ``client_id``,
             so the list holds 0 or 1 entry).
          2. Pending read-session-approval request in
             ``SQLiteSessionRequestStore`` (PRIMARY KEY ``client_id``,
             so a flag is sufficient).
          3. Pending write-confirmation requests in ``ConfirmationHub``
             JSONL (0..N per slot).

        Preview is **advisory** — the apply call recomputes affected
        sessions and pending requests at commit time. No snapshot token
        is exchanged.

        When ``proposed_root == client.workspace_root``: returns a DTO
        with empty lists and all ``would_invalidate_*`` flags set to
        ``False`` (idempotent identity preview).

        Args:
            slot_id: Target slot ID.
            proposed_root: Hypothetical new workspace root.

        Returns:
            ``WorkspaceRootChangePreviewDTO``.

        Raises:
            ValueError: ``slot_id`` is unknown or unoccupied.
        """
        # Lazy import to avoid circular dependency at module import time:
        # the DTO module imports nothing from access_service, but importing
        # it at top-level here would couple the gatekeeper to the DTO layer
        # for every consumer. Lazy import keeps the boundary clean.
        from Gepetto.EC.file_service.dtos.ui.governance import (
            WorkspaceRootChangePreviewDTO,
        )

        client = self.mk_store.get_client(slot_id)
        if client is None:
            raise ValueError(f"unknown slot: {slot_id}")
        if client.display_name is None:
            raise ValueError(f"slot is unoccupied (no display_name): {slot_id}")

        current_root = client.workspace_root

        # Identity case: no change → nothing affected.
        if current_root == proposed_root:
            return WorkspaceRootChangePreviewDTO(
                current_root=current_root,
                proposed_root=proposed_root,
                would_invalidate_active_session=False,
                affected_session_ids=[],
                would_invalidate_session_request=False,
                would_invalidate_pending_writes=False,
                affected_pending_request_ids=[],
            )

        # Active session (0..1 row).
        existing_session = self.session_store.get(slot_id)
        if existing_session is not None:
            affected_session_ids = [existing_session.session_id]
            would_invalidate_active_session = True
        else:
            affected_session_ids = []
            would_invalidate_active_session = False

        # Pending read-session-approval request (0..1 row).
        existing_request = self.session_request_store.get(slot_id)
        would_invalidate_session_request = existing_request is not None

        # Pending write-confirmation requests (0..N rows).
        pending = self.confirmation_hub.get_pending_requests(client_id=slot_id)
        affected_pending_request_ids = [req["request_id"] for req in pending]
        would_invalidate_pending_writes = bool(affected_pending_request_ids)

        return WorkspaceRootChangePreviewDTO(
            current_root=current_root,
            proposed_root=proposed_root,
            would_invalidate_active_session=would_invalidate_active_session,
            affected_session_ids=affected_session_ids,
            would_invalidate_session_request=would_invalidate_session_request,
            would_invalidate_pending_writes=would_invalidate_pending_writes,
            affected_pending_request_ids=affected_pending_request_ids,
        )
    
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
    
    def _is_within_client_root(
        self,
        client_root: str,
        requested_path: str,
    ) -> Tuple[bool, Optional[Path], str, str]:
        """
        Per-client variant of _is_within_workspace (BL-051 AP-6).
        
        Resolves both the client's workspace_root and the requested
        path, then checks containment with the same Windows-aware drive
        and UNC handling as the global helper. Used by check_access
        Step 0b for per-client boundary enforcement.
        
        The global self.workspace_root is intentionally NOT consulted
        (no defense-in-depth ceiling — per BL-051 §2.7 S3 the per-client
        root is the boundary).
        
        Args:
            client_root: client.workspace_root from MK governance (must
                         not be None — caller is responsible for the
                         NULL-check earlier in check_access Step 0a).
            requested_path: Path from client (relative or absolute).
        
        Returns:
            (is_valid, resolved_path, error_msg, requested_path_kind)
            
            On success: (True, resolved_path, "", kind).
            On failure: (False, resolved_path_or_None, reason_string, kind).
            
            resolved_path is the canonicalized requested path; callers
            (Step 0.5 file-existence checks) reuse it instead of
            re-resolving from raw input.

            requested_path_kind (BL-051 AP-10.5b F6/F7) is one of:
                'relative' — input was relative, joined to client_root
                             before resolution;
                'absolute' — input was absolute, resolved directly.
            Determined BEFORE the try/except so it is always available
            even when resolution fails.
        """
        # Determine kind up-front so it is always available, even if
        # path resolution raises.
        try:
            requested_path_kind = (
                "absolute" if Path(requested_path).is_absolute() else "relative"
            )
        except Exception:
            # Pathlib raised on the raw string — treat as relative for
            # diagnostics purposes; the resolver below will produce the
            # actual error reason.
            requested_path_kind = "relative"

        try:
            # 1. Resolve client root (handles symlinks in the root path)
            client_root_path = Path(client_root).resolve()
            
            # 2. Convert requested path to absolute
            req_path = Path(requested_path)
            
            if not req_path.is_absolute():
                # Relative path: join with client root, then resolve
                abs_path = (client_root_path / req_path).resolve()
            else:
                # Absolute path: resolve directly
                abs_path = req_path.resolve()
            
            # 3. WINDOWS: Check drive letters match (UNC paths may have
            #    empty drive — handle gracefully, identical to the
            #    global helper's logic).
            if hasattr(abs_path, 'drive') and hasattr(client_root_path, 'drive'):
                abs_drive = abs_path.drive.lower() if abs_path.drive else ""
                root_drive = client_root_path.drive.lower() if client_root_path.drive else ""
                
                # One has drive, other doesn't — DENY
                if bool(abs_drive) != bool(root_drive):
                    return (
                        False,
                        abs_path,
                        f"path drive mismatch: '{abs_drive}' vs '{root_drive}'",
                        requested_path_kind,
                    )
                
                # Both have drives but different — DENY
                if abs_drive and root_drive and abs_drive != root_drive:
                    return (
                        False,
                        abs_path,
                        f"path on different drive: {abs_drive} != {root_drive}",
                        requested_path_kind,
                    )
            
            # 4. Boundary check
            try:
                abs_path.relative_to(client_root_path)
                return (True, abs_path, "", requested_path_kind)
            except ValueError:
                return (
                    False,
                    abs_path,
                    "path outside client workspace root",
                    requested_path_kind,
                )
                
        except Exception as e:
            return (
                False,
                None,
                f"path resolution failed: {e}",
                requested_path_kind,
            )
    
    # ========================================================================
    # Client Settings (removed in BL-046 Slice 1 C-2)
    # ========================================================================
    # The legacy _init_client_settings / _get_read_auto_approve /
    # _get_write_auto_approve / get_all_client_settings /
    # update_client_settings methods were removed here. Client state
    # (identity, authz, approvals, limits) now lives in MK/governance.db
    # and is read via self.mk_store. The client_settings table in
    # access.db is superseded and will be dropped in E-1.
    #
    # The /ops/clients/* HTTP endpoint consumers of the removed methods
    # (http_endpoints_ops_clients.py) break intentionally at C-2. They
    # are rewired to MKStore.list_clients() / GovernanceTooling.set_approval
    # in C-3.
    #
    # BL-046 Slice 1 C-3 (2026-04-24, DR-4): rewire complete. All /ops/*
    # routes are additionally gated by MKStore.governance_authorized via
    # extract_and_validate_ops_client. The Actor≠Actor invariant remains
    # separately enforced via check_actor_non_identity in http_common.
    #
    # BL-051 AP-5 (2026-05-03): YAML-Mirror authz (approve_client_ids /
    # visible_client_ids) retired. governance_authorized is the single
    # source of truth for /ops/* authorization.
    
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
        
        Decision Flow (BL-051 AP-6 — per-client boundary):
            0a. Client lookup via MKStore (vorgezogen aus altem Step 1 —
                per-client boundary needs client context). Reasons:
                  - None                  → unknown_client
                  - display_name is None  → unoccupied_slot
                  - workspace_root None   → no_workspace_assigned
                  - policy_role is None   → unclassified_slot
            0b. Per-client workspace boundary check via
                _is_within_client_root. The global self.workspace_root
                is NOT consulted (no Safety Ceiling — BL-051 §2.7 S3).
            0.5 File existence + type check (BEFORE session gate!)
            2. Session gate (external + read_* and list)
            3. Per-client governance: write/read auto-approve flags decide
               (BL-051 AP-11a: PolicyEngine code path retired)
            4. Write/Append/Edit → pending_confirmation (only if write_auto_approve is false)
            5. Read allowed → allow
        """
        # 0) ACTION WHITELIST (BL-051 AP-11a defense-in-depth fence).
        #    Pre-AP-11a, PolicyEngine._ACTION_MAP denied unknown actions
        #    via Step 3. With Step 3 retired, validate the action verb
        #    here — BEFORE any client lookup or boundary work — so an
        #    unknown verb cannot fall through to Step 5 (read allow).
        if action not in VALID_ACTIONS:
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type="unknown",
                action=action,
                path=path,
                reason="unknown_action",
                approval_mode="none",
                approval_outcome="denied",
            )
        
        # 0a) CLIENT LOOKUP (vorgezogen aus altem Step 1).
        #     The per-client boundary check below requires client.workspace_root,
        #     so identity must be resolved first. Order of identity reasons
        #     mirrors the legacy Step 1 order to keep external behaviour stable.
        client = self.mk_store.get_client(client_id)
        
        if client is None:
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type="unknown",
                action=action,
                path=path,
                reason="unknown_client",
                approval_mode="none",
                approval_outcome="denied",
            )
        if client.display_name is None:
            # Reserved/unoccupied slot — no identity to evaluate.
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type=client.client_type,
                action=action,
                path=path,
                reason="unoccupied_slot",
                approval_mode="none",
                approval_outcome="denied",
            )
        if client.workspace_root is None:
            # BL-051 AP-6: NULL workspace_root means "no active boundary";
            # access denied per Concept v0.8.3 §2.5 (semantics ChatGPT-Pass-6 #4).
            # Reserved slots stay NULL; occupants must explicitly receive a root
            # via PUT /ops/clients/{slot_id}/workspace_root.
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type=client.client_type,
                action=action,
                path=path,
                reason="no_workspace_assigned",
                approval_mode="none",
                approval_outcome="denied",
            )
        if client.policy_role is None:
            # Unclassified slot — deny until `policy_role` column is dropped
            # in AP-11c. The legacy PolicyEngine code path (BL-051 AP-11a)
            # would also have denied here; this short-circuit preserves the
            # deny semantics with a clearer reason. Becomes mechanically
            # unreachable when AP-11c removes the column from the dataclass.
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type=client.client_type,
                action=action,
                path=path,
                reason="unclassified_slot",
                approval_mode="none",
                approval_outcome="denied",
            )
        
        client_type = client.client_type
        
        # 0b) PER-CLIENT WORKSPACE BOUNDARY CHECK (BL-051 AP-6).
        #     Replaces the legacy global _is_within_workspace check. The
        #     per-client root is THE boundary — no defence-in-depth via
        #     self.workspace_root (BL-051 §2.7 S3 explicit decision).
        is_valid, resolved_path, error_msg, requested_path_kind = self._is_within_client_root(
            client.workspace_root, path
        )

        # BL-051 AP-10.5b F6/F7: bundle resolver diagnostics so every
        # AccessDecision below this point carries `resolved_path`,
        # `client_workspace_root`, and `requested_path_kind`. This lets
        # callers distinguish file-not-found-because-deleted from
        # file-not-found-because-root-changed without re-running the
        # resolver. Identity-only failure paths above (unknown_client,
        # unoccupied_slot, no_workspace_assigned, unclassified_slot)
        # leave these fields None.
        #
        # BL-051 AP-10.5b F1: resolver-stage denials (boundary,
        # file_not_found, etc.) carry approval_mode='none' +
        # approval_outcome='denied' — the approval pathway never
        # came into play. Bundled here so all resolver-stage denied
        # returns inherit it via **diagnostics.
        diagnostics = {
            "resolved_path": str(resolved_path) if resolved_path is not None else None,
            "client_workspace_root": client.workspace_root,
            "requested_path_kind": requested_path_kind,
            "approval_mode": "none",
            "approval_outcome": "denied",
        }
        
        if not is_valid:
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type=client_type,
                action=action,
                path=path,
                reason=f"workspace_boundary_violation: {error_msg}",
                **diagnostics,
            )
        
        # 0.5) FILE EXISTENCE + TYPE CHECK (before session gate!)
        # Prevents session requests for non-existent paths.
        # Uses the canonicalised resolved_path from Step 0b — no re-resolve.
        if action in ("read_preview", "read_tail", "read_range"):
            if not resolved_path.exists():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="file_not_found",
                    **diagnostics,
                )
            if not resolved_path.is_file():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="not_a_file",
                    **diagnostics,
                )
        
        if action in ("list", "tree", "search_content"):
            if not resolved_path.exists():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="path_not_found",
                    **diagnostics,
                )
            if not resolved_path.is_dir():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="not_a_directory",
                    **diagnostics,
                )
        
        # For edit/append/delete: require file exists
        if action in ("edit", "append", "delete"):
            if not resolved_path.exists():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="file_not_found",
                    **diagnostics,
                )
            if not resolved_path.is_file():
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="not_a_file",
                    **diagnostics,
                )
        
        # 2) Read gate (ALL client types — INV-4 Unified Client Model)
        #    client.read_auto_approve=True  → skip gate entirely
        #    client.read_auto_approve=False → external: session workflow,
        #                                     local/admin: denied
        #
        # BL-051 AP-10.5b F1: track which read-path was taken so the final
        # allow-decision can populate approval_mode. None for non-read
        # actions (write/append/edit/delete) — those set their own mode
        # at the write-decision below.
        read_path_taken: Optional[str] = None
        is_read_action = action in (
            "read_preview", "read_tail", "read_range",
            "list", "tree", "search_content", "read",
        )
        if is_read_action and client.read_auto_approve:
            read_path_taken = "auto"

        if is_read_action and not client.read_auto_approve:
            if client_type == "external":
                # External: session gate — create request, wait for approval
                current_revision = self.session_store.get_current_root_revision()
                session_id = self.session_manager.check_session(client_id, current_revision)
                if not session_id:
                    # F2 fix: respect a recent denial. If the most recent
                    # session_request for this client was denied within the
                    # grace window, return denied instead of re-creating a
                    # pending request. This prevents the deny -> re-pend
                    # infinite loop. After the grace window, drop the stale
                    # denied row and proceed with a fresh pending request.
                    last_denial = self.session_request_store.get_latest_denial(client_id)
                    if last_denial is not None:
                        elapsed = (datetime.now() - last_denial).total_seconds()
                        if elapsed < SESSION_REQUEST_DENY_GRACE_SECONDS:
                            return AccessDecision(
                                status="denied",
                                client_id=client_id,
                                client_type=client_type,
                                action=action,
                                path=path,
                                reason="session_request_recently_denied",
                                meta={
                                    "denied_at": last_denial.isoformat(),
                                    "grace_seconds": SESSION_REQUEST_DENY_GRACE_SECONDS,
                                    "retry_after_seconds": int(
                                        SESSION_REQUEST_DENY_GRACE_SECONDS - elapsed
                                    )
                                },
                                **{
                                    **diagnostics,
                                    "approval_mode": "workflow",
                                    # ChatGPT-Schärfung: 'denied' (nicht 'rejected')
                                    # — 'rejected' bleibt ConfirmationHub-Konvention.
                                    "approval_outcome": "denied",
                                },
                            )
                        # Grace window elapsed — clear the stale denied row
                        # so the upsert below can create a fresh pending row.
                        self.session_request_store.delete(client_id)
                    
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
                        },
                        **{
                            **diagnostics,
                            "approval_mode": "workflow",
                            "approval_outcome": "pending",
                        },
                    )
                # Refresh session activity
                self.session_manager.refresh_session(client_id)
                # BL-051 AP-10.5b F1: session-hit path — final allow will
                # carry approval_mode='session'.
                read_path_taken = "session"
            else:
                # Local/admin: read not auto-approved → denied
                return AccessDecision(
                    status="denied",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="read_not_auto_approved",
                    **diagnostics,
                )
        
        # 3) Policy evaluation retired (BL-051 AP-11a). Per-client governance
        #    via MKStore (workspace_root + auto-approve flags) is the sole
        #    authorization surface. The boundary check (Step 0b) and the
        #    write/read-auto-approve flags below replace the zone-based
        #    deny path.
        
        # 4) Write/Append/Edit/Delete → auto-approve or pending_confirmation
        if action in ("write", "append", "edit", "delete"):
            if client.write_auto_approve:
                return AccessDecision(
                    status="allow",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="write_auto_approved",
                    **{
                        **diagnostics,
                        "approval_mode": "auto",
                        "approval_outcome": "approved",
                    },
                )
            else:
                return AccessDecision(
                    status="pending_confirmation",
                    client_id=client_id,
                    client_type=client_type,
                    action=action,
                    path=path,
                    reason="writes_require_confirmation",
                    **{
                        **diagnostics,
                        "approval_mode": "workflow",
                        "approval_outcome": "pending",
                    },
                )
        
        # 5) Read operation allowed
        #
        # BL-051 AP-10.5b F1: read_path_taken records whether the read
        # came in via auto-approve (read_auto_approve=True), via an
        # active session, or via a non-read action. For non-read actions
        # control would not reach here — writes return earlier.
        return AccessDecision(
            status="allow",
            client_id=client_id,
            client_type=client_type,
            action=action,
            path=path,
            **{
                **diagnostics,
                "approval_mode": read_path_taken,
                "approval_outcome": "approved",
            },
        )
    
    def get_client_limits(self, client_id: str):
        """
        Get client limits for file operations.
        
        BL-046 Slice 1 C-2: reads from MKStore. Preserves the legacy
        ``0 = unlimited`` semantics — the governance schema stores
        ``max_lines`` / ``max_bytes`` as ``NOT NULL DEFAULT 0`` and
        ClientLimits interprets 0 as "unlimited". Returns None for
        unknown or unoccupied slots (caller treats as "no client").
        
        Args:
            client_id: Slot identifier (e.g. 'external_1', 'internal_2').
        
        Returns:
            ClientLimits object, or None if the slot is unknown or
            unoccupied (display_name NULL).
        """
        client = self.mk_store.get_client(client_id)
        if client is None or client.display_name is None:
            return None
        
        # Defensive: dataclass types ``max_lines`` / ``max_bytes`` as
        # Optional[int] although the schema is NOT NULL DEFAULT 0. The
        # ``is not None`` check preserves ``0 = unlimited`` semantics
        # while tolerating a future Nullable column change.
        return ClientLimits(
            max_lines=client.max_lines if client.max_lines is not None else 0,
            max_bytes=client.max_bytes if client.max_bytes is not None else 0,
            allow_full_file=client.allow_full_file,
        )
    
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
        
        # BL-046 Slice 1 C-2: clients come from MKStore, not clients.yaml
        all_clients = service.mk_store.list_clients()
        occupied = [c for c in all_clients if c.display_name is not None]
        print(f"\n✅ Clients Loaded from MKStore: "
              f"{len(occupied)} occupied / {len(all_clients)} total slots")
        for c in occupied:
            print(f"   - {c.client_id}: {c.display_name} "
                  f"(type={c.client_type}, role={c.policy_role})")
        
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
