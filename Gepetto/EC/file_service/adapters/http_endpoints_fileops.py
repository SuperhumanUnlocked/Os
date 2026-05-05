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
    decision_to_http,
    diagnostics_dict,
)
from .http_deps import get_access_service
from ..file_ops import PathValidationError, EditOperation, EditValidationError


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


class EditItem(BaseModel):
    old_text: str
    new_text: str


class EditRequest(BaseModel):
    client_id: Optional[str] = None
    path: str
    edits: list[EditItem]
    dry_run: bool = False


class DeleteRequest(BaseModel):
    client_id: Optional[str] = None
    path: str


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
        return {"status": "success", "path": req.path, **result, **diagnostics_dict(decision)}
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


@router.post("/access_edit")
async def fs_edit(
    req: EditRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """
    Edit file (search-and-replace) — dual-path (WP 3.3b AP-3a).

    dry_run=True  → read governance, returns preview/diff (always 200).
    dry_run=False → write governance:
      Auto-approved → validate + write to disk → 200.
      Pending → validate + ConfirmationHub with content_after → 202.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    # Convert Pydantic EditItems to file_ops EditOperations
    operations = [EditOperation(e.old_text, e.new_text) for e in req.edits]

    # --- Dry-run path: read governance only ---
    if req.dry_run:
        decision = svc.check_access(client_id, "read_preview", req.path)
        if decision.status != "allow":
            status_code, response = decision_to_http(decision)
            return JSONResponse(status_code=status_code, content=response)

        try:
            result = svc.file_ops.edit_file(req.path, operations)
        except EditValidationError as e:
            return JSONResponse(status_code=422, content={
                "status": "error",
                "error": "edit_validation_failed",
                "message": str(e),
                "details": e.details,
            })
        except (PathValidationError, FileNotFoundError, ValueError) as e:
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": str(e)
            })

        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="edit",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            dry_run=True,
            edits_applied=result["edits_applied"]
        )
        return JSONResponse(status_code=200, content={
            "status": "success",
            "dry_run": True,
            "path": result["path"],
            "diff": result["diff"],
            "edits_applied": result["edits_applied"],
            **diagnostics_dict(decision),
        })

    # --- Write path: edit governance ---
    decision = svc.check_access(client_id, "edit", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="edit",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied",
            confirmation_policy="n/a",
            decision="denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)

    # Validate + compute content_after BEFORE creating pending or writing
    try:
        result = svc.file_ops.edit_file(req.path, operations)
    except EditValidationError as e:
        return JSONResponse(status_code=422, content={
            "status": "error",
            "error": "edit_validation_failed",
            "message": str(e),
            "details": e.details,
        })
    except (PathValidationError, FileNotFoundError, ValueError) as e:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "message": str(e)
        })

    try:
        if decision.status == "allow":
            # Auto-approved: write content_after directly to disk
            svc.file_ops.write_file(req.path, result["content_after"])
            svc.audit_logger.log_with_context(
                client_id=client_id,
                action="edit",
                path=req.path,
                result="success",
                client_ip=request.state.client_ip,
                correlation_id=request.state.request_id,
                confirmation_policy="auto",
                decision="auto_approved",
                edits_applied=result["edits_applied"]
            )
            return JSONResponse(status_code=200, content={
                "status": "success",
                "path": result["path"],
                "diff": result["diff"],
                "edits_applied": result["edits_applied"],
                **diagnostics_dict(decision),
            })
        else:
            # Pending: ConfirmationHub with content_after as payload
            request_id = svc.confirmation_hub.create_request(
                client_id=client_id,
                action="write",  # WriteExecutor uses "write" = overwrite
                path=req.path,
                content=result["content_after"]
            )
            svc.audit_logger.log_with_context(
                client_id=client_id,
                action="edit",
                path=req.path,
                result="pending",
                client_ip=request.state.client_ip,
                correlation_id=request.state.request_id,
                request_id=request_id,
                confirmation_policy="always",
                decision="pending_confirmation",
                edits_applied=result["edits_applied"]
            )
            return JSONResponse(status_code=202, content={
                "status": "pending_confirmation",
                "request_id": request_id,
                "path": result["path"],
                "diff": result["diff"],
                "edits_applied": result["edits_applied"],
                "message": "Edit requires confirmation.",
                **diagnostics_dict(decision),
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
        return {"status": "success", **result.to_dict(), **diagnostics_dict(decision)}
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
        return {"status": "success", **result.to_dict(), **diagnostics_dict(decision)}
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
        return {"status": "success", **result.to_dict(), **diagnostics_dict(decision)}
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


@router.post("/access_tree")
async def access_tree(
    req: TreeRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """Recursive directory tree with depth limit."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    decision = svc.check_access(client_id, "tree", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        result = svc.file_ops.directory_tree(
            req.path,
            max_depth=req.max_depth,
            exclude_patterns=req.exclude_patterns
        )
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="tree",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            entry_count=result["entry_count"]
        )
        return {"status": "success", **result, **diagnostics_dict(decision)}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "PathValidationError", "message": str(e)
        })
    except (FileNotFoundError, NotADirectoryError) as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })


@router.post("/access_search_content")
async def access_search_content(
    req: SearchContentRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """Search for text within files (grep-like)."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    decision = svc.check_access(client_id, "search_content", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        result = svc.file_ops.search_content(
            query=req.query,
            path=req.path,
            file_pattern=req.file_pattern,
            max_results=req.max_results,
            context_lines=req.context_lines
        )
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="search_content",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            match_count=result["match_count"]
        )
        return {"status": "success", **result, **diagnostics_dict(decision)}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "PathValidationError", "message": str(e)
        })
    except (FileNotFoundError, NotADirectoryError) as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })


@router.post("/access_read_multi")
async def access_read_multi(
    req: ReadMultiRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """Read first N lines of multiple files. Per-file governance check."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    limits = svc.get_client_limits(client_id)
    results = []
    
    for p in req.paths:
        # Governance check PER FILE
        decision = svc.check_access(client_id, "read_preview", p)
        if decision.status != "allow":
            results.append({
                "path": p,
                "status": decision.status,
                "reason": decision.reason
            })
            continue
        
        try:
            result = svc.file_ops.read_preview(p, req.lines, limits)
            results.append({
                "path": p,
                "status": "success",
                "content": result.content,
                "lines_returned": result.lines_returned,
                "total_lines": result.total_lines,
                "truncated": result.truncated
            })
        except PathValidationError as e:
            results.append({"path": p, "status": "denied", "reason": str(e)})
        except FileNotFoundError:
            results.append({
                "path": p, "status": "error",
                "error": "FileNotFoundError",
                "message": f"File not found: {p}"
            })
        except Exception as e:
            results.append({
                "path": p, "status": "error",
                "error": type(e).__name__,
                "message": str(e)
            })
    
    total_success = sum(1 for r in results if r["status"] == "success")
    
    svc.audit_logger.log_with_context(
        client_id=client_id,
        action="read_multi",
        path="(multi)",
        result="success",
        client_ip=request.state.client_ip,
        correlation_id=request.state.request_id,
        paths_requested=len(req.paths),
        paths_success=total_success
    )
    
    return {
        "status": "success",
        "results": results,
        "total_requested": len(req.paths),
        "total_success": total_success
    }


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
    Write file — dual-path (WP 3.3b).
    Auto-approved → execute directly → 200.
    Pending → ConfirmationHub → 202.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    decision = svc.check_access(client_id, "write", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="write",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied",
            confirmation_policy="n/a",
            decision="denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        if decision.status == "allow":
            # Auto-approved: execute directly
            result = svc.file_ops.write_file(req.path, req.content)
            svc.audit_logger.log_with_context(
                client_id=client_id,
                action="write",
                path=req.path,
                result="success",
                client_ip=request.state.client_ip,
                correlation_id=request.state.request_id,
                confirmation_policy="auto",
                decision="auto_approved",
                bytes_written=len(req.content.encode('utf-8'))
            )
            return JSONResponse(status_code=200, content={
                "status": "success",
                "path": req.path,
                "bytes_written": len(req.content.encode('utf-8')),
                **diagnostics_dict(decision),
            })
        else:
            # Pending: ConfirmationHub workflow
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
                request_id=request_id,
                confirmation_policy="always",
                decision="pending_confirmation"
            )
            return JSONResponse(status_code=202, content={
                "status": "pending_confirmation",
                "request_id": request_id,
                "message": f"Write requires confirmation.",
                **diagnostics_dict(decision),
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
    Append to file — dual-path (WP 3.3b).
    Auto-approved → execute directly → 200.
    Pending → ConfirmationHub → 202.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    decision = svc.check_access(client_id, "append", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="append",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied",
            confirmation_policy="n/a",
            decision="denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        if decision.status == "allow":
            result = svc.file_ops.append_file(req.path, req.content)
            svc.audit_logger.log_with_context(
                client_id=client_id,
                action="append",
                path=req.path,
                result="success",
                client_ip=request.state.client_ip,
                correlation_id=request.state.request_id,
                confirmation_policy="auto",
                decision="auto_approved",
                bytes_written=len(req.content.encode('utf-8'))
            )
            return JSONResponse(status_code=200, content={
                "status": "success",
                "path": req.path,
                "bytes_written": len(req.content.encode('utf-8')),
                **diagnostics_dict(decision),
            })
        else:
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
                request_id=request_id,
                confirmation_policy="always",
                decision="pending_confirmation"
            )
            return JSONResponse(status_code=202, content={
                "status": "pending_confirmation",
                "request_id": request_id,
                "message": f"Append requires confirmation.",
                **diagnostics_dict(decision),
            })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@router.post("/access_delete")
async def fs_delete(
    req: DeleteRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """
    Delete file — dual-path (WP 3.3b AP-3b).
    Auto-approved → delete directly → 200.
    Pending → ConfirmationHub → 202.
    Directories not supported.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    decision = svc.check_access(client_id, "delete", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="delete",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied",
            confirmation_policy="n/a",
            decision="denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)

    # Validate file exists and is a file (not directory)
    try:
        delete_info = svc.file_ops.delete_file(req.path)
    except FileNotFoundError as e:
        return JSONResponse(status_code=404, content={
            "status": "error",
            "message": str(e)
        })
    except IsADirectoryError as e:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "message": str(e)
        })
    except PathValidationError as e:
        return JSONResponse(status_code=403, content={
            "status": "denied",
            "reason": str(e)
        })

    try:
        if decision.status == "allow":
            # Auto-approved: delete directly
            abs_path = delete_info["abs_path"]
            file_size = delete_info["size"]
            abs_path.unlink()
            svc.audit_logger.log_with_context(
                client_id=client_id,
                action="delete",
                path=req.path,
                result="success",
                client_ip=request.state.client_ip,
                correlation_id=request.state.request_id,
                confirmation_policy="auto",
                decision="auto_approved",
                bytes_deleted=file_size
            )
            return JSONResponse(status_code=200, content={
                "status": "success",
                "path": delete_info["path"],
                "bytes_deleted": file_size,
                **diagnostics_dict(decision),
            })
        else:
            # Pending: ConfirmationHub workflow
            request_id = svc.confirmation_hub.create_request(
                client_id=client_id,
                action="delete",
                path=req.path,
                content=None
            )
            svc.audit_logger.log_with_context(
                client_id=client_id,
                action="delete",
                path=req.path,
                result="pending",
                client_ip=request.state.client_ip,
                correlation_id=request.state.request_id,
                request_id=request_id,
                confirmation_policy="always",
                decision="pending_confirmation"
            )
            return JSONResponse(status_code=202, content={
                "status": "pending_confirmation",
                "request_id": request_id,
                "path": delete_info["path"],
                "size": delete_info["size"],
                "message": "Delete requires confirmation.",
                **diagnostics_dict(decision),
            })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })
