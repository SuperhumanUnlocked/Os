# ---
# Header_Standard: "V1.4"
# Title: "HTTP Ops Pending Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpEndpointsOpsPending"
# FilePath: "Gepetto/services/access/adapters/http_endpoints_ops_pending.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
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

"""
Ops Pending HTTP Endpoints Router

Handles all /ops/pending/* endpoints:
- List pending requests (filtered by visible_client_ids)
- Get request details
- Approve request (with Actor≠Actor check)
- Reject request (with Actor≠Actor check)

Extracted from http_adapter.py as part of modularization effort.
All endpoints use Depends for dependency injection.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

# Import helpers from common module
try:
    from .http_common import (
        normalize_path,
        extract_and_validate_ops_client,
        check_ops_visibility,
        check_ops_authorization
    )
    from .http_deps import get_access_service
except ImportError:
    # Fallback for script execution - add parent to path first
    import sys
    from pathlib import Path
    parent_dir = str(Path(__file__).parent.parent)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
    
    from adapters.http_common import (
        normalize_path,
        extract_and_validate_ops_client,
        check_ops_visibility,
        check_ops_authorization
    )
    from adapters.http_deps import get_access_service


# ============================================
# Router Setup
# ============================================

router = APIRouter(prefix="/ops/pending")


# ============================================
# Endpoints
# ============================================

@router.get("")
async def get_pending_list(request: Request, limit: int = 50):
    """
    List pending requests (server-side filtered by visible_client_ids).
    
    Returns metadata only (NO payload content).
    Filters by ops.visible_client_ids to prevent info leakage.
    
    Args:
        limit: Max number of results (default 50, max 100)
    
    Returns:
        200: List of pending requests (may be empty)
        403: IP not allowed or client_id binding failed
    """
    # Extract and validate client_id (uses existing helpers)
    client_id, error = extract_and_validate_ops_client(request)
    if error:
        return error
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # RELOAD from JSONL (MCP may have created new requests!)
    hub.reload()
    
    # Server-side filtering by visible_client_ids
    ops_config = config.get('http', {}).get('ops', {})
    visible_client_ids = ops_config.get('visible_client_ids', [])
    
    # Get all pending requests from hub
    all_requests = hub.get_pending_requests()
    
    # Filter by visibility (only show requests from visible clients)
    filtered_requests = [
        req for req in all_requests
        if req.get('client_id') in visible_client_ids
    ]
    
    # Sort by created_at (newest first) and apply limit
    # Limit to max 100 for safety
    limit = min(limit, 100)
    sorted_requests = sorted(
        filtered_requests,
        key=lambda r: r.get('created_at', ''),
        reverse=True
    )[:limit]
    
    # Normalize paths in responses (defense in depth)
    for req in sorted_requests:
        try:
            req['path'] = normalize_path(req['path'])
        except ValueError:
            # If normalization fails, leave as-is (shouldn't happen)
            pass
    
    # Log access (audit trail)
    request.app.state.access_service.audit_logger.log_with_context(
        client_id=client_id,
        action="ops_list_pending",
        path="/ops/pending",
        result="success",
        client_ip=request.state.client_ip,
        correlation_id=request.state.request_id,
        count=len(sorted_requests)
    )
    
    return JSONResponse({
        "status": "success",
        "count": len(sorted_requests),
        "pending_requests": sorted_requests
    })


@router.get("/{request_id}")
async def get_pending_detail(request: Request, request_id: str):
    """
    Get single pending request details (metadata only, NO payload).
    
    Security: Returns 404 if request not visible (visible_client_ids).
    This prevents info leakage about existence of requests.
    
    Args:
        request_id: Pending request ID
    
    Returns:
        200: Request metadata (no payload content)
        404: Request not found or not visible (no leak)
        403: IP not allowed or client_id binding failed
    """
    # Extract and validate client_id
    client_id, error = extract_and_validate_ops_client(request)
    if error:
        return error
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # Get request from hub (metadata only)
    pending = hub.get_request(request_id)
    
    if not pending:
        # Not found → 404 (don't reveal existence)
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Visibility check (server-side filtering)
    ops_config = config.get('http', {}).get('ops', {})
    error_resp = check_ops_visibility(pending, ops_config)
    if error_resp:
        # Not visible → 404 (no leak, treat as "not found")
        return error_resp
    
    # Normalize path (defense in depth)
    try:
        pending['path'] = normalize_path(pending['path'])
    except ValueError:
        # If normalization fails, leave as-is (shouldn't happen)
        pass
    
    # Log access (audit trail)
    request.app.state.access_service.audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_pending",
        path=f"/ops/pending/{request_id}",
        result="success",
        client_ip=request.state.client_ip,
        correlation_id=request.state.request_id,
        request_id=request_id
    )
    
    return JSONResponse({
        "status": "success",
        "request": pending
    })


@router.post("/{request_id}/approve")
async def approve_request(request: Request, request_id: str):
    """
    Approve and execute pending request.
    
    Security Layers (correct order - ChatGPT-reviewed):
    1. IP Allowlist (middleware)
    2. Extract & validate client_id (IP binding)
    3. Request existence check
    4. Visibility check (404 no leak)
    5. Authorization check (403)
    6. Actor≠Actor check (403)
    7. Execute
    
    Returns:
        200: Request approved and executed
        400: Missing client_id
        403: Not authorized or Actor≠Actor
        404: Request not found or not visible (no leak)
        500: Execution error
    
    Audit: Logs ALL outcomes (404, 403, success, error).
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Layer 2: Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        # Audit: validation error
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # RELOAD before approve (stale data protection!)
    hub.reload()
    
    # Layer 3: Get request from hub
    pending = hub.get_request(request_id)
    
    if not pending:
        # Not found (or already resolved) → 404
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Layer 4: Visibility check (server-side filtering)
    ops_config = config.get('http', {}).get('ops', {})
    error_resp = check_ops_visibility(pending, ops_config)
    if error_resp:
        # Not visible → 404 (no leak)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="not_visible",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 5+6: Authorization + Actor≠Actor
    requesting_client_id = pending.get('client_id')
    error_resp = check_ops_authorization(
        approving_client_id=client_id,
        requesting_client_id=requesting_client_id,
        ops_config=ops_config
    )
    if error_resp:
        # Not authorized or Actor≠Actor → 403
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 7: Execute
    try:
        # Approve and execute via hub
        hub.approve_request(request_id)
        
        # Audit: success
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="executed",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        
        return JSONResponse({
            "status": "executed",
            "request_id": request_id,
            "correlation_id": correlation_id,
            "message": "Request approved and executed"
        })
    
    except Exception as e:
        # Execution error
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "ExecutionFailed",
             "message": str(e)},
            status_code=500
        )


@router.post("/{request_id}/reject")
async def reject_request(request: Request, request_id: str):
    """
    Reject and cleanup pending request.
    
    Security Layers (identical to approve):
    1. IP Allowlist (middleware)
    2. Extract & validate client_id (IP binding)
    3. Request existence check
    4. Visibility check (404 no leak)
    5. Authorization check (403)
    6. Actor≠Actor check (403)
    7. Reject
    
    Returns:
        200: Request rejected and removed
        400: Missing client_id
        403: Not authorized or Actor≠Actor
        404: Request not found or not visible (no leak)
        500: Cleanup error
    
    Audit: Logs ALL outcomes (404, 403, success, error).
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Layer 2: Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        # Audit: validation error
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # RELOAD before reject (stale data protection!)
    hub.reload()
    
    # Layer 3: Get request from hub
    pending = hub.get_request(request_id)
    
    if not pending:
        # Not found (or already resolved) → 404
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Layer 4: Visibility check (server-side filtering)
    ops_config = config.get('http', {}).get('ops', {})
    error_resp = check_ops_visibility(pending, ops_config)
    if error_resp:
        # Not visible → 404 (no leak)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="not_visible",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 5+6: Authorization + Actor≠Actor
    requesting_client_id = pending.get('client_id')
    error_resp = check_ops_authorization(
        approving_client_id=client_id,
        requesting_client_id=requesting_client_id,
        ops_config=ops_config
    )
    if error_resp:
        # Not authorized or Actor≠Actor → 403
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 7: Reject
    try:
        # Reject and cleanup via hub
        hub.reject_request(request_id)
        
        # Audit: success
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="rejected",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        
        return JSONResponse({
            "status": "rejected",
            "request_id": request_id,
            "correlation_id": correlation_id,
            "message": "Request rejected and removed"
        })
    
    except Exception as e:
        # Cleanup error
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "CleanupFailed",
             "message": str(e)},
            status_code=500
        )
