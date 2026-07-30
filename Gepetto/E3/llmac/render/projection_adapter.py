# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Projection Adapter"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacRender.ProjectionAdapter"
# FilePath: "Gepetto/E3/llmac/render/projection_adapter.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   RenderedLaunchV1 + Profile + Resolved Launch -> ScriptPlan, plus the run-manifest payload
#   whose schema E3 owns alone and hands to the projector as bytes. Second deliberate E3 -> EC
#   import. Refuses an absent container fact rather than defaulting it.
# DocID: "e3-llmac-render-projection-adapter-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.LaunchScriptProjectionV1", "E3.LlmacContracts.RenderedLaunchV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.SubjectPrimitives", "E3.Llmac.Identity", "Gepetto.EC.Launch.DockerBashProjector", "Gepetto.EC.Launch.ScriptPlan"]
# DependsOn: []
# ---

"""The container surface is device-bound, so every field of it is read off the Resolved Launch
and none is invented here: a projector that guessed `--network host` would be stating a device
fact nobody recorded.

The run-manifest payload is E3's schema. It is serialized here and crosses as bytes, so the
projector cannot read a key and become a second owner of it. `created_at` is deliberately not
in it — see MANIFEST_FIELDS.
"""

from __future__ import annotations

import hashlib

from Gepetto.E3.llmac.contracts import launch_script_projection_v1 as lp
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.subject_primitives import (
    CONTEXT_CAP_MODEL_DEFAULT,
    PrimitiveValidationError,
    parse_artifact_identity,
)
from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.render import e3_adapter
from Gepetto.EC.launch import docker_bash_projector as dp
from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch import script_plan as sp


class ProjectionAdapterError(ValueError):
    pass


# The device convention the agent's post-mortem reads: app/api/failure.py resolves exactly
# this path from the container name it was given.
MANIFEST_DIRECTORY = "/tmp"
MANIFEST_PREFIX = "gepetto_run_"
MANIFEST_SUFFIX = ".json"

# The real block's top-level keys, minus `created_at`. The agent reads `effective_params` and
# nothing else, so a timestamp would buy no post-mortem and cost determinism: the same records
# would project two different scripts.
MANIFEST_FIELDS = ("profile_id", "container_name", "image", "model", "effective_params")

# The five keys all ten real vLLM start scripts write, in their order. A key whose parameter is
# not stated EXPLICITLY is null, which two of those ten scripts already do.
EFFECTIVE_PARAM_SOURCES = (
    ("quantization", "quantization"),
    ("dtype", "dtype"),
    ("gpu_memory_utilization", "gpu_memory_utilization"),
    ("kv_cache_dtype", "kv_cache_dtype"),
)
EFFECTIVE_PARAM_FIELDS = ("quantization", "dtype", "gpu_memory_utilization", "max_model_len", "kv_cache_dtype")

# What the projector cannot default, because only the device knows it. Presence is required;
# an empty mapping or list is a statement, an absent key is not.
REQUIRED_SURFACE_FIELDS = ("container_name", "network_mode", "ipc_mode", "gpu_request", "ulimits")

RUNTIME_FAMILY_VLLM = "vllm"
DIGEST_PREFIX = "sha256:"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ProjectionAdapterError(message)


def certified(
    artifact: object, profile: object, resolved_launch: object, evidence_records=()
) -> tuple:
    """Every owner validates its own record before a field is read off any of them.

    The pair goes through the render adapter's own entry point rather than a second copy of it,
    so evidence-dependent authorization is run exactly where W5 decided it is run.
    """
    try:
        record, descriptor = e3_adapter.certified_inputs(profile, resolved_launch, evidence_records)
    except e3_adapter.RenderAdapterError as exc:
        raise ProjectionAdapterError(str(exc)) from exc
    try:
        payload = rd.verify_input_identity(artifact, profile=record, resolved_launch=descriptor)
    except rd.RenderedLaunchError as exc:
        raise ProjectionAdapterError(f"the rendered launch does not certify: {exc}") from exc
    return payload, record, descriptor


def _require_surface(descriptor: dict) -> None:
    missing = [field for field in REQUIRED_SURFACE_FIELDS if field not in descriptor]
    _require(
        not missing,
        f"resolved launch states no {', '.join(missing)}; a container fact only the device "
        f"knows is refused rather than defaulted, so this descriptor is valid but not "
        f"projectable",
    )
    bridged = descriptor["network_mode"] == rl.NETWORK_MODE_BRIDGE
    _require(
        ("publish_map" in descriptor) == bridged,
        f"publish_map is stated exactly under network_mode {rl.NETWORK_MODE_BRIDGE!r}; "
        f"network_mode is {descriptor['network_mode']!r} and publish_map is "
        f"{'present' if 'publish_map' in descriptor else 'absent'}",
    )


def _model_reference(record: dict) -> str:
    identity = record["technical_config"]["model_binding"]["artifact_identity"]
    try:
        return parse_artifact_identity(identity)["location"]
    except PrimitiveValidationError as exc:
        raise ProjectionAdapterError(f"model_binding.artifact_identity is unusable: {exc}") from exc


def image_pin(descriptor: dict) -> str:
    """Tag and digest in one reference: the tag is what an operator reads, the digest is what
    docker resolves, and a start that stated only the tag could run different bytes tomorrow.
    """
    identity = descriptor["runtime_identity"]
    return f"{identity['image_tag']}@{identity['image_digest']}"


def manifest_path(container_name: str) -> str:
    return f"{MANIFEST_DIRECTORY}/{MANIFEST_PREFIX}{container_name}{MANIFEST_SUFFIX}"


def effective_params(record: dict) -> dict:
    """The block the agent's post-mortem actually reads, derived from the Profile rather than
    restated: an EXPLICIT parameter contributes its value, anything else contributes null.
    """
    config = record["technical_config"]
    family = config["runtime"]["family"]
    _require(
        family == RUNTIME_FAMILY_VLLM,
        f"the manifest block is the {RUNTIME_FAMILY_VLLM} one; runtime family {family!r} writes "
        f"different keys and gets its own projection slice",
    )
    stated = config["parameters"]
    block = {}
    for key, name in EFFECTIVE_PARAM_SOURCES:
        entry = stated.get(f"{family}.{name}")
        block[key] = entry["value"] if entry and entry["mode"] == pf.MODE_EXPLICIT else None
    cap = config["context_cap"]
    # A cap the model itself decides is not a number, and writing the literal would record a
    # length nobody chose.
    block["max_model_len"] = None if cap == CONTEXT_CAP_MODEL_DEFAULT else cap
    return {field: block[field] for field in EFFECTIVE_PARAM_FIELDS}


def manifest_payload(record: dict, descriptor: dict) -> bytes:
    """E3's schema, serialized canonically and handed on as bytes."""
    container_name = descriptor["container_name"]
    block = {
        # The real manifests write the container form here, not the spec's dashed profile id.
        "profile_id": container_name,
        "container_name": container_name,
        "image": image_pin(descriptor),
        "model": _model_reference(record),
        "effective_params": effective_params(record),
    }
    return canonical_bytes({field: block[field] for field in MANIFEST_FIELDS})


def _mounts(descriptor: dict) -> tuple:
    return tuple(
        sp.Mount(source=mount["source_path"], target=mount["target"], mode=mount["mode"])
        for mount in descriptor["mounts"]
    )


def _ulimits(descriptor: dict) -> tuple:
    block = descriptor["ulimits"]
    return tuple(
        sp.Ulimit(name=name, soft=block[name]["soft"], hard=block[name]["hard"])
        for name in sorted(block)
    )


def _publish(descriptor: dict) -> tuple:
    return tuple(
        sp.PublishEntry(host_port=entry["host_port"], container_port=entry["container_port"])
        for entry in descriptor.get("publish_map", ())
    )


def _environment(payload: dict) -> tuple:
    return tuple(
        pl.EnvironmentEntry(name=name, value=payload["environment"][name])
        for name in sorted(payload["environment"])
    )


def _secret_names(payload: dict) -> tuple:
    return tuple(sorted(binding["name"] for binding in payload["secret_bindings"]))


def _plan_from(payload: dict, record: dict, descriptor: dict) -> sp.ScriptPlan:
    _require_surface(descriptor)
    names = _secret_names(payload)
    _require(
        not names or "secrets_source_path" in descriptor,
        f"the rendered launch binds secret(s) {', '.join(names)} but the resolved launch states "
        f"no secrets_source_path; the guard would be unsatisfiable",
    )
    container_name = descriptor["container_name"]
    try:
        return sp.ScriptPlan(
            container_name=container_name,
            image_pin=image_pin(descriptor),
            argv=tuple(payload["argv"]),
            entrypoint_len=payload["entrypoint_len"],
            manifest_path=manifest_path(container_name),
            manifest_payload=manifest_payload(record, descriptor),
            network_mode=descriptor["network_mode"],
            ipc_mode=descriptor["ipc_mode"],
            gpu_request=descriptor["gpu_request"],
            ulimits=_ulimits(descriptor),
            publish=_publish(descriptor),
            mounts=_mounts(descriptor),
            environment=_environment(payload),
            secret_names=names,
            secrets_source_path=descriptor.get("secrets_source_path"),
        )
    except sp.ScriptPlanError as exc:
        raise ProjectionAdapterError(f"the records do not form a script plan: {exc}") from exc


def build_script_plan(
    artifact: object, profile: object, resolved_launch: object, evidence_records=()
) -> sp.ScriptPlan:
    """The whole crossing. Every E3 name is spent here; only plan data goes further."""
    return _plan_from(*certified(artifact, profile, resolved_launch, evidence_records))


def script_content_digest(script: bytes) -> str:
    return DIGEST_PREFIX + hashlib.sha256(script).hexdigest()


def project(
    artifact: object, profile: object, resolved_launch: object, evidence_records=()
) -> tuple:
    """Script bytes plus the sealed SCRIPT_READY manifest. Writes nothing — a file is the
    operator command's business, and this must stay callable without one.
    """
    payload, record, descriptor = certified(artifact, profile, resolved_launch, evidence_records)
    try:
        script = dp.script_bytes(_plan_from(payload, record, descriptor))
    except dp.ProjectionError as exc:
        raise ProjectionAdapterError(f"the plan does not project: {exc}") from exc
    manifest = {
        "launch_script_projection_schema_version": lp.LAUNCH_SCRIPT_PROJECTION_SCHEMA_VERSION,
        "rendered_launch_digest": payload[rd.RENDERED_DIGEST_FIELD],
        "resolved_launch_hash": payload["resolved_launch_hash"],
        "device_id": descriptor["device_binding"]["device_id"],
        "projector_id": dp.PROJECTOR_ID,
        "projector_version": dp.PROJECTOR_VERSION,
        "shell_dialect": dp.SHELL_DIALECT,
        "script_content_digest": script_content_digest(script),
        "projection_status": lp.STATUS_SCRIPT_READY,
    }
    manifest[lp.PROJECTION_DIGEST_FIELD] = lp.compute_projection_digest(manifest)
    try:
        lp.verify_projection_identity(
            manifest, rendered_launch=artifact, profile=record, resolved_launch=descriptor
        )
    except lp.LaunchScriptProjectionError as exc:
        raise ProjectionAdapterError(f"the projection manifest does not certify: {exc}") from exc
    return script, manifest
