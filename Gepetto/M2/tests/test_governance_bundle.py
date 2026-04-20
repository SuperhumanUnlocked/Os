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
#   Unit tests for governance bundle assembly (BL-032 AP-c1a):
#   InstanceWithProfile merge, semantic capabilities, pass-through
#   semantics for pre-validated context and max_tokens, temperature from
#   worker_policy.defaults, display_name fallback.
# DocID: "m2-test-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for BL-032 AP-c1a — Governance Bundle Assembly.

Caller-responsibility split (Concept §3.7):
  - M²/service validates context_requested against profile.context_allowed
    (Enum-Model) before calling assemble_governance_bundle.
  - M²/service resolves max_tokens from request or profile.max_tokens_default.
  - assemble_governance_bundle merges identity + pre-resolved limits +
    worker_policy overlay. No clamping, no lookup logic.

TestEvaluatePermissions and TestEvaluateLimits are kept co-located with
their consumer (assemble_governance_bundle). TestEvaluateDefaults lives
separately in M2/policy/tests/test_worker_policy.py.
"""

from Gepetto.EC.registry.models import InstanceWithProfile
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


def _instance_worker(**overrides) -> InstanceWithProfile:
    """Running Heavy worker-capable instance (tools:true)."""
    defaults = dict(
        # Instance fields (required)
        profile_id=1,
        last_updated="2026-04-19T00:00:00Z",
        registered_at="2026-04-19T00:00:00Z",
        # Instance fields (optional, but meaningful here)
        endpoint="http://127.0.0.1:8001",
        runtime_status="running",
        # Profile fields (joined)
        profile_alias="local2.vllm.qwen332b",
        profile_registered_at="2026-04-19T00:00:00Z",
        device_id="local2",
        model_alias="qwen332b",
        model_handle="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm",
        display_name="Qwen3 32B (NVFP4, Spark)",
        capabilities_json='{"openai_chat": true, "tools": true}',
        context_allowed_json="[2048, 8192, 32768]",
        worker_capable=True,
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


def _instance_chat(**overrides) -> InstanceWithProfile:
    """Chat-only instance (tools:false; Ollama-like)."""
    defaults = dict(
        profile_id=2,
        last_updated="2026-04-19T00:00:00Z",
        registered_at="2026-04-19T00:00:00Z",
        runtime_status="idle",
        profile_alias="local2.ollama.qwen25",
        profile_registered_at="2026-04-19T00:00:00Z",
        device_id="local2",
        model_alias="qwen25",
        model_handle="qwen2.5:32b",
        runtime="ollama",
        display_name="Qwen2.5 32B (Ollama)",
        capabilities_json='{"openai_chat": true, "tools": false}',
        context_allowed_json="[]",
        worker_capable=False,
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


WORKER_POLICY = {
    "defaults": {
        "temperature": 0,
    },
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
# Worker Policy Evaluation (unchanged — co-located with consumer)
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
# Governance Bundle Assembly (BL-032 AP-c1a)
# ============================================================================


class TestBundleStructure:
    """Top-level bundle shape and key invariants."""

    def test_top_level_keys_are_exact(self):
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert set(bundle.keys()) == {"profile", "permissions", "limits"}

    def test_no_bootstrap_in_bundle(self):
        """Bundle must not contain bootstrap/system_prompt fields."""
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert "bootstrap" not in bundle
        assert "system_prompt" not in bundle


class TestProfileIdentity:
    """Profile sub-dict carries identity + technical config from the instance."""

    def test_identity_fields_propagated(self):
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        prof = bundle["profile"]
        assert prof["profile_alias"] == "local2.vllm.qwen332b"
        assert prof["model_handle"] == "nvidia/Qwen3-32B-NVFP4"
        assert prof["model_alias"] == "qwen332b"
        assert prof["device_id"] == "local2"
        assert prof["runtime"] == "vllm"
        assert prof["display_name"] == "Qwen3 32B (NVFP4, Spark)"

    def test_display_name_falls_back_to_alias_when_none(self):
        """If profile.display_name is None, use profile_alias."""
        inst = _instance_worker(display_name=None)
        bundle = assemble_governance_bundle(
            inst,
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["profile"]["display_name"] == "local2.vllm.qwen332b"

    def test_legacy_field_names_are_gone(self):
        """model_id, context_limit, status must NOT appear in the bundle."""
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        prof = bundle["profile"]
        assert "model_id" not in prof
        assert "context_limit" not in prof  # renamed to selected_context_limit
        assert "status" not in prof          # worker_governance concept, gone


class TestCapabilities:
    """Semantic capabilities derived from profile.capabilities."""

    def test_worker_instance_has_chat_and_worker(self):
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["profile"]["capabilities"] == ["chat", "worker"]

    def test_chat_only_instance_has_chat(self):
        bundle = assemble_governance_bundle(
            _instance_chat(),
            selected_context_limit=8192,
            max_tokens=2048,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["profile"]["capabilities"] == ["chat"]


class TestContextAndMaxTokensPassThrough:
    """Caller pre-validates; this module does not clamp or choose."""

    def test_selected_context_limit_passes_through_verbatim(self):
        """Whatever M² selected, the bundle carries that value."""
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=8192,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["profile"]["selected_context_limit"] == 8192

    def test_max_tokens_passes_through_verbatim(self):
        """max_tokens is a separate dimension; no clamping against context."""
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=2048,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        # Note: max_tokens > selected_context_limit is allowed — separate
        # dimensions (Concept v1.0.0 §3.4 R2). This module does NOT couple.
        assert bundle["profile"]["max_tokens"] == 4096

    def test_context_allowed_propagated_from_profile(self):
        """S5 needs the whitelist for Defense-in-Depth preflight (Concept §3.7)."""
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["profile"]["context_allowed"] == [2048, 8192, 32768]

    def test_context_allowed_empty_for_chat_only_profile(self):
        """Ollama-style profiles may carry an empty whitelist."""
        bundle = assemble_governance_bundle(
            _instance_chat(),
            selected_context_limit=8192,
            max_tokens=2048,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["profile"]["context_allowed"] == []


class TestTemperatureSource:
    """Temperature home migrated from worker_governance → worker_policy.defaults."""

    def test_temperature_from_defaults_section(self):
        policy = {**WORKER_POLICY, "defaults": {"temperature": 0.5}}
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=policy,
        )
        assert bundle["profile"]["temperature"] == 0.5

    def test_temperature_falls_back_to_zero_without_defaults_section(self):
        policy = {k: v for k, v in WORKER_POLICY.items() if k != "defaults"}
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=policy,
        )
        assert bundle["profile"]["temperature"] == 0.0


class TestPermissionsAndLimits:
    """Permissions + limits come through evaluate_* helpers unchanged."""

    def test_permissions_for_known_client(self):
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
            client_id="spark_llm",
        )
        assert "access_list" in bundle["permissions"]["allowed_tools"]
        assert "access_write" in bundle["permissions"]["denied_tools"]

    def test_permissions_empty_for_unknown_client(self):
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
            client_id="unknown_client",
        )
        assert bundle["permissions"]["allowed_tools"] == []
        assert bundle["permissions"]["denied_tools"] == []

    def test_limits_propagated(self):
        bundle = assemble_governance_bundle(
            _instance_worker(),
            selected_context_limit=32768,
            max_tokens=4096,
            worker_policy=WORKER_POLICY,
        )
        assert bundle["limits"]["max_turns"] == 15
        assert bundle["limits"]["max_single_tool_result_chars"] == 12000
