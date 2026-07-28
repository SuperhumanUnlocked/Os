# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Parser Configuration v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ParserConfigV1"
# FilePath: "Gepetto/E3/llmac/contracts/parser_config_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Parser Configuration v1: two independent parser axes, each DISABLED, BUILTIN or
#   PLUGIN, with automatic tool choice on the tool axis alone. Replaces the retired
#   singular parser field of Technical Configuration.
# Version: "0.1.0"
# DocID: "d585073806d76a593a2273c833f6585123f64f90f7013f6d5c7ed238e50eb12b"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Two independent axes. A runtime can reason without tool-calling and tool-call without
reasoning, and a plugin may serve either one alone, so a single token could only ever
describe one of them honestly.
"""

from __future__ import annotations

import re
from types import MappingProxyType


class ParserConfigError(ValueError):
    pass


MODE_BUILTIN = "BUILTIN"
MODE_DISABLED = "DISABLED"
MODE_PLUGIN = "PLUGIN"
PARSER_MODES = (MODE_BUILTIN, MODE_DISABLED, MODE_PLUGIN)

TOOL_CHOICE_DISABLED = "DISABLED"
TOOL_CHOICE_ENABLED = "ENABLED"
AUTOMATIC_TOOL_CHOICES = (TOOL_CHOICE_DISABLED, TOOL_CHOICE_ENABLED)

REASONING_AXIS = "reasoning_parser"
TOOL_CALL_AXIS = "tool_call_parser"
PARSER_AXES = (REASONING_AXIS, TOOL_CALL_AXIS)
PARSER_CONFIG_FIELDS = PARSER_AXES

AXIS_FIELDS = ("mode", "parser_id", "plugin_artifact_ref")
TOOL_CHOICE_FIELD = "automatic_tool_choice"
# Automatic tool choice belongs to the tool axis alone — a reasoning parser has nothing to
# choose — so the two axes carry different exact field sets rather than a shared one.
FIELDS_BY_AXIS = MappingProxyType({
    REASONING_AXIS: AXIS_FIELDS,
    TOOL_CALL_AXIS: AXIS_FIELDS + (TOOL_CHOICE_FIELD,),
})

# Refused with a pointer rather than a bare "unknown field": a draft written against the
# singular shape must fail loudly, never half-validate into one axis.
RETIRED_SINGULAR_FIELD = "parser"
RETIRED_MESSAGE = (
    f"the singular {RETIRED_SINGULAR_FIELD!r} field is retired and has no alias; state "
    f"both axes explicitly in parser_config {PARSER_AXES}"
)

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
# Restricted opaque reference token; consumers must never execute or implicitly dereference it.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ParserConfigError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_token(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_TOKEN_RE.fullmatch(value)),
        f"{label} must be a strict token, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_reference(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_REFERENCE_RE.fullmatch(value)),
        f"{label} must be a strict non-executable reference, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_null(value: object, label: str, because: str) -> None:
    _require(value is None, f"{label} must be null {because}, got {value!r}")


def validate_parser_axis(value: object, axis: str, label: str = "") -> dict:
    """One axis. Mode decides exactly which of the two identity fields must be present."""
    _require(axis in PARSER_AXES, f"parser axis must be one of {PARSER_AXES}, got {axis!r}")
    label = label or axis
    block = _require_mapping(value, label)
    _require_exact_fields(block, FIELDS_BY_AXIS[axis], label)

    mode = block["mode"]
    _require(mode in PARSER_MODES, f"{label}.mode must be one of {PARSER_MODES}, got {mode!r}")

    if mode == MODE_DISABLED:
        _require_null(block["parser_id"], f"{label}.parser_id", "when mode is DISABLED")
        _require_null(block["plugin_artifact_ref"], f"{label}.plugin_artifact_ref", "when mode is DISABLED")
    else:
        _require_token(block["parser_id"], f"{label}.parser_id")
        if mode == MODE_PLUGIN:
            _require_reference(block["plugin_artifact_ref"], f"{label}.plugin_artifact_ref")
        else:
            _require_null(
                block["plugin_artifact_ref"],
                f"{label}.plugin_artifact_ref",
                "when mode is BUILTIN; a builtin parser ships inside the runtime image",
            )

    if TOOL_CHOICE_FIELD in FIELDS_BY_AXIS[axis]:
        choice = block[TOOL_CHOICE_FIELD]
        _require(
            choice in AUTOMATIC_TOOL_CHOICES,
            f"{label}.{TOOL_CHOICE_FIELD} must be one of {AUTOMATIC_TOOL_CHOICES}, got {choice!r}",
        )
        _require(
            choice == TOOL_CHOICE_DISABLED or mode != MODE_DISABLED,
            f"{label}.{TOOL_CHOICE_FIELD} {TOOL_CHOICE_ENABLED} requires a tool-call parser, "
            f"but {label}.mode is {MODE_DISABLED}",
        )
    return block


def validate_parser_config(value: object, label: str = "parser_config") -> dict:
    """Both axes, always both present. An absent axis would read as an undeclared one."""
    block = _require_mapping(value, label)
    _require(RETIRED_SINGULAR_FIELD not in block, f"{label}: {RETIRED_MESSAGE}")
    _require_exact_fields(block, PARSER_CONFIG_FIELDS, label)
    for axis in PARSER_AXES:
        validate_parser_axis(block[axis], axis, f"{label}.{axis}")
    return block


def active_parser_id(axis_block: dict) -> str | None:
    """What a start requests on this axis, or None when the axis is off."""
    return None if axis_block["mode"] == MODE_DISABLED else axis_block["parser_id"]
