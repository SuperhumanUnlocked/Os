"""The QUALIFICATION oracle's interpreter: a configured runtime fact (BL-158 WO-1-D2, F158-08).

The repository-maintenance oracle (`instruments/repository_maintenance/sandbox_oracle.py`)
runs outside the assessment world, in WSL, under its own Python and Inspect.
Where that interpreter lives is operator configuration, read once per run by
`resolve_oracle_runtime` from the environment:

| Variable | Default | Rule |
|---|---|---|
| `GEPETTO_ASSESSMENT_ORACLE_PYTHON` | `DEFAULT_ORACLE_PYTHON` | an absolute POSIX path inside the distro |
| `GEPETTO_ASSESSMENT_ORACLE_DISTRO` | `DEFAULT_ORACLE_DISTRO` | a WSL distribution name |

An invalid value is `OracleConfigError` (the CLI's usage error) before anything
runs. `probe_oracle_runtime` reads what the interpreter actually is -- one
`wsl.exe ... -c` call at run start -- and returns it in the snapshot's fact
shapes (`provenance_snapshot`): `{value, source, declared}` or `{reason}`.
Beside it, `sandbox_image_digest` (BL-158 WO-1-F3a-1) is what the oracle's
Docker daemon holds for the sandbox profile's pinned image: one
`docker image inspect` call, in the same shapes.
Off Windows the oracle runs on this host's interpreter (`sys.executable`), as
before; the configuration then names nothing that is used.

`check_oracle_readiness` (BL-168 WO-4-B, F168-10) is the run-start gate of a
run that needs the oracle: the interpreter answers, at `EXPECTED_PYTHON_VERSION`,
`inspect_ai` imports at `EXPECTED_INSPECT_AI_VERSION`, and the daemon holds the
pinned sandbox image. Every expectation is a fixed pin, never what is observed;
any failed or unobserved check raises `OracleNotReady`. It repairs nothing.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Callable, Mapping

ORACLE_PYTHON_VARIABLE = "GEPETTO_ASSESSMENT_ORACLE_PYTHON"
ORACLE_DISTRO_VARIABLE = "GEPETTO_ASSESSMENT_ORACLE_DISTRO"
#: Version-matched to the assessment world's Inspect (BL-151 D4, BL-158 WO-1-R).
DEFAULT_ORACLE_PYTHON = "/home/gepetto/.local/share/gepetto-assessment/bl158-inspect-0.3.277/bin/python"
DEFAULT_ORACLE_DISTRO = "Ubuntu-24.04"
#: What a ready oracle runs (BL-168 WO-4-B): fixed pins, independent of this
#: interpreter and of what any probe observes. The venv is uv-managed CPython,
#: never the distro's system Python (F168-09). The image pin is the sandbox
#: profile's (`instruments/sandbox/contract.profile_image`).
EXPECTED_PYTHON_VERSION = "3.12.3"
EXPECTED_INSPECT_AI_VERSION = "0.3.277"
_PROBE_TIMEOUT_SECONDS = 30
#: Prints what the interpreter is; deterministic for one installed environment.
PROBE_PROGRAM = (
    "import importlib.metadata as m, json, sys; "
    "print(json.dumps({'interpreter': sys.executable, "
    "'python_version': '.'.join(map(str, sys.version_info[:3])), "
    "'inspect_ai_version': m.version('inspect_ai')}, sort_keys=True))"
)
#: The readiness probe (WO-4-B): imports `inspect_ai` for real and always answers,
#: so a missing or broken `inspect_ai` is told apart from an unreachable interpreter.
READINESS_PROGRAM = (
    "import json, sys\n"
    "answer = {'python_version': '.'.join(map(str, sys.version_info[:3]))}\n"
    "try:\n"
    "    import importlib.metadata as m, inspect_ai\n"
    "    answer['inspect_ai_version'] = m.version('inspect_ai')\n"
    "except Exception as error:\n"
    "    answer['inspect_ai_error'] = (type(error).__name__ + ': ' + str(error))[:300]\n"
    "print(json.dumps(answer, sort_keys=True))\n"
)
_READINESS_ANSWERS = ({"python_version", "inspect_ai_version"}, {"python_version", "inspect_ai_error"})
_POSIX_PATH = re.compile(r"^/(?:[A-Za-z0-9._+@-]+/)*[A-Za-z0-9._+@-]+$")
_DISTRO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_INSPECT = re.compile(r"^(?P<id>sha256:[0-9a-f]{64}) \[(?P<digests>[^\]]*)\]$")


class OracleConfigError(ValueError):
    """The oracle configuration in the environment is not usable."""


class OracleCheck(StrEnum):
    """The readiness check that failed (`check_oracle_readiness`)."""

    INTERPRETER_UNREACHABLE = "INTERPRETER_UNREACHABLE"
    PYTHON_VERSION_MISMATCH = "PYTHON_VERSION_MISMATCH"
    INSPECT_AI_MISSING = "INSPECT_AI_MISSING"
    INSPECT_AI_VERSION_MISMATCH = "INSPECT_AI_VERSION_MISMATCH"
    SANDBOX_IMAGE_MISSING = "SANDBOX_IMAGE_MISSING"
    #: A check whose fact could not be read: unknown is never ready.
    ORACLE_UNOBSERVED = "ORACLE_UNOBSERVED"


class OracleNotReady(RuntimeError):
    """A run that needs the oracle refused at start: nothing was created."""

    def __init__(self, failures: tuple[tuple[OracleCheck, str], ...]) -> None:
        self.failures = failures
        super().__init__("ORACLE_NOT_READY: " + "; ".join(f"{check.value}: {detail}" for check, detail in failures))

    @property
    def checks(self) -> tuple[OracleCheck, ...]:
        return tuple(check for check, _detail in self.failures)


@dataclass(frozen=True, slots=True)
class OracleRuntime:
    """Where the oracle runs: an interpreter path inside a WSL distribution."""

    python: str
    distro: str

    def __post_init__(self) -> None:
        if not isinstance(self.python, str) or not _POSIX_PATH.fullmatch(self.python):
            raise OracleConfigError(f"{ORACLE_PYTHON_VARIABLE} must be an absolute POSIX path, not {self.python!r}")
        if not isinstance(self.distro, str) or not _DISTRO.fullmatch(self.distro):
            raise OracleConfigError(f"{ORACLE_DISTRO_VARIABLE} must be a WSL distribution name, not {self.distro!r}")

    def command(self, *arguments: str) -> list[str]:
        """The argv that runs the oracle interpreter with `arguments`."""
        if os.name == "nt":
            return ["wsl.exe", "-d", self.distro, "--", self.python, *arguments]
        return [sys.executable, *arguments]

    def tool_command(self, *argv: str) -> list[str]:
        """The argv that runs a tool (e.g. `docker`) beside the oracle interpreter."""
        if os.name == "nt":
            return ["wsl.exe", "-d", self.distro, "--", *argv]
        return list(argv)

    def to_dict(self) -> dict[str, str]:
        return {"python": self.python, "distro": self.distro}


def resolve_oracle_runtime(environ: Mapping[str, str] | None = None) -> OracleRuntime:
    """THE resolver: the configured oracle runtime, or `OracleConfigError`."""
    environ = os.environ if environ is None else environ
    return OracleRuntime(environ.get(ORACLE_PYTHON_VARIABLE) or DEFAULT_ORACLE_PYTHON,
                         environ.get(ORACLE_DISTRO_VARIABLE) or DEFAULT_ORACLE_DISTRO)


def probe_oracle_runtime(runtime: OracleRuntime, *, run: Callable[..., Any] = subprocess.run,
                         image: str | None = None) -> dict[str, Any]:
    """One local probe of the configured interpreter, in a snapshot fact shape.

    `{value: {interpreter, python_version, inspect_ai_version}, source: <command>,
    declared: <configured path>}`, or `{reason}` when the probe fails. A
    failure is the fact's reason, recorded as before; a run that needs the
    oracle has already refused at start (`check_oracle_readiness`). Either shape
    carries `sandbox_image_digest` (`probe_sandbox_image`) for `image`, by
    default the sandbox profile's.
    """
    return _probe_interpreter(runtime, run) | {"sandbox_image_digest": probe_sandbox_image(runtime, image, run=run)}


def _probe_interpreter(runtime: OracleRuntime, run: Callable[..., Any]) -> dict[str, Any]:
    argv = runtime.command("-c", PROBE_PROGRAM)
    source = " ".join(argv[:-1] + ["<probe>"])
    try:
        completed = run(argv, capture_output=True, text=True, encoding="utf-8",
                        timeout=_PROBE_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return {"reason": f"oracle probe failed: {type(error).__name__}: {error}"}
    if completed.returncode:
        return {"reason": f"oracle probe exited {completed.returncode}: {(completed.stderr or '').strip()[-300:]}"}
    try:
        value = json.loads(completed.stdout)
    except ValueError:
        return {"reason": "oracle probe answered without JSON"}
    keys = {"interpreter", "python_version", "inspect_ai_version"}
    if not isinstance(value, dict) or set(value) != keys or not all(isinstance(value[k], str) for k in keys):
        return {"reason": f"oracle probe answered {sorted(value) if isinstance(value, dict) else type(value).__name__}"}
    return {"value": value, "source": source, "declared": runtime.python}


def probe_sandbox_image(runtime: OracleRuntime, image: str | None = None, *,
                        run: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """One `docker image inspect` of the pinned sandbox image in the oracle's daemon.

    `{value: {image_id, repo_digests}, source, declared: <pinned image>}`, or
    `{reason}` (daemon unreachable, image absent, unreadable answer).
    """
    return _inspect_image(runtime, image, run)[1]


def _inspect_image(runtime: OracleRuntime, image: str | None,
                   run: Callable[..., Any]) -> tuple[OracleCheck | None, dict[str, Any]]:
    """The image fact, with the readiness check its reason fails (None when observed):
    a daemon that answered no is SANDBOX_IMAGE_MISSING, no readable answer ORACLE_UNOBSERVED."""
    if image is None:
        from .instruments.sandbox.contract import profile_image
        image = profile_image()
    argv = runtime.tool_command("docker", "image", "inspect", "--format", "{{.Id}} {{.RepoDigests}}", str(image))
    try:
        completed = run(argv, capture_output=True, text=True, encoding="utf-8",
                        timeout=_PROBE_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return OracleCheck.ORACLE_UNOBSERVED, {"reason": f"image inspect failed: {type(error).__name__}: {error}"}
    if completed.returncode:
        return OracleCheck.SANDBOX_IMAGE_MISSING, {
            "reason": f"image inspect exited {completed.returncode}: {(completed.stderr or '').strip()[-300:]}"}
    match = _INSPECT.fullmatch((completed.stdout or "").strip())
    if match is None:
        return OracleCheck.ORACLE_UNOBSERVED, {
            "reason": "image inspect answered " + repr((completed.stdout or "").strip()[:120])}
    return None, {"value": {"image_id": match["id"], "repo_digests": sorted(match["digests"].split())},
                  "source": " ".join(argv), "declared": image}


def check_oracle_readiness(runtime: OracleRuntime, *, run: Callable[..., Any] = subprocess.run,
                           image: str | None = None) -> None:
    """Refuse (`OracleNotReady`, every failed check) unless the oracle is ready (BL-168 WO-4-B).

    Two read-only calls: the readiness probe (`READINESS_PROGRAM`) and one
    `docker image inspect` of the pinned image (`image`, by default the sandbox
    profile's). Each value is held against its fixed pin; an unreadable answer is
    ORACLE_UNOBSERVED, never ready. Nothing is repaired, installed or pulled.
    """
    failures = _interpreter_failures(runtime, run)
    if image is None:
        from .instruments.sandbox.contract import profile_image
        image = profile_image()
    if not image:
        failures.append((OracleCheck.SANDBOX_IMAGE_MISSING, "the sandbox profile names no image"))
    else:
        check, fact = _inspect_image(runtime, image, run)
        if check is not None:
            failures.append((check, fact["reason"]))
        elif image not in fact["value"]["repo_digests"]:
            failures.append((OracleCheck.SANDBOX_IMAGE_MISSING,
                             f"the daemon's image {fact['value']['image_id']} does not carry the pin {image}"))
    if failures:
        raise OracleNotReady(tuple(failures))


def _interpreter_failures(runtime: OracleRuntime, run: Callable[..., Any]) -> list[tuple[OracleCheck, str]]:
    argv = runtime.command("-c", READINESS_PROGRAM)
    try:
        completed = run(argv, capture_output=True, text=True, encoding="utf-8",
                        timeout=_PROBE_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired as error:
        return [(OracleCheck.ORACLE_UNOBSERVED, f"readiness probe timed out: {error}")]
    except (OSError, subprocess.SubprocessError) as error:
        return [(OracleCheck.INTERPRETER_UNREACHABLE, f"{runtime.python}: {type(error).__name__}: {error}")]
    if completed.returncode:
        return [(OracleCheck.INTERPRETER_UNREACHABLE, f"{runtime.python} exited {completed.returncode}: "
                 f"{(completed.stderr or '').strip()[-300:]}")]
    try:
        answer = json.loads(completed.stdout)
    except ValueError:
        answer = None
    # Exactly the Python version and one of the inspect_ai version or its import error.
    if not isinstance(answer, dict) or set(answer) not in _READINESS_ANSWERS or not all(
            isinstance(value, str) for value in answer.values()):
        return [(OracleCheck.ORACLE_UNOBSERVED,
                 "readiness probe answered " + repr((completed.stdout or "").strip()[:120]))]
    version, inspect_version, inspect_error = (
        answer["python_version"], answer.get("inspect_ai_version"), answer.get("inspect_ai_error"))
    failures = []
    if version != EXPECTED_PYTHON_VERSION:
        failures.append((OracleCheck.PYTHON_VERSION_MISMATCH,
                         f"{runtime.python} is Python {version}, expected {EXPECTED_PYTHON_VERSION}"))
    if inspect_error is not None:
        failures.append((OracleCheck.INSPECT_AI_MISSING, f"inspect_ai does not import: {inspect_error}"))
    elif inspect_version != EXPECTED_INSPECT_AI_VERSION:
        failures.append((OracleCheck.INSPECT_AI_VERSION_MISMATCH,
                         f"inspect_ai {inspect_version}, expected {EXPECTED_INSPECT_AI_VERSION}"))
    return failures


def version_mismatch(fact: Mapping[str, Any] | None, world_version: str) -> str | None:
    """Why the oracle's Inspect differs from the assessment world's, or None.

    Only an observed fact can mismatch; an unknown one is not a mismatch here.
    Readiness is not decided here: unknown is never ready (`check_oracle_readiness`).
    """
    value = fact.get("value") if isinstance(fact, Mapping) else None
    if not isinstance(value, Mapping):
        return None
    oracle_version = value.get("inspect_ai_version")
    if oracle_version == world_version:
        return None
    return f"oracle inspect_ai {oracle_version} differs from the assessment world's {world_version}"
