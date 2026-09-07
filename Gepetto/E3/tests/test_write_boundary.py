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
`EC/file_service/data/`, `var/data/`, `MK/governance/data/` — are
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
import tempfile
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
    # BL-050 AP-3: the registry's live state left EC/registry/data for the
    # configured state root (paths.data_dir), which in a worktree resolves to
    # Gepetto/var/data. Still discovered by the Gepetto/**/data glob below, so
    # the database, its backups and its snapshots stay inside this proof.
    "Gepetto/var/data",
    "Gepetto/MK/governance/data",
)

# BL-138 AP-X-3-FIX (F138-06). The second class of live state: three roots the
# quality machinery derives from `tempfile.gettempdir()`. Unlike the data
# directories these are MACHINE-GLOBAL and outside every worktree, so nothing
# above this line could ever see them and a suite writing there left no trace
# any guard read. Enumerated rather than discovered, because the root also holds
# every unrelated temporary file on the host: a discovery rule wide enough to
# find these would alarm on the operating system.
TEMP_ROOTS = ("gepetto-node-trace", "gepetto-t3", "gepetto-gate-timing")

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


def temp_residue(base: Path) -> dict[str, str]:
    """Entry name -> owning root, for everything under the three temp roots.

    Names only, never content: these are append-mostly working directories, and
    the property is that a run leaves nothing behind, not that what is already
    there is unchanged.
    """
    out: dict[str, str] = {}
    for name in TEMP_ROOTS:
        directory = base / name
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            out[f"{name}/{path.name}"] = name
    return out


def residue_difference(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """New entries only.

    Deliberately one-directional, unlike `difference`. A real gate running on
    this host at the same moment may legitimately write into these roots, and
    the timing store prunes to a window as it does so -- so a DISAPPEARING entry
    is not evidence of anything. An entry that appeared while a plain pytest run
    was the only thing executing is.
    """
    return [f"created:   {name}" for name in sorted(set(after) - set(before))]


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

    def test_the_residue_check_notices_an_injected_temp_root_write(self, tmp_path):
        """Non-vacuity for the temp-root half, against a real injected write.

        On a scratch base rather than the live roots: the check exists to catch
        a write nobody meant to make, and a proof that makes one to prove it
        would be the same defect wearing a test's name.
        """
        base = tmp_path / "systemp-scratch"
        for name in TEMP_ROOTS:
            (base / name).mkdir(parents=True)
        before = temp_residue(base)
        assert before == {}
        assert residue_difference(before, temp_residue(base)) == []

        (base / "gepetto-node-trace" / "abc-def.nodeids").write_text("x", encoding="utf-8")
        assert residue_difference(before, temp_residue(base)) == [
            "created:   gepetto-node-trace/abc-def.nodeids"
        ]

        # An entry that leaves is not an alarm: a real gate prunes its own
        # timing window, and this guard must not fire on somebody else's run.
        assert residue_difference(temp_residue(base), before) == []


class TestWriteBoundary:
    def test_the_gate_scope_writes_nothing_outside_its_basetemp(self, tmp_path):
        """The alarm. A difference here means some test wrote live state.

        Both classes in one child run, because they are one property and a
        second full-scope run would double the most expensive test in the tree.

        The temp roots are read at `tempfile.gettempdir()`, which the package
        conftest has already pointed at this test's own directory -- so the
        child inherits that root and a leak lands there instead of in the
        operator's `%TEMP%`. That is what makes the check both non-vacuous and
        safe to run beside a real gate: an uncovered suite still writes outside
        its `tmp_path` and is still caught, while a genuine gate executing on
        this host at the same moment writes somewhere this assertion cannot see.
        """
        temp_base = Path(tempfile.gettempdir())
        before = snapshot()
        residue_before = temp_residue(temp_base)
        completed = run_gate_scope(tmp_path / "child-basetemp")
        after = snapshot()
        residue = residue_difference(residue_before, temp_residue(temp_base))
        drift = difference(before, after)
        assert residue == [], (
            "the development-gate scope wrote into a machine-global temp root:\n"
            + "\n".join(f"  {line}" for line in residue)
            + f"\n\nroot: {temp_base}\n"
            + "A suite outside `E3/quality/tests` reached "
              "`tempfile.gettempdir()`. The redirect is a package conftest "
              "importing `isolated_temp_root`; add it to the package that "
              "leaked rather than to the test.\n"
            + f"child exit: {completed.returncode}\n"
            + completed.stdout[-1500:]
        )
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
