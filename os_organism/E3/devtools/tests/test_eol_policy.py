"""EOL-drift guard (BL-147 AP-4 WO-4-D, PL R6; finding F161-w).

`.gitattributes` declares `eol=lf` for Python, Markdown and JSON and `eol=crlf`
for PowerShell and cmd. Git normalizes on commit, so a generator that writes
CRLF into an `eol=lf` file is invisible to `git diff` until the next checkout
rewrites it -- the drift F161-w found. This reads git's own view
(`git ls-files --eol`) of the worktree against the attribute, including files
not yet committed, which is where a freshly generated file lives.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.os_organism_proof("e3_devtools.repository_hygiene.oracle")

REPO_ROOT = Path(__file__).resolve().parents[4]


def eol_rows(*extra: str) -> list[tuple[str, str, str]]:
    """(worktree eol, attribute text, path) from `git ls-files --eol`."""
    listed = subprocess.run(
        ("git", "-C", str(REPO_ROOT), "ls-files", "--eol", "-z", *extra),
        capture_output=True, check=True,
    ).stdout.decode("utf-8").split("\0")
    rows = []
    for line in listed:
        if not line:
            continue
        info, _, path = line.partition("\t")
        fields = info.split()
        worktree = next((f for f in fields if f.startswith("w/")), "w/")
        attribute = info[info.index("attr/"):].strip() if "attr/" in info else ""
        rows.append((worktree, attribute, path))
    return rows


def violations(rows) -> list[str]:
    """Rows whose declared `eol=` the worktree does not have."""
    bad = []
    for worktree, attribute, path in rows:
        declared = next(
            (part.removeprefix("eol=") for part in attribute.split() if part.startswith("eol=")),
            None,
        )
        if declared is None or worktree in ("w/none", "w/", "w/-text"):
            continue
        if worktree != f"w/{declared}":
            bad.append(f"{path}: attribute eol={declared}, worktree {worktree}")
    return bad


def test_tracked_files_have_their_declared_line_endings():
    rows = eol_rows()
    assert len(rows) > 500, "git listed too few files; the guard would be vacuous"
    assert violations(rows) == []


@pytest.mark.tier_b
def test_untracked_files_have_their_declared_line_endings():
    """A generated file lands untracked first; it is held to the same rule."""
    assert violations(eol_rows("--others", "--exclude-standard")) == []


@pytest.mark.tier_b
@pytest.mark.parametrize("worktree,attribute", (
    ("w/crlf", "attr/text eol=lf"),
))
def test_the_guard_refuses_a_drifted_row(worktree, attribute):
    """Red proof, kept: each drift shape is a violation."""
    assert violations([(worktree, attribute, "x/generated.json")])


@pytest.mark.tier_b
def test_the_guard_leaves_undeclared_and_empty_files_alone():
    assert violations([
        ("w/crlf", "attr/text=auto", "a.txt"),
        ("w/none", "attr/text eol=lf", "empty.py"),
        ("w/-text", "attr/-text", "blob.png"),
    ]) == []
