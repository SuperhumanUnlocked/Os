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
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.E3.quality.worlds import WORLD_ROOTS

REPO_ROOT = Path(__file__).resolve().parents[3]

# The scope a development GLOBAL plan's Full-pytest batch executes, with the
# markers that batch drops. Running the same shape is what makes this a
# statement about the real gate rather than about an arbitrary subset.
GATE_SCOPE = ("Gepetto",)
GATE_DESELECT = ("-m", "not live and not process")
# BL-147 AP-1b, PL R2. The root-world Full-pytest batch ignores every dependency-
# world root (the root interpreter cannot import those trees), so the replay does
# too. The world batches' own writes are not observed by this guard.
GATE_IGNORE = tuple(f"--ignore={root}" for _world, root in sorted(WORLD_ROOTS.items()))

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


# BL-050 AP-3 WO-3-B2b. A SQLite database is compared by its LOGICAL state, not
# by the bytes of its files.
#
# The bytes were the wrong subject and it cost two false alarms (WO-3-B1b,
# WO-3-B2). `registry.db` moved onto the state root at WO-3-B1, which put its
# `-wal` and `-shm` sidecars inside this proof -- and those are rewritten by any
# connection at all, including a read: SQLite creates the shared-memory index on
# open and may checkpoint the WAL back into the main file on close, changing
# `registry.db` bytes without a single row differing. A guard that fires on that
# is not measuring "a test wrote live state", it is measuring "a test opened a
# database", and the second alarm arrived stacked on top of a real failure where
# it actively obscured the diagnosis.
#
# PM2 ruling: `-shm` is transient and may be ignored physically; `-wal` content
# must NOT vanish from observation. So the WAL is not skipped -- it is READ, via
# the projection below, which opens the database and therefore sees exactly the
# committed state the WAL contributes. A row written and left in an unchecked
# WAL is caught; a checkpoint that moves those same rows from the WAL into the
# main file is not, because nothing about the data changed.
_SQLITE_SUFFIX = ".db"
_WAL_SUFFIXES = ("-wal", ".wal")
_SHM_SUFFIXES = ("-shm", ".shm")


def _sidecar_owner(path: Path, suffixes: tuple[str, ...]) -> Path | None:
    """The database a `-wal`/`-shm` file belongs to, if its name says so."""
    for suffix in suffixes:
        if path.name.endswith(suffix):
            return path.with_name(path.name[: -len(suffix)])
    return None


def logical_db_state(path: Path) -> str:
    """A deterministic digest of a database's committed CONTENT.

    Read-only (`mode=ro`), so this cannot itself be the write it is looking
    for, and WAL-inclusive by construction: opening the database is what
    applies the log, which is precisely why the WAL does not need -- and must
    not have -- a hash of its own.

    `iterdump()` is the projection because it is defined in terms of schema and
    rows rather than pages: two databases with the same content produce the same
    text whatever their physical layout, which is the whole property being
    tested. A page-image projection (`VACUUM INTO`) would have re-introduced the
    dependence on layout that this replaces, only one level further out.

    A database that cannot be read is reported as such rather than skipped: an
    unreadable file is a fact about the run, and silently dropping it from the
    snapshot would make it un-droppable evidence of nothing.
    """
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
            digest = hashlib.sha256()
            for line in conn.iterdump():
                digest.update(line.encode("utf-8", "surrogatepass"))
                digest.update(b"\n")
            return f"logical:{digest.hexdigest()}"
    except (sqlite3.Error, OSError) as error:
        # Named distinctly from the byte-hash path: an operator reading a drift
        # line must not have to guess which projection produced it.
        return f"logical-unreadable:{type(error).__name__}: {error}"


def snapshot() -> dict[str, str]:
    """Repo-relative path -> content key, for every file under every data dir.

    The path set is part of the snapshot, so a file *created* or *removed* by a
    test is caught as surely as one rewritten.

    Three kinds of key, because three kinds of file:

      `*.db`        the logical projection above. Physical layout is not the
                    subject; the rows are.
      `*-shm`       skipped entirely. Pure shared-memory index, rebuilt on
                    demand, meaningless outside a live connection.
      `*-wal`       skipped ONLY when its database is present, because the
                    projection already read it. A `-wal` whose database is
                    gone is nobody's transient file -- it is a stray, and it is
                    hashed and reported like any other file.
      everything    byte hash, exactly as before.
      else
    """
    out: dict[str, str] = {}
    for directory in data_directories():
        present = {
            path for path in directory.rglob("*") if path.is_file()
        }
        for path in sorted(present):
            relative = path.relative_to(REPO_ROOT).as_posix()

            owner = _sidecar_owner(path, _SHM_SUFFIXES)
            if owner is not None and owner in present:
                continue
            owner = _sidecar_owner(path, _WAL_SUFFIXES)
            if owner is not None and owner in present:
                # Observed through the database, not skipped: see
                # `logical_db_state`.
                continue

            if path.suffix == _SQLITE_SUFFIX:
                out[relative] = logical_db_state(path)
                continue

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
        [sys.executable, "-m", "pytest", *GATE_SCOPE, *GATE_DESELECT, *GATE_IGNORE,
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

    # --- database observation (BL-050 AP-3 WO-3-B2b) -------------------
    #
    # The same non-vacuity claim as the two checks above, for the half of
    # `snapshot()` that reads a database instead of a file. Deliberately in
    # THIS class rather than a new one: `dev.session_write_boundary` names
    # `TestWriteBoundary` as its ORACLE and this class as its NON_VACUITY
    # member, so a third class would be evidence nothing claims -- and these
    # are exactly a proof that the guard would fire, which is what
    # non-vacuity means here.

    def _db(self, path: Path, rows: int = 1) -> None:
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, v TEXT)")
            for i in range(rows):
                conn.execute("INSERT INTO t (v) VALUES (?)", (f"row-{i}",))
            conn.commit()

    def test_a_row_write_is_detected(self, tmp_path):
        """The property the guard exists for. If this ever stops holding, the
        projection has become a way of not looking."""
        db = tmp_path / "live.db"
        self._db(db)
        before = logical_db_state(db)
        assert before.startswith("logical:")

        with closing(sqlite3.connect(db)) as conn:
            conn.execute("INSERT INTO t (v) VALUES ('written by a test')")
            conn.commit()
        assert logical_db_state(db) != before

    def test_a_row_written_and_left_in_the_wal_is_detected(self, tmp_path):
        """PM2's condition: WAL content must not vanish from observation.

        The row below is committed but still lives in the `-wal` file, which
        this snapshot never hashes. It is caught anyway, because the projection
        OPENS the database and opening is what applies the log.
        """
        db = tmp_path / "live.db"
        self._db(db)
        before = logical_db_state(db)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("INSERT INTO t (v) VALUES ('still in the wal')")
            conn.commit()
            # No checkpoint, no close-time flush of our doing: the row is in
            # the log, and the main file has not been told about it.
            assert (db.parent / f"{db.name}-wal").exists()
            after = logical_db_state(db)
        assert after != before

    def test_a_checkpoint_only_change_is_not_drift(self, tmp_path):
        """The two false alarms, in one assertion. A checkpoint moves committed
        rows from the log into the main file: every byte of `registry.db`
        changes and not one row differs. Under the old byte hash this was
        indistinguishable from a test writing live state."""
        db = tmp_path / "live.db"
        self._db(db, rows=5)

        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            # Committed, and still in the log: the connection stays open, so
            # nothing has folded it back into the main file yet. This is the
            # state the live registry sits in whenever anything has it open.
            for i in range(50):
                conn.execute("INSERT INTO t (v) VALUES (?)", (f"wal-{i}",))
            conn.commit()

            before_logical = logical_db_state(db)
            before_bytes = hashlib.sha256(db.read_bytes()).hexdigest()

            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

            # The bytes moved -- that is what the old guard was reporting...
            assert hashlib.sha256(db.read_bytes()).hexdigest() != before_bytes
            # ...and the content did not, which is what it should have asked.
            assert logical_db_state(db) == before_logical

    def test_a_stray_wal_without_its_database_is_reported(self, tmp_path, monkeypatch):
        """The hole the skip could have opened. `-wal` is skipped only because
        its database is read instead; with no database there is nothing reading
        it, so it is an ordinary file and must be hashed like one."""
        data = tmp_path / "Gepetto" / "orphan" / "data"
        data.mkdir(parents=True)
        (data / "gone.db-wal").write_bytes(b"orphaned log")
        _redirect(monkeypatch, data, tmp_path)

        taken = snapshot()
        assert list(taken) == ["Gepetto/orphan/data/gone.db-wal"]
        assert not taken["Gepetto/orphan/data/gone.db-wal"].startswith("logical")

    def test_a_sidecar_beside_its_database_is_not_double_counted(
        self, tmp_path, monkeypatch
    ):
        """The normal case: one key for the database, none for its sidecars."""
        data = tmp_path / "Gepetto" / "live" / "data"
        data.mkdir(parents=True)
        self._db(data / "live.db", rows=5)
        (data / "live.db-shm").touch()
        (data / "live.db-wal").touch()
        _redirect(monkeypatch, data, tmp_path)

        taken = snapshot()
        assert list(taken) == ["Gepetto/live/data/live.db"]
        assert taken["Gepetto/live/data/live.db"].startswith("logical:")

    def test_an_unreadable_database_is_reported_not_skipped(self, tmp_path):
        """Silently dropping it would make an unreadable file un-droppable
        evidence of nothing."""
        broken = tmp_path / "broken.db"
        broken.write_bytes(b"this is not a database")
        assert logical_db_state(broken).startswith("logical-unreadable:")

    def test_the_projection_does_not_write(self, tmp_path):
        """`mode=ro`: the guard must not be capable of being the write it is
        looking for."""
        db = tmp_path / "live.db"
        self._db(db, rows=3)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashlib.sha256(db.read_bytes()).hexdigest()
        logical_db_state(db)
        assert hashlib.sha256(db.read_bytes()).hexdigest() == before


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


def _redirect(monkeypatch, data_dir: Path, repo_root: Path) -> None:
    """Point `snapshot()` at a scratch tree instead of the live data dirs.

    Patched on THIS module object rather than by dotted name: the file is
    collected as `Gepetto.E3.tests.test_write_boundary`, and a string target
    would silently bind to whichever import path happened to be first.
    """
    module = sys.modules[__name__]
    monkeypatch.setattr(module, "data_directories", lambda: (data_dir,))
    monkeypatch.setattr(module, "REPO_ROOT", repo_root)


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
