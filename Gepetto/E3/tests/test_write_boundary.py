# ---
# Header_Standard: "V1.4"
# Title: "tmp_path Write Boundary"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Tests.WriteBoundary"
# FilePath: "Gepetto/E3/tests/test_write_boundary.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Drift alarm for the invariant no other test asserts: a test session must not write outside its basetemp. Hashes every file under the live data directories, runs the whole development-gate scope in a subprocess, and refuses any difference."
# DocID: "bl138-e3-write-boundary-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""A test must not write outside its `tmp_path`.

That invariant was asserted nowhere, and BL-133 AP-X-3 found what the silence
cost: five M2 modules patched `service._get_result_store` from a *fixture*, so
only the cases that requested that fixture were covered and every sibling case
in the same module wrote the operator's live `access.db`. Measured before the
BL-138 AP-4 repair: one `pytest Gepetto/M2` run rewrote `execution_results`
(8 rows -> 4).

Marker-based guards are structurally blind to this. `live` and `process` mark
tests that *intend* to touch the host; the damage here came from tests that
intended nothing of the sort and reached live state by path resolution. No
marker can catch an accident it was never applied to.

So this measures state, not intent: hash every file under the live data
directories, run the development-gate scope in a subprocess with its own
basetemp, hash again, and refuse any difference. It cannot tell you which test
wrote — it tells you the session did, which is the thing that must never be
true and the thing nothing else says.

**Sentinels are discovered, not enumerated.** Any `Gepetto/**/data/` directory
counts, so a database added under a new capability is covered the day it lands
rather than the day someone remembers this file. The three that exist today —
`EC/file_service/data/`, `EC/registry/data/`, `MK/governance/data/` — are
asserted present so the proof cannot go vacuous.

**`process`-marked deliberately.** It spawns a full pytest matrix and costs
about as long as the run it observes, which is exactly what the marker means. It
therefore stays out of the development Full-pytest batch and runs where the
`process` matrix runs — the sweep, and T3. `pytest:Gepetto/E3/tests` already
declares `deselected_markers=('process',)`, so this file needs no catalog edit
to be both owned and correctly bound.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]

# The scope a development GLOBAL plan's Full-pytest batch executes, with the
# markers that batch drops. Running the same shape is what makes this a
# statement about the real gate rather than about an arbitrary subset.
GATE_SCOPE = ("Gepetto",)
GATE_DESELECT = ("-m", "not live and not process")

# Non-vacuity: the data directories that must exist for this proof to mean
# anything. Discovery finds these plus any that appear later.
KNOWN_DATA_DIRS = (
    "Gepetto/EC/file_service/data",
    "Gepetto/EC/registry/data",
    "Gepetto/MK/governance/data",
)

pytestmark = pytest.mark.process


def data_directories() -> tuple[Path, ...]:
    """Every live-state directory in the tree, discovered."""
    return tuple(sorted(
        path for path in REPO_ROOT.glob("Gepetto/**/data")
        if path.is_dir() and ".venv" not in path.parts
    ))


def snapshot() -> dict[str, str]:
    """Repo-relative path -> content hash, for every file under every data dir.

    The path set is part of the snapshot, so a file *created* or *removed* by a
    test is caught as surely as one rewritten.
    """
    out: dict[str, str] = {}
    for directory in data_directories():
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(REPO_ROOT).as_posix()
            try:
                out[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as error:                    # locked by another process
                out[relative] = f"unreadable:{error.errno}"
    return out


def difference(before: dict[str, str], after: dict[str, str]) -> list[str]:
    created = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    rewritten = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    return (
        [f"created:   {p}" for p in created]
        + [f"removed:   {p}" for p in removed]
        + [f"rewritten: {p}" for p in rewritten]
    )


def run_gate_scope(basetemp: Path, extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    """The development-gate scope, in a child that owns its own basetemp."""
    environment = dict(os.environ)
    # The child must never inherit this process's basetemp or worker id, or it
    # writes into the directory the outer session is using.
    environment.pop("PYTEST_ADDOPTS", None)
    for key in list(environment):
        if key.startswith("PYTEST_XDIST_"):
            environment.pop(key, None)
    environment["PYTHONPATH"] = str(REPO_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "pytest", *GATE_SCOPE, *GATE_DESELECT,
         "-q", "--no-header", "-p", "no:cacheprovider",
         f"--basetemp={basetemp}", "-n", "auto", *extra],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env=environment,
    )


class TestSentinelCoverage:
    def test_the_known_live_data_directories_are_discovered(self):
        found = {p.relative_to(REPO_ROOT).as_posix() for p in data_directories()}
        missing = sorted(set(KNOWN_DATA_DIRS) - found)
        assert missing == [], (
            f"live data directories not discovered, so nothing guards them: {missing}"
        )

    def test_the_snapshot_is_not_empty(self):
        taken = snapshot()
        assert len(taken) > 5, (
            f"only {len(taken)} file(s) under the data directories; the boundary "
            "proof would be vacuous"
        )

    def test_the_snapshot_notices_a_rewrite(self, tmp_path):
        """Non-vacuity for the comparison itself, on a scratch pair."""
        before = {"a": "1", "b": "2"}
        assert difference(before, {"a": "1", "b": "2"}) == []
        assert difference(before, {"a": "1", "b": "9"}) == ["rewritten: b"]
        assert difference(before, {"a": "1"}) == ["removed:   b"]
        assert difference(before, {"a": "1", "b": "2", "c": "3"}) == ["created:   c"]


class TestWriteBoundary:
    def test_the_gate_scope_writes_nothing_outside_its_basetemp(self, tmp_path):
        """The alarm. A difference here means some test wrote live state."""
        before = snapshot()
        completed = run_gate_scope(tmp_path / "child-basetemp")
        after = snapshot()
        drift = difference(before, after)
        assert drift == [], (
            "the development-gate scope wrote outside its basetemp:\n"
            + "\n".join(f"  {line}" for line in drift)
            + "\n\nA test resolved a live path instead of its tmp_path. Patch the "
              "resolution at the smallest shared point (a package conftest), not "
              "per-test.\n"
            + f"child exit: {completed.returncode}\n"
            + completed.stdout[-1500:]
        )
        assert completed.returncode == 0, (
            "the child run failed, so the boundary result is not trustworthy:\n"
            + completed.stdout[-3000:] + completed.stderr[-1500:]
        )
