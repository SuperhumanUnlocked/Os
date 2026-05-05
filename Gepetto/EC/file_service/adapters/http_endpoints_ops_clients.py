# ---
# Header_Standard: "V1.4"
# Title: "HTTP Ops Client Settings Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpEndpointsOpsClients"
# FilePath: "Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Ops Client Settings HTTP endpoints (/ops/clients/*) for Access Service.
#   GET lists all 7 governance slots, PUT updates per-slot read/write
#   auto-approve flags. BL-046 Slice 1 C-3: rewired to MKStore (read) and
#   GovernanceTooling (write); legacy clients.yaml + client_settings table
#   are no longer consulted.
# Version: "2.0.0"
# DocID: "ops-clients-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:pydantic@2.5.3"
# ---

"""
Ops Client Settings HTTP Endpoints Router

Handles /ops/clients/* endpoints:
- GET  /ops/clients           → list all 7 governance slots
- PUT  /ops/clients/{slot_id} → update read/write auto-approve flags

Security: Authorization runs via extract_and_validate_ops_client (Layer 1
header + Layer 2 IP binding + Layer 3 MKStore.governance_authorized).
See BL-046 Slice 1 Tracker DR-4.

Data source: MK/governance.db via AccessService.mk_store (read) and
GovernanceTooling(AccessService.mk_db_path) (write). The legacy
clients.yaml + access.db.client_settings are not consulted.
"""

from typing import List, Optional

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from Gepetto.EC.file_service.adapters.http_common import extract_and_validate_ops_client
from Gepetto.EC.file_service.access_service import WorkspaceRootValidationError
from Gepetto.EC.file_service.dtos.ui.governance import GovernanceClientDTO
from Gepetto.MK.governance.tooling import GovernanceTooling

# ============================================
# Router Setup
# ============================================

router = APIRouter(prefix="/ops/clients")


# ============================================
# DTOs
# ============================================

class ClientResponseDTO(BaseModel):
    """LEGACY (BL-051 AP-6, B2): retired in AP-11c.

    Curated projection of MKStore.Client for the Ops UI — BL-046 vintage.
    Field set is deliberately scoped to identity + authorization +
    approvals + free-text description. Runtime fields
    (active_profile_id, max_lines, max_bytes, allow_full_file) are
    excluded — they belong to the BL-032 device/profile/runtime
    domain, not to client governance.

    BL-051 AP-6 supersedes this with :class:`GovernanceClientDTO`
    (7 fields incl. computed ``is_bound``). The class is retained
    here through AP-7..AP-11b because the conservative classification
    (ChatGPT-Pass on AP-6 close) preferred to defer the delete to a
    cleanup AP rather than risk hidden import breakage during the
    backend rebuild. AP-11c removes ``policy_role`` from the schema;
    this DTO carries ``policy_role`` and is deleted in the same AP
    after a grep-sweep confirms no residual consumer.
    """
    client_id: str
    display_name: Optional[str]
    client_type: str
    policy_role: Optional[str]
    visible_in_ui: bool
    description: Optional[str]
    read_auto_approve: bool
    write_auto_approve: bool
    ollama_authorized: bool
    worker_authorized: bool
    governance_authorized: bool
    registry_authorized: bool


class UpdateClientSettingsRequest(BaseModel):
    """Request body for PUT /ops/clients/{slot_id}.

    Both fields are optional; at least one must be present (enforced by
    GovernanceTooling.set_approval, which rejects all-None).
    """
    read_auto_approve: Optional[bool] = None
    write_auto_approve: Optional[bool] = None


class UpdateWorkspaceRootRequest(BaseModel):
    """Request body for PUT /ops/clients/{slot_id}/workspace_root (BL-051 AP-6).

    The single mandatory field carries the new per-client filesystem
    root. Empty / whitespace-only values are rejected at the endpoint
    layer (400) before reaching ``GovernanceTooling.set_workspace_root``.
    """
    workspace_root: str


# ============================================
# Helpers
# ============================================

def _client_to_dto(client) -> GovernanceClientDTO:
    """Project an MKStore.Client dataclass to the BL-051 AP-6 UI DTO.

    Returns the curated :class:`GovernanceClientDTO` shape: identity +
    trust + boundary + computed ``is_bound``. Runtime/profile and the
    legacy ``policy_role`` / ``*_authorized`` fields are intentionally
    omitted — those belong to other domains and do not pass through this
    governance surface.
    """
    return GovernanceClientDTO(
        client_id=client.client_id,
        display_name=client.display_name,
        client_type=client.client_type,
        visible_in_ui=client.visible_in_ui,
        read_auto_approve=client.read_auto_approve,
        write_auto_approve=client.write_auto_approve,
        workspace_root=client.workspace_root,
    )


# ============================================
# Endpoints
# ============================================

@router.get("")
async def get_client_settings(request: Request):
    """
    List all 7 governance slots.

    No filter — the caller is already governance-authorized (Layer 3
    in extract_and_validate_ops_client). Empty/reserved slots are
    included so the UI can show them as adoptable placeholders.

    Returns:
        200: {"status": "success", "clients": [ClientResponseDTO, ...]}
        400: Missing client_id header
        403: IP binding fails OR caller is unknown / unoccupied /
             not governance_authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id

    # Extract & validate caller (Layer 1+2+3)
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_get_client_settings",
            path="/ops/clients",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp

    svc = request.app.state.access_service
    clients = [_client_to_dto(c).model_dump() for c in svc.mk_store.list_clients()]

    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_client_settings",
        path="/ops/clients",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        count=len(clients)
    )

    return JSONResponse({
        "status": "success",
        "clients": clients
    })


@router.put("/{slot_id}")
async def update_client_settings(
    slot_id: str,
    req: UpdateClientSettingsRequest,
    request: Request
):
    """
    Update read/write auto-approve flags for a specific governance slot.

    Changes apply to new operations only (INV-4). The actor recorded in
    the audit trail is the caller (X-Access-Client-Id), not the slot
    being modified.

    Returns:
        200: {"status": "success", "slot_id": ..., "updated": {...}}
        400: Missing client_id header OR all-None payload
        403: IP binding fails OR caller is unknown / unoccupied /
             not governance_authorized
        404: slot_id is not a valid governance slot
        409: slot_id is a valid slot but is unoccupied (display_name IS NULL)
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id

    # Extract & validate caller (Layer 1+2+3)
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_update_client_settings",
            path=f"/ops/clients/{slot_id}",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp

    svc = request.app.state.access_service

    # Existence + occupancy check (precondition for set_approval).
    target = svc.mk_store.get_client(slot_id)
    if target is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_client_settings",
            path=f"/ops/clients/{slot_id}",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot"
            }
        )
    if target.display_name is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_client_settings",
            path=f"/ops/clients/{slot_id}",
            result="unoccupied_slot",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            status_code=409,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is unoccupied (no display_name)"
            }
        )

    # Reject all-None payloads with a clear 400 (mirrors GovernanceTooling
    # contract: ValueError on all-None becomes a 500 otherwise).
    if req.read_auto_approve is None and req.write_auto_approve is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_client_settings",
            path=f"/ops/clients/{slot_id}",
            result="empty_update",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "At least one of read_auto_approve or write_auto_approve must be provided"
            }
        )

    # Apply update via the sole writer for governance.db.
    tooling = GovernanceTooling(svc.mk_db_path)
    tooling.set_approval(
        slot_id,
        read=req.read_auto_approve,
        write=req.write_auto_approve,
        actor=client_id,
    )

    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_update_client_settings",
        path=f"/ops/clients/{slot_id}",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_slot_id=slot_id,
        read_auto_approve=req.read_auto_approve,
        write_auto_approve=req.write_auto_approve
    )

    return JSONResponse({
        "status": "success",
        "slot_id": slot_id,
        "updated": {
            "read_auto_approve": req.read_auto_approve,
            "write_auto_approve": req.write_auto_approve,
        }
    })


@router.put("/{slot_id}/workspace_root")
async def update_workspace_root(
    slot_id: str,
    req: UpdateWorkspaceRootRequest,
    request: Request,
    x_correlation_id: Optional[str] = Header(default=None),
):
    """Update per-client workspace_root (BL-051 AP-6).

    Idempotent: when the proposed value already matches
    ``client.workspace_root``, no sessions or pending requests are
    invalidated (Concept §2.4 querschnitt #1, no-side-effect rule).

    Side-effects on a real change are scoped to ``slot_id`` only —
    other clients' sessions and pending requests are untouched
    (Concept §2.5).

    The optional ``X-Correlation-Id`` header is propagated to the audit
    event for cross-system traceability (Concept §2.4 querschnitt #2).

    Returns:
        200: {"status": "success", "slot_id": ..., "result": {...}}
        400: Missing/empty workspace_root OR caller header missing OR
             new_root is structurally invalid (BL-051 AP-10.5b F5).
             Body for invalid-root cases:
             {"error": <reason>, "message": <human readable>}
             Reasons:
               - workspace_root_not_found
               - workspace_root_not_directory
               - workspace_root_invalid
        403: IP binding fails OR caller is unknown / unoccupied /
             not governance_authorized
        404: slot_id is not a valid governance slot
        409: slot_id is a valid slot but is unoccupied
             (display_name IS NULL)
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id

    # Extract & validate caller (Layer 1+2+3).
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_update_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return error_resp

    svc = request.app.state.access_service

    # Existence + occupancy precondition.
    target = svc.mk_store.get_client(slot_id)
    if target is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot",
            },
        )
    if target.display_name is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root",
            result="unoccupied_slot",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=409,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is unoccupied (no display_name)",
            },
        )

    # Reject empty / whitespace-only workspace_root with a clear 400.
    # GovernanceTooling.set_workspace_root would also raise ValueError,
    # but doing it here keeps the contract explicit and matches the
    # peer endpoint's all-None handling pattern.
    if not req.workspace_root or not req.workspace_root.strip():
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root",
            result="invalid_payload",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "workspace_root must be a non-empty, non-whitespace string",
            },
        )

    # Apply via the AccessService method, which orchestrates set_workspace_root
    # plus per-client session/pending invalidation and audit logging.
    #
    # WorkspaceRootValidationError (BL-051 AP-10.5b F5) signals an invalid
    # new_root (does not exist on disk, is not a directory, or fails to
    # resolve). Validation runs BEFORE any side-effect, so a 400 response
    # leaves sessions/pending requests untouched.
    try:
        result = svc.apply_workspace_root_change_for_client(
            slot_id,
            req.workspace_root,
            actor=client_id,
            correlation_id=x_correlation_id,
        )
    except WorkspaceRootValidationError as e:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root",
            result="invalid_root",
            client_ip=client_ip,
            correlation_id=correlation_id,
            target_slot_id=slot_id,
            x_correlation_id=x_correlation_id,
            reason=e.reason,
        )
        return JSONResponse(
            status_code=400,
            content={"error": e.reason, "message": e.message},
        )

    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_update_workspace_root",
        path=f"/ops/clients/{slot_id}/workspace_root",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_slot_id=slot_id,
        x_correlation_id=x_correlation_id,
        change_status=result["status"],
    )

    return JSONResponse({
        "status": "success",
        "slot_id": slot_id,
        "result": result,
    })


@router.post("/{slot_id}/workspace_root/preview")
async def preview_workspace_root(
    slot_id: str,
    req: UpdateWorkspaceRootRequest,
    request: Request,
):
    """Preview side-effects of a per-client workspace_root change (BL-051 AP-6).

    Read-only. Returns a :class:`WorkspaceRootChangePreviewDTO` describing
    exactly what the corresponding ``PUT /ops/clients/{slot_id}/workspace_root``
    would invalidate, across the three orthogonal pending-state stores
    (Concept §2.5, AP-6 extension):

      1. Active session in ``SessionStore`` (PK ``client_id``).
      2. Pending read-session-approval request in
         ``SQLiteSessionRequestStore`` (PK ``client_id``).
      3. Pending write-confirmation requests in ``ConfirmationHub`` (0..N).

    Preview is **advisory** — the apply call recomputes affected sessions
    and pending requests at commit time. No snapshot token is exchanged
    between preview and apply.

    Identity preview (``proposed_root == current``) returns empty lists
    and all ``would_invalidate_*`` flags ``False``.

    Returns:
        200: {"status": "success", "slot_id": ..., "preview": {...}}
        400: Missing/empty workspace_root OR caller header missing
        403: IP binding fails OR caller is unknown / unoccupied /
             not governance_authorized
        404: slot_id is not a valid governance slot
        409: slot_id is a valid slot but is unoccupied
             (display_name IS NULL)
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id

    # Extract & validate caller (Layer 1+2+3).
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_preview_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root/preview",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return error_resp

    svc = request.app.state.access_service

    # Existence + occupancy precondition (mirrors PUT endpoint).
    target = svc.mk_store.get_client(slot_id)
    if target is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_preview_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root/preview",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot",
            },
        )
    if target.display_name is None:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_preview_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root/preview",
            result="unoccupied_slot",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=409,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is unoccupied (no display_name)",
            },
        )

    # Reject empty / whitespace-only payload (consistent with PUT).
    if not req.workspace_root or not req.workspace_root.strip():
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_preview_workspace_root",
            path=f"/ops/clients/{slot_id}/workspace_root/preview",
            result="invalid_payload",
            client_ip=client_ip,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "workspace_root must be a non-empty, non-whitespace string",
            },
        )

    # Compute the preview via the AccessService read-only method.
    preview_dto = svc.preview_workspace_root_change_for_client(
        slot_id,
        req.workspace_root,
    )

    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_preview_workspace_root",
        path=f"/ops/clients/{slot_id}/workspace_root/preview",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_slot_id=slot_id,
    )

    return JSONResponse({
        "status": "success",
        "slot_id": slot_id,
        "preview": preview_dto.model_dump(),
    })
