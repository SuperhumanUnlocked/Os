# ---
# Header_Standard: "V1.4"
# Title: "Operation Router Skeleton Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationRouter.Tests"
# FilePath: "Gepetto/M2/flow/tests/test_operation_router_skeleton.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Experimental"
# Status: "Active"
# Summary: >
#   Structural skeleton tests for operation_router.
#   No behavioral coverage. The param
#   dataclasses moved to operation_params (canonical home); the public-
#   symbol guard is split to assert each symbol against its real module.
# DocID: "bl058-op-router-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.OperationRouter"
#   - "Gepetto.M2.Flow.OperationParams"
# DependsOn:
#   - "pip:pytest"
# ---

"""Skeleton tests for operation_router."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from Gepetto.M2.flow import operation_params as op
from Gepetto.M2.flow import operation_router as opr


# Param dataclasses are owned by operation_params; router
# types (OperationRouter + the Routed* results) by operation_router.
# The guard asserts each symbol against its canonical module.
PARAM_SYMBOLS = [
    "OperationParams", "ReadParams", "WriteParams",
    "ListParams", "ReadFileParams", "ReadPreviewParams", "ReadTailParams",
    "ReadRangeParams", "SearchContentParams", "ReadMultiParams", "TreeParams",
    "EditDryRunParams",
    "WriteContentParams", "EditParams", "DeleteParams",
]

ROUTER_SYMBOLS = [
    "OperationRouter",
    "RoutedReadResult", "RoutedWriteResult", "RoutedPollResult",
]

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


@pytest.mark.parametrize("symbol", PARAM_SYMBOLS)
def test_param_symbols_in_operation_params(symbol: str) -> None:
    """Param dataclass exported from its canonical home (operation_params)."""
    assert hasattr(op, symbol), f"missing param symbol: {symbol}"


@pytest.mark.parametrize("symbol", ROUTER_SYMBOLS)
def test_router_symbols_in_operation_router(symbol: str) -> None:
    """Router type exported from operation_router."""
    assert hasattr(opr, symbol), f"missing router symbol: {symbol}"


@pytest.mark.parametrize("cls_name", READ_PARAM_CLASSES)
def test_read_param_hierarchy(cls_name: str) -> None:
    """Read subclass -> ReadParams -> OperationParams; not WriteParams."""
    cls = getattr(op, cls_name)
    assert issubclass(cls, op.ReadParams)
    assert issubclass(cls, op.OperationParams)
    assert not issubclass(cls, op.WriteParams)


@pytest.mark.parametrize("cls_name", WRITE_PARAM_CLASSES)
def test_write_param_hierarchy(cls_name: str) -> None:
    """Write subclass -> WriteParams -> OperationParams; not ReadParams."""
    cls = getattr(op, cls_name)
    assert issubclass(cls, op.WriteParams)
    assert issubclass(cls, op.OperationParams)
    assert not issubclass(cls, op.ReadParams)


def test_result_fields_complete() -> None:
    """Result dataclasses expose exactly the documented field set."""
    assert set(opr.RoutedReadResult.__dataclass_fields__.keys()) == EXPECTED_READ_RESULT_FIELDS
    assert set(opr.RoutedWriteResult.__dataclass_fields__.keys()) == EXPECTED_WRITE_RESULT_FIELDS


def test_result_transport_neutral() -> None:
    """Result annotations contain no wire-protocol terms."""
    for cls in (opr.RoutedReadResult, opr.RoutedWriteResult):
        for field_name, annotation in cls.__annotations__.items():
            text = str(annotation).lower()
            for forbidden in TRANSPORT_BLACKLIST:
                assert forbidden not in text, (
                    f"{cls.__name__}.{field_name}: forbidden '{forbidden}' in {annotation}"
                )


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


def test_as_dict_omits_empty_meta() -> None:
    """Empty meta dict is omitted from as_dict() output."""
    out_read = opr.RoutedReadResult(outcome="success", meta={}).as_dict()
    assert "meta" not in out_read
    out_write = opr.RoutedWriteResult(outcome="success", meta={}).as_dict()
    assert "meta" not in out_write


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


def test_router_construction_with_four_deps() -> None:
    """OperationRouter accepts the four required dependencies."""
    router = opr.OperationRouter(
        access_service=Mock(), file_ops=Mock(), confirmation_hub=Mock(),
        write_executor=Mock(),
    )
    assert router is not None


def test_public_api_minimal() -> None:
    """Public API is the three route_* entries plus the AP-4 batch pre-flight.

    route_read / route_write / route_poll are the operation-axis + poll entries.
    preflight_whole_read_multi (BL-082 AP-4) is the whole-file multi-read
    fail-fast pre-flight, called by both adapters before a whole-file batch so
    the allow_full_file gate + BATCH_BYTE_CEILING decision has a single source
    of truth (symmetric to why route_poll lives here, not in the adapters).
    """
    public = {
        name for name, value in opr.OperationRouter.__dict__.items()
        if callable(value) and not name.startswith("_")
    }
    assert public == {
        "route_read", "route_write", "route_poll", "preflight_whole_read_multi",
    }, (
        f"public API drift: {public}"
    )
