# ---
# Header_Standard: "V1.4"
# Title: "HTTP Ops Sessions Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpEndpointsOpsSessions"
# FilePath: "Gepetto/services/access/adapters/http_endpoints_ops_sessions.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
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

"""
Ops Sessions HTTP Endpoints Router

Handles all /ops/sessions/* endpoints:
- List active sessions (read-only)
- Revoke sessions (destructive)
- List pending session requests
- Approve/deny session requests (creates/destroys sessions)

Extracted from http_adapter.py as part of modularization effort.
All endpoints use Depends for dependency injection.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

# Import helpers from common module
try:
    from .http_common import extract_and_validate_ops_client
except ImportError:
    # Fallback for script execution - add parent to path first
    import sys
    from pathlib import Path
    parent_dir = str(Path(__file__).parent.parent)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
    
    from adapters.http_common import extract_and_validate_ops_client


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

@router.get("/list")
async def get_sessions_list(request: Request):
    """
    List all active sessions.
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Read-only operation
    
    Returns:
        200: {"sessions": [{...}, {...}]}
        400: Missing client_id
        403: IP not allowed or client_id binding failed
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_get_sessions",
            path="/ops/sessions/list",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Get active sessions
    svc = request.app.state.access_service
    sessions = svc.session_manager.list_active_sessions()
    
    # Audit
    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_sessions",
        path="/ops/sessions/list",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        count=len(sessions)
    )
    
    return JSONResponse({
        "status": "success",
        "sessions": sessions
    })


@router.post("/revoke")
async def revoke_session(req: RevokeSessionRequest, request: Request):
    """
    Revoke session for a client (idempotent).
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Authorization check (approve_client_ids)
    - Idempotent (returns false if session doesn't exist)
    
    Body:
        {"client_id": "claude_desktop"}
    
    Returns:
        200: {"status": "ok", "revoked": true/false}
        400: Missing client_id
        403: Not authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id (the one performing the action)
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_revoke_session",
            path="/ops/sessions/revoke",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can revoke sessions)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if calling_client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_revoke_session",
            path="/ops/sessions/revoke",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to revoke sessions"},
            status_code=403
        )
    
    # Revoke session (idempotent)
    svc = request.app.state.access_service
    revoked = svc.session_manager.terminate_session(req.client_id)
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_revoke_session",
        path="/ops/sessions/revoke",
        result="success" if revoked else "not_found",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=req.client_id,
        revoked=revoked
    )
    
    return JSONResponse({
        "status": "ok",
        "revoked": revoked
    })


# ============================================
# Session Request Endpoints (WP-2.7.3)
# ============================================

@router.get("/requests")
async def list_session_requests(request: Request):
    """
    List pending session requests.
    
    Requires:
    - Client must be in visible_client_ids
    
    Returns:
        200: {"status": "success", "count": N, "requests": [...]}
        403: Not authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_list_session_requests",
            path="/ops/sessions/requests",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Get pending requests
    svc = request.app.state.access_service
    requests = svc.session_request_store.list_pending()
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_list_session_requests",
        path="/ops/sessions/requests",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        count=len(requests)
    )
    
    return JSONResponse({
        "status": "success",
        "count": len(requests),
        "requests": [r.to_dict() for r in requests]
    })


@router.post("/requests/approve")
async def approve_session_request(req: dict, request: Request):
    """
    Approve session request → create active session.
    
    Requires:
    - Client must be in approve_client_ids
    
    Body:
        {"target_client_id": "claude_desktop"}
    
    Returns:
        200: {"status": "ok", "approved": true, "session": {...}}
        400: Missing target_client_id or invalid request
        403: Not authorized
        404: Request not found
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate calling client
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_approve_session_request",
            path="/ops/sessions/requests/approve",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can approve)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if calling_client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_approve_session_request",
            path="/ops/sessions/requests/approve",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to approve session requests"},
            status_code=403
        )
    
    # Extract target_client_id from body
    if isinstance(req, dict):
        target_client_id = req.get('target_client_id')
    else:
        target_client_id = None
    
    if not target_client_id:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    
    # Approve request (removes from store)
    svc = request.app.state.access_service
    session_req = svc.session_request_store.approve(target_client_id)
    
    if not session_req:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_approve_session_request",
            path="/ops/sessions/requests/approve",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
            target_client_id=target_client_id
        )
        return JSONResponse(
            {"status": "error", "error": "NotFound",
             "message": f"Session request not found for client: {target_client_id}"},
            status_code=404
        )
    
    # Create ACTIVE session (WP-2.7: with root_revision)
    current_revision = svc.session_store.get_current_root_revision()
    session_id = svc.session_manager.create_session(target_client_id, current_revision)
    session = svc.session_manager.store.get(target_client_id)
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_approve_session_request",
        path="/ops/sessions/requests/approve",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=target_client_id,
        session_id=session_id
    )
    
    return JSONResponse({
        "status": "ok",
        "approved": True,
        "client_id": target_client_id,
        "session": session.to_dict() if session else None
    })


@router.post("/requests/deny")
async def deny_session_request(req: dict, request: Request):
    """
    Deny session request → cleanup without creating session.
    
    Requires:
    - Client must be in approve_client_ids
    
    Body:
        {"target_client_id": "claude_desktop"}
    
    Returns:
        200: {"status": "ok", "denied": true}
        400: Missing target_client_id
        403: Not authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate calling client
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_deny_session_request",
            path="/ops/sessions/requests/deny",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can deny)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if calling_client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_deny_session_request",
            path="/ops/sessions/requests/deny",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to deny session requests"},
            status_code=403
        )
    
    # Extract target_client_id from body
    if isinstance(req, dict):
        target_client_id = req.get('target_client_id')
    else:
        target_client_id = None
    
    if not target_client_id:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    
    # Deny request (removes from store)
    svc = request.app.state.access_service
    denied = svc.session_request_store.deny(target_client_id)
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_deny_session_request",
        path="/ops/sessions/requests/deny",
        result="success" if denied else "not_found",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=target_client_id,
        denied=denied
    )
    
    return JSONResponse({
        "status": "ok",
        "denied": denied
    })
