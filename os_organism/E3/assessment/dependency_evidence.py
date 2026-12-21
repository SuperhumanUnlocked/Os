"""The QUALIFICATION oracle's installed packages, as owner evidence (BL-207 AP-1b, F207-07).

E³ owns the oracle (`oracle_runtime`); Epoptis owns the inventory that
attributes it. This module is the handoff between them: run from the Product
root under the Assessment interpreter,

    <assessment python> -B -m os_organism.E3.assessment.dependency_evidence --profile ID

it prints one JSON v1 object in the inventory's owner fields — ``owner``,
``binding``, ``observed_at``, ``items``, ``failures`` — plus the guest's
``environment``. Nothing here decides readiness: `check_oracle_readiness`
remains the one run-start gate, and the pins below are its own constants.

What it does, in order, and nothing else:

1. Resolves the oracle with `resolve_oracle_runtime` — the configured
   interpreter and distribution, environment overrides included — and the
   applicable profile (`PROFILES`). A profile that does not use the oracle
   needs no guest observation at all: it is answered without any command.
2. Asks `wsl.exe --list --running --quiet` which guests run. A stopped guest
   is reported as unobserved and **no guest command is issued**: a capture
   never starts a guest unless ``--start-guest`` states that a start is
   expressly authorized for this capture.
3. Runs `CAPTURE_PROGRAM` under the exact configured interpreter. It reads
   distribution metadata only (`importlib.metadata`: name, version,
   ``Requires-Dist``) and the interpreter's marker environment; it imports no
   examined package and assumes no uv lock. Nothing is installed, provisioned,
   pulled or shut down.

Exit 0 when the answer was produced (its ``failures`` may still be non-empty:
an unreachable guest is a result to report, not a crash); 2 on a usage or
configuration error, with nothing printed to stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from typing import Any, Callable

from .oracle_runtime import (
    DEFAULT_ORACLE_DISTRO,
    DEFAULT_ORACLE_PYTHON,
    EXPECTED_INSPECT_AI_VERSION,
    EXPECTED_PYTHON_VERSION,
    ORACLE_DISTRO_VARIABLE,
    ORACLE_PYTHON_VARIABLE,
    OracleConfigError,
    OracleRuntime,
    resolve_oracle_runtime,
)

OWNER = "assessment-oracle"
SCHEMA_VERSION = 1
#: The applicable profile, by whether its run selection executes an
#: oracle-judged task (`method_v2_runner.needs_oracle`). An unselected oracle
#: is inapplicable, stated, and observed by no command.
PROFILE_ORACLE_REQUIRED = "oracle-required"
PROFILE_ORACLE_NOT_REQUIRED = "oracle-not-required"
PROFILES = (PROFILE_ORACLE_REQUIRED, PROFILE_ORACLE_NOT_REQUIRED)
#: Generous against the readiness probe's 30 s: the program walks every
#: distribution's metadata of the guest environment.
CAPTURE_TIMEOUT_SECONDS = 120
LIST_TIMEOUT_SECONDS = 30
#: Distribution metadata and the marker environment, stdlib only. The marker
#: keys are PEP 508's, computed as `packaging.markers.default_environment`
#: computes them, so a `Requires-Dist` marker can later be evaluated against
#: the guest, never against Windows.
CAPTURE_PROGRAM = (
    "import importlib.metadata as m, json, os, platform, sys\n"
    "def fmt(info):\n"
    "    v = '{0.major}.{0.minor}.{0.micro}'.format(info)\n"
    "    return v if info.releaselevel == 'final' else v + info.releaselevel[0] + str(info.serial)\n"
    "env = {'implementation_name': sys.implementation.name,\n"
    "       'implementation_version': fmt(sys.implementation.version),\n"
    "       'os_name': os.name, 'platform_machine': platform.machine(),\n"
    "       'platform_release': platform.release(), 'platform_system': platform.system(),\n"
    "       'platform_version': platform.version(),\n"
    "       'python_full_version': platform.python_version(),\n"
    "       'platform_python_implementation': platform.python_implementation(),\n"
    "       'python_version': '.'.join(platform.python_version_tuple()[:2]),\n"
    "       'sys_platform': sys.platform}\n"
    "items = []\n"
    "for d in m.distributions():\n"
    "    meta = d.metadata\n"
    "    items.append({'name': meta['Name'], 'version': meta['Version'],\n"
    "                  'requires_dist': list(meta.get_all('Requires-Dist') or [])})\n"
    "print(json.dumps({'interpreter': sys.executable, 'prefix': sys.prefix,\n"
    "                  'base_prefix': sys.base_prefix,\n"
    "                  'python_version': '.'.join(map(str, sys.version_info[:3])),\n"
    "                  'marker_environment': env,\n"
    "                  'distributions': sorted(items, key=lambda i: (str(i['name']).lower(), str(i['version'])))},\n"
    "                 sort_keys=True))\n"
)
_ANSWER_KEYS = {"interpreter", "prefix", "base_prefix", "python_version", "marker_environment", "distributions"}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _decode(raw: bytes) -> str:
    """`wsl.exe`'s own messages are UTF-16LE unless WSL_UTF8 is set."""
    if raw[:2] == b"\xff\xfe" or (len(raw) > 1 and raw[1:2] == b"\x00"):
        return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
    return raw.decode("utf-8", errors="replace")


def running_guests(run: Callable[..., Any] = subprocess.run) -> tuple[list[str] | None, str | None]:
    """The running WSL distributions, or why they could not be listed."""
    try:
        completed = run(["wsl.exe", "--list", "--running", "--quiet"], capture_output=True,
                        timeout=LIST_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return None, f"wsl.exe --list --running failed: {type(error).__name__}: {error}"
    text = _decode(completed.stdout or b"")
    names = [line.strip().strip("\x00") for line in text.splitlines() if line.strip().strip("\x00")]
    if completed.returncode:
        # Some WSL builds answer "no running distribution" with a nonzero exit
        # and an English message instead of an empty list: a stated result.
        # Any other nonzero answer (another locale included) stays a failure,
        # which issues no guest command either.
        if not names or "no running" in text.lower():
            return [], None
        return None, f"wsl.exe --list --running exited {completed.returncode}: {_decode(completed.stderr or b'')[:200]}"
    return names, None


def _profile_binding(runtime: OracleRuntime, profile: str, environ: dict[str, str] | os._Environ[str]) -> dict[str, Any]:
    return {
        "profile": profile,
        "runtime": runtime.to_dict(),
        "sources": {
            "python": "override " + ORACLE_PYTHON_VARIABLE if environ.get(ORACLE_PYTHON_VARIABLE)
            else f"default ({DEFAULT_ORACLE_PYTHON})",
            "distro": "override " + ORACLE_DISTRO_VARIABLE if environ.get(ORACLE_DISTRO_VARIABLE)
            else f"default ({DEFAULT_ORACLE_DISTRO})",
        },
        "expected": {"python_version": EXPECTED_PYTHON_VERSION, "inspect_ai_version": EXPECTED_INSPECT_AI_VERSION,
                     "source": "E3/assessment/oracle_runtime.py EXPECTED_PYTHON_VERSION, EXPECTED_INSPECT_AI_VERSION"},
    }


def _read_answer(stdout: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        answer = json.loads(stdout)
    except ValueError:
        return None, "the capture program answered without JSON: " + repr(stdout.strip()[:120])
    if not isinstance(answer, dict) or set(answer) != _ANSWER_KEYS:
        return None, f"the capture program answered keys {sorted(answer) if isinstance(answer, dict) else answer!r}"
    distributions = answer["distributions"]
    if not isinstance(distributions, list) or not all(
            isinstance(d, dict) and set(d) == {"name", "version", "requires_dist"}
            and isinstance(d["name"], str) and isinstance(d["version"], str)
            and isinstance(d["requires_dist"], list) for d in distributions):
        return None, "the capture program answered a malformed distribution list"
    return answer, None


def capture(profile: str, *, environ: Any = None, run: Callable[..., Any] = subprocess.run,
            start_guest: bool = False) -> dict[str, Any]:
    """The owner answer for `profile`. Raises `OracleConfigError` on a bad configuration."""
    if profile not in PROFILES:
        raise OracleConfigError(f"--profile must be one of {list(PROFILES)}, not {profile!r}")
    environ = os.environ if environ is None else environ
    runtime = resolve_oracle_runtime(environ)
    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "owner": OWNER,
        "binding": _profile_binding(runtime, profile, environ),
        "observed_at": _now(), "applicability": "applicable", "environment": None,
        "guest": {"running_at_preflight": None, "start_authorized": start_guest, "command_issued": False},
        "items": [], "failures": [],
    }
    if profile == PROFILE_ORACLE_NOT_REQUIRED:
        result["applicability"] = "inapplicable: the profile executes no oracle-judged task"
        return result
    if os.name != "nt":
        result["failures"].append("the oracle runs in WSL only on Windows; this host has no guest to observe")
        return result
    guests, problem = running_guests(run)
    if guests is None:
        result["failures"].append(str(problem))
        return result
    running = any(name.casefold() == runtime.distro.casefold() for name in guests)
    result["guest"]["running_at_preflight"] = running
    if not running and not start_guest:
        result["failures"].append(
            f"guest {runtime.distro} is not running; no guest command was issued (a start needs express authorization)")
        return result
    result["guest"]["command_issued"] = True
    argv = runtime.command("-I", "-B", "-c", CAPTURE_PROGRAM)
    try:
        completed = run(argv, capture_output=True, text=True, encoding="utf-8",
                        timeout=CAPTURE_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        result["failures"].append(f"interpreter unreachable: {runtime.python}: {type(error).__name__}: {error}")
        return result
    if completed.returncode:
        result["failures"].append(f"interpreter unreachable: {runtime.python} exited {completed.returncode}: "
                                  f"{(completed.stderr or '').strip()[-300:]}")
        return result
    answer, problem = _read_answer(completed.stdout or "")
    if answer is None:
        result["failures"].append(str(problem))
        return result
    distributions = answer.pop("distributions")
    result["environment"] = answer
    if answer["interpreter"] != runtime.python:
        result["failures"].append(
            f"wrong interpreter: the guest ran {answer['interpreter']}, the configured oracle is {runtime.python}")
        return result
    result["items"] = distributions
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m os_organism.E3.assessment.dependency_evidence",
                                     description=__doc__.split("\n\n")[0])
    parser.add_argument("--profile", required=True, choices=PROFILES)
    parser.add_argument("--start-guest", action="store_true",
                        help="A guest start is expressly authorized for this capture; without it a stopped guest "
                             "is reported and receives no command.")
    args = parser.parse_args(argv)
    try:
        answer = capture(args.profile, start_guest=args.start_guest)
    except OracleConfigError as error:
        print(f"usage: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(json.dumps(answer, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
