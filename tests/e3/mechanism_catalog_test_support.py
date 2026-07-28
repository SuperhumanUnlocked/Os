# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Spark Mechanism Class Catalog"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.MechanismCatalogTestSupport"
# FilePath: "tests/e3/mechanism_catalog_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   One contract-valid Profile/Resolved-Launch pair per approved Spark launch-mechanism
#   class. Representability only: no fixture claims runtime correctness, renderer fidelity,
#   historical command equality or qualification. Not collected by pytest.
# Version: "0.1.0"
# DocID: "4778f09650fa12b35dc0723da72c417770eb2a2513902c05ab43f5282adac44e"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ArtifactBindingV1", "E3.LlmacContracts.ParserConfigV1", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport"]
# DependsOn: []
# ---

"""Every entry is built fresh, so a test that mutates one cannot reach another. Historical
classes derive their values from the repository's own reproducer functions rather than
restating a recipe; synthetic classes say so and claim no command equality.
"""

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.identity import SERVED_MODEL_NAME_RULE

from .profile_v1_test_support import (
    activation,
    artifact_binding,
    autodeploy_input,
    environment,
    expectations,
    parser_axis,
    parser_config,
    profile,
    readiness,
    technical_config,
)
from .resolved_launch_v1_test_support import (
    DEVICE_ID,
    RENDERER_DIGEST,
    generated_ref,
    resolved_binding,
)
from .corpus_v2_test_support import applicability, source_record
from .test_prp_snapshots import (
    gemma_vendor_launch_descriptor,
    nemotron_vendor_environment_values,
    nemotron_vendor_launch_descriptor,
)

HISTORICAL_REPRODUCER = "HISTORICAL_REPRODUCER"
CONTRACT_SYNTHETIC = "CONTRACT_SYNTHETIC"

FIXTURE_KEYS = (
    "custom_container",
    "gemma_text_only",
    "trt_autodeploy",
    "trt_standard",
    "vllm_plugin",
    "vllm_standard",
)
ENTRY_FIELDS = (
    "fixture_key",
    "basis",
    "profile",
    "resolved_launch",
    "evidence_records",
    "expected_facts",
)

# What supporting Evidence v2 in this catalog is, and is not.
FIXTURE_AUTHORIZATION = "SYNTHETIC_TEST_AUTHORIZATION"
UMA_ABORT_POLICY = "policy:uma-freeze-abort"

NGC_VLLM_TAG = "nvcr.io/nvidia/vllm:26.06-py3"
NGC_VLLM_DIGEST = "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"
# Recorded device capture (W5 concept 1a); the rc22 parameter set below is synthetic.
TRT_RC22_TAG = "nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc22"
TRT_RC22_DIGEST = "sha256:36d6146dfb19084f7098852991b0da67565cba1e5a9bb5980b1c1a7edae3bf1b"
TRT_DUAL_RC22 = {"container_release": "1.3.0rc22", "trtllm_version": "1.3.0rc22"}

HOST_CACHE = "/mnt/models"
CONTAINER_CACHE = "/root/.cache/huggingface"
PLUGIN_HOST_PATH = "/opt/gepetto/artifacts/super_v3_reasoning_parser.py"
PLUGIN_REF = "artifact:super-v3-reasoning-parser"
PLUGIN_DIGEST = "sha256:" + "5" * 64
AUTODEPLOY_REF = "render/bl-052-w5/trt-autodeploy/config.yaml"
AUTODEPLOY_DIGEST = "sha256:" + "6" * 64
ENDPOINT = "http://192.168.50.151:8001/v1"
GEMMA_IDENTITY = "hf:nvidia/Gemma-4-31B-IT-NVFP4@b5f38c021d5e9ac761943255d7fc07c65adace8e"


def _artifact_identity(descriptor):
    return f"hf:{descriptor['model_path']}@{descriptor['model_revision']}"


def _served_name(slug):
    return f"gate-{slug}-0123456789ab"


def _environment():
    """The three admitted raw names; everything semantic is a registered parameter."""
    return environment()


def _resolved_environment():
    return {
        "literal_values": {"HF_HUB_OFFLINE": "1"},
        "resolved_binding_values": {"HF_HOME": HOST_CACHE},
        "secret_refs": {"HF_TOKEN": "secret:hf-token"},
    }


def _mounts():
    return [{"source_binding_ref": "binding:hf-cache", "target": CONTAINER_CACHE, "mode": "rw"}]


def _resolved_mounts():
    return [{"source_path": HOST_CACHE, "target": CONTAINER_CACHE, "mode": "rw"}]


def _descriptor(
    record,
    *,
    image_tag,
    runtime_version,
    trt_dual=None,
    entrypoint_argv,
    command_argv,
    served_slug,
    resolved_artifact_bindings=None,
    generated_artifact_refs=None,
    endpoint=ENDPOINT,
):
    """Sealed last, so the hash covers the descriptor the arguments actually produced."""
    descriptor = {
        "resolved_launch_schema_version": rl.RESOLVED_LAUNCH_SCHEMA_VERSION,
        "profile_record_id": record["profile_record_id"],
        "startup_profile_hash": record["startup_profile_hash"],
        "renderer": {
            "renderer_id": "gepetto-w6-renderer",
            "renderer_version": "0.0.0",
            "renderer_code_digest": RENDERER_DIGEST,
        },
        "device_binding": {
            "device_id": DEVICE_ID,
            "device_descriptor_ref": "descriptor:spark-509a/2026-07-26",
        },
        "runtime_identity": {
            "image_tag": image_tag,
            "image_digest": record["technical_config"]["runtime"]["image_digest"],
            "runtime_version": runtime_version,
            "trt_dual_identity": dict(trt_dual) if trt_dual is not None else None,
        },
        "entrypoint_argv": list(entrypoint_argv),
        "command_argv": list(command_argv),
        "environment": _resolved_environment(),
        "mounts": _resolved_mounts(),
        "resource_limits": {},
        "endpoint": endpoint,
        "derived_api_identity": {
            "rule": SERVED_MODEL_NAME_RULE,
            "served_model_name": _served_name(served_slug),
        },
        "resolved_artifact_bindings": list(resolved_artifact_bindings or []),
        "generated_artifact_refs": list(generated_artifact_refs or []),
    }
    descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(descriptor)
    return descriptor


NEMOTRON_IDENTITY = (
    "hf:nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4@0d6fa3ecad422a12f475b6896dd68e6bb79460b5"
)


def _uma_evidence():
    """Fixture authorization for the recipe's elevated memory fraction.

    The claim is the vendor playbook's own; the record envelope is authored here because
    the sealed campaign record lives in the evidence tree, not in this repository. It
    proves the value is representable, never that it was harvested.
    """
    recipe = nemotron_vendor_launch_descriptor()
    return source_record(
        target_key="vllm.gpu_memory_utilization",
        claim={"kind": "RECOMMENDATION", "value": recipe["launch_params"]["gpu_memory_utilization"]},
        excerpt=f"--gpu-memory-utilization {recipe['launch_params']['gpu_memory_utilization']}",
        source_class="vendor_playbook",
        applicability=applicability(
            artifact=NEMOTRON_IDENTITY,
            family="vllm",
            version={"scope": "EXACT", "exact": "0.11.1rc4"},
            device_class="dgx_spark",
        ),
    )


def _uma_freeze_watch():
    return {
        "uma_freeze_watch": {
            "enabled": True,
            "monitored_target_key": "vllm.gpu_memory_utilization",
            "abort_policy_ref": UMA_ABORT_POLICY,
        }
    }


def _facts(**overrides):
    """The claims every fixture makes, including the three it explicitly does not make."""
    facts = {
        "qualification_eligible": False,
        "multimodal_claim": None,
        "historical_command_equality": False,
        "artifact_binding_roles": (),
        "generated_artifact_roles": (),
        "trt_dual_identity": False,
        "supporting_evidence_basis": None,
    }
    facts.update(overrides)
    return facts


# --------------------------------------------------------------------------- vllm_standard

def _vllm_standard():
    config = technical_config(
        runtime={"family": "vllm", "image_digest": NGC_VLLM_DIGEST, "launch_mode": "served"},
        execution_mode="served",
        parser_config=parser_config(
            tool_call=parser_axis(
                pc.MODE_BUILTIN, parser_id="hermes", tool_choice=pc.TOOL_CHOICE_ENABLED
            )
        ),
        backend="vllm",
        context_cap=32768,
        parameters={
            "vllm.gpu_memory_utilization": {"mode": "EXPLICIT", "value": 0.8},
            "vllm.max_num_seqs": {"mode": "EXPLICIT", "value": 8},
            "vllm.nvfp4_gemm_backend": {"mode": "EXPLICIT", "value": "marlin"},
            "vllm.use_v2_model_runner": {"mode": "RUNTIME_DEFAULT"},
        },
        environment=_environment(),
        mounts=_mounts(),
    )
    record = profile(
        config=config,
        profile_scope={
            "artifact_identity": GEMMA_IDENTITY,
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "stock",
        },
        validation_expectations=expectations(tool_call_parser=activation("hermes")),
        readiness_policy=readiness(path="/health"),
    )
    descriptor = _descriptor(
        record,
        image_tag=NGC_VLLM_TAG,
        runtime_version="0.22.1",
        entrypoint_argv=["python3", "-m", "vllm.entrypoints.openai.api_server"],
        command_argv=["--model", HOST_CACHE, "--served-model-name", _served_name("gemma-4-31b-vllm")],
        served_slug="gemma-4-31b-vllm",
    )
    facts = _facts(
        runtime_family="vllm",
        launch_mode="served",
        execution_mode="served",
        backend="vllm",
        reasoning_mode=pc.MODE_DISABLED,
        tool_call_mode=pc.MODE_BUILTIN,
        automatic_tool_choice=pc.TOOL_CHOICE_ENABLED,
        profile_variant="stock",
        image_tag=NGC_VLLM_TAG,
        argv_parameters=("vllm.gpu_memory_utilization", "vllm.max_num_seqs"),
        environment_parameters=("vllm.nvfp4_gemm_backend", "vllm.use_v2_model_runner"),
        readiness_path="/health",
    )
    return CONTRACT_SYNTHETIC, record, descriptor, [], facts


# ----------------------------------------------------------------------------- vllm_plugin

def _vllm_plugin():
    recipe = nemotron_vendor_launch_descriptor()
    params = recipe["launch_params"]
    config = technical_config(
        runtime={
            "family": "vllm",
            "image_digest": recipe["runtime_image_digest"],
            "launch_mode": "served",
        },
        execution_mode="served",
        model_binding={
            "artifact_identity": _artifact_identity(recipe),
            "quantization_build": "NVFP4",
            "binding_kind": "hf_snapshot",
            "logical_reference": "cache:nemotron-3-super-120b-a12b-nvfp4",
        },
        parser_config=parser_config(
            reasoning=parser_axis(
                pc.MODE_PLUGIN,
                parser_id=params["reasoning_parser"],
                plugin_artifact_ref=PLUGIN_REF,
            ),
            tool_call=parser_axis(
                pc.MODE_BUILTIN,
                parser_id=params["tool_call_parser"],
                tool_choice=pc.TOOL_CHOICE_ENABLED,
            ),
        ),
        backend=params["moe_backend"],
        context_cap=recipe["context_cap"],
        parallelism={
            name: params[name]
            for name in ("tensor_parallel_size", "pipeline_parallel_size", "data_parallel_size")
        },
        parameters={
            "vllm.async_scheduling": {"mode": "EXPLICIT", "value": params["async_scheduling"]},
            "vllm.dtype": {"mode": "EXPLICIT", "value": params["dtype"]},
            "vllm.enable_chunked_prefill": {
                "mode": "EXPLICIT",
                "value": params["enable_chunked_prefill"],
            },
            "vllm.kv_cache_dtype": {"mode": "EXPLICIT", "value": params["kv_cache_dtype"]},
            "vllm.mamba_ssm_cache_dtype": {
                "mode": "EXPLICIT",
                "value": params["mamba_ssm_cache_dtype"],
            },
            "vllm.max_num_seqs": {"mode": "EXPLICIT", "value": params["max_num_seqs"]},
            "vllm.quantization": {"mode": "EXPLICIT", "value": params["quantization"]},
            "vllm.trust_remote_code": {"mode": "EXPLICIT", "value": params["trust_remote_code"]},
            # Above the blanket max, so it carries a freeze watch and a referenced record.
            "vllm.gpu_memory_utilization": {
                "mode": "EXPLICIT",
                "value": params["gpu_memory_utilization"],
            },
            # The recipe's four semantic variables, valued from the playbook's own table.
            **{
                pf.targets.environment_owner(name): {"mode": "EXPLICIT", "value": value}
                for name, value in nemotron_vendor_environment_values().items()
            },
        },
        environment=_environment(),
        mounts=_mounts(),
        artifact_bindings=[
            artifact_binding(
                artifact_role="REASONING_PARSER_PLUGIN",
                artifact_ref=PLUGIN_REF,
                content_sha256=PLUGIN_DIGEST,
                container_target=recipe["mounts"][0],
                mode="ro",
            )
        ],
    )
    evidence = _uma_evidence()
    record = profile(
        config=config,
        profile_scope={
            "artifact_identity": _artifact_identity(recipe),
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "vendor-plugin",
        },
        decision_map={
            "parameters.vllm.gpu_memory_utilization": {
                "decision_kind": "GUIDANCE_FACT",
                "evidence_record_ids": [evidence["record_id"]],
                "derivation_record_ids": [],
                "rationale": "vendor playbook value for this subject on this platform",
            }
        },
        risk_controls=_uma_freeze_watch(),
        validation_expectations=expectations(
            reasoning_parser=activation(params["reasoning_parser"]),
            tool_call_parser=activation(params["tool_call_parser"]),
            backend=activation(params["moe_backend"]),
        ),
        readiness_policy=readiness(path="/health"),
    )
    descriptor = _descriptor(
        record,
        image_tag=recipe["runtime_image_tag"],
        runtime_version="0.11.1rc4",
        entrypoint_argv=["python3", "-m", "vllm.entrypoints.openai.api_server"],
        command_argv=["--model", HOST_CACHE],
        served_slug="nemotron-3-super-120b-vllm",
        resolved_artifact_bindings=[
            resolved_binding(
                artifact_ref=PLUGIN_REF,
                source_path=PLUGIN_HOST_PATH,
                content_sha256=PLUGIN_DIGEST,
                container_target=recipe["mounts"][0],
                mode="ro",
            )
        ],
    )
    facts = _facts(
        runtime_family="vllm",
        launch_mode="served",
        execution_mode="served",
        backend=params["moe_backend"],
        reasoning_mode=pc.MODE_PLUGIN,
        tool_call_mode=pc.MODE_BUILTIN,
        automatic_tool_choice=pc.TOOL_CHOICE_ENABLED,
        profile_variant="vendor-plugin",
        image_tag=recipe["runtime_image_tag"],
        artifact_binding_roles=("REASONING_PARSER_PLUGIN",),
        plugin_artifact_ref=PLUGIN_REF,
        plugin_container_target=recipe["mounts"][0],
        readiness_path="/health",
        memory_fraction=params["gpu_memory_utilization"],
        environment_values=dict(nemotron_vendor_environment_values()),
        supporting_evidence_basis=FIXTURE_AUTHORIZATION,
    )
    return HISTORICAL_REPRODUCER, record, descriptor, [evidence], facts


# ------------------------------------------------------------------------- custom_container

def _custom_container():
    recipe = gemma_vendor_launch_descriptor()
    params = recipe["launch_params"]
    config = technical_config(
        runtime={
            "family": "vllm",
            "image_digest": recipe["runtime_image_digest"],
            # Distinct from the NGC classes: a non-vendor image is its own launch mechanism.
            "launch_mode": "custom_image",
        },
        execution_mode="served",
        model_binding={
            "artifact_identity": _artifact_identity(recipe),
            "quantization_build": "NVFP4",
            "binding_kind": "hf_snapshot",
            "logical_reference": "cache:gemma-4-31b-it-nvfp4",
        },
        parser_config=parser_config(),
        backend=recipe["backend"],
        context_cap=recipe["context_cap"],
        parameters={
            "vllm.gpu_memory_utilization": {
                "mode": "EXPLICIT",
                "value": params["gpu_memory_utilization"],
            },
            "vllm.quantization": {"mode": "EXPLICIT", "value": params["quantization"]},
        },
        environment=_environment(),
        mounts=_mounts(),
    )
    record = profile(
        config=config,
        profile_scope={
            "artifact_identity": _artifact_identity(recipe),
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "vendor-image",
        },
        readiness_policy=readiness(path="/health"),
    )
    descriptor = _descriptor(
        record,
        image_tag=recipe["runtime_image_tag"],
        runtime_version="0.19.1.dev6",
        entrypoint_argv=["python3", "-m", "vllm.entrypoints.openai.api_server"],
        command_argv=["--model", HOST_CACHE],
        served_slug="gemma-4-31b-cu130",
    )
    facts = _facts(
        runtime_family="vllm",
        launch_mode="custom_image",
        execution_mode="served",
        backend=recipe["backend"],
        reasoning_mode=pc.MODE_DISABLED,
        tool_call_mode=pc.MODE_DISABLED,
        automatic_tool_choice=pc.TOOL_CHOICE_DISABLED,
        profile_variant="vendor-image",
        image_tag=recipe["runtime_image_tag"],
        image_digest=recipe["runtime_image_digest"],
        readiness_path="/health",
    )
    return HISTORICAL_REPRODUCER, record, descriptor, [], facts


# ---------------------------------------------------------------------------- trt_standard

def _trt_config(**overrides):
    fields = {
        "runtime": {"family": "trtllm", "image_digest": TRT_RC22_DIGEST, "launch_mode": "served"},
        "execution_mode": "served",
        "parser_config": parser_config(
            reasoning=parser_axis(pc.MODE_BUILTIN, parser_id="nemotron_v3")
        ),
        "backend": "trtllm",
        "context_cap": 32768,
        "parameters": {
            "trtllm.kv_cache_free_gpu_memory_fraction": {"mode": "EXPLICIT", "value": 0.8}
        },
        "environment": _environment(),
        "mounts": _mounts(),
    }
    fields.update(overrides)
    return technical_config(**fields)


def _trt_record(config, variant):
    return profile(
        config=config,
        profile_scope={
            "artifact_identity": GEMMA_IDENTITY,
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": variant,
        },
        validation_expectations=expectations(
            reasoning_parser=activation("nemotron_v3"), backend=activation("trtllm")
        ),
        readiness_policy=readiness(path="/health_generate"),
    )


def _trt_standard():
    record = _trt_record(_trt_config(), "rc22-served")
    descriptor = _descriptor(
        record,
        image_tag=TRT_RC22_TAG,
        runtime_version="1.3.0rc22",
        trt_dual=TRT_DUAL_RC22,
        entrypoint_argv=["trtllm-serve"],
        command_argv=["serve", HOST_CACHE],
        served_slug="gemma-4-31b-trtllm",
    )
    facts = _facts(
        runtime_family="trtllm",
        launch_mode="served",
        execution_mode="served",
        backend="trtllm",
        reasoning_mode=pc.MODE_BUILTIN,
        tool_call_mode=pc.MODE_DISABLED,
        automatic_tool_choice=pc.TOOL_CHOICE_DISABLED,
        profile_variant="rc22-served",
        image_tag=TRT_RC22_TAG,
        trt_dual_identity=True,
        readiness_path="/health_generate",
    )
    return CONTRACT_SYNTHETIC, record, descriptor, [], facts


# --------------------------------------------------------------------------- trt_autodeploy

def _trt_autodeploy():
    config = _trt_config(
        runtime={"family": "trtllm", "image_digest": TRT_RC22_DIGEST, "launch_mode": "auto_deploy"},
        generated_artifact_inputs=[
            autodeploy_input(
                attn_backend="triton",
                enable_chunked_prefill=True,
                free_gpu_memory_fraction=0.8,
                max_seq_len=8192,
            )
        ],
    )
    record = _trt_record(config, "rc22-autodeploy")
    descriptor = _descriptor(
        record,
        image_tag=TRT_RC22_TAG,
        runtime_version="1.3.0rc22",
        trt_dual=TRT_DUAL_RC22,
        entrypoint_argv=["trtllm-serve"],
        command_argv=["serve", HOST_CACHE],
        served_slug="gemma-4-31b-autodeploy",
        generated_artifact_refs=[
            generated_ref(artifact_ref=AUTODEPLOY_REF, sha256=AUTODEPLOY_DIGEST)
        ],
    )
    facts = _facts(
        runtime_family="trtllm",
        launch_mode="auto_deploy",
        execution_mode="served",
        backend="trtllm",
        reasoning_mode=pc.MODE_BUILTIN,
        tool_call_mode=pc.MODE_DISABLED,
        automatic_tool_choice=pc.TOOL_CHOICE_DISABLED,
        profile_variant="rc22-autodeploy",
        image_tag=TRT_RC22_TAG,
        trt_dual_identity=True,
        generated_artifact_roles=(ab.ROLE_TRT_AUTODEPLOY_CONFIG,),
        readiness_path="/health_generate",
    )
    return CONTRACT_SYNTHETIC, record, descriptor, [], facts


# -------------------------------------------------------------------------- gemma_text_only

MULTIMODAL_NEUTRALIZATION = {"image": 0, "video": 0}


def _gemma_config(*, neutralized):
    """The one variable: whether the multimodal allowance is explicitly zeroed."""
    parameters = {
        "vllm.gpu_memory_utilization": {"mode": "EXPLICIT", "value": 0.8},
        "vllm.max_num_batched_tokens": {"mode": "EXPLICIT", "value": 2048},
    }
    if neutralized:
        parameters["vllm.limit_mm_per_prompt"] = {
            "mode": "EXPLICIT",
            "value": dict(MULTIMODAL_NEUTRALIZATION),
        }
    return technical_config(
        runtime={"family": "vllm", "image_digest": NGC_VLLM_DIGEST, "launch_mode": "served"},
        execution_mode="served",
        parser_config=parser_config(),
        backend="vllm",
        context_cap=8192,
        parameters=parameters,
        environment=_environment(),
        mounts=_mounts(),
    )


def gemma_without_multimodal_neutralization():
    """The comparison twin: same configuration minus the zero allowance. Not a catalog class."""
    config = _gemma_config(neutralized=False)
    return profile(
        config=config,
        profile_scope={
            "artifact_identity": GEMMA_IDENTITY,
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "text-only",
        },
        readiness_policy=readiness(path="/health"),
    )


def _gemma_text_only():
    config = _gemma_config(neutralized=True)
    record = profile(
        config=config,
        profile_scope={
            "artifact_identity": GEMMA_IDENTITY,
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "text-only",
        },
        readiness_policy=readiness(path="/health"),
    )
    descriptor = _descriptor(
        record,
        image_tag=NGC_VLLM_TAG,
        runtime_version="0.22.1",
        entrypoint_argv=["python3", "-m", "vllm.entrypoints.openai.api_server"],
        command_argv=["--model", HOST_CACHE],
        served_slug="gemma-4-31b-text-only",
    )
    facts = _facts(
        runtime_family="vllm",
        launch_mode="served",
        execution_mode="served",
        backend="vllm",
        reasoning_mode=pc.MODE_DISABLED,
        tool_call_mode=pc.MODE_DISABLED,
        automatic_tool_choice=pc.TOOL_CHOICE_DISABLED,
        profile_variant="text-only",
        image_tag=NGC_VLLM_TAG,
        multimodal_neutralization=dict(MULTIMODAL_NEUTRALIZATION),
        readiness_path="/health",
    )
    return CONTRACT_SYNTHETIC, record, descriptor, [], facts


_BUILDERS = {
    "custom_container": _custom_container,
    "gemma_text_only": _gemma_text_only,
    "trt_autodeploy": _trt_autodeploy,
    "trt_standard": _trt_standard,
    "vllm_plugin": _vllm_plugin,
    "vllm_standard": _vllm_standard,
}


def build(fixture_key):
    """A fresh entry every call; two calls share no object."""
    if fixture_key not in _BUILDERS:
        raise KeyError(f"unknown mechanism class {fixture_key!r}; the catalog is {FIXTURE_KEYS}")
    basis, record, descriptor, records, facts = _BUILDERS[fixture_key]()
    return {
        "fixture_key": fixture_key,
        "basis": basis,
        "profile": record,
        "resolved_launch": descriptor,
        "evidence_records": records,
        "expected_facts": facts,
    }


def catalog():
    return {key: build(key) for key in FIXTURE_KEYS}


def validate(entry):
    """Both halves, cross-checked against each other. Raises on the first breach."""
    pf.validate_profile(entry["profile"], entry["evidence_records"])
    rl.validate_resolved_launch(entry["resolved_launch"], entry["profile"])
    return entry
