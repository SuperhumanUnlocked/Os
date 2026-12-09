"""Adapter inventory parity drift guards (MCP registration, HTTP routes, channels)."""

from __future__ import annotations

from typing import Any

import pytest
from fastmcp import FastMCP

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.contracts.capability_manifest import MANIFEST
from os_organism.EC.contracts.tool_catalog import (
    MCP,
    WORKER,
    mcp_tool_names,
    worker_canonical,
)
from os_organism.EC.file_service import bounds
from os_organism.EC.file_service.adapters.http_endpoints_fileops import (
    router as fileops_router,
)
from os_organism.EC.file_service.adapters.http_endpoints_ops_clients import (
    router as ops_clients_router,
)
from os_organism.EC.file_service.adapters.http_endpoints_ops_observer import (
    router as ops_observer_router,
)
from os_organism.EC.file_service.adapters.http_endpoints_ops_pending import (
    router as ops_pending_router,
)
from os_organism.EC.file_service.adapters.http_endpoints_ops_sessions import (
    router as ops_sessions_router,
)
from os_organism.EC.file_service.adapters.mcp_adapter import (
    channel_tools,
    register_tools,
)
from os_organism.EC.workerbee.tool_schema import CANONICAL_TOOLS

pytestmark = [
    pytest.mark.os_organism_proof("shared.tool_catalog_contract.wiring.contracts"),
    pytest.mark.os_organism_proof("cross.adapter_parity.wiring.contracts"),
    pytest.mark.os_organism_proof("cross.ui_endpoint_dto_discipline.wiring.contracts"),
]

CATALOG: dict[str, dict[str, Any]] = tool_catalog._CATALOG

EXPECTED_OPS_HTTP_ROUTES = {
    ("GET", "/ops/clients"),
    ("PUT", "/ops/clients/{slot_id}/grants"),
    ("DELETE", "/ops/clients/{slot_id}/grants/{cluster}/{kind}"),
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
    # BL-192 AP-6b: the observer_control operator routes (catalog operator_route).
    ("POST", "/ops/observer/request-scan"),
    ("POST", "/ops/observer/configure-schedule"),
}

# the requester-own-poll capability (`pending_poll_own`, the MCP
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
    tools = register_tools(FastMCP("Gepetto Access Service"), _AdapterStub(), channel_tools())
    return {tool.name for tool in tools}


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
        | _route_inventory(ops_observer_router)
    )
    catalog_paths = {path for _, path in _catalog_http_routes()}
    ops_paths = {path for _, path in EXPECTED_OPS_HTTP_ROUTES}

    assert ops_routes == EXPECTED_OPS_HTTP_ROUTES
    assert ops_paths.isdisjoint(catalog_paths)


def test_requester_poll_capability_named_and_bound() -> None:
    # access_poll carries the documented contract-name +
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


# manifest exposure_kind / bounds_keys pinned to live adapter+route reality (declared topology == what adapters register/route + real bounds.py constants).


def test_exposure_kind_matches_live_transports() -> None:
    registered_mcp = _registered_mcp_tools()
    fileops_paths = {path for _, path in _route_inventory(fileops_router)}
    live_ops_routes = (
        _route_inventory(ops_clients_router)
        | _route_inventory(ops_sessions_router)
        | _route_inventory(ops_pending_router)
    )
    live_observer_routes = _route_inventory(ops_observer_router)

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
        elif exp["http"] == "operator-route":
            # The entry's one realization is its live observer operator route;
            # no fileops route and no model channel carries it.
            assert cap.operator_route in live_observer_routes, name
            assert spec["http_endpoint"] is None and not spec["channels"], name
        else:
            assert spec["http_endpoint"] is None and not spec.get("http_bindings"), name

        # Worker: `tool` iff in the WORKER channel; the poll meta capability is
        # the only `internal-loop` (hidden worker blocking loops).
        assert (exp["worker"] == "tool") == (WORKER in spec["channels"]), name
        if exp["worker"] == "internal-loop":
            assert WORKER not in spec["channels"], name


def test_bounds_keys_resolve_to_real_bounds_constants() -> None:
    for name, cap in MANIFEST.items():
        for key in cap.bounds_keys:
            assert hasattr(bounds, key), f"{name}: bounds.{key} does not exist"


# --- generated vs explicit (BL-165 AP-5, PL E1/E2) -------------------------
#
# Each adapter keeps its own EXPLICIT_HANDLERS set (not a catalog field); every
# channel tool is exactly once generated or explicit, and an unknown explicit
# id fails the assembly.


def test_mcp_tools_are_exactly_once_generated_or_explicit() -> None:
    from os_organism.EC.file_service.adapters import mcp_adapter

    channel = set(channel_tools())
    explicit = mcp_adapter.EXPLICIT_HANDLERS
    generated = set(mcp_adapter.dispatch_plan()) - explicit
    assert explicit == {"access_edit", "access_read_multi", "access_poll"}
    assert explicit <= channel
    assert generated | explicit == channel and not generated & explicit
    assert len(generated) == 14


def test_http_tools_are_exactly_once_generated_or_explicit() -> None:
    from os_organism.EC.file_service.adapters import http_endpoints_fileops as http

    tools = {name for name, cap in MANIFEST.items() if cap.http_endpoint is not None}
    explicit = http.EXPLICIT_HANDLERS
    generated = set(http.STANDARD_REQUEST_MODELS)
    assert explicit == {"access_edit", "access_read_multi"}
    assert generated | explicit == tools and not generated & explicit
    assert len(generated) == 14
    # The assembled router serves each exactly once, at the declared endpoint.
    assert _route_inventory(http.build_router()) == _catalog_http_routes()
    assert len(http.router.routes) == len(tools)


def test_an_unknown_explicit_http_id_fails_the_assembly(monkeypatch) -> None:
    import pytest

    from os_organism.EC.file_service.adapters import http_endpoints_fileops as http

    monkeypatch.setattr(http, "EXPLICIT_HANDLERS", http.EXPLICIT_HANDLERS | {"access_nope"})
    with pytest.raises(ValueError, match="access_nope"):
        http.build_router()


def test_a_generated_http_tool_without_a_model_fails_the_assembly() -> None:
    import pytest

    from os_organism.EC.file_service.adapters import http_endpoints_fileops as http

    models = dict(http.STANDARD_REQUEST_MODELS)
    del models["access_stat"]
    with pytest.raises(ValueError, match="access_stat"):
        http.build_router(models=models)
