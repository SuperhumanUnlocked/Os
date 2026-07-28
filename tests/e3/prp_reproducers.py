# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Historical PRP Reproducers"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.PrpReproducers"
# FilePath: "tests/e3/prp_reproducers.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The two vendor launch recipes behind stored PRP startup hashes, plus the Nemotron
#   environment value table. Neutral owner so no collected test module has to import
#   another; not collected by pytest.
# Version: "0.1.0"
# DocID: "b8dc7ac2e0bb96e2a92cb0d8be1c48ee3c5b2adf7bb4c0d4a2f2b3d9c0e1a4f7"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Descriptors are not stored in snapshots, only their hash — so without these literals
the recipes behind `startup_profile_hash` are unrecoverable from the repo. Moved out of the
collected snapshot tests unchanged, byte for byte, so the stored hashes cannot shift.
"""

NEMOTRON_VENDOR = "p5-nemotron-vendor.json"
NEMOTRON_PLUGIN = "/app/super_v3_reasoning_parser.py"
GEMMA_VENDOR = "p3c-gemma-vendor.json"


def gemma_vendor_launch_descriptor():
    """The vendor gemma4-cu130 recipe as a launch descriptor. See the nemotron twin for why."""
    return {
        "runtime_image_tag": "vllm/vllm-openai:gemma4-cu130",
        "runtime_image_digest": (
            "sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833"
        ),
        "launch_params": {
            "host": "127.0.0.1",
            "port": 8001,
            "quantization": "modelopt",
            "gpu_memory_utilization": 0.80,
            "max_model_len": 262144,
        },
        "environment_names": ["HF_HUB_OFFLINE", "HF_TOKEN"],
        "mounts": ["/root/.cache/huggingface"],
        "model_path": "nvidia/Gemma-4-31B-IT-NVFP4",
        "model_revision": "b5f38c021d5e9ac761943255d7fc07c65adace8e",
        "parser": "none",
        "backend": "vllm",
        "context_cap": 262144,
        "endpoint_reference": "endpoint:127.0.0.1:8001",
        "device_id": "spark-509a",
    }


def nemotron_vendor_launch_descriptor():
    """The vendor Spark recipe as a launch descriptor.

    Descriptors are not stored in snapshots, only their hash — so without this literal the
    recipe behind `startup_profile_hash` is unrecoverable from the repo.
    """
    return {
        "runtime_image_tag": "vllm/vllm-openai:cu130-nightly",
        "runtime_image_digest": (
            "sha256:3dbe092ec5b2cef63b6104d33fa75d6ce53a7870962529ada69f78bbbc38e776"
        ),
        "launch_params": {
            "served_model_name": "nemotron-3-super",
            "host": "0.0.0.0",
            "port": 8001,
            "async_scheduling": True,
            "dtype": "auto",
            "kv_cache_dtype": "fp8",
            "tensor_parallel_size": 1,
            "pipeline_parallel_size": 1,
            "data_parallel_size": 1,
            "trust_remote_code": True,
            "gpu_memory_utilization": 0.90,
            "max_model_len": 262144,
            "max_num_seqs": 1,
            "enable_chunked_prefill": True,
            "moe_backend": "marlin",
            "mamba_ssm_cache_dtype": "float32",
            "quantization": "fp4",
            "reasoning_parser_plugin": NEMOTRON_PLUGIN,
            "reasoning_parser": "super_v3",
            "enable_auto_tool_choice": True,
            "tool_call_parser": "qwen3_coder",
        },
        "environment_names": [
            "HF_HUB_OFFLINE",
            "HF_TOKEN",
            "VLLM_ALLOW_LONG_MAX_MODEL_LEN",
            "VLLM_FLASHINFER_ALLREDUCE_BACKEND",
            "VLLM_NVFP4_GEMM_BACKEND",
            "VLLM_USE_FLASHINFER_MOE_FP4",
        ],
        "mounts": [NEMOTRON_PLUGIN, "/root/.cache/huggingface"],
        "model_path": "nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4",
        "model_revision": "0d6fa3ecad422a12f475b6896dd68e6bb79460b5",
        "parser": "qwen3_coder",
        "backend": "marlin",
        "context_cap": 262144,
        "endpoint_reference": "endpoint:127.0.0.1:8001",
        "device_id": "spark-509a",
    }


def nemotron_vendor_environment_values():
    """The playbook's environment values, typed as a Profile states them.

    A sibling of the descriptor rather than a field inside it: the descriptor is hashed
    whole, so adding a key would move the stored historical `startup_profile_hash`. The
    playbook writes the two flags as `1`/`0`; that is the process-boundary encoding of a
    boolean, and the renderer owns the conversion back.
    """
    return {
        "VLLM_ALLOW_LONG_MAX_MODEL_LEN": True,
        "VLLM_FLASHINFER_ALLREDUCE_BACKEND": "trtllm",
        "VLLM_NVFP4_GEMM_BACKEND": "marlin",
        "VLLM_USE_FLASHINFER_MOE_FP4": False,
    }
