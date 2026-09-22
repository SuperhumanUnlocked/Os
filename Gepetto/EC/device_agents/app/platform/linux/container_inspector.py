"""
---
Header_Standard: "V1.4"
Title: "Container Inspector"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/app/platform/linux/container_inspector.py"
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
  - "docker inspect"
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

import logging
import subprocess
from typing import Optional, Tuple

from pydantic import BaseModel, Field

from ...core.models import PresenceState, RuntimeObservation, new_observation

logger = logging.getLogger("spark-agent.docker_inspector")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_DOCKER_TIMEOUT_SEC = 8.0
DEFAULT_LOG_TAIL_LINES = 200
DEFAULT_MAX_LOG_BYTES = 8 * 1024  # 8 KB — matches capability_store limit
CONTAINER_STATUS_TIMEOUT_SEC = 10.0  # lightweight running-check


def container_running(name, runner=subprocess.run, timeout=CONTAINER_STATUS_TIMEOUT_SEC):
    """True iff `docker inspect` reports State.Running == true. A missing container
    (non-zero exit) or a timeout is not-running -> False. Injectable runner keeps
    the docker touchpoint here (the runtime route just delegates).

    COMPATIBILITY PROBE — not a BL-143 reconciliation observer. It cannot say
    "I could not tell" (a timeout and a dead container are both False) and it
    carries no incarnation identity, so it cannot distinguish a container from
    its replacement. Left untouched for the existing Router alive-guard and
    bootstrap callers; new reconciliation work uses observe_container below."""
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
    # Remove (cleanup after inspection)
    # ------------------------------------------------------------------

    def remove(self, container_name: str, force: bool = True) -> bool:
        """
        Remove a container after post-mortem inspection.

        Called by /report-failure after HARD fail:
          inspect -> logs -> classify -> store -> remove.
        NOT called when container is READY (it's a running service).

        Returns True if removal succeeded or container didn't exist.
        """
        args = ["rm"]
        if force:
            args.append("-f")
        args.append(container_name)

        cp = self._run(args)

        if cp.returncode == 0:
            logger.info("Removed container: %s", container_name)
            return True

        stderr = ((cp.stderr or "") + (cp.stdout or "")).strip()
        # "No such container" is fine — already gone
        if "no such container" in stderr.lower() or "not found" in stderr.lower():
            logger.info("Container already gone: %s", container_name)
            return True

        logger.warning("Failed to remove %s: %s", container_name, stderr[:200])
        return False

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
