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
#   Drift guards for adapter inventories: MCP registration, HTTP FileOps routes,
#   worker/MCP channel projection, and explicit Ops-route separation. The joined
#   operation-manifest drift guards moved to test_capability_manifest.py when the
#   manifest was promoted to production (BL-090 AP-1).
# DocID: "bl069-adapter-parity-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolCatalog"
#   - "Gepetto.EC.FileService.MCPAdapter"
#   - "Gepetto.EC.FileService.HttpEndpointsFileOps"
# DependsOn:
#   - "pip:pytest"
# ---

"""Adapter inventory parity drift guards (MCP registration, HTTP routes, channels)."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts.capability_manifest import MANIFEST
from Gepetto.EC.contracts.tool_catalog import (
    MCP,
    WORKER,
    mcp_tool_names,
    worker_canonical,
)
from Gepetto.EC.file_service import bounds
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

# AP-9 (B1): the requester-own-poll capability (`pending_poll_own`, the MCP
# `access_poll` tool) is realized on HTTP by these two Ops GET bindings. They
# live inside EXPECTED_OPS_HTTP_ROUTES (they ARE ops routes) but are carved out
# of the operator-only remainder.
REQUESTER_POLL_HTTP_BINDINGS = {
    ("GET", "/ops/sessions/self/poll"),
    ("GET", "/ops/pending/{request_id}"),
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


def test_requester_poll_capability_named_and_bound() -> None:
    # AP-9 (B1): access_poll carries the documented contract-name +
    # HTTP transport bindings for the requester-own-poll capability.
    poll = CATALOG["access_poll"]
    assert poll["contract_name"] == "pending_poll_own"
    assert set(poll["http_bindings"]) == REQUESTER_POLL_HTTP_BINDINGS

    # http_endpoint stays None — the bindings are NOT a 1:1 fileops route
    # (the fileops-route parity test depends on this).
    assert poll["http_endpoint"] is None
    assert poll["http_method"] is None

    # The two bindings are realized by the live ops routers.
    live_ops_routes = (
        _route_inventory(ops_clients_router)
        | _route_inventory(ops_sessions_router)
        | _route_inventory(ops_pending_router)
    )
    assert REQUESTER_POLL_HTTP_BINDINGS <= live_ops_routes

    # Carve-out: the bindings are part of the ops surface yet disjoint from the
    # operator-only remainder of EXPECTED_OPS_HTTP_ROUTES.
    assert REQUESTER_POLL_HTTP_BINDINGS <= EXPECTED_OPS_HTTP_ROUTES
    operator_only = EXPECTED_OPS_HTTP_ROUTES - REQUESTER_POLL_HTTP_BINDINGS
    assert REQUESTER_POLL_HTTP_BINDINGS.isdisjoint(operator_only)


# ============================================================================
# AP-2: manifest exposure_kind / bounds_keys vs live adapter+route reality.
# The manifest DECLARES the topology; here it is pinned to what the adapters
# actually register/route and to real bounds.py constants. A disagreement is a
# finding, not a fudge.
# ============================================================================


def test_exposure_kind_matches_live_transports() -> None:
    registered_mcp = _registered_mcp_tools()
    fileops_paths = {path for _, path in _route_inventory(fileops_router)}
    live_ops_routes = (
        _route_inventory(ops_clients_router)
        | _route_inventory(ops_sessions_router)
        | _route_inventory(ops_pending_router)
    )

    for name, cap in MANIFEST.items():
        spec = CATALOG[name]
        exp = cap.exposure_kind

        # MCP: exposure `tool` iff the adapter actually registers it.
        assert (exp["mcp"] == "tool") == (name in registered_mcp), name

        # HTTP: `tool` iff it has a live fileops route; `ops-route` iff its poll
        # bindings are all realized by the live ops routers.
        if exp["http"] == "tool":
            assert spec["http_endpoint"] in fileops_paths, name
        elif exp["http"] == "ops-route":
            assert cap.poll_binding is not None, name
            assert set(cap.poll_binding.http_bindings) <= live_ops_routes, name
        else:
            assert spec["http_endpoint"] is None and not spec.get("http_bindings"), name

        # Worker: `tool` iff in the WORKER channel; the poll meta capability is
        # the only `internal-loop` (hidden worker blocking loops, §2.5).
        assert (exp["worker"] == "tool") == (WORKER in spec["channels"]), name
        if exp["worker"] == "internal-loop":
            assert WORKER not in spec["channels"], name


def test_bounds_keys_resolve_to_real_bounds_constants() -> None:
    for name, cap in MANIFEST.items():
        for key in cap.bounds_keys:
            assert hasattr(bounds, key), f"{name}: bounds.{key} does not exist"
