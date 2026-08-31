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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for S5 HTTP adapter: health endpoint, /run contract,
#   error responses, Pydantic validation. Uses FastAPI TestClient
#   with mocked worker loop (no real LLM or S1 calls).
# DocID: "wb-test-httpadapter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.HttpAdapter"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
#   - "pip:httpx2"
# ---

"""
S5 HTTP adapter coverage: /run returns valid WorkerResult JSON; /health returns healthy.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.workerbee.http_adapter import app
from Gepetto.EC.workerbee.result_envelope import (
    Termination,
    WorkerResult,
)


def _run_payload(
    task: str = "Read M2 and explain",
    profile: str = "nvidia/Qwen3-8B-FP4",
) -> dict:
    return {
        "task": task,
        "model_id": profile,
        "correlation_id": "corr-http-test",
        "governance_bundle": {
            "profile": {
                "model_display_name": "Qwen3-8B-FP4",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-FP4",
                "capabilities": ["chat", "worker"],
                "context_limit": 32768,
                "max_tokens": 2048,
                "temperature": 0,
            },
            "permissions": {
                "allowed_tools": ["access_list", "access_tree"],
            },
            "limits": {
                "max_turns": 15,
                "max_single_tool_result_chars": 12000,
            },
        },
    }


def _mock_worker_result(**overrides) -> WorkerResult:
    defaults = dict(
        task_id="task-test123",
        correlation_id="corr-http-test",
        model_id="nvidia/Qwen3-8B-FP4",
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
    """FastAPI TestClient with mocked startup state."""
    app.state.execution_profiles = {}
    app.state.s1_base_url = "http://127.0.0.1:8100"
    app.state.vllm_base_url = "http://192.168.50.151:8001/v1"
    return TestClient(app)


# Test #17: GET /health


class TestHealth:

    def test_health_returns_healthy(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert "profiles_loaded" in data

    def test_health_shows_profile_count(self, client):
        app.state.execution_profiles = {"a": None, "b": None}
        resp = client.get("/health")
        assert resp.json()["profiles_loaded"] == 2


# Test #16: POST /run returns valid WorkerResult JSON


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
    def test_per_request_llm_endpoint_wins_over_startup_projection(
        self, mock_run, client
    ):
        mock_run.return_value = _mock_worker_result()
        payload = _run_payload()
        payload["llm_endpoint"] = "http://runtime-target.test:8002/v1"

        response = client.post("/run", json=payload)

        assert response.status_code == 200
        assert (
            mock_run.call_args.kwargs["vllm_base_url"]
            == "http://runtime-target.test:8002/v1"
        )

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
        call_args = mock_run.call_args
        domain_req = call_args.kwargs.get("request") or call_args[0][0]
        assert domain_req.task == "Read M2 and explain"
        assert domain_req.governance_bundle.profile.model_id == "nvidia/Qwen3-8B-FP4"
        assert "access_list" in domain_req.governance_bundle.permissions.allowed_tools
        assert domain_req.governance_bundle.limits.max_turns == 15

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_debug_think_blocks_defaults_off(self, mock_run, client):
        """M2 never sets it, so the normal path is unchanged."""
        mock_run.return_value = _mock_worker_result()
        client.post("/run", json=_run_payload())
        assert mock_run.call_args.kwargs["debug_think_blocks"] is False

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_debug_think_blocks_reaches_the_loop(self, mock_run, client):
        """The flag was dead before BL-077 AP-1: the loop accepted it, nothing
        ever passed it. It is now reachable from this boundary."""
        mock_run.return_value = _mock_worker_result()
        payload = _run_payload()
        payload["debug_think_blocks"] = True
        client.post("/run", json=payload)
        assert mock_run.call_args.kwargs["debug_think_blocks"] is True

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_context_budget_events_survive_to_the_response(self, mock_run, client):
        """The event record must reach M2 over the wire, not stop at S5."""
        events = [{
            "turn": 1, "anchor": None, "delta_tokens": 900,
            "predicted_input": 1210, "actual_input": 1284,
            "residual": 74, "completion_tokens": 88,
        }]
        mock_run.return_value = _mock_worker_result(context_budget_events=events)
        resp = client.post("/run", json=_run_payload())
        assert resp.json()["context_budget_events"] == events


class TestValidation:

    def test_missing_task(self, client):
        payload = _run_payload()
        del payload["task"]
        resp = client.post("/run", json=payload)
        assert resp.status_code == 422

    def test_missing_governance_bundle(self, client):
        payload = {"task": "test", "model_id": "test"}
        resp = client.post("/run", json=payload)
        assert resp.status_code == 422

    def test_empty_body(self, client):
        resp = client.post("/run", json={})
        assert resp.status_code == 422


class TestErrorHandling:

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_unexpected_exception_returns_500(self, mock_run, client):
        mock_run.side_effect = RuntimeError("unexpected crash")
        resp = client.post("/run", json=_run_payload())
        assert resp.status_code == 500
        data = resp.json()
        assert data["error"] == "internal_error"
        assert "unexpected crash" in data["detail"]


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
        # tool_descriptions removed in BL-123 AP-3 (D10-h): the boundary must no
        # longer carry a slot nothing reads.
        assert not hasattr(domain_req.bootstrap, "tool_descriptions")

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
