# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Resolved Launch v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ResolvedLaunchV1TestSupport"
# FilePath: "tests/e3/resolved_launch_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Resolved Launch Descriptor v1 fixtures and builders, plus the TRT-family
#   Profile Record. Not collected by pytest; contains no test classes or functions.
# Version: "0.1.0"
# DocID: "e8109b7134ab447543e5348753e238d6920ee1479e4bf807caaf4f8fcdabda31"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.identity import SERVED_MODEL_NAME_RULE

from .corpus_v2_test_support import NGC_2606
from .profile_v1_test_support import (
    NEMOTRON_PLUGIN,
    PLUGIN_DIGEST,
    PLUGIN_SOURCE,
    PLUGIN_TARGET,
    activation,
    expectations,
    plugin_config,
    profile,
    technical_config,
)

RENDERER_DIGEST = "sha256:" + "1" * 64
ARTIFACT_DIGEST = "sha256:" + "2" * 64
TRT_IMAGE = "sha256:" + "3" * 64

DEVICE_ID = "spark-509a"
SERVED_NAME = "gate-gemma-4-31b-it-nvfp4-vllm-0123456789ab"
HOST_MODEL_PATH = "/mnt/models/gemma-4-31b-it-nvfp4"
ENDPOINT = "http://192.168.50.151:8000/v1"
TRT_DUAL = {"container_release": "1.3.0rc22", "trtllm_version": "1.3.0rc22"}
TRT_KV = "trtllm.kv_cache_free_gpu_memory_fraction"


def trt_profile(**overrides):
    config = technical_config(
        runtime={"family": "trtllm", "image_digest": TRT_IMAGE, "launch_mode": "served"},
        backend="trtllm",
        parameters={TRT_KV: {"mode": "EXPLICIT", "value": 0.8}},
        **overrides,
    )
    return profile(
        config=config,
        validation_expectations=expectations(backend=activation(config["backend"])),
    )


def renderer(**overrides):
    block = {
        "renderer_id": "vllm-served",
        "renderer_version": "1.0.0",
        "renderer_code_digest": RENDERER_DIGEST,
    }
    block.update(overrides)
    return block


def environment(**overrides):
    block = {
        "literal_values": {"HF_HUB_OFFLINE": "1"},
        "resolved_binding_values": {"HF_HOME": "/mnt/hf-cache"},
        "secret_refs": {"HF_TOKEN": "secret:hf-token"},
    }
    block.update(overrides)
    return block


def mount(*, source_path=HOST_MODEL_PATH, target="/root/.cache/huggingface", mode="rw"):
    return {"source_path": source_path, "target": target, "mode": mode}


def generated_ref(
    *,
    artifact_role=ab.ROLE_TRT_AUTODEPLOY_CONFIG,
    artifact_ref="render/bl-052-w5/autodeploy.yaml",
    sha256=ARTIFACT_DIGEST,
):
    return {"artifact_role": artifact_role, "artifact_ref": artifact_ref, "sha256": sha256}


def resolved_binding(
    *,
    artifact_ref=NEMOTRON_PLUGIN,
    source_path=PLUGIN_SOURCE,
    content_sha256=PLUGIN_DIGEST,
    container_target=PLUGIN_TARGET,
    mode="ro",
):
    return {
        "artifact_ref": artifact_ref,
        "source_path": source_path,
        "content_sha256": content_sha256,
        "container_target": container_target,
        "mode": mode,
    }


def plugin_launch(**overrides):
    """The bound-plugin pair: a Profile that binds the parser artifact and the descriptor
    that resolves it. Returns (descriptor, record) so a caller can validate the chain."""
    record = profile(
        config=plugin_config(),
        validation_expectations=expectations(reasoning_parser=activation("super_v3")),
    )
    fields = {"record": record, "resolved_artifact_bindings": [resolved_binding()]}
    fields.update(overrides)
    return resolved_launch(**fields), record


def resolved_launch(*, record=None, **overrides):
    """Sealed last: the hash covers the descriptor the overrides actually produced."""
    record = record if record is not None else profile()
    runtime = record["technical_config"]["runtime"]
    descriptor = {
        "resolved_launch_schema_version": rl.RESOLVED_LAUNCH_SCHEMA_VERSION,
        "profile_record_id": record["profile_record_id"],
        "startup_profile_hash": record["startup_profile_hash"],
        "renderer": renderer(),
        "device_binding": {
            "device_id": DEVICE_ID,
            "device_descriptor_ref": "descriptor:spark-509a/2026-07-26",
        },
        "runtime_identity": {
            "image_tag": "nvcr.io/nvidia/vllm:26.06-py3",
            "image_digest": runtime["image_digest"],
            "runtime_version": "0.15.1",
            "trt_dual_identity": dict(TRT_DUAL) if runtime["family"] == "trtllm" else None,
        },
        "entrypoint_argv": ["python3", "-m", "vllm.entrypoints.openai.api_server"],
        "command_argv": ["--model", HOST_MODEL_PATH, "--served-model-name", SERVED_NAME],
        "environment": environment(),
        "mounts": [mount()],
        "resource_limits": {},
        "endpoint": ENDPOINT,
        "derived_api_identity": {"rule": SERVED_MODEL_NAME_RULE, "served_model_name": SERVED_NAME},
        # Both empty by default: the base profile binds no artifact and declares no renderer
        # input, and the descriptor must project exactly that.
        "resolved_artifact_bindings": [],
        "generated_artifact_refs": [],
    }
    descriptor.update(overrides)
    descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(descriptor)
    return descriptor
