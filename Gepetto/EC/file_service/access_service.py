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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Main access service module with request dispatch, config loading,
#   and session-gate logic. Orchestrates SessionManager,
#   ConfirmationHub, and per-client governance via MKStore. Reads client
#   state from MKStore (MK/governance.db). Per-client governance
#   (workspace_root, read/write_auto_approve flags) is the sole
#   authorization surface.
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
Error Handling: Returns structured responses, returns structured decisions to adapters

Request Flow:
1. Client request arrives (client_id, action, path)
2. Resolve client_id → client_type via MKStore
3. IF external + read: Check session (return session_required if missing)
4. Apply per-client governance (workspace_root + auto-approve flags)
5. Return decision: allow, deny, require_confirmation, session_required

Example:
  request("claude_desktop", "read", "workspace/Status.md")
  → No session: {"status": "session_required", "session_id": "sess_abc"}
  → With session: {"status": "allow", "content": "..."}
"""

import yaml
import os
import sys
import sqlite3
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, Tuple, Literal, Any
from dataclasses import dataclass

# Cross-domain imports: M2 components (Governance)
from Gepetto.M2.identity.session_manager import SessionManager
from Gepetto.M2.identity.stores.sqlite_session_store import SQLiteSessionStore
from Gepetto.M2.identity.stores.sqlite_session_request_store import SQLiteSessionRequestStore
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub

# Cross-domain imports: MK governance (read-only)
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling

# Same-domain imports: EC/file_service components (S1)
from .file_ops import FileOperations, ClientLimits
from .write_executor import WriteExecutor

logger = logging.getLogger(__name__)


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
# fence: unknown actions return denied with reason 'unknown_action'.
# Keep in sync with the action branches below (read family,
# list/tree/search_content, write/append/edit/delete).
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
    "edit_dry_run",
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


# Canonical reason string for ConfirmationHub pending requests rejected
# as a side-effect of a per-client workspace_root change.
WORKSPACE_ROOT_CHANGE_REJECT_REASON = "rejected_workspace_change"


class WorkspaceRootValidationError(ValueError):
    """
    Raised by ``apply_workspace_root_change_for_client`` when the
    proposed ``new_root`` is structurally invalid (does not exist on
    disk, is not a directory, or fails to resolve).

    Carries a structured ``reason`` code separate from the human-readable
    ``message``, so HTTP adapters can translate to a stable 400-body
    contract: ``{"error": "<reason>", "message": "<message>"}``.

    Reason codes:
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

    Diagnostics fields carry resolver context so callers can distinguish
    file-not-found-because-deleted from file-not-found-because-root-changed
    without re-running the resolver:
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

    Approval-axis fields describe HOW the decision was reached, separate
    from WHAT the decision was (status). Both are orthogonal: a successful
    read may be `auto+approved`, `session+approved`, or `workflow+approved`
    — the same status, three different paths.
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
        mk_db_path: str = None,
        *,
        run_startup_maintenance: bool = False,
    ):
        """
        Initialize Access Service
        
        Args:
            config_dir:   Path to config directory (default: ./config)
            mk_db_path:   Path to MK/governance.db (default: repo-relative).
                          Resolution order: parameter → repo-relative default.
                          No ENV override (matches the pattern used by
                          EC/registry/store.py — parameter override for
                          tests/DI, module-relative default for production).
            run_startup_maintenance:
                          Whether to run pending-store maintenance
                          (stale-approved reconciliation + orphan-payload
                          sweep) during __init__. Default False — only the
                          HTTP adapter sets True. See Concept §3 TQ-2/TQ-3:
                          maintenance is single-owner in the current
                          multi-process deployment to avoid races between
                          HTTP and MCP processes on the shared payload dir.
        """
        if config_dir is None:
            config_dir = os.path.join(os.path.dirname(__file__), 'config')
        
        self.config_dir = config_dir
        
        # MK governance DB resolution:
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
        # MKStore is the source of truth for client identity, authz flags,
        # approvals, and limits. Zone-based policy was retired — per-client
        # governance via MKStore replaces zone-based policy evaluation.
        self.service_config = self._load_yaml('service.yaml')
        
        # Extract workspace root: ENV override > service.yaml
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
        
        # Initialize components with SQLite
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
        
        # MKStore — read-only typed access to MK/governance.db.
        # Sole authorization surface for per-client workspace_root and
        # auto-approve flags.
        self.mk_store = MKStore(self.mk_db_path)
        
        # Initialize file operations
        self.file_ops = FileOperations(self.workspace_root)
        
        # Initialize write executor
        self.write_executor = WriteExecutor(
            workspace_root=self.workspace_root,
            file_ops=self.file_ops,
        )
        
        # Initialize confirmation hub (SQLite-backed via BL-05X)
        payload_dir = data_dir / "pending_payloads"
        payload_dir.mkdir(exist_ok=True)
        
        self.confirmation_hub = ConfirmationHub(
            db_file=db_file,
            payload_dir=payload_dir,
            workspace_root=self.workspace_root,
            config=self.service_config,
            write_executor=self.write_executor,
        )
        
        # access.db holds sessions + session_requests. Kept accessible
        # for MCPAdapter via session_store / session_request_store.
        self.db_file = db_file

        # BL-05X AP-8c: Startup maintenance on the pending-writes store.
        # Only the HTTP adapter sets run_startup_maintenance=True; the MCP
        # adapter and tests use the default False. See Concept §3 TQ-2/TQ-3.
        if run_startup_maintenance:
            self._run_pending_store_maintenance()
    
    def _load_yaml(self, filename: str) -> Dict:
        """Load YAML configuration file from config_dir."""
        path = os.path.join(self.config_dir, filename)
        with open(path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)
    
    # ------------------------------------------------------------------
    # BL-05X AP-8c: Pending-store startup maintenance
    # ------------------------------------------------------------------
    
    # Stale-approved reconciliation grace window (Concept §3 TQ-2 v1.5).
    # Records approved within this window are left alone (may be in
    # legitimate execution by another instance). Older records are
    # reconciled to 'failed'.
    _STALE_APPROVED_GRACE_SECONDS = 300
    
    # Orphan payload sweep threshold (Concept §3 TQ-3).
    # Files younger than this may be in-flight uploads in another
    # process and are not touched.
    _ORPHAN_PAYLOAD_GRACE_SECONDS = 3600
    
    # Sweep safety limits (Concept §3 TQ-3 “Sweep safety”).
    _ORPHAN_SWEEP_BATCH = 500
    _ORPHAN_SWEEP_TIMEOUT_SECONDS = 30
    
    def _run_pending_store_maintenance(self) -> None:
        """BL-05X AP-8c entry point for startup maintenance.
        
        Runs (in order):
          1. Stale-approved reconciliation (Concept §3 TQ-2)
          2. Orphan payload sweep (Concept §3 TQ-3)
        
        Called from __init__ only when run_startup_maintenance=True
        (HTTP-adapter deployment).
        """
        self._reconcile_stale_approved()
        self._sweep_orphan_payloads()
    
    def _reconcile_stale_approved(self) -> None:
        """Transition stale 'approved' records to 'failed' (Concept §3 TQ-2).
        
        A record stuck in 'approved' for longer than the grace window
        likely belongs to a previous service instance that crashed mid-
        execution. Reconciling it to 'failed' (with a structured error
        in result_json) keeps the state machine clean and surfaces the
        record to operator review. Records within the grace window are
        left alone — they may be in legitimate execution by another
        running instance.
        """
        from datetime import datetime, timezone, timedelta
        
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=self._STALE_APPROVED_GRACE_SECONDS)
        
        approved_records = self.confirmation_hub.store.list_by_status("approved")
        reconciled = 0
        for record in approved_records:
            # resolved_at carries the approve() timestamp (TQ-2 invariant:
            # preserved across approved → executed/failed). We compare
            # against resolved_at because that is the moment the record
            # became 'approved'; created_at would be wrong.
            if record.resolved_at is None:
                continue
            try:
                approved_at = datetime.fromisoformat(record.resolved_at)
            except ValueError:
                continue
            if approved_at >= cutoff:
                # Within grace window — may be in legitimate execution
                continue
            
            # Reconcile to 'failed'. mark_failed() handles result_json
            # serialisation (including "failed_at") via the store's
            # field-truncation pipeline. failure_class="domain" (BL-05Y
            # AP-4b Revision F): interrupted execution is a domain-level
            # incomplete-delivery condition, not a data-integrity failure.
            self.confirmation_hub.store.mark_failed(
                record.request_id,
                error="execution interrupted by service restart",
                failure_class="domain",
            )
            # Clean up the payload file (defensive: payload may still
            # exist if the previous instance crashed before cleanup).
            payload_file = self.confirmation_hub.payload_dir / f"{record.request_id}.txt"
            if payload_file.exists():
                try:
                    payload_file.unlink()
                except OSError:
                    pass
            reconciled += 1
        
        if reconciled > 0:
            print(
                f"[AccessService] Startup: reconciled {reconciled} "
                f"stale 'approved' record(s) to 'failed'"
            )
    
    def _sweep_orphan_payloads(self) -> None:
        """Delete orphan payload files (Concept §3 TQ-3).
        
        Orphan = payload file in payload_dir without a corresponding
        pending_writes row, AND older than _ORPHAN_PAYLOAD_GRACE_SECONDS.
        The grace window prevents accidental deletion of in-flight
        uploads being written by another process.
        
        Chunked scan with hard timeout; an incomplete sweep is logged
        but does not block startup. Subsequent restarts continue cleanup.
        """
        import time
        from datetime import datetime, timezone, timedelta
        
        payload_dir = self.confirmation_hub.payload_dir
        if not payload_dir.exists():
            return
        
        # Build the set of known request_ids from the store. We scan
        # ALL non-terminal-or-payload-bearing statuses; conservatively
        # we just enumerate the entire pending_writes table because
        # payload files are addressed by request_id and any row may
        # reference one. Cheap at current row counts.
        known_ids: set[str] = set()
        for status in ("pending", "approved", "executed", "failed",
                       "rejected", "expired"):
            for record in self.confirmation_hub.store.list_by_status(status):
                known_ids.add(record.request_id)
        
        now = datetime.now(timezone.utc)
        grace_cutoff_ts = (now - timedelta(
            seconds=self._ORPHAN_PAYLOAD_GRACE_SECONDS)
        ).timestamp()
        
        deadline = time.monotonic() + self._ORPHAN_SWEEP_TIMEOUT_SECONDS
        deleted = 0
        scanned = 0
        timed_out = False
        
        # iterdir() is lazy on Windows; we batch our own time-check.
        batch: list = []
        for entry in payload_dir.iterdir():
            batch.append(entry)
            if len(batch) < self._ORPHAN_SWEEP_BATCH:
                continue
            scanned += len(batch)
            deleted += self._sweep_batch(batch, known_ids, grace_cutoff_ts)
            batch.clear()
            if time.monotonic() >= deadline:
                timed_out = True
                break
        else:
            # Final partial batch
            if batch:
                scanned += len(batch)
                deleted += self._sweep_batch(
                    batch, known_ids, grace_cutoff_ts
                )
        
        if deleted > 0 or timed_out:
            msg = (
                f"[AccessService] Startup: orphan payload sweep "
                f"scanned={scanned} deleted={deleted}"
            )
            if timed_out:
                msg += f" (TIMEOUT after {self._ORPHAN_SWEEP_TIMEOUT_SECONDS}s)"
            print(msg)
    
    def _sweep_batch(
        self,
        batch,
        known_ids: set,
        grace_cutoff_ts: float,
    ) -> int:
        """Delete orphan files in a single batch. Returns deleted count."""
        deleted = 0
        for entry in batch:
            if not entry.is_file():
                continue
            # Payload files are named '<request_id>.txt' (see
            # ConfirmationHub.create_request). Skip anything else.
            if entry.suffix != ".txt":
                continue
            request_id = entry.stem
            if request_id in known_ids:
                continue
            try:
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            if mtime > grace_cutoff_ts:
                # Within grace window — may be in-flight upload
                continue
            try:
                entry.unlink()
                deleted += 1
            except OSError:
                pass
        return deleted
    
    def reload_config(self) -> None:
        """
        Reload config files and reinitialize workspace-root-dependent components.
        
        FULL RELOAD:
        - Reloads service.yaml
        - ENV-first root resolution (consistent with __init__)
        - Re-instantiates WriteExecutor (no stale file_ops references)
        - Re-wires ConfirmationHub (preserves in-flight queue state)
        
        MKStore is NOT rebuilt: the governance DB path does not change
        through config reload, and MKStore holds no cached state.
        """
        # 1. Reload config files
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
        )
        
        # Re-wire ConfirmationHub (NOT re-instantiated: preserves queue state)
        self.confirmation_hub.workspace_root = self.workspace_root
        self.confirmation_hub.write_executor = self.write_executor
    
    def apply_workspace_root_change_for_client(
        self,
        slot_id: str,
        new_root: str,
        *,
        actor: str = "admin",
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Apply a per-client workspace_root change.

        Side-effects are scoped to the target slot: sessions and pending
        requests of OTHER clients are untouched.

        Idempotent: when ``new_root`` already equals ``client.workspace_root``
        the call short-circuits before any session/pending invalidation.

        Side-effect order on a real change:
          1. ``GovernanceTooling.set_workspace_root`` writes the new root.
          2. Pending **write-confirmation** requests in ConfirmationHub
             (per-client) are rejected with reason
             ``WORKSPACE_ROOT_CHANGE_REJECT_REASON``. The rejection is
             recorded as a state transition in the ConfirmationHub
             SQLite-backed pending store via
             ``ConfirmationHub.reject_request``.
          3. Pending **read-session-approval** requests in
             ``session_request_store`` are deleted (no per-record reject
             API exists; PRIMARY KEY is ``client_id``).
          4. The active session in ``session_store`` is deleted.
          5. ``correlation_id`` is threaded through the call chain for
             cross-system traceability (logged by callers / adapters as
             appropriate; no central audit sink in this service after
             BL-068).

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
                           through the call chain for traceability.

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

        # Eager path validation BEFORE idempotency check and BEFORE
        # side-effects. An invalid new_root must never be persisted,
        # even if it equals the current value (idempotency must not
        # preserve a broken root, e.g. a directory deleted on disk
        # after initial set).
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
        # ``reject_request`` records the rejection in the ConfirmationHub
        # SQLite-backed pending store and cleans the payload file —
        # rejection is observable in the ConfirmationHub state, not in a
        # separate audit sink.
        pending = self.confirmation_hub.get_pending_requests(client_id=slot_id)
        pending_writes_rejected = 0
        for req in pending:
            result = self.confirmation_hub.reject_request(
                req["request_id"],
                reason=WORKSPACE_ROOT_CHANGE_REJECT_REASON,
            )
            if result.outcome == "rejected":
                pending_writes_rejected += 1
            elif result.outcome == "not_pending":
                # Race lost: another path resolved this request first.
                # In IST per-client + sequential client setup the race is
                # effectively unreachable; log at debug for forensic
                # visibility if future Multi-Device / Multi-Operator setups
                # change this (BL-05Y §6.2).
                logger.debug(
                    "workspace_root_change reject_request race lost: "
                    "request_id=%s, current_status=%s, resolved_by=%s",
                    req["request_id"],
                    result.current_status,
                    result.resolved_by,
                )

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
        stores:

          1. Active session in ``SessionStore`` (PRIMARY KEY ``client_id``,
             so the list holds 0 or 1 entry).
          2. Pending read-session-approval request in
             ``SQLiteSessionRequestStore`` (PRIMARY KEY ``client_id``,
             so a flag is sufficient).
          3. Pending write-confirmation requests in ``ConfirmationHub``
             SQLite-backed pending store (0..N per slot).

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
    
    def _is_within_client_root(
        self,
        client_root: str,
        requested_path: str,
    ) -> Tuple[bool, Optional[Path], str, str]:
        """
        Per-client workspace-root boundary check.
        
        Resolves both the client's workspace_root and the requested
        path, then checks containment with Windows-aware drive
        and UNC handling. Used by check_access Step 0b for per-client
        boundary enforcement.
        
        The global self.workspace_root is intentionally NOT consulted
        (no defense-in-depth ceiling — the per-client root is the boundary).
        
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

            requested_path_kind is one of:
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
    # Client Settings
    # ========================================================================
    # Legacy in-memory client_settings was retired. Client state (identity,
    # authz, approvals, limits) lives in MK/governance.db and is read via
    # self.mk_store. YAML-mirror authz (approve_client_ids /
    # visible_client_ids) is retired; governance_authorized is the single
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
        
        Decision Flow (per-client boundary):
            0a. Client lookup via MKStore. Reasons:
                  - None                  → unknown_client
                  - display_name is None  → unoccupied_slot
                  - workspace_root None   → no_workspace_assigned
            0b. Per-client workspace boundary check via
                _is_within_client_root. The global self.workspace_root
                is NOT consulted (no Safety Ceiling).
            0.5 File existence + type check (BEFORE session gate!)
            2. Session gate (external + read_* and list)
            3. Per-client governance: write/read auto-approve flags decide
            4. Write/Append/Edit → pending_confirmation (only if write_auto_approve is false)
            5. Read allowed → allow
        """
        # 0) ACTION WHITELIST (defense-in-depth fence).
        #    Validate the action verb here — BEFORE any client lookup or
        #    boundary work — so an unknown verb cannot fall through to
        #    Step 5 (read allow).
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
        
        # 0a) CLIENT LOOKUP.
        #     The per-client boundary check below requires client.workspace_root,
        #     so identity must be resolved first.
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
            # NULL workspace_root means "no active boundary"; access denied.
            # Reserved slots stay NULL; occupants must explicitly receive
            # a root via PUT /ops/clients/{slot_id}/workspace_root.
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
        
        client_type = client.client_type
        
        # 0b) PER-CLIENT WORKSPACE BOUNDARY CHECK.
        #     The per-client root is THE boundary — no defence-in-depth via
        #     self.workspace_root.
        is_valid, resolved_path, error_msg, requested_path_kind = self._is_within_client_root(
            client.workspace_root, path
        )

        # Bundle resolver diagnostics so every AccessDecision below this
        # point carries `resolved_path`, `client_workspace_root`, and
        # `requested_path_kind`. This lets callers distinguish
        # file-not-found-because-deleted from file-not-found-because-
        # root-changed without re-running the resolver. Identity-only
        # failure paths above (unknown_client, unoccupied_slot,
        # no_workspace_assigned) leave these fields None.
        #
        # Resolver-stage denials (boundary, file_not_found, etc.) carry
        # approval_mode='none' + approval_outcome='denied' — the approval
        # pathway never came into play.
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
        if action in ("read_preview", "read_tail", "read_range", "edit_dry_run"):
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
        
        # 2) Read gate (ALL client types, symmetrically)
        #    client.read_auto_approve=True  → skip gate entirely (auto path)
        #    client.read_auto_approve=False → session workflow:
        #                                       active session    → allow (session path)
        #                                       recent denial     → denied
        #                                       no session        → session_required
        #
        # Policy depends solely on read_auto_approve + session state.
        # client_type is NOT a read-policy axis (BL-058 AP-3.1).
        #
        # read_path_taken records whether the read came in via auto-approve,
        # via an active session, or via a non-read action. For non-read
        # actions control would not reach here — writes return earlier.
        read_path_taken: Optional[str] = None
        is_read_action = action in (
            "read_preview", "read_tail", "read_range",
            "list", "tree", "search_content", "read",
            "edit_dry_run",
        )
        if is_read_action and client.read_auto_approve:
            read_path_taken = "auto"

        if is_read_action and not client.read_auto_approve:
            # Session gate (uniform across client_types).
            current_revision = self.session_store.get_current_root_revision()
            session_id = self.session_manager.check_session(client_id, current_revision)
            if not session_id:
                # Respect a recent denial. If the most recent
                # session_request for this client was denied within
                # the grace window, return denied instead of
                # re-creating a pending request. This prevents the
                # deny -> re-pend infinite loop. After the grace
                # window, drop the stale denied row and proceed with
                # a fresh pending request.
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
                                # 'denied' (not 'rejected') — 'rejected'
                                # is reserved for ConfirmationHub.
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
                    reason="read operation"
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
            # session-hit path — final allow will carry approval_mode='session'.
            read_path_taken = "session"

        
        # 3) Per-client governance via MKStore (workspace_root +
        #    auto-approve flags) is the sole authorization surface. The
        #    boundary check (Step 0b) and the write/read-auto-approve
        #    flags below replace the zone-based deny path.
        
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
        # read_path_taken records whether the read came in via
        # auto-approve (read_auto_approve=True), via an active session,
        # or via a non-read action. For non-read actions control would
        # not reach here — writes return earlier.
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
    
    def check_session_request_status(self, client_id: str) -> Optional[dict]:
        """
        Return current status of the read-session-approval request for ``client_id``.
        
        Thin pass-through to ``session_request_store.check_request_status``.
        Used by ``OperationRouter.route_poll`` to dispatch read-session pollings
        without giving the router direct store access. Maintains the established
        Router → AccessService → Store layering (BL-058 §2).
        
        Returns:
            dict with ``status`` field ("pending" / "approved" / "denied" / ...)
            and context (``requested_at`` / ``executed_at``, ``reason`` / ``action``)
            if a request or executed-log entry exists for the client. ``None`` if
            no request was ever created.
        """
        return self.session_request_store.check_request_status(client_id)
    
    def get_client_limits(self, client_id: str):
        """
        Get client limits for file operations.
        
        Reads from MKStore. Preserves the legacy ``0 = unlimited``
        semantics — the governance schema stores ``max_lines`` /
        ``max_bytes`` as ``NOT NULL DEFAULT 0`` and ClientLimits
        interprets 0 as "unlimited". Returns None for unknown or
        unoccupied slots (caller treats as "no client").
        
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


def test_config_loading():
    """Test configuration loading"""
    print("=== Access Service Config Test ===\n")
    
    try:
        service = AccessService()
        
        print(f"✅ Service Config Loaded")
        print(f"   Workspace Root: {service.workspace_root}")
        print(f"   Session Timeout: {service.service_config['sessions']['timeout_minutes']} minutes")
        
        # Clients come from MKStore
        all_clients = service.mk_store.list_clients()
        occupied = [c for c in all_clients if c.display_name is not None]
        print(f"\n✅ Clients Loaded from MKStore: "
              f"{len(occupied)} occupied / {len(all_clients)} total slots")
        for c in occupied:
            print(f"   - {c.client_id}: {c.display_name} "
                  f"(type={c.client_type})")
        
        print(f"\n✅ Session Manager Initialized")
        print(f"   Store Type: {type(service.session_store).__name__}")
        
        print(f"\n✅ Write Components Initialized")
        print(f"   WriteExecutor: {type(service.write_executor).__name__}")
        print(f"   ConfirmationHub: {type(service.confirmation_hub).__name__}")
        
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
    
    print("Access Service")
    print("Usage: python access_service.py --test-config")
