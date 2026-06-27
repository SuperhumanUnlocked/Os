# ---
# Header_Standard: "V1.4"
# Title: "Pre-Migration Snapshot Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_snapshot.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the VACUUM INTO snapshot primitive, the runner pre-migration hook, and the migrate CLI wiring (BL-054 AP-3)."
# DocID: "a1b2c3d4e5f67890123456789abc110c"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for ``Gepetto.persistence.snapshot`` + the runner pre-migration hook +
the ``migrate`` CLI wiring (BL-054 AP-3).

Covers: snapshot creates a restorable copy; missing/empty DB -> None; a
non-SQLite file -> SnapshotError (not None); name-based retention prunes to
keep-N and never touches foreign files; the runner hook fires only for a real
apply with pending work, before any mutation; a hook failure aborts the
migration (fail-closed); and the CLI snapshots an existing DB but not a fresh
one.
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pytest

from Gepetto.persistence.cli import DbSpec, cmd_migrate_up
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import SnapshotError, snapshot_database


def _make_db(path: Path, rows: int = 3) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.executemany(
        "INSERT INTO t (v) VALUES (?)", [(f"r{i}",) for i in range(rows)]
    )
    conn.commit()
    conn.close()


def _migrations(tmp_path: Path) -> Path:
    d = tmp_path / "migrations"
    d.mkdir(exist_ok=True)
    (d / "001_create_widgets.sql").write_text(
        "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT);",
        encoding="utf-8",
    )
    (d / "002_add_color.sql").write_text(
        "ALTER TABLE widgets ADD COLUMN color TEXT;", encoding="utf-8"
    )
    return d


# ==========================================================================
# Snapshot primitive
# ==========================================================================


class TestSnapshotPrimitive:
    def test_creates_restorable_copy(self, tmp_path):
        db = tmp_path / "x.db"
        _make_db(db, rows=3)
        snap = snapshot_database(
            db, tmp_path / "snaps", tag="t", schema_version=5
        )
        assert snap is not None and snap.exists()
        conn = sqlite3.connect(str(snap))
        n = conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]
        conn.close()
        assert n == 3

    def test_missing_db_returns_none(self, tmp_path):
        assert snapshot_database(
            tmp_path / "nope.db", tmp_path / "s", tag="t"
        ) is None

    def test_empty_db_returns_none(self, tmp_path):
        empty = tmp_path / "empty.db"
        empty.touch()  # zero bytes
        assert snapshot_database(empty, tmp_path / "s", tag="t") is None

    def test_non_sqlite_file_raises(self, tmp_path):
        junk = tmp_path / "junk.db"
        junk.write_bytes(b"not a database, just vibes")
        with pytest.raises(SnapshotError):
            snapshot_database(junk, tmp_path / "s", tag="t")

    def test_retention_keeps_last_n(self, tmp_path):
        db = tmp_path / "reg.db"
        _make_db(db)
        dest = tmp_path / "snaps"
        for i in range(5):
            snapshot_database(db, dest, tag="t", schema_version=i, keep=3)
        assert len(list(dest.glob("reg.*.snapshot.db"))) == 3

    def test_retention_ignores_foreign_files(self, tmp_path):
        db = tmp_path / "reg.db"
        _make_db(db)
        dest = tmp_path / "snaps"
        dest.mkdir()
        foreign = dest / "important.txt"
        foreign.write_text("keep me", encoding="utf-8")
        snapshot_database(db, dest, tag="t", schema_version=1, keep=1)
        assert foreign.exists()


# ==========================================================================
# Runner pre-migration hook
# ==========================================================================


class TestRunnerHook:
    def test_not_fired_on_dry_run(self, tmp_path):
        d = _migrations(tmp_path)
        calls: list[int] = []
        MigrationRunner(
            tmp_path / "db.db", d, pre_migration_hook=lambda: calls.append(1)
        ).migrate_up(dry_run=True)
        assert calls == []

    def test_not_fired_when_no_pending(self, tmp_path):
        d = _migrations(tmp_path)
        db = tmp_path / "db.db"
        MigrationRunner(db, d).migrate_up()  # apply all
        calls: list[int] = []
        MigrationRunner(
            db, d, pre_migration_hook=lambda: calls.append(1)
        ).migrate_up()  # nothing pending
        assert calls == []

    def test_fired_before_apply(self, tmp_path):
        d = _migrations(tmp_path)
        db = tmp_path / "db.db"
        MigrationRunner(db, d).migrate_up(target=1)  # at v1
        seen: dict[str, int] = {}

        def hook() -> None:
            seen["at_fire"] = r.current_version()

        r = MigrationRunner(db, d, pre_migration_hook=hook)
        r.migrate_up()  # apply 002
        assert seen["at_fire"] == 1   # fired before the mutation
        assert r.current_version() == 2

    def test_failure_aborts_migration(self, tmp_path):
        d = _migrations(tmp_path)
        db = tmp_path / "db.db"
        MigrationRunner(db, d).migrate_up(target=1)  # at v1

        def hook() -> None:
            raise SnapshotError("disk full")

        r = MigrationRunner(db, d, pre_migration_hook=hook)
        with pytest.raises(SnapshotError):
            r.migrate_up()  # would apply 002
        assert r.current_version() == 1  # no migration applied


# ==========================================================================
# CLI wiring
# ==========================================================================


class TestCliSnapshot:
    def test_fresh_db_no_snapshot_then_existing_db_snapshot(self, tmp_path):
        db = tmp_path / "db.db"
        spec = DbSpec(
            name="test", db_path=db, migrations_dir=_migrations(tmp_path),
            seeds_dir=None, db_role="registry", schema_owner="EC",
        )
        reg = {"test": spec}
        snaps_dir = db.parent / "snapshots"

        # 1st: fresh DB is created by the migration -> nothing to snapshot.
        rc = cmd_migrate_up(
            argparse.Namespace(db="test", target=1, dry_run=False), reg
        )
        assert rc == 0
        assert not (snaps_dir.exists()
                    and list(snaps_dir.glob("*.snapshot.db")))

        # 2nd: DB exists -> a snapshot is taken before applying 002.
        rc = cmd_migrate_up(
            argparse.Namespace(db="test", target=2, dry_run=False), reg
        )
        assert rc == 0
        assert list(snaps_dir.glob("db.*.snapshot.db"))

    def test_dry_run_takes_no_snapshot(self, tmp_path):
        db = tmp_path / "db.db"
        spec = DbSpec(
            name="test", db_path=db, migrations_dir=_migrations(tmp_path),
            seeds_dir=None, db_role="registry", schema_owner="EC",
        )
        reg = {"test": spec}
        MigrationRunner(db, spec.migrations_dir).migrate_up(target=1)  # exists at v1
        rc = cmd_migrate_up(
            argparse.Namespace(db="test", target=2, dry_run=True), reg
        )
        assert rc == 0
        snaps_dir = db.parent / "snapshots"
        assert not (snaps_dir.exists()
                    and list(snaps_dir.glob("*.snapshot.db")))
