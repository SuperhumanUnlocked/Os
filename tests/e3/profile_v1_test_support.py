# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Profile v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ProfileV1TestSupport"
# FilePath: "tests/e3/profile_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Profile Record v1 fixtures and builders — technical config, decisions and
#   validation expectations. Not collected by pytest; contains no test classes or functions.
# Version: "0.1.0"
# DocID: "3e3b456bbb0600c246ebacec344f945379787cd5a1593a4132d4f43d398700c1"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.CorpusV2TestSupport", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import readiness_policy_v1 as rp
from Gepetto.E3.llmac.identity import SERVED_MODEL_NAME_RULE

from .corpus_v2_test_support import GEMMA, NGC_2606, source_record


RECORD_A = "a" * 64
GMU = "vllm.gpu_memory_utilization"
V2_RUNNER = "vllm.use_v2_model_runner"
V2_RUNNER_ENV = "VLLM_USE_V2_MODEL_RUNNER"
LEGACY_PARSER_TARGET = "runtime.parser_activation"
REASONING_TARGET = "runtime.reasoning_parser_activation"
TOOL_CALL_TARGET = "runtime.tool_call_parser_activation"
BACKEND_TARGET = "runtime.backend_activation"
NEMOTRON_PLUGIN = "mount:super-v3-reasoning-parser"


def parser_axis(mode=pc.MODE_DISABLED, *, parser_id=None, plugin_artifact_ref=None, tool_choice=None):
    """Tool choice is passed only for the tool axis; the reasoning axis has no such field."""
    block = {"mode": mode, "parser_id": parser_id, "plugin_artifact_ref": plugin_artifact_ref}
    if tool_choice is not None:
        block[pc.TOOL_CHOICE_FIELD] = tool_choice
    return block


def parser_config(*, reasoning=None, tool_call=None):
    return {
        pc.REASONING_AXIS: reasoning if reasoning is not None else parser_axis(),
        pc.TOOL_CALL_AXIS: tool_call
        if tool_call is not None
        else parser_axis(tool_choice=pc.TOOL_CHOICE_DISABLED),
    }


def readiness(**overrides):
    policy = {
        "strategy": rp.STRATEGY_HTTP_POLL,
        "method": "GET",
        "path": "/health",
        "success_statuses": [200],
        "initial_delay": 0,
        "poll_interval": 2,
        "fast_window": 60,
        "slow_window": 540,
        "timeout": 600,
        "response_check": {"kind": "NONE", "pattern": None, "pointer": None, "expected": None},
    }
    policy.update(overrides)
    return policy


def environment(**overrides):
    block = {
        "literal_rule": pf.LITERAL_ENVIRONMENT_RULE,
        "literal_values": {"HF_HUB_OFFLINE": "1"},
        "binding_refs": {"HF_HOME": "binding:hf-cache"},
        "secret_refs": {"HF_TOKEN": "secret:hf-token"},
        "deliberately_unset": [],
    }
    block.update(overrides)
    return block


def technical_config(**overrides):
    config = {
        "hash_rule": pf.STARTUP_PROFILE_HASH_RULE,
        "runtime": {"family": "vllm", "image_digest": NGC_2606, "launch_mode": "served"},
        "execution_mode": "served",
        "model_binding": {
            "artifact_identity": GEMMA,
            "quantization_build": "NVFP4",
            "binding_kind": "hf_snapshot",
            "logical_reference": "cache:gemma-4-31b-it-nvfp4",
        },
        "parser_config": parser_config(),
        "backend": "vllm",
        "context_cap": "model_default",
        "parallelism": {
            "tensor_parallel_size": 1,
            "pipeline_parallel_size": 1,
            "data_parallel_size": 1,
        },
        # The V2 model runner left at its runtime default: a registered parameter states
        # that, never a raw `deliberately_unset` entry.
        "parameters": {
            GMU: {"mode": "EXPLICIT", "value": 0.8},
            V2_RUNNER: {"mode": "RUNTIME_DEFAULT"},
        },
        "environment": environment(),
        "mounts": [
            {"source_binding_ref": "binding:hf-cache", "target": "/root/.cache/huggingface", "mode": "rw"}
        ],
        "resource_limits": {},
    }
    config.update(overrides)
    return config


def evidence(*, value=0.8, target_key=GMU, claim_kind="RECOMMENDATION", **overrides):
    return source_record(
        target_key=target_key,
        claim={"kind": claim_kind, "value": value},
        excerpt=f"--gpu-memory-utilization {value}",
        **overrides,
    )


def decision(record_ids=(), *, kind="GUIDANCE_FACT", derivations=()):
    return {
        "decision_kind": kind,
        "evidence_record_ids": sorted(record_ids),
        "derivation_record_ids": sorted(derivations),
        "rationale": "vendor recipe value held for the campaign baseline",
    }


def activation(value, *, mode="REQUIRED", record_ids=()):
    """Ids are copied, not sorted — order is a contract the tests must be able to break."""
    return {
        "requested_value": value,
        "confirmation_mode": mode,
        "evidence_record_ids": list(record_ids),
    }


def expectations(*, reasoning_parser=None, tool_call_parser=None, backend=None, quantization=None, **overrides):
    """Defaults mirror `technical_config()`: both parser axes off, so neither activates."""
    off = activation(None, mode="NOT_APPLICABLE")
    block = {
        pc.REASONING_AXIS: reasoning_parser if reasoning_parser is not None else off,
        pc.TOOL_CALL_AXIS: tool_call_parser if tool_call_parser is not None else dict(off),
        "backend": backend if backend is not None else activation("vllm"),
        "quantization": quantization
        if quantization is not None
        else pf.quantization_expectation(["nvfp4"]),
        "served_model_name_rule": SERVED_MODEL_NAME_RULE,
    }
    block.update(overrides)
    return block


def profile(*, config=None, decision_map=None, risk_controls=None, **overrides):
    config = config if config is not None else technical_config()
    record = {
        "profile_schema_version": 1,
        "profile_scope": {
            "artifact_identity": GEMMA,
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "text-only",
        },
        "technical_config": config,
        "startup_profile_hash": pf.startup_profile_hash(config),
        "decision_map": decision_map if decision_map is not None else {},
        "risk_controls": risk_controls if risk_controls is not None else {},
        "validation_expectations": expectations(),
        "readiness_policy": readiness(),
    }
    record.update(overrides)
    record["profile_record_id"] = pf.compute_profile_record_id(record)
    return record
