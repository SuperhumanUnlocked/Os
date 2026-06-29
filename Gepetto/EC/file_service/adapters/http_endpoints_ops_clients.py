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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Ops Client Settings HTTP endpoints (/ops/clients/*) for Access Service.
#   GET lists all 7 governance slots, PUT updates per-slot read/write
#   auto-approve flags. Rewired to MKStore (read) and GovernanceTooling
#   (write); legacy clients.yaml + client_settings table are no longer
#   consulted.
# Version: "2.0.0"
# DocID: "ops-clients-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:pydantic@2.5.3"
# ---

"""HTTP router for /ops/clients/* — list governance slots and update
per-slot auto-approve flags + workspace_root.

Authorization via extract_and_validate_ops_client (header + IP binding +
MKStore.governance_authorized). Data source: MK/governance.db —
mk_store (read), GovernanceTooling (write); legacy clients.yaml +
access.db.client_settings are not consulted.
"""

from typing import List, Optional

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from Gepetto.EC.file_service.adapters.http_common import extract_and_validate_ops_client
from Gepetto.EC.file_service.access_service import WorkspaceRootValidationError
from Gepetto.EC.file_service.dtos.ui.governance import (
    GovernanceClientDTO,
    GovernanceClientListResponse,
    GovernanceClientUpdateEcho,
    GovernanceClientUpdateResponse,
    WorkspaceRootChangeResponse,
    WorkspaceRootChangeResult,
    WorkspaceRootChangePreviewResponse,
)
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence.cli import make_auto_snapshot_hook

# ============================================
# Router Setup
# ============================================

router = APIRouter(prefix="/ops/clients")


# ============================================
# DTOs
# ============================================

class UpdateClientSettingsRequest(BaseModel):
    """Request body for PUT /ops/clients/{slot_id}.

    Both fields are optional; at least one must be present (enforced by
    GovernanceTooling.set_approval, which rejects all-None).
    """
    read_auto_approve: Optional[bool] = None
    write_auto_approve: Optional[bool] = None


class UpdateWorkspaceRootRequest(BaseModel):
    """Request body for PUT /ops/clients/{slot_id}/workspace_root.

    Empty / whitespace-only workspace_root is rejected at the endpoint
    (400) before reaching GovernanceTooling.set_workspace_root.
    """
    workspace_root: str


# ============================================
# Helpers
# ============================================

def _client_to_dto(client) -> GovernanceClientDTO:
    """Project an MKStore.Client dataclass to the UI DTO.

    Returns the curated :class:`GovernanceClientDTO` shape: identity +
    trust + boundary + computed ``is_bound``. Runtime/profile and the
    legacy ``*_authorized`` fields are intentionally omitted — those
    belong to other domains and do not pass through this governance
    surface.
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

@router.get("", response_model=GovernanceClientListResponse)
async def get_client_settings(request: Request):
    """List all 7 governance slots — no filter (the caller is already
    governance-authorized). Empty/reserved slots are included so the UI
    can show them as adoptable placeholders.
    """
    # Extract & validate caller (Layer 1+2+3)
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service
    clients = [_client_to_dto(c) for c in svc.mk_store.list_clients()]

    return GovernanceClientListResponse(
        status="success",
        clients=clients,
    )


@router.put("/{slot_id}", response_model=GovernanceClientUpdateResponse)
async def update_client_settings(
    slot_id: str,
    req: UpdateClientSettingsRequest,
    request: Request
):
    """Update read/write auto-approve flags for a governance slot.

    Applies to new operations only. The audited actor is the caller
    (X-Access-Client-Id), not the modified slot. Endpoint-specific codes:
    404 unknown slot, 409 unoccupied slot (display_name NULL), 400 all-None
    payload. Shared auth codes via extract_and_validate_ops_client.
    """
    # Extract & validate caller (Layer 1+2+3)
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    # Existence + occupancy check (precondition for set_approval).
    target = svc.mk_store.get_client(slot_id)
    if target is None:
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot"
            }
        )
    if target.display_name is None:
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
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "At least one of read_auto_approve or write_auto_approve must be provided"
            }
        )

    # Apply update via the sole writer for governance.db.
    tooling = GovernanceTooling(
        svc.mk_db_path,
        snapshot_hook=make_auto_snapshot_hook("governance", svc.mk_db_path),
    )
    tooling.set_approval(
        slot_id,
        read=req.read_auto_approve,
        write=req.write_auto_approve,
        actor=client_id,
    )

    return GovernanceClientUpdateResponse(
        status="success",
        slot_id=slot_id,
        updated=GovernanceClientUpdateEcho(
            read_auto_approve=req.read_auto_approve,
            write_auto_approve=req.write_auto_approve,
        ),
    )


@router.put("/{slot_id}/workspace_root", response_model=WorkspaceRootChangeResponse)
async def update_workspace_root(
    slot_id: str,
    req: UpdateWorkspaceRootRequest,
    request: Request,
    x_correlation_id: Optional[str] = Header(default=None),
):
    """Update per-client workspace_root.

    Idempotent: if the proposed value matches client.workspace_root,
    nothing is invalidated. On a real change, side-effects are scoped to
    slot_id only (other clients untouched). Optional X-Correlation-Id is
    propagated to the audit event.

    Endpoint-specific codes: 404 unknown slot, 409 unoccupied slot, 400
    empty/invalid workspace_root (reasons: workspace_root_not_found /
    _not_directory / _invalid). Shared auth codes via the ops gate.
    """
    # Extract & validate caller (Layer 1+2+3).
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    # Existence + occupancy precondition.
    target = svc.mk_store.get_client(slot_id)
    if target is None:
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot",
            },
        )
    if target.display_name is None:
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
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "error": "workspace_root must be a non-empty, non-whitespace string",
            },
        )

    # Apply via the AccessService method, which orchestrates set_workspace_root
    # plus per-client session/pending invalidation.
    #
    # WorkspaceRootValidationError signals an invalid new_root (does not
    # exist on disk, is not a directory, or fails to resolve). Validation
    # runs BEFORE any side-effect, so a 400 response leaves sessions/pending
    # requests untouched.
    try:
        result = svc.apply_workspace_root_change_for_client(
            slot_id,
            req.workspace_root,
            actor=client_id,
            correlation_id=x_correlation_id,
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
    # Extract & validate caller (Layer 1+2+3).
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service

    # Existence + occupancy precondition (mirrors PUT endpoint).
    target = svc.mk_store.get_client(slot_id)
    if target is None:
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is not a valid governance slot",
            },
        )
    if target.display_name is None:
        return JSONResponse(
            status_code=409,
            content={
                "status": "error",
                "error": f"Slot '{slot_id}' is unoccupied (no display_name)",
            },
        )

    # Reject empty / whitespace-only payload (consistent with PUT).
    if not req.workspace_root or not req.workspace_root.strip():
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

    return WorkspaceRootChangePreviewResponse(
        status="success",
        slot_id=slot_id,
        preview=preview_dto,
    )
