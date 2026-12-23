"""Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from fastapi.testclient import TestClient

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.M2.flow.execution_router import (
    forward_to_s2_ollama,
    normalize_s2_response,
)
from os_organism.M2.service import app as m2_app

pytestmark = [
    pytest.mark.os_organism_proof("m2.s2_forwarding.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

# Canonical UUIDv4 for /execute bodies (the contract now hard-rejects non-canonical).
CANON = "11111111-1111-4111-8111-111111111111"


def _ri_heavy(**overrides) -> RuntimeInstance:
    defaults = dict(
        runtime_profile_id="vllm-qwen8b-nvfp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated="2026-04-07T00:00:00Z",
        registered_at="2026-04-07T00:00:00Z",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        runtime_status="RUNNING",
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
}


@pytest.fixture
def ap10_client():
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

    with patch("os_organism.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(m2_app, base_url="http://127.0.0.1")


# normalize_s2_response (IC-13)


@pytest.mark.tier_b
class TestNormalizeS2Response:

    def test_ollama_success(self):
        raw = {"content": "Hello", "model": "qwen2.5:32b", "tokens": {"prompt": 10, "completion": 5, "total": 15}}
        result = normalize_s2_response(raw, "ollama", CANON)
        assert result["content"] == "Hello"
        assert result["model"] == "qwen2.5:32b"
        assert result["runtime"] == "ollama"
        assert result["tokens"]["total"] == 15
        assert result["correlation_id"] == CANON

    def test_heavy_success_with_extras(self):
        raw = {
            "content": "World", "model": "qwen3", "tokens": {},
            "context_trimmed": True, "messages_dropped": 3,
        }
        result = normalize_s2_response(raw, "vllm", CANON)
        assert result["runtime"] == "vllm"
        assert result["context_trimmed"] is True
        assert result["messages_dropped"] == 3

    def test_heavy_success_without_extras(self):
        raw = {"content": "OK", "model": "m", "tokens": {}}
        result = normalize_s2_response(raw, "vllm", CANON)
        assert "context_trimmed" not in result
        assert "messages_dropped" not in result

    def test_missing_fields_default(self):
        raw = {}
        result = normalize_s2_response(raw, "ollama", CANON)
        assert result["content"] == ""
        assert result["model"] == ""
        assert result["tokens"] == {}


# forward_to_s2_ollama


@pytest.mark.tier_b
class TestForwardToS2Ollama:

    def test_payload_format(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hi", "model": "qwen2.5:32b", "tokens": {}}

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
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

    @pytest.mark.parametrize(
        ("status_code", "side_effect", "error", "error_category"),
        [
            (502, None, "s2_ollama_error", "upstream_error"),
            (504, None, "s2_ollama_timeout", "upstream_error"),
            (None, httpx2.TimeoutException("timeout"), "s2_ollama_timeout", "timeout"),
            (None, ConnectionError("refused"), "s2_ollama_unreachable", "unreachable"),
        ],
        ids=["error_response", "upstream_timeout", "timeout", "unreachable"],
    )
    def test_error_response(self, status_code, side_effect, error, error_category):
        mock_client = AsyncMock()
        if side_effect is None:
            mock_resp = MagicMock()
            mock_resp.status_code = status_code
            mock_resp.text = "Ollama not reachable"
            mock_client.post.return_value = mock_resp
        else:
            mock_client.post.side_effect = side_effect

        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(forward_to_s2_ollama(
                "http://localhost:8000", "Hi", "qwen2.5:32b", "corr-011",
            ))
        assert result["error"] == error
        assert result["error_category"] == error_category
        assert "Ollama not reachable" not in result["detail"] and "refused" not in result["detail"]


# /execute — Ollama pass-through (Phase 3.1)


class TestExecuteOllamaPath:
    """/execute runtime='ollama': pass-through, no DB lookup."""

    @patch("os_organism.M2.service.forward_to_s2_ollama", new_callable=AsyncMock)
    def test_ollama_routes_to_s2_ollama(self, mock_fwd, ap10_client):
        """runtime='ollama' → forward_to_s2_ollama, no DB lookup."""
        mock_fwd.return_value = {"content": "Ollama says hi", "model": "qwen2.5:32b", "tokens": {}}

        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "ollama",
            "model_id": "qwen2.5:32b",
            "correlation_id": CANON,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["runtime"] == "ollama"
        assert data["content"] == "Ollama says hi"
        mock_fwd.assert_called_once()

    @patch("os_organism.M2.service.forward_to_s2_ollama", new_callable=AsyncMock)
    def test_ollama_max_tokens_passed_through(self, mock_fwd, ap10_client):
        """max_tokens forwarded to forward_to_s2_ollama."""
        mock_fwd.return_value = {"content": "OK", "model": "qwen2.5:32b", "tokens": {}}

        ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "ollama",
            "model_id": "qwen2.5:32b",
            "max_tokens": 512,
            "correlation_id": CANON,
        })
        call_kwargs = mock_fwd.call_args.kwargs
        assert call_kwargs["max_tokens"] == 512

    def test_ollama_without_model_id_returns_400(self, ap10_client):
        """runtime='ollama' without model_id → 400."""
        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "ollama",
            "correlation_id": CANON,
        })
        assert resp.status_code == 400
        assert resp.json()["error"] == "missing_model_id"


# /execute — Heavy lookup errors (Phase 3.1)


class TestExecuteHeavyLookup:

    def test_unknown_model_id_returns_404(self, ap10_client):
        """Unknown Heavy model_id → 404 model_not_found."""
        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "vllm",
            "model_id": "nonexistent/model",
            "correlation_id": CANON,
        })
        assert resp.status_code == 404
        assert resp.json()["error"] == "model_not_found"

    def test_heavy_without_model_id_returns_400(self, ap10_client):
        """runtime='vllm' without model_id → 400."""
        resp = ap10_client.post("/execute", json={
            "message": "Hello",
            "runtime": "vllm",
            "correlation_id": CANON,
        })
        assert resp.status_code == 400
        assert resp.json()["error"] == "missing_model_id"

