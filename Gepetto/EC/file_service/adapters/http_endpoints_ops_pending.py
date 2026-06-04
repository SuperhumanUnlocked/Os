# ---
# Header_Standard: "V1.4"
# Title: "HTTP Ops Pending Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpEndpointsOpsPending"
# FilePath: "Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Ops Pending HTTP endpoints (/ops/pending/*) for Access Service.
#   List, detail, approve, reject pending write requests.
# Version: "1.0.0"
# DocID: "a789012345678901abcdef1234567890"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""HTTP router for /ops/pending/* — list, detail, approve, reject pending
write requests. Approve/reject enforce the Actor≠Actor check.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

# Cross-domain imports: shared HTTP infrastructure from EC/file_service
from Gepetto.EC.file_service.adapters.http_common import (
    normalize_path,
    extract_and_validate_ops_client,
    extract_and_validate_worker_self_read,
    check_actor_non_identity,
    operation_result_http_status,
)
from Gepetto.EC.file_service.dtos.ui.sessions import (
    PendingDetailResponse,
    PendingListResponse,
    PendingOperationResultDTO,
    PendingRejectRequest,
    PendingRequestDTO,
    PendingRequestDetailDTO,
)


# ============================================
# Router Setup
# ============================================

router = APIRouter(prefix="/ops/pending")

logger = logging.getLogger(__name__)


# ============================================
# Endpoints
# ============================================

@router.get("", response_model=PendingListResponse)
async def get_pending_list(request: Request, limit: int = 50):
    """List pending requests — metadata only, no payload content.
    limit is capped at 100.
    """
    # Extract and validate client_id (uses existing helpers)
    client_id, error = extract_and_validate_ops_client(request)
    if error:
        return error
    
    # Get hub
    hub = request.app.state.access_service.confirmation_hub
    
    # Get all pending requests from hub
    all_requests = hub.get_pending_requests()
    
    # Sort by created_at (newest first) and apply limit
    # Limit to max 100 for safety
    limit = min(limit, 100)
    sorted_requests = sorted(
        all_requests,
        key=lambda r: r.get('created_at', ''),
        reverse=True
    )[:limit]
    
    # Normalize paths in copies (defense in depth, no in-place mutation
    # of ConfirmationHub-owned dicts).
    items = []
    for req in sorted_requests:
        item = dict(req)
        try:
            item['path'] = normalize_path(item['path'])
        except ValueError:
            # If normalization fails, leave as-is (shouldn't happen)
            pass
        items.append(PendingRequestDTO(**item))
    
    return PendingListResponse(
        status="success",
        count=len(items),
        pending_requests=items,
    )


@router.get(
    "/{request_id}",
    response_model=PendingDetailResponse,
)
async def get_pending_detail(request: Request, request_id: str):
    """Get a single pending request's details — metadata only, no payload.

    Two authorization paths, worker first: (1) Worker-Self-Read — a
    worker_authorized client may read its OWN request (owner-match against
    the persisted owner, capability-based, no hardcoded id), even without
    governance; (2) Governance fallback — a governance_authorized client may
    read ANY request (incl. 404 on unknown id). Anti-IDOR: for a
    non-governance client the fallback returns 403 before the not_found→404
    check, so a foreign id and an unknown id are indistinguishable (no
    existence leak). Owner-match never uses a wire-supplied owner.
    """
    # Single fetch up front: the persisted owner is needed for the worker
    # self-read gate, and the request is needed to build the response on
    # either grant path. Avoids a double hub lookup.
    hub = request.app.state.access_service.confirmation_hub
    pending = hub.get_request(request_id)
    owner_client_id = (
        pending.details.get("client_id")
        if pending.outcome != "not_found"
        else None
    )

    # Path 1 — Worker-Self-Read (own request only). On any failure we discard
    # this error and defer to the governance fallback, which owns the surfaced
    # denial (Anti-IDOR).
    worker_client_id, worker_error = extract_and_validate_worker_self_read(
        request, owner_client_id=owner_client_id
    )
    if worker_error is None:
        granted_via, actor = "worker_self_read", worker_client_id
    else:
        # Path 2 — Governance fallback (full visibility).
        client_id, gov_error = extract_and_validate_ops_client(request)
        if gov_error:
            logger.info(
                "ops_pending_detail_denied",
                extra={"request_id": request_id},
            )
            return gov_error
        if pending.outcome == "not_found":
            return JSONResponse(
                {"status": "error", "error": "NotFound", "message": "Request not found"},
                status_code=404
            )
        granted_via, actor = "governance", client_id

    logger.info(
        "ops_pending_detail_granted",
        extra={"path": granted_via, "client_id": actor, "request_id": request_id},
    )

    # Build DTO from OperationResult: details carries the metadata fields,
    # current_status carries the DB status, outcome fields populate for
    # terminal records. Normalize path on a copy.
    item = {
        "request_id": pending.request_id,
        "current_status": pending.current_status,
        "outcome": pending.outcome,
        "failure_class": pending.failure_class,
        "reason": pending.reason,
        "resolved_by": pending.resolved_by,
        "resolved_at": pending.resolved_at,
        **dict(pending.details),
    }
    try:
        item['path'] = normalize_path(item['path'])
    except ValueError:
        # If normalization fails, leave as-is (shouldn't happen)
        pass

    return PendingDetailResponse(
        status="success",
        request=PendingRequestDetailDTO(**item),
    )


@router.post(
    "/{request_id}/approve",
    response_model=PendingOperationResultDTO,
    response_model_exclude_none=True,
)
async def approve_request(request: Request, request_id: str, response: Response):
    """Approve and execute a pending request.

    Auth chain: IP allowlist (middleware) → extract_and_validate_ops_client
    → existence (404) → Actor≠Actor (403). Then execute via the Hub, consume
    the OperationResult, map outcome → HTTP status (operation_result_http_status).

    Truth-flow: client_id is passed to the Hub as approved_by, so
    OperationResult.resolved_by is the real approving actor (not a hardcoded
    "admin"); race-lost (not_pending) and failed outcomes map to 409 / 422,
    not masked as a static "executed". Response shapes: 200/202/409/422 are
    OperationResult-shaped (PendingOperationResultDTO); 400/403/404 are
    pre-Hub errors (legacy JSONResponse); 500 is a true Hub exception.
    """
    # Layer 2: Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # Get hub
    hub = request.app.state.access_service.confirmation_hub
    
    # Layer 3: Get request from hub
    pending = hub.get_request(request_id)
    
    if pending.outcome == "not_found":
        # Not found (or already resolved) → 404
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Layer 4: Actor≠Actor invariant (Ops-authz handled in extract_and_validate_ops_client)
    requesting_client_id = pending.details.get('client_id')
    error_resp = check_actor_non_identity(
        approving_client_id=client_id,
        requesting_client_id=requesting_client_id,
    )
    if error_resp:
        # Actor≠Actor violated → 403
        return error_resp
    
    # Resolve the request-owner's CURRENT per-client root for the Hub
    # drift-gate. Authoritative source is MK governance via access_service;
    # the Hub stays governance-free and only string-compares. None (owner
    # gone / no root) -> Hub rejects client_root_unverifiable.
    svc = request.app.state.access_service
    _owner = svc.mk_store.get_client(requesting_client_id)
    current_client_root = _owner.workspace_root if _owner is not None else None

    # Layer 5: Approve via hub, consume OperationResult
    try:
        result = hub.approve_request(
            request_id,
            approved_by=client_id,
            current_client_root=current_client_root,
        )
    except Exception as e:
        # True system error (DB, disk, OS) — not an OperationResult outcome
        return JSONResponse(
            {"status": "error", "error": "ExecutionFailed",
             "message": str(e)},
            status_code=500
        )
    
    response.status_code = operation_result_http_status(result)
    return PendingOperationResultDTO(**result.as_dict())


@router.post(
    "/{request_id}/reject",
    response_model=PendingOperationResultDTO,
    response_model_exclude_none=True,
)
async def reject_request(
    request: Request,
    request_id: str,
    response: Response,
    body: Optional[PendingRejectRequest] = None,
):
    """Reject a pending request. Auth chain identical to approve (IP allowlist
    → ops gate → existence 404 → Actor≠Actor 403), then reject via the Hub,
    consume the OperationResult, map outcome → HTTP status.

    Truth-flow: client_id → Hub as rejected_by (resolved_by is the real
    rejecting actor, not "admin"). Optional body (PendingRejectRequest)
    carries a structured reason; without a body, reason=None (legacy-safe).
    race-lost (not_pending) maps to 409. Response shapes: 200/202/409/422
    OperationResult-shaped; 400/403/404 pre-Hub (legacy JSONResponse); 500 a
    true Hub exception.
    """
    # Layer 2: Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # Get hub
    hub = request.app.state.access_service.confirmation_hub
    
    # Layer 3: Get request from hub
    pending = hub.get_request(request_id)
    
    if pending.outcome == "not_found":
        # Not found (or already resolved) → 404
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Layer 4: Actor≠Actor invariant (Ops-authz handled in extract_and_validate_ops_client)
    requesting_client_id = pending.details.get('client_id')
    error_resp = check_actor_non_identity(
        approving_client_id=client_id,
        requesting_client_id=requesting_client_id,
    )
    if error_resp:
        # Actor≠Actor violated → 403
        return error_resp
    
    # Layer 5: Reject via hub, consume OperationResult
    reason = body.reason if body is not None else None
    try:
        result = hub.reject_request(
            request_id,
            reason=reason,
            rejected_by=client_id,
        )
    except Exception as e:
        # True system error (DB, disk, OS) — not an OperationResult outcome
        return JSONResponse(
            {"status": "error", "error": "CleanupFailed",
             "message": str(e)},
            status_code=500
        )
    
    response.status_code = operation_result_http_status(result)
    return PendingOperationResultDTO(**result.as_dict())
