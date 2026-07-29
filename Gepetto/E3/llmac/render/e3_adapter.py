# ---
# Header_Standard: "V1.4"
# Title: "LLMAC E3 Render Adapter"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacRender.E3Adapter"
# FilePath: "Gepetto/E3/llmac/render/e3_adapter.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Profile Record v1 + Resolved Launch Descriptor v1 + Target Definitions -> RenderPlan.
#   The first deliberate E3 -> EC import: every E3 name stops here and only neutral plan
#   data crosses. Refuses a descriptor with no bind origin; derives none from the endpoint.
# DocID: "1e884aad4cafa2b144189ecfa97d7e646486168a7a01f6d7e516d2744cf5ac07"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.Targets", "E3.LlmacContracts.SubjectPrimitives", "Gepetto.EC.Launch.Plan"]
# DependsOn: []
# ---

"""Both records certify before a single field is read, so a plan is never built from a
configuration that would not have validated. The identity grammar is parsed here, once,
by its owner — the instrument on the other side never learns one.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    parse_artifact_identity,
)
from Gepetto.EC.launch import plan as pl


class RenderAdapterError(ValueError):
    pass


# Roles the schema owns as first-class fields, and where each one's value lives. Parallelism
# is stated per member: a supplier that sent only the registered role would drop two values.
FIRST_CLASS_SOURCES = (
    ("context_cap", ("context_cap",)),
    ("execution_mode", ("execution_mode",)),
    ("backend", ("backend",)),
    ("tensor_parallel_size", ("parallelism", "tensor_parallel_size")),
    ("pipeline_parallel_size", ("parallelism", "pipeline_parallel_size")),
    ("data_parallel_size", ("parallelism", "data_parallel_size")),
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RenderAdapterError(message)


def _native_name_for(role: str, family: str) -> str | None:
    """What the registry can name for this family, or nothing — the strategy decides then."""
    for key in targets.keys():
        definition = targets.definition(key)
        if definition.semantic_role == role and key.split(".", 1)[0] == family:
            return definition.native_name
    return None


def _artifact(config: dict) -> pl.ArtifactIdentity:
    identity = config["model_binding"]["artifact_identity"]
    try:
        parts = parse_artifact_identity(identity)
    except PrimitiveValidationError as exc:
        raise RenderAdapterError(f"model_binding.artifact_identity is unusable: {exc}") from exc
    return pl.ArtifactIdentity(
        scheme=parts["scheme"], model_ref=parts["location"], revision=parts["revision"]
    )


def _parameters(config: dict) -> tuple:
    """A RUNTIME_DEFAULT parameter is the runtime's own value, so nothing is sent for it —
    the same silence an absent parameter produces."""
    entries = []
    for key in sorted(config["parameters"]):
        stated = config["parameters"][key]
        if stated["mode"] != pf.MODE_EXPLICIT:
            continue
        try:
            definition = targets.require_free_profile_parameter(key)
        except targets.TargetContractError as exc:
            raise RenderAdapterError(f"parameter {key} is not renderable: {exc}") from exc
        _require(
            definition.render_target in pl.SURFACES,
            f"parameter {key} renders onto {definition.render_target!r}, which is not a "
            f"surface this adapter can send",
        )
        entries.append(
            pl.ParameterEntry(
                key=key,
                value=stated["value"],
                surface=definition.render_target,
                value_shape=definition.value_contract,
                native_name=definition.native_name,
                flag_token_override=definition.flag_token_override,
                boolean_render=definition.effective_boolean_render,
                negative_flag_token=definition.negative_flag_token,
                environment_name=definition.environment_name,
            )
        )
    return tuple(entries)


def _parser_axes(config: dict) -> tuple:
    """A plugin's container target comes from the binding that pins its bytes, never from a
    path someone retyped into the axis."""
    bound = {entry["artifact_ref"]: entry for entry in config["artifact_bindings"]}
    axes = []
    for axis in pc.PARSER_AXES:
        block = config["parser_config"][axis]
        plugin_path = None
        if block["mode"] == pc.MODE_PLUGIN:
            reference = block["plugin_artifact_ref"]
            binding = bound.get(reference)
            _require(
                binding is not None,
                f"parser_config.{axis} names plugin artifact {reference!r}, for which the "
                f"technical config carries no binding",
            )
            plugin_path = binding["container_target"]
        axes.append(
            pl.ParserAxis(
                axis=axis,
                mode=block["mode"],
                parser_id=block["parser_id"],
                plugin_path=plugin_path,
                automatic_tool_choice=block.get(pc.TOOL_CHOICE_FIELD),
            )
        )
    return tuple(axes)


def _first_class(config: dict, family: str) -> tuple:
    entries = []
    for role, path in FIRST_CLASS_SOURCES:
        node = config
        for part in path:
            node = node[part]
        entries.append(
            pl.FirstClassEntry(role=role, value=node, native_name=_native_name_for(role, family))
        )
    return tuple(entries)


def _environment(descriptor: dict) -> tuple:
    block = descriptor["environment"]
    merged = {}
    for field in rl.ENVIRONMENT_VALUE_MAPS:
        for name in sorted(block[field]):
            _require(
                name not in merged,
                f"environment variable {name} is stated in more than one resolved map",
            )
            merged[name] = block[field][name]
    return tuple(pl.EnvironmentEntry(name=name, value=merged[name]) for name in sorted(merged))


def _secret_bindings(descriptor: dict) -> tuple:
    block = descriptor["environment"]["secret_refs"]
    return tuple(
        pl.SecretBinding(ref=block[name], destination=pl.DESTINATION_ENVIRONMENT, name=name)
        for name in sorted(block)
    )


def _readiness(profile: dict, descriptor: dict) -> pl.ReadinessTarget:
    return pl.ReadinessTarget(
        endpoint=descriptor["endpoint"], path=profile["readiness_policy"]["path"]
    )


def certified_inputs(profile: object, resolved_launch: object, evidence_records=()) -> tuple:
    """Both records, validated by their own owners before anything is read off them."""
    try:
        record = pf.validate_profile(profile, evidence_records)
    except pf.ProfileContractError as exc:
        raise RenderAdapterError(f"profile does not certify: {exc}") from exc
    try:
        descriptor = rl.validate_resolved_launch(resolved_launch, record)
    except rl.ResolvedLaunchError as exc:
        raise RenderAdapterError(f"resolved launch does not certify against the profile: {exc}") from exc
    return record, descriptor


def build_plan(profile: object, resolved_launch: object, evidence_records=()) -> pl.RenderPlan:
    """The whole crossing. Every E3 name is spent here; only plan data goes further."""
    record, descriptor = certified_inputs(profile, resolved_launch, evidence_records)
    config = record["technical_config"]

    # D-16: the bind origin has one authoritative home and no fallback. A descriptor without
    # it is a valid record that cannot be rendered, and saying so here is the whole point.
    missing = [field for field in rl.BIND_FIELDS if field not in descriptor]
    _require(
        not missing,
        f"resolved launch states no bind origin ({', '.join(missing)}); it is not derivable "
        f"from the endpoint, which is reachability data, so this descriptor is valid but not "
        f"renderable",
    )

    family = config["runtime"]["family"]
    try:
        return pl.RenderPlan(
            runtime_family=family,
            launch_mode=config["runtime"]["launch_mode"],
            artifact=_artifact(config),
            bind_host=descriptor["bind_host"],
            bind_port=descriptor["bind_port"],
            served_model_name=descriptor["derived_api_identity"]["served_model_name"],
            parameters=_parameters(config),
            environment=_environment(descriptor),
            secret_bindings=_secret_bindings(descriptor),
            parser_axes=_parser_axes(config),
            first_class=_first_class(config, family),
            readiness=_readiness(record, descriptor),
        )
    except pl.PlanError as exc:
        raise RenderAdapterError(f"the records do not form a render plan: {exc}") from exc
