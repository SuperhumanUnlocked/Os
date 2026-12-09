"""HTTP router for the /access_* FileOps endpoints — reads plus writes.
Writes route through the confirmation path (auto-approve or pending).

Routes (BL-165 AP-5): every manifest tool with an ``http_endpoint`` is
exactly once GENERATED -- a POST route over its pinned request model that
hands the validated body to ``OperationRouter.route_capability`` -- or
EXPLICIT (``EXPLICIT_HANDLERS``), a hand-written route for a tool whose
adapter logic a standard route cannot carry. ``build_router`` assembles both;
the module ``router`` is the production assembly.
"""

from collections.abc import Callable, Mapping
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from os_organism.EC.contracts.capability_manifest import MANIFEST
from os_organism.EC.contracts.domains import fileops as _FILEOPS
from os_organism.EC.contracts.tool_catalog import param_default as _DEF
from os_organism.M2.flow.operation_params import (
    EditDryRunParams,
    EditParams,
    ReadFileParams,
    ReadPreviewParams,
)
from os_organism.M2.flow.routed_results import (
    RoutedCapabilityResult,
    RoutedReadResult,
    batch_preflight_body,
)

from .. import bounds as BOUNDS
from ..file_ops import EditOperation
from .http_common import (
    extract_client_id,
    filter_diagnostics,
    routed_capability_to_http,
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

# The channel name this adapter's OperationRouter is composed for.
HTTP_CHANNEL = "http"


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
    edits: list[EditItem] = Field(min_length=1)  # an empty batch is a bad request (R11)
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


# The request model of each GENERATED route, by tool. Hand-written and pinned
# (the model names and their 422 bodies are wire contract, BL-106 R9): only the
# route around them is generated.
STANDARD_REQUEST_MODELS: dict[str, type[BaseModel]] = {
    "access_list": ListRequest,
    "access_read": ReadFileRequest,
    "access_read_preview": ReadRequest,
    "access_read_tail": ReadRequest,
    "access_read_range": ReadRangeRequest,
    "access_tree": TreeRequest,
    "access_search_content": SearchContentRequest,
    "access_find": FindRequest,
    "access_stat": StatRequest,
    "access_write": WriteRequest,
    "access_append": WriteRequest,
    "access_edit_range": EditRangeRequest,
    "access_move": MoveRequest,
    "access_delete": DeleteRequest,
}

# HTTP tools whose route is written by hand (PL E1/E2): access_edit forks
# dry_run onto another action and builds its own body, access_read_multi
# pre-flights and aggregates a batch. Adapter-local, NOT the catalog's
# `special` flag. access_poll -- explicit on MCP -- has no fileops route: its
# HTTP realization is the two Ops GET bindings the catalog records.
EXPLICIT_HANDLERS: frozenset[str] = frozenset({"access_edit", "access_read_multi"})


# ============================================
# Shared pieces
# ============================================

def _caller(
    request: Request, body_client_id: Optional[str]
) -> tuple[Optional[str], Optional[JSONResponse]]:
    """The one route preamble: the caller's client_id (header-first, body
    fallback) resolved against its IP binding, or the refusal response
    (403 identity denial / 400 missing id)."""
    client_id, error = extract_client_id(request, body_client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return None, JSONResponse(status_code=status_code, content=error)

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(status_code=403, content=error)
    return client_id, None


def _routed_to_http(routed: Any) -> tuple[int, dict]:
    """Render a route_capability answer by its shape."""
    if isinstance(routed, RoutedReadResult):
        return routed_read_to_http(routed)
    if isinstance(routed, RoutedCapabilityResult):
        return routed_capability_to_http(routed)
    return routed_write_to_http(routed)


def _standard_route(tool: str, action: str, model: type[BaseModel]) -> Callable:
    """A GENERATED route: preamble, then the validated body (governance
    field dropped) to ``route_capability``, rendered by the answer's shape."""

    async def endpoint(
        req: model,  # type: ignore[valid-type]
        request: Request,
        router=Depends(get_operation_router),
    ):
        client_id, refusal = _caller(request, req.client_id)
        if refusal is not None:
            return refusal
        routed = router.route_capability(
            client_id, action, req.model_dump(exclude={"client_id"}), HTTP_CHANNEL,
        )
        status_code, body = _routed_to_http(routed)
        return JSONResponse(status_code=status_code, content=body)

    endpoint.__name__ = tool
    endpoint.__qualname__ = tool
    return endpoint


# ============================================
# Explicit routes
# ============================================

async def fs_edit(
    req: EditRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Edit file (search-and-replace) — dual-path via the router.

    dry_run=True  → route_read('edit_dry_run'): read governance, preview only.
    dry_run=False → route_write('edit'): auto-approve 200 / pending 202.
    """
    client_id, refusal = _caller(request, req.client_id)
    if refusal is not None:
        return refusal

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
            # Diagnostics pass the same audit filter as every HTTP body (R18).
            body = {
                "status": "success",
                "dry_run": True,
                **(result.data or {}),
                **filter_diagnostics(result.diagnostics, False),
            }
        return JSONResponse(status_code=status_code, content=body)

    result = router.route_write(
        client_id, "edit", EditParams(path=req.path, edits=operations)
    )
    status_code, body = routed_write_to_http(result)
    return JSONResponse(status_code=status_code, content=body)


async def access_read_multi(
    req: ReadMultiRequest,
    request: Request,
    router = Depends(get_operation_router)
):
    """Read first N lines (or whole files) of multiple paths through the
    router's batch route: one gate precheck for the batch, per-path
    containment and execution; the adapter shapes each entry.
    """
    client_id, refusal = _caller(request, req.client_id)
    if refusal is not None:
        return refusal

    if req.full:
        # Whole-file mode: fail-fast batch ceiling pre-flight before reading
        # any byte. The pre-flight only ever rejects on the batch ceiling.
        pre = router.preflight_whole_read_multi(client_id, req.paths)
        rejection = batch_preflight_body(pre)
        if rejection is not None:
            return JSONResponse(status_code=413, content=rejection)
        action, params_fn = "read", lambda p: ReadFileParams(path=p)
    else:
        action, params_fn = "read_preview", lambda p: ReadPreviewParams(
            path=p, lines=req.lines
        )

    routed_list = router.route_read_multi(
        client_id, action, [params_fn(p) for p in req.paths]
    )
    results = [
        routed_read_multi_entry_to_http(routed, p)
        for p, routed in zip(req.paths, routed_list, strict=False)
    ]

    total_success = sum(1 for r in results if r["status"] == "success")

    return {
        "status": "success",
        "results": results,
        "total_requested": len(req.paths),
        "total_success": total_success,
    }


_EXPLICIT_ROUTES: dict[str, Callable] = {
    "access_edit": fs_edit,
    "access_read_multi": access_read_multi,
}


# ============================================
# Router assembly
# ============================================

def build_router(
    manifest: Optional[Mapping[str, Any]] = None,
    models: Optional[Mapping[str, type[BaseModel]]] = None,
) -> APIRouter:
    """The fileops APIRouter for ``manifest`` (default: production): one POST
    route per tool with an ``http_endpoint``, in catalog order -- explicit
    for EXPLICIT_HANDLERS, generated otherwise. ``models`` (default:
    STANDARD_REQUEST_MODELS) names each generated route's request model.

    Each tool is exactly once explicit or generated; an EXPLICIT_HANDLERS id
    that is not an HTTP tool of the manifest fails, as does a generated tool
    without exactly one action or without a request model.
    """
    manifest = MANIFEST if manifest is None else manifest
    models = STANDARD_REQUEST_MODELS if models is None else models
    tools = [name for name, cap in manifest.items() if cap.http_endpoint is not None]
    unknown = sorted(EXPLICIT_HANDLERS - set(tools))
    if unknown:
        raise ValueError(f"EXPLICIT_HANDLERS names no HTTP tool: {unknown}")

    built = APIRouter()
    for name in tools:
        cap = manifest[name]
        if name in EXPLICIT_HANDLERS:
            endpoint = _EXPLICIT_ROUTES[name]
        else:
            if len(cap.actions) != 1:
                raise ValueError(
                    f"{name}: a generated route realizes exactly one action, got {cap.actions!r}"
                )
            if name not in models:
                raise ValueError(f"{name}: no request model for the generated route")
            endpoint = _standard_route(name, cap.actions[0], models[name])
        built.add_api_route(cap.http_endpoint, endpoint, methods=[cap.http_method])
    return built


router = build_router()
