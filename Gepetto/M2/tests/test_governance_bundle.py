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
#   Unit tests for governance bundle assembly (WP 3.4x):
#   S0 identity + MK governance overlay merge, semantic capabilities,
#   context_limit capping, default values.
# DocID: "m2-test-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.4x — Governance Bundle Assembly (S0 + MK merge)
"""

import pytest

from Gepetto.EC.registry.models import InstanceWithModel
from Gepetto.M2.policy.governance_bundle import assemble_governance_bundle
from Gepetto.M2.policy.worker_policy import (
    WorkerLimits,
    WorkerPermissions,
    evaluate_limits,
    evaluate_permissions,
)


# ============================================================================
# Fixtures
# ============================================================================

def _s0_worker_instance(**overrides) -> InstanceWithModel:
    """S0 instance with tools:true."""
    defaults = dict(
        runtime_profile_id="vllm-qwen8b-fp4",
        model_id="nvidia/Qwen3-8B-FP4",
        runtime="vllm",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities='{"openai_chat": true, "tools": true, "json_mode": true}',
        runtime_status="running",
        display_name="Qwen3-8B-FP4 (NVFP4)",
    )
    defaults.update(overrides)
    return InstanceWithModel(**defaults)


def _s0_chat_instance(**overrides) -> InstanceWithModel:
    """S0 instance with tools:false."""
    defaults = dict(
        runtime_profile_id="ollama-qwen25-32b",
        model_id="qwen2.5:32b",
        runtime="ollama",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        capabilities='{"openai_chat": true, "tools": false}',
        runtime_status="running",
        display_name="Qwen2.5-32B (Ollama)",
    )
    defaults.update(overrides)
    return InstanceWithModel(**defaults)


GOV_ENTRY = {
    "status": "recommended",
    "max_tokens": 4096,
    "temperature": 0,
    "context_limit": 32768,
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
        "internal_2": {
            "allowed_tools": [
                "access_list", "access_read_preview", "access_tree",
                "access_search_content", "access_read_multi",
            ],
            "denied_tools": ["access_write", "access_append"],
        },
    },
}


# ============================================================================
# Worker Policy Evaluation (unchanged from WP 3.3)
# ============================================================================


class TestEvaluatePermissions:

    def test_known_client(self):
        p = evaluate_permissions(WORKER_POLICY, "internal_2")
        assert isinstance(p, WorkerPermissions)
        assert "access_list" in p.allowed_tools
        assert "access_write" in p.denied_tools

    def test_unknown_client_empty(self):
        p = evaluate_permissions(WORKER_POLICY, "unknown_client")
        assert p.allowed_tools == []
        assert p.denied_tools == []

    def test_empty_policy(self):
        p = evaluate_permissions({}, "internal_2")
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
# Governance Bundle Assembly (WP 3.4x — S0 + MK merge)
# ============================================================================


class TestAssembleBundle:

    def test_worker_profile_bundle(self):
        """S0 identity + MK governance → complete bundle."""
        bundle = assemble_governance_bundle(
            _s0_worker_instance(), GOV_ENTRY, WORKER_POLICY
        )
        assert bundle is not None

        # Profile — identity from S0, governance from MK
        assert bundle["profile"]["display_name"] == "Qwen3-8B-FP4 (NVFP4)"
        assert bundle["profile"]["runtime"] == "vllm"
        assert bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-FP4"
        assert bundle["profile"]["context_limit"] == 32768
        assert bundle["profile"]["max_tokens"] == 4096
        assert bundle["profile"]["temperature"] == 0
        assert bundle["profile"]["status"] == "recommended"

        # Permissions
        assert "access_list" in bundle["permissions"]["allowed_tools"]
        assert "access_write" in bundle["permissions"]["denied_tools"]

        # Limits
        assert bundle["limits"]["max_turns"] == 15
        assert bundle["limits"]["max_single_tool_result_chars"] == 12000

    def test_capabilities_are_semantic(self):
        """Capabilities should be semantic ['chat', 'worker'], not raw S0 keys."""
        bundle = assemble_governance_bundle(
            _s0_worker_instance(), GOV_ENTRY, WORKER_POLICY
        )
        assert bundle["profile"]["capabilities"] == ["chat", "worker"]

    def test_chat_only_capabilities(self):
        """tools:false instance → capabilities = ['chat'] only."""
        bundle = assemble_governance_bundle(
            _s0_chat_instance(), GOV_ENTRY, WORKER_POLICY
        )
        assert bundle["profile"]["capabilities"] == ["chat"]

    def test_context_limit_capped_by_s0(self):
        """MK context_limit > S0 max_seq_len → capped at S0."""
        gov = {**GOV_ENTRY, "context_limit": 65536}
        bundle = assemble_governance_bundle(
            _s0_worker_instance(max_seq_len=32768), gov, WORKER_POLICY
        )
        assert bundle["profile"]["context_limit"] == 32768

    def test_context_limit_mk_wins_when_lower(self):
        """MK context_limit < S0 max_seq_len → MK wins."""
        gov = {**GOV_ENTRY, "context_limit": 16384}
        bundle = assemble_governance_bundle(
            _s0_worker_instance(max_seq_len=32768), gov, WORKER_POLICY
        )
        assert bundle["profile"]["context_limit"] == 16384

    def test_default_max_tokens(self):
        """No max_tokens in gov entry → default 4096."""
        gov = {"status": "supported", "temperature": 0, "context_limit": 32768}
        bundle = assemble_governance_bundle(
            _s0_worker_instance(), gov, WORKER_POLICY
        )
        assert bundle["profile"]["max_tokens"] == 4096

    def test_no_bootstrap_in_bundle(self):
        """governance_bundle must not contain bootstrap fields."""
        bundle = assemble_governance_bundle(
            _s0_worker_instance(), GOV_ENTRY, WORKER_POLICY
        )
        assert "bootstrap" not in bundle
        assert "system_prompt" not in bundle
        assert set(bundle.keys()) == {"profile", "permissions", "limits"}
