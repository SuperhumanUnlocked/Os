# ---
# Header_Standard: "V1.4"
# Title: "LLMAC FC Observation v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.FcObservationV1"
# FilePath: "Gepetto/E3/llmac/contracts/fc_observation_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The versioned persisted FC probe-result payload and its runtime-neutral observation.
#   Legacy records carry no schema version and no call detail; v2 persists normalized
#   name/arguments so an evaluator can judge the actual call instead of its count.
# Version: "0.1.0"
# DocID: "7a4e1c05b93d6f28a1c07e4b52d9f836c0b71ae4d93526f8b0a1c74e6d2f9083"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""One representation, three consumers: the producer writes it, persistence validates it,
the evaluator reads it. Legacy records are readable but say less — the difference is the
version, never a reinterpretation of what an old record meant.
"""

from __future__ import annotations

SCHEMA_FIELD = "probe_result_schema_version"
SCHEMA_V2 = 2
LEGACY_V1 = 1

# What a legacy record can say. `tool_calls_present`/`_count` answer "was there a call",
# never "which call" — that is the whole reason v2 exists.
LEGACY_REQUIRED = ("probe_id", "carried_by", "finish_reason")
V2_REQUIRED = LEGACY_REQUIRED + (SCHEMA_FIELD, "kind", "tool_calls")

CARRIED_BY_CONTENT = "content"
CARRIED_BY_REASONING = "reasoning"
CARRIED_BY_BOTH = "both"
CARRIED_BY_NEITHER = "neither"
# Mandatory observation metadata, not a pass criterion. All four are legal observations.
CARRIED_BY_VALUES = (CARRIED_BY_BOTH, CARRIED_BY_CONTENT, CARRIED_BY_NEITHER, CARRIED_BY_REASONING)
# A negative probe must have answered in words; `neither` means nothing was said at all.
CARRIED_BY_ANSWERED = (CARRIED_BY_BOTH, CARRIED_BY_CONTENT, CARRIED_BY_REASONING)

KIND_POSITIVE = "positive"
KIND_NEGATIVE = "negative"
PROBE_KINDS = (KIND_NEGATIVE, KIND_POSITIVE)

TOOL_CALL_FIELDS = ("call_status", "name", "arguments", "raw")

# A call the runtime made and we could not fully read is still evidence of what it did.
# The status says which part failed, so an evaluator can fail the right criterion instead
# of discarding the record.
CALL_VALID = "VALID"
CALL_NAME_MISSING = "NAME_MISSING"
CALL_ARGUMENTS_MISSING = "ARGUMENTS_MISSING"
CALL_ARGUMENTS_UNPARSED = "ARGUMENTS_UNPARSED"
CALL_MALFORMED_SHAPE = "MALFORMED_SHAPE"
CALL_STATUSES = (
    CALL_ARGUMENTS_MISSING,
    CALL_ARGUMENTS_UNPARSED,
    CALL_MALFORMED_SHAPE,
    CALL_NAME_MISSING,
    CALL_VALID,
)
# Which criterion a status defeats: an unnamed call cannot be judged on its arguments.
NAME_DEFECTS = (CALL_NAME_MISSING, CALL_MALFORMED_SHAPE)
ARGUMENT_DEFECTS = (CALL_ARGUMENTS_MISSING, CALL_ARGUMENTS_UNPARSED)


class FcObservationError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise FcObservationError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def schema_version(probe_result: object) -> int:
    """Absent means legacy: a record written before call detail was persisted."""
    block = _require_mapping(probe_result, "probe_result")
    stated = block.get(SCHEMA_FIELD)
    if stated is None:
        return LEGACY_V1
    # Exact int: 2.0 and True both compare equal to 2 and would canonicalize differently.
    _require(
        type(stated) is int and stated == SCHEMA_V2,
        f"{SCHEMA_FIELD} must be {SCHEMA_V2} when present, got {stated!r}",
    )
    return SCHEMA_V2


def validate_tool_call(value: object, label: str) -> dict:
    """One normalized call: what the runtime chose, plus how completely we could read it."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(TOOL_CALL_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in TOOL_CALL_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")

    status = block["call_status"]
    _require(
        status in CALL_STATUSES,
        f"{label}.call_status must be one of {CALL_STATUSES}, got {status!r}",
    )
    _require(isinstance(block["name"], str), f"{label}.name must be a string, got {block['name']!r}")
    arguments = _require_mapping(block["arguments"], f"{label}.arguments")
    for key in sorted(arguments):
        _require(isinstance(key, str), f"{label}.arguments key must be a string, got {key!r}")

    # Each status is a complete claim about what could be read; a record that says one
    # thing and shows another is a producer defect, not evidence.
    named = bool(block["name"].strip())
    empty_arguments = not arguments
    raw = block["raw"]
    has_raw = isinstance(raw, str) and bool(raw)

    if status == CALL_VALID:
        _require(named, f"{label}.name must be non-empty for call_status {CALL_VALID}")
        _require(raw is None, f"{label}.raw must be null for call_status {CALL_VALID}, got {raw!r}")
    elif status == CALL_NAME_MISSING:
        _require(not named, f"{label}.call_status {status} contradicts name {block['name']!r}")
        _require(empty_arguments, f"{label}.arguments must be empty for call_status {status}")
        _require(raw is None, f"{label}.raw must be null for call_status {status}, got {raw!r}")
    elif status == CALL_ARGUMENTS_MISSING:
        _require(named, f"{label}.name must be non-empty for call_status {status}")
        _require(empty_arguments, f"{label}.arguments must be empty for call_status {status}")
        _require(raw is None, f"{label}.raw must be null for call_status {status}, got {raw!r}")
    elif status == CALL_ARGUMENTS_UNPARSED:
        _require(named, f"{label}.name must be non-empty for call_status {status}")
        _require(empty_arguments, f"{label}.arguments must be empty for call_status {status}")
        _require(has_raw, f"{label}.raw must carry the unparsed text for call_status {status}")
    else:  # CALL_MALFORMED_SHAPE
        _require(not named, f"{label}.call_status {status} contradicts name {block['name']!r}")
        _require(empty_arguments, f"{label}.arguments must be empty for call_status {status}")
        _require(has_raw, f"{label}.raw must carry the unreadable call for call_status {status}")
    return block


def tool_call(name="", arguments=None, call_status=CALL_VALID, raw=None) -> dict:
    """Authoring helper so producer and tests build the one shape."""
    return {
        "call_status": call_status,
        "name": name,
        "arguments": dict(arguments or {}),
        "raw": raw,
    }


def validate_probe_result(value: object, label: str = "probe_result") -> dict:
    """Both versions validate here; only v2 is required to carry call detail."""
    block = _require_mapping(value, label)
    version = schema_version(block)
    required = V2_REQUIRED if version == SCHEMA_V2 else LEGACY_REQUIRED
    missing = [name for name in required if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        block["carried_by"] in CARRIED_BY_VALUES,
        f"{label}.carried_by must be one of {CARRIED_BY_VALUES}, got {block['carried_by']!r}",
    )
    if version == SCHEMA_V2:
        _require(
            block["kind"] in PROBE_KINDS,
            f"{label}.kind must be one of {PROBE_KINDS}, got {block['kind']!r}",
        )
        calls = block["tool_calls"]
        _require(isinstance(calls, list), f"{label}.tool_calls must be a list")
        for index, call in enumerate(calls):
            validate_tool_call(call, f"{label}.tool_calls[{index}]")
        stated = block.get("tool_calls_count")
        if stated is not None:
            _require(
                stated == len(calls),
                f"{label}.tool_calls_count {stated!r} disagrees with {len(calls)} recorded call(s)",
            )
    return block


def normalize_tool_calls(raw) -> list:
    """OpenAI-shaped calls to the neutral form, classified rather than discarded.

    Arguments arrive as a JSON string on the wire and as a mapping in tests. Nothing is
    guessed: what could not be read is recorded verbatim under `raw` with a status.
    """
    import json

    normalized = []
    for call in raw or ():
        if not isinstance(call, dict):
            normalized.append(tool_call(call_status=CALL_MALFORMED_SHAPE, raw=repr(call)))
            continue
        # A flattened {name, arguments} is deliberately supported; anything with neither a
        # function block nor a top-level name is a shape we cannot read at all.
        if "function" not in call and "name" not in call:
            normalized.append(tool_call(call_status=CALL_MALFORMED_SHAPE, raw=repr(call)))
            continue
        function = call.get("function", call)
        if not isinstance(function, dict):
            normalized.append(tool_call(call_status=CALL_MALFORMED_SHAPE, raw=repr(function)))
            continue

        name = function.get("name")
        name = name if isinstance(name, str) else ""
        if not name.strip():
            normalized.append(tool_call(call_status=CALL_NAME_MISSING))
            continue

        if "arguments" not in function or function["arguments"] is None:
            normalized.append(tool_call(name, call_status=CALL_ARGUMENTS_MISSING))
            continue
        arguments = function["arguments"]
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                normalized.append(
                    tool_call(name, call_status=CALL_ARGUMENTS_UNPARSED, raw=function["arguments"])
                )
                continue
        if not isinstance(arguments, dict):
            normalized.append(
                tool_call(name, call_status=CALL_ARGUMENTS_UNPARSED, raw=repr(function["arguments"]))
            )
            continue
        normalized.append(tool_call(name, arguments))
    return normalized


def observe(probe_result: object, label: str = "probe_result") -> dict:
    """The runtime-neutral input the evaluator sees. Nothing runtime-specific survives here.

    `call_detail_available` is the honest discriminator: a legacy record knows a call
    happened and cannot say which, so an evaluator must not treat it as a match or a miss.
    """
    block = validate_probe_result(probe_result, label)
    version = schema_version(block)
    if version == SCHEMA_V2:
        calls = [dict(call) for call in block["tool_calls"]]
        available = True
    else:
        calls = []
        available = False
    count = block.get("tool_calls_count")
    present = block.get("tool_calls_present")
    if version == SCHEMA_V2:
        count = len(calls)
        present = bool(calls)
    return {
        "probe_id": block["probe_id"],
        "kind": block.get("kind"),
        "schema_version": version,
        "carried_by": block["carried_by"],
        "finish_reason": block["finish_reason"],
        "tool_calls": calls,
        "tool_calls_present": bool(present),
        "tool_calls_count": count if isinstance(count, int) else len(calls),
        "pseudo_call_in_content": bool(block.get("pseudo_call_in_content", False)),
        "call_detail_available": available,
    }


def observations(probe_results, label: str = "probe_results") -> list:
    _require(isinstance(probe_results, (list, tuple)), f"{label} must be a list")
    return [observe(entry, f"{label}[{index}]") for index, entry in enumerate(probe_results)]
