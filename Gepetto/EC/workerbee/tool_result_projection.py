# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-Result Projection"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ToolResult"
# FilePath: "Gepetto/EC/workerbee/tool_result_projection.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Pure projection layer between an S1 tool response and the two shapes the
#   worker needs: the full result dict (envelope -> dict, telemetry kept for the
#   log) and the lean LLM-facing content (governance wrapper stripped, error
#   message compacted, structured retryable hint). Also builds the success
#   envelope from an S1 200 body (single-file read affordance + pre-truncation
#   governance stripping). Pure: no HTTP, no sleeping, no loop-module import.
# DocID: "wb-toolresult-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.Contracts.GovernanceDiagnostics"
# DependsOn: []
# ---

"""
Tool-Result Projection

Pure functions that turn an S1 tool response into the worker's result dict and
its lean LLM-facing projection. Two boundaries live here:

  - Full result dict: every telemetry/governance field kept for the log
    (envelope_to_result); the body-less error funnel (typed_error_result) types
    a code-side failure via the decode SSOT.
  - LLM projection: only decision-relevant fields reach the model
    (llm_tool_content) -- the S1 governance wrapper is stripped
    (strip_governance_fields), the error message compacted
    (lean_error_message), and a structured retryable hint attached.

success_envelope_from_200 parses the S1 200 body BEFORE truncation: single-file
reads project their content as model data with line metadata lifted to envelope
fields; other JSON has the governance wrapper stripped before the char cut.

Pure: no HTTP, no sleeping, no import of the loop module -- so it cannot
re-acquire a cycle with the loop that consumes it.
"""

from __future__ import annotations

import json
from typing import Any

from Gepetto.EC.contracts.governance_diagnostics import GovernanceWrapper
from .result_envelope import (
    ToolErrorType,
    make_error_envelope,
    make_success_envelope,
)
from .tool_decode import decoded_from_class


def envelope_to_result(envelope) -> dict[str, Any]:
    d: dict[str, Any] = {"status": envelope.status, "trace_ref": envelope.trace_ref}
    if envelope.status == "success":
        d["data"] = envelope.data
        d["processing_stage"] = envelope.processing_stage
        d["original_chars"] = envelope.original_chars
        d["delivered_chars"] = envelope.delivered_chars
        if envelope.lines_returned is not None:
            d["lines_returned"] = envelope.lines_returned
            d["total_lines"] = envelope.total_lines
            d["line_truncated"] = envelope.line_truncated
            d["continuation_hint"] = envelope.continuation_hint
            d["content_char_truncated"] = envelope.content_char_truncated
    if envelope.error_type:
        d["error_type"] = envelope.error_type
    if envelope.message:
        d["message"] = envelope.message
    if envelope.outcome:
        d["outcome"] = envelope.outcome
    if envelope.failure_class:
        d["failure_class"] = envelope.failure_class
    if envelope.terminal_scope:
        d["terminal_scope"] = envelope.terminal_scope
    if envelope.remediation:
        d["remediation"] = envelope.remediation
    return d


def typed_error_result(
    trace_ref: str,
    error_type: str,
    message: str,
    failure_class: str,
) -> dict[str, Any]:
    """Body-less error result: name the failure_class, let decoded_from_class
    supply outcome/terminal_scope/remediation from the SSOT, then serialize.
    The single funnel for every worker-side error with no S1 wire body to
    decode (local timeouts, unknown tool, poll-state anomalies). Keeps the
    typed contract uniform across wire and code-side failures."""
    decoded = decoded_from_class(failure_class)
    return envelope_to_result(make_error_envelope(
        trace_ref=trace_ref,
        error_type=error_type,
        message=message,
        failure_class=decoded.failure_class,
        outcome=decoded.outcome,
        terminal_scope=decoded.terminal_scope,
        remediation=decoded.remediation,
    ))


# Governance diagnostics injected by S1 onto every response. They
# serve operators/adapters and must not enter the LLM context — the worker
# strips this known wrapper, the inverse of the S1 injection. The field set is
# the typed GovernanceWrapper SSoT: the worker depends on the
# contract leaf's field list, not the access_service. Adding a field is a
# deliberate edit to the DTO; the leaf guard test pins membership.
_GOVERNANCE_DIAGNOSTIC_FIELDS = GovernanceWrapper.field_names()


def strip_governance_fields(data: str | None) -> str | None:
    """Remove the S1 governance wrapper from a tool result body. The tool-
    specific payload (read/list/search/tree) is left untouched. Returns the
    input unchanged if it is not a JSON object."""
    if not data:
        return data
    try:
        body = json.loads(data)
    except (json.JSONDecodeError, ValueError):
        return data
    if not isinstance(body, dict) or not any(k in body for k in _GOVERNANCE_DIAGNOSTIC_FIELDS):
        return data
    cleaned = {k: v for k, v in body.items() if k not in _GOVERNANCE_DIAGNOSTIC_FIELDS}
    return json.dumps(cleaned, ensure_ascii=False)


def lean_error_message(message: str | None) -> str | None:
    """Compact an error message for the model: if it carries a raw S1 response
    body, drop the governance wrapper and keep the reason, so the model is not
    fed diagnostics it then confabulates over. The full message stays in the
    log. Messages without an embedded JSON body pass through unchanged."""
    if not message:
        return message
    start = message.find("{")
    if start == -1:
        return message
    prefix, blob = message[:start], message[start:]
    try:
        body = json.loads(blob)
    except (json.JSONDecodeError, ValueError):
        return message
    if not isinstance(body, dict):
        return message
    reason = body.get("reason")
    if reason:
        return f"{prefix}{reason}".rstrip()
    cleaned = {k: v for k, v in body.items() if k not in _GOVERNANCE_DIAGNOSTIC_FIELDS}
    return f"{prefix}{json.dumps(cleaned, ensure_ascii=False)}"


# Single-file read tools: the affordance below lifts S1 line metadata only for
# these. A renamed/new read tool simply falls back to the whole-body path until
# added here (degraded, never misread) -- the shape check is the real guard.
_SINGLE_READ_TOOLS = frozenset({
    "access_read", "access_read_preview", "access_read_range", "access_read_tail",
})

# Whole-file reads take no line-range parameter, so a char-cut continuation
# hint must NOT tell the model to "read a smaller line range": on
# access_read that wording sent a weak worker into a retry loop trying to add a
# range arg the tool does not accept. These reads get a rangeless hint instead.
_RANGELESS_READ_TOOLS = frozenset({"access_read"})


def is_single_read_result(payload: object) -> bool:
    """True for a single-file read body: content + line metadata at top level.
    Shape, not name -- paired with a tool-name guard at the call site so a
    field-name collision in another tool's body cannot be read as a file."""
    return (
        isinstance(payload, dict)
        and isinstance(payload.get("content"), str)
        and isinstance(payload.get("lines_returned"), int)
        and isinstance(payload.get("total_lines"), int)
        and isinstance(payload.get("truncated"), bool)
    )


def success_envelope_from_200(
    body_text: str,
    tool_name: str,
    trace_ref: str,
    max_result_chars: int,
):
    """Build a success envelope from an S1 200 body, parsing BEFORE truncation.
    Single-file reads project their content as model data with line metadata
    lifted to envelope fields (so a char cut cannot eat the continuation info);
    other JSON has the governance wrapper stripped before the cut (a truncated
    JSON can no longer be stripped at projection time)."""
    try:
        payload = json.loads(body_text)
    except (json.JSONDecodeError, ValueError):
        payload = None

    if tool_name in _SINGLE_READ_TOOLS and is_single_read_result(payload):
        content = payload["content"]
        original_chars = len(content)
        char_cut = original_chars > max_result_chars
        # S1's per-mode continuation marker is accurate only if the worker did
        # not further char-cut the shown content; otherwise it would promise
        # lines the model never saw, so report the worker's own cut instead.
        # Op-aware: range-capable reads advise a smaller line
        # range; whole-file access_read (no range param) redirects to a
        # bounded read tool instead.
        if char_cut:
            if tool_name in _RANGELESS_READ_TOOLS:
                hint = (
                    "Output was capped at the result limit; use "
                    "access_read_range or access_read_preview to read a "
                    "bounded section."
                )
            else:
                hint = (
                    "Shown content was further truncated to fit the result limit; "
                    "read a smaller line range to see the rest."
                )
        else:
            hint = payload.get("truncation_marker")
        return make_success_envelope(
            trace_ref=trace_ref,
            data=content,
            original_chars=original_chars,
            truncated=char_cut,
            max_chars=max_result_chars,
            lines_returned=payload["lines_returned"],
            total_lines=payload["total_lines"],
            line_truncated=payload["truncated"],
            continuation_hint=hint,
            content_char_truncated=char_cut,
        )

    data = strip_governance_fields(body_text) if isinstance(payload, dict) else body_text
    original_chars = len(data)
    return make_success_envelope(
        trace_ref=trace_ref,
        data=data,
        original_chars=original_chars,
        truncated=original_chars > max_result_chars,
        max_chars=max_result_chars,
    )


def llm_tool_content(result: dict[str, Any]) -> dict[str, Any]:
    """Lean projection of a tool result for the LLM messages array. The model
    sees only decision-relevant fields: status, payload (success), and a compact
    error/reject signal with a structured ``retryable`` hint. Telemetry
    (trace_ref, processing_stage, char counts) and the S1 governance wrapper stay
    in the full result for the log, not re-sent to the model each turn."""
    status = result["status"]
    lean: dict[str, Any] = {"status": status}
    if "data" in result:
        lean["data"] = strip_governance_fields(result["data"])
    for _read_field in (
        "lines_returned", "total_lines", "line_truncated",
        "continuation_hint", "content_char_truncated",
    ):
        if result.get(_read_field) is not None:
            lean[_read_field] = result[_read_field]
    if "error_type" in result:
        lean["error_type"] = result["error_type"]
    if "message" in result:
        lean["message"] = lean_error_message(result["message"])
    if "outcome" in result:
        lean["outcome"] = result["outcome"]
    if "failure_class" in result:
        lean["failure_class"] = result["failure_class"]
    if "terminal_scope" in result:
        lean["terminal_scope"] = result["terminal_scope"]
    if "remediation" in result:
        lean["remediation"] = result["remediation"]
    if status == "rejected":
        lean["retryable"] = False
    elif status == "error":
        lean["retryable"] = result.get("error_type") == ToolErrorType.TOOL_TIMEOUT.value
    return lean
