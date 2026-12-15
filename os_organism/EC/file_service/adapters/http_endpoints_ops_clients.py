"""HTTP router for /ops/clients/* — list slots, set/revoke per-slot capability
grants (BL-165: ``{cluster: {kind: mode}}``) + workspace_root.

Auth: extract_and_validate_ops_client; slot identity through the capability
gate (``operation_router.identity``). Source: MK/governance.db — mk_store
(read), GovernanceTooling (write, audited with the caller as actor). What can
be granted is the gate's declaration (``operation_router.grant_vocabulary``),
so a request naming an undeclared cluster/kind or an unknown mode is a 400
before any write. The list also carries the gate's system policy state
(``operation_router.system_policy``, BL-194 B0-3), read only.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from os_organism.EC.file_service.access_service import WorkspaceRootValidationError
from os_organism.EC.file_service.adapters.http_common import (
    extract_and_validate_ops_client,
)
from os_organism.EC.file_service.dtos.ui.governance import (
    GovernanceClientDTO,
    GovernanceClientListResponse,
    GovernanceGrantRevokeResponse,
    GovernanceGrantUpdateResponse,
    GrantChangeEcho,
    GrantVocabularyDTO,
    SystemPolicyDTO,
    WorkspaceRootChangePreviewResponse,
    WorkspaceRootChangeResponse,
    WorkspaceRootChangeResult,
    session_ttl_text,
)
from os_organism.MK.governance.tooling import GovernanceTooling, TopologyError
from os_organism.persistence.db_registry import make_auto_snapshot_hook

router = APIRouter(prefix="/ops/clients")


class SetGrantRequest(BaseModel):
    """Request body for PUT /ops/clients/{slot_id}/grants: one grant.

    ``cluster``/``kind`` must be a pair the capability gate declares and
    ``mode`` one of its grant modes (validated by the endpoint, 400 otherwise).
    """
    cluster: str
    kind: str
    mode: str


class UpdateWorkspaceRootRequest(BaseModel):
    """Request body for PUT /ops/clients/{slot_id}/workspace_root.

    Empty / whitespace-only workspace_root is rejected at the endpoint
    (400) before reaching GovernanceTooling.set_workspace_root.
    """
    workspace_root: str


def _occupied_slot(request: Request, slot_id: str):
    """The slot's client snapshot through the capability gate's identity check
    (BL-165): 404 for an unknown slot, 409 for an unoccupied one."""
    target = request.app.state.operation_router.identity(slot_id, active_only=False)
    if getattr(target, "status", None) != "denied":
        return target, None
    if target.reason.value == "unknown_client":
        return None, JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot",
            },
        )
    return None, JSONResponse(
        status_code=409,
        content={
            "status": "error",
            "error": f"Slot '{slot_id}' is unoccupied (no display_name)",
        },
    )


def _grant_error(error: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={"status": "error", "error": error, "message": message},
    )


def _undeclared_pair(vocabulary: dict, cluster: str, kind: str):
    """400 unless ``cluster``/``kind`` is a pair the gate declares."""
    clusters = vocabulary["clusters"]
    if cluster not in clusters:
        return _grant_error(
            "undeclared_cluster",
            f"cluster {cluster!r} is not declared (declared: {sorted(clusters)})",
        )
    if kind not in clusters[cluster]:
        return _grant_error(
            "undeclared_kind",
            f"kind {kind!r} is not declared for cluster {cluster!r} "
            f"(declared: {list(clusters[cluster])})",
        )
    return None


def _tooling(svc) -> GovernanceTooling:
    """The sole governance.db writer, with the auto-snapshot hook."""
    return GovernanceTooling(
        svc.mk_db_path,
        snapshot_hook=make_auto_snapshot_hook("governance", svc.mk_db_path),
    )


def _current_grants(request: Request, slot_id: str) -> dict:
    """The slot's grant map after a write, re-read through the gate's identity
    (the slot was occupied a moment ago; a vanished slot reports no grants)."""
    client = request.app.state.operation_router.identity(slot_id, active_only=False)
    grants = getattr(client, "grants", None) or {}
    return {cluster: dict(kinds) for cluster, kinds in grants.items()}


def _client_to_dto(client) -> GovernanceClientDTO:
    """Project an MKStore.Client dataclass to the UI DTO.

    Returns the curated :class:`GovernanceClientDTO` shape: identity +
    capability grants + boundary + computed ``is_bound``. Runtime/profile
    and the legacy ``*_authorized`` fields are intentionally omitted — those
    belong to other domains and do not pass through this governance
    surface.
    """
    return GovernanceClientDTO(
        client_id=client.client_id,
        display_name=client.display_name,
        client_type=client.client_type,
        visible_in_ui=client.visible_in_ui,
        grants={cluster: dict(kinds) for cluster, kinds in client.grants.items()},
        workspace_root=client.workspace_root,
    )


@router.get("", response_model=GovernanceClientListResponse)
async def get_client_settings(request: Request):
    """List every governance client row (the roster is dynamic; no fixed
    slot count) — no filter (the caller is already
    governance-authorized). Empty/reserved slots are included so the UI
    can show them as adoptable placeholders. ``grant_vocabulary`` carries
    the declared clusters/kinds and grant modes the UI renders from;
    ``session_ttl`` the validity of an approved session, read from the
    AccessService's SessionManager -- the one instance that issues sessions
    and that the capability gate checks them with; ``system_policy`` the
    gate's system policy state, ``{available, reason}`` (fail closed:
    unavailable with the gate's reason).
    """
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service
    clients = [_client_to_dto(c) for c in svc.mk_store.list_clients()]

    vocabulary = request.app.state.operation_router.grant_vocabulary()

    return GovernanceClientListResponse(
        status="success",
        clients=clients,
        grant_vocabulary=GrantVocabularyDTO(
            clusters={c: list(k) for c, k in vocabulary["clusters"].items()},
            modes=list(vocabulary["modes"]),
        ),
        session_ttl=session_ttl_text(svc.session_manager.timeout_delta),
        system_policy=SystemPolicyDTO.model_validate(
            request.app.state.operation_router.system_policy()
        ),
    )


@router.put("/{slot_id}/grants", response_model=GovernanceGrantUpdateResponse)
async def set_client_grant(
    slot_id: str,
    req: SetGrantRequest,
    request: Request,
):
    """Set one capability grant ``{cluster, kind, mode}`` for a governance slot
    (replacing that pair's mode; other grants untouched).

    Applies to new operations only. The audited actor is the caller
    (X-Access-Client-Id), not the modified slot. Endpoint-specific codes:
    404 unknown slot, 409 unoccupied slot, 400 undeclared cluster/kind or an
    unknown mode. Shared auth codes via extract_and_validate_ops_client.
    """
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    target, error_resp = _occupied_slot(request, slot_id)
    if error_resp:
        return error_resp

    vocabulary = request.app.state.operation_router.grant_vocabulary()
    error_resp = _undeclared_pair(vocabulary, req.cluster, req.kind)
    if error_resp:
        return error_resp
    if req.mode not in vocabulary["modes"]:
        return _grant_error(
            "invalid_grant_mode",
            f"mode {req.mode!r} is not a grant mode (modes: {list(vocabulary['modes'])})",
        )

    try:
        _tooling(svc).set_grant(
            slot_id, req.cluster, req.kind, req.mode, actor=client_id
        )
    except ValueError as e:
        return _grant_error("invalid_grant", str(e))

    # A write grant set to auto is a birth-gate change: this client's write
    # requests that are STILL pending stay manual (never bulk-executed). The
    # count closes the "feels inert" gap. In-domain read via the
    # AccessService's own ConfirmationHub (status=='pending' only; approved
    # rows are already executing). None for every other change.
    pending_remaining_manual = None
    if req.kind == "write" and req.mode == "auto":
        pending_remaining_manual = len(
            svc.confirmation_hub.get_pending_requests(client_id=slot_id)
        )

    return GovernanceGrantUpdateResponse(
        status="success",
        slot_id=slot_id,
        updated=GrantChangeEcho(cluster=req.cluster, kind=req.kind, mode=req.mode),
        grants=_current_grants(request, slot_id),
        pending_remaining_manual=pending_remaining_manual,
    )


@router.delete(
    "/{slot_id}/grants/{cluster}/{kind}",
    response_model=GovernanceGrantRevokeResponse,
)
async def revoke_client_grant(
    slot_id: str,
    cluster: str,
    kind: str,
    request: Request,
):
    """Revoke one capability grant (the pair becomes "not granted").

    Idempotent: revoking an absent grant answers ``revoked: false`` without a
    write. Every slot's grants are revocable, ``internal_0`` included (BL-165
    v1.2). Endpoint-specific codes: 404 unknown slot, 409 unoccupied slot (or
    a slot that vanished under the write), 400 undeclared cluster/kind.
    Audited with the caller as actor.
    """
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    target, error_resp = _occupied_slot(request, slot_id)
    if error_resp:
        return error_resp

    vocabulary = request.app.state.operation_router.grant_vocabulary()
    error_resp = _undeclared_pair(vocabulary, cluster, kind)
    if error_resp:
        return error_resp

    try:
        revoked = _tooling(svc).revoke_grant(slot_id, cluster, kind, actor=client_id)
    except TopologyError as e:
        return JSONResponse(
            status_code=409,
            content={"status": "error", "error": "grant_revoke_refused", "message": str(e)},
        )

    return GovernanceGrantRevokeResponse(
        status="success",
        slot_id=slot_id,
        updated=GrantChangeEcho(cluster=cluster, kind=kind),
        revoked=revoked,
        grants=_current_grants(request, slot_id),
    )


@router.put("/{slot_id}/workspace_root", response_model=WorkspaceRootChangeResponse)
async def update_workspace_root(
    slot_id: str,
    req: UpdateWorkspaceRootRequest,
    request: Request,
):
    """Update per-client workspace_root.

    Idempotent: if the proposed value matches client.workspace_root,
    nothing is invalidated. On a real change, side-effects are scoped to
    slot_id only (other clients untouched). The adapter's server-minted
    per-request X-Request-ID is propagated to the audit event.

    Endpoint-specific codes: 404 unknown slot, 409 unoccupied slot, 400
    empty/invalid workspace_root (reasons: workspace_root_not_found /
    _not_directory / _invalid). Shared auth codes via the ops gate.
    """
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    target, error_resp = _occupied_slot(request, slot_id)
    if error_resp:
        return error_resp

    # explicit 400 here; else set_workspace_root raises ValueError -> 500
    if not req.workspace_root or not req.workspace_root.strip():
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "workspace_root must be a non-empty, non-whitespace string",
            },
        )

    # orchestrates set_workspace_root + per-client session/pending invalidation.
    # Validation runs BEFORE any side-effect, so a 400 leaves state untouched.
    try:
        result = svc.apply_workspace_root_change_for_client(
            target,
            req.workspace_root,
            actor=client_id,
            correlation_id=request.state.request_id,
        )
    except WorkspaceRootValidationError as e:
        return JSONResponse(
            status_code=400,
            content={"error": e.reason, "message": e.message},
        )

    return WorkspaceRootChangeResponse(
        status="success",
        slot_id=slot_id,
        result=WorkspaceRootChangeResult(**result),
    )


@router.post("/{slot_id}/workspace_root/preview", response_model=WorkspaceRootChangePreviewResponse)
async def preview_workspace_root(
    slot_id: str,
    req: UpdateWorkspaceRootRequest,
    request: Request,
):
    """Preview the side-effects of a per-client workspace_root change (read-only).

    Describes what the corresponding PUT would invalidate across the three
    pending-state stores: active session (SessionStore), pending
    read-session request (SQLiteSessionRequestStore), and pending
    write-confirmations (ConfirmationHub, 0..N). Advisory only — apply
    recomputes at commit time, no snapshot token is exchanged. Identity
    preview (proposed == current) returns empty lists.

    Endpoint-specific codes: 404 unknown slot, 409 unoccupied slot. Shared
    auth codes via the ops gate.
    """
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    target, error_resp = _occupied_slot(request, slot_id)
    if error_resp:
        return error_resp

    if not req.workspace_root or not req.workspace_root.strip():
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "workspace_root must be a non-empty, non-whitespace string",
            },
        )

    preview_dto = svc.preview_workspace_root_change_for_client(
        target,
        req.workspace_root,
    )

    return WorkspaceRootChangePreviewResponse(
        status="success",
        slot_id=slot_id,
        preview=preview_dto,
    )
