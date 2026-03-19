# ---
# Header_Standard: "V1.4"
# Title: "M2 Governance Bundle Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.GovernanceBundle"
# FilePath: "Gepetto/M2/tests/test_governance_bundle.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for governance bundle assembly: profile lookup,
#   permissions evaluation, limits evaluation, bundle structure,
#   missing profile handling, worker capability check.
# DocID: "m2-test-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.3 Step 11 — Governance Bundle Assembly

Testing checklist coverage:
  #21  M2 governance bundle assembly — profile + permissions + limits correct
  #22  M2 /execute includes governance bundle in forwarded /run request
"""

import pytest

from Gepetto.M2.policy.governance_bundle import (
    assemble_governance_bundle,
    has_worker_capability,
)
from Gepetto.M2.policy.worker_policy import (
    WorkerLimits,
    WorkerPermissions,
    evaluate_limits,
    evaluate_permissions,
)


# ============================================================================
# Fixtures — realistic MK policy data
# ============================================================================


WORKER_MODELS = {
    "qwen3_8b_fp4": {
        "display_name": "Qwen3-8B-FP4 (NVFP4) — Worker Default",
        "runtime": "vllm",
        "model_id": "nvidia/Qwen3-8B-FP4",
        "status": "recommended",
        "capabilities": ["chat", "worker"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0,
    },
    "qwen2_5_32b_ollama": {
        "display_name": "Qwen2.5-32B (Ollama)",
        "runtime": "ollama",
        "model_id": "qwen2.5:32b",
        "status": "supported",
        "capabilities": ["chat"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0.7,
    },
}

WORKER_POLICY = {
    "safety_limits": {
        "max_turns": 15,
        "max_single_tool_result_chars": 12000,
    },
    "stagnation_detection": {
        "max_identical_calls": 3,
        "max_consecutive_errors": 3,
        "max_empty_turns": 2,
    },
    "tool_permissions": {
        "spark_llm": {
            "allowed_tools": [
                "access_list", "access_read_preview", "access_tree",
                "access_search_content", "access_read_multi",
            ],
            "denied_tools": ["access_write", "access_append"],
        },
    },
}


# ============================================================================
# Worker Policy Evaluation
# ============================================================================


class TestEvaluatePermissions:

    def test_known_client(self):
        p = evaluate_permissions(WORKER_POLICY, "spark_llm")
        assert isinstance(p, WorkerPermissions)
        assert "access_list" in p.allowed_tools
        assert "access_write" in p.denied_tools

    def test_unknown_client_empty(self):
        p = evaluate_permissions(WORKER_POLICY, "unknown_client")
        assert p.allowed_tools == []
        assert p.denied_tools == []

    def test_empty_policy(self):
        p = evaluate_permissions({}, "spark_llm")
        assert p.allowed_tools == []
        assert p.denied_tools == []


class TestEvaluateLimits:

    def test_normal_limits(self):
        lim = evaluate_limits(WORKER_POLICY)
        assert isinstance(lim, WorkerLimits)
        assert lim.max_turns == 15
        assert lim.max_single_tool_result_chars == 12000

    def test_defaults_on_empty(self):
        lim = evaluate_limits({})
        assert lim.max_turns == 15
        assert lim.max_single_tool_result_chars == 12000


# ============================================================================
# #21 Governance Bundle Assembly
# ============================================================================


class TestAssembleBundle:

    def test_worker_profile_bundle(self):
        bundle = assemble_governance_bundle(
            "qwen3_8b_fp4", WORKER_MODELS, WORKER_POLICY
        )
        assert bundle is not None

        # Profile
        assert bundle["profile"]["display_name"] == "Qwen3-8B-FP4 (NVFP4) — Worker Default"
        assert bundle["profile"]["runtime"] == "vllm"
        assert bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-FP4"
        assert "worker" in bundle["profile"]["capabilities"]
        assert bundle["profile"]["context_limit"] == 32768
        assert bundle["profile"]["max_tokens"] == 2048
        assert bundle["profile"]["temperature"] == 0

        # Permissions
        assert "access_list" in bundle["permissions"]["allowed_tools"]
        assert "access_write" in bundle["permissions"]["denied_tools"]

        # Limits
        assert bundle["limits"]["max_turns"] == 15
        assert bundle["limits"]["max_single_tool_result_chars"] == 12000

    def test_unknown_profile_returns_none(self):
        bundle = assemble_governance_bundle(
            "nonexistent", WORKER_MODELS, WORKER_POLICY
        )
        assert bundle is None

    def test_chat_only_profile_bundle(self):
        bundle = assemble_governance_bundle(
            "qwen2_5_32b_ollama", WORKER_MODELS, WORKER_POLICY
        )
        assert bundle is not None
        assert "worker" not in bundle["profile"]["capabilities"]
        assert bundle["profile"]["runtime"] == "ollama"


# ============================================================================
# Worker Capability Check
# ============================================================================


class TestHasWorkerCapability:

    def test_worker_capable(self):
        assert has_worker_capability("qwen3_8b_fp4", WORKER_MODELS) is True

    def test_chat_only(self):
        assert has_worker_capability("qwen2_5_32b_ollama", WORKER_MODELS) is False

    def test_unknown_profile(self):
        assert has_worker_capability("nonexistent", WORKER_MODELS) is False
