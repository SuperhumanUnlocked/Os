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
#   and write operations (access_write, access_append - auto-approve or pending).
# Version: "1.0.0"
# DocID: "e5f6a789012345678901abcdef123456"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi"
# ---

"""HTTP router for the /access_* FileOps endpoints — reads plus writes.
Writes route through the confirmation path (auto-approve or pending).
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from Gepetto.EC.contracts.domains import fileops as _FILEOPS
from Gepetto.EC.contracts.tool_catalog import param_default as _DEF
from Gepetto.M2.flow.operation_params import (
    DeleteParams,
    EditDryRunParams,
    EditParams,
    EditRangeParams,
    FindParams,
    ListParams,
    MoveParams,
    ReadFileParams,
    ReadPreviewParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    StatParams,
    TreeParams,
    WriteContentParams,
)
from Gepetto.M2.flow.routed_results import batch_preflight_body

from .. import bounds as BOUNDS
from ..file_ops import EditOperation
from .http_common import (
    extract_client_id,
    routed_read_multi_entry_to_http,
    routed_read_to_http,
    routed_write_to_http,
    validate_client_id_for_ip,
)
from .http_deps import get_operation_router

# Canonical declarations consumed by the request models (BL-122 AP-5, C=P=R).
# `_DEF(tool, param)` returns the catalog's declared default object itself, so
# an HTTP default can never drift from the value the catalog declares and the
# projections emit. Bounds already resolve through BOUNDS, which re-exports
# the same contract declarations (AP-2).
FIND_TYPE_VALUES = _FILEOPS.FIND_TYPE.values
_QUERY_MIN_LEN = _FILEOPS.constraint("QUERY_LEN").minimum
_BASE_SHA256_LEN = _FILEOPS.constraint("BASE_SHA256_LEN").as_range

# ============================================
# Router Setup
# ============================================

router = APIRouter()


# ============================================
# Pydantic Models
# ============================================

class ListRequest(BaseModel):
    client_id: Optional[str] = None
    path: str

class ReadRequest(BaseModel):
    client_id: Optional[str] = None
    path: str
    # ReadRequest backs BOTH /access_read_preview and /access_read_tail; the
    # catalog declares the same default for each, asserted in the tests.
    lines: int = Field(
        default=_DEF("access_read_preview", "lines"),
        ge=BOUNDS.LINES[0],
        le=BOUNDS.LINES[1],
    )

class ReadRangeRequest(BaseModel):
    client_id: Optional[str] = None
    path: str
    start: int
    end: int

class ReadFileRequest(BaseModel):
    client_id: Optional[str] = None
    path: str

class StatRequest(BaseModel):
    client_id: Optional[str] = None
    path: str

class FindRequest(BaseModel):
    client_id: Optional[str] = None
    path: str = _DEF("access_find", "path")
    pattern: str = _DEF("access_find", "pattern")
    # Literal built from the canonical value set, not a re-typed tuple, so the
    # HTTP validator and the declared enum cannot diverge.
    type: Literal[FIND_TYPE_VALUES] = _DEF("access_find", "type")
    max_results: int = Field(
        default=_DEF("access_find", "max_results"),
        ge=BOUNDS.MAX_RESULTS[0],
        le=BOUNDS.MAX_RESULTS[1],
    )

class WriteRequest(BaseModel):
    client_id: Optional[str] = None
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


class EditRangeRequest(BaseModel):
    client_id: Optional[str] = None
    path: str
    start: int
    end: int
    replacement: str
    # Length is the catalog-declared constraint, resolved from the same
    # InputConstraint the MCP schema emits -- not a re-typed 64. The alphabet
    # half ([0-9a-f]) is enforced by file_ops and answered as stale_base, so a
    # wrong-shaped base and a stale base give the caller ONE thing to fix.
    base_sha256: str = Field(
        min_length=_BASE_SHA256_LEN[0],
        max_length=_BASE_SHA256_LEN[1],
    )
    dry_run: bool = False


class MoveRequest(BaseModel):
    """Two paths, one operation (BL-084 AP-3).

    No `path` field, deliberately: a Move has no single target, and a model
    carrying one would let a caller send a request the Router cannot route.
    Defaults come from the catalog declaration, not re-typed here.
    """
    client_id: Optional[str] = None
    source_path: str
    destination_path: str
    overwrite: bool = _DEF("access_move", "overwrite")
    dry_run: bool = _DEF("access_move", "dry_run")


class DeleteRequest(BaseModel):
    client_id: Optional[str] = None
    path: str


class TreeRequest(BaseModel):
    client_id: Optional[str] = None
    path: str = _DEF("access_tree", "path")
    max_depth: int = Field(
        default=_DEF("access_tree", "max_depth"),
        ge=BOUNDS.MAX_DEPTH[0],
        le=BOUNDS.MAX_DEPTH[1],
    )
    # MCP-only param on the catalog side; the HTTP model has always carried it,
    # so it is sourced from the same declaration rather than re-typed.
    exclude_patterns: list[str] = _DEF("access_tree", "exclude_patterns")


class SearchContentRequest(BaseModel):
    client_id: Optional[str] = None
    query: str = Field(..., min_length=_QUERY_MIN_LEN)
    path: str = _DEF("access_search_content", "path")
    file_pattern: str = _DEF("access_search_content", "file_pattern")
    max_results: int = Field(
        default=_DEF("access_search_content", "max_results"),
        ge=BOUNDS.MAX_RESULTS[0],
        le=BOUNDS.MAX_RESULTS[1],
    )
    context_lines: int = Field(
        default=_DEF("access_search_content", "context_lines"),
        ge=BOUNDS.CONTEXT_LINES[0],
        le=BOUNDS.CONTEXT_LINES[1],
    )


class ReadMultiRequest(BaseModel):
    client_id: Optional[str] = None
    paths: list[str] = Field(
        ..., min_length=BOUNDS.PATHS_LEN[0], max_length=BOUNDS.PATHS_LEN[1]
    )
    lines: int = Field(
        default=_DEF("access_read_multi", "lines"),
        ge=BOUNDS.LINES[0],
        le=BOUNDS.LINES[1],
    )
    full: bool = _DEF("access_read_multi", "full")  # whole-file mode; ignores `lines`


# ============================================
# Read Endpoints
# ============================================

@router.post("/access_list")
async def fs_list(
    req: ListRequest,
    request: Request,
    router = Depends(get_operation_router)
):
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
    router = Depends(get_operation_router)
):
    """Edit file (search-and-replace) — dual-path via the router.

    dry_run=True  → route_read('edit_dry_run'): read governance, preview only.
    dry_run=False → route_write('edit'): auto-approve 200 / pending 202.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    operations = tuple(EditOperation(e.old_text, e.new_text) for e in req.edits)

    if req.dry_run:
        result = router.route_read(
            client_id, "edit_dry_run", EditDryRunParams(path=req.path, edits=operations)
        )
        status_code, body = routed_read_to_http(result)
        if result.outcome == "success":
            # Flag the dry run and let the shaped result through as it is.
            #
            # This used to hand-pick three fields, which is why HTTP and MCP
            # disagreed about what an edit answer contains: two shapes, two
            # places to forget a field. Since BL-084 AP-2 the Router shapes
            # ONE result for every disposition -- content_after is already
            # absent at the seam, so there is nothing for this body to hold
            # back, and re-listing the fields here would only recreate the
            # drift. `dry_run` goes first so a shaped key can never shadow it.
            body = {
                "status": "success",
                "dry_run": True,
                **(result.data or {}),
                **(result.diagnostics or {}),
            }
        return JSONResponse(status_code=status_code, content=body)

    result = router.route_write(
        client_id, "edit", EditParams(path=req.path, edits=operations)
    )
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_edit_range")
async def fs_edit_range(
    req: EditRangeRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Replace an inclusive 1-based line range — stale-safe (BL-084 AP-1).

    Single path, unlike /access_edit: dry_run does NOT fork to a read action,
    because a range preview must validate base_sha256 against the live file.
    The router returns before mutating, so the same governed call answers both.

    Body shaping is the shared renderer's, with no local rebuild: on success it
    already carries diff + source_sha256 (and dry_run when previewing), and on
    a typed refusal it carries failure_class plus the reason's own functional
    fields -- invalid_range's `line_count` arrives as a top-level key, exactly
    as it does on MCP, because both flow through filter_diagnostics.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_write(
        client_id,
        "edit_range",
        EditRangeParams(
            path=req.path,
            start=req.start,
            end=req.end,
            replacement=req.replacement,
            base_sha256=req.base_sha256,
            dry_run=req.dry_run,
        ),
    )
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_move")
async def fs_move(
    req: MoveRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Move or rename a file — one governed operation over two endpoints.

    Parity with /access_edit_range, and for the same reasons: a single path
    through the Router (dry_run does NOT fork to a read action, because a Move
    preview has to answer against both live endpoints), and no local body
    rebuild. The shared renderer carries the canonical success shape
    {source, destination, replaced, case_only} and, on a typed refusal, the
    reason's own failure_class plus its functional fields -- `endpoint` arrives
    as a top-level key exactly as it does on MCP, because both flow through
    filter_diagnostics.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_write(
        client_id,
        "move",
        MoveParams(
            source_path=req.source_path,
            destination_path=req.destination_path,
            overwrite=req.overwrite,
            dry_run=req.dry_run,
        ),
    )
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_read_preview")
async def fs_read_preview(
    req: ReadRequest,
    request: Request,
    router = Depends(get_operation_router)
):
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
    """Read entire file (all lines, byte-capped)."""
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


@router.post("/access_stat")
async def fs_stat(
    req: StatRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(client_id, "stat", StatParams(path=req.path))
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_find")
async def fs_find(
    req: FindRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_read(
        client_id,
        "find",
        FindParams(
            path=req.path,
            pattern=req.pattern,
            type=req.type,
            max_results=req.max_results,
        ),
    )
    status_code, body = routed_read_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_tree")
async def access_tree(
    req: TreeRequest,
    request: Request,
    router = Depends(get_operation_router)
):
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
    """Read first N lines of multiple files — per-file routing via route_read.

    The router has no batch route, so the adapter aggregates one
    route_read("read_preview") per path into the per-file result shape.
    Cost: a per-call client-limits lookup, negligible for the capped paths
    list; a batch route is deferred.
    """
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    if req.full:
        # Whole-file mode: fail-fast batch ceiling pre-flight before reading any byte.
        pre = router.preflight_whole_read_multi(client_id, req.paths)
        rejection = batch_preflight_body(pre)
        if rejection is not None:
            # denied (gate) -> 403; batch ceiling -> 413 (payload too large).
            code = 403 if rejection["status"] == "denied" else 413
            return JSONResponse(status_code=code, content=rejection)
        action, params_fn = "read", lambda p: ReadFileParams(path=p)
    else:
        action, params_fn = "read_preview", lambda p: ReadPreviewParams(
            path=p, lines=req.lines
        )

    results = []
    for p in req.paths:
        routed = router.route_read(client_id, action, params_fn(p))
        results.append(routed_read_multi_entry_to_http(routed, p))

    total_success = sum(1 for r in results if r["status"] == "success")

    return {
        "status": "success",
        "results": results,
        "total_requested": len(req.paths),
        "total_success": total_success,
    }


# ============================================
# Write Endpoints
# ============================================

@router.post("/access_write")
async def fs_write(
    req: WriteRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Write file (overwrite) — auto-approve 200 / pending 202 via route_write."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_write(
        client_id, "write", WriteContentParams(path=req.path, content=req.content)
    )
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_append")
async def fs_append(
    req: WriteRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Append to file — auto-approve 200 / pending 202 via route_write."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_write(
        client_id, "append", WriteContentParams(path=req.path, content=req.content)
    )
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


@router.post("/access_delete")
async def fs_delete(
    req: DeleteRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Delete file — auto-approve 200 / pending 202 via route_write. Directories not supported."""
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)

    result = router.route_write(client_id, "delete", DeleteParams(path=req.path))
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)
