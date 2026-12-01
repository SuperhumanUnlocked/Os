from __future__ import annotations

from unittest.mock import Mock

import pytest

from Gepetto.M2.flow import operation_params as op
from Gepetto.M2.flow import operation_router as opr

pytestmark = pytest.mark.gepetto_proof("m2.routing.oracle")

READ_PARAM_CLASSES = [
    "ListParams", "ReadPreviewParams", "ReadTailParams", "ReadRangeParams",
    "SearchContentParams", "ReadMultiParams", "TreeParams",
    "EditDryRunParams",
]

WRITE_PARAM_CLASSES = ["WriteContentParams", "EditParams", "DeleteParams"]

EXPECTED_READ_RESULT_FIELDS = {
    "outcome", "data", "failure_class", "reason", "diagnostics", "meta",
}

EXPECTED_WRITE_RESULT_FIELDS = {
    "outcome", "request_id", "data", "failure_class", "reason", "diagnostics", "meta",
}

TRANSPORT_BLACKLIST = {
    "mcp", "fastapi", "httpx", "jsonresponse", "textcontent",
    "tool_response", "starlette",
}


@pytest.mark.tier_b
def test_read_param_hierarchy() -> None:
    """Read subclass -> ReadParams -> OperationParams; not WriteParams."""
    for cls_name in READ_PARAM_CLASSES:
        cls = getattr(op, cls_name)
        assert issubclass(cls, op.ReadParams), cls_name
        assert issubclass(cls, op.OperationParams), cls_name
        assert not issubclass(cls, op.WriteParams), cls_name


@pytest.mark.tier_b
def test_write_param_hierarchy() -> None:
    """Write subclass -> WriteParams -> OperationParams; not ReadParams."""
    for cls_name in WRITE_PARAM_CLASSES:
        cls = getattr(op, cls_name)
        assert issubclass(cls, op.WriteParams), cls_name
        assert issubclass(cls, op.OperationParams), cls_name
        assert not issubclass(cls, op.ReadParams), cls_name


@pytest.mark.tier_b
def test_result_fields_complete() -> None:
    """Result dataclasses expose exactly the documented field set."""
    assert set(opr.RoutedReadResult.__dataclass_fields__.keys()) == EXPECTED_READ_RESULT_FIELDS
    assert set(opr.RoutedWriteResult.__dataclass_fields__.keys()) == EXPECTED_WRITE_RESULT_FIELDS


@pytest.mark.tier_b
def test_result_transport_neutral() -> None:
    """Result annotations contain no wire-protocol terms."""
    for cls in (opr.RoutedReadResult, opr.RoutedWriteResult):
        for field_name, annotation in cls.__annotations__.items():
            text = str(annotation).lower()
            for forbidden in TRANSPORT_BLACKLIST:
                assert forbidden not in text, (
                    f"{cls.__name__}.{field_name}: forbidden '{forbidden}' in {annotation}"
                )


@pytest.mark.tier_b
def test_as_dict_returns_dict_and_omits_none() -> None:
    """as_dict() returns dict; outcome mandatory; None/empty fields omitted."""
    assert opr.RoutedReadResult(outcome="success").as_dict() == {"outcome": "success"}
    assert opr.RoutedWriteResult(outcome="success").as_dict() == {"outcome": "success"}

    full = opr.RoutedReadResult(
        outcome="error", data={"k": "v"}, failure_class="s1_unavailable",
        reason="db locked", diagnostics={"trace": "abc"},
        meta={"request_created": True},
    ).as_dict()
    assert set(full.keys()) == {
        "outcome", "data", "failure_class", "reason", "diagnostics", "meta",
    }


@pytest.mark.tier_b
def test_as_dict_omits_empty_meta() -> None:
    """Empty meta dict is omitted from as_dict() output."""
    out_read = opr.RoutedReadResult(outcome="success", meta={}).as_dict()
    assert "meta" not in out_read
    out_write = opr.RoutedWriteResult(outcome="success", meta={}).as_dict()
    assert "meta" not in out_write


@pytest.mark.tier_b
def test_as_dict_meta_defensive_copy() -> None:
    """as_dict() defensively copies meta; mutation does not leak back."""
    read = opr.RoutedReadResult(
        outcome="session_required", meta={"request_created": True},
    )
    out = read.as_dict()
    out["meta"]["request_created"] = False
    out["meta"]["injected"] = "value"
    assert read.meta == {"request_created": True}

    write = opr.RoutedWriteResult(
        outcome="pending_confirmation", request_id="req-1",
        meta={"expires_in_minutes": 30},
    )
    out = write.as_dict()
    out["meta"]["expires_in_minutes"] = 99
    out["meta"]["injected"] = "value"
    assert write.meta == {"expires_in_minutes": 30}


@pytest.mark.tier_b
def test_as_dict_diagnostics_defensive_copy() -> None:
    """as_dict() defensively copies diagnostics; mutation does not leak back."""
    read = opr.RoutedReadResult(outcome="success", diagnostics={"original": "value"})
    out = read.as_dict()
    out["diagnostics"]["original"] = "MUTATED"
    out["diagnostics"]["injected"] = "value"
    assert read.diagnostics == {"original": "value"}

    write = opr.RoutedWriteResult(
        outcome="pending_confirmation", request_id="req-1",
        diagnostics={"original": "value"},
    )
    out = write.as_dict()
    out["diagnostics"]["original"] = "MUTATED"
    out["diagnostics"]["injected"] = "value"
    assert write.diagnostics == {"original": "value"}


@pytest.mark.tier_b
def test_router_construction_over_the_gate() -> None:
    """OperationRouter is built over the capability gate, the populated
    executor registry, the Hub and the session-request store, for one
    channel (BL-165 AP-3)."""
    router = opr.OperationRouter(
        gate=Mock(), executor_registry=Mock(), confirmation_hub=Mock(),
        session_request_store=Mock(), channel="mcp",
    )
    assert router is not None


def test_router_requires_the_executor_registry() -> None:
    """No registry, no router: there is no second execution path."""
    with pytest.raises(ValueError):
        opr.OperationRouter(
            gate=Mock(), executor_registry=None, confirmation_hub=Mock(),
            session_request_store=Mock(), channel="mcp",
        )


def _policy_router(gate: Mock) -> opr.OperationRouter:
    return opr.OperationRouter(
        gate=gate, executor_registry=Mock(), confirmation_hub=Mock(),
        session_request_store=Mock(), channel="http",
    )


def test_system_policy_serves_the_gate_state_in_cluster_and_kind_order() -> None:
    """BL-194 B0-3: system_policy reads the gate's projection only -- each
    system cluster with its holder, channel and {kind: mode}, sorted -- and
    decides nothing (no precheck, no store read)."""
    gate = Mock()
    gate.projection.system_grants = {
        "zeta": Mock(holder="internal_5", channel="mcp", kinds={"b": "auto", "a": "auto"}),
        "observer_control": Mock(holder="internal_0", channel="http",
                                 kinds={"request_scan": "auto", "configure_schedule": "auto"}),
    }
    policy = _policy_router(gate).system_policy()
    assert policy == {
        "available": True,
        "reason": None,
        "permissions": [
            {"cluster": "observer_control", "holder": "internal_0", "channel": "http",
             "kinds": {"configure_schedule": "auto", "request_scan": "auto"}},
            {"cluster": "zeta", "holder": "internal_5", "channel": "mcp",
             "kinds": {"a": "auto", "b": "auto"}},
        ],
    }
    assert [list(p["kinds"]) for p in policy["permissions"]] == [
        ["configure_schedule", "request_scan"], ["a", "b"]]
    gate.precheck.assert_not_called()
    gate.authorize.assert_not_called()


def test_system_policy_fails_closed_with_the_gate_reason() -> None:
    """An unreadable declaration: unavailable, the gate's own reason (the
    text it logs at composition), and no permission listed as effective."""
    gate = Mock()
    gate.projection.system_grants = None
    gate.system_policy_reason = "the declaration declares no system permission"
    assert _policy_router(gate).system_policy() == {
        "available": False,
        "reason": "the declaration declares no system permission",
        "permissions": [],
    }


@pytest.mark.tier_b
def test_public_api_minimal() -> None:
    """Public API: the route_* entries, the batch route and pre-flight, and
    the gate re-entries the adapters need (BL-165 AP-3).

    route_read / route_write / route_poll are the operation-axis + poll
    entries; route_read_multi is the batch read (one precheck, per-path
    containment); preflight_whole_read_multi is the whole-file multi-read
    fail-fast pre-flight (single source of truth for BATCH_BYTE_CEILING).
    identity / authorize_session_grant / authorize_poll let identity gates,
    the session grant and the worker poll re-enter the gate without a second
    decision path. grant_vocabulary hands the ops grant surface the gate's
    declared clusters/kinds and modes; system_policy its system policy state
    (BL-194 B0-3, read only). route_capability is the generated
    adapters' one entry and serves the registry lookup behind it (BL-165
    AP-5). ``compose`` (classmethod) and ``gate`` (property) are not plain
    callables and stay outside this set.
    """
    public = {
        name for name, value in opr.OperationRouter.__dict__.items()
        if callable(value) and not name.startswith("_")
    }
    assert public == {
        "route_capability", "serves",
        "route_read", "route_write", "route_poll", "route_read_multi",
        "preflight_whole_read_multi",
        "identity", "authorize_session_grant", "authorize_poll",
        "grant_vocabulary", "system_policy",
    }, (
        f"public API drift: {public}"
    )



@pytest.mark.tier_b
def test_compose_takes_an_injected_manifest_and_kind_map() -> None:
    """BL-165 AP-5 seam: compose(manifest=, action_kinds=) reach the gate;
    the defaults stay the production catalog and its derived kind map."""
    from dataclasses import replace

    from Gepetto.EC.contracts.capability_manifest import MANIFEST

    svc = Mock()
    svc.mk_store.list_clients.return_value = []
    manifest = {
        **MANIFEST,
        "x_run": replace(MANIFEST["access_list"], name="x_run", cluster="tests", actions=("run",)),
    }
    router = opr.OperationRouter.compose(
        svc, channel="http", manifest=manifest, action_kinds={"tests": {"run": "run"}},
    )
    assert "x_run" in router.gate.descriptors
    assert dict(router.gate.projection.action_kinds("tests")) == {"run": "run"}
    svc.confirmation_hub.bind_gate.assert_called_once_with(router.gate)

    default = opr.OperationRouter.compose(svc, channel="http")
    assert set(default.gate.descriptors) == set(MANIFEST)
    assert "tests" not in default.gate.projection.kind_map()
