"""Token resolution and typed ``version_check`` execution.

Every probe runs as an argv list with ``shell=False``. That is not stylistic:
the manifest is data, and if data could become a shell string then editing a
YAML comment would be a code-execution path. The three strategies differ only
in where the text comes from — a process, a file, or a manager — never in how
it is invoked.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROBE_TIMEOUT_SEC = 60


# A probe fails in exactly two ways, and the difference is worth keeping: the
# version source could not be read at all, or it was read and its answer could
# not be interpreted. These map onto the report's observation_status values, so
# an installed-side failure is typed the same way an upstream-side failure is.
PROBE_SOURCE_UNAVAILABLE = "source-unavailable"
PROBE_PARSE_FAILED = "parse-failed"


@dataclass(frozen=True)
class ProbeResult:
    value: str | None
    raw: str
    ok: bool
    error: str | None = None
    failure_kind: str | None = None


def resolve_tokens(value: str | None, roots: dict[str, str]) -> str | None:
    """Expand ``%TOKEN%`` placeholders against the supplied roots.

    An unknown token is left untouched rather than blanked, so a resolution
    failure shows up as a visibly unexpanded path instead of a plausible-looking
    wrong one.
    """
    if not value:
        return value
    out = value
    for token, root in roots.items():
        out = out.replace(token, root)
    return out


TOOLS_ROOT_TOKEN = "%GEPETTO_TOOLS_ROOT%"
INSTANCE_ROOT_TOKEN = "%GEPETTO_INSTANCE_ROOT%"


def default_roots(
    repo_root: Path,
    pm_root: str | None = None,
    *,
    tools_root: Path | None = None,
    instance_root: Path | None = None,
) -> dict[str, str]:
    """Token → root for one run.

    The tools and instance roots have no default and no environment fallback
    (BL-168 AP-3): both name machine-local locations outside every repository
    and release, so only the caller can say where they are. Unset, the token is
    simply absent and stays visibly unexpanded in every path that uses it.
    """
    roots = {
        "%GEPETTO_OS_ROOT%": str(repo_root),
        "%PM_ROOT%": pm_root or os.environ.get("GEPETTO_PM_HOME", ""),
        "%USERPROFILE%": os.environ.get("USERPROFILE", str(Path.home())),
        "%PROGRAMFILES%": os.environ.get("ProgramFiles", r"C:\Program Files"),
        "%SYSTEMROOT%": os.environ.get("SystemRoot", r"C:\Windows"),
    }
    if tools_root is not None:
        roots[TOOLS_ROOT_TOKEN] = str(tools_root)
    if instance_root is not None:
        roots[INSTANCE_ROOT_TOKEN] = str(instance_root)
    return roots


def run_argv(argv: list[str], timeout: int = PROBE_TIMEOUT_SEC) -> tuple[bool, str, int]:
    """Run an argv vector, capturing merged output and the exit code.

    Returns ``(spawned, text, returncode)``. ``spawned`` is False only when the
    process could not be started at all; a non-zero exit is a *result*, not a
    failure, because several callers read meaning from it — ``uv export
    --locked`` exits non-zero precisely to say "this lock is not current".

    stdout and stderr are merged. That is deliberate for the probes, whose
    subjects write their version to either stream, and it is why
    :func:`.worlds.extract_tree_json` has to find a JSON document inside prose
    rather than assume it owns the whole buffer.
    """
    # Resolve argv[0] through PATH/PATHEXT before spawning. On Windows a
    # manager frequently ships as a .cmd shim — npm is the case that caught
    # this — and CreateProcess will not find a bare name that has no .exe.
    # shutil.which applies PATHEXT the way the shell would, without a shell.
    resolved = shutil.which(argv[0])
    if resolved:
        argv = [resolved, *argv[1:]]

    try:
        proc = subprocess.run(  # noqa: S603 - argv list, shell=False, no interpolation
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return False, f"binary not found: {argv[0]}", -1
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s: {argv[0]}", -1
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}", -1
    return True, (proc.stdout or "") + (proc.stderr or ""), proc.returncode


def probe(row: dict[str, Any], roots: dict[str, str]) -> ProbeResult:
    """Execute one row's ``version_check`` and apply its regex."""
    check = row["version_check"]
    strategy = check["strategy"]
    pattern = check["regex"]

    if strategy == "file_read":
        path = Path(resolve_tokens(check["path"], roots) or "")
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            return ProbeResult(
                None, "", ok=False, error=f"{type(exc).__name__}: {exc}", failure_kind=PROBE_SOURCE_UNAVAILABLE
            )
    elif strategy in ("cli_regex", "manager_query"):
        binary = resolve_tokens(check["bin"], roots) or check["bin"]
        argv = [binary, *check.get("args", [])]
        ran, raw, _rc = run_argv(argv)
        if not ran:
            return ProbeResult(None, "", ok=False, error=raw, failure_kind=PROBE_SOURCE_UNAVAILABLE)
    else:  # pragma: no cover - check 8 makes this unreachable
        return ProbeResult(
            None, "", ok=False, error=f"unknown strategy {strategy!r}", failure_kind=PROBE_SOURCE_UNAVAILABLE
        )

    match = re.search(pattern, raw.strip(), flags=re.MULTILINE)
    if not match:
        head = raw.strip().splitlines()[:1]
        return ProbeResult(
            None,
            raw.strip(),
            ok=False,
            error=f"regex {pattern!r} did not match output starting {head!r}",
            failure_kind=PROBE_PARSE_FAILED,
        )
    return ProbeResult(match.group(1), raw.strip(), ok=True)
