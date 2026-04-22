# ---
# Header_Standard: "V1.4"
# Title: "MigrationRunner Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_runner.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for MigrationRunner: discovery, read-only state, execution, rollback, validation, splitting."
# DocID: "a1b2c3d4e5f67890123456789abc1002"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Unit tests for ``Gepetto.persistence.runner``.

Coverage areas:
  - TestDiscovery        : migration file discovery, filename validation
  - TestCurrentVersion   : read-only version lookup, no side effects
  - TestPendingMigrations: target-matrix + strict contiguity
  - TestMigrateUp        : fresh/idempotent/dry-run/parent-dir/target
  - TestRollback         : atomicity incl. _schema_version rollback on
                           first-migration failure (Change B guarantee)
  - TestValidation       : forbidden transaction control + CREATE TRIGGER
                           (Change A guarantee)
  - TestSplitSQL         : comments, multi-line DDL, semicolon in string
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence.runner import (
    Migration,
    MigrationError,
    MigrationRunner,
    _split_sql,
    _validate_migration_sql,
)

# ==========================================================================
# Helpers
# ==========================================================================

VALID_MIGRATION_SQL = "CREATE TABLE foo (id INTEGER PRIMARY KEY);"
VALID_MIGRATION_2_SQL = "CREATE TABLE bar (id INTEGER PRIMARY KEY);"
VALID_MIGRATION_3_SQL = "CREATE TABLE baz (id INTEGER PRIMARY KEY);"


def _mk_migration(migrations_dir: Path, name: str, sql: str) -> Path:
    """Write a migration file and return its path."""
    migrations_dir.mkdir(parents=True, exist_ok=True)
    p = migrations_dir / name
    p.write_text(sql, encoding="utf-8")
    return p


def _runner(tmp_path: Path, *, db_name: str = "test.db") -> MigrationRunner:
    """Create a runner rooted at tmp_path with standard subdirs."""
    db_path = tmp_path / "data" / db_name
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir(parents=True, exist_ok=True)
    return MigrationRunner(db_path, migrations_dir)


def _table_names(db_path: Path) -> set[str]:
    """Return set of table names in the DB. Empty if file missing."""
    if not db_path.exists():
        return set()
    with closing(sqlite3.connect(str(db_path))) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table'"
        ).fetchall()
    return {r[0] for r in rows}


def _schema_version_rows(db_path: Path) -> list[tuple]:
    """Return rows from _schema_version, or [] if table missing/DB missing."""
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(str(db_path))) as conn:
        if conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name='_schema_version'"
        ).fetchone() is None:
            return []
        return conn.execute(
            "SELECT version, applied_at, description FROM _schema_version "
            "ORDER BY version"
        ).fetchall()


# ==========================================================================
# Discovery
# ==========================================================================

class TestDiscovery:
    def test_empty_dir_returns_empty(self, tmp_path):
        runner = _runner(tmp_path)
        assert runner.discover_migrations() == []

    def test_missing_dir_raises(self, tmp_path):
        runner = MigrationRunner(
            tmp_path / "db.sqlite", tmp_path / "does_not_exist"
        )
        with pytest.raises(MigrationError, match="not found"):
            runner.discover_migrations()

    def test_path_is_file_not_directory_raises(self, tmp_path):
        f = tmp_path / "not_a_dir"
        f.write_text("", encoding="utf-8")
        runner = MigrationRunner(tmp_path / "db.sqlite", f)
        with pytest.raises(MigrationError, match="not a directory"):
            runner.discover_migrations()

    def test_non_sql_files_ignored(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_valid.sql", VALID_MIGRATION_SQL)
        (runner.migrations_dir / "README.txt").write_text("notes", encoding="utf-8")
        (runner.migrations_dir / "002_bad.md").write_text("nope", encoding="utf-8")
        result = runner.discover_migrations()
        assert [m.version for m in result] == [1]

    @pytest.mark.parametrize("bad_name", [
        "1_foo.sql",         # only 1 digit
        "0001_foo.sql",      # 4 digits
        "001foo.sql",        # missing underscore
        "001_.sql",          # empty description
        "001_foo-bar.sql",   # hyphen in description
        "abc_foo.sql",       # non-numeric prefix
    ])
    def test_malformed_filenames_raise(self, tmp_path, bad_name):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, bad_name, VALID_MIGRATION_SQL)
        with pytest.raises(MigrationError, match="Malformed migration filename"):
            runner.discover_migrations()

    def test_version_zero_rejected(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "000_start.sql", VALID_MIGRATION_SQL)
        with pytest.raises(MigrationError, match="must be >= 1"):
            runner.discover_migrations()

    def test_duplicate_version_rejected(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(runner.migrations_dir, "001_b.sql", VALID_MIGRATION_2_SQL)
        with pytest.raises(MigrationError, match="Duplicate migration version 1"):
            runner.discover_migrations()

    def test_returns_sorted_ascending(self, tmp_path):
        runner = _runner(tmp_path)
        # Write in non-sorted order to prove sort is on output.
        _mk_migration(runner.migrations_dir, "003_c.sql", VALID_MIGRATION_3_SQL)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(runner.migrations_dir, "002_b.sql", VALID_MIGRATION_2_SQL)
        result = runner.discover_migrations()
        assert [m.version for m in result] == [1, 2, 3]
        assert [m.description for m in result] == ["a", "b", "c"]


# ==========================================================================
# current_version (read-only semantics)
# ==========================================================================

class TestCurrentVersion:
    def test_missing_db_file_returns_0_and_stays_missing(self, tmp_path):
        """ChatGPT mandatory: read-only must be filesystem-read-only."""
        runner = _runner(tmp_path)
        assert not runner.db_path.exists()
        assert runner.current_version() == 0
        assert not runner.db_path.exists(), (
            "current_version() must not create the DB file"
        )

    def test_missing_schema_version_table_returns_0_and_stays_missing(
        self, tmp_path
    ):
        """ChatGPT mandatory: no _schema_version table -> 0; table NOT created."""
        runner = _runner(tmp_path)
        # Create the DB file manually with some unrelated table.
        runner.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(runner.db_path))) as conn:
            conn.execute("CREATE TABLE unrelated (x INTEGER)")
        assert "_schema_version" not in _table_names(runner.db_path)

        assert runner.current_version() == 0

        assert "_schema_version" not in _table_names(runner.db_path), (
            "current_version() must not create _schema_version"
        )

    def test_empty_schema_version_returns_0(self, tmp_path):
        runner = _runner(tmp_path)
        runner.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(runner.db_path))) as conn:
            conn.execute(
                "CREATE TABLE _schema_version ("
                "  version INTEGER PRIMARY KEY,"
                "  applied_at TEXT NOT NULL,"
                "  description TEXT NOT NULL"
                ")"
            )
        assert runner.current_version() == 0

    def test_returns_max_version(self, tmp_path):
        runner = _runner(tmp_path)
        runner.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(runner.db_path))) as conn:
            conn.execute(
                "CREATE TABLE _schema_version ("
                "  version INTEGER PRIMARY KEY,"
                "  applied_at TEXT NOT NULL,"
                "  description TEXT NOT NULL"
                ")"
            )
            conn.executemany(
                "INSERT INTO _schema_version VALUES (?, ?, ?)",
                [(1, "t1", "a"), (2, "t2", "b"), (3, "t3", "c")],
            )
            conn.commit()
        assert runner.current_version() == 3


# ==========================================================================
# pending_migrations (target-matrix + contiguity)
# ==========================================================================

class TestPendingMigrations:
    def _setup_three(self, tmp_path) -> MigrationRunner:
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(runner.migrations_dir, "002_b.sql", VALID_MIGRATION_2_SQL)
        _mk_migration(runner.migrations_dir, "003_c.sql", VALID_MIGRATION_3_SQL)
        return runner

    def test_no_migrations_no_db_returns_empty(self, tmp_path):
        runner = _runner(tmp_path)
        assert runner.pending_migrations() == []

    def test_all_pending_when_fresh(self, tmp_path):
        runner = self._setup_three(tmp_path)
        assert [m.version for m in runner.pending_migrations()] == [1, 2, 3]

    def test_target_below_current_returns_empty(self, tmp_path):
        """ChatGPT mandatory: target < current is a no-op, not an error."""
        runner = self._setup_three(tmp_path)
        runner.migrate_up()
        assert runner.current_version() == 3
        assert runner.pending_migrations(target=1) == []
        assert runner.pending_migrations(target=0) == []

    def test_target_equals_current_returns_empty(self, tmp_path):
        """ChatGPT mandatory: target == current is a no-op."""
        runner = self._setup_three(tmp_path)
        runner.migrate_up(target=2)
        assert runner.current_version() == 2
        assert runner.pending_migrations(target=2) == []

    def test_target_exceeds_highest_raises(self, tmp_path):
        """ChatGPT mandatory: target > max available is a hard error."""
        runner = self._setup_three(tmp_path)
        with pytest.raises(MigrationError, match="exceeds highest available"):
            runner.pending_migrations(target=99)

    def test_non_contiguous_gap_raises(self, tmp_path):
        """ChatGPT mandatory: gap between versions is a hard error."""
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(runner.migrations_dir, "003_c.sql", VALID_MIGRATION_3_SQL)
        with pytest.raises(MigrationError, match="Non-contiguous"):
            runner.pending_migrations()

    def test_target_limits_returned_set(self, tmp_path):
        runner = self._setup_three(tmp_path)
        assert [m.version for m in runner.pending_migrations(target=2)] == [1, 2]


# ==========================================================================
# migrate_up execution
# ==========================================================================

class TestMigrateUp:
    def test_fresh_db_applies_all(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(runner.migrations_dir, "002_b.sql", VALID_MIGRATION_2_SQL)

        applied = runner.migrate_up()

        assert applied == [1, 2]
        assert runner.current_version() == 2
        tables = _table_names(runner.db_path)
        assert {"foo", "bar", "_schema_version"} <= tables

    def test_dry_run_no_side_effects(self, tmp_path):
        """ChatGPT mandatory: dry-run leaves filesystem and DB untouched."""
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)

        plan = runner.migrate_up(dry_run=True)

        assert plan == [1]
        assert not runner.db_path.exists()
        assert not runner.db_path.parent.exists(), (
            "dry_run must not create parent directory either"
        )

    def test_idempotent(self, tmp_path):
        """ChatGPT mandatory: second migrate_up is no-op, no duplicate rows."""
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)

        first = runner.migrate_up()
        second = runner.migrate_up()

        assert first == [1]
        assert second == []
        rows = _schema_version_rows(runner.db_path)
        assert len(rows) == 1
        assert rows[0][0] == 1

    def test_records_version_row_correctly(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_initial_schema.sql",
                      VALID_MIGRATION_SQL)

        runner.migrate_up()

        rows = _schema_version_rows(runner.db_path)
        assert len(rows) == 1
        version, applied_at, description = rows[0]
        assert version == 1
        assert description == "initial_schema"
        assert applied_at  # non-empty ISO timestamp

    def test_parent_directory_created(self, tmp_path):
        db_path = tmp_path / "deep" / "nested" / "path" / "registry.db"
        migrations_dir = tmp_path / "migrations"
        migrations_dir.mkdir()
        _mk_migration(migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        runner = MigrationRunner(db_path, migrations_dir)

        runner.migrate_up()

        assert db_path.exists()
        assert runner.current_version() == 1

    def test_target_partial_then_resume(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(runner.migrations_dir, "002_b.sql", VALID_MIGRATION_2_SQL)
        _mk_migration(runner.migrations_dir, "003_c.sql", VALID_MIGRATION_3_SQL)

        first = runner.migrate_up(target=2)
        assert first == [1, 2]
        assert runner.current_version() == 2
        assert "baz" not in _table_names(runner.db_path)

        second = runner.migrate_up()
        assert second == [3]
        assert runner.current_version() == 3
        assert "baz" in _table_names(runner.db_path)


# ==========================================================================
# Rollback behavior (Change B guarantees atomicity including _schema_version)
# ==========================================================================

class TestRollback:
    def test_failing_migration_rolls_back_domain_tables(self, tmp_path):
        """ChatGPT mandatory: failed migration leaves no half-applied tables."""
        runner = _runner(tmp_path)
        # A migration with valid first statement and invalid second statement:
        # the CREATE should be rolled back when the syntax error hits.
        _mk_migration(
            runner.migrations_dir, "001_bad.sql",
            "CREATE TABLE alpha (x INTEGER);\n"
            "THIS IS NOT VALID SQL;\n",
        )

        with pytest.raises(MigrationError, match="001.*failed"):
            runner.migrate_up()

        assert "alpha" not in _table_names(runner.db_path)

    def test_failing_first_migration_no_schema_version_leftover(self, tmp_path):
        """Change B guarantee: _schema_version is inside the same transaction,
        so a failed first migration leaves no metadata leftover."""
        runner = _runner(tmp_path)
        _mk_migration(
            runner.migrations_dir, "001_bad.sql",
            "BOGUS NONSENSE SQL;\n",
        )

        with pytest.raises(MigrationError):
            runner.migrate_up()

        # DB file was created by the connection, but no tables inside.
        assert "_schema_version" not in _table_names(runner.db_path), (
            "Change B: _schema_version creation must roll back with the "
            "failed migration"
        )
        # And the read-only current_version still correctly reports 0.
        assert runner.current_version() == 0

    def test_failure_stops_subsequent_migrations(self, tmp_path):
        runner = _runner(tmp_path)
        _mk_migration(runner.migrations_dir, "001_a.sql", VALID_MIGRATION_SQL)
        _mk_migration(
            runner.migrations_dir, "002_bad.sql",
            "GARBAGE THAT WILL NOT PARSE;\n",
        )
        _mk_migration(runner.migrations_dir, "003_c.sql", VALID_MIGRATION_3_SQL)

        with pytest.raises(MigrationError, match="002.*failed"):
            runner.migrate_up()

        tables = _table_names(runner.db_path)
        assert "foo" in tables       # 001 was committed before 002 failed
        assert "baz" not in tables   # 003 was never attempted
        rows = _schema_version_rows(runner.db_path)
        assert [r[0] for r in rows] == [1]


# ==========================================================================
# Validation (Change A: forbidden transaction control + CREATE TRIGGER)
# ==========================================================================

class TestValidation:
    @pytest.mark.parametrize("forbidden", [
        "BEGIN;",
        "BEGIN TRANSACTION;",
        "COMMIT;",
        "ROLLBACK;",
        "SAVEPOINT sp1;",
        "RELEASE sp1;",
        "END;",
    ])
    def test_forbidden_tx_control_rejected(self, forbidden):
        sql = f"{forbidden}\nCREATE TABLE foo (x INTEGER);\n"
        with pytest.raises(MigrationError, match="forbidden transaction control"):
            _validate_migration_sql(_split_sql(sql))

    def test_create_trigger_rejected(self):
        sql = (
            "CREATE TRIGGER log_insert AFTER INSERT ON foo "
            "BEGIN INSERT INTO log VALUES (NEW.id); END;"
        )
        with pytest.raises(MigrationError, match="CREATE TRIGGER"):
            _validate_migration_sql(_split_sql(sql))

    @pytest.mark.parametrize("keyword", ["TEMP", "TEMPORARY"])
    def test_create_temp_trigger_rejected(self, keyword):
        sql = (
            f"CREATE {keyword} TRIGGER t AFTER INSERT ON foo "
            f"BEGIN SELECT 1; END;"
        )
        with pytest.raises(MigrationError, match="CREATE TRIGGER"):
            _validate_migration_sql(_split_sql(sql))

    def test_case_insensitive_rejection(self):
        sql = "begin;\nCREATE TABLE foo (x INT);\n"
        with pytest.raises(MigrationError, match="forbidden transaction control"):
            _validate_migration_sql(_split_sql(sql))

    def test_forbidden_keyword_after_leading_comment(self):
        """Leading comments must not hide a forbidden keyword from validation."""
        sql = (
            "-- important comment\n"
            "/* block comment */\n"
            "BEGIN;\n"
        )
        with pytest.raises(MigrationError, match="forbidden transaction control"):
            _validate_migration_sql(_split_sql(sql))

    def test_plain_ddl_accepted(self):
        sql = (
            "CREATE TABLE foo (x INTEGER);\n"
            "CREATE INDEX idx_foo_x ON foo(x);\n"
            "CREATE VIEW v AS SELECT x FROM foo;\n"
            "INSERT INTO foo VALUES (1);\n"
        )
        # Must not raise.
        _validate_migration_sql(_split_sql(sql))

    def test_runner_integration_rejects_forbidden(self, tmp_path):
        """migrate_up surfaces the validation error as MigrationError."""
        runner = _runner(tmp_path)
        _mk_migration(
            runner.migrations_dir, "001_bad.sql",
            "BEGIN;\nCREATE TABLE foo (x INT);\n",
        )
        with pytest.raises(MigrationError, match="forbidden transaction control"):
            runner.migrate_up()


# ==========================================================================
# _split_sql behavior
# ==========================================================================

class TestSplitSQL:
    def test_line_comments_absorbed_into_next_statement(self):
        sql = (
            "-- a line comment\n"
            "CREATE TABLE foo (x INT);\n"
        )
        stmts = _split_sql(sql)
        assert len(stmts) == 1
        assert "CREATE TABLE foo" in stmts[0]

    def test_block_comments_handled(self):
        sql = (
            "/* a block\n"
            "   comment spanning\n"
            "   three lines */\n"
            "CREATE TABLE foo (x INT);\n"
        )
        stmts = _split_sql(sql)
        assert len(stmts) == 1
        assert "CREATE TABLE foo" in stmts[0]

    def test_multiline_create_table(self):
        sql = (
            "CREATE TABLE foo (\n"
            "    id INTEGER PRIMARY KEY,\n"
            "    name TEXT NOT NULL,\n"
            "    value REAL DEFAULT 0.0\n"
            ");\n"
        )
        stmts = _split_sql(sql)
        assert len(stmts) == 1
        assert "CREATE TABLE foo" in stmts[0]
        assert "REAL DEFAULT 0.0" in stmts[0]

    def test_semicolon_inside_string_literal_is_not_a_terminator(self):
        sql = "INSERT INTO foo VALUES ('hello; world; again');\n"
        stmts = _split_sql(sql)
        assert len(stmts) == 1
        assert "hello; world; again" in stmts[0]

    def test_empty_script_returns_empty_list(self):
        assert _split_sql("") == []
        assert _split_sql("   \n\n   ") == []

    def test_multiple_statements_split_correctly(self):
        sql = (
            "CREATE TABLE a (x INT);\n"
            "CREATE TABLE b (y INT);\n"
            "INSERT INTO a VALUES (1);\n"
        )
        stmts = _split_sql(sql)
        assert len(stmts) == 3
