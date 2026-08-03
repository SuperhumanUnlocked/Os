# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Interaction Observation v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.InteractionObservationV1"
# FilePath: "Gepetto/E3/llmac/contracts/interaction_observation_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The closed multi-turn observation: an ordered assistant/tool step list, each assistant
#   step carrying content, channel, finish, pseudo-call flag and identified normalized calls,
#   each tool step carrying the payload and the call id it answers. Runtime-neutral.
# Version: "0.1.0"
# DocID: "e3-llmac-interaction-observation-v1-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.FcObservationV1", "E3.LlmacContracts.ResponseObservationV1"]
# DependsOn: []
# ---

"""Order is the evidence here, so order is what this contract protects: a tool step answers a
call made in the step immediately before it, and one step may not mint the same call id twice.

Reference resolution is POSITIONAL, which is why uniqueness stops at the step boundary: a later
step reusing an earlier id is unambiguous here and is a statement about the model's chain
control, not a malformed record. Judging it belongs to an evaluator.

Call normalization is `fc_observation_v1`'s and the channel derivation is
`response_observation_v1`'s. What is added here is identity (a call id beside each call) and
succession, which neither single-turn contract needs.

Every refusal is about the RECORD, never about the model: a record this contract rejects was
produced wrong, and nothing can be scored from it.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro

SCHEMA_FIELD = "interaction_observation_schema_version"
SCHEMA_V1 = 1

ROLE_ASSISTANT = "assistant"
ROLE_TOOL = "tool"
ROLES = (ROLE_ASSISTANT, ROLE_TOOL)

OBSERVATION_FIELDS = (SCHEMA_FIELD, "task_kind", "steps")

ASSISTANT_STEP_FIELDS = (
    "role",
    "content",
    "reasoning",
    "carried_by",
    "finish_reason",
    "calls",
    "pseudo_call_in_content",
)
TOOL_STEP_FIELDS = ("role", "responds_to_call_id", "payload")
CALL_FIELDS = ("call_id", "call")

STEP_FIELDS_BY_ROLE = {ROLE_ASSISTANT: ASSISTANT_STEP_FIELDS, ROLE_TOOL: TOOL_STEP_FIELDS}

CARRIED_BY_VALUES = fc.CARRIED_BY_VALUES
CONTENT_BEARING = ro.CONTENT_BEARING


class InteractionObservationError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise InteractionObservationError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _closed(block: dict, permitted: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(block) - set(permitted))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in permitted if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _non_empty_string(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def call(call_id: str, normalized: dict) -> dict:
    """One identified call: the id the runtime minted plus the neutral call it names."""
    return {"call_id": call_id, "call": dict(normalized)}


def assistant_step(
    *,
    finish_reason: str,
    content: str = "",
    reasoning: str = "",
    calls=(),
    pseudo_call_in_content: bool = False,
) -> dict:
    return {
        "role": ROLE_ASSISTANT,
        "content": content,
        "reasoning": reasoning,
        "carried_by": ro.channel_of(content, reasoning),
        "finish_reason": finish_reason,
        "calls": [dict(entry) for entry in calls],
        "pseudo_call_in_content": bool(pseudo_call_in_content),
    }


def tool_step(*, responds_to_call_id: str, payload: dict) -> dict:
    return {
        "role": ROLE_TOOL,
        "responds_to_call_id": responds_to_call_id,
        "payload": dict(payload),
    }


def build(*, task_kind: str, steps) -> dict:
    return {
        SCHEMA_FIELD: SCHEMA_V1,
        "task_kind": task_kind,
        "steps": [dict(step) for step in steps],
    }


def _validate_assistant(step: dict, label: str) -> list:
    for name in ("content", "reasoning"):
        _require(
            isinstance(step[name], str),
            f"{label}.{name} must be a string, got {type(step[name]).__name__}",
        )
    _non_empty_string(step["finish_reason"], f"{label}.finish_reason")
    _require(
        type(step["pseudo_call_in_content"]) is bool,
        f"{label}.pseudo_call_in_content must be a bool, got {step['pseudo_call_in_content']!r}",
    )
    channel = step["carried_by"]
    _require(
        channel in CARRIED_BY_VALUES,
        f"{label}.carried_by must be one of {CARRIED_BY_VALUES}, got {channel!r}",
    )
    implied = ro.channel_of(step["content"], step["reasoning"])
    _require(
        channel == implied,
        f"{label}.carried_by is {channel!r} but the recorded text implies {implied!r}; "
        f"a record that contradicts its own channel is a producer defect",
    )
    entries = step["calls"]
    _require(isinstance(entries, list), f"{label}.calls must be a list")
    ids = []
    for index, entry in enumerate(entries):
        entry_label = f"{label}.calls[{index}]"
        block = _require_mapping(entry, entry_label)
        _closed(block, CALL_FIELDS, entry_label)
        ids.append(_non_empty_string(block["call_id"], f"{entry_label}.call_id"))
        fc.validate_tool_call(block["call"], f"{entry_label}.call")
    return ids


def _validate_tool(step: dict, label: str) -> str:
    _require_mapping(step["payload"], f"{label}.payload")
    return _non_empty_string(step["responds_to_call_id"], f"{label}.responds_to_call_id")


def validate(value: object, label: str = "interaction_observation") -> dict:
    """Shape, order and identity. A record that passes here can be scored; nothing else can."""
    block = _require_mapping(value, label)
    _closed(block, OBSERVATION_FIELDS, label)

    stated = block[SCHEMA_FIELD]
    # Exact int: 1.0 and True both compare equal to 1 and would canonicalize differently.
    _require(
        type(stated) is int and stated == SCHEMA_V1,
        f"{label}.{SCHEMA_FIELD} must be {SCHEMA_V1}, got {stated!r}",
    )
    _non_empty_string(block["task_kind"], f"{label}.task_kind")

    steps = block["steps"]
    _require(isinstance(steps, list) and bool(steps), f"{label}.steps must be a non-empty list")

    previous_ids: list[str] = []
    for index, step in enumerate(steps):
        step_label = f"{label}.steps[{index}]"
        current = _require_mapping(step, step_label)
        role = current.get("role")
        _require(role in ROLES, f"{step_label}.role must be one of {ROLES}, got {role!r}")
        _closed(current, STEP_FIELDS_BY_ROLE[role], step_label)

        if role == ROLE_ASSISTANT:
            ids = _validate_assistant(current, step_label)
            _require(
                len(set(ids)) == len(ids),
                f"{step_label} mints the same call id twice: {ids}; within one step an id "
                f"must name one call or a tool result cannot say which it answers",
            )
            previous_ids = ids
            continue

        answered = _validate_tool(current, step_label)
        _require(
            index > 0 and steps[index - 1].get("role") == ROLE_ASSISTANT,
            f"{step_label} is a tool step whose predecessor is not an assistant step; "
            f"a tool result answers the call made immediately before it",
        )
        _require(
            answered in previous_ids,
            f"{step_label}.responds_to_call_id {answered!r} is not a call made in the "
            f"immediately preceding step (which made {previous_ids or 'no call'})",
        )
        previous_ids = []
    return block


def _observe_step(step: dict) -> dict:
    if step["role"] == ROLE_TOOL:
        return {
            "role": ROLE_TOOL,
            "responds_to_call_id": step["responds_to_call_id"],
            "payload": dict(step["payload"]),
        }
    calls = [{"call_id": entry["call_id"], "call": dict(entry["call"])} for entry in step["calls"]]
    return {
        "role": ROLE_ASSISTANT,
        "content": step["content"],
        "reasoning_present": bool(step["reasoning"].strip()),
        "carried_by": step["carried_by"],
        "finish_reason": step["finish_reason"],
        "calls": calls,
        "call_count": len(calls),
        "pseudo_call_in_content": step["pseudo_call_in_content"],
    }


def observe(value: object, label: str = "interaction_observation") -> dict:
    """The neutral view an evaluator sees. Reasoning TEXT does not survive; its presence does."""
    block = validate(value, label)
    return {
        "task_kind": block["task_kind"],
        "schema_version": block[SCHEMA_FIELD],
        "steps": [_observe_step(step) for step in block["steps"]],
        "step_roles": [step["role"] for step in block["steps"]],
    }
