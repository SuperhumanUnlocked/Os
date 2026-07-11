# ---
# Header_Standard: "V1.4"
# Title: "Linux Platform Seam Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_platform_linux.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Seam tests for platform/linux: service_manager command construction (systemctl) and container_inspector docker-CLI parsing, all via an injected runner (zero real subprocess). Includes stdlib-platform shadow check."
# DocID: "da-test-platform-linux-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
# ---
import subprocess
from unittest.mock import MagicMock

from Gepetto.EC.device_agents.app.platform.linux import service_manager
from Gepetto.EC.device_agents.app.platform.linux.container_inspector import (
    DockerInspector,
    container_running,
)


# === stdlib shadow: subpackage named `platform` must not shadow the stdlib module ===

def test_stdlib_platform_not_shadowed():
    import platform as stdlib_platform  # absolute import -> stdlib
    from Gepetto.EC.device_agents.app import platform as da_platform  # the subpackage

    assert stdlib_platform.__name__ == "platform"
    assert hasattr(stdlib_platform, "system")  # genuine stdlib API
    assert da_platform.__name__ == "Gepetto.EC.device_agents.app.platform"
    assert stdlib_platform is not da_platform


# === service_manager: exact command construction + returncode passthrough ===

def test_start_service_command_and_kwargs():
    fake = MagicMock(return_value=MagicMock(returncode=0))
    result = service_manager.start_service("ollama", runner=fake)
    args, kwargs = fake.call_args
    assert args[0] == ["sudo", "systemctl", "start", "ollama"]
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["timeout"] == service_manager.ACTION_TIMEOUT_SEC
    assert result.returncode == 0


def test_start_service_nonzero_passthrough():
    fake = MagicMock(return_value=MagicMock(returncode=1))
    # service_manager returns the raw CompletedProcess; the API owns error mapping.
    assert service_manager.start_service("ollama", runner=fake).returncode == 1


def test_stop_service_command_and_kwargs():
    fake = MagicMock(return_value=MagicMock(returncode=0))
    service_manager.stop_service("ollama", runner=fake)
    args, kwargs = fake.call_args
    assert args[0] == ["sudo", "systemctl", "stop", "ollama"]
    assert kwargs["timeout"] == service_manager.ACTION_TIMEOUT_SEC


def test_service_status_command_and_kwargs():
    fake = MagicMock(return_value=MagicMock(stdout="active\n"))
    service_manager.service_status("ollama", runner=fake)
    args, kwargs = fake.call_args
    assert args[0] == ["systemctl", "is-active", "ollama"]  # no sudo
    assert kwargs["timeout"] == service_manager.STATUS_TIMEOUT_SEC


# === container_inspector: parse canned docker CLI outputs via injected runner ===

def _cp(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=["docker"], returncode=returncode, stdout=stdout, stderr=stderr)


def _runner_for(mapping):
    # dispatch on subcommand: "docker image inspect ..." vs "docker inspect ..."
    def _run(cmd, **kwargs):
        return mapping["image" if cmd[1] == "image" else "inspect"]
    return _run


def test_inspect_running_container():
    mapping = {
        "inspect": _cp(0, "true|0|false|2026-01-01T00:00:00Z||sha256:abc123"),
        "image": _cp(0, ""),  # no RepoDigests
    }
    r = DockerInspector(runner=_runner_for(mapping)).inspect("vllm-qwen")
    assert r.exists is True
    assert r.running is True
    assert r.exit_code == 0
    assert r.oom_killed is False
    assert r.image_id == "sha256:abc123"
    assert r.repo_digest is None


def test_inspect_not_found():
    mapping = {"inspect": _cp(1, stdout="", stderr="Error: No such object: nope")}
    r = DockerInspector(runner=_runner_for(mapping)).inspect("nope")
    assert r.exists is False
    assert r.running is False
    assert r.error and "No such object" in r.error


def test_inspect_malformed_output():
    mapping = {"inspect": _cp(0, "true|0")}  # only 2 of 6 expected parts
    r = DockerInspector(runner=_runner_for(mapping)).inspect("weird")
    assert r.exists is True
    assert r.error and "Unexpected inspect format" in r.error


def test_inspect_timeout_error_path():
    def timeout_runner(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    r = DockerInspector(runner=timeout_runner).inspect("hang")
    assert r.exists is False
    assert r.error == "timeout"


# === container_running (F1): lightweight docker inspect running-check ===

def test_container_running_true():
    fake = MagicMock(return_value=subprocess.CompletedProcess([], 0, stdout="true\n"))
    assert container_running("vllm-qwen", runner=fake) is True
    assert fake.call_args[0][0] == ["docker", "inspect", "--format", "{{.State.Running}}", "vllm-qwen"]


def test_container_running_not_running():
    fake = MagicMock(return_value=subprocess.CompletedProcess([], 0, stdout="false\n"))
    assert container_running("stopped", runner=fake) is False


def test_container_running_docker_error():
    fake = MagicMock(return_value=subprocess.CompletedProcess([], 1, stdout="", stderr="No such object"))
    assert container_running("missing", runner=fake) is False


def test_container_running_timeout():
    def timeout_runner(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    assert container_running("hang", runner=timeout_runner) is False
