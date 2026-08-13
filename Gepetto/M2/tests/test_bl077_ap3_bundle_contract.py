# ---
# Header_Standard: "V1.4"
# Title: "BL-077 AP-3 — governance bundle input contract tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl077Ap3BundleContract"
# FilePath: "Gepetto/M2/tests/test_bl077_ap3_bundle_contract.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for the M2 half of the BL-077 AP-3 bundle contract: the four-branch
#   context-ceiling cascade (both / worker-only / bounds-only / neither), the
#   absence of any fabricated ceiling, and emission of the three additive
#   diagnostic fields (runtime_profile_id, runtime_context_ceiling,
#   runtime_running). The S5 half — survival through all four stages to
#   run_worker_task — lives in EC/workerbee/tests (AD-3.8: M2 must not import
#   EC.workerbee, even in tests).
# DocID: "bl077-ap3-test-bundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
# DependsOn:
#   - "pip:pytest"
# ---

"""M2 governance-bundle input contract (BL-077 AP-3)."""

import json

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import VALID_STATUSES
from Gepetto.M2.policy.governance_bundle import (
    RUNNING_STATUS,
    assemble_governance_bundle,
    resolve_context_limit,
)

TS = "2026-08-12T12:00:00+00:00"

WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {"internal_2": {"allowed_tools": ["access_list"]}},
}


def _instance(
    *,
    worker_context_limit=32768,
    context_ui_max=32768,
    runtime_status=RUNNING_STATUS,
    runtime_profile_id="vllm-qwen8b-fp4",
) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities=json.dumps({"openai_chat": True, "tools": True}),
        runtime_status=runtime_status,
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=worker_context_limit,
        context_ui_max=context_ui_max,
    )


def _bundle(instance) -> dict:
    return assemble_governance_bundle(instance, WORKER_POLICY)


# ============================================================================
# Canonical status coupling
# ============================================================================


class TestCanonicalStatus:

    def test_running_status_is_canonical(self):
        assert RUNNING_STATUS in VALID_STATUSES

    def test_pinned_to_the_service_layer_constant(self):
        """Policy cannot import service (service -> execution_router -> policy
        is circular), so the two declarations are pinned by test instead. If
        they ever drift, this fails rather than the bundle quietly reporting
        every row as not running."""
        from Gepetto.M2.service import RUNNING_STATUS as SERVICE_RUNNING

        assert RUNNING_STATUS == SERVICE_RUNNING


# ============================================================================
# B — the ceiling resolves, it does not invent
# ============================================================================


class TestContextLimitCascade:

    def test_both_present_takes_the_minimum(self):
        """Today's behaviour, unchanged — the only branch live data reaches."""
        assert resolve_context_limit(
            _instance(worker_context_limit=8192, context_ui_max=32768)
        ) == 8192
        assert resolve_context_limit(
            _instance(worker_context_limit=32768, context_ui_max=8192)
        ) == 8192

    def test_only_worker_budget_stands_alone(self):
        """The old fallback would have discarded a real worker budget whenever
        the bounds column happened to be empty."""
        assert resolve_context_limit(
            _instance(worker_context_limit=8192, context_ui_max=None)
        ) == 8192

    def test_only_bounds_stands_alone(self):
        assert resolve_context_limit(
            _instance(worker_context_limit=None, context_ui_max=16384)
        ) == 16384

    def test_neither_yields_none(self):
        assert resolve_context_limit(
            _instance(worker_context_limit=None, context_ui_max=None)
        ) is None

    def test_no_fabricated_32768_anywhere(self):
        """The old code turned an empty bounds column into a literal 32768 that
        preflight then agreed with, because both sides came from the same
        invented number. Nothing may reproduce that."""
        assert resolve_context_limit(
            _instance(worker_context_limit=None, context_ui_max=None)
        ) is None
        # A row that genuinely states 8192 must never be widened to 32768.
        assert resolve_context_limit(
            _instance(worker_context_limit=8192, context_ui_max=None)
        ) == 8192

    def test_zero_is_treated_as_absent(self):
        """A zero ceiling is not a ceiling; it must not win a min()."""
        assert resolve_context_limit(
            _instance(worker_context_limit=0, context_ui_max=16384)
        ) == 16384


class TestBundleOmitsAbsentCeiling:

    def test_key_present_when_resolvable(self):
        bundle = _bundle(_instance(worker_context_limit=8192, context_ui_max=32768))
        assert bundle["profile"]["context_limit"] == 8192

    def test_key_absent_not_defaulted(self):
        """Absence travels. It is not softened into a number here, so S5's
        ProfileInfoModel can reject it at the fail-closed boundary."""
        bundle = _bundle(_instance(worker_context_limit=None, context_ui_max=None))
        assert "context_limit" not in bundle["profile"]


# ============================================================================
# A — the three additive fields are emitted
# ============================================================================


class TestAdditiveFields:

    def test_runtime_profile_id_names_the_source_row(self):
        bundle = _bundle(_instance(runtime_profile_id="vllm-nemotron-nano30b"))
        assert bundle["profile"]["runtime_profile_id"] == "vllm-nemotron-nano30b"

    def test_runtime_context_ceiling_ships_empty(self):
        """The socket BL-052 fills. A value invented here would be the
        fabricated ceiling again under a new name."""
        assert _bundle(_instance())["profile"]["runtime_context_ceiling"] is None

    @pytest.mark.parametrize("status,expected", [
        ("RUNNING", True),
        ("OFF", False),
        ("LOADING", False),
        ("ERROR", False),
        ("running", False),   # forbidden lowercase never reads as running
    ])
    def test_runtime_running_reflects_canonical_status(self, status, expected):
        bundle = _bundle(_instance(runtime_status=status))
        assert bundle["profile"]["runtime_running"] is expected

    def test_running_flag_is_a_boolean_not_the_status_string(self):
        value = _bundle(_instance())["profile"]["runtime_running"]
        assert isinstance(value, bool)
        assert "status" not in str(value)


# ============================================================================
# Today's data is unaffected
# ============================================================================


class TestLiveDataUnchanged:

    def test_live_shape_produces_the_same_ceiling_as_before(self):
        """All 16 live rows carry both columns at 32768; the bundle must be
        byte-identical to pre-AP-3 on that shape, additive keys aside."""
        bundle = _bundle(_instance(worker_context_limit=32768, context_ui_max=32768))
        profile = bundle["profile"]
        assert profile["context_limit"] == 32768
        assert profile["max_tokens"] == 4096
        assert profile["temperature"] == 0
        assert profile["model_id"] == "nvidia/Qwen3-8B-NVFP4"
        assert profile["capabilities"] == ["chat", "worker"]
        assert profile["status"] == "recommended"

    def test_non_profile_sections_untouched(self):
        bundle = _bundle(_instance())
        assert bundle["permissions"]["allowed_tools"] == ["access_list"]
        assert bundle["limits"]["max_turns"] == 15
        assert "loop_policy" in bundle
