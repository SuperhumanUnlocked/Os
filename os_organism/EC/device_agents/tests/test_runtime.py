"""
Tests for Agent2 runtime endpoints.
Displaces the injected process runner and httpx2 for isolation.
"""

import subprocess
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app.core import profile_inventory, resolver
from os_organism.EC.device_agents.app.main import app
from os_organism.EC.device_agents.app.platform.linux import service_manager

client = TestClient(app)


def test_runtime_state_pristine_and_contention(tmp_path, monkeypatch):
    import threading

    from os_organism.EC.device_agents.app.api import runtime

    agent = tmp_path / "agent"
    config = agent / "config"
    config.mkdir(parents=True)
    monkeypatch.setattr(profile_inventory, "_AGENT", agent)
    probes = []

    def probe(cmd, *, timeout):
        probes.append(threading.get_ident())
        data = {"systemctl": b"LoadState=loaded\nActiveState=inactive\nSubState=dead\nJob=\n",
                "nvidia-smi": b"pid\n", "docker": b""}
        return subprocess.CompletedProcess(cmd, 0, data[cmd[0]], b"")

    monkeypatch.setattr(resolver.linux, "_survey_run", probe)
    route = "/runtime/v2/state"

    def get():
        response = client.get(route)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert str(tmp_path) not in response.text
        return response.json()

    unsupported = get()
    assert unsupported["occupancy"] == unsupported["trial"]["state"] == "UNKNOWN"
    assert not (agent / ".deploy.lock").exists()
    (agent / ".deploy.lock").touch()
    real = runtime.asyncio.to_thread
    loop = []

    async def offload(*args, **kwargs):
        loop.append(threading.get_ident())
        return await real(*args, **kwargs)

    monkeypatch.setattr(runtime.asyncio, "to_thread", offload)
    clear = get()
    assert loop and probes and not set(loop).intersection(probes)
    assert clear["version"] == 2 and clear["operations"] == unsupported["operations"]
    assert clear["operations"]["productive"] == ["heavy.start.bound", "heavy.stop.expected_instance"]
    assert clear["operations"]["trial"] == ["heavy.stop.expected_instance", "heavy.start.bound", "trial.describe"]
    assert clear["occupancy"] == "FREE" and clear["trial"]["state"] == "EMPTY"
    assert clear["live_complete"] and not clear["live"]
    assert not list(config.iterdir())
    root = config / "heavy"
    root.mkdir()
    assert get() == clear and not list(root.iterdir())
    (root / ".guard").touch()
    probes.clear()
    with profile_inventory._activation():
        assert get()["occupancy"] == "UNKNOWN"
    with profile_inventory._locked(root / ".guard", lambda: None):
        assert get()["trial"]["state"] == "UNKNOWN"
    assert not probes
    for name in (".writer", "candidate_current", "stranded"):
        marker = root / name
        marker.write_bytes(b"private-host-token")
        data = get()
        assert data["trial"]["state"] == data["occupancy"] == "UNKNOWN"
        assert "private-host-token" not in str(data)
        marker.unlink()
    assert get() == clear
    assert {p.name for p in root.iterdir()} == {".guard"}

    def changed():
        (root / ".guard").write_bytes(b"unexpected")
        return resolver.RuntimeState(occupancy="FREE", live_complete=True)

    monkeypatch.setattr(resolver.linux, "observe_state", changed)
    assert get()["occupancy"] == "UNKNOWN"


def test_heavy_closed_contract(monkeypatch):
    dispatch = MagicMock(side_effect=AssertionError("invalid mutation reached resolver"))
    monkeypatch.setattr(resolver, "mutate_productive", dispatch)
    assert client.post("/runtime/exec-script", json={"script": "start.sh", "argv": []}).status_code == 404
    common = dict(namespace="productive", profile_id="test")
    start = dict(common, profile_revision="a" * 64, profile_bundle_id="b" * 64, effective={})
    stop = dict(common, expected_instance_id="c" * 64)
    for action, body in (("start", start), ("stop", stop)):
        route = "/runtime/v2/heavy/" + action
        for key in body:
            assert client.post(route, json={k: v for k, v in body.items() if k != key}).status_code == 422
        for invalid in (dict(namespace="trial"), dict(candidate_session_id=""), dict(candidate_bundle_id=None),
                        dict(profile_id="../alias"), dict(script="run.sh"), dict(argv=[]), {**start, **stop}):
            assert client.post(route, json={**body, **invalid}).status_code == 422
    for invalid in ("a" * 63, "A" * 64, "a" * 64 + "\n", None, 1):
        assert client.post("/runtime/v2/heavy/stop", json=dict(stop, expected_instance_id=invalid)).status_code == 422
        assert client.post("/runtime/v2/heavy/start", json=dict(start, profile_revision=invalid)).status_code == 422
    for bad in ({"kv_cache_budget": True}, {"kv_cache_budget": "0.80"}, {"max_context": 1}):
        assert client.post("/runtime/v2/heavy/start", json=dict(start, overrides=bad)).status_code == 422
    monkeypatch.setattr(resolver, "stop_trial", dispatch)
    trial = dict(stop, namespace="trial", candidate_session_id="a" * 64, candidate_bundle_id="b" * 64)
    route = "/runtime/v2/heavy/stop"
    for key in trial:
        assert client.post(route, json={k: v for k, v in trial.items() if k != key}).status_code == 422
    for key in ("candidate_session_id", "candidate_bundle_id", "expected_instance_id"):
        for invalid in ("a" * 63, "A" * 64, "a" * 64 + "\n", None, 1):
            assert client.post(route, json={**trial, key: invalid}).status_code == 422
    for extra in (dict(namespace="productive"), dict(profile_id="../alias"), dict(preview=True), dict(argv=[])):
        assert client.post(route, json={**trial, **extra}).status_code == 422
    assert client.post("/runtime/v2/heavy/start", json=trial).status_code == 422
    dispatch.assert_not_called()


# === container status ===

# Route delegates to the seam (container_inspector.container_running); the docker
# parsing semantics live in test_platform_linux.py. Patch target retargeted to the
# seam function (assertions unchanged).

@pytest.mark.parametrize("running", [True, False])
def test_container_running_route_reports_the_seam_answer(monkeypatch, running):
    """The legacy boolean endpoint keeps its exact shape (M5) for either answer."""
    monkeypatch.setattr(
        "os_organism.EC.device_agents.app.platform.linux.container_inspector.container_running",
        lambda name: running,
    )
    resp = client.get("/runtime/container/vllm-qwen/running")
    assert resp.status_code == 200
    assert resp.json() == {"name": "vllm-qwen", "running": running}


# === ollama start/stop ===

@patch("os_organism.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_start_success(mock_to_thread):
    """Successful ollama start."""
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/v2/ollama/start")
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True

    mock_to_thread.assert_called_once_with(resolver.start_ollama)
    assert client.post("/runtime/ollama/start").status_code == 404


def test_service_dispatch_exclusion(tmp_path, monkeypatch):
    import os
    from contextlib import ExitStack

    agent = tmp_path / "agent"
    profiles = tmp_path / "profiles"
    (agent / "releases").mkdir(parents=True)
    (agent / "config").mkdir()
    profiles.mkdir()
    activation = agent / ".deploy.lock"
    activation.touch()
    monkeypatch.setattr(profile_inventory, "_AGENT", agent)
    monkeypatch.setattr(profile_inventory, "_PROFILES", profiles)
    monkeypatch.setattr(profile_inventory, "_agent_release", lambda: "agent")
    monkeypatch.setattr(profile_inventory, "_installed_profiles", lambda: "profiles")
    with profile_inventory._deployment() as (slot, _, check):
        check()
    active = True
    monkeypatch.setattr(profile_inventory, "_observe_device",
                        lambda q: profile_inventory._Occupancy(q, True, active, False, False))
    dispatched = []
    with ExitStack() as survivor:
        def delayed(cmd, **kwargs):
            assert cmd == ("sudo", "-n", "systemctl", "start", "ollama")
            assert kwargs["start_new_session"] and kwargs["timeout"] == service_manager.ACTION_TIMEOUT_SEC
            assert os.path.samestat(os.fstat(kwargs["stdin"]), activation.stat())
            # Keep a copy of the exact open file description after unwind.
            # Windows byte locks are not inherited like Linux flock.
            dispatched.append(cmd)
            if os.name != "nt":
                survivor.callback(os.close, os.dup(kwargs["stdin"]))
            raise subprocess.TimeoutExpired(cmd, 30)

        monkeypatch.setattr(resolver, "_PROCESS", delayed)
        with pytest.raises(PermissionError):
            resolver.start_ollama()
        active = False
        assert client.post("/runtime/v2/ollama/start").status_code == 409
        assert len(dispatched) == 1
        if os.name == "nt":
            survivor.enter_context(profile_inventory._activation())
        # The Agent's guard has closed. Only the activation lock remains.
        with slot._guard() as check:
            check()
        with pytest.raises(FileExistsError):
            slot.initialize()
        with pytest.raises(FileExistsError):
            resolver.start_ollama()
        with pytest.raises(FileExistsError):
            resolver.stop_ollama()

    def pending(name, *, stdin):
        assert name == "ollama" and os.path.samestat(os.fstat(stdin), activation.stat())
        with pytest.raises(FileExistsError):
            resolver.start_ollama()
        dispatched.append(name)
        raise subprocess.TimeoutExpired(name, 30)

    monkeypatch.setattr(service_manager, "stop_service", pending)
    assert client.post("/runtime/ollama/stop").status_code == 409
    assert dispatched[1:] == ["ollama"]
    with slot._exclusive() as check:
        check()
    with profile_inventory._deployment() as (_, _, check):
        check()
    active = True
    with pytest.raises(PermissionError):
        resolver.start_ollama()


@patch("os_organism.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_start_failure(mock_to_thread):
    """Failed start returns success=false."""
    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stderr = "Permission denied"
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/v2/ollama/start")
    assert resp.status_code == 200
    assert resp.json()["success"] is False


@patch("os_organism.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_stop_success(mock_to_thread):
    """Successful ollama stop."""
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/ollama/stop")
    assert resp.status_code == 200
    assert resp.json()["success"] is True

    mock_to_thread.assert_called_once_with(resolver.stop_ollama)


# === ollama status ===

@patch("os_organism.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_status_active(mock_to_thread):
    """Active service."""
    mock_result = MagicMock()
    mock_result.stdout = "active\n"
    mock_to_thread.return_value = mock_result

    resp = client.get("/runtime/ollama/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"] is True
    assert data["status"] == "active"

    # Endpoint delegates to the linux seam function...
    call_args = mock_to_thread.call_args[0]
    assert call_args[0] is service_manager.service_status
    assert call_args[1] == "ollama"
    # ...which issues the identical command (observed at the seam via injected runner)
    fake = MagicMock(return_value=MagicMock(stdout="active\n"))
    service_manager.service_status("ollama", runner=fake)
    assert fake.call_args[0][0] == ["systemctl", "is-active", "ollama"]


@patch("os_organism.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_status_inactive(mock_to_thread):
    """Inactive service."""
    mock_result = MagicMock()
    mock_result.stdout = "inactive\n"
    mock_to_thread.return_value = mock_result

    resp = client.get("/runtime/ollama/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"] is False
    assert data["status"] == "inactive"


# === ollama models ===

@patch("os_organism.EC.device_agents.app.api.runtime.httpx2.AsyncClient")
def test_ollama_models_with_models(mock_client_cls):
    """Ollama reachable with models → 200 + list."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "models": [
            {"name": "qwen2.5:32b", "size": 20000000000},
            {"name": "llama3.1:8b", "size": 5000000000},
        ]
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client_cls.return_value = mock_client

    resp = client.get("/runtime/ollama/models")
    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True
    assert len(data["models"]) == 2


@patch("os_organism.EC.device_agents.app.api.runtime.httpx2.AsyncClient")
def test_ollama_models_empty_list(mock_client_cls):
    """IC-11: reachable + empty list → 200, reachable=true."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"models": []}
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client_cls.return_value = mock_client

    resp = client.get("/runtime/ollama/models")
    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True
    assert data["models"] == []


@patch("os_organism.EC.device_agents.app.api.runtime.httpx2.AsyncClient")
def test_ollama_models_unreachable(mock_client_cls):
    """IC-11: Ollama unreachable → 503, reachable=false."""
    mock_client = AsyncMock()
    mock_client.get.side_effect = httpx2.ConnectError("Connection refused")
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client_cls.return_value = mock_client

    resp = client.get("/runtime/ollama/models")
    assert resp.status_code == 503
    data = resp.json()["detail"]
    assert data["reachable"] is False
    assert data["models"] == []
