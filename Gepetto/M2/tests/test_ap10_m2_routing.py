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
#   Unit tests for AP-9 routing helpers (normalize_s2_response,
#   forward_to_s2_ollama). Migrated to BL-032 AP-c1a fixtures
#   (InstanceWithProfile, model_handle). Integration tests for
#   /execute and /api/profiles are deferred to AP-c1a Step 4.
# DocID: "m2-test-ap10-001"
# ---

"""
AP-10 routing helper unit tests, migrated for BL-032 AP-c1a.

Coverage:
  - normalize_s2_response: Ollama, Heavy, error passthrough (unchanged)
  - forward_to_s2_ollama: payload uses model_handle, error/timeout paths

Integration tests for /execute (Ollama + Heavy + unknown) and
/api/profiles (Ollama sync) are deferred to AP-c1a Step 4 once
service.py has been rewritten on the new Registry v2 schema.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from Gepetto.M2.flow.execution_router import (
    forward_to_s2_ollama,
    normalize_s2_response,
)


# ============================================================================
# normalize_s2_response (IC-13) — unchanged logic, no fixture dependency
# ============================================================================


class TestNormalizeS2Response:

    def test_ollama_success(self):
        raw = {
            "content": "Hello",
            "model": "qwen2.5:32b",
            "tokens": {"prompt": 10, "completion": 5, "total": 15},
        }
        result = normalize_s2_response(raw, "ollama", "corr-001")
        assert result["content"] == "Hello"
        assert result["model"] == "qwen2.5:32b"
        assert result["runtime"] == "ollama"
        assert result["tokens"]["total"] == 15
        assert result["correlation_id"] == "corr-001"

    def test_heavy_success_with_extras(self):
        raw = {
            "content": "World",
            "model": "qwen3",
            "tokens": {},
            "context_trimmed": True,
            "messages_dropped": 3,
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
        result = normalize_s2_response({}, "ollama", "corr-005")
        assert result["content"] == ""
        assert result["model"] == ""
        assert result["tokens"] == {}


# ============================================================================
# forward_to_s2_ollama — parameter rename model_id → model_handle
# ============================================================================


class TestForwardToS2Ollama:

    def test_payload_uses_model_handle(self):
        """BL-032 AP-c1a: parameter renamed; OpenAI-compat `model` field unchanged."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": "Hi",
            "model": "qwen2.5:32b",
            "tokens": {},
        }

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            asyncio.run(forward_to_s2_ollama(
                s2_base_url="http://localhost:8000",
                message="Hello",
                model_handle="qwen2.5:32b",
                correlation_id="corr-010",
                max_tokens=1024,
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
                s2_base_url="http://localhost:8000",
                message="Hi",
                model_handle="qwen2.5:32b",
                correlation_id="corr-011",
            ))
        assert result["error"] == "s2_ollama_error"

    def test_timeout(self):
        import httpx

        mock_client = AsyncMock()
        mock_client.post.side_effect = httpx.TimeoutException("timeout")

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(forward_to_s2_ollama(
                s2_base_url="http://localhost:8000",
                message="Hi",
                model_handle="qwen2.5:32b",
                correlation_id="corr-012",
            ))
        assert result["error"] == "s2_ollama_timeout"

    def test_unreachable(self):
        mock_client = AsyncMock()
        mock_client.post.side_effect = ConnectionError("refused")

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(forward_to_s2_ollama(
                s2_base_url="http://localhost:8000",
                message="Hi",
                model_handle="qwen2.5:32b",
                correlation_id="corr-013",
            ))
        assert result["error"] == "s2_ollama_unreachable"


# ============================================================================
# /execute Ollama path (BL-032 AP-c1a Step 4f — ergaenzend zu
# test_execution_router.py::TestExecuteEndpoint::test_ollama_profile_*)
# ============================================================================

from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import InstanceWithProfile
from Gepetto.M2.service import app as service_app


TS = "2026-04-19T00:00:00Z"


def _ollama_instance() -> InstanceWithProfile:
    return InstanceWithProfile(
        profile_id=42,
        last_updated=TS,
        registered_at=TS,
        runtime_status="running",
        profile_alias="local2.ollama.qwen25",
        profile_registered_at=TS,
        device_id="local2",
        model_alias="qwen25",
        model_handle="qwen2.5:32b",
        runtime="ollama",
        display_name="Qwen2.5 32B (Ollama)",
        capabilities_json='{"openai_chat": true, "tools": false}',
        context_allowed_json="[]",
        worker_capable=False,
    )


def _mock_ollama_profile() -> MagicMock:
    p = MagicMock()
    p.profile_alias = "local2.ollama.qwen25"
    p.device_id = "local2"
    p.runtime = "ollama"
    p.model_handle = "qwen2.5:32b"
    p.context_allowed = []
    p.max_tokens_default = None
    return p


def _ollama_store(profile, instance):
    store = MagicMock()
    store.__enter__.return_value = store
    store.__exit__.return_value = False
    store.get_profile_by_alias.return_value = profile
    store.get_instance_with_profile.return_value = instance
    return store


@pytest.fixture
def ollama_client():
    """TestClient with lifespan bypassed and app.state populated for Ollama."""
    service_app.state.s5_base_url = "http://127.0.0.1:8300"
    service_app.state.s2_base_url = "http://127.0.0.1:8000"
    service_app.state.agent_url = None
    service_app.state.worker_policy = {}
    service_app.state.worker_instructions = {}
    service_app.state.clients = {}
    return TestClient(service_app)


class TestExecuteOllamaPath:
    """Ollama-specific /execute behaviour: max_tokens passthrough + response
    normalisation. The route-to-s2_ollama decision itself is covered by
    test_execution_router.py::TestExecuteEndpoint::test_ollama_profile_*.
    """

    def test_ollama_max_tokens_passed_to_forwarder(self, ollama_client):
        """Request max_tokens must reach forward_to_s2_ollama unchanged."""
        store = _ollama_store(_mock_ollama_profile(), _ollama_instance())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.forward_to_s2_ollama",
                   new_callable=AsyncMock,
                   return_value={"content": "hi", "model": "qwen2.5:32b",
                                 "tokens": {}}) as fwd:
            resp = ollama_client.post(
                "/execute",
                json={
                    "message": "hi",
                    "profile_alias": "local2.ollama.qwen25",
                    "max_tokens": 2048,
                },
            )
        assert resp.status_code == 200
        assert fwd.call_args.kwargs["max_tokens"] == 2048
        assert fwd.call_args.kwargs["model_handle"] == "qwen2.5:32b"

    def test_ollama_response_wraps_with_runtime_and_correlation(self, ollama_client):
        """normalize_s2_response wraps raw S2 output with runtime + corr-id."""
        store = _ollama_store(_mock_ollama_profile(), _ollama_instance())
        raw = {"content": "hi", "model": "qwen2.5:32b", "tokens": {"total": 5}}
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.forward_to_s2_ollama",
                   new_callable=AsyncMock, return_value=raw):
            resp = ollama_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.ollama.qwen25",
                      "correlation_id": "corr-ollama-001"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["runtime"] == "ollama"
        assert body["correlation_id"] == "corr-ollama-001"
        assert body["content"] == "hi"
