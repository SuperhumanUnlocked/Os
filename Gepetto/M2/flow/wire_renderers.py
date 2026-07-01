# ---
# Header_Standard: "V1.4"
# Title: "Wire Result Renderers - Routed Read/Poll Mapping"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.WireRenderers"
# FilePath: "Gepetto/M2/flow/wire_renderers.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Lossless mapping from routed read/poll DTOs into neutral WireResult
#   DTOs. Consumed by the HTTP and MCP adapters (http_common, mcp_adapter).
# DocID: "bl069-wire-renderers-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.RoutedResults"
#   - "Gepetto.M2.Flow.WireResult"
# DependsOn: []
# ---

"""Routed read/poll to neutral WireResult mapping."""

from __future__ import annotations

from typing import Any, get_args

from Gepetto.M2.flow.routed_results import RoutedPollResult, RoutedReadResult
from Gepetto.M2.flow.wire_result import Issue, WireOutcome, WireResult


_WIRE_OUTCOMES = frozenset(get_args(WireOutcome))


def read_to_wire(result: RoutedReadResult) -> WireResult:
    """Map a routed read result to the neutral wire DTO."""
    return _routed_to_wire(result)


def poll_to_wire(result: RoutedPollResult) -> WireResult:
    """Map a routed poll result to the neutral wire DTO."""
    return _routed_to_wire(result)


def _routed_to_wire(result: RoutedReadResult | RoutedPollResult) -> WireResult:
    if result.outcome not in _WIRE_OUTCOMES:
        raise ValueError(f"Unsupported routed outcome: {result.outcome}")

    issue = _issue_for(result)
    meta = _meta_for(result, issue)

    return WireResult(
        outcome=result.outcome,
        data=result.data,
        issue=issue,
        signals=(),
        diagnostics=result.diagnostics,
        meta=meta,
    )


def _issue_for(result: RoutedReadResult | RoutedPollResult) -> Issue | None:
    # AP-4 Part A: "rejected" joins the gate so a Hub operator refusal
    # (_route_poll_hub rejected) surfaces a structured Issue instead of a bare
    # reason in meta. Hub-rejected carries no failure_class, so the L-below
    # sub-gate (which suppresses only groundless *denied*) must not fire for it
    # -- and it doesn't: it keys on outcome == "denied" alone.
    if result.outcome not in {"error", "denied", "rejected"}:
        return None

    if result.outcome == "denied" and result.failure_class is None:
        return None

    issue_value = result.failure_class or result.reason
    if issue_value is None:
        if result.outcome == "error":
            raise ValueError("error result requires failure_class or reason")
        return None

    # issue.code mirrors class today (raw failure_class, no family-prefix). A
    # real family-prefixed taxonomy + external surfacing is consumer-gated
    # (needs the decode_tool_failure migration; tracked at BL-083).
    code = result.failure_class or result.reason
    category = result.failure_class or result.reason
    message = result.reason or str(result.failure_class).replace("_", " ")
    return Issue(
        code=str(code),
        category=str(category),
        message=message,
    )


def _meta_for(
    result: RoutedReadResult | RoutedPollResult,
    issue: Issue | None,
) -> dict[str, Any]:
    meta = dict(result.meta or {})
    if result.reason is not None and issue is None:
        if "reason" in meta and meta["reason"] != result.reason:
            meta["routed_reason"] = result.reason
        else:
            meta["reason"] = result.reason
    return meta
