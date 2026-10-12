"""The agent-CLI fence (PL 2026-10-08).

An isolated temp workdir holds only the rubric and a copy of the evidence
(plus, for Codex, the output-schema file its flag reads). The CLI runs with
that directory as cwd, never the repository; the directory is removed after
the call. Its environment is the caller's minus `fenced_env`'s exclusions: no
Claude Code session marker of a calling agent (a judge must not attach to the
session that runs it) and no API-key variable (an agent CLI judges through its
own login; a key would silently switch it to API billing). stdout and stderr
are captured separately and only stdout is ever parsed; exit code and timeout
are facts of their own. Tool, MCP and write
restrictions are each provider's verified flags (`agent_cli`).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Mapping, Sequence

from .outcome import JudgeError, JudgeEvidence
from .rubric import Rubric

#: The repository root: a workdir inside it is refused.
REPOSITORY_ROOT = Path(__file__).resolve().parents[5]
RUBRIC_FILE = "rubric.md"
EVIDENCE_DIR = "evidence"


@dataclass(frozen=True, slots=True)
class CliRun:
    """One fenced process run. `returncode` is None when it never completed."""

    returncode: int | None
    stdout: bytes = field(default=b"", repr=False)
    stderr: bytes = field(default=b"", repr=False)
    timed_out: bool = False
    missing: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.missing


@contextmanager
def fenced_workdir(rubric: Rubric, evidence: Sequence[JudgeEvidence],
                   extra: Mapping[str, bytes] | None = None) -> Iterator[Path]:
    workdir = Path(tempfile.mkdtemp(prefix="gepetto-judge-")).resolve()
    try:
        if workdir.is_relative_to(REPOSITORY_ROOT):
            raise JudgeError("judge workdir must lie outside the repository")
        (workdir / RUBRIC_FILE).write_bytes(rubric.body.encode("utf-8"))
        (workdir / EVIDENCE_DIR).mkdir()
        for index, item in enumerate(evidence):
            (workdir / EVIDENCE_DIR / f"{index:03d}.txt").write_bytes(
                f"ref: {item.ref}\n\n{item.text}".encode("utf-8"))
        for name, content in (extra or {}).items():
            (workdir / name).write_bytes(content)
        yield workdir
    finally:
        shutil.rmtree(workdir)


#: Removed from the judge's environment (WO-1-E2). `CLAUDE_CONFIG_DIR` and `CODEX_HOME`
#: stay: they locate the login the judge uses.
EXCLUDED_ENV = frozenset({
    "CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT",
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
})
EXCLUDED_ENV_PREFIXES = ("CLAUDE_CODE_",)


def fenced_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    source = os.environ if environ is None else environ
    return {name: value for name, value in source.items()
            if name.upper() not in EXCLUDED_ENV and not name.upper().startswith(EXCLUDED_ENV_PREFIXES)}


def run_fenced(argv: Sequence[str], *, cwd: Path, stdin: bytes, timeout: float,
               run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> CliRun:
    try:
        done = run(list(argv), cwd=str(cwd), input=stdin, capture_output=True,
                   timeout=timeout, check=False, env=fenced_env())
    except subprocess.TimeoutExpired as expired:
        return CliRun(None, expired.stdout or b"", expired.stderr or b"", timed_out=True)
    except OSError:
        return CliRun(None, missing=True)
    return CliRun(done.returncode, done.stdout or b"", done.stderr or b"")
