# ---
# Header_Standard: "V1.4"
# Title: "HTTP Ops Workspace Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpEndpointsOpsWorkspace"
# FilePath: "Gepetto/services/access/adapters/http_endpoints_ops_workspace.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Ops Workspace HTTP endpoints (/ops/workspace/*) for Access Service.
#   Get/set workspace root with session revocation on change.
# Version: "1.0.0"
# DocID: "b890123456789012bcdef23456789012"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""
Ops Workspace HTTP Endpoints Router

Handles all /ops/workspace/* endpoints:
- Get current workspace root (read-only)
- Set workspace root (destructive, revokes all sessions)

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

router = APIRouter(prefix="/ops/workspace")


# ============================================
# Request Models
# ============================================

class SetWorkspaceRequest(BaseModel):
    """Request body for /ops/workspace/set"""
    workspace_root: str


# ============================================
# Endpoints
# ============================================

@router.get("/current")
async def get_workspace_current(request: Request):
    """
    Get current workspace root.
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Read-only operation
    
    Returns:
        200: {"workspace_root": "D:\\ai"}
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
            action="ops_get_workspace",
            path="/ops/workspace/current",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Get current workspace root
    svc = request.app.state.access_service
    workspace_root = str(svc.workspace_root)
    
    # Audit
    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_workspace",
        path="/ops/workspace/current",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id
    )
    
    return JSONResponse({
        "status": "success",
        "workspace_root": workspace_root
    })


@router.post("/set")
async def set_workspace_root(req: SetWorkspaceRequest, request: Request):
    """
    Set new workspace root (hot reload with session revocation).
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Authorization check (approve_client_ids)
    - Destructive operation (revokes all sessions!)
    
    Body:
        {"workspace_root": "D:\\ai\\Gepetto"}
    
    Returns:
        200: {"status": "ok", "workspace_root": "...", "sessions_revoked": 2}
        400: Invalid path or missing client_id
        403: Not authorized
        500: Operation failed
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can change workspace)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to change workspace root"},
            status_code=403
        )
    
    # Apply workspace root change
    svc = request.app.state.access_service
    
    try:
        result = svc.apply_workspace_root_change(req.workspace_root)
        
        # Audit: success
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="success",
            client_ip=client_ip,
            correlation_id=correlation_id,
            new_root=result['new_root'],
            sessions_revoked=result['sessions_revoked']
        )
        
        return JSONResponse(result)
    
    except ValueError as e:
        # Validation error (path invalid)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="validation_error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            error=str(e)
        )
        return JSONResponse(
            {"status": "error", "error": "ValidationError", "message": str(e)},
            status_code=400
        )
    
    except Exception as e:
        # Operation failed
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            error=str(e)
        )
        return JSONResponse(
            {"status": "error", "error": type(e).__name__, "message": str(e)},
            status_code=500
        )
