"""
Preflight coverage for the two live dependency checks.
"""

from unittest.mock import MagicMock, patch

import httpx2
import pytest

from os_organism.EC.workerbee.preflight import (
    check_s1_health,
    check_vllm_health,
    run_preflight,
)
from os_organism.EC.workerbee.result_envelope import (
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
        with patch("os_organism.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is True
        assert ws_root == "D:\\Lab"

    def test_healthy_without_workspace_root(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "healthy"}
        with patch("os_organism.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is True
        assert ws_root is None

    @pytest.mark.parametrize("patch_kwargs,detail_fragment", [
        (
            lambda: {"return_value": MagicMock(
                status_code=200, **{"json.return_value": {"status": "degraded"}},
            )},
            None,
        ),
        (lambda: {"return_value": MagicMock(status_code=503)}, "503"),
        (lambda: {"side_effect": httpx2.TimeoutException("timeout")}, "timeout"),
        (lambda: {"side_effect": ConnectionError("refused")}, None),
    ], ids=["unhealthy", "http_error", "timeout", "connection_error"])
    def test_unhealthy(self, patch_kwargs, detail_fragment):
        with patch("os_organism.EC.workerbee.preflight.httpx2.get", **patch_kwargs()):
            result, ws_root = check_s1_health("http://127.0.0.1:8100")
        assert result.passed is False
        if detail_fragment is not None:
            assert detail_fragment in result.detail
        assert ws_root is None


class TestVllmHealth:

    def test_model_loaded(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"data": [{"id": "nvidia/Qwen3-8B-FP4"}]}
        with patch("os_organism.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is True

    def test_wrong_model(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"data": [{"id": "nvidia/Llama-3.1-8B"}]}
        with patch("os_organism.EC.workerbee.preflight.httpx2.get", return_value=mock_resp):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is False
        assert "not found" in result.detail

    def test_vllm_down(self):
        with patch("os_organism.EC.workerbee.preflight.httpx2.get", side_effect=httpx2.TimeoutException("timeout")):
            result = check_vllm_health("http://spark:8001/v1", "nvidia/Qwen3-8B-FP4")
        assert result.passed is False


class TestCombinedPreflight:

    def test_two_dependency_checks_pass(self):
        s1 = MagicMock(status_code=200)
        s1.json.return_value = {"status": "healthy"}
        runtime = MagicMock(status_code=200)
        runtime.json.return_value = {"data": [{"id": "nvidia/Qwen3-8B-FP4"}]}
        with patch(
            "os_organism.EC.workerbee.preflight.httpx2.get",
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

    @pytest.mark.parametrize("system_prompt,pre_task_context,max_chars,passed,fragments", [
        # Normal bootstrap content passes budget check.
        ("A" * 2000, "B" * 1000, None, True, ("3000 chars",)),
        # Oversized bootstrap fails budget check.
        ("A" * 10000, "B" * 5000, None, False, ("bootstrap_too_large", "15000 chars")),
        # None system_prompt or pre_task_context counted as 0 chars.
        (None, None, None, True, ("0 chars",)),
        # Custom threshold is respected.
        ("A" * 500, None, 400, False, ()),
        # Content exactly at the limit passes.
        ("A" * 12000, None, 12000, True, ()),
    ], ids=[
        "normal_content_passes",
        "oversized_content_fails",
        "none_values_treated_as_empty",
        "custom_max_chars",
        "exact_limit_passes",
    ])
    def test_normal_content_passes(
        self, system_prompt, pre_task_context, max_chars, passed, fragments,
    ):
        from os_organism.EC.workerbee.preflight import check_bootstrap_budget
        extra = {} if max_chars is None else {"max_chars": max_chars}
        result = check_bootstrap_budget(
            system_prompt=system_prompt,
            pre_task_context=pre_task_context,
            **extra,
        )
        assert result.passed is passed
        for fragment in fragments:
            assert fragment in result.detail
