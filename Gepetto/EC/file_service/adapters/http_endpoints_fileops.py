# ---
# Header_Standard: "V1.4"
# Title: "HTTP FileOps Endpoints"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpEndpointsFileOps"
# FilePath: "Gepetto/EC/file_service/adapters/http_endpoints_fileops.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   FileOps HTTP endpoints (/access_*) for Access Service.
#   Read operations (access_list, access_read_preview, access_read_tail, access_read_range)
#   and write operations (access_write, access_append - always pending).
# Version: "1.0.0"
# DocID: "e5f6a789012345678901abcdef123456"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""
FileOps HTTP Endpoints Router

Handles all /access_* endpoints:
- Read operations: access_list, access_read_preview, access_read_tail, access_read_range
- Write operations: access_write, access_append (ALWAYS pending confirmation)

Extracted from http_adapter.py as part of modularization effort.
All endpoints use Depends for dependency injection.
"""

from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse
from typing import Optional
from pydantic import BaseModel, Field

# Local adapter imports
from .http_common import (
    extract_client_id,
    validate_client_id_for_ip,
    decision_to_http
)
from .http_deps import get_access_service
from ..file_ops import PathValidationError


# ============================================
# Router Setup
# ============================================

router = APIRouter()


# ============================================
# Pydantic Models
# ============================================

class ListRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str

class ReadRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str
    lines: int = 80

class ReadRangeRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str
    start: int
    end: int

class WriteRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str
    content: str


class TreeRequest(BaseModel):
    client_id: Optional[str] = None
    path: str = "."
    max_depth: int = Field(default=3, ge=0, le=10)
    exclude_patterns: list[str] = ["__pycache__", ".git", "node_modules", "venv"]


class SearchContentRequest(BaseModel):
    client_id: Optional[str] = None
    query: str = Field(..., min_length=1)
    path: str = "."
    file_pattern: str = "*"
    max_results: int = Field(default=20, ge=1, le=100)
    context_lines: int = Field(default=2, ge=0, le=10)


class ReadMultiRequest(BaseModel):
    client_id: Optional[str] = None
    paths: list[str] = Field(..., min_length=1, max_length=50)
    lines: int = Field(default=80, ge=1, le=500)


# ============================================
# Read Endpoints
# ============================================

@router.post("/access_list")
async def fs_list(
    req: ListRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """List directory contents."""
    # Extract client_id (header primary, body fallback)
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id is allowed for this IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "list", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    # Get client limits
    limits = svc.get_client_limits(client_id)
    
    # Execute list
    try:
        result = svc.file_ops.list_directory(req.path, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="list",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", "path": req.path, **result}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "error": "PathValidationError",
            "message": str(e)
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@router.post("/access_read_preview")
async def fs_read_preview(
    req: ReadRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """Read first N lines of a file."""
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read_preview", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    # Get client limits
    limits = svc.get_client_limits(client_id)
    
    # Execute read
    try:
        result = svc.file_ops.read_preview(req.path, req.lines, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="read_preview",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            lines_returned=result.lines_returned
        )
        return {"status": "success", **result.to_dict()}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "error": "PathValidationError",
            "message": str(e)
        })
    except FileNotFoundError:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "error": "FileNotFoundError",
            "message": f"File not found: {req.path}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@router.post("/access_read_tail")
async def fs_read_tail(
    req: ReadRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """Read last N lines of a file."""
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read_tail", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    limits = svc.get_client_limits(client_id)
    
    try:
        result = svc.file_ops.read_tail(req.path, req.lines, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="read_tail",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", **result.to_dict()}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "PathValidationError", "message": str(e)
        })
    except FileNotFoundError:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "FileNotFoundError", "message": f"File not found: {req.path}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })


@router.post("/access_read_range")
async def fs_read_range(
    req: ReadRangeRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """Read specific line range from a file."""
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read_range", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    limits = svc.get_client_limits(client_id)
    
    try:
        result = svc.file_ops.read_range(req.path, req.start, req.end, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="read_range",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", **result.to_dict()}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "PathValidationError", "message": str(e)
        })
    except FileNotFoundError:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "FileNotFoundError", "message": f"File not found: {req.path}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })


# ============================================
# Write Endpoints (ALWAYS PENDING)
# ============================================

@router.post("/access_write")
async def fs_write(
    req: WriteRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """
    Write file - ALWAYS creates pending request.
    Never executes directly, even for local_remote.
    """
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Check access via central gatekeeper (may deny outright for protected zones)
    decision = svc.check_access(client_id, "write", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="write",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    # Create pending request (always, even if policy says "allow")
    try:
        request_id = svc.confirmation_hub.create_request(
            client_id=client_id,
            action="write",
            path=req.path,
            content=req.content
        )
        
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="write",
            path=req.path,
            result="pending",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            request_id=request_id
        )
        
        return JSONResponse(status_code=202, content={
            "status": "pending_confirmation",
            "request_id": request_id,
            "message": f"Write requires confirmation. Use: python access_admin.py approve {request_id}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@router.post("/access_append")
async def fs_append(
    req: WriteRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """
    Append to file - ALWAYS creates pending request.
    Never executes directly, even for local_remote.
    """
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "append", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="append",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        request_id = svc.confirmation_hub.create_request(
            client_id=client_id,
            action="append",
            path=req.path,
            content=req.content
        )
        
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="append",
            path=req.path,
            result="pending",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            request_id=request_id
        )
        
        return JSONResponse(status_code=202, content={
            "status": "pending_confirmation",
            "request_id": request_id,
            "message": f"Append requires confirmation. Use: python access_admin.py approve {request_id}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })
