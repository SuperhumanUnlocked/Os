# ---
# Header_Standard: "V1.4"
# Title: "S5 HTTP Adapter Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.HttpAdapter"
# FilePath: "Gepetto/EC/workerbee/tests/test_http_adapter.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for S5 HTTP adapter: health endpoint, /run contract,
#   error responses, Pydantic validation. Uses FastAPI TestClient
#   with mocked worker loop (no real LLM or S1 calls).
#   BL-032 AP-c1b: migrated to profile_alias-based schema
#   (11-field ProfileInfoModel, profile_alias + model_handle in RunRequest
#   and WorkerResult, app.state.profiles_by_alias cache).
# DocID: "wb-test-httpadapter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.HttpAdapter"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
#   - "pip:httpx@0.27.0"
# ---

"""
Tests for WP 3.3 Step 8 — S5 HTTP Adapter

Testing checklist coverage:
  #16  S5 /run returns valid WorkerResult JSON
  #17  S5 /health returns healthy
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.workerbee.http_adapter import app
from Gepetto.EC.workerbee.result_envelope import (
    Termination,
    WorkerResult,
)


# ============================================================================
# Helpers (BL-032 AP-c1b: profile_alias-based schema)
# ============================================================================


def _run_payload(
    task: str = "Read M2 and explain",
    profile_alias: str = "local2.vllm.qwen38b",
    model_handle: str = "nvidia/Qwen3-8B-FP4",
) -> dict:
    """Valid /run payload with 11-field ProfileInfoModel."""
    return {
        "task": task,
        "profile_alias": profile_alias,
        "model_handle": model_handle,
        "correlation_id": "corr-http-test",
        "governance_bundle": {
            "profile": {
                "profile_alias": profile_alias,
                "display_name": "Qwen3-8B-FP4",
                "runtime": "vllm",
                "model_handle": model_handle,
                "model_alias": "qwen38b",
                "device_id": "local2",
                "capabilities": ["chat", "worker"],
                "selected_context_limit": 32768,
                "context_allowed": [2048, 8192, 32768],
                "max_tokens": 2048,
                "temperature": 0,
            },
            "permissions": {
                "allowed_tools": ["access_list", "access_tree"],
                "denied_tools": ["access_write"],
            },
            "limits": {
                "max_turns": 15,
                "max_single_tool_result_chars": 12000,
            },
        },
    }


def _mock_worker_result(**overrides) -> WorkerResult:
    """WorkerResult fixture — BL-032 AP-c1b: profile_alias + model_handle."""
    defaults = dict(
        task_id="task-test123",
        correlation_id="corr-http-test",
        profile_alias="local2.vllm.qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
        termination=Termination.FINAL_ANSWER.value,
        total_turns=2,
        total_tool_calls=3,
        total_wall_clock_ms=1500,
        messages_array_tokens_final=800,
        tool_call_log=[],
        think_block_count=0,
        think_block_chars_total=0,
        final_answer="M2 has policy, flow, identity.",
    )
    defaults.update(overrides)
    return WorkerResult(**defaults)


@pytest.fixture
def client():
    """FastAPI TestClient with mocked startup state (no Lifespan)."""
    app.state.profiles_by_alias = {}
    app.state.s1_base_url = "http://127.0.0.1:8100"
    app.state.vllm_base_url = "http://192.168.50.151:8001/v1"
    return TestClient(app)


# ============================================================================
# Test #17: GET /health
# ============================================================================


class TestHealth:

    def test_health_returns_healthy(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert "profiles_loaded" in data

    def test_health_shows_profile_count(self, client):
        app.state.profiles_by_alias = {"a": None, "b": None}
        resp = client.get("/health")
        assert resp.json()["profiles_loaded"] == 2


# ============================================================================
# Test #16: POST /run returns valid WorkerResult JSON
# ============================================================================


class TestRunEndpoint:

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_run_returns_worker_result(self, mock_run, client):
        mock_run.return_value = _mock_worker_result()
        resp = client.post("/run", json=_run_payload())
        assert resp.status_code == 200
        data = resp.json()
        assert data["termination"] == "final_answer"
        assert data["final_answer"] == "M2 has policy, flow, identity."
        assert data["correlation_id"] == "corr-http-test"
        assert data["total_turns"] == 2
        assert data["total_tool_calls"] == 3

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_run_preflight_failed(self, mock_run, client):
        mock_run.return_value = _mock_worker_result(
            termination=Termination.PREFLIGHT_FAILED.value,
            final_answer=None,
            error="vLLM not reachable",
            total_turns=0,
            total_tool_calls=0,
        )
        resp = client.post("/run", json=_run_payload())
        assert resp.status_code == 200  # HTTP 200, error in body
        data = resp.json()
        assert data["termination"] == "preflight_failed"
        assert data["final_answer"] is None
        assert "vLLM" in data["error"]

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_run_passes_governance_bundle(self, mock_run, client):
        mock_run.return_value = _mock_worker_result()
        payload = _run_payload()
        client.post("/run", json=payload)
        # Verify the domain request received by worker_loop
        call_args = mock_run.call_args
        domain_req = call_args.kwargs.get("request") or call_args[0][0]
        assert domain_req.task == "Read M2 and explain"
        assert domain_req.profile_alias == "local2.vllm.qwen38b"
        assert domain_req.model_handle == "nvidia/Qwen3-8B-FP4"
        assert domain_req.governance_bundle.profile.model_handle == "nvidia/Qwen3-8B-FP4"
        assert domain_req.governance_bundle.profile.profile_alias == "local2.vllm.qwen38b"
        assert "access_list" in domain_req.governance_bundle.permissions.allowed_tools
        assert domain_req.governance_bundle.limits.max_turns == 15


# ============================================================================
# Validation errors
# ============================================================================


class TestValidation:

    def test_missing_task(self, client):
        payload = _run_payload()
        del payload["task"]
        resp = client.post("/run", json=payload)
        assert resp.status_code == 422

    def test_missing_governance_bundle(self, client):
        payload = {
            "task": "test",
            "profile_alias": "local2.vllm.qwen38b",
            "model_handle": "nvidia/Qwen3-8B-FP4",
        }
        resp = client.post("/run", json=payload)
        assert resp.status_code == 422

    def test_empty_body(self, client):
        resp = client.post("/run", json={})
        assert resp.status_code == 422


# ============================================================================
# Internal error handling
# ============================================================================


class TestErrorHandling:

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_unexpected_exception_returns_500(self, mock_run, client):
        mock_run.side_effect = RuntimeError("unexpected crash")
        resp = client.post("/run", json=_run_payload())
        assert resp.status_code == 500
        data = resp.json()
        assert data["error"] == "internal_error"
        assert "unexpected crash" in data["detail"]


# ============================================================================
# Default bootstrap
# ============================================================================


class TestBootstrapDefaults:

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_default_bootstrap_applied(self, mock_run, client):
        mock_run.return_value = _mock_worker_result()
        payload = _run_payload()
        # No bootstrap field → defaults
        client.post("/run", json=payload)
        call_args = mock_run.call_args
        domain_req = call_args.kwargs.get("request") or call_args[0][0]
        assert domain_req.bootstrap.system_prompt == "You are a Gepetto Worker Bee."
        assert domain_req.bootstrap.tool_descriptions is None

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_custom_bootstrap(self, mock_run, client):
        mock_run.return_value = _mock_worker_result()
        payload = _run_payload()
        payload["bootstrap"] = {
            "system_prompt": "You are a custom worker.",
            "pre_task_context": "Read-only access to Gepetto repo.",
        }
        client.post("/run", json=payload)
        call_args = mock_run.call_args
        domain_req = call_args.kwargs.get("request") or call_args[0][0]
        assert domain_req.bootstrap.system_prompt == "You are a custom worker."
        assert domain_req.bootstrap.pre_task_context == "Read-only access to Gepetto repo."
