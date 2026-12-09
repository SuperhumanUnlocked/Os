"""
Access Service - the file-access composition of the S1 process (BL-165 AP-3).

Facts and orchestration only: it builds the stores (MK read surface, the M2
session / session-request stores, the ConfirmationHub), FileOperations, the
WriteExecutor and the populated ``file_access`` executor registry, and it owns
the per-client workspace-root change. It decides nothing: identity, grants,
sessions and write modes are the M2 capability gate's
(``OperationRouter.compose``), containment is the ``FileActionExecutor``'s
``prepare``. Run `python access_service.py --test-config` for a standalone
config smoke-check.
"""

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional

from os_organism.M2.flow.action_registry import REGISTRY
from os_organism.M2.flow.confirmation_hub import ConfirmationHub
from os_organism.M2.identity.session_manager import SessionManager
from os_organism.M2.identity.stores.sqlite_session_request_store import (
    SQLiteSessionRequestStore,
)
from os_organism.M2.identity.stores.sqlite_session_store import SQLiteSessionStore

# MK governance: read-only.
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence.db_registry import (
    DEFAULT_DB_REGISTRY,
    access_payload_dir,
    db_file_name,
    make_auto_snapshot_hook,
)
from os_organism.persistence.state_root import (
    MarkedStoreMissing,
    admit_state_path,
    productive_missing_hint,
)

from .file_action_executor import SPECIAL_ACTIONS, build_file_access_registry
from .file_ops import FileOperations
from .pending_maintenance import (
    DEFAULT_STALE_APPROVED_GRACE_SECONDS,
    run_pending_store_maintenance,
)
from .write_executor import WriteExecutor

if TYPE_CHECKING:
    from os_organism.MK.governance.models import Client

    from .dtos.ui.governance import WorkspaceRootChangePreviewDTO

logger = logging.getLogger(__name__)


# ============================================================================
# Constants
# ============================================================================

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


def _admit_startup_paths(db_file: Path, mk_db_path: Path, payload_dir: Path) -> None:
    """Raise unless every state path may be opened, before anything is written.

    ``MarkedStateRefused`` for a path ``state_root.admit_state_path`` refuses;
    ``MarkedStoreMissing`` for an admitted productive access.db that does not
    exist -- it is never created at start; the refusal names the operator's
    restore of a named snapshot (Access has no recovery arm).
    """
    marker = None
    for path in (db_file, mk_db_path, payload_dir):
        admitted = admit_state_path(path)
        if path == db_file:
            marker = admitted
    if marker is not None and not os.path.lexists(db_file):
        raise MarkedStoreMissing(
            db_file, marker,
            "productive access store does not exist and is never created at "
            "start; " + productive_missing_hint("access", recovery_arm=False),
        )


class AccessService:

    def __init__(
        self,
        config_dir: str | Path | None = None,
        mk_db_path: str | Path | None = None,
        *,
        data_dir: str | Path | None = None,
        run_startup_maintenance: bool = False,
    ):
        """
        Initialize Access Service

        Args:
            config_dir:   Path to config directory (default: ./config)
            mk_db_path:   Path to MK/governance.db (default: the governance
                          DbSpec path on the state root).
                          Resolution order: parameter → DbSpec default.
                          No ENV override (parameter override for tests/DI).
            data_dir:     The access data directory holding access.db AND
                          pending_payloads -- the one override that redirects
                          both together. Default: the directory of the access
                          DbSpec on the state root. ``config_dir`` no longer
                          implies it.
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
        
        # No ENV override — the governance DbSpec is the one derivation.
        if mk_db_path:
            self.mk_db_path = Path(mk_db_path)
        else:
            self.mk_db_path = DEFAULT_DB_REGISTRY["governance"].db_path

        # The access data directory, resolved ONCE: access.db and
        # pending_payloads both hang off it, so the one ``data_dir`` override
        # relocates the pair together. Must happen before component init: the
        # stores below open their database inside it.
        if data_dir is not None:
            self.data_dir = Path(data_dir)
        else:
            self.data_dir = DEFAULT_DB_REGISTRY["access"].db_path.parent
        db_file = self.data_dir / db_file_name("access")
        # Every injected state path is admitted before the first mkdir,
        # cleanup or row deletion: the paths are injected independently, so
        # one admitted path proves nothing about the others.
        _admit_startup_paths(db_file, self.mk_db_path, access_payload_dir(self.data_dir))
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.session_store = SQLiteSessionStore(db_file)
        self.session_request_store = SQLiteSessionRequestStore(db_file)
        # Session TTL owner: M2/identity/session_manager.py
        # DEFAULT_SESSION_TIMEOUT_MINUTES, the default of SessionManager's
        # timeout_minutes. Not restated here — a second literal is how the two
        # drift apart.
        self.session_manager = SessionManager(self.session_store)
        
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
        payload_dir = access_payload_dir(self.data_dir)
        payload_dir.mkdir(exist_ok=True)
        
        # Initialize write executor (stateless: resolves targets against the
        # request-time per-client root carried in the executor event).
        self.write_executor = WriteExecutor(
            file_ops=self.file_ops,
        )
        
        # Stale-approved grace owner: pending_maintenance.
        # DEFAULT_STALE_APPROVED_GRACE_SECONDS (300 s). Injected into both
        # consumers (startup reaper + Hub read-path projection) from that single
        # place so they can never disagree.
        stale_approved_grace_seconds = DEFAULT_STALE_APPROVED_GRACE_SECONDS

        self.confirmation_hub = ConfirmationHub(
            db_file=db_file,
            payload_dir=payload_dir,
            write_executor=self.write_executor,
            stale_approved_grace_seconds=stale_approved_grace_seconds,
        )

        # access.db holds sessions + session_requests. Kept accessible
        # for MCPAdapter via session_store / session_request_store.
        self.db_file = db_file

        # BL-165 AP-3: the populated EC execution seam. Every routable action
        # of the M2 vocabulary is bound, except the declared adapter-composed
        # specials (read_multi) -- checked here, at composition, so a drift
        # between the vocabulary and the executor fails the process start.
        self.executor_registry = build_file_access_registry(
            self.file_ops, self.write_executor
        )
        bound = self.executor_registry.actions() | SPECIAL_ACTIONS
        if bound != set(REGISTRY):
            raise RuntimeError(
                "file_access executor registry does not cover the routable "
                f"actions: missing {sorted(set(REGISTRY) - bound)}, "
                f"extra {sorted(bound - set(REGISTRY))}"
            )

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
    
    def apply_workspace_root_change_for_client(
        self,
        client: "Client",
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

        ``client`` is the occupied slot's snapshot as the capability gate's
        identity check returned it (the caller refuses unknown/unoccupied
        slots); this service never reads MK clients itself (BL-165 AC1).

        Raises WorkspaceRootValidationError (structurally invalid new_root — a
        ValueError subclass carrying a reason code; see its docstring).
        """
        slot_id = client.client_id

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
        client: "Client",
        proposed_root: str,
    ) -> "WorkspaceRootChangePreviewDTO":
        """Read-only preview of what apply_workspace_root_change_for_client
        would invalidate: the active session, the pending read-session-approval
        request, and the pending write-confirmation requests for the slot.
        Returns a WorkspaceRootChangePreviewDTO.

        Advisory only — apply recomputes at commit time, no snapshot token is
        exchanged. Identity case (proposed_root == current) returns empty lists
        and all would_invalidate_* flags False.

        ``client`` is the gate-checked snapshot of the occupied slot.
        """
        # Lazy import to avoid circular dependency at module import time:
        # the DTO module imports nothing from access_service, but importing
        # it at top-level here would couple the gatekeeper to the DTO layer
        # for every consumer. Lazy import keeps the boundary clean.
        from os_organism.EC.file_service.dtos.ui.governance import (
            WorkspaceRootChangePreviewDTO,
        )

        slot_id = client.client_id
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
    


def test_config_loading():
    print("=== Access Service Config Test ===\n")
    
    try:
        service = AccessService()
        
        print("✅ Service Constructed")
        print(f"   Session Timeout: "
              f"{int(service.session_manager.timeout_delta.total_seconds() // 60)} minutes")
        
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
