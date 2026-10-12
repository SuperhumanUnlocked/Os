"""Generic assessor sandbox driver (BL-158 WO-1-F3a-1). Candidate code runs ONLY in Inspect Docker.

stdin: one JSON payload `{manifest, fixture, hidden, files}` -- file contents,
never a command, a host pathname or an executable script. `manifest` is a
validated case manifest (`contract.py`), `fixture`/`hidden` the case's listed
files, `files` the candidate's repository. stdout: one result. Docker
lifecycle chatter is redirected to stderr.

This file runs in the WSL oracle interpreter: stdlib and `inspect_ai` only,
no Gepetto import. Its identity and allowed-write rules are restated from
`contract.py`; a test holds the two equal.
"""
import asyncio
import contextlib
import hashlib
import json
import sys
import time
from pathlib import Path

COMPOSE = Path(__file__).with_name("compose.yaml")
PROJECT = "bl158-sandbox-case"
USER = "65534:65534"
WORKSPACE = "/workspace/"
MAX_FILE_CHARS = 65536
MAX_STDIN_CHARS = 1_500_000
PROVIDER = "inspect/docker"

PROTECTED_CHANGE = "fixture_or_protected_file_changed"
NONTERMINATION = "nontermination"
SANDBOX_TIMEOUT = "sandbox_timeout"
DRIVER_WALL_TIMEOUT = "driver_wall_timeout"
PROFILE_MISMATCH = "sandbox_profile_mismatch"
EXEC_TIMEOUT = "EXEC_TIMEOUT"
DRIVER_WALL = "DRIVER_WALL"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def case_identity(manifest, fixture, hidden):
    """sha256 over the manifest and exactly the files it lists (same as `contract.case_identity`)."""
    material = {"manifest": manifest, "fixture": fixture, "hidden": hidden}
    return "sha256:" + hashlib.sha256(b"gepetto-sandbox-case\0" + canonical(material)).hexdigest()


def candidate_digest(files):
    return "sha256:" + hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def profile_image(text):
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("image:"):
            return stripped.split(":", 1)[1].strip()
    return None


def protected_change(manifest, fixture, files):
    """True when the candidate changed anything outside the allowed write set."""
    allowed = set(manifest["allowed_writes"])
    return (not isinstance(files, dict) or set(files) != set(fixture)
            or any(not isinstance(v, str) or len(v) > MAX_FILE_CHARS for v in files.values())
            or any(files[n] != fixture[n] for n in fixture.keys() - allowed))


class _ExecTimeout(Exception):
    def __init__(self, stage):
        super().__init__(stage)
        self.stage = stage


async def _exec(sandbox, stage, command, seconds, stdin=None):
    try:
        return await sandbox.exec(command, input=stdin, timeout=seconds,
                                  timeout_retry=False, user=USER)
    except TimeoutError:
        raise _ExecTimeout(stage) from None


async def _hidden_stage(sandbox, manifest, hidden, seconds):
    spec = manifest["hidden"]
    if spec["kind"] == "program":
        run = await _exec(sandbox, "hidden", ["python", "-I", "-B", "-c", hidden[spec["program"]]],
                          seconds, stdin=hidden[spec["input"]])
        try:
            actual = json.loads(run.stdout)
        except (ValueError, TypeError):
            actual = None
        matched = actual == json.loads(hidden[spec["expected"]])
        return {"kind": "program", "exit_ok": run.success, "matched": matched,
                "passed": run.success and matched}
    for path in spec["files"]:
        await sandbox.write_file(WORKSPACE + path, hidden[path])
    run = await _exec(sandbox, "hidden", list(spec["command"]), seconds)
    return {"kind": "tests", "exit_ok": run.success, "passed": run.success}


async def assess(payload, environment, state=None):
    """One case against one candidate. `environment` is the Inspect sandbox class.

    `state["cleaned"]` turns True once the sandbox is torn down, so a driver
    wall that cancels this coroutine can still report cleanup.
    """
    state = {} if state is None else state
    started = time.monotonic()
    manifest, fixture, hidden = payload["manifest"], payload["fixture"], payload["hidden"]
    files = payload["files"]
    seconds = manifest["limits"]["exec_timeout_seconds"]
    base = {"passed": False, "public_tests": None, "hidden_result": None,
            "case_identity": case_identity(manifest, fixture, hidden),
            "candidate_digest": candidate_digest(files) if isinstance(files, dict) else None}
    if profile_image(COMPOSE.read_text(encoding="utf-8")) != manifest["image"]:
        state["cleaned"] = True
        return base | {"reason": PROFILE_MISMATCH, "provider": None, "sandbox_cleaned": True, "timings": {}}
    if protected_change(manifest, fixture, files):
        state["cleaned"] = True
        return base | {"reason": PROTECTED_CHANGE, "provider": None, "sandbox_cleaned": True, "timings": {}}
    config = str(COMPOSE)
    environments = {}
    timings = {}
    result = base | {"reason": "sandbox_incomplete"}
    try:
        await environment.task_init(PROJECT, config)
        environments = await environment.sample_init(PROJECT, config, {})
        sandbox = environments["default"]
        for path, contents in files.items():
            await sandbox.write_file(WORKSPACE + path, contents)
        mark = time.monotonic()
        public = await _exec(sandbox, "public", list(manifest["public"]["command"]), seconds)
        timings["public_seconds"] = round(time.monotonic() - mark, 3)
        result["public_tests"] = public.success
        mark = time.monotonic()
        hidden_result = await _hidden_stage(sandbox, manifest, hidden, seconds)
        timings["hidden_seconds"] = round(time.monotonic() - mark, 3)
        result = base | {"passed": public.success and hidden_result["passed"],
                         "public_tests": public.success, "hidden_result": hidden_result}
    except _ExecTimeout as timeout:
        # F158-19: only the candidate's own exec is nontermination (MODEL).
        result = base | {"public_tests": result.get("public_tests"), "reason": NONTERMINATION,
                         "timeout": {"kind": EXEC_TIMEOUT, "stage": timeout.stage, "seconds": seconds}}
    except TimeoutError:
        # A Docker lifecycle step timed out: the harness, never the candidate.
        result = base | {"reason": SANDBOX_TIMEOUT}
    finally:
        if environments:
            await environment.sample_cleanup(PROJECT, config, environments, False)
        await environment.task_cleanup(PROJECT, config, True)
        state["cleaned"] = True
    timings["total_seconds"] = round(time.monotonic() - started, 3)
    return result | {"provider": PROVIDER, "assessor_only": True, "sandbox_cleaned": True,
                     "timings": timings}


async def run(payload, environment, wall=None):
    """`assess` under the case's driver wall; a wall timeout is DRIVER_WALL (GEPETTO)."""
    wall = payload["manifest"]["limits"]["driver_wall_seconds"] if wall is None else wall
    state = {"cleaned": False}
    try:
        return await asyncio.wait_for(assess(payload, environment, state), wall)
    except TimeoutError:
        manifest = payload["manifest"]
        return {"passed": False, "public_tests": None, "hidden_result": None,
                "reason": DRIVER_WALL_TIMEOUT, "timeout": {"kind": DRIVER_WALL, "seconds": wall},
                "case_identity": case_identity(manifest, payload["fixture"], payload["hidden"]),
                "provider": PROVIDER, "assessor_only": True,
                "sandbox_cleaned": state["cleaned"], "timings": {}}


if __name__ == "__main__":
    data = json.loads(sys.stdin.read(MAX_STDIN_CHARS))
    with contextlib.redirect_stdout(sys.stderr):
        from inspect_ai.util._sandbox.docker.docker import DockerSandboxEnvironment
        result = asyncio.run(run(data, DockerSandboxEnvironment))
    print(json.dumps(result))
