# ---
# Header_Standard: "V1.4"
# Title: "SQLite Floor Guard and WAL Mechanics Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the central SQLite version floor guard, connect_write's WAL establishment, and the checkpoint/sidecar helpers the file-copy recovery path relies on (BL-133 AP-4.5)."
# DocID: "a1b2c3d4e5f67890123456789abc1120"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for the BL-133 AP-4.5 SQLite hygiene layer in ``Gepetto.persistence._db``.

Covers three things:

F1 — the floor guard: one definition, a named error that reports found vs
required, firing on every framework DB open and on the migration path (the
governance ``DROP COLUMN`` migrations are why the guard cannot live in M2), and
the M2 stores delegating to it rather than restating a version.

F2 — ``connect_write`` establishing ``journal_mode=WAL``, persistently: the mode
survives the connection that set it, an already-WAL DB no-ops, and a DB created
through the migration runner comes out WAL.

WAL/file-copy interplay — ``checkpoint_wal`` makes a single-file copy of a live
WAL DB complete, and ``remove_wal_sidecars`` clears sidecars that would
otherwise be left beside a replaced DB.

The too-old-SQLite cases monkeypatch ``sqlite3.sqlite_version_info``; the guard
re-reads it per call precisely so this is possible.
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from Gepetto.persistence import (
    SQLITE_MIN_VERSION,
    SQLiteVersionError,
    checkpoint_wal,
    connect_read,
    connect_write,
    remove_wal_sidecars,
    require_sqlite_floor,
)
from Gepetto.persistence.runner import MigrationRunner

# =====================================================================
# Fixtures
# =====================================================================


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "probe.db"


@pytest.fixture
def too_old(monkeypatch: pytest.MonkeyPatch):
    """Present a runtime SQLite one patch below the floor."""
    below = (SQLITE_MIN_VERSION[0], SQLITE_MIN_VERSION[1], SQLITE_MIN_VERSION[2])
    below = (below[0], below[1] - 1, 9)
    monkeypatch.setattr(sqlite3, "sqlite_version_info", below)
    monkeypatch.setattr(sqlite3, "sqlite_version", ".".join(str(p) for p in below))
    return below


def _journal_mode(path: Path) -> str:
    with sqlite3.connect(str(path)) as conn:
        return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()


# =====================================================================
# 1. F1 — the floor guard
# =====================================================================


class TestFloorGuard:

    def test_live_runtime_satisfies_the_floor(self):
        """The interpreter we actually ship on must pass; otherwise every
        other test in this file is testing a broken premise."""
        require_sqlite_floor()
        assert tuple(sqlite3.sqlite_version_info) >= SQLITE_MIN_VERSION

    def test_below_floor_raises_named_error(self, too_old):
        with pytest.raises(SQLiteVersionError) as exc:
            require_sqlite_floor()
        assert exc.value.found_info == too_old
        assert exc.value.required_info == SQLITE_MIN_VERSION

    def test_error_message_reports_found_and_required(self, too_old):
        with pytest.raises(SQLiteVersionError) as exc:
            require_sqlite_floor()
        message = str(exc.value)
        assert "found 3.34.9" in message
        assert "required >= 3.35.0" in message

    def test_error_names_the_component_when_given(self, too_old):
        with pytest.raises(SQLiteVersionError, match=r"required by SomeComponent"):
            require_sqlite_floor("SomeComponent")

    def test_error_is_a_runtime_error(self, too_old):
        """The M2 stores documented RuntimeError before delegating here; that
        promise must survive the move."""
        with pytest.raises(RuntimeError):
            require_sqlite_floor()

    def test_message_states_why_the_floor_exists(self, too_old):
        """An operator hitting this on an odd interpreter should not have to
        find the source to learn which constructs force 3.35."""
        message = str(SQLiteVersionError())
        assert "RETURNING" in message
        assert "DROP COLUMN" in message


class TestGuardCoversEveryOpen:

    def test_connect_read_is_guarded(self, db_path, too_old):
        with pytest.raises(SQLiteVersionError):
            connect_read(db_path)

    def test_connect_write_is_guarded(self, db_path, too_old):
        with pytest.raises(SQLiteVersionError):
            connect_write(db_path)

    def test_guard_fires_before_the_db_file_is_created(self, db_path, too_old):
        """Fail closed means fail before touching the filesystem."""
        with pytest.raises(SQLiteVersionError):
            connect_write(db_path)
        assert not db_path.exists()

    def test_migrate_up_is_guarded(self, tmp_path, db_path, too_old):
        """The migration path carries its own check: governance migrations
        004/005 use ALTER TABLE ... DROP COLUMN, which is the 3.35 construct
        no M2-local check could ever have covered."""
        migrations = tmp_path / "migrations"
        migrations.mkdir()
        (migrations / "001_initial.sql").write_text(
            "CREATE TABLE t (id INTEGER PRIMARY KEY);", encoding="utf-8"
        )
        runner = MigrationRunner(db_path, migrations)
        with pytest.raises(SQLiteVersionError, match=r"MigrationRunner\.migrate_up"):
            runner.migrate_up()
        assert not db_path.exists()

    def test_guard_fires_before_the_pre_migration_hook(
        self, tmp_path, db_path, too_old
    ):
        """No rollback point may be taken for a migration that cannot run."""
        migrations = tmp_path / "migrations"
        migrations.mkdir()
        (migrations / "001_initial.sql").write_text(
            "CREATE TABLE t (id INTEGER PRIMARY KEY);", encoding="utf-8"
        )
        fired: list[str] = []
        runner = MigrationRunner(
            db_path, migrations, pre_migration_hook=lambda: fired.append("hook")
        )
        with pytest.raises(SQLiteVersionError):
            runner.migrate_up()
        assert fired == []


class TestSingleFloorDefinition:

    def test_m2_stores_delegate_to_the_framework_floor(self, too_old):
        """Both stores must fail through the shared guard, not a local copy."""
        from Gepetto.M2.flow.stores.sqlite_pending_store import SQLitePendingStore
        from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore

        for store_cls in (SQLitePendingStore, SQLiteResultStore):
            with pytest.raises(SQLiteVersionError, match=store_cls.__name__):
                store_cls("unused.db")

    def test_no_module_restates_the_floor_value(self):
        """One definition, sourced from one place: no second ``_MIN_SQLITE``
        may reappear in the M2 stores."""
        import Gepetto.M2.flow.stores.sqlite_pending_store as pending
        import Gepetto.M2.flow.stores.sqlite_result_store as result

        assert not hasattr(pending, "_MIN_SQLITE")
        assert not hasattr(result, "_MIN_SQLITE")


# =====================================================================
# 2. F2 — WAL establishment
# =====================================================================


class TestWalEstablishment:

    def test_connect_write_sets_wal(self, db_path):
        with connect_write(db_path) as conn:
            assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"

    def test_wal_persists_beyond_the_connection_that_set_it(self, db_path):
        conn = connect_write(db_path)
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        conn.close()
        assert _journal_mode(db_path) == "wal"

    def test_a_rollback_journal_db_is_converted(self, db_path):
        """The governance.db case: a DB that already exists in `delete` mode
        becomes WAL the next time the framework writes it."""
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        assert _journal_mode(db_path) == "delete"

        connect_write(db_path).close()
        assert _journal_mode(db_path) == "wal"

    def test_already_wal_is_a_noop(self, db_path):
        connect_write(db_path).close()
        connect_write(db_path).close()
        assert _journal_mode(db_path) == "wal"

    def test_connect_read_does_not_change_journal_mode(self, db_path):
        """A read path must not mutate the DB header."""
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()

        connect_read(db_path).close()
        assert _journal_mode(db_path) == "delete"

    def test_connect_write_still_enforces_foreign_keys(self, db_path):
        """Adding WAL must not have displaced the FK pragma."""
        with connect_write(db_path) as conn:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    def test_migrated_db_comes_out_wal(self, tmp_path, db_path):
        migrations = tmp_path / "migrations"
        migrations.mkdir()
        (migrations / "001_initial.sql").write_text(
            "CREATE TABLE t (id INTEGER PRIMARY KEY);", encoding="utf-8"
        )
        MigrationRunner(db_path, migrations).migrate_up()
        assert _journal_mode(db_path) == "wal"

    def test_memory_db_does_not_raise(self):
        """``:memory:`` answers `memory`, not `wal`, and must not error."""
        with connect_write(":memory:") as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "memory"


# =====================================================================
# 3. WAL interplay with the file-copy backup path
# =====================================================================


class TestCheckpointAndSidecars:

    def test_checkpoint_makes_a_single_file_copy_complete(self, tmp_path, db_path):
        """The exact hazard, demonstrated then fixed: a committed row that
        still lives only in the -wal is invisible to a copy of the main file
        alone — which is all ``shutil.copy2`` in the recovery path takes.

        The writer stays open throughout: SQLite auto-checkpoints and removes
        the WAL when the last connection closes, so a closed-connection setup
        would silently test nothing.
        """
        writer = connect_write(db_path)
        try:
            writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
            # Schema into the main file, so the copies below differ only in
            # the row and the assertion cannot pass for the wrong reason.
            writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

            writer.execute("INSERT INTO t (id) VALUES (1)")
            assert db_path.with_name(db_path.name + "-wal").stat().st_size > 0

            # Hazard: main file only, row not there.
            incomplete = tmp_path / "incomplete.db"
            shutil.copy2(db_path, incomplete)
            with sqlite3.connect(str(incomplete)) as check:
                assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0

            # Fix: checkpoint first, then the same single-file copy is whole.
            assert checkpoint_wal(db_path) is True
            complete = tmp_path / "complete.db"
            shutil.copy2(db_path, complete)
            with sqlite3.connect(str(complete)) as check:
                assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
        finally:
            writer.close()

    def test_checkpoint_truncates_the_wal(self, db_path):
        writer = connect_write(db_path)
        try:
            writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
            writer.execute("INSERT INTO t (id) VALUES (1)")
            assert db_path.with_name(db_path.name + "-wal").stat().st_size > 0

            assert checkpoint_wal(db_path) is True
            assert db_path.with_name(db_path.name + "-wal").stat().st_size == 0
        finally:
            writer.close()

    def test_checkpoint_on_a_non_wal_db_is_true(self, db_path):
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        assert checkpoint_wal(db_path) is True

    def test_checkpoint_on_a_missing_db_is_true(self, tmp_path):
        assert checkpoint_wal(tmp_path / "absent.db") is True

    def test_checkpoint_on_a_corrupt_file_is_true(self, db_path):
        """The corruption-recovery path preserves a file *because* it no longer
        opens as a database. A file that is not a DB has no WAL content to
        lose, so this must be a quiet True — not an exception, and not a
        warning that would fire on every corruption recovery."""
        db_path.write_bytes(b"this is not a sqlite database")
        assert checkpoint_wal(db_path) is True

    def test_checkpoint_on_an_empty_file_is_true(self, db_path):
        db_path.touch()
        assert checkpoint_wal(db_path) is True

    def test_remove_wal_sidecars_clears_both(self, db_path):
        writer = connect_write(db_path)
        writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        writer.execute("INSERT INTO t (id) VALUES (1)")
        assert db_path.with_name(db_path.name + "-wal").exists()
        writer.close()

        # Recreate the sidecars the way a replaced-away DB would leave them.
        holder = connect_write(db_path)
        holder.execute("INSERT INTO t (id) VALUES (2)")
        holder.close()
        for suffix in ("-wal", "-shm"):
            db_path.with_name(db_path.name + suffix).touch()

        remove_wal_sidecars(db_path)
        assert not db_path.with_name(db_path.name + "-wal").exists()
        assert not db_path.with_name(db_path.name + "-shm").exists()
        assert db_path.exists()

    def test_remove_wal_sidecars_is_safe_when_absent(self, tmp_path):
        remove_wal_sidecars(tmp_path / "absent.db")  # must not raise
