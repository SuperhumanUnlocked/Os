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
#   - "pip:pyyaml"
# ---

"""
Access Service - central filesystem-governance gatekeeper.

`check_access(client_id, action, path)` returns an AccessDecision; per-client
governance (workspace_root + auto-approve flags) via MKStore is the sole
authorization surface. Run `python access_service.py --test-config` for a
standalone config smoke-check.
"""

import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Literal, Optional

import yaml

from Gepetto.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)
from Gepetto.M2.flow.action_registry import REGISTRY, ActionCategory
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.M2.identity.session_manager import SessionManager
from Gepetto.M2.identity.stores.sqlite_session_request_store import (
    SQLiteSessionRequestStore,
)
from Gepetto.M2.identity.stores.sqlite_session_store import SQLiteSessionStore

# MK governance: read-only.
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence.db_registry import make_auto_snapshot_hook

from . import path_resolver
from .file_ops import ClientLimits, FileOperations
from .pending_maintenance import (
    DEFAULT_STALE_APPROVED_GRACE_SECONDS,
    run_pending_store_maintenance,
)
from .write_executor import WriteExecutor

if TYPE_CHECKING:
    from .dtos.ui.governance import WorkspaceRootChangePreviewDTO

logger = logging.getLogger(__name__)


# ============================================================================
# Constants
# ============================================================================

# Grace period after a session_request was denied. Within this window,
# repeated check_access calls return denied/session_request_recently_denied
# instead of creating a fresh pending request. After the grace period, the
# stale denied row is cleaned up and a new pending request is created.
# Prevents the deny -> re-pend -> deny -> re-pend infinite loop.
SESSION_REQUEST_DENY_GRACE_SECONDS = 60


# Whitelist of action verbs accepted by check_access. Defense-in-depth
# fence: unknown actions return denied with reason 'unknown_action'.
# SSOT: the routable action set is ActionRegistry.REGISTRY.
VALID_ACTIONS = frozenset(REGISTRY.keys())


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
    Deterministic decision from check_access(); adapters translate it into responses.

    Diagnostics triple (resolved_path / client_workspace_root /
    requested_path_kind) carries resolver context so callers can tell
    file-not-found-because-deleted from -because-root-changed without
    re-resolving. Set on success and failure alike; None on identity-only
    failures (resolver never ran).

    approval_mode / approval_outcome are an orthogonal HOW axis, separate from
    status (the WHAT) — the same `allow` can be auto / session / workflow. Typed
    as governance_vocab enums:
        approval_mode:    ApprovalMode {AUTO | SESSION | WORKFLOW | NONE}
                          (NONE = denied before any approval logic ran)
        approval_outcome: ApprovalOutcome {APPROVED | DENIED | PENDING | REJECTED}
                          (REJECTED is ConfirmationHub-only — set by the MCP
                          adapter after a poll resolves to a rejected request)
    Both None where the approval axis is not yet meaningful (identity-only
    failures) -- None is distinct from ApprovalMode.NONE. In practice
    check_access never leaves them None: every return path (incl. identity-only
    denials) sets NONE/DENIED enum members; only requested_path_kind is truly
    None there. The Optional typing exists for partial
    construction (tests, future producers), not a live production state.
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
    requested_path_kind: Optional[RequestedPathKind] = None
    approval_mode: Optional[ApprovalMode] = None
    approval_outcome: Optional[ApprovalOutcome] = None


def _resolution_error_reason(err: "path_resolver.PathResolutionError") -> str:
    """Map a PathResolutionError code to the AccessDecision.reason string.

    `outside_client_root` keeps the historical `workspace_boundary_violation`
    prefix (anchored by tests + the agent-facing diagnostic). Root-validity
    failures are a misconfiguration, not an attack -> distinct reason. No
    production code switches on the reason prefix (grep-verified).
    """
    if err.code == "outside_client_root":
        return f"workspace_boundary_violation: {err.detail}"
    if err.code in ("root_missing", "root_not_directory"):
        return f"workspace_root_invalid: {err.detail}"
    return f"invalid_path: {err.detail}"


class AccessService:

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
                          HTTP adapter sets True; maintenance is single-owner
                          to avoid races between HTTP and MCP processes on
                          the shared payload dir.
        """
        if config_dir is None:
            config_dir = os.path.join(os.path.dirname(__file__), 'config')
        
        self.config_dir = config_dir
        
        # No ENV override — canonical location fixed by MK package layout,
        # identical to EC/registry/data/registry.db.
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
        # approvals, and limits (no zone-based policy).
        self.service_config = self._load_yaml('service.yaml')
        
        session_timeout = self.service_config['sessions']['timeout_minutes']
        
        # Data directory setup (BEFORE component init)
        # relative to config_dir parent (not code location!)
        # This makes paths testable - tests can use temp config_dir
        config_path = Path(config_dir)
        data_dir = config_path.parent / "data"
        data_dir.mkdir(exist_ok=True)
        
        db_file = data_dir / "access.db"
        self.session_store = SQLiteSessionStore(db_file)
        self.session_request_store = SQLiteSessionRequestStore(db_file)
        self.session_manager = SessionManager(self.session_store, session_timeout)
        
        cleaned_exec = self.session_request_store.cleanup_old_executed(hours=24)
        if cleaned_exec > 0:
            logger.info("Startup: cleaned %s old executed_requests", cleaned_exec)
        
        cleaned_sessions = self.session_store.cleanup_expired(datetime.now(timezone.utc))
        if cleaned_sessions > 0:
            logger.info("Startup: cleaned %s expired sessions", cleaned_sessions)
        
        # MKStore — read-only typed access to MK/governance.db.
        # Sole authorization surface for per-client workspace_root and
        # auto-approve flags.
        self.mk_store = MKStore(self.mk_db_path)
        
        # Initialize file operations (stateless: boundary resolved upstream)
        self.file_ops = FileOperations()
        
        # Payload dir for pending writes. Workspace-independent;
        # the WriteExecutor and the Hub share it.
        payload_dir = data_dir / "pending_payloads"
        payload_dir.mkdir(exist_ok=True)
        
        # Initialize write executor (stateless: resolves targets against the
        # request-time per-client root carried in the executor event).
        self.write_executor = WriteExecutor(
            file_ops=self.file_ops,
        )
        
        # Resolve the stale-approved grace ONCE and inject it into both consumers
        # (startup reaper + Hub read-path projection) so they can never disagree
        # and no second/shadow default exists.
        stale_approved_grace_seconds = self.service_config.get(
            'confirmations', {}
        ).get(
            'stale_approved_grace_seconds', DEFAULT_STALE_APPROVED_GRACE_SECONDS
        )

        self.confirmation_hub = ConfirmationHub(
            db_file=db_file,
            payload_dir=payload_dir,
            config=self.service_config,
            write_executor=self.write_executor,
            stale_approved_grace_seconds=stale_approved_grace_seconds,
        )

        # access.db holds sessions + session_requests. Kept accessible
        # for MCPAdapter via session_store / session_request_store.
        self.db_file = db_file

        # Startup maintenance on the pending-writes store. Only the HTTP
        # adapter sets run_startup_maintenance=True; the MCP adapter and
        # tests use the default False (single-owner to avoid cross-process
        # races on the shared payload dir).
        if run_startup_maintenance:
            run_pending_store_maintenance(
                self.confirmation_hub.store,
                self.confirmation_hub.payload_dir,
                grace_seconds=stale_approved_grace_seconds,
            )
    
    def _load_yaml(self, filename: str) -> Dict:
        path = os.path.join(self.config_dir, filename)
        with open(path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)
    
    def apply_workspace_root_change_for_client(
        self,
        slot_id: str,
        new_root: str,
        *,
        actor: str = "admin",
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Apply a per-client workspace_root change. Returns a summary dict
        (status ok|noop + counts of invalidated sessions/pending requests).

        Scoped to the target slot — other clients untouched. Idempotent: an
        equal new_root short-circuits to noop before any invalidation.

        Side-effect order on a real change:
          1. GovernanceTooling.set_workspace_root writes the new root.
          2. Pending write-confirmation requests for this client are rejected
             (reason WORKSPACE_ROOT_CHANGE_REJECT_REASON) via the Hub — the
             rejection is the observable record, no separate audit sink.
          3. Pending read-session-approval request is deleted (PK client_id,
             no per-record reject API).
          4. The active session is deleted.
          5. correlation_id is threaded through for traceability.

        Invariant: new_root is validated BEFORE the idempotency check and
        BEFORE any side-effect — an invalid root is rejected even when equal
        to the current value (idempotency must not preserve a broken root).

        Raises ValueError (unknown/unoccupied slot, empty new_root) or
        WorkspaceRootValidationError (structurally invalid new_root — a
        ValueError subclass carrying a reason code; see its docstring).
        """
        client = self.mk_store.get_client(slot_id)
        if client is None:
            raise ValueError(f"unknown slot: {slot_id}")
        if client.display_name is None:
            raise ValueError(f"slot is unoccupied (no display_name): {slot_id}")

        # Validate before the idempotency check and before any side-effect
        # (idempotency must not preserve a root gone invalid on disk).
        try:
            resolved = Path(new_root).expanduser().resolve(strict=False)
        except OSError as e:
            raise WorkspaceRootValidationError(
                reason="workspace_root_invalid",
                message=f"Workspace root path could not be resolved: {new_root} ({e})",
            ) from e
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

        tooling = GovernanceTooling(
            self.mk_db_path,
            snapshot_hook=make_auto_snapshot_hook("governance", self.mk_db_path),
        )
        tooling.set_workspace_root(slot_id, new_root, actor=actor)

        # reject_request records the rejection in the Hub's pending store and
        # cleans the payload — rejection is observable there, no separate audit sink.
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
                # In the current per-client + sequential setup the race is
                # effectively unreachable; logged at debug for forensic
                # visibility if future Multi-Device / Multi-Operator setups
                # change this.
                logger.debug(
                    "workspace_root_change reject_request race lost: "
                    "request_id=%s, current_status=%s, resolved_by=%s",
                    req["request_id"],
                    result.current_status,
                    result.resolved_by,
                )

        # No per-record reject API; PK is client_id, so delete() is the surface.
        existing_request = self.session_request_store.get(slot_id)
        if existing_request is not None:
            self.session_request_store.delete(slot_id)
            session_requests_cleared = 1
        else:
            session_requests_cleared = 0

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
        """Read-only preview of what apply_workspace_root_change_for_client
        would invalidate: the active session, the pending read-session-approval
        request, and the pending write-confirmation requests for the slot.
        Returns a WorkspaceRootChangePreviewDTO.

        Advisory only — apply recomputes at commit time, no snapshot token is
        exchanged. Identity case (proposed_root == current) returns empty lists
        and all would_invalidate_* flags False.

        Raises ValueError if the slot is unknown or unoccupied.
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
    
    # ========================================================================
    # Client Settings
    # ========================================================================
    # Client state (identity, authz, approvals, limits) lives in
    # MK/governance.db, read via self.mk_store. /ops/* authorization is
    # gated by governance_authorized.
    
    # ========================================================================
    # Core Gatekeeper (Step 0 - Central Access Control)
    # ========================================================================
    
    def check_access(self, client_id: str, action: str, path: str) -> AccessDecision:
        """Central access-control gatekeeper: runs all governance checks and
        returns a deterministic AccessDecision. Adapters MUST go through this,
        not policy/session directly.

        Decision Flow (per-client boundary):
            0a. Client lookup (MKStore): None → unknown_client;
                display_name None → unoccupied_slot;
                workspace_root None → no_workspace_assigned.
            0b. Per-client boundary check via path_resolver.resolve — the
                per-client root is the only boundary (no global fallback).
            0.5 File existence + type check (BEFORE the session gate).
            2.  Session gate for non-auto-approve reads (uniform across
                client types).
            3.  Per-client governance: read/write auto-approve flags decide.
            4.  Write/append/edit/delete → pending_confirmation unless
                write_auto_approve.
            5.  Read allowed → allow.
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
                approval_mode=ApprovalMode.NONE,
                approval_outcome=ApprovalOutcome.DENIED,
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
                approval_mode=ApprovalMode.NONE,
                approval_outcome=ApprovalOutcome.DENIED,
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
                approval_mode=ApprovalMode.NONE,
                approval_outcome=ApprovalOutcome.DENIED,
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
                approval_mode=ApprovalMode.NONE,
                approval_outcome=ApprovalOutcome.DENIED,
            )
        
        client_type = client.client_type
        
        # 0b) PER-CLIENT WORKSPACE BOUNDARY CHECK.
        #     The per-client root is THE boundary — there is no global
        #     fallback root. PathResolver (S1/EC) is the single technical
        #     validation: it returns a ResolvedPath or a typed
        #     PathResolutionError. The ResolvedPath stays EC-internal — only its
        #     flat string projections travel onto the wire-bound AccessDecision.
        try:
            requested_path_kind = (
                RequestedPathKind.ABSOLUTE if Path(path).is_absolute()
                else RequestedPathKind.RELATIVE
            )
        except Exception:
            requested_path_kind = RequestedPathKind.RELATIVE

        resolution = path_resolver.resolve(client.workspace_root, path)

        if isinstance(resolution, path_resolver.PathResolutionError):
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type=client_type,
                action=action,
                path=path,
                reason=_resolution_error_reason(resolution),
                resolved_path=(
                    str(resolution.resolved)
                    if resolution.resolved is not None else None
                ),
                client_workspace_root=client.workspace_root,
                requested_path_kind=requested_path_kind,
                approval_mode=ApprovalMode.NONE,
                approval_outcome=ApprovalOutcome.DENIED,
            )

        # ResolvedPath: EC-internal local. resolved_path (a Path) feeds the
        # Step 0.5 existence checks below; the DTO carries only flat strings.
        resolved_path = resolution.absolute

        # Bundle resolver diagnostics so every Step 0.5 denial below carries
        # `resolved_path`, `client_workspace_root`, and `requested_path_kind`,
        # letting callers distinguish file-not-found-because-deleted from
        # file-not-found-because-root-changed without re-resolving. Identity-
        # only failures above leave these None. approval_mode/outcome default
        # to none/denied for the Step 0.5 denials.
        diagnostics = {
            "resolved_path": str(resolution.absolute),
            "client_workspace_root": client.workspace_root,
            "requested_path_kind": requested_path_kind,
            "approval_mode": ApprovalMode.NONE,
            "approval_outcome": ApprovalOutcome.DENIED,
        }
        
        # 0.5) FILE EXISTENCE + TYPE CHECK (before session gate!)
        # Prevents session requests for non-existent paths.
        # Uses the canonicalised resolved_path from Step 0b — no re-resolve.
        # file_not_found -> denied, not 404: a 404 leaks existence (anti-enumeration).
        # write_executor returns `error` for the same miss, but only post-auth (gate passed) -> no leak; asymmetry is intentional, don't unify.
        # "read" joined this tuple in BL-123 AP-3 (R3c). It was the only
        # file-target read action missing from the pre-check, so a directory
        # target slipped past here and failed deeper in file_ops as a bare
        # ValueError("Not a file"), which the router funnels to edit_invalid ->
        # PATH_VALIDATION_ERROR -- the model was told "the path could not be
        # validated" for a wrong-type path, while read_preview on the same
        # target correctly said not_a_file (observed 32B-B11). The stale
        # "edit_dry_run only" comment on that ValueError branch
        # (operation_router.py) records that reaching it from read was never
        # intended. Missing-file behaviour is unchanged: FileNotFoundError
        # already decoded to file_not_found on both paths.
        if action in ("read", "read_preview", "read_tail", "read_range", "edit_dry_run"):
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
        # client_type is NOT a read-policy axis.
        #
        # read_path_taken records whether the read came in via auto-approve,
        # via an active session, or via a non-read action. For non-read
        # actions control would not reach here — writes return earlier.
        read_path_taken: Optional[ApprovalMode] = None
        is_read_action = REGISTRY[action].category is ActionCategory.READ
        if is_read_action and client.read_auto_approve:
            read_path_taken = ApprovalMode.AUTO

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
                    elapsed = (datetime.now(timezone.utc) - last_denial).total_seconds()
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
                                "approval_mode": ApprovalMode.WORKFLOW,
                                # DENIED (not REJECTED) — REJECTED
                                # is reserved for ConfirmationHub.
                                "approval_outcome": ApprovalOutcome.DENIED,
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
                        "approval_mode": ApprovalMode.WORKFLOW,
                        "approval_outcome": ApprovalOutcome.PENDING,
                    },
                )
            self.session_manager.refresh_session(client_id)
            # session-hit path — final allow will carry approval_mode=SESSION.
            read_path_taken = ApprovalMode.SESSION

        
        # 3) Per-client governance via MKStore (workspace_root + auto-approve
        #    flags) is the sole authorization surface — the boundary check
        #    (Step 0b) plus these flags decide.

        # 4) Write/Append/Edit/Delete → auto-approve or pending_confirmation
        if REGISTRY[action].category is ActionCategory.WRITE:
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
                        "approval_mode": ApprovalMode.AUTO,
                        "approval_outcome": ApprovalOutcome.APPROVED,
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
                        "approval_mode": ApprovalMode.WORKFLOW,
                        "approval_outcome": ApprovalOutcome.PENDING,
                    },
                )

        # 5) Read operation allowed
        return AccessDecision(
            status="allow",
            client_id=client_id,
            client_type=client_type,
            action=action,
            path=path,
            **{
                **diagnostics,
                "approval_mode": read_path_taken,
                "approval_outcome": ApprovalOutcome.APPROVED,
            },
        )
    
    def check_session_request_status(self, client_id: str) -> Optional[dict]:
        """Current status of the read-session-approval request for ``client_id``
        (dict with status + context, or None if none was ever created).

        Thin pass-through to session_request_store; lets
        OperationRouter.route_poll dispatch read-session polls without direct
        store access, keeping the Router → AccessService → Store layering.
        """
        return self.session_request_store.check_request_status(client_id)
    
    def get_client_limits(self, client_id: str):
        """ClientLimits from MKStore, or None for unknown/unoccupied slots.

        The governance schema stores max_lines / max_bytes as NOT NULL
        DEFAULT 0. max_lines keeps `0 = unlimited`. max_bytes 0 is no longer
        unbounded: file_ops substitutes bounds.DEFAULT_BYTE_CEILING for it at
        the read-enforcement sites (the value passed here is unchanged).
        """
        client = self.mk_store.get_client(client_id)
        if client is None or client.display_name is None:
            return None
        
        # Defensive: dataclass types ``max_lines`` / ``max_bytes`` as
        # Optional[int] although the schema is NOT NULL DEFAULT 0. The
        # ``is not None`` check normalises a (future) NULL to 0, preserving
        # the downstream 0-handling (max_lines unlimited; max_bytes capped at
        # the file_ops safety ceiling).
        return ClientLimits(
            max_lines=client.max_lines if client.max_lines is not None else 0,
            max_bytes=client.max_bytes if client.max_bytes is not None else 0,
        )


def test_config_loading():
    print("=== Access Service Config Test ===\n")
    
    try:
        service = AccessService()
        
        print("✅ Service Config Loaded")
        print(f"   Session Timeout: {service.service_config['sessions']['timeout_minutes']} minutes")
        
        # Clients come from MKStore
        all_clients = service.mk_store.list_clients()
        occupied = [c for c in all_clients if c.display_name is not None]
        print(f"\n✅ Clients Loaded from MKStore: "
              f"{len(occupied)} occupied / {len(all_clients)} total slots")
        for c in occupied:
            print(f"   - {c.client_id}: {c.display_name} "
                  f"(type={c.client_type})")
        
        print("\n✅ Session Manager Initialized")
        print(f"   Store Type: {type(service.session_store).__name__}")
        
        print("\n✅ Write Components Initialized")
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
    if len(sys.argv) > 1 and sys.argv[1] == "--test-config":
        success = test_config_loading()
        sys.exit(0 if success else 1)
    
    print("Access Service")
    print("Usage: python access_service.py --test-config")
