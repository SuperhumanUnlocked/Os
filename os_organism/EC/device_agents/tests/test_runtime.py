"""
Tests for Agent2 runtime endpoints.
Displaces the injected process runner and httpx2 for isolation.
"""

import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app.api import runtime as runtime_api
from os_organism.EC.device_agents.app.core import profile_inventory, resolver
from os_organism.EC.device_agents.app.main import app
from os_organism.EC.device_agents.app.platform.linux import service_manager

client = TestClient(app)


# === exec-script ===
#
class _RecordingRunner:
    """Stands in for `subprocess.run` at the route's process boundary.

    Returns a real `subprocess.CompletedProcess` rather than a MagicMock: the
    route reads `.returncode/.stdout/.stderr`, and a mock would answer to a
    misspelled attribute just as happily as to the right one.
    """

    def __init__(self, *, returncode=0, stdout="", stderr="", raises=None):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.raises = raises
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), dict(kwargs)))
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(
            argv, self.returncode, self.stdout, self.stderr
        )

    def _only_call(self):
        assert len(self.calls) == 1, f"expected exactly one run, got {len(self.calls)}"
        return self.calls[0]

    @property
    def argv(self):
        return self._only_call()[0]

    @property
    def kwargs(self):
        return self._only_call()[1]


@pytest.fixture
def scripts_dir(tmp_path, monkeypatch):
    """A real bundle directory on THIS platform, installed as SCRIPTS_DIR.

    tmp_path instead of a hardcoded POSIX path: the latter resolves to a drive
    root on Windows, which is what made the expected script path
    platform-dependent and forced the old success case to skip on win32.
    """
    bundle = tmp_path / "profiles"
    bundle.mkdir()
    monkeypatch.setattr(runtime_api, "SCRIPTS_DIR", str(bundle))
    return bundle


def _install(bundle, name):
    """Put a script in the bundle; return the path the route must resolve to."""
    (bundle / name).write_text("#!/bin/sh\n")
    return Path(runtime_api.SCRIPTS_DIR).resolve() / name


def test_exec_script_production_runner_is_subprocess_run():
    """The seam's default is the real thing — injection is a test affordance,
    not a production indirection."""
    assert runtime_api.SCRIPT_RUNNER is runtime_api.resolver.execute_installed
    assert runtime_api.resolver._PROCESS is subprocess.run


def test_exec_script_success(scripts_dir, monkeypatch):
    """rc 0 -> 200 carrying the process's returncode/stdout/stderr."""
    _install(scripts_dir, "start.sh")
    runner = _RecordingRunner(returncode=0, stdout="container started", stderr="")
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", runner)

    resp = client.post("/runtime/exec-script", json={"script": "start.sh", "argv": ["0.85"]})

    assert resp.status_code == 200
    assert resp.json() == {
        "returncode": 0,
        "stdout": "container started",
        "stderr": "",
        "timed_out": False,
    }


def test_exec_script_argv_is_resolved_script_plus_request_argv(scripts_dir, monkeypatch):
    """IC-4: shell=False, args as an array — the path resolved inside the bundle
    first, the request's argv appended in order, nothing else."""
    expected = _install(scripts_dir, "start.sh")
    runner = _RecordingRunner()
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", runner)

    resp = client.post(
        "/runtime/exec-script", json={"script": "start.sh", "argv": ["0.85", "--flag"]}
    )

    assert resp.status_code == 200
    assert runner.argv == [str(expected), "0.85", "--flag"]


def test_exec_script_empty_argv_runs_the_bare_script(scripts_dir, monkeypatch):
    """No argv -> the script alone, not an empty string argument."""
    expected = _install(scripts_dir, "start.sh")
    runner = _RecordingRunner()
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", runner)

    resp = client.post("/runtime/exec-script", json={"script": "start.sh"})

    assert resp.status_code == 200
    assert runner.argv == [str(expected)]


def test_exec_script_propagates_capture_and_timeout(scripts_dir, monkeypatch):
    """The bounded timeout and the capture settings reach the process: an
    uncapped runtime script would hold an Agent worker thread indefinitely."""
    _install(scripts_dir, "start.sh")
    runner = _RecordingRunner()
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", runner)

    resp = client.post("/runtime/exec-script", json={"script": "start.sh"})

    assert resp.status_code == 200
    assert runner.kwargs == {
        "capture_output": True,
        "text": True,
        "timeout": runtime_api.EXEC_SCRIPT_TIMEOUT_SEC,
    }
    # Pinned literally as well, so a silent retune of the constant fails here.
    assert runtime_api.EXEC_SCRIPT_TIMEOUT_SEC == 120


def test_exec_script_nonzero_exit(scripts_dir, monkeypatch):
    """A failing script is a reported outcome, not an HTTP error: the Router
    reads the return code and decides (exit code is a hint, never a verdict)."""
    _install(scripts_dir, "fail.sh")
    runner = _RecordingRunner(returncode=1, stdout="", stderr="error occurred")
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", runner)

    resp = client.post("/runtime/exec-script", json={"script": "fail.sh"})

    assert resp.status_code == 200
    assert resp.json() == {
        "returncode": 1, "stdout": "", "stderr": "error occurred", "timed_out": False,
    }


@pytest.mark.parametrize(
    "timeout,expected",
    [
        pytest.param(
            subprocess.TimeoutExpired(cmd="start.sh", timeout=120,
                                      output=b"pulling image", stderr=b"still waiting"),
            {"returncode": -1, "stdout": "pulling image", "stderr": "still waiting",
             "timed_out": True},
            id="captured-output-is-bytes",
        ),
        pytest.param(
            subprocess.TimeoutExpired(cmd="start.sh", timeout=120),
            {"returncode": -1, "stdout": "", "stderr": "", "timed_out": True},
            id="nothing-captured",
        ),
    ],
)
def test_exec_script_timeout_is_a_typed_result(scripts_dir, monkeypatch, timeout, expected):
    """The Agent killing the script at its own timeout is an answer, not an
    agent error: the script may already have started the container, so the
    caller has to observe rather than give up on a 500. TimeoutExpired carries
    bytes even under text=True."""
    _install(scripts_dir, "start.sh")
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", _RecordingRunner(raises=timeout))

    resp = client.post("/runtime/exec-script", json={"script": "start.sh"})

    assert resp.status_code == 200
    assert resp.json() == expected


@pytest.mark.parametrize(
    "failure",
    [OSError("Exec format error")],
    ids=["oserror"],
)
def test_exec_script_runner_failure_is_not_swallowed(scripts_dir, monkeypatch, failure):
    """A process that cannot be launched has no handler, and that is the
    contract: the exception propagates (nothing quietly turns a launch failure
    into rc 0) and the caller meets a 500 on the wire, which is a different
    fact from "the script ran and failed"."""
    _install(scripts_dir, "start.sh")
    monkeypatch.setattr(runtime_api, "SCRIPT_RUNNER", _RecordingRunner(raises=failure))

    with pytest.raises(type(failure)):
        client.post("/runtime/exec-script", json={"script": "start.sh"})

    wire = TestClient(app, raise_server_exceptions=False)
    assert wire.post("/runtime/exec-script", json={"script": "start.sh"}).status_code == 500


def test_exec_script_not_found(scripts_dir):
    """Missing script returns 404."""
    resp = client.post("/runtime/exec-script", json={"script": "nonexistent.sh"})
    assert resp.status_code == 404


def test_exec_script_path_traversal_slash():
    """Script name with forward slash is rejected (IC-10)."""
    resp = client.post("/runtime/exec-script", json={"script": "../etc/passwd"})
    assert resp.status_code == 400
    assert "path separators" in resp.json()["detail"].lower()


def test_exec_script_path_traversal_backslash():
    """Script name with backslash is rejected (IC-10)."""
    resp = client.post("/runtime/exec-script", json={"script": "..\\etc\\passwd"})
    assert resp.status_code == 400


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="posix-only: executes a real `#!` script. The cases above prove the "
           "route on every platform; this one proves the seam's production "
           "default actually runs a process on the deploy platform.",
)
def test_exec_script_executes_a_real_script_posix(scripts_dir):
    """No injection: the shipped `subprocess.run` runs an executable script."""
    script = scripts_dir / "echo.sh"
    script.write_text('#!/bin/sh\necho "ran $1"\nprintf noise >&2\n')
    script.chmod(0o755)

    assert client.post("/runtime/exec-script", json={"script": "echo.sh", "argv": ["once"]}).status_code == 409
    with patch.object(runtime_api, "SCRIPT_RUNNER", subprocess.run):
        resp = client.post("/runtime/exec-script", json={"script": "echo.sh", "argv": ["once"]})

    assert resp.status_code == 200
    data = resp.json()
    assert data["returncode"] == 0
    assert data["stdout"].strip() == "ran once"
    assert data["stderr"] == "noise"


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

    # Endpoint delegates to the linux seam function...
    call_args = mock_to_thread.call_args[0]
    assert call_args[0] is service_manager.stop_service
    assert call_args[1] == "ollama"
    # ...which issues the identical command (observed at the seam via injected runner)
    fake = MagicMock(return_value=MagicMock(returncode=0))
    service_manager.stop_service("ollama", runner=fake)
    assert fake.call_args[0][0] == ["sudo", "systemctl", "stop", "ollama"]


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
