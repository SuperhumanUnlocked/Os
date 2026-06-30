# ---
# Header_Standard: "V1.4"
# Title: "Adapter Parity Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.AdapterParity"
# FilePath: "Gepetto/EC/contracts/tests/test_adapter_parity.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Drift guards for adapter inventories and the current operation manifest:
#   MCP registration, HTTP FileOps routes, worker/MCP channel projection,
#   explicit Ops-route separation, and catalog/action-registry consistency.
# DocID: "bl069-adapter-parity-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolCatalog"
#   - "Gepetto.EC.FileService.MCPAdapter"
#   - "Gepetto.EC.FileService.HttpEndpointsFileOps"
#   - "Gepetto.M2.Flow.ActionRegistry"
# DependsOn:
#   - "pip:pytest"
# ---

"""Adapter inventory parity and current operation-manifest drift guards."""

from __future__ import annotations

from dataclasses import fields
from typing import Any

from mcp.server.fastmcp import FastMCP

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts.tool_catalog import (
    MCP,
    WORKER,
    catalog_tool_names,
    mcp_tool_names,
    worker_canonical,
)
from Gepetto.EC.file_service.adapters.http_endpoints_fileops import (
    router as fileops_router,
)
from Gepetto.EC.file_service.adapters.http_endpoints_ops_clients import (
    router as ops_clients_router,
)
from Gepetto.EC.file_service.adapters.http_endpoints_ops_pending import (
    router as ops_pending_router,
)
from Gepetto.EC.file_service.adapters.http_endpoints_ops_sessions import (
    router as ops_sessions_router,
)
from Gepetto.EC.file_service.adapters.mcp_adapter import register_tools
from Gepetto.EC.workerbee.tool_schema import CANONICAL_TOOLS
from Gepetto.M2.flow.action_registry import REGISTRY

CATALOG: dict[str, dict[str, Any]] = tool_catalog._CATALOG

EXPECTED_OPS_HTTP_ROUTES = {
    ("GET", "/ops/clients"),
    ("PUT", "/ops/clients/{slot_id}"),
    ("PUT", "/ops/clients/{slot_id}/workspace_root"),
    ("POST", "/ops/clients/{slot_id}/workspace_root/preview"),
    ("GET", "/ops/sessions/list"),
    ("POST", "/ops/sessions/revoke"),
    ("GET", "/ops/sessions/requests"),
    ("POST", "/ops/sessions/requests/approve"),
    ("POST", "/ops/sessions/requests/deny"),
    ("GET", "/ops/sessions/self/poll"),
    ("GET", "/ops/pending"),
    ("GET", "/ops/pending/{request_id}"),
    ("POST", "/ops/pending/{request_id}/approve"),
    ("POST", "/ops/pending/{request_id}/reject"),
}

META_TOOLS = {"access_poll"}
TOOL_ACTIONS = {
    "access_edit": {"edit", "edit_dry_run"},
}
ADAPTER_CONTROL_PARAMS = {
    "access_edit": {"dry_run"},
}
ACTION_ONLY_PARAMS = {
    "access_search_content": {"context_lines"},
    "access_tree": {"exclude_patterns"},
}


class _AdapterStub:
    def __getattr__(self, _name: str):
        def _handler(*_args, **_kwargs):
            return {}

        return _handler


def _route_inventory(router) -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in router.routes
        for method in route.methods
        if method not in {"HEAD", "OPTIONS"}
    }


def _registered_mcp_tools() -> set[str]:
    mcp = FastMCP("Gepetto Access Service")
    register_tools(mcp, _AdapterStub())
    return {tool.name for tool in mcp._tool_manager.list_tools()}


def _catalog_http_routes() -> set[tuple[str, str]]:
    return {
        (spec["http_method"], spec["http_endpoint"])
        for spec in CATALOG.values()
        if spec["http_endpoint"] is not None
    }


def _actions_for_tool(name: str) -> set[str]:
    if name in META_TOOLS:
        return set()
    if name in TOOL_ACTIONS:
        return set(TOOL_ACTIONS[name])
    return {name.removeprefix("access_")}


def _operation_manifest() -> dict[str, dict[str, Any]]:
    # Extension point: add later AP axes here when the axis is implemented.
    manifest: dict[str, dict[str, Any]] = {}
    for name, spec in CATALOG.items():
        actions = _actions_for_tool(name)
        manifest[name] = {
            "channels": set(spec["channels"]),
            "http_endpoint": spec["http_endpoint"],
            "http_method": spec["http_method"],
            "parameters": set(spec["parameters"]),
            "required": set(spec["required"]),
            "actions": actions,
            "categories": {
                action: REGISTRY[action].category.value for action in actions
            },
            "params_type_fields": {
                action: {field.name for field in fields(REGISTRY[action].params_type)}
                for action in actions
            },
        }
    return manifest


def test_mcp_registered_tools_match_catalog() -> None:
    assert _registered_mcp_tools() == set(mcp_tool_names())


def test_http_fileops_routes_match_catalog_endpoints() -> None:
    assert _route_inventory(fileops_router) == _catalog_http_routes()


def test_channel_membership_matches_registered_projections() -> None:
    worker_channel = {name for name, spec in CATALOG.items() if WORKER in spec["channels"]}
    mcp_channel = {name for name, spec in CATALOG.items() if MCP in spec["channels"]}

    assert set(worker_canonical()) == worker_channel
    assert set(CANONICAL_TOOLS) == worker_channel
    assert _registered_mcp_tools() == mcp_channel


def test_ops_http_surface_is_explicit_and_catalog_disjoint() -> None:
    ops_routes = (
        _route_inventory(ops_clients_router)
        | _route_inventory(ops_sessions_router)
        | _route_inventory(ops_pending_router)
    )
    catalog_paths = {path for _, path in _catalog_http_routes()}
    ops_paths = {path for _, path in EXPECTED_OPS_HTTP_ROUTES}

    assert ops_routes == EXPECTED_OPS_HTTP_ROUTES
    assert ops_paths.isdisjoint(catalog_paths)


def test_operation_manifest_catalog_and_registry_cover_same_actions() -> None:
    manifest = _operation_manifest()
    covered_actions = set().union(*(entry["actions"] for entry in manifest.values()))

    assert set(manifest) == set(catalog_tool_names())
    assert covered_actions == set(REGISTRY)
    assert manifest["access_poll"]["actions"] == set()


def test_operation_manifest_parameters_match_registry_params() -> None:
    manifest = _operation_manifest()

    for name, entry in manifest.items():
        assert entry["required"] <= entry["parameters"], name
        for action, param_fields in entry["params_type_fields"].items():
            adapter_params = ADAPTER_CONTROL_PARAMS.get(name, set())
            action_only_params = ACTION_ONLY_PARAMS.get(name, set())
            assert entry["parameters"] - param_fields == adapter_params, (name, action)
            assert param_fields - entry["parameters"] == action_only_params, (name, action)
