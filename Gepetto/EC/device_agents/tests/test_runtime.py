# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Runtime Endpoint Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_runtime.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: >
#   Unit tests for device-agent runtime endpoints (exec-script, container
#   status, Ollama lifecycle/discovery). Mocks subprocess.run and httpx for
#   isolation; no real systemctl/docker invocation.
# DocID: "da-test-runtime-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents.App.API.Runtime"
# DependsOn:
#   - "pip:pytest"
#   - "pip:httpx"
#   - "pip:fastapi"
# ---
"""
Tests for Agent2 runtime endpoints.
Mocks subprocess.run and httpx for isolation.
"""

import os
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.device_agents.app.main import app
from Gepetto.EC.device_agents.app.platform.linux import service_manager

client = TestClient(app)


# === exec-script ===

@pytest.mark.skipif(sys.platform == "win32", reason="posix-only: hardcodes /tmp scripts dir and asserts a POSIX-resolved script path (exec-script endpoint is orthogonal to the platform seam)")
@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
@patch("Gepetto.EC.device_agents.app.api.runtime.SCRIPTS_DIR", "/tmp/test-scripts")
def test_exec_script_success(mock_to_thread):
    """Successful script execution returns stdout/stderr/returncode."""
    scripts_dir = "/tmp/test-scripts"
    os.makedirs(scripts_dir, exist_ok=True)
    script_path = os.path.join(scripts_dir, "start.sh")
    with open(script_path, "w") as f:
        f.write("#!/bin/bash\n")

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "container started"
    mock_result.stderr = ""
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/exec-script", json={"script": "start.sh", "argv": ["0.85"]})
    assert resp.status_code == 200
    data = resp.json()
    assert data["returncode"] == 0
    assert data["stdout"] == "container started"
    assert data["stderr"] == ""

    # Verify subprocess called correctly (IC-4: shell=False, args as array)
    mock_to_thread.assert_called_once()
    call_args = mock_to_thread.call_args
    assert call_args[0][0] is subprocess.run
    assert call_args[0][1] == [script_path, "0.85"]

    os.remove(script_path)


@patch("Gepetto.EC.device_agents.app.api.runtime.SCRIPTS_DIR", "/tmp/test-scripts-empty")
def test_exec_script_not_found():
    """Missing script returns 404."""
    os.makedirs("/tmp/test-scripts-empty", exist_ok=True)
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


@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
@patch("Gepetto.EC.device_agents.app.api.runtime.SCRIPTS_DIR", "/tmp/test-scripts")
def test_exec_script_nonzero_exit(mock_to_thread):
    """Script with non-zero exit still returns 200 with returncode."""
    os.makedirs("/tmp/test-scripts", exist_ok=True)
    script_path = os.path.join("/tmp/test-scripts", "fail.sh")
    with open(script_path, "w") as f:
        f.write("#!/bin/bash\n")

    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stdout = ""
    mock_result.stderr = "error occurred"
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/exec-script", json={"script": "fail.sh"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["returncode"] == 1
    assert data["stderr"] == "error occurred"

    os.remove(script_path)


# === container status ===

@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_container_running_true(mock_to_thread):
    """Running container returns running=true."""
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "true\n"
    mock_to_thread.return_value = mock_result

    resp = client.get("/runtime/container/vllm-qwen/running")
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "vllm-qwen"
    assert data["running"] is True


@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_container_running_false_exitcode(mock_to_thread):
    """Non-zero exit (container not found) → running=false."""
    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stdout = ""
    mock_to_thread.return_value = mock_result

    resp = client.get("/runtime/container/vllm-qwen/running")
    assert resp.status_code == 200
    assert resp.json()["running"] is False


@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_container_running_false_output(mock_to_thread):
    """Docker inspect returns 'false' string → running=false."""
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "false\n"
    mock_to_thread.return_value = mock_result

    resp = client.get("/runtime/container/stopped-ctr/running")
    assert resp.status_code == 200
    assert resp.json()["running"] is False


# === ollama start/stop ===

@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_start_success(mock_to_thread):
    """Successful ollama start."""
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/ollama/start")
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True

    # Endpoint delegates to the linux seam function...
    call_args = mock_to_thread.call_args[0]
    assert call_args[0] is service_manager.start_service
    assert call_args[1] == "ollama"
    # ...which issues the identical command (observed at the seam via injected runner)
    fake = MagicMock(return_value=MagicMock(returncode=0))
    service_manager.start_service("ollama", runner=fake)
    assert fake.call_args[0][0] == ["sudo", "systemctl", "start", "ollama"]


@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
def test_ollama_start_failure(mock_to_thread):
    """Failed start returns success=false."""
    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stderr = "Permission denied"
    mock_to_thread.return_value = mock_result

    resp = client.post("/runtime/ollama/start")
    assert resp.status_code == 200
    assert resp.json()["success"] is False


@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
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

@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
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


@patch("Gepetto.EC.device_agents.app.api.runtime.asyncio.to_thread")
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

@patch("Gepetto.EC.device_agents.app.api.runtime.httpx.AsyncClient")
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


@patch("Gepetto.EC.device_agents.app.api.runtime.httpx.AsyncClient")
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


@patch("Gepetto.EC.device_agents.app.api.runtime.httpx.AsyncClient")
def test_ollama_models_unreachable(mock_client_cls):
    """IC-11: Ollama unreachable → 503, reachable=false."""
    mock_client = AsyncMock()
    mock_client.get.side_effect = httpx.ConnectError("Connection refused")
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client_cls.return_value = mock_client

    resp = client.get("/runtime/ollama/models")
    assert resp.status_code == 503
    data = resp.json()["detail"]
    assert data["reachable"] is False
    assert data["models"] == []
