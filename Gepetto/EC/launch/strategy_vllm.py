# ---
# Header_Standard: "V1.4"
# Title: "EC Launch vLLM Strategy"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.StrategyVllm"
# FilePath: "Gepetto/EC/launch/strategy_vllm.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The vLLM rendering strategy: flag convention, boolean forms, structured serialization,
#   entrypoint grammar and the bind origin, plus the classification of every plan axis.
#   Refuses whatever it cannot render; drops nothing. stdlib-only.
# DocID: "feac90dd9666b3b686f6a449c0719663726856729ade9e3b5482a71dd08f5cf1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.Plan"]
# DependsOn: []
# ---

"""One flag convention, one boolean rule, one serialization — stated once and applied to
every knob, so a parameter is either rendered by a written rule or refused by name.
"""

from __future__ import annotations

import json

from . import plan as pl

RUNTIME_FAMILY = "vllm"

# The serve subcommand is the launch; a mode that means "not a serve" cannot use it.
LAUNCH_MODES = ("served", "custom_image")
# Named so the refusal points at the slice that owns it rather than reading as unknown.
LAUNCH_MODE_AUTO_DEPLOY = "auto_deploy"

ENTRYPOINT = ("vllm", "serve")
REVISION_FLAG = "--revision"
HOST_FLAG = "--host"
PORT_FLAG = "--port"
SERVED_NAME_FLAG = "--served-model-name"

ARTIFACT_SCHEME = "hf"

# Roles a supplier's schema owns outright. A registry that can name the native flag wins;
# where it cannot, the token is stated here, and an unlisted role is refused.
FIRST_CLASS_TOKENS = {
    "context_cap": "--max-model-len",
    "tensor_parallel_size": "--tensor-parallel-size",
    "pipeline_parallel_size": "--pipeline-parallel-size",
    "data_parallel_size": "--data-parallel-size",
    "backend": "--moe-backend",
}
# Roles that reach the strategy and legitimately emit nothing: the serve subcommand already
# is the execution mode, and stating it twice would be a second source of truth.
FIRST_CLASS_SILENT = ("execution_mode",)
# A cap the model itself decides is not a flag; passing the literal would be a wrong number.
CONTEXT_CAP_MODEL_DEFAULT = "model_default"

REASONING_AXIS = "reasoning_parser"
TOOL_CALL_AXIS = "tool_call_parser"
PARSER_FLAGS = {
    REASONING_AXIS: "--reasoning-parser",
    TOOL_CALL_AXIS: "--tool-call-parser",
}
PARSER_PLUGIN_FLAGS = {REASONING_AXIS: "--reasoning-parser-plugin"}
AUTOMATIC_TOOL_CHOICE_FLAG = "--enable-auto-tool-choice"

# vLLM reads its process-boundary booleans as 1/0; this is a family rule, not a plan rule.
ENVIRONMENT_TRUE = "1"
ENVIRONMENT_FALSE = "0"

CLASS_RENDERED = "RENDERED"
CLASS_PROVENANCE_ONLY = "PROVENANCE_ONLY"
CLASS_READINESS_ONLY = "READINESS_ONLY"
CLASS_NOT_APPLICABLE = "NOT_APPLICABLE"
AXIS_CLASSES = (CLASS_NOT_APPLICABLE, CLASS_PROVENANCE_ONLY, CLASS_READINESS_ONLY, CLASS_RENDERED)

# D-18. Every axis that crosses the supplier boundary, classified exactly once. RENDERED
# contributes at least one argv or environment entry; PROVENANCE_ONLY is carried onward
# untouched; READINESS_ONLY is how the runtime is reached after it starts;
# NOT_APPLICABLE crosses the boundary and contributes nothing to this family's command.
AXIS_CLASSIFICATION = {
    "runtime_family": CLASS_NOT_APPLICABLE,
    "launch_mode": CLASS_NOT_APPLICABLE,
    "artifact": CLASS_RENDERED,
    "bind_host": CLASS_RENDERED,
    "bind_port": CLASS_RENDERED,
    "served_model_name": CLASS_RENDERED,
    "parameters": CLASS_RENDERED,
    "environment": CLASS_RENDERED,
    "secret_bindings": CLASS_PROVENANCE_ONLY,
    "parser_axes": CLASS_RENDERED,
    "first_class": CLASS_RENDERED,
    "readiness": CLASS_READINESS_ONLY,
}


class StrategyError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategyError(message)


def classified_axes() -> tuple:
    return tuple(sorted(AXIS_CLASSIFICATION))


def flag_token(entry) -> str:
    """Convention first, override second — and the override is copied verbatim."""
    if entry.flag_token_override is not None:
        return entry.flag_token_override
    return "--" + entry.native_name.replace("_", "-")


def canonical_structured(value: object) -> str:
    """One serialization for every structured argv value, byte-stable across processes."""
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StrategyError(f"structured value is not canonically serializable: {exc}") from exc


def _scalar(entry) -> str:
    value = entry.value
    if entry.value_shape == pl.SHAPE_STRUCTURED:
        return canonical_structured(value)
    _require(
        isinstance(value, (str, int, float)) and not isinstance(value, bool),
        f"parameter {entry.key} carries a {type(value).__name__} this strategy cannot render "
        f"as a {entry.value_shape} value",
    )
    return str(value)


def _render_boolean(entry, argv: list) -> None:
    value = entry.value
    _require(
        isinstance(value, bool),
        f"parameter {entry.key} is a {pl.SHAPE_BOOLEAN} but carries {value!r}",
    )
    form = entry.boolean_render or pl.BOOLEAN_OMIT_IF_FALSE
    token = flag_token(entry)
    if form == pl.BOOLEAN_OMIT_IF_FALSE:
        if value:
            argv.append(token)
        return
    if form == pl.BOOLEAN_WITH_VALUE:
        argv.extend([token, "true" if value else "false"])
        return
    if form == pl.BOOLEAN_PAIRED_FLAGS:
        argv.append(token if value else entry.negative_flag_token)
        return
    raise StrategyError(
        f"parameter {entry.key} declares boolean form {form!r}, which this strategy has no "
        f"rule for; the forms are {pl.BOOLEAN_RENDERS}"
    )


def _render_environment_parameter(entry, environment: dict) -> None:
    value = entry.value
    if entry.value_shape == pl.SHAPE_BOOLEAN:
        _require(
            isinstance(value, bool),
            f"parameter {entry.key} is a {pl.SHAPE_BOOLEAN} but carries {value!r}",
        )
        environment[entry.environment_name] = ENVIRONMENT_TRUE if value else ENVIRONMENT_FALSE
        return
    if entry.value_shape == pl.SHAPE_STRUCTURED:
        environment[entry.environment_name] = canonical_structured(value)
        return
    _require(
        isinstance(value, (str, int, float)) and not isinstance(value, bool),
        f"parameter {entry.key} carries a {type(value).__name__} this strategy cannot render "
        f"onto {pl.SURFACE_ENVIRONMENT}",
    )
    environment[entry.environment_name] = str(value)


def _render_parameters(plan, argv: list, environment: dict) -> None:
    """Sorted by key so one plan renders one argv, every time."""
    for entry in sorted(plan.parameters, key=lambda item: item.key):
        _require(
            entry.key.split(".", 1)[0] == RUNTIME_FAMILY,
            f"parameter {entry.key} belongs to another runtime family; this strategy renders "
            f"{RUNTIME_FAMILY} only and refuses rather than dropping it",
        )
        if entry.surface == pl.SURFACE_ENVIRONMENT:
            _render_environment_parameter(entry, environment)
            continue
        if entry.value_shape == pl.SHAPE_BOOLEAN:
            _render_boolean(entry, argv)
            continue
        argv.extend([flag_token(entry), _scalar(entry)])


def _render_first_class(plan, argv: list) -> None:
    for entry in sorted(plan.first_class, key=lambda item: item.role):
        if entry.role in FIRST_CLASS_SILENT:
            continue
        if entry.role == "context_cap" and entry.value == CONTEXT_CAP_MODEL_DEFAULT:
            continue
        token = FIRST_CLASS_TOKENS.get(entry.role)
        if token is None and entry.native_name is not None:
            token = "--" + entry.native_name.replace("_", "-")
        _require(
            token is not None,
            f"first-class role {entry.role!r} has no {RUNTIME_FAMILY} flag and its supplier "
            f"named none; refused rather than dropped",
        )
        _require(
            isinstance(entry.value, (str, int, float)) and not isinstance(entry.value, bool),
            f"first-class role {entry.role!r} carries a {type(entry.value).__name__} this "
            f"strategy cannot render",
        )
        argv.extend([token, str(entry.value)])


def _render_parser_axes(plan, argv: list) -> None:
    for axis in sorted(plan.parser_axes, key=lambda item: item.axis):
        _require(
            axis.axis in PARSER_FLAGS,
            f"parser axis {axis.axis!r} has no {RUNTIME_FAMILY} flag; refused rather than dropped",
        )
        if axis.mode == pl.MODE_DISABLED:
            _require(
                axis.automatic_tool_choice != pl.TOOL_CHOICE_ENABLED,
                f"parser axis {axis.axis} is {pl.MODE_DISABLED} but asks for automatic tool "
                f"choice, which needs a parser",
            )
            continue
        if axis.mode == pl.MODE_PLUGIN:
            plugin_flag = PARSER_PLUGIN_FLAGS.get(axis.axis)
            _require(
                plugin_flag is not None,
                f"parser axis {axis.axis} is {pl.MODE_PLUGIN}, for which {RUNTIME_FAMILY} has "
                f"no registration flag on this axis",
            )
            argv.extend([plugin_flag, axis.plugin_path])
        argv.extend([PARSER_FLAGS[axis.axis], axis.parser_id])
        if axis.automatic_tool_choice == pl.TOOL_CHOICE_ENABLED:
            argv.append(AUTOMATIC_TOOL_CHOICE_FLAG)


def render(plan) -> dict:
    """Plan in, argv/environment out. Nothing is read from the readiness endpoint."""
    _require(
        isinstance(plan, pl.RenderPlan),
        f"plan must be a RenderPlan, got {type(plan).__name__}",
    )
    _require(
        plan.runtime_family == RUNTIME_FAMILY,
        f"this strategy renders {RUNTIME_FAMILY} only, got {plan.runtime_family!r}",
    )
    _require(
        plan.launch_mode != LAUNCH_MODE_AUTO_DEPLOY,
        f"launch_mode {LAUNCH_MODE_AUTO_DEPLOY} renders a generated configuration, not a "
        f"command; the artifact surface that carries one is not part of this slice",
    )
    _require(
        plan.launch_mode in LAUNCH_MODES,
        f"launch_mode must be one of {LAUNCH_MODES}, got {plan.launch_mode!r}",
    )
    _require(
        plan.artifact.scheme == ARTIFACT_SCHEME,
        f"artifact scheme {plan.artifact.scheme!r} is not renderable; {RUNTIME_FAMILY} takes a "
        f"{ARTIFACT_SCHEME!r} repository reference",
    )

    argv = [*ENTRYPOINT, plan.artifact.model_ref]
    entrypoint_len = len(argv)
    argv.extend([REVISION_FLAG, plan.artifact.revision])
    # The bind origin and nothing else: the endpoint is where a client goes afterwards.
    argv.extend([HOST_FLAG, plan.bind_host, PORT_FLAG, str(plan.bind_port)])
    if plan.served_model_name is not None:
        argv.extend([SERVED_NAME_FLAG, plan.served_model_name])

    environment = {entry.name: entry.value for entry in plan.environment}
    _render_first_class(plan, argv)
    _render_parser_axes(plan, argv)
    _render_parameters(plan, argv, environment)
    return {
        "argv": tuple(argv),
        "entrypoint_len": entrypoint_len,
        "environment": dict(sorted(environment.items())),
        "secret_bindings": tuple(plan.secret_bindings),
    }
