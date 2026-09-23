# ---
# Header_Standard: "V1.4"
# Title: "Dependency Surface Scan"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.DevTools.DepSurface"
# FilePath: "Gepetto/E3/devtools/dep_surface.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Reports whether a git ref range touches a tracked dependency contract of any of the three dependency worlds. Read-only; git access goes through an injectable runner."
# DocID: "devtools-dep-surface-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Dependency-contract surface scan for the PARALLEL-mode guard preflight.

A NORMAL BL may not modify a dependency contract; doing so silently is what
this detects. Touching ``uv.lock`` is NOT the criterion — a ``pyproject.toml``
or ``.python-version`` change regenerates the lock indirectly, so each of the
nine tracked files is a verdict on its own.
"""
from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

CLEAN = "CLEAN"
UNDECLARED = "UNDECLARED_DEPENDENCY_MAINTENANCE"

# Repo-relative, forward-slash (git's own output form). One triple per
# dependency world; all three worlds are equally load-bearing.
ROOT_WORLD: tuple[str, ...] = (
    "pyproject.toml",
    "uv.lock",
    ".python-version",
)
DEVICE_AGENT_WORLD: tuple[str, ...] = (
    "Gepetto/EC/device_agents/pyproject.toml",
    "Gepetto/EC/device_agents/uv.lock",
    "Gepetto/EC/device_agents/.python-version",
)
# BL-147 AP-1b. The Assessment Center's own world. Under the same `Maintenance`
# guard as the other two from the day it exists (PL ruling, WO-1b-B).
ASSESSMENT_WORLD: tuple[str, ...] = (
    "Gepetto/E3/assessment/pyproject.toml",
    "Gepetto/E3/assessment/uv.lock",
    "Gepetto/E3/assessment/.python-version",
)
DEPENDENCY_CONTRACT_FILES: frozenset[str] = frozenset(
    ROOT_WORLD + DEVICE_AGENT_WORLD + ASSESSMENT_WORLD
)

DEFAULT_BASE_REF = "master"

# A runner takes git arguments (without the leading "git") and returns stdout.
GitRunner = Callable[[Sequence[str]], str]


class GitError(RuntimeError):
    """A git invocation failed; the caller decides whether that is fatal."""


@dataclass(frozen=True)
class DepSurfaceResult:
    verdict: str
    files: tuple[str, ...] = field(default=())
    ref_range: str = ""

    @property
    def is_clean(self) -> bool:
        return self.verdict == CLEAN

    def render(self) -> str:
        head = f"{self.verdict} ({self.ref_range})" if self.ref_range else self.verdict
        if not self.files:
            return f"{head}\n  no dependency-contract file touched"
        listed = "\n".join(f"  - {f}" for f in self.files)
        return f"{head}\n{listed}"


def make_git_runner(repo_root: Path) -> GitRunner:
    """Read-only git runner rooted at ``repo_root``.

    ``-C`` rather than cwd juggling, and no command here writes: the caller
    cannot accidentally mutate a repository through this seam.
    """
    root = str(Path(repo_root).resolve())

    def _run(args: Sequence[str]) -> str:
        proc = subprocess.run(
            ["git", "-C", root, *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise GitError(
                f"git {' '.join(args)} failed (exit {proc.returncode}): "
                f"{proc.stderr.strip()}"
            )
        return proc.stdout

    return _run


def merge_base(runner: GitRunner, base_ref: str = DEFAULT_BASE_REF, head: str = "HEAD") -> str:
    """Merge base of ``base_ref`` and ``head`` — the branch's true fork point."""
    return runner(["merge-base", base_ref, head]).strip()


def default_ref_range(runner: GitRunner, base_ref: str = DEFAULT_BASE_REF) -> str:
    """``<merge-base>..HEAD`` — everything this branch added, nothing master did."""
    return f"{merge_base(runner, base_ref)}..HEAD"


def changed_files(runner: GitRunner, ref_range: str) -> tuple[str, ...]:
    """Repo-relative paths changed in ``ref_range`` (rename-aware via --name-only)."""
    out = runner(["diff", "--name-only", ref_range])
    return tuple(line.strip() for line in out.splitlines() if line.strip())


def classify(paths: Sequence[str]) -> tuple[str, tuple[str, ...]]:
    """Verdict + the dependency-contract subset of ``paths`` (input order kept)."""
    hits = tuple(p for p in paths if p in DEPENDENCY_CONTRACT_FILES)
    return (UNDECLARED if hits else CLEAN), hits


def scan(
    runner: GitRunner,
    ref_range: str | None = None,
    base_ref: str = DEFAULT_BASE_REF,
) -> DepSurfaceResult:
    """Scan ``ref_range`` (default: merge-base with ``base_ref`` → HEAD)."""
    resolved = ref_range or default_ref_range(runner, base_ref)
    verdict, hits = classify(changed_files(runner, resolved))
    return DepSurfaceResult(verdict=verdict, files=hits, ref_range=resolved)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.E3.devtools.dep_surface",
        description="Report whether a ref range touches a tracked dependency contract.",
    )
    parser.add_argument("--repo-root", default=".", help="Repository to inspect (default: cwd).")
    parser.add_argument("--base-ref", default=DEFAULT_BASE_REF, help="Fork-point ref.")
    parser.add_argument("--ref-range", default=None, help="Explicit range; overrides --base-ref.")
    args = parser.parse_args(argv)

    try:
        result = scan(make_git_runner(Path(args.repo_root)), args.ref_range, args.base_ref)
    except GitError as e:
        print(f"GIT_ERROR: {e}")
        return 2
    print(result.render())
    return 0 if result.is_clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
