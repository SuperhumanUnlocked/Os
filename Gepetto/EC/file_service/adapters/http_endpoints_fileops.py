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
# Maturity: "3 - Stable"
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
    routed_read_to_http,
)
from .http_deps import get_access_service, get_operation_router
from ..file_ops import PathValidationError, EditOperation, EditValidationError
from Gepetto.M2.flow.operation_params import (
    ListParams,
    ReadFileParams,
    ReadPreviewParams,
    ReadTailParams,
    ReadRangeParams,
    SearchContentParams,
    TreeParams,
)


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

class ReadFileRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str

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
    router = Depends(get_operation_router)
):
    """List directory contents."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(client_id, "list", ListParams(path=req.path))
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_edit")
async def fs_edit(
    req: EditRequest,
    request: Request,
    svc = Depends(get_access_service)
):
    """
    Edit file (search-and-replace) — dual-path.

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
    router = Depends(get_operation_router)
):
    """Read first N lines of a file."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(
        client_id, "read_preview", ReadPreviewParams(path=req.path, lines=req.lines)
    )
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_read_tail")
async def fs_read_tail(
    req: ReadRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Read last N lines of a file."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(
        client_id, "read_tail", ReadTailParams(path=req.path, lines=req.lines)
    )
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_read_range")
async def fs_read_range(
    req: ReadRangeRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Read specific line range from a file."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(
        client_id, "read_range", ReadRangeParams(path=req.path, start=req.start, end=req.end)
    )
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_read")
async def fs_read(
    req: ReadFileRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Read entire file (all lines, byte-capped). BL-070 AP-C0/AP-A."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(client_id, "read", ReadFileParams(path=req.path))
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_tree")
async def access_tree(
    req: TreeRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Recursive directory tree with depth limit."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(
        client_id,
        "tree",
        TreeParams(
            path=req.path,
            max_depth=req.max_depth,
            exclude_patterns=tuple(req.exclude_patterns),
        ),
    )
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_search_content")
async def access_search_content(
    req: SearchContentRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Search for text within files (grep-like)."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(
        client_id,
        "search_content",
        SearchContentParams(
            path=req.path,
            query=req.query,
            file_pattern=req.file_pattern,
            max_results=req.max_results,
            context_lines=req.context_lines,
        ),
    )
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_read_multi")
async def access_read_multi(
    req: ReadMultiRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Read first N lines of multiple files. Per-file routing via route_read.

    read_multi is deferred in the router (no batch route), so the adapter
    aggregates: one route_read("read_preview", ...) per path, mapped into
    the per-file result shape. The router's per-call client-limits lookup
    is the documented BL-070 cost (vs the old single hoisted fetch);
    negligible for the capped paths list — batch-read is BL-071.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    results = []
    for p in req.paths:
        routed = router.route_read(
            client_id, "read_preview", ReadPreviewParams(path=p, lines=req.lines)
        )
        if routed.outcome == "success":
            d = routed.data or {}
            results.append({
                "path": p,
                "status": "success",
                "content": d.get("content"),
                "lines_returned": d.get("lines_returned"),
                "total_lines": d.get("total_lines"),
                "truncated": d.get("truncated"),
            })
        elif routed.outcome == "session_required":
            results.append({"path": p, "status": "session_required", "reason": routed.reason})
        elif routed.outcome == "denied":
            results.append({"path": p, "status": "denied", "reason": routed.reason})
        else:  # error
            results.append({
                "path": p,
                "status": "error",
                "reason": routed.reason,
                "failure_class": routed.failure_class,
            })

    total_success = sum(1 for r in results if r["status"] == "success")

    return {
        "status": "success",
        "results": results,
        "total_requested": len(req.paths),
        "total_success": total_success,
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
    Write file — dual-path.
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
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        if decision.status == "allow":
            # Auto-approved: execute directly
            result = svc.file_ops.write_file(req.path, req.content)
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
    Append to file — dual-path.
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
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        if decision.status == "allow":
            result = svc.file_ops.append_file(req.path, req.content)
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
    Delete file — dual-path.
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
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)

    try:
        if decision.status == "allow":
            # Auto-approved: delete directly via file_ops.
            try:
                result = svc.file_ops.delete_file(req.path)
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
            return JSONResponse(status_code=200, content={
                "status": "success",
                "path": result["path"],
                "bytes_deleted": result["bytes_deleted"],
                **diagnostics_dict(decision),
            })
        else:
            # Pending: validate target without deleting, then hand off to Hub.
            try:
                target_path = svc.file_ops.validate_and_resolve_path(req.path)
            except PathValidationError as e:
                return JSONResponse(status_code=403, content={
                    "status": "denied",
                    "reason": str(e)
                })
            if not target_path.exists():
                return JSONResponse(status_code=404, content={
                    "status": "error",
                    "message": f"File not found: {req.path}"
                })
            if target_path.is_dir():
                return JSONResponse(status_code=400, content={
                    "status": "error",
                    "message": f"Cannot delete directory: {req.path}"
                })
            file_size = target_path.stat().st_size
            request_id = svc.confirmation_hub.create_request(
                client_id=client_id,
                action="delete",
                path=req.path,
                content=None
            )
            return JSONResponse(status_code=202, content={
                "status": "pending_confirmation",
                "request_id": request_id,
                "path": req.path,
                "size": file_size,
                "message": "Delete requires confirmation.",
                **diagnostics_dict(decision),
            })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })
