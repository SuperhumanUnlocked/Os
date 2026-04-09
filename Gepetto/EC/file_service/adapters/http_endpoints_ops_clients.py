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
#   GET list all client approval settings, PUT update per-client settings.
#   Part of WP 3.3b Unified Client Approval Model (AD-3.15).
# Version: "1.0.0"
# DocID: "ops-clients-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""
Ops Client Settings HTTP Endpoints Router

Handles /ops/clients/* endpoints:
- GET  /ops/clients       → list all client approval settings
- PUT  /ops/clients/{id}  → update read/write auto-approve for a client

Security: Uses same extract_and_validate_ops_client pattern as other ops endpoints.
Changes apply to new operations only (INV-4).
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional

from Gepetto.EC.file_service.adapters.http_common import extract_and_validate_ops_client


# ============================================
# Router Setup
# ============================================

router = APIRouter(prefix="/ops/clients")


# ============================================
# Request Models
# ============================================

class UpdateClientSettingsRequest(BaseModel):
    """Request body for PUT /ops/clients/{client_id}"""
    read_auto_approve: Optional[bool] = None
    write_auto_approve: Optional[bool] = None


# ============================================
# Endpoints
# ============================================

@router.get("")
async def get_client_settings(request: Request):
    """
    List all client approval settings.

    Returns:
        200: {"status": "success", "clients": [{...}, ...]}
        400: Missing client_id header
        403: IP not allowed or client_id binding failed
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id

    # Extract & validate caller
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
    clients = svc.get_all_client_settings()

    # Filter by visible_client_ids (consistent with pending endpoint visibility)
    visible_ids = request.app.state.config.get('http', {}).get('ops', {}).get('visible_client_ids', [])
    if visible_ids:
        clients = [c for c in clients if c['client_id'] in visible_ids]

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


@router.put("/{target_client_id}")
async def update_client_settings(
    target_client_id: str,
    req: UpdateClientSettingsRequest,
    request: Request
):
    """
    Update approval settings for a specific client.

    Changes apply to new operations only (INV-4).

    Returns:
        200: {"status": "success", "client_id": "...", ...}
        400: Missing client_id header
        403: IP not allowed or client_id binding failed
        404: Target client not found in client_settings
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id

    # Extract & validate caller
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_update_client_settings",
            path=f"/ops/clients/{target_client_id}",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp

    svc = request.app.state.access_service
    updated = svc.update_client_settings(
        client_id=target_client_id,
        read_auto_approve=req.read_auto_approve,
        write_auto_approve=req.write_auto_approve,
        updated_by=client_id
    )

    if not updated:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_update_client_settings",
            path=f"/ops/clients/{target_client_id}",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            status_code=404,
            content={
                "status": "error",
                "error": f"Client '{target_client_id}' not found in client_settings"
            }
        )

    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_update_client_settings",
        path=f"/ops/clients/{target_client_id}",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=target_client_id,
        read_auto_approve=req.read_auto_approve,
        write_auto_approve=req.write_auto_approve
    )

    return JSONResponse({
        "status": "success",
        "client_id": target_client_id,
        "updated": {
            "read_auto_approve": req.read_auto_approve,
            "write_auto_approve": req.write_auto_approve,
        }
    })
