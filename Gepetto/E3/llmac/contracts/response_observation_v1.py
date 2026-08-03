# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Response Observation v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ResponseObservationV1"
# FilePath: "Gepetto/E3/llmac/contracts/response_observation_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The closed single-turn response observation: content, the reasoning channel, normalized
#   tool calls, finish reason and the pseudo-call flag. Runtime-neutral; the channel label
#   is validated against the two text fields, so a record cannot claim a channel it has not.
# Version: "0.1.0"
# DocID: "e3-llmac-response-observation-v1-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.FcObservationV1"]
# DependsOn: []
# ---

"""One turn, one response, enough evidence to judge it without a judge. The call and channel
vocabularies are `fc_observation_v1`'s -- reused, never restated, because a second spelling of
`carried_by` or `call_status` would be a second truth about the same wire shape.

What this owns that `fc_observation_v1` does not is the CONTENT of the answer and the
consistency of the channel label with it: an FC probe asks whether a call happened, these
sentinels ask what the model said and in which channel it said it.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc

SCHEMA_FIELD = "response_observation_schema_version"
SCHEMA_V1 = 1

OBSERVATION_FIELDS = (
    SCHEMA_FIELD,
    "task_kind",
    "content",
    "reasoning",
    "carried_by",
    "finish_reason",
    "tool_calls",
    "pseudo_call_in_content",
)

# Reused from the FC contract rather than redeclared. `CARRIED_BY_VALUES` is the closed set
# of channel labels; the four constants are the members this module reasons about.
CARRIED_BY_VALUES = fc.CARRIED_BY_VALUES
CONTENT_BEARING = (fc.CARRIED_BY_CONTENT, fc.CARRIED_BY_BOTH)


class ResponseObservationError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ResponseObservationError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def channel_of(content: object, reasoning: object) -> str:
    """The one channel label these two texts imply. Derivation, not preference."""
    said = bool((content or "").strip())
    thought = bool((reasoning or "").strip())
    if said and thought:
        return fc.CARRIED_BY_BOTH
    if said:
        return fc.CARRIED_BY_CONTENT
    if thought:
        return fc.CARRIED_BY_REASONING
    return fc.CARRIED_BY_NEITHER


def build(
    *,
    task_kind: str,
    content: str = "",
    reasoning: str = "",
    finish_reason: str,
    tool_calls=(),
    pseudo_call_in_content: bool = False,
) -> dict:
    """Authoring helper so a producer and a test build the one shape. Derives the channel."""
    return {
        SCHEMA_FIELD: SCHEMA_V1,
        "task_kind": task_kind,
        "content": content,
        "reasoning": reasoning,
        "carried_by": channel_of(content, reasoning),
        "finish_reason": finish_reason,
        "tool_calls": [dict(call) for call in tool_calls],
        "pseudo_call_in_content": bool(pseudo_call_in_content),
    }


def validate(value: object, label: str = "response_observation") -> dict:
    """Closed: an unknown field is a producer defect, never something to ignore."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(OBSERVATION_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in OBSERVATION_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")

    stated = block[SCHEMA_FIELD]
    # Exact int: 1.0 and True both compare equal to 1 and would canonicalize differently.
    _require(
        type(stated) is int and stated == SCHEMA_V1,
        f"{label}.{SCHEMA_FIELD} must be {SCHEMA_V1}, got {stated!r}",
    )
    _require(
        isinstance(block["task_kind"], str) and bool(block["task_kind"].strip()),
        f"{label}.task_kind must be a non-empty string, got {block['task_kind']!r}",
    )
    for name in ("content", "reasoning"):
        _require(
            isinstance(block[name], str),
            f"{label}.{name} must be a string, got {type(block[name]).__name__}",
        )
    _require(
        isinstance(block["finish_reason"], str) and bool(block["finish_reason"].strip()),
        f"{label}.finish_reason must be a non-empty string, got {block['finish_reason']!r}",
    )
    _require(
        type(block["pseudo_call_in_content"]) is bool,
        f"{label}.pseudo_call_in_content must be a bool, got {block['pseudo_call_in_content']!r}",
    )

    calls = block["tool_calls"]
    _require(isinstance(calls, list), f"{label}.tool_calls must be a list")
    for index, call in enumerate(calls):
        fc.validate_tool_call(call, f"{label}.tool_calls[{index}]")

    channel = block["carried_by"]
    _require(
        channel in CARRIED_BY_VALUES,
        f"{label}.carried_by must be one of {CARRIED_BY_VALUES}, got {channel!r}",
    )
    implied = channel_of(block["content"], block["reasoning"])
    _require(
        channel == implied,
        f"{label}.carried_by is {channel!r} but the recorded text implies {implied!r}; "
        f"a record that contradicts its own channel is a producer defect",
    )
    return block


def observe(value: object, label: str = "response_observation") -> dict:
    """The neutral view an evaluator sees. Reasoning TEXT does not survive -- a channel
    sentinel judges that reasoning stayed in its channel, never what it said."""
    block = validate(value, label)
    calls = [dict(call) for call in block["tool_calls"]]
    return {
        "task_kind": block["task_kind"],
        "schema_version": block[SCHEMA_FIELD],
        "content": block["content"],
        "reasoning_present": bool(block["reasoning"].strip()),
        "carried_by": block["carried_by"],
        "finish_reason": block["finish_reason"],
        "tool_calls": calls,
        "tool_calls_present": bool(calls),
        "tool_calls_count": len(calls),
        "pseudo_call_in_content": block["pseudo_call_in_content"],
    }
