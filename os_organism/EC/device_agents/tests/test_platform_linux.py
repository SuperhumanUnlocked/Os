import subprocess
from unittest.mock import MagicMock

import pytest

from os_organism.EC.device_agents.app.platform.linux import service_manager
from os_organism.EC.device_agents.app.platform.linux.container_inspector import (
    DockerInspector,
    container_running,
    observe_heavy,
)

# === stdlib shadow: subpackage named `platform` must not shadow the stdlib module ===

def test_stdlib_platform_not_shadowed():
    import platform as stdlib_platform  # absolute import -> stdlib

    from os_organism.EC.device_agents.app import (
        platform as da_platform,  # the subpackage
    )

    assert stdlib_platform.__name__ == "platform"
    assert hasattr(stdlib_platform, "system")  # genuine stdlib API
    assert da_platform.__name__ == "os_organism.EC.device_agents.app.platform"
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


def test_heavy_local_vacancy_and_refusals():
    identity = b"a" * 64
    other = b"b" * 64
    unit = b"LoadState=not-found\nActiveState=inactive\nSubState=dead\n"
    exited = identity + b"|exited\n"
    stopped = identity + b"|exited|false|false|false|no|runc|false|exposed|labels++\n"

    def survey(*answers, client=lambda *_: False):
        commands = []

        def respond(argv, *, timeout):
            commands.append(argv)
            answer = answers[len(commands) - 1]
            if isinstance(answer, Exception):
                raise answer
            if isinstance(answer, subprocess.CompletedProcess):
                return answer
            return _cp(stdout=answer, stderr=b"")

        result = observe_heavy(runner=respond, client=client)
        return result, len(commands)

    assert survey(b"", unit, b"pid\n", b"") == ((False, False, False), 4)
    assert survey(exited, stopped, unit, b"pid\n", exited) == ((False, False, False), 5)
    restartable = stopped.replace(b"|no|", b"|unless-stopped|")
    assert survey(exited, restartable, unit, b"pid\n", exited) == ((False, False, True), 5)
    for row in (b"paused|true|true|false", b"restarting|true|false|true"):
        listed = identity + b"|" + row.split(b"|")[0] + b"\n"
        busy = restartable.replace(b"exited|false|false|false", row)
        assert survey(listed, busy, unit, b"pid\n", listed) == ((True, False, True), 5)
    for state in (b"paused", b"restarting"):
        assert survey(identity + b"|" + state + b"\n", stopped.replace(b"exited", state)) == (None, 2)
    too_many = b"".join(f"{index:064x}|running\n".encode() for index in range(129))
    for invalid in (exited + exited, too_many, b"a" * 32769, b"short|running\n", TimeoutError(),
                    _cp(1, b"", b""), _cp(0, b"", b"partial listing")):
        assert survey(invalid) == (None, 1)
    for incomplete in (b"", stopped + stopped, stopped.replace(identity, other), stopped[:-1]):
        assert survey(exited, incomplete) == (None, 2)
    assert survey(exited + other + b"|running\n", stopped) == (None, 2)
    assert survey(b"", unit, b"pid\n", identity + b"|running\n") == (None, 4)
    assert survey(b"", unit.replace(b"inactive", b"active")) == (None, 2)
    assert survey(b"", unit, b"pid\n4312\n") == (None, 3)
    assert survey(b"", unit, b"") == (None, 3)
    loaded = b"LoadState=loaded\nActiveState=active\nSubState=running\n"
    models = b'{"models":[{"name":"local","size_vram":1024}]}'
    clients = b"pid\n4312\n4321\n"
    assert survey(b"", loaded, models, clients, b"",
                  client=lambda pid, active: active and pid in {"4312", "4321"}) == ((False, False, False), 5)
    assert survey(b"", loaded, models, clients, client=lambda pid, _: pid == "4312") == (None, 4)


def test_gpu_client_attribution(monkeypatch):
    import io
    from types import SimpleNamespace

    from os_organism.EC.device_agents.app.platform.linux import (
        container_inspector as inspector,
    )

    exe = "/usr/local/bin/ollama"
    group = b"0::/system.slice/ollama.service\n"
    trusted = SimpleNamespace(st_uid=0, st_mode=0o755, st_dev=1, st_ino=2)
    monkeypatch.setattr(inspector, "os", SimpleNamespace(
        readlink=lambda path: exe, stat=lambda path: trusted,
        path=SimpleNamespace(samestat=lambda left, right: left is right),
    ))
    monkeypatch.setattr(inspector, "open", lambda *args: io.BytesIO(group), raising=False)
    assert inspector._known_client("4312", True)
    assert not inspector._known_client("4312", False)
    group = b"0::/user.slice/unrelated\n"
    assert not inspector._known_client("4312", True)
    exe = "/usr/bin/ffmpeg"
    assert inspector._known_client("4312", False)
    exe = "/tmp/ffmpeg"
    assert not inspector._known_client("4312", True)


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


# === an unusable docker is a RESULT, not an exception =======================
#
# `subprocess.run` raises when the binary cannot be executed at all:
# FileNotFoundError when `docker_bin` is not on PATH, PermissionError when the
# account may not exec it. `_run` used to catch only TimeoutExpired, so those
# escaped every method built on it -- `image_identity` raised instead of
# answering its documented `None`, and the resolver's dropdown filter reported
# a missing docker as its own failure.
#
# Both now take the timeout path's answer, because both mean the same thing:
# the probe produced no observation. The timeout test above is unchanged and
# still pins that original path.


def _unrunnable(exc):
    def _run(cmd, **kwargs):
        raise exc
    return _run


_UNUSABLE = [
    FileNotFoundError(2, "The system cannot find the file specified"),
    PermissionError(13, "Permission denied"),
]


@pytest.mark.parametrize("exc", _UNUSABLE, ids=lambda e: type(e).__name__)
def test_run_returns_a_result_when_docker_cannot_be_executed(exc):
    """`_run` answers, and the answer is the one every caller already reads."""
    cp = DockerInspector(runner=_unrunnable(exc))._run(["inspect", "x"])
    assert cp.returncode == -1
    # The type survives into the result, so a log still says which fault it was.
    assert type(exc).__name__ in cp.stderr
    assert cp.stdout == ""


@pytest.mark.parametrize("exc", _UNUSABLE, ids=lambda e: type(e).__name__)
def test_image_identity_answers_none_when_docker_cannot_be_executed(exc):
    """The documented "image not found locally" answer, not an exception.

    This is the case that reached production: the resolver asks for a digest on
    a host with no docker, and an exception there is indistinguishable to the
    caller from the resolver itself being broken.
    """
    inspector = DockerInspector(runner=_unrunnable(exc))
    assert inspector.image_identity("vllm/vllm-openai:v0.6.3") is None


@pytest.mark.parametrize("exc", _UNUSABLE, ids=lambda e: type(e).__name__)
def test_inspect_reads_an_unusable_docker_exactly_like_a_timeout(exc):
    """Same shape as `test_inspect_timeout_error_path`, and deliberately so.

    `exists=False` is NOT a claim that the container is absent -- it is the
    absence of an observation, which is what `inspect`'s non-zero branch has
    always meant. The presence verdict the Router consumes comes from
    `observe_container`, which never went through `_run` at all.
    """
    r = DockerInspector(runner=_unrunnable(exc)).inspect("anything")
    assert r.exists is False
    assert r.running is False
    assert r.error and type(exc).__name__ in r.error


def test_an_absent_docker_bin_is_the_same_result_with_a_real_subprocess():
    """The `docker_bin` seam, against the real `subprocess.run`.

    The injected-runner tests above prove the handler; this one proves the
    exception it handles is the one a real absent binary produces, so the two
    cannot drift apart on a host where docker genuinely is not installed.
    """
    inspector = DockerInspector(docker_bin="os-docker-that-does-not-exist")
    assert inspector.image_identity("vllm/vllm-openai:v0.6.3") is None
    cp = inspector._run(["inspect", "x"])
    assert cp.returncode == -1
    assert "FileNotFoundError" in cp.stderr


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


def test_scoped_docker_mediation(tmp_path):
    import os
    from pathlib import Path

    from os_organism.EC.device_agents.app.platform.linux.container_inspector import (
        mediated_command,
    )

    bash = Path("C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else "/bin/bash")
    if not bash.is_file():
        pytest.skip("local bash unavailable")
    # Only this scratch executable is reachable on PATH. No daemon or secrets.
    fake = tmp_path / "docker"
    fake.write_bytes(b'#!/bin/bash\necho "$@" >> calls\nexit "$STATUS"\n')
    fake.chmod(0o755)
    script = tmp_path / "script.sh"

    def run(body, status=0, **binding):
        script.write_bytes(body.encode())
        command = mediated_command("script.sh", ["target"], "target", **binding)
        command[0] = str(bash)
        env = {"PATH": ".", "STATUS": str(status), "MSYS2_ARG_CONV_EXCL": "*"}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, timeout=10).returncode

    calls = tmp_path / "calls"
    owned = "c" * 64
    stop = 'docker stop "$1" 2>/dev/null || true\ndocker rm -f "$1" || true\nexit 0\n'
    assert run(stop, status=1, owned=owned) == 125
    assert calls.read_text().splitlines() == [f"--host unix:///var/run/docker.sock stop {owned}"]
    assert run(stop, owned=owned) == 0
    assert calls.read_text().splitlines()[-1].endswith("rm " + owned)
    binding = dict(reference="legacy:tag", pinned="sha256:" + "b" * 64)
    start = 'docker rm -f "$1" || true\ndocker run --name "$1" --detach --gpus all legacy:tag serve\n'
    assert run(start.replace('"$1"', 'other', 1), **binding) == 125
    assert run(start.replace("legacy:tag", "wrong"), **binding) == 125
    assert len(calls.read_text().splitlines()) == 3
    assert run(start, status=1, **binding) == 1
    assert run(start, **binding) == 0
    assert len(calls.read_text().splitlines()) == 5
    last = calls.read_text().splitlines()[-1]
    assert "--pull=never" in last and "legacy:tag" not in last and last.endswith(binding["pinned"] + " serve")
