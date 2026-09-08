# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Read-Only Git Runner"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.DeployGitRead"
# FilePath: "Gepetto/EC/device_agents/deploy/git_read.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Device-agent-local injectable read-only Git command seam for bundle source provenance."
# DocID: "device-agent-deploy-git-read-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Device-agent-local read-only Git access for bundle provenance."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

GitRunner = Callable[[Sequence[str]], str]


# Provenance is metadata: a slow git must not hold a build open, and losing the
# block is survivable (source is additive-optional in the manifest).
GIT_TIMEOUT_SEC = 30.0


class GitError(RuntimeError):
    """A Git invocation failed; bundle provenance may then be omitted."""


def make_git_runner(repo_root: Path) -> GitRunner:
    """Return an injectable runner rooted at ``repo_root`` with no write verbs."""
    root = str(Path(repo_root).resolve())

    def _run(args: Sequence[str]) -> str:
        # Bounded: a git that never returns (a stale index lock, a filesystem
        # that stopped answering) would otherwise hang the build with no sign
        # of which command was waiting.
        try:
            process = subprocess.run(
                ["git", "-C", root, *args],
                capture_output=True,
                text=True,
                check=False,
                timeout=GIT_TIMEOUT_SEC,
            )
        except subprocess.TimeoutExpired as e:
            # Reported as GitError so the caller's existing handler drops the
            # provenance block rather than failing the build.
            raise GitError(
                f"git {' '.join(args)} exceeded {GIT_TIMEOUT_SEC:g}s"
            ) from e
        if process.returncode != 0:
            raise GitError(
                f"git {' '.join(args)} failed (exit {process.returncode}): "
                f"{process.stderr.strip()}"
            )
        return process.stdout

    return _run
