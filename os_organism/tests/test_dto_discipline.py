from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


ALLOWED_DTO_PREFIXES = (
    "os_organism.EC.file_service.dtos.ui",
    "os_organism.EC.router.dtos.ui",
    "os_organism.M2.dtos.ui",
)


# =============================================================================
# Allowlist — 30 Class-A endpoints
# =============================================================================
#
# Keys are namespaced "{service}.{module} {METHOD} {path}" to keep them
# unique across services that share internal paths (e.g. /api/profiles
# exists in both EC.router and M2.service).
#
# `path` is a documentation field. The hook does not currently validate
# the effective HTTP path against the decorator+APIRouter prefix; that
# would require modelling app.include_router mounts in service.py and
# is out of scope.

UI_STABLE_ENDPOINTS = {
    # =========================================================
    # S1 — EC/file_service ops endpoints
    # =========================================================
    "EC.file_service GET /ops/clients": {
        "method": "GET",
        "path": "/ops/clients",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
        "function": "get_client_settings",
        "expected": "GovernanceClientListResponse",
    },
    "EC.file_service PUT /ops/clients/{slot_id}/grants": {
        "method": "PUT",
        "path": "/ops/clients/{slot_id}/grants",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
        "function": "set_client_grant",
        "expected": "GovernanceGrantUpdateResponse",
    },
    "EC.file_service DELETE /ops/clients/{slot_id}/grants/{cluster}/{kind}": {
        "method": "DELETE",
        "path": "/ops/clients/{slot_id}/grants/{cluster}/{kind}",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
        "function": "revoke_client_grant",
        "expected": "GovernanceGrantRevokeResponse",
    },
    "EC.file_service PUT /ops/clients/{slot_id}/workspace_root": {
        "method": "PUT",
        "path": "/ops/clients/{slot_id}/workspace_root",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
        "function": "update_workspace_root",
        "expected": "WorkspaceRootChangeResponse",
    },
    "EC.file_service POST /ops/clients/{slot_id}/workspace_root/preview": {
        "method": "POST",
        "path": "/ops/clients/{slot_id}/workspace_root/preview",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
        "function": "preview_workspace_root",
        "expected": "WorkspaceRootChangePreviewResponse",
    },
    "EC.file_service GET /ops/pending": {
        "method": "GET",
        "path": "/ops/pending",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_pending.py",
        "function": "get_pending_list",
        "expected": "PendingListResponse",
    },
    "EC.file_service GET /ops/pending/{request_id}": {
        "method": "GET",
        "path": "/ops/pending/{request_id}",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_pending.py",
        "function": "get_pending_detail",
        "expected": "PendingDetailResponse",
    },
    "EC.file_service POST /ops/pending/{request_id}/approve": {
        "method": "POST",
        "path": "/ops/pending/{request_id}/approve",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_pending.py",
        "function": "approve_request",
        "expected": "PendingOperationResultDTO",
    },
    "EC.file_service POST /ops/pending/{request_id}/reject": {
        "method": "POST",
        "path": "/ops/pending/{request_id}/reject",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_pending.py",
        "function": "reject_request",
        "expected": "PendingOperationResultDTO",
    },
    "EC.file_service GET /ops/sessions/list": {
        "method": "GET",
        "path": "/ops/sessions/list",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_sessions.py",
        "function": "get_sessions_list",
        "expected": "SessionsListResponse",
    },
    "EC.file_service POST /ops/sessions/revoke": {
        "method": "POST",
        "path": "/ops/sessions/revoke",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_sessions.py",
        "function": "revoke_session",
        "expected": "SessionRevokeResponse",
    },
    "EC.file_service GET /ops/sessions/requests": {
        "method": "GET",
        "path": "/ops/sessions/requests",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_sessions.py",
        "function": "list_session_requests",
        "expected": "SessionRequestsListResponse",
    },
    "EC.file_service POST /ops/sessions/requests/approve": {
        "method": "POST",
        "path": "/ops/sessions/requests/approve",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_sessions.py",
        "function": "approve_session_request",
        "expected": "SessionRequestApproveResponse",
    },
    "EC.file_service POST /ops/sessions/requests/deny": {
        "method": "POST",
        "path": "/ops/sessions/requests/deny",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_sessions.py",
        "function": "deny_session_request",
        "expected": "SessionRequestDenyResponse",
    },
    # BL-192 AP-6b: the governed Observer actions (observer_control).
    "EC.file_service POST /ops/observer/request-scan": {
        "method": "POST",
        "path": "/ops/observer/request-scan",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_observer.py",
        "function": "request_scan",
        "expected": "ObserverActionResponse",
    },
    "EC.file_service POST /ops/observer/configure-schedule": {
        "method": "POST",
        "path": "/ops/observer/configure-schedule",
        "file": "os_organism/EC/file_service/adapters/http_endpoints_ops_observer.py",
        "function": "configure_schedule",
        "expected": "ObserverActionResponse",
    },

    # =========================================================
    # S2 — EC/router endpoints
    # =========================================================
    "EC.router GET /api/clients/{slot_id}/status": {
        "method": "GET",
        "path": "/api/clients/{slot_id}/status",
        "file": "os_organism/EC/router/api/clients.py",
        "function": "get_client_runtime_status",
        "expected": "ClientRuntimeStatusDTO",
    },
    "EC.router GET /api/heavy/profiles": {
        "method": "GET",
        "path": "/api/heavy/profiles",
        "file": "os_organism/EC/router/api/heavy.py",
        "function": "get_profiles",
        "expected": "HeavyProfilesResponse",
    },
    "EC.router GET /api/heavy/status": {
        "method": "GET",
        "path": "/api/heavy/status",
        "file": "os_organism/EC/router/api/heavy.py",
        "function": "get_status",
        "expected": "RuntimeStatusUiDTO",
    },
    "EC.router POST /api/heavy/load": {
        "method": "POST",
        "path": "/api/heavy/load",
        "file": "os_organism/EC/router/api/heavy.py",
        "function": "load_profile",
        "expected": "HeavyLoadResponse",
    },
    "EC.router POST /api/heavy/stop": {
        "method": "POST",
        "path": "/api/heavy/stop",
        "file": "os_organism/EC/router/api/heavy.py",
        "function": "stop_profile",
        "expected": "HeavyStopResponse",
    },
    # BL-143 AP-3. Absent from this map while `HeavyRefreshResponse` was
    # defined beside its endpoint: the oracle requires an allowed `dtos.ui`
    # module, so listing it then would have failed. The DTO moved to
    # `dtos/ui/runtime.py` with the control axis it publishes, and the
    # endpoint became checkable.
    "EC.router POST /api/heavy/refresh": {
        "method": "POST",
        "path": "/api/heavy/refresh",
        "file": "os_organism/EC/router/api/heavy.py",
        "function": "refresh_runtime_state",
        "expected": "HeavyRefreshResponse",
    },
    "EC.router GET /api/ollama/models": {
        "method": "GET",
        "path": "/api/ollama/models",
        "file": "os_organism/EC/router/api/ollama.py",
        "function": "get_models",
        "expected": "OllamaModelsResponse",
    },
    "EC.router POST /api/ollama/start": {
        "method": "POST",
        "path": "/api/ollama/start",
        "file": "os_organism/EC/router/api/ollama.py",
        "function": "start_ollama",
        "expected": "OllamaDaemonStartResponse",
    },
    "EC.router POST /api/ollama/stop": {
        "method": "POST",
        "path": "/api/ollama/stop",
        "file": "os_organism/EC/router/api/ollama.py",
        "function": "stop_ollama",
        "expected": "OllamaDaemonStopResponse",
    },
    "EC.router GET /api/ollama/status": {
        "method": "GET",
        "path": "/api/ollama/status",
        "file": "os_organism/EC/router/api/ollama.py",
        "function": "ollama_status",
        "expected": "OllamaDaemonStatusResponse",
    },
    "EC.router GET /api/profiles": {
        "method": "GET",
        "path": "/api/profiles",
        "file": "os_organism/EC/router/api/profiles.py",
        "function": "get_profiles",
        "expected": "RuntimeProfileDTO",
    },
    "EC.router GET /api/models": {
        "method": "GET",
        "path": "/api/models",
        "file": "os_organism/EC/router/api/routes.py",
        "function": "get_models",
        "expected": "ModelsResponse",
    },

    # =========================================================
    # M² — os_organism/M2 endpoints
    # =========================================================
    "M2.service GET /api/profiles": {
        "method": "GET",
        "path": "/api/profiles",
        "file": "os_organism/M2/service.py",
        "function": "get_profiles",
        "expected": "UnifiedProfileDTO",
    },
    "M2.service GET /api/worker/models": {
        "method": "GET",
        "path": "/api/worker/models",
        "file": "os_organism/M2/service.py",
        "function": "worker_models_endpoint",
        "expected": "WorkerModelDTO",
    },
}


# 26 → 27 at BL-143 AP-3 WO-9a: POST /api/heavy/refresh joined the map once
# `HeavyRefreshResponse` moved into `dtos/ui/runtime.py`.
# 27 → 28 at BL-165 AP-3 WO-3-E1: the flag PUT /ops/clients/{slot_id} became
# PUT /ops/clients/{slot_id}/grants, and DELETE .../grants/{cluster}/{kind}
# (grant revoke) joined.
# 28 → 30 at BL-192 AP-6b WO-6b-C2: POST /ops/observer/request-scan and
# /ops/observer/configure-schedule (ObserverActionResponse) joined.
EXPECTED_CLASS_A_ENDPOINT_COUNT = 30


# =============================================================================
# Helpers — pure AST, no module imports, no side effects
# =============================================================================


_HTTP_METHODS = frozenset({"get", "post", "put", "delete", "patch"})


def _file_to_module(rel_path: str) -> str:
    """`os_organism/EC/router/api/heavy.py` -> `os_organism.EC.router.api.heavy`."""
    p = Path(rel_path)
    parts = list(p.with_suffix("").parts)
    return ".".join(parts)


def _resolve_relative_import(file_module: str, level: int, target: Optional[str]) -> str:
    """Resolve a relative import target against the importing file's module path.

    `level` is the number of leading dots; `target` is the text after the dots
    (may be None for `from . import x`).

    Relative imports are resolved against the *package* containing the file,
    not the file itself. For `os_organism.EC.router.api.heavy`, level=2 means
    going two levels up from the package `os_organism.EC.router.api`, i.e. to
    `os_organism.EC.router`.
    """
    parts = file_module.split(".")
    # drop the filename component to get the package
    package_parts = parts[:-1]
    # go `level - 1` more steps up (level=1 means "current package")
    if level - 1 > 0:
        package_parts = package_parts[: -(level - 1)]
    base = ".".join(package_parts)
    if target:
        return f"{base}.{target}" if base else target
    return base


def _build_import_map(tree: ast.Module, file_module: str) -> dict:
    """Build {local_name: resolved_module} for every import in the file.

    For `from X.Y import Z`, the entry is `Z -> X.Y`.
    For `from X.Y import Z as W`, the entry is `W -> X.Y` with original name `Z`
    tracked separately.
    """
    result: dict = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                resolved = _resolve_relative_import(file_module, node.level, node.module)
            else:
                resolved = node.module or ""
            for alias in node.names:
                local_name = alias.asname or alias.name
                original_name = alias.name
                result[local_name] = (resolved, original_name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local_name = alias.asname or alias.name
                # `import X.Y` -> local name is `X` unless aliased
                result[local_name] = (alias.name, alias.name)
    return result


@lru_cache(maxsize=None)
def _parse_file(abs_path: str) -> Tuple[ast.Module, tuple]:
    """Parse a file once. Returns AST and frozen import-map items."""
    source = Path(abs_path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    rel = Path(abs_path).resolve().relative_to(REPO_ROOT)
    file_module = _file_to_module(str(rel).replace("\\", "/"))
    import_map = _build_import_map(tree, file_module)
    # freeze for lru_cache hashability
    return tree, tuple(import_map.items())


def _unwrap_generic(node: ast.AST) -> ast.AST:
    """Strip one layer of `List[X]` / `list[X]` / `typing.List[X]`. Identity otherwise."""
    if isinstance(node, ast.Subscript):
        outer = node.value
        # Plain Name: list / List
        if isinstance(outer, ast.Name) and outer.id in {"list", "List"}:
            return node.slice
        # Attribute: typing.List
        if isinstance(outer, ast.Attribute) and outer.attr == "List":
            return node.slice
    return node


def _find_endpoint_decorator(func_node: ast.AST) -> Optional[Tuple[str, ast.Call]]:
    """Locate a FastAPI route decorator on a function.

    Returns (method_lowercase, Call_node) or None.
    Recognises `@router.METHOD(...)` and `@app.METHOD(...)` style.
    """
    if not isinstance(func_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    for dec in func_node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        func = dec.func
        if isinstance(func, ast.Attribute) and func.attr in _HTTP_METHODS:
            if isinstance(func.value, ast.Name):
                return func.attr, dec
    return None


def _extract_response_model(decorator_call: ast.Call) -> Optional[ast.AST]:
    """Pull the `response_model=...` keyword from a route decorator. None if absent."""
    for kw in decorator_call.keywords:
        if kw.arg == "response_model":
            return kw.value
    return None


def _resolve_symbol(symbol_node: ast.AST, import_map: dict) -> Tuple[str, str]:
    """Resolve a response_model AST node to (symbol_name, resolved_module).

    Unwraps `List[X]` first. Returns ("<unresolved>", "<unresolved>") on failure.
    """
    inner = _unwrap_generic(symbol_node)
    if not isinstance(inner, ast.Name):
        return "<unresolved>", "<unresolved>"
    local_name = inner.id
    if local_name not in import_map:
        return local_name, "<unresolved>"
    resolved_module, original_name = import_map[local_name]
    return original_name, resolved_module


def _find_function(tree: ast.Module, func_name: str) -> Optional[ast.AST]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
            return node
    return None


# =============================================================================
# The hook
# =============================================================================


@pytest.mark.os_organism_proof("cross.ui_endpoint_dto_discipline.non_vacuity")
def test_allowlist_count_matches_expected() -> None:
    """Guard against silent key collisions in UI_STABLE_ENDPOINTS."""
    assert len(UI_STABLE_ENDPOINTS) == EXPECTED_CLASS_A_ENDPOINT_COUNT, (
        f"UI_STABLE_ENDPOINTS has {len(UI_STABLE_ENDPOINTS)} entries, "
        f"expected {EXPECTED_CLASS_A_ENDPOINT_COUNT}. "
        f"A duplicate key would silently overwrite a sibling."
    )


@pytest.mark.parametrize(
    "endpoint",
    list(UI_STABLE_ENDPOINTS.keys()),
    ids=list(UI_STABLE_ENDPOINTS.keys()),
)
@pytest.mark.os_organism_proof("cross.ui_endpoint_dto_discipline.oracle")
def test_dto_discipline(endpoint: str) -> None:
    """Every Class-A UI endpoint must declare response_model from an allowed dtos.ui module."""
    spec = UI_STABLE_ENDPOINTS[endpoint]
    abs_file = str((REPO_ROOT / spec["file"]).resolve())
    tree, import_map_items = _parse_file(abs_file)
    import_map = dict(import_map_items)

    func_node = _find_function(tree, spec["function"])
    assert func_node is not None, (
        f"{spec['file']} :: function '{spec['function']}' not found"
    )

    decorator = _find_endpoint_decorator(func_node)
    assert decorator is not None, (
        f"{spec['file']} :: {spec['function']} has no router.METHOD / app.METHOD decorator"
    )
    method, call_node = decorator

    # Assertion 1 — response_model present
    response_model_node = _extract_response_model(call_node)
    assert response_model_node is not None, (
        f"{spec['file']} :: {endpoint}\n"
        f"  function '{spec['function']}' decorator has no response_model keyword"
    )

    # Assertion 2 — decorator method matches spec
    assert method.upper() == spec["method"], (
        f"{spec['file']} :: {endpoint}\n"
        f"  decorator method: {method.upper()}\n"
        f"  expected method:  {spec['method']}"
    )

    symbol_name, resolved_module = _resolve_symbol(response_model_node, import_map)

    # Assertion 3 — symbol name matches expected
    assert symbol_name == spec["expected"], (
        f"{spec['file']} :: {endpoint}\n"
        f"  expected DTO: {spec['expected']}\n"
        f"  actual DTO:   {symbol_name} (from module {resolved_module})\n"
        f"  problem:      symbol name mismatch"
    )

    # Assertion 4 — resolved module prefix is in the allowed set
    assert any(resolved_module.startswith(p) for p in ALLOWED_DTO_PREFIXES), (
        f"{spec['file']} :: {endpoint}\n"
        f"  DTO {symbol_name} resolves to module {resolved_module}\n"
        f"  allowed prefixes: {ALLOWED_DTO_PREFIXES}\n"
        f"  problem:          module prefix not in ALLOWED_DTO_PREFIXES"
    )
