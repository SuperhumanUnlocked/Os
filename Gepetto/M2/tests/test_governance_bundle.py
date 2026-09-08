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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for governance bundle assembly:
#   S0 identity + MK governance overlay merge, semantic capabilities,
#   context_limit capping, default values.
# DocID: "m2-test-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn:
#   - "pip:pytest"
# ---


import pytest

from Gepetto.EC.registry.models import RegistrySemanticError, RuntimeInstance
from Gepetto.EC.registry.store import RUNNING_STATUS
from Gepetto.M2.policy.governance_bundle import assemble_governance_bundle
from Gepetto.M2.policy.worker_policy import (
    WorkerLimits,
    WorkerPermissions,
    evaluate_limits,
    evaluate_loop_policy,
    evaluate_permissions,
)


def _ri_worker(**overrides) -> RuntimeInstance:
    """RuntimeInstance: worker-capable vllm Heavy."""
    defaults = dict(
        runtime_profile_id="vllm-qwen8b-nvfp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        capabilities='{"openai_chat": true, "tools": true, "json_mode": true}',
        runtime_status=RUNNING_STATUS,
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=32768,
        context_ui_max=32768,
    )
    defaults.update(overrides)
    return RuntimeInstance(**defaults)


def _ri_chat(**overrides) -> RuntimeInstance:
    """RuntimeInstance: chat-only ollama (worker_capable=False)."""
    defaults = dict(
        runtime_profile_id="ollama-qwen25-32b",
        model_id="qwen2.5:32b",
        runtime="ollama",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        client_id="internal_2",
        capabilities='{"openai_chat": true, "tools": false}',
        runtime_status=RUNNING_STATUS,
        model_display_name="Qwen2.5-32B (Ollama)",
        worker_capable=False,
    )
    defaults.update(overrides)
    return RuntimeInstance(**defaults)


WORKER_POLICY = {
    "safety_limits": {
        "max_turns": 15,
        "max_single_tool_result_chars": 12000,
    },
    "loop_policy": {
        "reason_map": {"path_escapes_root": "workspace_boundary_violation"},
        "failure_class_actions": {
            "workspace_boundary_violation": {
                "retry": {"allowed": False},
                "budget": 2,
            },
        },
        "turn_degeneration": {
            "max_identical_signature": 3,
            "max_empty_turns": 2,
        },
    },
    "tool_permissions": {
        "internal_2": {
            "allowed_tools": [
                "access_list", "access_read_preview", "access_tree",
                "access_search_content", "access_read_multi",
            ],
        },
    },
}


class TestEvaluatePermissions:

    def test_known_client(self):
        p = evaluate_permissions(WORKER_POLICY, "internal_2")
        assert isinstance(p, WorkerPermissions)
        assert "access_list" in p.allowed_tools

    def test_unknown_client_empty(self):
        p = evaluate_permissions(WORKER_POLICY, "unknown_client")
        assert p.allowed_tools == []

    def test_empty_policy(self):
        p = evaluate_permissions({}, "internal_2")
        assert p.allowed_tools == []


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


class TestEvaluateLoopPolicy:

    def test_sections_from_policy(self):
        lp = evaluate_loop_policy(WORKER_POLICY)
        assert lp["reason_map"] == {"path_escapes_root": "workspace_boundary_violation"}
        assert "workspace_boundary_violation" in lp["failure_class_actions"]
        assert lp["turn_degeneration"]["max_empty_turns"] == 2

    def test_defaults_on_empty(self):
        lp = evaluate_loop_policy({})
        assert lp["reason_map"] == {}
        assert lp["failure_class_actions"] == {}
        assert lp["turn_degeneration"] == {
            "max_identical_signature": 3,
            "max_empty_turns": 2,
        }


class TestAssembleBundle:

    def test_worker_profile_bundle(self):
        """RuntimeInstance + worker_policy → complete bundle."""
        bundle = assemble_governance_bundle(_ri_worker(), WORKER_POLICY)
        assert bundle is not None

        # Profile — identity + governance fields from RuntimeInstance columns
        assert bundle["profile"]["model_display_name"] == "Qwen3-8B-NVFP4"
        assert bundle["profile"]["runtime"] == "vllm"
        assert bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-NVFP4"
        assert bundle["profile"]["context_limit"] == 32768
        assert bundle["profile"]["max_tokens"] == 4096
        assert bundle["profile"]["temperature"] == 0
        assert bundle["profile"]["status"] == "recommended"

        # Permissions
        assert "access_list" in bundle["permissions"]["allowed_tools"]

        # Limits
        assert bundle["limits"]["max_turns"] == 15
        assert bundle["limits"]["max_single_tool_result_chars"] == 12000

    def test_running_fixture_actually_produces_runtime_running(self):
        """The derived field the fixture used to contradict silently.

        `runtime_running` is derived from runtime_status, and until AP-8 this
        fixture said "running" in lowercase — so a fixture that reads as a
        serving row produced runtime_running=False, and nothing asserted it.
        The comparison is uppercase-only by contract (lowercase is forbidden on
        write), so the mismatch never raised; it just quietly inverted.
        """
        bundle = assemble_governance_bundle(_ri_worker(), WORKER_POLICY)
        assert bundle["profile"]["runtime_running"] is True

    def test_a_non_running_row_produces_runtime_running_false(self):
        """The other side, so the assertion above cannot pass by constant."""
        bundle = assemble_governance_bundle(
            _ri_worker(runtime_status="OFF"), WORKER_POLICY
        )
        assert bundle["profile"]["runtime_running"] is False

    def test_capabilities_are_semantic(self):
        """Capabilities should be semantic ['chat', 'worker'], not raw S0 keys."""
        bundle = assemble_governance_bundle(_ri_worker(), WORKER_POLICY)
        assert bundle["profile"]["capabilities"] == ["chat", "worker"]

    def test_chat_only_capabilities(self):
        """tools:false instance → capabilities = ['chat'] only."""
        bundle = assemble_governance_bundle(_ri_chat(), WORKER_POLICY)
        assert bundle["profile"]["capabilities"] == ["chat"]

    def test_invalid_registry_capabilities_fail_named_and_sanitized(self):
        secret = "synthetic-secret-invalid-json"
        with pytest.raises(RegistrySemanticError) as raised:
            assemble_governance_bundle(
                _ri_worker(capabilities=secret), WORKER_POLICY
            )
        assert "REGISTRY_SEMANTIC_ERROR[capabilities]" in str(raised.value)
        assert secret not in str(raised.value)

    def test_context_limit_capped_by_container(self):
        """worker_context_limit > context_ui_max → capped at context_ui_max."""
        bundle = assemble_governance_bundle(
            _ri_worker(worker_context_limit=65536, context_ui_max=32768),
            WORKER_POLICY,
        )
        assert bundle["profile"]["context_limit"] == 32768

    def test_context_limit_worker_wins_when_lower(self):
        """worker_context_limit < context_ui_max → worker wins."""
        bundle = assemble_governance_bundle(
            _ri_worker(worker_context_limit=16384, context_ui_max=32768),
            WORKER_POLICY,
        )
        assert bundle["profile"]["context_limit"] == 16384

    def test_default_max_tokens(self):
        """default_max_tokens=None on RuntimeInstance → fallback 4096."""
        bundle = assemble_governance_bundle(
            _ri_worker(default_max_tokens=None), WORKER_POLICY,
        )
        assert bundle["profile"]["max_tokens"] == 4096

    def test_no_bootstrap_in_bundle(self):
        """governance_bundle must not contain bootstrap fields."""
        bundle = assemble_governance_bundle(_ri_worker(), WORKER_POLICY)
        assert "bootstrap" not in bundle
        assert "system_prompt" not in bundle
        assert set(bundle.keys()) == {"profile", "permissions", "limits", "loop_policy"}

    def test_loop_policy_in_bundle(self):
        """Governed loop policy is transported in the bundle, all three
        sections, with the governed reason_map override carried verbatim."""
        bundle = assemble_governance_bundle(_ri_worker(), WORKER_POLICY)
        lp = bundle["loop_policy"]
        assert lp["reason_map"] == {"path_escapes_root": "workspace_boundary_violation"}
        assert lp["failure_class_actions"]["workspace_boundary_violation"]["budget"] == 2
        assert lp["turn_degeneration"] == {
            "max_identical_signature": 3,
            "max_empty_turns": 2,
        }


class TestRuntimeContextCeilingSource:
    """BL-050 AP-2 R4: the ceiling is read from context_ui_max.

    AP-2 stated this against a second, retained column (max_seq_len) and
    proved it by making the two disagree. Migration 011 (AP-X) dropped that
    column once it had no reader left, so the disagreement is no longer
    constructible and the remaining content is: the ceiling comes from
    context_ui_max, a NULL there means no ceiling rather than a fallback, and
    the RUNNING guard still gates it."""

    def test_ceiling_comes_from_context_ui_max(self):
        bundle = assemble_governance_bundle(
            _ri_worker(context_ui_max=131072),
            WORKER_POLICY,
        )
        assert bundle["profile"]["runtime_context_ceiling"] == 131072

    def test_no_context_ceiling_states_no_ceiling(self):
        """A row with a NULL context_ui_max must report no ceiling rather
        than inventing one."""
        bundle = assemble_governance_bundle(
            _ri_worker(context_ui_max=None),
            WORKER_POLICY,
        )
        assert bundle["profile"]["runtime_context_ceiling"] is None

    def test_ceiling_is_still_running_only(self):
        """The RUNNING guard is unchanged by the source switch."""
        bundle = assemble_governance_bundle(
            _ri_worker(context_ui_max=131072, runtime_status="OFF"),
            WORKER_POLICY,
        )
        assert bundle["profile"]["runtime_context_ceiling"] is None
