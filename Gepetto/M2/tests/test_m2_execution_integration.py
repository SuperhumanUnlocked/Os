# ---
# Header_Standard: "V1.4"
# Title: "M2 /execute -> S5/S2 routing integration tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.ExecutionIntegration"
# FilePath: "Gepetto/M2/tests/test_m2_execution_integration.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Integration tests for M2's /execute routing: Heavy worker path (M2 -> S5 /run
#   with governance bundle from registry columns), ollama pass-through (M2 -> S2,
#   no DB lookup), and worker-unavailable -> 503 (AD-3.7). Relocated here from the
#   S5 workerbee suite (BL-063 AP-7 F-A): these exercise M2 endpoints, so they live
#   with M2 and inherit the M2 conftest caller-gate bypass.
# DocID: "m2-test-execution-integration-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
# ---

"""M2 /execute -> S5/S2 routing integration (Heavy worker, ollama, unavailable)."""

import json
from unittest.mock import patch, MagicMock, AsyncMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.M2.service import app as m2_app

# Canonical UUIDv4 — /execute hard-rejects a missing/non-canonical id.
CANON = "11111111-1111-4111-8111-111111111111"


WORKER_POLICY_INTEG = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {
        "internal_2": {
            "allowed_tools": ["access_list", "access_tree"],
        },
    },
}

TS = "2026-03-22T12:00:00+00:00"


def _make_running_vllm() -> RuntimeInstance:
    """Build a worker-capable, running vLLM RuntimeInstance with governance fields."""
    return RuntimeInstance(
        runtime_profile_id="vllm-qwen8b-nvfp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities=json.dumps({"openai_chat": True, "tools": True, "json_mode": True}),
        runtime_status="running",
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=32768,
        context_ui_max=32768,
    )


def _patched_store(instances: list[RuntimeInstance]) -> MagicMock:
    """Mock RegistryStore for M2 /execute.

    Handler pattern is `store = _get_fresh_store(); with store: store.foo()` —
    the outer `store` reference is reused inside the with-block (no `as` clause),
    so the same mock must expose store methods AND behave as a context manager.
    MagicMock provides __enter__/__exit__ automatically (return values are
    unused here because the handler does not bind them).
    """
    store = MagicMock()
    store.list_instances_for_model.return_value = instances
    # _resolve_llm_endpoint reads via get_running_heavy_instance; running first
    running = next((i for i in instances if i.runtime_status == "RUNNING"), None)
    store.get_running_heavy_instance.return_value = running
    return store


@pytest.fixture
def m2_client():
    """TestClient with M2 app state primed for /execute routing tests."""
    m2_app.state.worker_policy = WORKER_POLICY_INTEG
    m2_app.state.worker_instructions = {}
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    m2_app.state.agent_url = "http://127.0.0.1:8000"
    return TestClient(m2_app)


class TestM2ToS5Flow:
    """M2 /execute -> S5 /run with governance bundle (worker-capable Heavy)."""

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("Gepetto.M2.service.forward_to_s5")
    def test_execute_worker_forwards_to_s5(self, mock_forward, mock_s5_avail, m2_client):
        mock_forward.return_value = {
            "task_id": "task-integ-001",
            "termination": "final_answer",
            "final_answer": "M2 has 4 subsystems.",
            "total_turns": 2,
            "total_tool_calls": 3,
        }
        store_mock = _patched_store([_make_running_vllm()])

        with patch("Gepetto.M2.service._get_fresh_store", return_value=store_mock):
            resp = m2_client.post("/execute", json={
                "message": "Read M2 and explain",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "correlation_id": CANON,
            })

        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

        # Verify governance bundle reached forward_to_s5 with column-derived fields
        mock_forward.assert_called_once()
        kwargs = mock_forward.call_args.kwargs
        bundle = kwargs["bundle"]
        assert bundle is not None
        assert bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-NVFP4"
        assert bundle["profile"]["max_tokens"] == 4096
        assert bundle["profile"]["context_limit"] == 32768


class TestM2ToS2Flow:
    """M2 /execute -> S2 ollama pass-through (ollama runtimes are never a worker target)."""

    def test_execute_chat_forwards_to_s2_ollama(self, m2_client):
        """Ollama runtime -> forward_to_s2_ollama, no DB lookup, no governance."""
        mock_fwd = AsyncMock(return_value={
            "content": "Hello from Ollama",
            "model": "qwen2.5:32b",
            "tokens": {},
        })

        with patch("Gepetto.M2.service.forward_to_s2_ollama", mock_fwd):
            resp = m2_client.post("/execute", json={
                "message": "Hello",
                "runtime": "ollama",
                "model_id": "qwen2.5:32b",
                "correlation_id": CANON,
            })

        assert resp.status_code == 200
        mock_fwd.assert_called_once()
        data = resp.json()
        # normalize_s2_response stamps the runtime back onto the response
        assert data["runtime"] == "ollama"
        assert data["content"] == "Hello from Ollama"


class TestM2WorkerUnavailable:
    """AD-3.7: Worker-capable model + S5 unreachable -> explicit 503."""

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=False)
    def test_worker_unavailable_503(self, mock_s5_avail, m2_client):
        store_mock = _patched_store([_make_running_vllm()])

        with patch("Gepetto.M2.service._get_fresh_store", return_value=store_mock):
            resp = m2_client.post("/execute", json={
                "message": "Read M2",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "correlation_id": CANON,
            })

        assert resp.status_code == 503
        assert "worker_unavailable" in resp.json()["reason"]
