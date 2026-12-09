"""HTTP router for /ops/sessions/* — list active sessions (read-only),
revoke (destructive), list session requests, approve/deny requests
(create/destroy sessions).
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from os_organism.EC.file_service.adapters.http_common import (
    extract_and_validate_ops_client,
    extract_and_validate_worker_self,
    routed_poll_to_http,
)
from os_organism.EC.file_service.dtos.ui.sessions import (
    ActiveSessionDTO,
    SessionRequestActionRequest,
    SessionRequestApproveResponse,
    SessionRequestDenyResponse,
    SessionRequestDTO,
    SessionRequestsListResponse,
    SessionRevokeResponse,
    SessionsListResponse,
)

router = APIRouter(prefix="/ops/sessions")


class RevokeSessionRequest(BaseModel):
    client_id: str


@router.get("/list", response_model=SessionsListResponse)
async def get_sessions_list(request: Request):
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp
    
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
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    svc = request.app.state.access_service
    revoked = svc.session_manager.terminate_session(req.client_id)
    
    return SessionRevokeResponse(
        status="ok",
        revoked=revoked,
    )


@router.get("/requests", response_model=SessionRequestsListResponse)
async def list_session_requests(request: Request):
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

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
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    try:
        body = SessionRequestActionRequest.model_validate(req)
    except ValidationError:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    target_client_id = body.target_client_id

    svc = request.app.state.access_service
    not_found = JSONResponse(
        {"status": "error", "error": "NotFound",
         "message": f"Session request not found for client: {target_client_id}"},
        status_code=404
    )
    if svc.session_request_store.get(target_client_id) is None:
        return not_found

    # BL-165: granting an existing read-session request re-enters the
    # capability gate -- the requester must still be viable and hold a read
    # grant. A missing request stays the 404 above (unchanged wire).
    decision = request.app.state.operation_router.authorize_session_grant(
        target_client_id
    )
    if decision.status == "denied":
        return JSONResponse(
            {"status": "denied", "reason": decision.reason.value},
            status_code=403,
        )

    session_req = svc.session_request_store.approve(target_client_id)
    
    if not session_req:
        return not_found
    
    current_revision = svc.session_store.get_current_root_revision()
    svc.session_manager.create_session(target_client_id, current_revision)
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
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        return error_resp

    try:
        body = SessionRequestActionRequest.model_validate(req)
    except ValidationError:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    target_client_id = body.target_client_id

    svc = request.app.state.access_service
    denied = svc.session_request_store.deny(target_client_id)
    
    return SessionRequestDenyResponse(
        status="ok",
        denied=denied,
    )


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
