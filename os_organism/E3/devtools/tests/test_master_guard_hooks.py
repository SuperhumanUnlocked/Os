"""The master guard in `.githooks/prepare-commit-msg`, proven on the hook's own bytes.

Each case copies the tracked hook unchanged into a throw-away repository and lets a
real `git commit` run it, so Git chooses the shell exactly as it does for a
developer (Git for Windows runs it through its bundled `sh`). Global and system
Git configuration are switched off for the child so a developer's own hooks or
settings cannot decide a verdict.

Not covered here: what the hook demands of a merge commit after the guard lets it
through -- the canonical interpreter and a VERIFIED run control state. That is
the dev-lanes run-state contract, not the guard.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[4] / ".githooks" / "prepare-commit-msg"
AUDIT_LOG = "gepetto-master-guard.audit.log"
AUDIT_LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\thook=prepare-commit-msg\treason=(.*)$")

pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed"),
    pytest.mark.os_organism_proof("e3_devtools.master_guard_hooks.oracle"),
]


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root
        empty = root.parent / "empty-gitconfig"
        empty.write_text("", encoding="utf-8")
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(("OS_DEVINFRA_", "GIT_"))
        }
        self.env.update(GIT_CONFIG_GLOBAL=str(empty), GIT_CONFIG_NOSYSTEM="1")

    def git(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-c", "user.name=Guard Test", "-c", "user.email=guard@test.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
            cwd=self.root, env={**self.env, **(env or {})},
            capture_output=True, text=True, check=False,
        )

    def ok(self, *args: str) -> str:
        done = self.git(*args)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def head(self) -> str:
        return self.ok("rev-parse", "HEAD")

    def commit(self, message: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return self.git("commit", "--allow-empty", "-m", message, env=env)

    def audit_lines(self) -> list[str]:
        log = self.root / ".git" / AUDIT_LOG
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


@pytest.fixture
def repo(tmp_path) -> Repo:
    root = tmp_path / "repo"
    root.mkdir()
    repo = Repo(root)
    repo.ok("init", "-q", "-b", "master")
    # The first commit lands before the hook exists: the guard would refuse it.
    repo.ok("commit", "-q", "--allow-empty", "-m", "base")
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    installed = hooks / HOOK.name
    installed.write_bytes(HOOK.read_bytes())
    installed.chmod(installed.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    repo.ok("config", "core.hooksPath", str(hooks))
    return repo


def test_a_direct_commit_on_master_is_refused(repo):
    before = repo.head()
    done = repo.commit("direct")
    assert done.returncode != 0
    assert "BLOCK: direct master commit" in done.stderr
    assert repo.head() == before


def test_break_glass_without_a_reason_is_refused(repo):
    before = repo.head()
    done = repo.commit("break-glass", env={"OS_DEVINFRA_MASTER_GUARD": "break-glass"})
    assert done.returncode != 0
    assert "BLOCK: break-glass requires OS_DEVINFRA_MASTER_GUARD_REASON" in done.stderr
    assert repo.head() == before
    assert repo.audit_lines() == []


def test_break_glass_with_a_reason_commits_and_leaves_one_audit_line(repo):
    before = repo.head()
    done = repo.commit("break-glass", env={
        "OS_DEVINFRA_MASTER_GUARD": "break-glass",
        "OS_DEVINFRA_MASTER_GUARD_REASON": "incident\t42\nescalated",
    })
    assert done.returncode == 0, done.stderr
    assert repo.head() != before
    assert "GEPETTO MASTER GUARD BREAK-GLASS ACTIVE" in done.stderr
    lines = repo.audit_lines()
    assert len(lines) == 1, lines
    match = AUDIT_LINE.match(lines[0])
    assert match, lines[0]
    # Tabs and newlines in the reason cannot forge an extra field or line.
    assert match.group(1) == "incident 42 escalated"


def test_a_lane_branch_commit_is_allowed(repo):
    repo.ok("checkout", "-q", "-b", "Lane1_Feature_Guard")
    before = repo.head()
    done = repo.commit("lane work")
    assert done.returncode == 0, done.stderr
    assert repo.head() != before
    assert repo.audit_lines() == []


def test_a_merge_commit_on_master_passes_the_guard(repo):
    repo.ok("checkout", "-q", "-b", "Lane1_Feature_Guard")
    repo.ok("commit", "-q", "--allow-empty", "-m", "lane work")
    repo.ok("checkout", "-q", "master")
    repo.ok("merge", "--no-ff", "--no-commit", "Lane1_Feature_Guard")
    assert (repo.root / ".git" / "MERGE_HEAD").exists()
    done = repo.git("commit", "--no-edit")
    # The guard admits the prepared merge source; the commit then stops at the
    # first run-state precondition, which this repository does not provide.
    assert "BLOCK: direct master commit" not in done.stderr
    assert "BLOCK: canonical repository interpreter missing" in done.stderr
