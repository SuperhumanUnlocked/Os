# ---
# Header_Standard: "V1.4"
# Title: "Session State Bracket Mechanics"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.StateBracket"
# FilePath: "Gepetto/E3/quality/tests/test_state_bracket.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Proves the snapshot the executor's per-batch state bracket is made of: logical database projection, sidecar handling, temp-root entries, the exact own-trace exclusion, fail-closed snapshots, and the receipt contract for drift."
# DocID: "bl147-ap3-state-bracket-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityExecution"]
# DependsOn: ["pip:pytest"]
# ---

"""The mechanics under `execution.StateBracket` (BL-147 AP-3).

Moved here from `Gepetto/E3/tests/test_write_boundary.py` with the snapshot code
itself: the database-observation proofs are BL-050 AP-3 WO-3-B2b's and the
temp-root proof BL-138 AP-X-3-FIX's, unchanged in what they assert. The two
oracles that the bracket really decides a batch stay in that file.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.E3.quality import ContractError, execution
from Gepetto.E3.quality.execution import (
    STATE_TEMP_ROOTS,
    ExecutionReceipt,
    StateBracket,
    logical_db_state,
    state_data_directories,
    state_difference,
    state_snapshot,
    state_temp_entries,
)

LANE_ROOT = Path(__file__).resolve().parents[4]
#: Non-vacuity: the live data directories the bracket must find on this lane.
KNOWN_DATA_DIRS = (
    "Gepetto/EC/file_service/data",
    "Gepetto/var/data",
    "Gepetto/MK/governance/data",
)


def _db(path: Path, rows: int = 1) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, v TEXT)")
        for i in range(rows):
            conn.execute("INSERT INTO t (v) VALUES (?)", (f"row-{i}",))
        conn.commit()


class TestDiscovery:
    def test_the_known_live_data_directories_are_discovered(self, real_state_roots):
        found = {p.relative_to(LANE_ROOT).as_posix() for p in state_data_directories(LANE_ROOT)}
        missing = sorted(set(KNOWN_DATA_DIRS) - found)
        assert missing == [], f"live data directories not discovered: {missing}"

    def test_dependency_environments_are_not_state(self, tmp_path, real_state_roots):
        (tmp_path / "Gepetto" / "x" / ".venv" / "data").mkdir(parents=True)
        (tmp_path / "Gepetto" / "x" / "data").mkdir(parents=True)
        assert state_data_directories(tmp_path) == (tmp_path / "Gepetto" / "x" / "data",)


class TestDatabaseObservation:
    def test_a_row_write_is_detected(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db)
        before = logical_db_state(db)
        assert before.startswith("logical:")
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("INSERT INTO t (v) VALUES ('written by a test')")
            conn.commit()
        assert logical_db_state(db) != before

    def test_a_row_left_in_the_wal_is_detected(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db)
        before = logical_db_state(db)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("INSERT INTO t (v) VALUES ('still in the wal')")
            conn.commit()
            assert (db.parent / f"{db.name}-wal").exists()
            after = logical_db_state(db)
        assert after != before

    def test_a_checkpoint_only_change_is_not_drift(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db, rows=5)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            for i in range(50):
                conn.execute("INSERT INTO t (v) VALUES (?)", (f"wal-{i}",))
            conn.commit()
            before_logical = logical_db_state(db)
            before_bytes = hashlib.sha256(db.read_bytes()).hexdigest()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            assert hashlib.sha256(db.read_bytes()).hexdigest() != before_bytes
            assert logical_db_state(db) == before_logical

    def test_an_unreadable_database_is_reported_not_skipped(self, tmp_path):
        broken = tmp_path / "broken.db"
        broken.write_bytes(b"this is not a database")
        assert logical_db_state(broken).startswith("logical-unreadable:")

    def test_the_projection_does_not_write(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db, rows=3)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashlib.sha256(db.read_bytes()).hexdigest()
        logical_db_state(db)
        assert hashlib.sha256(db.read_bytes()).hexdigest() == before


class TestSnapshotShape:
    def test_a_stray_wal_without_its_database_is_reported(self, tmp_path):
        data = tmp_path / "Gepetto" / "orphan" / "data"
        data.mkdir(parents=True)
        (data / "gone.db-wal").write_bytes(b"orphaned log")
        taken = state_snapshot(tmp_path, (data,))
        assert list(taken) == ["Gepetto/orphan/data/gone.db-wal"]
        assert not taken["Gepetto/orphan/data/gone.db-wal"].startswith("logical")

    def test_a_sidecar_beside_its_database_is_not_double_counted(self, tmp_path):
        data = tmp_path / "Gepetto" / "live" / "data"
        data.mkdir(parents=True)
        _db(data / "live.db", rows=5)
        (data / "live.db-shm").touch()
        (data / "live.db-wal").touch()
        taken = state_snapshot(tmp_path, (data,))
        assert list(taken) == ["Gepetto/live/data/live.db"]
        assert taken["Gepetto/live/data/live.db"].startswith("logical:")

    def test_the_difference_names_every_kind_of_change(self):
        before = {"a": "1", "b": "2"}
        assert state_difference(before, {"a": "1", "b": "2"}) == []
        assert state_difference(before, {"a": "1", "b": "9"}) == ["rewritten: b"]
        assert state_difference(before, {"a": "1"}) == ["removed:   b"]
        assert state_difference(before, {"a": "1", "b": "2", "c": "3"}) == ["created:   c"]


class TestTheBracket:
    def _roots(self, tmp_path: Path) -> tuple[Path, Path]:
        lane = tmp_path / "lane"
        (lane / "Gepetto" / "c" / "data").mkdir(parents=True)
        temp = tmp_path / "systemp"
        for name in STATE_TEMP_ROOTS:
            (temp / name).mkdir(parents=True)
        return lane, temp

    def test_temp_roots_are_observed_in_both_directions(self, tmp_path, real_state_roots):
        lane, temp = self._roots(tmp_path)
        (temp / "gepetto-gate-timing" / "old").touch()
        bracket = StateBracket(lane, temp, ("abc-def.nodeids",))
        bracket.open()
        (temp / "gepetto-t3" / "new").mkdir()
        (temp / "gepetto-gate-timing" / "old").unlink()
        assert bracket.close() == (
            "created:   %TEMP%/gepetto-t3/new",
            "removed:   %TEMP%/gepetto-gate-timing/old",
        )

    def test_only_this_batchs_own_trace_is_excluded(self, tmp_path, real_state_roots):
        lane, temp = self._roots(tmp_path)
        bracket = StateBracket(lane, temp, ("abc-def.nodeids",))
        bracket.open()
        for name in ("abc-def.nodeids", "abc-def.nodeids.progress",
                     "abc-def.nodeids.shard.gw0", "zzz-yyy.nodeids"):
            (temp / "gepetto-node-trace" / name).touch()
        # Another batch's trace is somebody else's write.
        assert bracket.close() == ("created:   %TEMP%/gepetto-node-trace/zzz-yyy.nodeids",)

    def test_a_snapshot_that_cannot_be_taken_is_drift(self, tmp_path, monkeypatch):
        lane, temp = self._roots(tmp_path)

        def broken(lane_root, directories=None):
            raise OSError("unreadable root")

        monkeypatch.setattr(execution, "state_snapshot", broken)
        bracket = StateBracket(lane, temp, ())
        bracket.open()
        drift = bracket.close()
        assert len(drift) == 1 and "snapshot failed before the batch" in drift[0]

    def test_temp_entries_are_names_under_the_three_roots(self, tmp_path):
        _lane, temp = self._roots(tmp_path)
        (temp / "unrelated.tmp").touch()
        (temp / "gepetto-node-trace" / "x").touch()
        assert state_temp_entries(temp) == frozenset({"gepetto-node-trace/x"})


class TestReceiptContract:
    """`ExecutionReceipt.state_drift` validation, checked without executing."""

    def test_the_field_exists_and_is_validated(self):
        from dataclasses import fields

        assert "state_drift" in {f.name for f in fields(ExecutionReceipt)}
        with pytest.raises(ContractError, match="state_drift must be"):
            ExecutionReceipt.__post_init__(_Receipt(("",)))  # type: ignore[arg-type]

    def test_drift_can_never_sit_beside_a_pass(self):
        with pytest.raises(ContractError, match="cannot record PASS"):
            ExecutionReceipt.__post_init__(_Receipt(("created:   x",)))  # type: ignore[arg-type]


class _Receipt:
    """Just enough of a PASS receipt to reach the `state_drift` checks."""

    def __init__(self, state_drift: tuple[str, ...]) -> None:
        from Gepetto.E3.quality import (
            ExecutionContext,
            PrivilegeLevel,
            ProviderOutcome,
            ProviderResult,
        )
        from Gepetto.E3.quality.contracts import SCHEMA_VERSION

        digest = "sha256:" + "0" * 64
        self.schema_version = SCHEMA_VERSION
        self.plan_digest = self.catalog_digest = self.source_identity = digest
        self.batch_id = self.provider = "x"
        self.invocation_identity = digest
        self.execution_context = ExecutionContext(
            lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
            interpreter_identity="py", execution_owner="EX1", serialized=False,
        )
        self.provider_result = ProviderResult(
            SCHEMA_VERSION, "x", "x", digest, ProviderOutcome.PASS, "ok",
        )
        self.attestations = ()
        self.state_drift = state_drift
        self.receipt_digest = digest
