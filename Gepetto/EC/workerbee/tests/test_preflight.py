# ---
# Header_Standard: "V1.4"
# Title: "S5 Preflight Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Preflight"
# FilePath: "Gepetto/EC/workerbee/tests/test_preflight.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for preflight verification: S1 health, vLLM health,
#   profile lookup (S0 Registry cache), context budget (two-invariant
#   defense-in-depth per Concept §3.7). Network checks use httpx
#   mocking; offline checks test profile lookup + budget directly.
#   BL-032 AP-c1b: fixtures migrated to profile_alias-based schema;
#   TestContextBudget + TestParseMaxModelLen rewritten for new semantics.
# DocID: "wb-test-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.Preflight"
#   - "Gepetto.EC.Registry.Models"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.1 §3.4 — Preflight Verification

Testing checklist coverage:
  #12  Missing profile → preflight error
  #13  Context budget mismatch → preflight_failed (AD-3.4, now two invariants)
  + S1 health, vLLM health, offline preflight, parse helpers
"""

from unittest.mock import patch, MagicMock

import httpx
import pytest

from Gepetto.EC.registry.models import Profile
from Gepetto.EC.workerbee.preflight import (
    PreflightResult,
    _parse_max_model_len,
    check_bootstrap_budget,
    check_context_budget,
    check_execution_profile,
    check_s1_health,
    check_vllm_health,
    run_preflight_offline,
)
from Gepetto.EC.workerbee.result_envelope import (
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
)


# ============================================================================
# Fixtures (BL-032 AP-c1b: profile_alias-based schema)
# ============================================================================


def _make_bundle(
    selected_context_limit: int = 32768,
    context_allowed: list[int] | None = None,
    profile_alias: str = "local2.vllm.qwen38b",
    model_handle: str = "nvidia/Qwen3-8B-FP4",
) -> GovernanceBundle:
    """Bundle fixture — mirrors what M² would assemble post-c1a."""
    allowed = context_allowed if context_allowed is not None else [2048, 8192, 32768]
    return GovernanceBundle(
        profile=ProfileInfo(
            profile_alias=profile_alias,
            display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_handle=model_handle,
            model_alias="qwen38b",
            device_id="local2",
            capabilities=["chat", "worker"],
            selected_context_limit=selected_context_limit,
            context_allowed=allowed,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list"],
            denied_tools=["access_write"],
        ),
        limits=Limits(max_turns=15, max_single_tool_result_chars=12000),
    )


def _make_profile(
    profile_alias: str = "local2.vllm.qwen38b",
    cli_flags_json: str = '["--max-model-len", "32768"]',
    context_allowed_json: str = "[2048, 8192, 32768]",
) -> Profile:
    """Profile fixture — realistic shape from S0 Registry (JSON-encoded fields)."""
    return Profile(
        profile_id=1,
        profile_alias=profile_alias,
        device_id="local2",
        model_alias="qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
        runtime="vllm",
        registered_at="2026-04-20T00:00:00Z",
        cli_flags_json=cli_flags_json,
        context_allowed_json=context_allowed_json,
    )


def _profiles_cache(profile: Profile | None = None) -> dict[str, Profile]:
    """Cache dict shape populated by http_adapter lifespan."""
    p = profile if profile is not None else _make_profile()
    return {p.profile_alias: p}


# ============================================================================
# S1 Health Check
# ============================================================================


class TestS1Health:
    """S1 Access Service health check."""

    def test_healthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "healthy", "workspace_root": "D:\\Lab"}
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is True
        assert ws_root == "D:\\Lab"

    def test_healthy_without_workspace_root(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "healthy"}
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is True
        assert ws_root is None

    def test_unhealthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "degraded"}
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert ws_root is None

    def test_http_error(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert "503" in result.detail
        assert ws_root is None

    def test_timeout(self):
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", side_effect=httpx.TimeoutException("timeout")):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert "timeout" in result.detail
        assert ws_root is None

    def test_connection_error(self):
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", side_effect=ConnectionError("refused")):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert ws_root is None


# ============================================================================
# vLLM Health Check (BL-032 AP-c1b: expected_model_handle)
# ============================================================================


class TestVllmHealth:
    """vLLM health + expected_model_handle loaded check."""

    def test_model_loaded(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"data": [{"id": "nvidia/Qwen3-8B-FP4"}]}
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", return_value=mock_resp):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is True

    def test_wrong_model(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"data": [{"id": "nvidia/Llama-3.1-8B"}]}
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", return_value=mock_resp):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is False
        assert "not found" in result.detail

    def test_vllm_down(self):
        with patch("Gepetto.EC.workerbee.preflight.httpx.get", side_effect=httpx.TimeoutException("timeout")):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is False


# ============================================================================
# Test #12: Profile lookup in S5 cache (BL-032 AP-c1b: Dict-lookup)
# ============================================================================


class TestExecutionProfileCheck:
    """Profile must exist in profiles_by_alias cache (no fallback cascade)."""

    def test_profile_found(self):
        check, profile = check_execution_profile(
            "local2.vllm.qwen38b", _profiles_cache()
        )
        assert check.passed is True
        assert profile is not None
        assert profile.profile_alias == "local2.vllm.qwen38b"
        assert profile.runtime == "vllm"

    def test_profile_not_found(self):
        check, profile = check_execution_profile(
            "nonexistent.alias", _profiles_cache()
        )
        assert check.passed is False
        assert profile is None
        assert "not found" in check.detail


# ============================================================================
# Test #13: Context Budget — two-invariant defense-in-depth (Concept §3.7)
# ============================================================================


class TestContextBudget:
    """
    Two invariants (authority: S5 Registry cache, not Bundle):
      1. Enum-check:  selected_context_limit ∈ profile.context_allowed
      2. Cross-check: max(context_allowed) ≤ cli_flags --max-model-len
    """

    def test_both_invariants_pass(self):
        """selected in allowed AND max(allowed) <= runtime → pass."""
        bundle = _make_bundle(
            selected_context_limit=32768,
            context_allowed=[2048, 8192, 32768],
        )
        profile = _make_profile(
            cli_flags_json='["--max-model-len", "32768"]',
            context_allowed_json="[2048, 8192, 32768]",
        )
        check = check_context_budget(bundle, profile)
        assert check.passed is True

    def test_invariant_1_fails_selected_not_in_allowed(self):
        """selected=32768 not in allowed=[2048,8192,16384] → fail."""
        bundle = _make_bundle(selected_context_limit=32768)
        # Registry profile has a narrower whitelist than bundle claims
        profile = _make_profile(
            cli_flags_json='["--max-model-len", "32768"]',
            context_allowed_json="[2048, 8192, 16384]",
        )
        check = check_context_budget(bundle, profile)
        assert check.passed is False
        assert "context_limit_not_in_allowed" in check.detail
        assert "32768" in check.detail

    def test_invariant_2_fails_allowed_exceeds_runtime(self):
        """max(allowed)=65536 > runtime_max=32768 → fail (Profile-script drift)."""
        bundle = _make_bundle(
            selected_context_limit=32768,
            context_allowed=[32768, 65536],
        )
        profile = _make_profile(
            cli_flags_json='["--max-model-len", "32768"]',
            context_allowed_json="[32768, 65536]",
        )
        check = check_context_budget(bundle, profile)
        assert check.passed is False
        assert "context_allowed_exceeds_runtime" in check.detail
        assert "65536" in check.detail
        assert "32768" in check.detail

    def test_missing_max_model_len_passes(self):
        """cli_flags has no --max-model-len → runtime_max=None, invariant 2 silent."""
        bundle = _make_bundle(selected_context_limit=32768)
        profile = _make_profile(
            cli_flags_json='["--enable-auto-tool-choice"]',
            context_allowed_json="[2048, 8192, 32768]",
        )
        check = check_context_budget(bundle, profile)
        assert check.passed is True

    def test_equals_syntax_flag_honored(self):
        """cli_flags uses --max-model-len=N equals syntax → parser still picks it up."""
        bundle = _make_bundle(selected_context_limit=32768)
        profile = _make_profile(
            cli_flags_json='["--max-model-len=32768"]',
            context_allowed_json="[2048, 8192, 32768]",
        )
        check = check_context_budget(bundle, profile)
        assert check.passed is True

    def test_empty_allowed_fails_invariant_1(self):
        """allowed=[] (e.g. Ollama profile) → selected not in [] → invariant 1 fail."""
        bundle = _make_bundle(
            selected_context_limit=32768,
            context_allowed=[],
        )
        profile = _make_profile(
            cli_flags_json='[]',
            context_allowed_json="[]",
        )
        check = check_context_budget(bundle, profile)
        assert check.passed is False
        assert "context_limit_not_in_allowed" in check.detail


# ============================================================================
# _parse_max_model_len helper (BL-032 AP-c1b: renamed + equals-syntax support)
# ============================================================================


class TestParseMaxModelLen:
    """Extract --max-model-len from a cli_flags list."""

    def test_separate_tokens(self):
        assert _parse_max_model_len(["--max-model-len", "32768"]) == 32768

    def test_equals_syntax(self):
        assert _parse_max_model_len(["--max-model-len=32768"]) == 32768

    def test_missing_flag(self):
        assert _parse_max_model_len(["--gpu-memory-utilization", "0.90"]) is None

    def test_empty_flags(self):
        assert _parse_max_model_len([]) is None

    def test_malformed_value(self):
        """--max-model-len <non-integer> → None, no exception."""
        assert _parse_max_model_len(["--max-model-len", "invalid"]) is None


# ============================================================================
# Offline preflight (BL-032 AP-c1b: single alias source from bundle)
# ============================================================================


class TestOfflinePreflight:
    """Offline preflight: profile lookup + context budget (no network)."""

    def test_all_pass(self):
        bundle = _make_bundle(selected_context_limit=32768)
        result = run_preflight_offline(bundle, _profiles_cache())
        assert result.passed is True
        assert result.profile is not None
        assert len(result.failed_checks) == 0

    def test_profile_missing_fails(self):
        bundle = _make_bundle(profile_alias="nonexistent.alias")
        result = run_preflight_offline(bundle, _profiles_cache())
        assert result.passed is False
        assert any("not found" in c.detail for c in result.failed_checks)

    def test_budget_mismatch_fails(self):
        """selected=65536 not in allowed=[2048,8192,32768] → fail invariant 1."""
        bundle = _make_bundle(selected_context_limit=65536)
        result = run_preflight_offline(bundle, _profiles_cache())
        assert result.passed is False
        assert any(
            "context_limit_not_in_allowed" in c.detail
            for c in result.failed_checks
        )

    def test_failure_summary(self):
        bundle = _make_bundle(profile_alias="nonexistent.alias")
        result = run_preflight_offline(bundle, _profiles_cache())
        assert "not found" in result.failure_summary

    def test_passed_summary(self):
        bundle = _make_bundle(selected_context_limit=32768)
        result = run_preflight_offline(bundle, _profiles_cache())
        assert result.failure_summary == "all checks passed"


# ============================================================================
# WP 3.2.3: Bootstrap Budget Check (AD-3.10) — unchanged semantics
# ============================================================================


class TestBootstrapBudget:
    """check_bootstrap_budget: exported for worker_loop.py, not in run_preflight."""

    def test_normal_content_passes(self):
        result = check_bootstrap_budget(
            system_prompt="A" * 2000,
            pre_task_context="B" * 1000,
        )
        assert result.passed is True
        assert "3000 chars" in result.detail

    def test_oversized_content_fails(self):
        result = check_bootstrap_budget(
            system_prompt="A" * 10000,
            pre_task_context="B" * 5000,
        )
        assert result.passed is False
        assert "bootstrap_too_large" in result.detail
        assert "15000 chars" in result.detail

    def test_none_values_treated_as_empty(self):
        result = check_bootstrap_budget(system_prompt=None, pre_task_context=None)
        assert result.passed is True
        assert "0 chars" in result.detail

    def test_custom_max_chars(self):
        result = check_bootstrap_budget(
            system_prompt="A" * 500,
            pre_task_context=None,
            max_chars=400,
        )
        assert result.passed is False

    def test_exact_limit_passes(self):
        result = check_bootstrap_budget(
            system_prompt="A" * 12000,
            pre_task_context=None,
            max_chars=12000,
        )
        assert result.passed is True
