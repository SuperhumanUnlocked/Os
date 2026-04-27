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
#   execution profile match, context budget (AD-3.4). Network checks
#   use httpx mocking; offline checks test profile + budget directly.
# DocID: "wb-test-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.Preflight"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.1 §3.4 — Preflight Verification

Testing checklist coverage:
  #12  Missing execution profile → preflight error (profile_not_found)
  #13  Context budget mismatch → preflight_failed (AD-3.4)
  + S1 health, vLLM health, offline preflight, extraction helpers
"""

from unittest.mock import patch, MagicMock

import httpx
import pytest

from Gepetto.EC.workerbee.execution_profiles import ExecutionProfile
from Gepetto.EC.workerbee.preflight import (
    PreflightResult,
    _extract_max_model_len,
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
# Helpers
# ============================================================================


def _make_bundle(context_limit: int = 32768, model_id: str = "nvidia/Qwen3-8B-FP4") -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id=model_id,
            capabilities=["chat", "worker"],
            context_limit=context_limit,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list"],
            denied_tools=["access_write"],
        ),
        limits=Limits(max_turns=15, max_single_tool_result_chars=12000),
    )


def _make_exec_profile(max_model_len: int = 32768) -> ExecutionProfile:
    return ExecutionProfile(
        model_id="nvidia/Qwen3-8B-FP4",
        parser="hermes",
        fc_capability="native",
        vllm_flags=[
            "--enable-auto-tool-choice",
            "--tool-call-parser hermes",
            f"--max-model-len {max_model_len}",
        ],
    )


def _profiles_dict(max_model_len: int = 32768) -> dict[str, ExecutionProfile]:
    return {"nvidia/Qwen3-8B-FP4": _make_exec_profile(max_model_len)}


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
# vLLM Health Check
# ============================================================================


class TestVllmHealth:
    """vLLM health + model loaded check."""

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
# Test #12: Missing execution profile → profile_not_found
# ============================================================================


class TestExecutionProfileCheck:
    """Execution profile must exist for the requested model."""

    def test_profile_found(self):
        check, profile = check_execution_profile("nvidia/Qwen3-8B-FP4", _profiles_dict())
        assert check.passed is True
        assert profile is not None
        assert profile.parser == "hermes"

    def test_profile_not_found(self):
        check, profile = check_execution_profile("nonexistent", _profiles_dict())
        assert check.passed is False
        assert profile is None
        assert "not found" in check.detail


# ============================================================================
# Test #13: Context budget mismatch → preflight_failed (AD-3.4)
# ============================================================================


class TestContextBudget:
    """Governance context_limit must be ≤ runtime --max-model-len."""

    def test_budget_ok_equal(self):
        """context_limit == max-model-len → passes."""
        profile = _make_exec_profile(max_model_len=32768)
        check = check_context_budget(32768, profile)
        assert check.passed is True

    def test_budget_ok_less(self):
        """context_limit < max-model-len → passes."""
        profile = _make_exec_profile(max_model_len=32768)
        check = check_context_budget(16384, profile)
        assert check.passed is True

    def test_budget_mismatch(self):
        """context_limit > max-model-len → fails."""
        profile = _make_exec_profile(max_model_len=16384)
        check = check_context_budget(32768, profile)
        assert check.passed is False
        assert "context_budget_mismatch" in check.detail
        assert "32768" in check.detail
        assert "16384" in check.detail

    def test_missing_max_model_len(self):
        """Profile without --max-model-len in flags → fails."""
        profile = ExecutionProfile(
            model_id="test",
            parser="hermes",
            fc_capability="native",
            vllm_flags=["--enable-auto-tool-choice"],
        )
        check = check_context_budget(32768, profile)
        assert check.passed is False
        assert "cannot determine" in check.detail


# ============================================================================
# _extract_max_model_len helper
# ============================================================================


class TestExtractMaxModelLen:
    """Extract --max-model-len from vllm_flags."""

    def test_single_string_flag(self):
        assert _extract_max_model_len(["--max-model-len 32768"]) == 32768

    def test_missing_flag(self):
        assert _extract_max_model_len(["--enable-auto-tool-choice"]) is None

    def test_empty_flags(self):
        assert _extract_max_model_len([]) is None

    def test_mixed_flags(self):
        flags = [
            "--enable-auto-tool-choice",
            "--tool-call-parser hermes",
            "--max-model-len 16384",
        ]
        assert _extract_max_model_len(flags) == 16384


# ============================================================================
# Offline preflight (no network, profile + budget only)
# ============================================================================


class TestOfflinePreflight:
    """Offline preflight checks profile existence + context budget."""

    def test_all_pass(self):
        bundle = _make_bundle(context_limit=32768)
        result = run_preflight_offline(bundle, "nvidia/Qwen3-8B-FP4", _profiles_dict(32768))
        assert result.passed is True
        assert result.execution_profile is not None
        assert len(result.failed_checks) == 0

    def test_profile_missing_fails(self):
        bundle = _make_bundle()
        result = run_preflight_offline(bundle, "nonexistent", _profiles_dict())
        assert result.passed is False
        assert any("not found" in c.detail for c in result.failed_checks)

    def test_budget_mismatch_fails(self):
        bundle = _make_bundle(context_limit=65536)
        result = run_preflight_offline(bundle, "nvidia/Qwen3-8B-FP4", _profiles_dict(32768))
        assert result.passed is False
        assert any("context_budget_mismatch" in c.detail for c in result.failed_checks)

    def test_failure_summary(self):
        bundle = _make_bundle()
        result = run_preflight_offline(bundle, "nonexistent", _profiles_dict())
        assert "not found" in result.failure_summary

    def test_passed_summary(self):
        bundle = _make_bundle(context_limit=32768)
        result = run_preflight_offline(bundle, "nvidia/Qwen3-8B-FP4", _profiles_dict(32768))
        assert result.failure_summary == "all checks passed"


# ============================================================================
# WP 3.2.3: Bootstrap Budget Check (AD-3.10)
# ============================================================================


class TestBootstrapBudget:
    """Test check_bootstrap_budget for oversized/normal content."""

    def test_normal_content_passes(self):
        """#7: Normal bootstrap content passes budget check."""
        from Gepetto.EC.workerbee.preflight import check_bootstrap_budget
        result = check_bootstrap_budget(
            system_prompt="A" * 2000,
            pre_task_context="B" * 1000,
        )
        assert result.passed is True
        assert "3000 chars" in result.detail

    def test_oversized_content_fails(self):
        """#8: Oversized bootstrap fails budget check."""
        from Gepetto.EC.workerbee.preflight import check_bootstrap_budget
        result = check_bootstrap_budget(
            system_prompt="A" * 10000,
            pre_task_context="B" * 5000,
        )
        assert result.passed is False
        assert "bootstrap_too_large" in result.detail
        assert "15000 chars" in result.detail

    def test_none_values_treated_as_empty(self):
        """None system_prompt or pre_task_context counted as 0 chars."""
        from Gepetto.EC.workerbee.preflight import check_bootstrap_budget
        result = check_bootstrap_budget(system_prompt=None, pre_task_context=None)
        assert result.passed is True
        assert "0 chars" in result.detail

    def test_custom_max_chars(self):
        """Custom threshold is respected."""
        from Gepetto.EC.workerbee.preflight import check_bootstrap_budget
        result = check_bootstrap_budget(
            system_prompt="A" * 500,
            pre_task_context=None,
            max_chars=400,
        )
        assert result.passed is False

    def test_exact_limit_passes(self):
        """Content exactly at the limit passes."""
        from Gepetto.EC.workerbee.preflight import check_bootstrap_budget
        result = check_bootstrap_budget(
            system_prompt="A" * 12000,
            pre_task_context=None,
            max_chars=12000,
        )
        assert result.passed is True
