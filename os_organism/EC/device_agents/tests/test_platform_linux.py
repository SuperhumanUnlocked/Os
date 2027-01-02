import subprocess
from unittest.mock import MagicMock

import pytest

from os_organism.EC.device_agents.app.platform.linux import (
    container_inspector,
    service_manager,
)
from os_organism.EC.device_agents.app.platform.linux.container_inspector import (
    DockerInspector,
    container_running,
    observe_heavy,
    observe_state,
)


def test_trial_supervisor(monkeypatch):
    from os_organism.EC.device_agents.app.platform.linux import _trial_runner as runner

    policy = dict(poll_seconds=1, grace_seconds=0, consecutive_samples=5, available_floor_gib=6,
                  free_floor_gib=2, free_available_ceiling_gib=10)
    gib = 1 << 20
    counts = (0, 0)
    for reading in [(10*gib, gib)] + [(5*gib, 2*gib)]*4 + [(6*gib, gib)]*4:
        counts = runner._pressure(policy, counts, *reading)
        assert max(counts) < 5
    assert runner._pressure(policy, counts, 6*gib, gib) == (0, 5)
    assert runner._pressure(policy, counts, 10*gib, gib) == (0, 0)

    identity = "a"*64
    limits = dict(memory_bytes=123, memory_swap_bytes=123, watchdog=policy)
    trial = ("b"*64, "c"*64)
    progress = MagicMock()
    monkeypatch.setattr(runner.guard, "require_progress", progress)
    monkeypatch.setattr(runner.docker, "_local", MagicMock(return_value="123|124\n"))
    with pytest.raises(ValueError, match="caps"):
        runner.verify_limits(identity, limits, trial)
    runner.docker._local.return_value = "123|123\n"
    runner.verify_limits(identity, limits, trial)
    progress.assert_called_once_with(identity, trial, policy)


def test_trial_image_command_and_memory(monkeypatch):
    import json
    from io import StringIO

    image = "sha256:" + "8"*64
    wrapper = ["/opt/nvidia/nvidia_entrypoint.sh"]

    def inspect(*args):
        assert args[-1] == image
        return json.dumps(resolved) + "\n" + json.dumps(dict(Entrypoint=entry, Cmd=cmd, Env=env)) + "\n"

    monkeypatch.setattr(container_inspector, "_local", inspect)
    resolved, env = image, ["HF_HOME=/overridden"]
    for entry, cmd, mode in [(["vllm", "serve"], None, "image_entrypoint"),
                             (None, [], "explicit_serve"), (wrapper, None, "explicit_serve")]:
        container_inspector._trial_invocation(image, mode, upstream=True)
        with pytest.raises(PermissionError):
            container_inspector._trial_invocation(image, "explicit_serve" if mode == "image_entrypoint"
                                                 else "image_entrypoint", upstream=True)
        cmd = ["serve"]
        with pytest.raises(PermissionError):
            container_inspector._trial_invocation(image, mode, upstream=True)
    for entry, cmd, resolved, env in [
        (wrapper, [], image, []), (wrapper + ["serve"], None, image, []),
        (["sh", "-c"], None, image, []), (wrapper, None, "sha256:" + "1"*64, []),
        (wrapper, None, image, ["HF_HUB_CACHE=/elsewhere"]),
    ]:
        with pytest.raises(PermissionError):
            container_inspector._trial_invocation(image, "explicit_serve", upstream=True)
    facts = "MemTotal: 4097 kB\nMemAvailable: 3072 kB\n"
    monkeypatch.setattr(container_inspector, "open", lambda *args, **kwargs: StringIO(facts), raising=False)
    assert container_inspector._trial_memory_facts() == dict(total_mib=4, available_mib=3)
    facts += "MemAvailable: 4096 kB\n"
    with pytest.raises(ValueError):
        container_inspector._trial_memory_facts()


# === stdlib shadow: subpackage named `platform` must not shadow the stdlib module ===

def test_pinned_image_cli_through_cache_guard(monkeypatch):
    import json

    from os_organism.EC.device_agents.app.core import resolver
    from os_organism.EC.device_agents.app.platform.linux import _trial_runner as runner

    reference = "nvcr.io/nvidia/vllm:26.12-py3@sha256:d67a0f152ac297159c7063a5b958beb7958b5c620b25e2a477ac63c98146da38"
    image = "sha256:8dfb51692546996bdb95a33ba8bddfe37efd473e8ad39bc0b431de596c5b7918"
    wrapper = [container_inspector.NVIDIA_ENTRYPOINT]
    base = dict(Entrypoint=wrapper)
    config = base
    identity = image
    failure = False
    cut = False

    def inspect(argv, **kwargs):
        assert argv[:6] == ["docker", "--host", "unix:///var/run/docker.sock", "image", "inspect", "--format"]
        fmt, key = argv[6:]
        if key == reference:
            assert fmt == '{{.Id}}|{{join .RepoDigests " "}}'
            raw = image + "|" + reference.replace(":26.12-py3", "") + "\n"
        else:
            assert key == image and fmt == "{{json .Id}}\n{{json .Config}}"
            data = config if isinstance(config, str) else json.dumps(config)
            raw = json.dumps(identity) + "\n" + data + ("\n" if not cut else "")
        return subprocess.CompletedProcess(argv, int(failure), raw.encode(), b"")

    monkeypatch.setattr(container_inspector, "_survey_run", inspect)
    monkeypatch.setattr(runner, "subprocess", MagicMock())
    assert resolver._pinned_image(reference)[0] == image
    command = ["docker", "--mount", "cache", "--volume", "/source:/model:ro", image, "vllm", "serve", "model"]
    owned = dict(launched=(image, "rev"))

    def invoke():
        return container_inspector._trial_invocation(image, "explicit_serve", upstream=True)

    def refuse():
        with pytest.raises((PermissionError, ValueError)) as error:
            runner._guarded(command, (), {}, owned, expected=(wrapper, None))
        assert "secret" not in str(error.value)
        runner.subprocess.Popen.assert_not_called()

    for config in (base, dict(base, Cmd=None, Env=None, Volumes=None), dict(base, Env=[], Volumes={})):
        assert invoke() == (wrapper, None)
    for config in (None, [], "null", '{"Cmd":null,"Cmd":[]}', '{"Env":["secret',
                   dict(base, Cmd=[]), dict(base, Cmd=["serve"]), dict(base, Cmd=False),
                   dict(base, Entrypoint=["sh"]), dict(base, Env=["secret"]), dict(base, Volumes=[]),
                   dict(base, Volumes={"/opt/nvidia": {}}), dict(base, Volumes={"/a/../b": {}}),
                   dict(base, Volumes={"/a": None}), dict(base, Env=["A=" + "x"*32768])):
        with pytest.raises(PermissionError) as error:
            invoke()
        assert "secret" not in str(error.value)
        refuse()
    for config in (dict(base, Env=["HF_HUB_CACHE=secret"]), dict(base, Volumes={"/model/sub": {}}),
                   dict(base, Volumes={"/os-runtime-cache": {}}), {}):
        refuse()
    for config in (dict(base, Env=["TIKTOKEN_CACHE_DIR=/model"]),
                   dict(base, Env=["TIKTOKEN_RS_CACHE_DIR=/opt/nvidia/hooks"]),
                   dict(base, Env=["TIKTOKEN_CACHE_DIR=/secret"], Volumes={"/secret/volume": {}})):
        refuse()
    config = dict(base, Env=["TIKTOKEN_RS_CACHE_DIR=/native"])
    command[1:1] = ["--env", "TIKTOKEN_RS_CACHE_DIR=/model/secret"]
    refuse()
    del command[1:3]
    config = base
    for identity, failure, cut in (("sha256:" + "f"*64, False, False), (image, True, False), (image, False, True)):
        with pytest.raises(PermissionError):
            invoke()
        refuse()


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

def test_stop_service_command_and_kwargs():
    fake = MagicMock(return_value=MagicMock(returncode=0))
    service_manager.stop_service("ollama", runner=fake)
    args, kwargs = fake.call_args
    assert args[0] == ["sudo", "-n", "systemctl", "stop", "ollama"]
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
    unit = b"LoadState=not-found\nActiveState=inactive\nSubState=dead\nJob=\n"
    exited = identity + b"|exited\n"
    stopped = identity + b"|exited|false|false|false|0|false|no|runc|false|exposed|labels++\n"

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
        busy = restartable.replace(b"exited|false|false|false|0", row + b"|31")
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
    for state, dead in ((b"created", b"false"), (b"dead", b"true"), (b"exited", b"false")):
        listed = exited.replace(b"exited", state)
        row = stopped.replace(b"exited", state).replace(b"|0|false|", b"|0|" + dead + b"|")
        assert survey(listed, row, unit, b"pid\n", listed)[0] == (False, False, False)
        assert survey(listed, row.replace(b"|0|", b"|42|")) == (None, 2)
        assert survey(listed, row.replace(b"|0|" + dead, b"|0|unknown")) == (None, 2)
    isolated = identity + b"|running\n"
    mount = identity + b"|running|true|false|false|31|false|no|runc|false|isolated|labels\n"
    assert survey(isolated, mount, unit, b"pid\n4312\n", isolated,
                  client=lambda pid: pid == "4312")[0] == (False, False, False)
    for bad in (b"LoadState=loaded\nActiveState=active\nSubState=running\nJob=\n",
                unit.replace(b"Job=", b"Job=19"), unit.replace(b"Job=\n", b"")):
        assert survey(b"", bad) == (None, 2)


def test_state_physical_evidence():
    first, other = "a" * 64, "b" * 64
    session, bundle = "c" * 64, "d" * 64
    quiet = "LoadState=loaded\nActiveState=inactive\nSubState=dead\nJob=\n"
    active = quiet.replace("inactive", "active").replace("dead", "running")
    running = first + "|running\n"
    row = first + '|running|true|false|false|42|false|no|runc|false|exposed|labels+|/vllm_one|"canonical"|||\n'
    candidate = row.replace("labels+", "labels+++").replace("|||", f'||"{session}"|"{bundle}"')
    observed = f"true|{first}|sha256:{other}\n"

    def state(listing="", inspected="", *, proof=observed, unit=quiet, final=None,
              second=None, gpu="pid\n", second_unit=None):
        answers = iter((listing, final if final is not None else listing))
        units = iter((unit, second_unit if second_unit is not None else unit))
        rows = iter((inspected, second if second is not None else inspected))

        def run(cmd, *, timeout):
            assert 0 < timeout <= 8
            if cmd[0] == "systemctl":
                text = next(units)
            elif cmd[0] == "nvidia-smi":
                text = gpu
            elif cmd[3] == "ps":
                text = next(answers)
            elif "DeviceRequests" in cmd[cmd.index("--format") + 1]:
                text = next(rows)
            else:
                assert cmd[1:4] == ["--host", "unix:///var/run/docker.sock", "inspect"]
                text = proof
            if text is None:
                raise TimeoutError("private-host-token")
            return _cp(stdout=text.encode(), stderr=b"")

        return observe_state(runner=run, client=lambda pid: pid == "123")

    assert state(gpu="pid\n123\n").occupancy == "FREE"
    assert state(gpu="pid\n999\n").occupancy == "UNKNOWN"
    assert state(unit=active, gpu=None).occupancy == "OLLAMA"
    assert state(unit=quiet.replace("Job=", "Job=7")).occupancy == "PENDING"
    assert state(second_unit=active).occupancy == "UNKNOWN"
    assert state(final=running).occupancy == "UNKNOWN"
    assert state(running, row.replace("labels+", "labels").replace('"canonical"', "")).occupancy == "CONFLICT"
    result = state(running, row)
    assert result.occupancy == "PRODUCTIVE" and result.live_complete
    assert result.live[0].model_dump() == dict(namespace="productive", container_name="vllm_one",
                                               profile_id="canonical", instance_id=first,
                                               session_id=None, bundle_id=None)
    assert result.live[0]._live_revision is None
    labeled = row.replace("labels+", "labels++").replace("|||", f'|"{other}"||')
    current = state(running, labeled)
    assert current.live[0]._live_revision == other
    assert current.model_dump() == result.model_dump()
    for invalid in ('"short"', '"private-host-token"', 'null', '""'):
        historical = state(running, labeled.replace(f'"{other}"', invalid))
        assert historical.live[0].instance_id == first and historical.live[0]._live_revision is None
        assert not historical.live_complete and invalid not in str(historical.model_dump())
    assert state(running, row, unit=active).occupancy == "CONFLICT"
    result = state(running, candidate)
    assert result.occupancy == "TRIAL" and result.live[0].namespace == "trial"
    assert (result.live[0].session_id, result.live[0].bundle_id) == (session, bundle)
    for partial in (candidate.replace(session, ""), candidate.replace(bundle, ""),
                    candidate.replace(f'"{session}"', "").replace("labels+++", "labels++"),
                    row.replace("canonical", "/private-host-token")):
        result = state(running, partial)
        assert result.occupancy == "UNKNOWN" and not result.live and not result.live_complete
        assert "private-host-token" not in result.model_dump_json()
    for replaced in (state(running, row, proof=observed.replace(first, other)),
                     state(running, row, final=running.replace(first, other)),
                     state(running, row, proof="false||\n")):
        assert replaced.occupancy == "UNKNOWN" and not replaced.live
    for incomplete in (state(running, candidate, unit=None),
                       state(running + other + "|running\n", candidate)):
        assert incomplete.occupancy == "UNKNOWN" and incomplete.live[0].instance_id == first
        assert "private-host-token" not in incomplete.model_dump_json()
    stopped = running.replace("running", "exited")
    inactive = row.replace("running|true|false|false|42", "exited|false|false|false|0")
    restart = inactive.replace("|no|", "|always|")
    assert state(stopped, inactive).occupancy == "FREE"
    assert state(stopped, restart).occupancy == "PENDING"
    restarting = restart.replace("exited|false|false|false", "restarting|true|false|true")
    assert state(first + "|restarting\n", restarting).occupancy == "PENDING"
    assert state(stopped, inactive, second=restart).occupancy == "UNKNOWN"
    assert state(stopped, inactive.replace("|0|", "|42|")).occupancy == "UNKNOWN"


def test_gpu_client_attribution(monkeypatch):
    from types import SimpleNamespace

    from os_organism.EC.device_agents.app.platform.linux import (
        container_inspector as inspector,
    )

    exe = "/usr/bin/ffmpeg"
    trusted = SimpleNamespace(st_uid=0, st_mode=0o755, st_dev=1, st_ino=2)
    monkeypatch.setattr(inspector, "os", SimpleNamespace(
        readlink=lambda path: exe, stat=lambda path: trusted,
        path=SimpleNamespace(samestat=lambda left, right: left is right),
    ))
    assert inspector._known_client("4312")
    exe = "/tmp/ffmpeg"
    assert not inspector._known_client("4312")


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
        result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, timeout=10)
        assert not result.stdout
        return result.returncode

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
    assert run(start.replace("--detach ", ""), **binding) == 125
    assert run(start, status=1, **binding) == 1
    assert run("echo " + "d" * 64 + "\n" + start, **binding) == 0
    assert len(calls.read_text().splitlines()) == 5
    last = calls.read_text().splitlines()[-1]
    assert "--pull=never" in last and "legacy:tag" not in last and last.endswith(binding["pinned"] + " serve")
