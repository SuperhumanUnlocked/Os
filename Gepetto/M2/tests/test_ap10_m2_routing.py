# ---
# Header_Standard: "V1.4"
# Title: "AP-10 M2 Routing Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.AP10"
# FilePath: "Gepetto/M2/tests/test_ap10_m2_routing.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   AP-10 tests for AP-9 M2 routing generalization.
#   Covers: normalize_s2_response, forward_to_s2_ollama,
#   /api/profiles Ollama sync, /execute Ollama + Heavy paths.
# DocID: "m2-test-ap10-001"
# ---

"""
AP-10: M2 Routing Tests

Test coverage:
  - normalize_s2_response: Ollama, Heavy, error passthrough
  - forward_to_s2_ollama: payload, error, timeout
  - /api/profiles: Ollama sync (agent up/down/unconfigured)
  - /execute: Ollama primary path, Heavy fallback, max_tokens
"""

import asyncio
from unittest.mock import patch, MagicMock, AsyncMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.M2.flow.execution_router import (
    normalize_s2_response,
    forward_to_s2_ollama,
)
from Gepetto.M2.service import app as m2_app


# ============================================================================
# Fixtures
# ============================================================================


def _ri_heavy(**overrides) -> RuntimeInstance:
    defaults = dict(
        runtime_profile_id="vllm-qwen8b-nvfp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated="2026-04-07T00:00:00Z",
        registered_at="2026-04-07T00:00:00Z",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities='{"openai_chat": true, "tools": true, "json_mode": true}',
        runtime_status="running",
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="supported",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=32768,
        context_ui_max=32768,
    )
    defaults.update(overrides)
    return RuntimeInstance(**defaults)


WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {"internal_2": {"allowed_tools": ["access_list"]}},
}


@pytest.fixture
def ap10_client():
    """M2 TestClient with a Heavy instance available via DB lookup."""
    m2_app.state.worker_policy = WORKER_POLICY
    m2_app.state.worker_instructions = {}
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    m2_app.state.agent_url = "http://192.168.50.151:8000"

    mock_store = MagicMock()

    def _lookup(mid, **kw):
        if mid == "nvidia/Qwen3-8B-NVFP4":
            return [_ri_heavy()]
        return []

    mock_store.list_instances_for_model.side_effect = _lookup
    mock_store.list_instances.return_value = [_ri_heavy()]

    with patch("Gepetto.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(m2_app)


# ============================================================================
# normalize_s2_response (IC-13)
# ============================================================================


class TestNormalizeS2Response:
    """Unit tests for normalize_s2_response (IC-13)."""

    def test_ollama_success(self):
        raw = {"content": "Hello", "model": "qwen2.5:32b", "tokens": {"prompt": 10, "completion": 5, "total": 15}}
        result = normalize_s2_response(raw, "ollama", "corr-001")
        assert result["content"] == "Hello"
        assert result["model"] == "qwen2.5:32b"
        assert result["runtime"] == "ollama"
        assert result["tokens"]["total"] == 15
        assert result["correlation_id"] == "corr-001"

    def test_heavy_success_with_extras(self):
        raw = {
            "content": "World", "model": "qwen3", "tokens": {},
            "context_trimmed": True, "messages_dropped": 3,
        }
        result = normalize_s2_response(raw, "vllm", "corr-002")
        assert result["runtime"] == "vllm"
        assert result["context_trimmed"] is True
        assert result["messages_dropped"] == 3

    def test_heavy_success_without_extras(self):
        raw = {"content": "OK", "model": "m", "tokens": {}}
        result = normalize_s2_response(raw, "vllm", "corr-003")
        assert "context_trimmed" not in result
        assert "messages_dropped" not in result

    def test_error_passthrough(self):
        raw = {"error": "s2_error", "detail": "HTTP 503"}
        result = normalize_s2_response(raw, "ollama", "corr-004")
        assert result["error"] == "s2_error"
        assert result["detail"] == "HTTP 503"
        assert result["correlation_id"] == "corr-004"

    def test_missing_fields_default(self):
        raw = {}
        result = normalize_s2_response(raw, "ollama", "corr-005")
        assert result["content"] == ""
        assert result["model"] == ""
        assert result["tokens"] == {}


# ============================================================================
# forward_to_s2_ollama — unit tests
# ============================================================================


class TestForwardToS2Ollama:
    """Unit tests for forward_to_s2_ollama."""

    def test_payload_format(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hi", "model": "qwen2.5:32b", "tokens": {}}

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            asyncio.run(forward_to_s2_ollama(
                "http://localhost:8000", "Hello", "qwen2.5:32b", "corr-010", max_tokens=1024,
            ))

        payload = mock_client.post.call_args.kwargs.get("json")
        assert payload["model"] == "qwen2.5:32b"
        assert payload["messages"][0] == {"role": "user", "content": "Hello"}
        assert payload["max_tokens"] == 1024
        url = mock_client.post.call_args[0][0]
        assert "/api/ollama/chat" in url

    def test_error_response(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 502
        mock_resp.text = "Ollama not reachable"

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(forward_to_s2_ollama(
                "http://localhost:8000", "Hi", "qwen2.5:32b", "corr-011",
            ))
        assert result["error"] == "s2_ollama_error"

    def test_timeout(self):
        import httpx
        mock_client = AsyncMock()
        mock_client.post.side_effect = httpx.TimeoutException("timeout")

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(forward_to_s2_ollama(
                "http://localhost:8000", "Hi", "qwen2.5:32b", "corr-012",
            ))
        assert result["error"] == "s2_ollama_timeout"

    def test_unreachable(self):
        mock_client = AsyncMock()
        mock_client.post.side_effect = ConnectionError("refused")

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(forward_to_s2_ollama(
                "http://localhost:8000", "Hi", "qwen2.5:32b", "corr-013",
            ))
        assert result["error"] == "s2_ollama_unreachable"


# ============================================================================
# /execute — Ollama pass-through (Phase 3.1)
# ============================================================================


class TestExecuteOllamaPath:
    """Tests for /execute with runtime='ollama' (pass-through, no DB lookup)."""

    @patch("Gepetto.M2.service.forward_to_s2_ollama", new_callable=AsyncMock)
    def test_ollama_routes_to_s2_ollama(self, mock_fwd, ap10_client):
        """runtime='ollama' → forward_to_s2_ollama, no DB lookup."""
        mock_fwd.return_value = {"content": "Ollama says hi", "model": "qwen2.5:32b", "tokens": {}}

        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "ollama",
            "model_id": "qwen2.5:32b",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["runtime"] == "ollama"
        assert data["content"] == "Ollama says hi"
        mock_fwd.assert_called_once()

    @patch("Gepetto.M2.service.forward_to_s2_ollama", new_callable=AsyncMock)
    def test_ollama_max_tokens_passed_through(self, mock_fwd, ap10_client):
        """max_tokens forwarded to forward_to_s2_ollama."""
        mock_fwd.return_value = {"content": "OK", "model": "qwen2.5:32b", "tokens": {}}

        ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "ollama",
            "model_id": "qwen2.5:32b",
            "max_tokens": 512,
        })
        call_kwargs = mock_fwd.call_args.kwargs
        assert call_kwargs["max_tokens"] == 512

    def test_ollama_without_model_id_returns_400(self, ap10_client):
        """runtime='ollama' without model_id → 400."""
        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "ollama",
        })
        assert resp.status_code == 400
        assert resp.json()["error"] == "missing_model_id"


# ============================================================================
# /execute — Heavy lookup errors (Phase 3.1)
# ============================================================================


class TestExecuteHeavyLookup:
    """Tests for /execute Heavy path (DB lookup)."""

    def test_unknown_model_id_returns_404(self, ap10_client):
        """Unknown Heavy model_id → 404 model_not_found."""
        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "vllm",
            "model_id": "nonexistent/model",
        })
        assert resp.status_code == 404
        assert resp.json()["error"] == "model_not_found"

    def test_heavy_without_model_id_returns_400(self, ap10_client):
        """runtime='vllm' without model_id → 400."""
        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "vllm",
        })
        assert resp.status_code == 400
        assert resp.json()["error"] == "missing_model_id"


# Phase 3.1: TestProfilesOllamaSync removed — sync_ollama_instances no longer
# called from /api/profiles. Ollama is served live via Agent shortcut, no DB sync.
