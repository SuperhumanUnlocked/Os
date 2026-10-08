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
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping

ORACLE_PYTHON_VARIABLE = "GEPETTO_ASSESSMENT_ORACLE_PYTHON"
ORACLE_DISTRO_VARIABLE = "GEPETTO_ASSESSMENT_ORACLE_DISTRO"
#: Version-matched to the assessment world's Inspect (BL-151 D4, BL-158 WO-1-R).
DEFAULT_ORACLE_PYTHON = "/home/gepetto/.local/share/gepetto-assessment/bl158-inspect-0.3.277/bin/python"
DEFAULT_ORACLE_DISTRO = "Ubuntu-24.04"
_PROBE_TIMEOUT_SECONDS = 30
#: Prints what the interpreter is; deterministic for one installed environment.
PROBE_PROGRAM = (
    "import importlib.metadata as m, json, sys; "
    "print(json.dumps({'interpreter': sys.executable, "
    "'python_version': '.'.join(map(str, sys.version_info[:3])), "
    "'inspect_ai_version': m.version('inspect_ai')}, sort_keys=True))"
)
_POSIX_PATH = re.compile(r"^/(?:[A-Za-z0-9._+@-]+/)*[A-Za-z0-9._+@-]+$")
_DISTRO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_INSPECT = re.compile(r"^(?P<id>sha256:[0-9a-f]{64}) \[(?P<digests>[^\]]*)\]$")


class OracleConfigError(ValueError):
    """The oracle configuration in the environment is not usable."""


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
    failure never aborts the run: it is the fact's reason. Either shape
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
    if image is None:
        from .instruments.sandbox.contract import profile_image
        image = profile_image()
    argv = runtime.tool_command("docker", "image", "inspect", "--format", "{{.Id}} {{.RepoDigests}}", str(image))
    try:
        completed = run(argv, capture_output=True, text=True, encoding="utf-8",
                        timeout=_PROBE_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return {"reason": f"image inspect failed: {type(error).__name__}: {error}"}
    if completed.returncode:
        return {"reason": f"image inspect exited {completed.returncode}: {(completed.stderr or '').strip()[-300:]}"}
    match = _INSPECT.fullmatch((completed.stdout or "").strip())
    if match is None:
        return {"reason": "image inspect answered " + repr((completed.stdout or "").strip()[:120])}
    return {"value": {"image_id": match["id"], "repo_digests": sorted(match["digests"].split())},
            "source": " ".join(argv), "declared": image}


def version_mismatch(fact: Mapping[str, Any] | None, world_version: str) -> str | None:
    """Why the oracle's Inspect differs from the assessment world's, or None.

    Only an observed fact can mismatch; an unknown one is not a mismatch.
    """
    value = fact.get("value") if isinstance(fact, Mapping) else None
    if not isinstance(value, Mapping):
        return None
    oracle_version = value.get("inspect_ai_version")
    if oracle_version == world_version:
        return None
    return f"oracle inspect_ai {oracle_version} differs from the assessment world's {world_version}"
