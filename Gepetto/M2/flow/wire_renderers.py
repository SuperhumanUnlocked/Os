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

from Gepetto.EC.contracts.tool_failure_contract import issue_code_and_class
from Gepetto.M2.flow.routed_results import RoutedPollResult, RoutedReadResult
from Gepetto.M2.flow.wire_result import Issue, Signal, WireOutcome, WireResult


_WIRE_OUTCOMES = frozenset(get_args(WireOutcome))

# BL-083 AP-4 Block C: the reason token access_service emits when a fresh read-
# session request is created and awaits operator approval. Not a failure -> it
# has no failure_class and routes to the Signals axis (the first Signal
# producer; signals were previously hardcoded empty).
_SESSION_PENDING_REASON = "no_active_session_pending_approval"
_SESSION_PENDING_CONTINUATION = (
    "Poll access_poll with this request_id until approved or denied."
)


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

    # Block B: preserve the raw failure_class (failure_class or reason -- the
    # value issue.category held before this AP) so the flattened adapter body
    # (surface_projection) keeps emitting the unchanged legacy failure_class,
    # while issue.class now carries the coarse taxonomy value.
    legacy_failure_class = (
        (result.failure_class or result.reason) if issue is not None else None
    )

    return WireResult(
        outcome=result.outcome,
        data=result.data,
        issue=issue,
        signals=_signals_for(result),
        diagnostics=result.diagnostics,
        meta=meta,
        failure_class=legacy_failure_class,
    )


def _signals_for(result: RoutedReadResult | RoutedPollResult) -> tuple[Signal, ...]:
    """Block C: emit the Signals axis for non-failure workflow states. Today the
    sole producer is the fresh session-pending-approval state
    (no_active_session_pending_approval): a continuation signal telling the
    consumer to keep polling, not a failure. Everything else stays signal-less."""
    if result.reason == _SESSION_PENDING_REASON:
        return (
            Signal(
                code="session.pending_approval",
                message="A session request was created and is awaiting operator approval.",
                continuation=_SESSION_PENDING_CONTINUATION,
            ),
        )
    return ()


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

    # Block B: project the raw failure/reason token to the dot-namespaced
    # issue.code + coarse issue.class (category renders as "class"). The raw
    # failure_class/reason on the wire are untouched -- surface_projection reads
    # the preserved WireResult.failure_class, not issue.category.
    code, category = issue_code_and_class(str(issue_value))
    message = result.reason or str(result.failure_class).replace("_", " ")
    return Issue(
        code=code,
        category=category,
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
