"""
---
Header_Standard: "V1.4"
Title: "Container Inspector"
DocType: "Code"
CodeType: "Component"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/platform/linux/container_inspector.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Inspects Docker containers via CLI (inspect, logs, remove).
  Used by /report-failure pipeline to gather post-mortem evidence.
  Also hosts observe_container: the Docker adapter for the BL-143
  device-neutral RuntimeObservation contract. Docker vocabulary stops
  here — callers above receive only the neutral observation.
  No Docker SDK dependency — subprocess only.
DocID: "da-container-inspector-001"
Visibility: "Visible"
Calls:
  - "docker ps"
  - "docker inspect"
  - "systemctl show"
  - "nvidia-smi"
  - "docker logs"
  - "docker image inspect"
  - "docker rm"
DependsOn:
  - "system:docker-cli"
Phase: "2.9.6.4"
---

Purpose: Post-mortem container inspection for Capability Store pipeline.
Design: ChatGPT (structure), Claude (implementation), Mirko (review).
Note: docker logs sends container stderr to process stderr.
      vLLM crash messages (e.g. "No valid attention backend") are on stderr.
      Both streams MUST be captured.
"""

from __future__ import annotations

import json
import logging
import os
import re
import selectors
import subprocess
import time
from typing import Optional, Tuple

from pydantic import BaseModel, Field

from ...core.models import (
    LiveHeavy,
    PresenceState,
    RuntimeObservation,
    RuntimeState,
    new_observation,
)

logger = logging.getLogger("spark-agent.docker_inspector")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_DOCKER_TIMEOUT_SEC = 8.0
DEFAULT_LOG_TAIL_LINES = 200
DEFAULT_MAX_LOG_BYTES = 8 * 1024  # 8 KB — matches capability_store limit
CONTAINER_STATUS_TIMEOUT_SEC = 10.0  # lightweight running-check


# One bounded snapshot of the local Linux GPU host. No Docker context,
# credential helpers, environment, command lines or label values in evidence.
_LOCAL_DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
_MAX_CONTAINERS = 128
_MAX_OUTPUT = 32768
_LIST = ("ps", "--all", "--no-trunc", "--format", "{{.ID}}|{{.State}}")
_HEAVY_FORMAT = (
    "{{.Id}}|{{.State.Status}}|{{.State.Running}}|{{.State.Paused}}|{{.State.Restarting}}|"
    "{{.State.Pid}}|{{.State.Dead}}|{{.HostConfig.RestartPolicy.Name}}|{{.HostConfig.Runtime}}|{{.HostConfig.Privileged}}|"
    "{{if or .HostConfig.DeviceRequests .HostConfig.Devices .HostConfig.DeviceCgroupRules "
    ".HostConfig.CapAdd}}exposed{{else}}isolated{{end}}|"
    'labels{{range $k, $v := .Config.Labels}}{{if or (eq $k "gepetto.profile_id") '
    '(eq $k "gepetto.profile_revision") (eq $k "gepetto.candidate_session_id") '
    '(eq $k "gepetto.candidate_bundle_id")}}+{{end}}{{end}}'
)


def _survey_run(argv, *, timeout, pass_fds=()):
    """Bound bytes at the pipe, before buffering. Even a warning refuses."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          pass_fds=pass_fds,
                          env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C"}) as child:
        try:
            data = bytearray()
            with selectors.DefaultSelector() as ready:
                ready.register(child.stdout, selectors.EVENT_READ)
                ready.register(child.stderr, selectors.EVENT_READ)
                while ready.get_map():
                    left = deadline - time.monotonic()
                    if left <= 0 or not (events := ready.select(left)):
                        raise TimeoutError
                    for key, _ in events:
                        chunk = os.read(key.fd, 4096)
                        if not chunk:
                            ready.unregister(key.fd)
                        elif key.fileobj is child.stderr or len(data) + len(chunk) > _MAX_OUTPUT:
                            raise ValueError("uncertain survey output")
                        else:
                            data.extend(chunk)
            return subprocess.CompletedProcess(argv, child.wait(timeout=deadline - time.monotonic()),
                                               bytes(data), b"")
        except BaseException:
            child.kill()
            raise


_INACTIVE = {"created", "dead", "exited"}


def _workloads(text):
    states = {}
    for line in text.splitlines():
        identity, state = line.split("|")
        if (not re.fullmatch("[0-9a-f]{64}", identity) or identity in states
                or len(states) >= _MAX_CONTAINERS or state not in _INACTIVE | {"running", "paused", "restarting"}):
            raise ValueError("unresolved workload")
        states[identity] = state
    return states


def _consistent(state, running, paused, restarting, pid, dead):
    if state in _INACTIVE:
        return (running, paused, restarting, pid, dead) == (
            "false", "false", "false", "0", "true" if state == "dead" else "false")
    return (state in {"running", "paused", "restarting"} and running == "true" and dead == "false"
            and paused == ("true" if state == "paused" else "false")
            and restarting == ("true" if state == "restarting" else "false")
            and re.fullmatch("[1-9][0-9]{0,9}", pid) is not None)


def _classify(states, text):
    remaining = states.copy()
    active = conflicting = restartable = False
    for line in text.splitlines():
        (identity, state, running, paused, restarting, pid, dead,
         policy, runtime, privileged, access, labels) = line.split("|")
        if (remaining.pop(identity) != state
                or not _consistent(state, running, paused, restarting, pid, dead)
                or policy not in {"no", "always", "on-failure", "unless-stopped"}
                or (state == "restarting" and policy == "no")
                or not re.fullmatch("[a-zA-Z0-9_.-]+", runtime)
                or privileged not in {"true", "false"} or access not in {"exposed", "isolated"}
                or not re.fullmatch(r"labels\+{0,4}", labels)):
            raise ValueError("unstable workload")
        # Generated productive and Trial launches request GPUs and bind profile
        # labels. A data mount alone says nothing about Heavy activity.
        # Keep unclassified device access and privileged runtimes exclusive.
        if (runtime, privileged, access, labels) == ("runc", "false", "isolated", "labels"):
            continue
        active |= state not in _INACTIVE
        restartable |= policy != "no"
        conflicting |= labels == "labels" and (state not in _INACTIVE or policy != "no")
    if remaining:
        raise ValueError("incomplete workload inspection")
    return active, conflicting, restartable


def _known_client(pid):
    # Never need cross-user access to Ollama. An active unit already vetoes.
    proc = f"/proc/{pid}"
    executable = os.readlink(proc + "/exe")
    if executable != "/usr/bin/ffmpeg":
        return False
    info = os.stat(executable)
    return (info.st_uid == 0 and not info.st_mode & 0o022
            and os.path.samestat(info, os.stat(proc + "/exe")))


def _reader(runner):
    run = _survey_run if runner is None else runner
    deadline = time.monotonic() + DEFAULT_DOCKER_TIMEOUT_SEC

    def read(*argv):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        result = run(list(argv), timeout=remaining)
        data = result.stdout
        if (time.monotonic() >= deadline or type(result.returncode) is not int or result.returncode != 0
                or result.stderr != b"" or not isinstance(data, bytes) or len(data) > _MAX_OUTPUT
                or (data and not data.endswith(b"\n")) or re.search(rb"[^\x20-\x7e\n]", data)):
            raise ValueError("survey unavailable")
        return data.decode("ascii")

    return read


def _unit(read):
    lines = read("systemctl", "show", "--all", "--property=LoadState,ActiveState,SubState,Job",
                 "ollama.service").splitlines()
    fields = dict(line.split("=", 1) for line in lines)
    if len(lines) != 4 or fields.keys() != {"LoadState", "ActiveState", "SubState", "Job"}:
        return "UNKNOWN"
    loaded, active, sub, job = (fields[key] for key in ("LoadState", "ActiveState", "SubState", "Job"))
    if not job and (active, sub) == ("inactive", "dead"):
        return {"loaded": "INACTIVE", "not-found": "ABSENT"}.get(loaded, "UNKNOWN")
    if loaded == "loaded":
        if job or active in {"activating", "deactivating", "reloading"} or sub == "auto-restart":
            return "PENDING"
        if (active, sub) == ("active", "running"):
            return "ACTIVE"
    return "UNKNOWN"


def _gpu_clear(read, client):
    header, *clients = read("nvidia-smi", "--query-compute-apps=pid", "--format=csv,nounits").splitlines()
    return (header == "pid" and len(clients) <= 128
            and all(re.fullmatch("[1-9][0-9]{0,9}", pid) and client(pid) is True for pid in set(clients)))


def observe_heavy(*, runner=None, client=_known_client):
    """Admission always takes a new reading under Device exclusion."""
    read = _reader(runner)
    try:
        states = _workloads(read(*_LOCAL_DOCKER, *_LIST))
        flags = (False, False, False)
        if states:
            flags = _classify(states, read(*_LOCAL_DOCKER, "inspect", "--type", "container",
                                           "--format", _HEAVY_FORMAT, *sorted(states)))
        if _unit(read) not in {"INACTIVE", "ABSENT"} or not _gpu_clear(read, client):
            return None
        if _workloads(read(*_LOCAL_DOCKER, *_LIST)) != states:
            return None
        return flags
    except Exception:
        # Raw CLI output and exceptions may contain host or credential details.
        return None


# The leading fields are exactly the admission inspection. JSON quoting
# keeps label data from manufacturing another record. Missing and empty
# Trial keys differ: an empty value encodes as two quotes, not an empty field.
_STATE_FORMAT = _HEAVY_FORMAT + "|{{.Name}}" + "".join(
    '|{{range $k, $v := .Config.Labels}}{{if eq $k "gepetto.' + key + '"}}{{json $v}}{{end}}{{end}}'
    for key in ("profile_id", "profile_revision", "candidate_session_id", "candidate_bundle_id")
)


def _live_identity(read, identity, fields):
    name, profile, revision, session, bundle = fields
    if not name.startswith("/") or not profile:
        raise ValueError("missing identity")
    label = re.fullmatch(r'"([0-9a-f]{64})"', revision)
    trial = bool(session or bundle)
    if trial and revision and not label:
        raise ValueError("invalid revision")
    if trial:
        session, bundle = json.loads(session), json.loads(bundle)
        if not all(re.fullmatch("[0-9a-f]{64}", v) for v in (session, bundle)):
            raise ValueError("partial Trial")
    candidate = LiveHeavy(namespace="trial" if trial else "productive", container_name=name[1:],
                          profile_id=json.loads(profile), instance_id=identity,
                          session_id=session or None, bundle_id=bundle or None)

    def inspect(argv, **kwargs):
        # Keep the BL-143 proof on the fixed daemon and inside the same budget.
        return subprocess.CompletedProcess(argv, 0, read(*_LOCAL_DOCKER, *argv[1:]), "")

    observed = observe_container(candidate.container_name, runner=inspect)
    if observed.presence != PresenceState.ALIVE or observed.instance_id != identity:
        raise ValueError("incarnation changed")
    if not trial and label:
        candidate._live_revision = label[1]
    return candidate


def _records(read, states):
    rows = {}
    if not states:
        return rows
    text = read(*_LOCAL_DOCKER, "inspect", "--type", "container", "--format", _STATE_FORMAT, *sorted(states))
    for row in text.splitlines():
        identity = row.partition("|")[0]
        if identity not in states or identity in rows:
            raise ValueError("ambiguous workload")
        rows[identity] = row.split("|")
    return rows


def _physical(read, states, rows, result):
    complete = len(rows) == len(states)
    conflict = pending = False
    for identity, fields in rows.items():
        try:
            state = states[identity]
            if state == "restarting" and fields[1:5] == ["restarting", "true", "false", "true"]:
                # During restart backoff Docker may have no current PID.
                # Keep the admission classifier strict and never infer a live ID.
                pending = True
            active, foreign, restart = _classify({identity: state}, "|".join(fields[:12]))
            conflict |= foreign
            pending |= restart
            if len(fields) != 17 or fields[11].count("+") != sum(bool(v) for v in fields[13:]):
                raise ValueError("unverified label set")
            if not active or foreign or state == "restarting":
                continue
            item = _live_identity(read, identity, fields[12:])
            result.live.append(item)
            if item.namespace == "productive" and fields[14] and not item._live_revision:
                # Preserve independently verified ownership for exact stop.
                complete = False
        except Exception:
            # Preserve other independently bound identities.
            complete = False
    result.live_complete = complete
    return conflict, pending


def observe_state(*, runner=None, client=_known_client):
    """Bounded advisory evidence. Never return process output or a cached admission."""
    result = RuntimeState()
    read = _reader(runner)
    try:
        states = _workloads(read(*_LOCAL_DOCKER, *_LIST))
        rows = _records(read, states)
        conflict, pending = _physical(read, states, rows, result)
    except Exception:
        states = None
    try:
        result.ollama = _unit(read)
        if states is None:
            return result
        quiet = result.ollama in {"INACTIVE", "ABSENT"}
        vacant = (quiet and result.live_complete and not result.live and not conflict and not pending
                  and _gpu_clear(read, client))
        if vacant and rows != _records(read, states):
            result.live_complete = False
            return result
        final = _workloads(read(*_LOCAL_DOCKER, *_LIST))
        if states != final:
            result.live = [item for item in result.live if final.get(item.instance_id) == states[item.instance_id]]
            result.live_complete = False
            return result
        if result.ollama != _unit(read):
            result.ollama = "UNKNOWN"
        if conflict or len(result.live) + (result.ollama == "ACTIVE") > 1:
            result.occupancy = "CONFLICT"
        elif pending or result.ollama == "PENDING":
            result.occupancy = "PENDING"
        elif result.live_complete and result.ollama != "UNKNOWN":
            if result.live:
                result.occupancy = "TRIAL" if result.live[0].namespace == "trial" else "PRODUCTIVE"
            elif result.ollama == "ACTIVE":
                result.occupancy = "OLLAMA"
            elif vacant:
                result.occupancy = "FREE"
    except Exception:
        result.live_complete = False
    return result


def container_running(name, runner=subprocess.run, timeout=CONTAINER_STATUS_TIMEOUT_SEC):
    """True iff `docker inspect` reports State.Running == true. A missing container
    (non-zero exit) or a timeout is not-running -> False. Injectable runner keeps
    the docker touchpoint here (the runtime route just delegates).

    COMPATIBILITY PROBE — not a BL-143 reconciliation observer. It cannot say
    "I could not tell" (a timeout and a dead container are both False) and it
    carries no incarnation identity, so it cannot distinguish a container from
    its replacement. Kept only for the boolean route, which the Router no longer
    calls; reconciliation work uses observe_container below."""
    try:
        cp = runner(
            ["docker", "inspect", "--format", "{{.State.Running}}", name],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False
    return cp.returncode == 0 and (cp.stdout or "").strip().lower() == "true"


# ---------------------------------------------------------------------------
# BL-143 Observation Adapter — docker outcome -> neutral RuntimeObservation
# ---------------------------------------------------------------------------

# Running state AND full container Id AND the artifact it runs, in ONE inspect
# call: all three have to come from the same observation as liveness, or they can
# describe two different incarnations. .Id is the full 64-hex container id, not
# the 12-char short form and not the image id — it is newly generated on every
# `docker run`, which is exactly the "different after recreate" property the
# contract requires. .Image is the content-addressed id of what that incarnation
# was created from, which is the orthogonal question: .Id changes on every
# recreate even when nothing was rebuilt, so it cannot answer "is this the
# artifact I think it is". No repo digest is looked up — that would be a second
# inspect against a different object, and the pair could then disagree.
OBSERVE_FORMAT = "{{.State.Running}}|{{.Id}}|{{.Image}}"

# Docker's proof-of-non-existence. Everything else that exits non-zero (daemon
# unreachable, permission denied, bad format string) is uncertainty, NOT absence
# — mistaking a dead daemon for a dead workload is the failure this guards.
_NOT_FOUND_MARKERS = ("no such object", "no such container")

# Field count OBSERVE_FORMAT produces. Named so the parser and the format string
# cannot drift apart silently.
_OBSERVE_FIELDS = 3

_EVIDENCE_CLIP = 400


def observe_container(
    name,
    runner=subprocess.run,
    timeout=CONTAINER_STATUS_TIMEOUT_SEC,
) -> RuntimeObservation:
    """Observe one workload and return a typed, device-neutral observation.

    TOTAL: never raises. Every failure mode resolves to INDETERMINATE carrying a
    diagnostic, because a reconciler that receives an exception has to invent a
    verdict, and the verdict it invents is usually "absent".

    Presence is about a LIVE INCARNATION, not about a container record:
    a successfully inspected container reporting Running=false is ABSENT (there
    is no live incarnation and the probe proved it), which is also what keeps the
    legacy boolean alive-guard mapping (True/False/None) exact.
    """
    argv = ["docker", "inspect", "--format", OBSERVE_FORMAT, name]
    facts = {"probe_command": " ".join(argv)}

    try:
        cp = runner(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic=f"inspect timed out after {timeout}s",
        )
    except Exception as e:  # OSError, docker binary missing, injected runner faults
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic=f"inspect could not be executed: {type(e).__name__}: {e}",
        )

    stdout = (cp.stdout or "").strip()
    stderr = (cp.stderr or "").strip()
    facts["probe_exit_code"] = str(cp.returncode)
    facts["probe_stdout"] = stdout[:_EVIDENCE_CLIP]
    facts["probe_stderr"] = stderr[:_EVIDENCE_CLIP]

    if cp.returncode != 0:
        combined = f"{stderr} {stdout}".lower()
        if any(marker in combined for marker in _NOT_FOUND_MARKERS):
            return new_observation(
                name, PresenceState.ABSENT, facts=facts,
                diagnostic="inspect proves the workload does not exist",
            )
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic=(
                f"inspect failed (exit {cp.returncode}): "
                f"{(stderr or stdout or 'no output')[:200]}"
            ),
        )

    parts = stdout.split("|")
    if len(parts) != _OBSERVE_FIELDS:
        # A two-field line is an older probe's output, not an absence: it proves
        # nothing about the workload, only that this is not the format asked for.
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic=(
                f"unexpected inspect format ({len(parts)} fields, "
                f"expected {_OBSERVE_FIELDS}): {stdout[:200]}"
            ),
        )

    running_token = parts[0].strip().lower()
    instance_id = parts[1].strip()
    artifact_id = parts[2].strip()
    facts["observed_running"] = running_token
    facts["observed_instance_id"] = instance_id[:_EVIDENCE_CLIP]
    facts["observed_artifact_id"] = artifact_id[:_EVIDENCE_CLIP]

    if running_token == "false":
        return new_observation(
            name, PresenceState.ABSENT, facts=facts,
            diagnostic="inspect proves no live incarnation (not running)",
        )
    if running_token != "true":
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic=f"unreadable running state: {parts[0].strip()[:100]!r}",
        )
    if not instance_id:
        # M3: a nameless incarnation is indistinguishable from its own
        # replacement, so "running" alone does not earn ALIVE.
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic="running reported without incarnation identity",
        )
    if not artifact_id:
        # Same rule, other axis: an incarnation that cannot say what it was
        # created from cannot be checked against what was meant to run.
        return new_observation(
            name, PresenceState.INDETERMINATE, facts=facts,
            diagnostic="running reported without artifact identity",
        )

    return new_observation(
        name, PresenceState.ALIVE,
        instance_id=instance_id, artifact_id=artifact_id, facts=facts,
    )


# ---------------------------------------------------------------------------
# Result Model (Pydantic — this is data)
# ---------------------------------------------------------------------------

class DockerInspectResult(BaseModel):
    """Post-mortem snapshot of a container's state."""
    container_name: str

    exists: bool = Field(default=False)
    running: bool = Field(default=False)

    exit_code: Optional[int] = Field(default=None)
    oom_killed: Optional[bool] = Field(default=None)

    started_at: Optional[str] = Field(default=None)
    finished_at: Optional[str] = Field(default=None)

    error: Optional[str] = Field(default=None)

    # Identity — needed for digest-keyed store
    image_id: Optional[str] = Field(default=None, description="sha256:... from container inspect")
    repo_digest: Optional[str] = Field(default=None, description="nvcr.io/...@sha256:... if available")


# ---------------------------------------------------------------------------
# Inspector (regular class — not a Pydantic model)
# ---------------------------------------------------------------------------

class DockerInspector:
    """
    Inspects Docker containers via CLI subprocess calls.

    Design principles:
    - CLI only, no Docker SDK (fewer dependencies, simpler debugging)
    - Format strings for structured output (no JSON parsing overhead)
    - Short timeouts (8s default) to avoid blocking on hung Docker daemon
    - Both stdout and stderr captured for logs (vLLM writes crashes to stderr)
    """

    def __init__(
        self,
        docker_bin: str = "docker",
        timeout_sec: float = DEFAULT_DOCKER_TIMEOUT_SEC,
        max_log_bytes: int = DEFAULT_MAX_LOG_BYTES,
        runner=subprocess.run,
    ):
        self.docker_bin = docker_bin
        self.timeout_sec = timeout_sec
        self.max_log_bytes = max_log_bytes
        # Injected subprocess runner (default real subprocess.run) so seam tests
        # observe issued commands without patching subprocess internals.
        self._runner = runner

    # ------------------------------------------------------------------
    # Subprocess helper
    # ------------------------------------------------------------------

    def _run(
        self,
        args: list[str],
        timeout: Optional[float] = None,
        merge_stderr: bool = False,
    ) -> subprocess.CompletedProcess:
        """
        Run a docker CLI command.

        merge_stderr: if True, redirect stderr into stdout (needed for docker logs
        because container stderr goes to process stderr).
        """
        t = timeout if timeout is not None else self.timeout_sec
        cmd = [self.docker_bin] + args
        logger.debug("docker cmd: %s", " ".join(cmd))

        stderr_target = subprocess.STDOUT if merge_stderr else subprocess.PIPE

        try:
            return self._runner(
                cmd,
                stdout=subprocess.PIPE,
                stderr=stderr_target,
                text=True,
                timeout=t,
                check=False,
            )
        except subprocess.TimeoutExpired:
            logger.warning("docker command timed out after %.1fs: %s", t, " ".join(cmd))
            return subprocess.CompletedProcess(
                args=cmd, returncode=-1, stdout="", stderr="timeout"
            )
        except (OSError, subprocess.SubprocessError) as e:
            # A docker that cannot be RUN is a result, not an exception.
            #
            # `subprocess.run` raises FileNotFoundError when `docker_bin` is not
            # on PATH and PermissionError when the account may not exec it --
            # both OSError -- and SubprocessError covers the rest of the
            # family's non-timeout faults. Catching only TimeoutExpired let
            # those escape `_run`, escape every method built on it, and surface
            # in whatever the caller happened to wrap: `image_identity` raised
            # instead of answering its documented `None`, and the resolver's
            # dropdown filter reported it as its own failure.
            #
            # The answer is the timeout path's answer, deliberately: both mean
            # "the probe did not produce an observation", and every reader of
            # `_run` already handles a non-zero return. `stderr` names the
            # exception type so a log still says which of the two it was.
            #
            # This is NOT a presence verdict. `observe_container` in this same
            # module is the reconciliation observer and has always been total
            # in its own right; nothing here feeds it.
            logger.warning(
                "docker command could not be executed (%s): %s",
                type(e).__name__, " ".join(cmd),
            )
            return subprocess.CompletedProcess(
                args=cmd, returncode=-1, stdout="",
                stderr=f"not-executable: {type(e).__name__}: {e}",
            )

    # ------------------------------------------------------------------
    # Inspect
    # ------------------------------------------------------------------

    def inspect(self, container_name: str) -> DockerInspectResult:
        """
        Returns container state summary. Works for running or exited containers.
        If container doesn't exist (e.g. removed by --rm), exists=False.
        """
        result = DockerInspectResult(container_name=container_name)

        # Format: Running|ExitCode|OOMKilled|StartedAt|FinishedAt|Image
        fmt = (
            "{{.State.Running}}"
            "|{{.State.ExitCode}}"
            "|{{.State.OOMKilled}}"
            "|{{.State.StartedAt}}"
            "|{{.State.FinishedAt}}"
            "|{{.Image}}"
        )
        cp = self._run(["inspect", container_name, "--format", fmt])

        if cp.returncode != 0:
            msg = ((cp.stderr or "") + (cp.stdout or "")).strip()
            result.error = msg[:400] if msg else "docker inspect failed"
            logger.info("Container not found: %s (%s)", container_name, result.error)
            return result

        out = (cp.stdout or "").strip()
        parts = out.split("|")
        if len(parts) != 6:
            result.exists = True
            result.error = f"Unexpected inspect format ({len(parts)} parts): {out[:200]}"
            logger.warning("Unexpected inspect format for %s: %s", container_name, result.error)
            return result

        running_s, exit_s, oom_s, started, finished, image_id = parts

        result.exists = True
        result.running = running_s.lower() == "true"

        try:
            result.exit_code = int(exit_s)
        except (ValueError, TypeError):
            result.exit_code = None

        if oom_s.lower() in ("true", "false"):
            result.oom_killed = oom_s.lower() == "true"

        result.started_at = started or None
        result.finished_at = finished or None
        result.image_id = image_id or None

        # Best-effort repo digest (for store keying)
        if result.image_id:
            result.repo_digest = self._resolve_repo_digest(result.image_id)

        logger.info(
            "Inspected %s: exists=%s running=%s exit=%s oom=%s",
            container_name, result.exists, result.running,
            result.exit_code, result.oom_killed,
        )
        return result

    # ------------------------------------------------------------------
    # Logs
    # ------------------------------------------------------------------

    def logs_tail(self, container_name: str, lines: int = DEFAULT_LOG_TAIL_LINES) -> str:
        """
        Returns tail of container logs (stdout + stderr merged), size-limited.

        IMPORTANT: vLLM writes crash messages to stderr, not stdout.
        docker logs sends container-stderr to process-stderr.
        We use merge_stderr=True to capture both in one stream.
        """
        cp = self._run(
            ["logs", "--tail", str(lines), container_name],
            merge_stderr=True,
        )

        if cp.returncode != 0:
            logger.info(
                "docker logs failed for %s: %s",
                container_name, (cp.stdout or "").strip()[:200],
            )
            return ""

        text = cp.stdout or ""
        return self._truncate_log(text)

    # ------------------------------------------------------------------
    # Logs Head+Tail (for classifier — captures early child-process errors)
    # ------------------------------------------------------------------

    def logs_head_tail(
        self,
        container_name: str,
        head_lines: int = 80,
        tail_lines: int = 120,
    ) -> Tuple[str, str]:
        """
        Capture head + tail of container logs for classifier.

        Head catches early child-process errors that scroll out of the tail window
        (e.g. vLLM Engine Core: "No valid attention backend found").
        Tail catches final exit reasons and wrapper errors.

        Uses full `docker logs` (no --tail) because startup crashes produce bounded
        output (typically <200 lines). The existing subprocess timeout (8s) protects
        against hung daemons.

        Returns:
            (head_text, tail_text) — may overlap for short logs. Classifier
            should search BOTH windows. Empty strings on failure.
        """
        cp = self._run(
            ["logs", container_name],
            merge_stderr=True,
        )

        if cp.returncode != 0:
            logger.info(
                "docker logs failed for %s: %s",
                container_name, (cp.stdout or "").strip()[:200],
            )
            return "", ""

        text = cp.stdout or ""
        lines = text.splitlines(keepends=True)
        total = len(lines)

        head = "".join(lines[:head_lines])

        if total > tail_lines:
            tail = "".join(lines[-tail_lines:])
        else:
            tail = "".join(lines)

        logger.info(
            "Captured logs for %s: %d total lines, head=%d tail=%d",
            container_name, total,
            min(head_lines, total), min(tail_lines, total),
        )

        return head, tail

    # ------------------------------------------------------------------
    # Preflight Identity (for Resolver Step 6b)
    # ------------------------------------------------------------------

    def image_identity(self, image_tag: str) -> Optional[str]:
        """
        Preflight digest lookup: get digest for a local image by tag.
        Used by Resolver Step 6b to key Capability Store queries.

        Tries RepoDigests first (registry-assigned sha256), falls back to Image ID.
        Returns digest string (sha256:...) or None if image not found locally.

        Note: This is a LOCAL call (docker image inspect), not a registry call.
        Typical latency: <100ms.
        """
        # Try RepoDigests first (preferred — tracks registry identity)
        fmt = "{{if .RepoDigests}}{{index .RepoDigests 0}}{{end}}"
        cp = self._run(["image", "inspect", image_tag, "--format", fmt])

        if cp.returncode == 0:
            out = (cp.stdout or "").strip()
            if out:
                # Format: "nvcr.io/nvidia/vllm@sha256:abc..." → "sha256:abc..."
                if "@" in out:
                    digest = out.split("@", 1)[1]
                    logger.debug("Resolved digest for %s: %s", image_tag, digest[:30])
                    return digest
                return out

        # Fallback: Image ID (locally built images without RepoDigests)
        cp2 = self._run(["image", "inspect", image_tag, "--format", "{{.Id}}"])
        if cp2.returncode == 0:
            out2 = (cp2.stdout or "").strip()
            if out2:
                logger.info("Using image ID as digest fallback for %s: %s", image_tag, out2[:30])
                return out2

        logger.warning("Cannot resolve digest for image %s (not pulled?)", image_tag)
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve_repo_digest(self, image_id: str) -> Optional[str]:
        """
        Try to resolve repo digest (e.g. nvcr.io/nvidia/vllm@sha256:...)
        from image ID. Returns None if not available (locally built images).
        """
        fmt = "{{if .RepoDigests}}{{index .RepoDigests 0}}{{end}}"
        cp = self._run(["image", "inspect", image_id, "--format", fmt])

        if cp.returncode != 0:
            return None

        digest = (cp.stdout or "").strip()
        return digest or None

    def _truncate_log(self, text: str) -> str:
        """Truncate to last max_log_bytes, aligned to line boundary."""
        if not text:
            return ""
        raw = text.encode("utf-8", errors="replace")
        if len(raw) <= self.max_log_bytes:
            return text
        tail = raw[-self.max_log_bytes:]
        decoded = tail.decode("utf-8", errors="replace")
        # Advance past partial first line for clean start
        nl = decoded.find("\n")
        if nl != -1 and nl + 1 < len(decoded):
            decoded = decoded[nl + 1:]
        return decoded


def _local(*argv, timeout=DEFAULT_DOCKER_TIMEOUT_SEC, **options):
    result = _survey_run([*_LOCAL_DOCKER, *argv], timeout=timeout, **options)
    if (type(result.returncode) is not int or result.returncode != 0
            or result.stderr != b"" or len(result.stdout) > _MAX_OUTPUT):
        raise PermissionError("local Docker evidence unavailable")
    return result.stdout.decode("utf-8" if argv[:2] == ("image", "inspect") else "ascii")


def _trial_memory_facts():
    facts = {}
    with open("/proc/meminfo", encoding="ascii") as source:
        for line in source:
            key, _, value = line.partition(":")
            if key in ("MemTotal", "MemAvailable"):
                if key in facts or not re.fullmatch(r"\s*[0-9]+\s+kB\s*", value):
                    raise ValueError("invalid Linux memory reading")
                facts[key] = int(value.split()[0]) // 1024
    if len(facts) != 2:
        raise ValueError("missing Linux memory reading")
    return dict(total_mib=facts["MemTotal"], available_mib=facts["MemAvailable"])


NVIDIA_ENTRYPOINT = "/opt/nvidia/nvidia_entrypoint.sh"


def _image_config(image):
    # Never address optional fields in Go templates. Missing map keys can
    # abort the CLI before we see even the immutable identity.
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    def invalid(_):
        raise ValueError

    try:
        if not re.fullmatch("sha256:[0-9a-f]{64}", image):
            raise ValueError
        raw = _local("image", "inspect", "--format", "{{json .Id}}\n{{json .Config}}", image)
        identity, data, tail = raw.split("\n")
        config = json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
        if tail or json.loads(identity) != image or not isinstance(config, dict):
            raise ValueError
        fields = ("Entrypoint", "Cmd", "Env", "Volumes")
        if any(key not in fields and key.lower() in {field.lower() for field in fields} for key in config):
            raise ValueError
        for key in ("Entrypoint", "Cmd", "Env"):
            value = config.get(key)
            if value is not None and (not isinstance(value, list) or any(
                    not isinstance(arg, str) or "\0" in arg for arg in value)):
                raise ValueError
        names = set()
        for pair in config.get("Env") or ():
            name, sep, _ = pair.partition("=")
            if not sep or not re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*", name) or name in names:
                raise ValueError
            names.add(name)
        volumes = config.get("Volumes")
        if volumes is not None:
            from ...core.installed_assets import _bind_path

            if not isinstance(volumes, dict) or any(
                    not _bind_path(path) or meta != {} for path, meta in volumes.items()):
                raise ValueError
        return config
    except (ValueError, TypeError, RecursionError, OSError, subprocess.SubprocessError):
        # Decoder and transport exceptions can retain image environment bytes.
        raise PermissionError("unverified Trial image configuration") from None


def _trial_invocation(image, mode, *, upstream=False):
    config = _image_config(image)
    entry, cmd = config.get("Entrypoint"), config.get("Cmd")
    if upstream:
        from ...core.installed_assets import CACHE_REDIRECTS

        if CACHE_REDIRECTS.intersection(pair.partition("=")[0] for pair in config.get("Env") or ()):
            raise PermissionError("image redirects the approved HF cache")
    direct = mode == "image_entrypoint" and entry in (["vllm", "serve"], ["/usr/local/bin/vllm", "serve"])
    empty = mode == "explicit_serve" and entry in (None, [])
    wrapper = mode == "explicit_serve" and entry == [NVIDIA_ENTRYPOINT] and cmd is None
    if wrapper and any(path == "/opt" or path == "/opt/nvidia" or path.startswith("/opt/nvidia/")
                       for path in config.get("Volumes") or ()):
        raise PermissionError("image volume shadows NVIDIA entrypoint or hooks")
    if cmd not in (None, []) or not (direct or empty or wrapper):
        raise PermissionError("incompatible Trial image invocation")
    return entry, cmd


def local_image(reference):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]*(?:@sha256:[0-9a-f]{64}|:[\w.-]+)", reference):
        raise ValueError("unverified image reference")
    output = _local("image", "inspect", "--format", '{{.Id}}|{{join .RepoDigests " "}}', reference)
    image, digests = output.removesuffix("\n").split("|")
    if (not re.fullmatch("sha256:[0-9a-f]{64}", image) or output.count("\n") != 1
            or not output.endswith("\n")
            or any(not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", item) for item in digests.split())
            or "@" in reference and not any(item.endswith("@" + reference.split("@")[1])
                                             for item in digests.split())):
        raise PermissionError("unverified local image")
    return image, tuple(digests.split())


def _container_names():
    output = _local("ps", "--all", "--no-trunc", "--format", "{{.ID}}|{{.Names}}")
    names = {}
    if output and not output.endswith("\n"):
        raise ValueError("incomplete name survey")
    for line in output.splitlines():
        identity, actual = line.split("|")
        if (not re.fullmatch("[0-9a-f]{64}", identity) or not actual
                or identity in names or actual in names.values() or len(names) >= _MAX_CONTAINERS):
            raise ValueError("invalid name survey")
        names[identity] = actual
    return names


def named_container(name):
    return next((cid for cid, actual in _container_names().items() if actual == name), None)


def removal_confirmed(identity, name):
    states = _local(*_LIST)
    if states and not states.endswith("\n"):
        return False
    return identity not in _workloads(states) and named_container(name) is None


class OwnershipConflict(PermissionError):
    """Positive evidence of a different target or owner."""


def verify_owned(identity, name, profile, *, inactive_only=False, launched=None, trial=None, revision=None):
    from ...core import profile_inventory as inventory

    if inventory.DEVELOPMENT:
        local = _local("inspect", "--type", "container", "--format",
                       '{{.Id}}|{{index .Config.Labels "gepetto.installation"}}', identity)
        if local != identity + "|development\n":
            raise OwnershipConflict
    # Range over keys: even an empty Trial label is a namespace conflict.
    fmt = ('{{.Id}}|{{.Name}}|{{index .Config.Labels "gepetto.profile_id"}}|'
           'productive{{range $k, $v := .Config.Labels}}{{if or (eq $k "gepetto.candidate_session_id") '
           '(eq $k "gepetto.candidate_bundle_id")}}+{{end}}{{end}}|'
           '{{.HostConfig.RestartPolicy.Name}}|{{.State.Status}}|{{.State.Running}}|'
           '{{.State.Paused}}|{{.State.Restarting}}|{{.State.Pid}}|{{.State.Dead}}')
    if trial is not None:
        fmt += ('|{{json (index .Config.Labels "gepetto.candidate_session_id")}}'
                '|{{json (index .Config.Labels "gepetto.candidate_bundle_id")}}')
    if launched is not None:
        fmt += '|{{.Image}}|{{index .Config.Labels "gepetto.profile_revision"}}'
    elif revision is not None:
        fmt += '|{{index .Config.Labels "gepetto.profile_revision"}}'
    result = _local("inspect", "--type", "container", "--format", fmt, identity)
    if not result.endswith("\n") or result.count("\n") != 1:
        raise ValueError("incomplete ownership evidence")
    fields = result[:-1].split("|")
    width = 11 + 2 * (trial is not None) + (2 if launched is not None else int(revision is not None))
    if len(fields) != width or not re.fullmatch("[0-9a-f]{64}", fields[0]):
        raise ValueError("invalid ownership evidence")
    # The template adds one plus for each candidate key, regardless of its value.
    marker = "productive" if trial is None else "productive++"
    if fields[:5] != [identity, "/" + name, profile, marker, "no"]:
        raise OwnershipConflict
    if trial is not None and fields[11:13] != [json.dumps(value) for value in trial]:
        raise OwnershipConflict
    if revision is not None and fields[-1] != revision:
        raise OwnershipConflict
    state = fields[5]
    if not _consistent(state, *fields[6:11]):
        raise ValueError("inconsistent lifecycle")
    if state == "restarting" or (inactive_only and state not in _INACTIVE):
        raise OwnershipConflict
    if launched is not None and (state != "running" or tuple(fields[-2:]) != launched):
        raise ValueError("launch unverified")
    return state


def stop_trial(identity, profile, session, bundle, check):
    # A successor may already hold the old name. Only the requested ID matters.
    name = _container_names().get(identity)
    if name is None:
        return
    if not re.fullmatch(r"(vllm|trt)_[A-Za-z0-9_.-]{1,250}", name):
        raise OwnershipConflict

    def verify():
        state = verify_owned(identity, name, profile, trial=(session, bundle))
        check()
        names = _container_names()
        # Docker accepts names as well as IDs. Refuse a competing ID-shaped name.
        if names.get(identity) != name or identity in names.values():
            raise OwnershipConflict
        return state

    if verify() not in _INACTIVE:
        if hasattr(check, "window"):
            check.window()
            verify()
        if _local("stop", identity, timeout=120, pass_fds=check.pass_fds) != identity + "\n":
            raise ValueError("stop unverified")
        if identity not in _container_names():
            return
        if verify() not in _INACTIVE:
            raise ValueError("stop incomplete")
    if hasattr(check, "window"):
        check.window()
        if verify() not in _INACTIVE:
            raise OwnershipConflict
    if (_local("rm", identity, pass_fds=check.pass_fds) != identity + "\n"
            or identity in _container_names()):
        raise ValueError("removal unverified")


def inactive_trial(name, summary):
    """Return only a reclaimable full ID, or None for a vacant name."""
    identity = named_container(name)
    if identity is not None:
        if (not re.fullmatch(r"(vllm|trt)_[A-Za-z0-9_.-]{1,250}", name)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}", summary.display_name)):
            raise OwnershipConflict
        verify_owned(identity, name, summary.display_name, inactive_only=True,
                     trial=(summary.session, summary.bundle), revision=summary.revision)
        names = _container_names()
        if names.get(identity) != name or identity in names.values():
            raise OwnershipConflict
    return identity


def remove_inactive(identity, name, check):
    if hasattr(check, "window"):
        check.window()
        if named_container(name) != identity:
            raise OwnershipConflict
    check()
    # Non-forced removal also refuses if the container has become live.
    if (_local("rm", identity, pass_fds=check.pass_fds) != identity + "\n"
            or not removal_confirmed(identity, name)):
        raise PermissionError("name reuse refused")


# A function scoped to one bash invocation. The generated start's cleanup is
# inert: only an inspected inactive ID may be removed, and Docker arbitrates
# the name atomically. Never remove an intervening arrival. A fatal exit in
# the main shell cannot be hidden by the generated '|| true' in either family.
# Only detached Docker stdout may reach the Agent. Allocate a fresh fd so
# neither inherited lock is clobbered. Script logs never enter this channel.
_START = r"""
exec {receipt}>&1 || exit 125
exec >/dev/null
readonly receipt
docker() {
    case "$1" in
        rm) [[ $# == 3 && $2 == -f && $3 == "$wanted" ]] || exit 125 ;;
        ps) return 0 ;;
        run)
            shift
            [[ $1 == --name && $2 == "$wanted" ]] || exit 125
            local detached=no
            local -a options=()
            while (( $# )); do
                case "$1" in
                    --detach) detached=yes; options+=("$1"); shift ;;
                    --ipc=host) options+=("$1"); shift ;;
                    --label)
                        [[ $# -ge 2 && $2 != gepetto.candidate_* ]] || exit 125
                        options+=("$1" "$2"); shift 2 ;;
                    --name|--gpus|--network|--ulimit|--env|--volume)
                        [[ $# -ge 2 ]] || exit 125
                        options+=("$1" "$2"); shift 2 ;;
                    *) break ;;
                esac
            done
            [[ $detached == yes && $1 == "$reference" ]] || exit 125
            shift
            command docker --host unix:///var/run/docker.sock run --pull=never \
                "${options[@]}" "${trial_labels[@]}" "$pinned" "$@" >&"$receipt" || exit $?
            ;;
        *) exit 125 ;;
    esac
}
readonly -f docker
"""
_STOP = r"""
docker() {
    case "$1" in
        stop) [[ $# == 2 && $2 == "$wanted" ]] || exit 125
              command docker --host unix:///var/run/docker.sock stop "$owned" || exit 125 ;;
        rm) [[ $# == 3 && $2 == -f && $3 == "$wanted" ]] || exit 125
            command docker --host unix:///var/run/docker.sock rm "$owned" || exit 125 ;;
        *) exit 125 ;;
    esac
}
readonly -f docker
"""


def mediated_command(path, argv, name, *, owned=None, reference=None, pinned=None, trial=None):
    import shlex

    from ...core import profile_inventory as inventory

    bindings = {"wanted": name}
    if owned is not None:
        bindings["owned"] = owned
    else:
        bindings.update(reference=reference, pinned=pinned)
    prefix = "".join(f"readonly {key}={shlex.quote(value)}\n" for key, value in bindings.items())
    if owned is None:
        labels = [] if trial is None else trial_labels(*trial)
        if inventory.DEVELOPMENT:
            labels += ["--label", "gepetto.installation=development"]
        prefix += f"readonly -a trial_labels=({shlex.join(labels)})\n"
    code = prefix + (_STOP if owned else _START) + 'source "$0" "$@"'
    if inventory.DEVELOPMENT:
        script = path.read_text(encoding="utf8")
        marker = 'MANIFEST_PATH="/tmp/gepetto_run_${CONTAINER_NAME}.json"'
        if marker in script:
            # Preserve the stock artifact. The launch runs only the validated copy,
            # with its legacy global manifest redirected to a private sink.
            script = script.replace(marker, 'MANIFEST_PATH="/dev/null"')
            code = code.removesuffix('source "$0" "$@"') + script
        if any(fragment in script for fragment in ("/opt/os_organism", "/home/", "/tmp/", "--volume", "--mount")):
            raise OwnershipConflict
    return ["/bin/bash", "--noprofile", "--norc", "-c", code, str(path), *argv]


def trial_labels(session, bundle):
    return ["--label", f"gepetto.candidate_session_id={session}",
            "--label", f"gepetto.candidate_bundle_id={bundle}"]
