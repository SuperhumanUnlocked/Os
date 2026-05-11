# ---
# Header_Standard: "V1.4"
# Title: "Ollama Lifecycle Endpoint Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests.OllamaLifecycle"
# FilePath: "Gepetto/EC/router/tests/test_ollama_lifecycle.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for AP-12a: Ollama lifecycle endpoints (start/stop/status).
#   Verifies thin Agent2 proxies, error handling, and 503 on unreachable.
# DocID: "test-ollama-lifecycle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Router.API.Ollama"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:httpx@0.25.0"
# ---

"""
AP-12a: Ollama Lifecycle Endpoint Tests.

Tests the S2 thin proxy endpoints that delegate to Agent2:
  - POST /api/ollama/start  -> Agent2 /runtime/ollama/start
  - POST /api/ollama/stop   -> Agent2 /runtime/ollama/stop
  - GET  /api/ollama/status  -> Agent2 /runtime/ollama/status

All endpoints are pure proxies — no S0 interaction.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from Gepetto.EC.router.api.ollama import (
    start_ollama,
    stop_ollama,
    ollama_status,
    get_models,
    _get_agent_url,
)
from fastapi import HTTPException


# =============================================================================
# Helpers
# =============================================================================


def _mock_request(agent_url="http://192.168.50.151:8000"):
    """Create a mock Request with app.state.agent_url set."""
    req = MagicMock()
    req.app.state.agent_url = agent_url
    return req


def _mock_request_no_agent():
    """Create a mock Request without agent_url (simulates missing config)."""
    req = MagicMock()
    req.app.state = MagicMock(spec=[])  # no agent_url attribute
    return req


def _mock_httpx_response(status_code=200, json_data=None):
    """Create a mock httpx Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            message=f"HTTP {status_code}",
            request=MagicMock(),
            response=resp,
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


# =============================================================================
# _get_agent_url Tests
# =============================================================================


def test_get_agent_url_success():
    """agent_url present on app.state -> returns it."""
    req = _mock_request("http://test:8000")
    assert _get_agent_url(req) == "http://test:8000"


def test_get_agent_url_missing_raises_503():
    """agent_url missing -> HTTPException 503."""
    req = _mock_request_no_agent()
    with pytest.raises(HTTPException) as exc_info:
        _get_agent_url(req)
    assert exc_info.value.status_code == 503


# =============================================================================
# POST /api/ollama/start
# =============================================================================


@pytest.mark.asyncio
async def test_start_ollama_success():
    """POST /api/ollama/start -> Agent2 called, returns 200 with status."""
    req = _mock_request()
    mock_resp = _mock_httpx_response(200)

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await start_ollama(req)

    assert result.status == "started"
    mock_client.post.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/start"
    )


# =============================================================================
# POST /api/ollama/stop
# =============================================================================


@pytest.mark.asyncio
async def test_stop_ollama_success():
    """POST /api/ollama/stop -> Agent2 called, returns 200 with status."""
    req = _mock_request()
    mock_resp = _mock_httpx_response(200)

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await stop_ollama(req)

    assert result.status == "stopped"
    mock_client.post.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/stop"
    )


# =============================================================================
# GET /api/ollama/status
# =============================================================================


@pytest.mark.asyncio
async def test_ollama_status_strict_active():
    """GET /api/ollama/status -> DTO with active=True."""
    req = _mock_request()
    agent_data = {"active": True}
    mock_resp = _mock_httpx_response(200, json_data=agent_data)

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await ollama_status(req)

    assert result.active is True
    assert result.model_dump() == {"active": True}
    mock_client.get.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/status"
    )


@pytest.mark.asyncio
async def test_ollama_status_extras_filtered():
    """Agent2 extras are dropped -- outbound is strict {active: bool}."""
    req = _mock_request()
    agent_data = {"active": True, "extras": "noise", "diagnostics": {"uptime": 42}}
    mock_resp = _mock_httpx_response(200, json_data=agent_data)

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await ollama_status(req)

    assert result.model_dump() == {"active": True}


@pytest.mark.parametrize(
    "agent_data",
    [
        {"foo": "bar"},
        {"active": "yes"},
        [],
    ],
)
@pytest.mark.asyncio
async def test_ollama_status_invalid_shape_502(agent_data):
    """Agent2 shape mismatch -> 502 with invalid_agent_status_response."""
    req = _mock_request()
    mock_resp = _mock_httpx_response(200, json_data=agent_data)

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        with pytest.raises(HTTPException) as exc_info:
            await ollama_status(req)

    assert exc_info.value.status_code == 502
    assert exc_info.value.detail["error"] == "invalid_agent_status_response"


# =============================================================================
# Agent2 Unreachable -> 503
# =============================================================================


@pytest.mark.asyncio
async def test_start_ollama_agent_unreachable():
    """POST /api/ollama/start with Agent2 down -> 503."""
    req = _mock_request()

    mock_client = AsyncMock()
    mock_client.post.side_effect = httpx.ConnectError("Connection refused")

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        with pytest.raises(HTTPException) as exc_info:
            await start_ollama(req)

    assert exc_info.value.status_code == 503
    assert "unreachable" in exc_info.value.detail.lower()


# =============================================================================
# GET /api/ollama/models (AP-11: Agent2 proxy)
# =============================================================================


@pytest.mark.asyncio
async def test_get_models_returns_installed():
    """GET /api/ollama/models -> Agent2 models mapped to {id, display}."""
    req = _mock_request()
    agent_data = {
        "models": [
            {"name": "qwen3:8b", "model": "qwen3:8b", "size": 5000000000},
            {"name": "llama3.2:3b", "model": "llama3.2:3b", "size": 2000000000},
        ],
        "reachable": True,
    }
    mock_resp = _mock_httpx_response(200, json_data=agent_data)

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await get_models(req)

    assert len(result.models) == 2
    assert result.models[0].id == "qwen3:8b"
    assert result.models[1].id == "llama3.2:3b"
    mock_client.get.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/models"
    )


@pytest.mark.asyncio
async def test_get_models_agent_unreachable():
    """GET /api/ollama/models with Agent2 down -> 503."""
    req = _mock_request()

    mock_client = AsyncMock()
    mock_client.get.side_effect = httpx.ConnectError("Connection refused")

    with patch("Gepetto.EC.router.api.ollama.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        with pytest.raises(HTTPException) as exc_info:
            await get_models(req)

    assert exc_info.value.status_code == 503
