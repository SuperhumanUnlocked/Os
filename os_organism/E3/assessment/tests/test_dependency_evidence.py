"""BL-207 AP-1b/c: an Assessment run's conditional dependencies, observed only where they apply.

No `wsl.exe` and no agent CLI is started: `run` is faked and records every argv.
Failure mechanisms guarded: a capture that starts a stopped guest without
express authorization (a guest write), packages of another interpreter
attributed to the configured oracle (a false environment), an unreachable
daemon read as a missing or held image, and an unselected agent CLI started.
"""
import json
import os
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import dependency_evidence as de
from os_organism.E3.assessment.oracle_runtime import (
    DEFAULT_ORACLE_DISTRO,
    DEFAULT_ORACLE_PYTHON,
)

OVERRIDE = "/opt/oracle/bin/python"
PIN = de.profile_image()
IMAGE_ID = "sha256:" + "1" * 64
CLIENT, SERVER = {"Version": "29.0.1"}, {"Version": "29.0.2"}


def _answer(interpreter):
    return json.dumps({"interpreter": interpreter, "prefix": "/opt/oracle", "base_prefix": "/opt/py",
                       "python_version": "3.12.3", "marker_environment": {"sys_platform": "linux"},
                       "distributions": [{"name": "inspect_ai", "version": "0.3.297",
                                          "requires_dist": ["httpx"]}]})


class FakeRun:
    def __init__(self, running, capture_rc=0, interpreter=OVERRIDE,
                 docker=(0, {"Client": CLIENT, "Server": SERVER}, ""), image=(0, f"{IMAGE_ID} [{PIN}]", "")):
        self.docker, self.image = docker, image
        self.calls, self.running, self.capture_rc, self.interpreter = [], running, capture_rc, interpreter

    def __call__(self, argv, **_kwargs):
        self.calls.append(argv)
        if argv[:2] == ["wsl.exe", "--list"]:
            listed = "\r\n".join(self.running) + "\r\n" if self.running else ""
            return SimpleNamespace(returncode=0, stdout=listed.encode("utf-16-le"), stderr=b"")
        if "docker" in argv:
            code, stdout, stderr = self.docker if "version" in argv else self.image
            return SimpleNamespace(returncode=code, stderr=stderr,
                                   stdout=stdout if isinstance(stdout, str) else json.dumps(stdout))
        return SimpleNamespace(returncode=self.capture_rc, stdout=_answer(self.interpreter),
                               stderr="no such file" if self.capture_rc else "")


@pytest.mark.skipif(os.name != "nt", reason="the oracle is reached through wsl.exe on Windows only")
@pytest.mark.parametrize(
    ("profile", "running", "start", "capture_rc", "interpreter", "calls", "failure"),
    [
        (de.PROFILE_ORACLE_NOT_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 0, OVERRIDE, 0, None),
        (de.PROFILE_ORACLE_REQUIRED, [], False, 0, OVERRIDE, 1, "not running"),
        (de.PROFILE_ORACLE_REQUIRED, ["Other"], True, 0, OVERRIDE, 4, None),
        (de.PROFILE_ORACLE_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 1, OVERRIDE, 4, "unreachable"),
        (de.PROFILE_ORACLE_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 0, DEFAULT_ORACLE_PYTHON, 4, "wrong interpreter"),
        (de.PROFILE_ORACLE_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 0, OVERRIDE, 4, None),
    ],
    ids=["unselected", "stopped", "start-authorized", "unreachable", "wrong-interpreter", "observed"],
)
def test_a_guest_is_reached_only_when_running_or_authorized(profile, running, start, capture_rc, interpreter,
                                                            calls, failure):
    run = FakeRun(running, capture_rc, interpreter)
    answer = de.capture(profile, environ={"OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON": OVERRIDE}, run=run,
                        start_guest=start)
    assert len(run.calls) == calls
    assert answer["guest"]["command_issued"] is (calls == 4)
    if calls == 4:
        # The exact configured interpreter, override respected, in the configured guest.
        assert run.calls[1][:5] == ["wsl.exe", "-d", DEFAULT_ORACLE_DISTRO, "--", OVERRIDE]
    if failure is None:
        assert answer["failures"] == []
        if profile == de.PROFILE_ORACLE_REQUIRED:
            assert [i["name"] for i in answer["items"]] == ["inspect_ai"]
            assert answer["binding"]["sources"]["python"].startswith("override")
        else:
            assert answer["applicability"].startswith("inapplicable") and answer["items"] == []
            assert answer["sandbox"] is None
    else:
        assert failure in answer["failures"][0] and answer["items"] == []


DOWN = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"


@pytest.mark.skipif(os.name != "nt", reason="the oracle is reached through wsl.exe on Windows only")
@pytest.mark.parametrize(
    ("docker", "image", "statuses", "docker_calls"),
    [
        ((0, {"Client": CLIENT, "Server": SERVER}, ""), (0, f"{IMAGE_ID} [{PIN}]", ""),
         ("present", "present", "present"), 2),
        ((127, "", "docker: command not found"), None, ("absent", "not-observed", "not-observed"), 1),
        ((1, {"Client": CLIENT, "Server": None}, DOWN), None, ("present", "unreachable", "not-observed"), 1),
        ((1, "garbage", ""), None, ("unverified", "not-observed", "not-observed"), 1),
        ((0, {"Client": CLIENT, "Server": SERVER}, ""), (1, "", f"Error response from daemon: No such image: {PIN}"),
         ("present", "present", "absent"), 2),
        # The daemon went away between the two calls: still not evidence of a missing image.
        ((0, {"Client": CLIENT, "Server": SERVER}, ""), (1, "", DOWN), ("present", "present", "unverified"), 2),
    ],
    ids=["held", "no-client", "daemon-unreachable", "unreadable", "image-missing", "daemon-lost"],
)
def test_only_an_answering_daemon_is_image_evidence(docker, image, statuses, docker_calls):
    run = FakeRun([DEFAULT_ORACLE_DISTRO], docker=docker, image=image)
    answer = de.capture(de.PROFILE_ORACLE_REQUIRED, run=run,
                        environ={"OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON": OVERRIDE})
    sandbox = answer["sandbox"]
    assert tuple(sandbox[part]["status"] for part in ("client", "server", "image")) == statuses
    asked = [argv[argv.index("docker") + 1:] for argv in run.calls if "docker" in argv]
    assert [argv[0] for argv in asked] == ["version", "image"][:docker_calls]
    held = statuses[2] == "present"
    assert (sandbox["image"]["image_id"], sandbox["image"]["repo_digests"]) == ((IMAGE_ID, [PIN]) if held
                                                                                else (None, None))
    # The interpreter evidence of the same guest is unaffected.
    assert answer["failures"] == [] and answer["items"]


class FakeCli:
    """The fenced agent CLI: records its argv, answers a version, a failure or a refused start."""

    def __init__(self, stdout=b"2.1.292 (Claude Code)", returncode=0, raises=None):
        self.calls, self.stdout, self.returncode, self.raises = [], stdout, returncode, raises

    def __call__(self, argv, **_kwargs):
        self.calls.append(argv)
        if self.raises:
            raise self.raises
        return SimpleNamespace(returncode=self.returncode, stdout=self.stdout, stderr=b"")


@pytest.mark.parametrize("tool", ["claude-code", "codex"])
@pytest.mark.parametrize(
    ("override", "on_path", "cli", "status", "started"),
    [
        (False, True, {}, "present", 1),
        (True, False, {}, "present", 1),
        (False, False, {}, "missing", 0),
        (True, True, {"raises": PermissionError("denied")}, "inaccessible", 1),
        (False, True, {"returncode": 1}, "unverified", 1),
    ],
    ids=["path", "override", "missing", "inaccessible", "unverified"],
)
def test_only_the_selected_judge_cli_is_started_and_only_for_its_version(monkeypatch, tmp_path, tool, override,
                                                                         on_path, cli, status, started):
    from os_organism.E3.assessment.instruments.judge import agent_cli

    executable = tmp_path / "judge.exe"
    executable.write_bytes(b"")
    asked = []
    monkeypatch.setattr(agent_cli.shutil, "which",
                        lambda name: asked.append(name) or (str(executable) if on_path else None))
    run = FakeCli(**cli)
    answer = de.capture_judge(f"agent-cli:{tool}", executable=str(executable) if override else None, run=run)
    items = {item["tool"]: item for item in answer["items"]}
    selected = items.pop(tool)
    assert (selected["status"], selected["version"]) == (status, "2.1.292" if status == "present" else None)
    assert run.calls == [[str(executable), "--version"]] * started
    assert asked == ([] if override else [selected["executable"]])
    assert [(i["status"], i["path"]) for i in items.values()] == [("unselected", None)]


@pytest.mark.parametrize("selection", ["none", "local-endpoint:http://user:secret@127.0.0.1:8000/v1"])
def test_a_run_without_an_agent_cli_starts_none_and_keeps_no_url(monkeypatch, selection):
    from os_organism.E3.assessment.instruments.judge import agent_cli

    monkeypatch.setattr(agent_cli.shutil, "which", lambda name: pytest.fail(f"resolved {name}"))
    run = FakeCli()
    answer = de.capture_judge(selection, run=run)
    assert run.calls == [] and answer["applicability"].startswith("inapplicable")
    assert {i["status"] for i in answer["items"]} == {"unselected"} and "secret" not in json.dumps(answer)
