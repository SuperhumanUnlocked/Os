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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for preflight verification: S1 health and runtime health/model
#   identity. Context ceiling validation is owned by resolve_context_budget.
# DocID: "wb-test-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.Preflight"
# DependsOn:
#   - "pip:pytest"
# ---

"""
Preflight coverage for the two live dependency checks.
"""

from unittest.mock import MagicMock, patch

import httpx2

from Gepetto.EC.workerbee.preflight import (
    check_s1_health,
    check_vllm_health,
    run_preflight,
)
from Gepetto.EC.workerbee.result_envelope import (
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
)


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
        ),
        limits=Limits(max_turns=15, max_single_tool_result_chars=12000),
    )


class TestS1Health:

    def test_healthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "healthy", "workspace_root": "D:\\Lab"}
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is True
        assert ws_root == "D:\\Lab"

    def test_healthy_without_workspace_root(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "healthy"}
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is True
        assert ws_root is None

    def test_unhealthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "degraded"}
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert ws_root is None

    def test_http_error(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert "503" in result.detail
        assert ws_root is None

    def test_timeout(self):
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", side_effect=httpx2.TimeoutException("timeout")):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert "timeout" in result.detail
        assert ws_root is None

    def test_connection_error(self):
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", side_effect=ConnectionError("refused")):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        assert ws_root is None


class TestVllmHealth:

    def test_model_loaded(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"data": [{"id": "nvidia/Qwen3-8B-FP4"}]}
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is True

    def test_wrong_model(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"data": [{"id": "nvidia/Llama-3.1-8B"}]}
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is False
        assert "not found" in result.detail

    def test_vllm_down(self):
        with patch("Gepetto.EC.workerbee.preflight.httpx2.get", side_effect=httpx2.TimeoutException("timeout")):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is False


class TestCombinedPreflight:

    def test_two_dependency_checks_pass(self):
        s1 = MagicMock(status_code=200)
        s1.json.return_value = {"status": "healthy"}
        runtime = MagicMock(status_code=200)
        runtime.json.return_value = {"data": [{"id": "nvidia/Qwen3-8B-FP4"}]}
        with patch(
            "Gepetto.EC.workerbee.preflight.httpx2.get",
            side_effect=[s1, runtime],
        ):
            result = run_preflight(
                _make_bundle(), "http://access", "http://runtime/v1"
            )
        assert result.passed is True
        assert [check.name for check in result.checks] == ["s1_health", "vllm_health"]
        assert result.failure_summary == "all checks passed"


# Bootstrap Budget Check (AD-3.10)


class TestBootstrapBudget:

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
