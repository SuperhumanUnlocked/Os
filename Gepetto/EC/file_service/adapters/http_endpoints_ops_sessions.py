# ---
# Header_Standard: "V1.4"
# Title: "HTTP Ops Sessions Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpEndpointsOpsSessions"
# FilePath: "Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Ops Sessions HTTP endpoints (/ops/sessions/*) for Access Service.
#   List/revoke sessions, approve/deny session requests.
# Version: "1.0.0"
# DocID: "c901234567890123def34567890123de"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""HTTP router for /ops/sessions/* — list active sessions (read-only),
revoke (destructive), list session requests, approve/deny requests
(create/destroy sessions).
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

# Cross-domain imports: shared HTTP infrastructure from EC/file_service
from Gepetto.EC.file_service.adapters.http_common import (
    extract_and_validate_ops_client,
    extract_and_validate_worker_self,
    routed_poll_to_http,
)

# Typed response/request DTOs for /ops/sessions/* surface.
from Gepetto.EC.file_service.dtos.ui.sessions import (
    ActiveSessionDTO,
    SessionRequestActionRequest,
    SessionRequestApproveResponse,
    SessionRequestDenyResponse,
    SessionRequestDTO,
    SessionRequestsListResponse,
    SessionRevokeResponse,
    SessionsListResponse,
)


# ============================================
# Router Setup
# ============================================

router = APIRouter(prefix="/ops/sessions")


# ============================================
# Request Models
# ============================================

class RevokeSessionRequest(BaseModel):
    """Request body for /ops/sessions/revoke"""
    client_id: str


# ============================================
# Session Management Endpoints
# ============================================

@router.get("/list", response_model=SessionsListResponse)
async def get_sessions_list(request: Request):
    """List all active sessions (read-only)."""
    # Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # Get active sessions
    svc = request.app.state.access_service
    sessions = svc.session_manager.list_active_sessions()
    # session_manager.list_active_sessions() returns list[Dict] (already
    # serialized via SessionData.to_dict() upstream), so **s splat is
    # the correct construction path.
    items = [ActiveSessionDTO(**s) for s in sessions]
    
    return SessionsListResponse(
        status="success",
        sessions=items,
    )


@router.post("/revoke", response_model=SessionRevokeResponse)
async def revoke_session(req: RevokeSessionRequest, request: Request):
    """Revoke a client's session — idempotent (revoked=false if none existed)."""
    # Extract & validate client_id (the one performing the action)
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # Revoke session (idempotent)
    svc = request.app.state.access_service
    revoked = svc.session_manager.terminate_session(req.client_id)
    
    return SessionRevokeResponse(
        status="ok",
        revoked=revoked,
    )


# ============================================
# Session Request Endpoints
# ============================================

@router.get("/requests", response_model=SessionRequestsListResponse)
async def list_session_requests(request: Request):
    """List pending session requests."""
    # Extract & validate client_id
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # Get pending requests
    svc = request.app.state.access_service
    requests = svc.session_request_store.list_pending()
    items = [SessionRequestDTO(**r.to_dict()) for r in requests]
    
    return SessionRequestsListResponse(
        status="success",
        count=len(items),
        requests=items,
    )


@router.post("/requests/approve", response_model=SessionRequestApproveResponse)
async def approve_session_request(req: dict, request: Request):
    """Approve a session request → create an active session.

    req: dict (not a typed body) is intentional: it keeps a wire-stable 400
    instead of FastAPI's 422, and SessionRequestActionRequest's
    extra="forbid" turns unknown fields into 400. Endpoint-specific: 404 if
    the request is not found.
    """
    # Extract & validate calling client
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # model_validate inline; wire-stable 400 on missing/invalid/extra fields.
    try:
        body = SessionRequestActionRequest.model_validate(req)
    except ValidationError:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    target_client_id = body.target_client_id
    
    # Approve request (removes from store)
    svc = request.app.state.access_service
    session_req = svc.session_request_store.approve(target_client_id)
    
    if not session_req:
        return JSONResponse(
            {"status": "error", "error": "NotFound",
             "message": f"Session request not found for client: {target_client_id}"},
            status_code=404
        )
    
    # Create ACTIVE session (with root_revision)
    current_revision = svc.session_store.get_current_root_revision()
    session_id = svc.session_manager.create_session(target_client_id, current_revision)
    session = svc.session_manager.store.get(target_client_id)
    
    session_dto = ActiveSessionDTO(**session.to_dict()) if session else None
    return SessionRequestApproveResponse(
        status="ok",
        approved=True,
        client_id=target_client_id,
        session=session_dto,
    )


@router.post("/requests/deny", response_model=SessionRequestDenyResponse)
async def deny_session_request(req: dict, request: Request):
    """Deny a session request → cleanup, no session created.

    req: dict (not a typed body) keeps a wire-stable 400 instead of 422;
    SessionRequestActionRequest's extra="forbid" turns unknown fields into
    400.
    """
    # Extract & validate calling client
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
    # model_validate inline; wire-stable 400.
    try:
        body = SessionRequestActionRequest.model_validate(req)
    except ValidationError:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    target_client_id = body.target_client_id
    
    # Deny request (removes from store)
    svc = request.app.state.access_service
    denied = svc.session_request_store.deny(target_client_id)
    
    return SessionRequestDenyResponse(
        status="ok",
        denied=denied,
    )


# ============================================
# Worker-Self Read-Session Poll
# ============================================

@router.get("/self/poll")
async def poll_own_session(request: Request):
    """Worker-self read-session poll. A worker_authorized client polls the
    status of ITS OWN pending read-session. The session anchor is derived
    server-side from the authenticated client_id (``session:<client_id>``) and
    is NEVER taken from the request -- Anti-IDOR by construction. Dispatches
    through OperationRouter.route_poll, which owns the session-store lookup and
    the owner-check (trivially satisfied here: the anchor cid IS the caller).

    Auth exception: unlike the other /ops/sessions/* routes (operator
    management, governance_authorized), this is a worker-self route gated on
    worker_authorized. The wire body mirrors the RoutedPollResult outcomes;
    every non-error poll state is 200 (the worker discriminates on ``outcome``).
    """
    client_id, error_resp = extract_and_validate_worker_self(request)
    if error_resp:
        return error_resp

    router_ = request.app.state.operation_router
    routed = router_.route_poll(client_id, f"session:{client_id}")
    status_code, body = routed_poll_to_http(routed)
    return JSONResponse(body, status_code=status_code)
