"""S2 Ollama lifecycle endpoints:
  - POST /api/ollama/start  -> persist desired='running' (S2-owned), then
                               Agent2 /runtime/v2/ollama/start
  - POST /api/ollama/stop   -> Agent2 /runtime/ollama/stop, then persist
                               desired='stopped' (S2-owned)
  - GET  /api/ollama/status  -> Agent2 /runtime/ollama/status (pure proxy)

start/stop persist Ollama desired-state to registry.db with
masking-proof write ordering: start persists 'running' BEFORE Agent2 (abort on
persist failure); stop persists 'stopped' AFTER Agent2 confirms the stop (200 +
warning on persist failure). Agent2 confirms only with `success: true` in the
body; HTTP 200 alone is not a confirmation. status/models remain pure Agent2
proxies.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from fastapi import HTTPException

import os_organism.EC.router.api.ollama as ollama_module
from os_organism.EC.router.api.ollama import (
    _get_agent_url,
    get_models,
    ollama_status,
    start_ollama,
    stop_ollama,
)

pytestmark = pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.router")

# Helpers


@pytest.fixture
def desired_store():
    """Inject a working desired-state store into the ollama module for the
    duration of one test. Individual tests override .write_desired_state
    (e.g. .side_effect) to exercise the persist-failure paths."""
    store = MagicMock()
    store.write_desired_state.return_value = None
    with patch.object(ollama_module, "_desired_state_store", store):
        yield store


def _mock_request(agent_url="http://192.168.50.151:8000"):
    req = MagicMock()
    req.app.state.agent_url = agent_url

    async def exclusive(action, *, starting):
        return await action()

    req.app.state.runtime_manager.run_service_action = exclusive
    req.app.state.runtime_manager.service_refusal = AsyncMock(return_value=None)
    return req


def _mock_request_no_agent():
    req = MagicMock()
    req.app.state = MagicMock(spec=[])  # no agent_url attribute
    return req


_INVALID_JSON = object()

AGENT_OK = {"success": True, "message": "ok"}


def _mock_httpx_response(status_code=200, json_data=None):
    resp = MagicMock()
    resp.status_code = status_code
    if json_data is _INVALID_JSON:
        resp.json.side_effect = ValueError("Expecting value")
    else:
        resp.json.return_value = {} if json_data is None else json_data
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx2.HTTPStatusError(
            message=f"HTTP {status_code}",
            request=MagicMock(),
            response=resp,
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


# _get_agent_url Tests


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


# POST /api/ollama/start and /api/ollama/stop: what the Agent2 reply means
#
# Each row: Agent2's reply ((status, body) or the exception the client raises)
# -> the Router's reply (HTTP status, `detail.code`, `detail.message`). Status
# None = the success DTO; code None = the pre-existing string detail.

_AGENT_REPLIES = [
    pytest.param((200, AGENT_OK), (None, None, None), id="success-true"),
    pytest.param(
        (200, {"success": False, "message": "unit ollama failed"}),
        (502, "AGENT_ACTION_FAILED", "unit ollama failed"),
        id="success-false",
    ),
    pytest.param(
        (200, {"message": ""}),
        (502, "AGENT_ACTION_FAILED", "Agent reported failure without message"),
        id="success-missing",
    ),
    pytest.param(
        (200, [{"success": True}]), (502, "AGENT_MALFORMED_RESPONSE", None),
        id="list-body",
    ),
    pytest.param(
        (200, _INVALID_JSON), (502, "AGENT_MALFORMED_RESPONSE", None),
        id="invalid-json",
    ),
    pytest.param((500, None), (502, None, None), id="http-500"),
    pytest.param(
        httpx2.TimeoutException("read timed out"), (504, None, None), id="timeout",
    ),
]


def _agent_client(reply):
    client = AsyncMock()
    if isinstance(reply, Exception):
        client.post.side_effect = reply
    else:
        status, body = reply
        client.post.return_value = _mock_httpx_response(status, json_data=body)
    return client


async def _call(endpoint, reply, store):
    """Run one endpoint against one Agent2 reply.

    Returns (success DTO or None, HTTPException or None, call-order recorder,
    Agent2 client mock).
    """
    client = _agent_client(reply)
    # attach_mock records call order across the two collaborators so the
    # masking-proof ordering is pinned, not just "both ran".
    order = MagicMock()
    order.attach_mock(store.write_desired_state, "persist")
    order.attach_mock(client.post, "agent_post")
    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = client
        try:
            return await endpoint(_mock_request()), None, order, client
        except HTTPException as exc:
            return None, exc, order, client


def _assert_reply(expected, result, error, success_status):
    status, code, message = expected
    if status is None:
        assert error is None, error
        assert result.status == success_status
        return
    assert result is None
    assert error.status_code == status
    if code is None:
        assert isinstance(error.detail, str)
    else:
        assert error.detail["code"] == code
        assert error.detail.get("message") == message


@pytest.mark.parametrize("reply,expected", _AGENT_REPLIES)
@pytest.mark.asyncio
async def test_start_reports_success_only_when_agent_confirms(
    desired_store, reply, expected
):
    """'running' is persisted BEFORE Agent2 in every row, so it stands whatever
    Agent2 answers; only a confirmed start yields the success DTO."""
    result, error, order, client = await _call(start_ollama, reply, desired_store)

    _assert_reply(expected, result, error, "started")
    desired_store.write_desired_state.assert_called_once_with("ollama", "running")
    client.post.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/v2/ollama/start"
    )
    names = [c[0] for c in order.mock_calls if c[0] in ("persist", "agent_post")]
    assert names == ["persist", "agent_post"]


@pytest.mark.parametrize("reply,expected", _AGENT_REPLIES)
@pytest.mark.asyncio
async def test_stop_persists_stopped_only_when_agent_confirms(
    desired_store, reply, expected
):
    """'stopped' is persisted only after Agent2 confirmed the stop; every other
    reply leaves the desired state untouched."""
    result, error, order, client = await _call(stop_ollama, reply, desired_store)

    _assert_reply(expected, result, error, "stopped")
    client.post.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/stop"
    )
    if expected[0] is None:
        assert result.desired_state_warning is None
        desired_store.write_desired_state.assert_called_once_with("ollama", "stopped")
        names = [c[0] for c in order.mock_calls if c[0] in ("persist", "agent_post")]
        assert names == ["agent_post", "persist"]
    else:
        desired_store.write_desired_state.assert_not_called()


@pytest.mark.asyncio
async def test_start_persist_failure_aborts_before_agent(desired_store):
    """Start with desired-state persist failure -> typed 500, Agent2 NOT called."""
    req = _mock_request()
    desired_store.write_desired_state.side_effect = RuntimeError("disk full")

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        with pytest.raises(HTTPException) as exc_info:
            await start_ollama(req)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail["code"] == "desired_state_persist_failed"
    # Masking-proof: no Agent2 client is ever constructed / called.
    MockClient.assert_not_called()


@pytest.mark.asyncio
async def test_stop_persist_failure_returns_200_with_warning(desired_store):
    """Stop succeeds on Agent2 but persist fails -> 200, warning code set,
    desired stays 'running' (never masks a real down state)."""
    req = _mock_request()
    mock_resp = _mock_httpx_response(200, json_data=AGENT_OK)

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp
    desired_store.write_desired_state.side_effect = RuntimeError("disk full")

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await stop_ollama(req)

    assert result.status == "stopped"
    assert result.desired_state_warning is not None
    assert result.desired_state_warning.code == "desired_state_persist_failed"
    # The stop itself did reach Agent2 (stop happened before the failed persist).
    mock_client.post.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/stop"
    )


# GET /api/ollama/status


@pytest.mark.parametrize(
    "agent_data",
    [
        {"active": True},
        {"active": False, "status": "inactive"},
        {"active": True, "extras": "noise", "diagnostics": {"uptime": 42}},
    ],
    ids=["ollama_status_strict_active", "confirmed_inactive", "ollama_status_extras_filtered"],
)
@pytest.mark.asyncio
async def test_ollama_status_strict_active(agent_data):
    """GET /api/ollama/status -> DTO with verified status. Agent2 extras are
    dropped -- outbound is strict {active: bool}."""
    req = _mock_request()
    mock_resp = _mock_httpx_response(200, json_data=agent_data)

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        result = await ollama_status(req)

    assert result.active is agent_data["active"]
    assert result.model_dump() == {"active": agent_data["active"]}
    mock_client.get.assert_called_once_with(
        "http://192.168.50.151:8000/runtime/ollama/status"
    )


@pytest.mark.parametrize(
    "agent_data",
    [
        {"foo": "bar"},
        {"active": "yes"},
        {"active": False, "status": "activating"},
        {"active": False},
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

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        with pytest.raises(HTTPException) as exc_info:
            await ollama_status(req)

    assert exc_info.value.status_code == 502
    assert exc_info.value.detail["error"] == "invalid_agent_status_response"


# Agent2 Unreachable -> 503


@pytest.mark.asyncio
async def test_start_ollama_agent_unreachable(desired_store):
    """POST /api/ollama/start with Agent2 down -> 503 (persist already done)."""
    req = _mock_request()

    mock_client = AsyncMock()
    mock_client.post.side_effect = httpx2.ConnectError("Connection refused")

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        with pytest.raises(HTTPException) as exc_info:
            await start_ollama(req)

    assert exc_info.value.status_code == 503
    assert "unreachable" in exc_info.value.detail.lower()


# GET /api/ollama/models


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

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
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
    mock_client.get.side_effect = httpx2.ConnectError("Connection refused")

    with patch("os_organism.EC.router.api.ollama.httpx2.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value = mock_client
        with pytest.raises(HTTPException) as exc_info:
            await get_models(req)

    assert exc_info.value.status_code == 503
