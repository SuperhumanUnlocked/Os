# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Check Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_bootstrap.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for bootstrap.check: 6-state table, read-only, recovery commands, corrupt DB, result contract."
# DocID: "a1b2c3d4e5f67890123456789abc1003"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Unit tests for ``Gepetto.persistence.bootstrap``.

Test classes map onto the 6-state classification from Concept §3.6 plus
the invariants added during the AP-4 review round:

  TestDBMissing          : state 1 (missing file, read-only guarantee)
  TestDBEmpty            : state 2 (empty DB, incl. Patch A: sqlite_% filter)
  TestNeedsAdoption      : state 3 (tables but no _schema_version)
  TestVersionComparison  : states 4/5/6 + empty-_schema_version edge case
                            (Patch B: NEEDS_MIGRATION, not NEEDS_ADOPTION)
  TestRecoveryCommand    : recovery_command uses db_name, not db_path
  TestReadOnlyGuarantee  : no filesystem creation, no schema mutation
  TestCorruptDB          : sqlite3.DatabaseError propagates (not swallowed)
  TestResultContract     : BootstrapResult frozen + ok field consistency
  TestStateEnum          : StrEnum semantics
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from Gepetto.persistence.bootstrap import (
    BootstrapResult,
    BootstrapState,
    check,
)

# ==========================================================================
# Helpers
# ==========================================================================


def _make_empty_db(db_path: Path) -> None:
    """Create a valid SQLite DB that contains no user tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        # Touching the schema forces the file to be properly initialized.
        conn.execute("SELECT 1").fetchone()


def _make_db_with_tables(
    db_path: Path, *, with_schema_version: bool = False
) -> None:
    """Create DB with two user tables. Optionally add empty _schema_version."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("CREATE TABLE models (model_id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE runtime_instances (id TEXT PRIMARY KEY)")
        if with_schema_version:
            conn.execute(
                "CREATE TABLE _schema_version ("
                "  version INTEGER PRIMARY KEY,"
                "  applied_at TEXT NOT NULL,"
                "  description TEXT NOT NULL"
                ")"
            )
        conn.commit()


def _make_db_at_version(db_path: Path, versions: list[int]) -> None:
    """Create DB with user tables + _schema_version populated."""
    _make_db_with_tables(db_path, with_schema_version=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        for v in versions:
            conn.execute(
                "INSERT INTO _schema_version VALUES (?, ?, ?)",
                (v, "2026-04-22T00:00:00+00:00", f"migration_{v}"),
            )
        conn.commit()


def _table_names(db_path: Path) -> set[str]:
    """Return all table names in DB (including SQLite internals)."""
    with closing(sqlite3.connect(str(db_path))) as conn:
        return {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table'"
            )
        }


# ==========================================================================
# State 1 — DB file missing
# ==========================================================================

class TestDBMissing:
    def test_missing_db_returns_db_missing_state(self, tmp_path):
        db_path = tmp_path / "does_not_exist.db"
        assert not db_path.exists()

        result = check(db_path, expected_version=1, db_name="registry")

        assert result.state is BootstrapState.DB_MISSING
        assert result.ok is False
        assert result.current_version is None
        assert result.expected_version == 1
        # Read-only filesystem guarantee
        assert not db_path.exists(), "check() must not create the DB file"


# ==========================================================================
# State 2 — DB empty (incl. Patch A: sqlite_ internal tables filtered)
# ==========================================================================

class TestDBEmpty:
    def test_empty_db_returns_db_empty(self, tmp_path):
        db_path = tmp_path / "empty.db"
        _make_empty_db(db_path)

        result = check(db_path, expected_version=1, db_name="registry")

        assert result.state is BootstrapState.DB_EMPTY
        assert result.ok is False
        assert result.current_version is None

    def test_db_with_only_sqlite_sequence_returns_db_empty(self, tmp_path):
        """Patch A: sqlite_sequence (AUTOINCREMENT artifact) must not count
        as a user table."""
        db_path = tmp_path / "autoinc_dropped.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "CREATE TABLE _tmp (id INTEGER PRIMARY KEY AUTOINCREMENT)"
            )
            conn.execute("INSERT INTO _tmp DEFAULT VALUES")
            conn.execute("DROP TABLE _tmp")
            conn.commit()

        tables = _table_names(db_path)
        if "sqlite_sequence" not in tables:
            pytest.skip(
                "This SQLite build removes sqlite_sequence after DROP; "
                "cannot exercise the Patch A filter via this scenario."
            )
        assert all(n.startswith("sqlite_") for n in tables), (
            f"setup problem: unexpected user tables present: {tables}"
        )

        result = check(db_path, expected_version=1, db_name="registry")

        assert result.state is BootstrapState.DB_EMPTY, (
            f"sqlite_sequence alone must not trigger NEEDS_ADOPTION; "
            f"got state={result.state}"
        )


# ==========================================================================
# State 3 — Tables exist but _schema_version missing
# ==========================================================================

class TestNeedsAdoption:
    def test_tables_without_schema_version_returns_needs_adoption(self, tmp_path):
        db_path = tmp_path / "legacy.db"
        _make_db_with_tables(db_path)

        result = check(db_path, expected_version=1, db_name="registry")

        assert result.state is BootstrapState.NEEDS_ADOPTION
        assert result.ok is False
        assert result.current_version is None

    def test_needs_adoption_recovery_includes_as_version(self, tmp_path):
        db_path = tmp_path / "legacy.db"
        _make_db_with_tables(db_path)

        result = check(db_path, expected_version=3, db_name="registry")

        assert "adopt --db registry" in result.recovery_command
        assert "--as-version 3" in result.recovery_command


# ==========================================================================
# States 4-6 — Version comparison + Patch B (empty _schema_version edge)
# ==========================================================================

class TestVersionComparison:
    def test_version_equal_expected_returns_ok(self, tmp_path):
        db_path = tmp_path / "at_v2.db"
        _make_db_at_version(db_path, [1, 2])

        result = check(db_path, expected_version=2, db_name="registry")

        assert result.state is BootstrapState.OK
        assert result.ok is True
        assert result.current_version == 2
        assert result.recovery_command is None

    def test_version_below_expected_returns_needs_migration(self, tmp_path):
        db_path = tmp_path / "at_v1.db"
        _make_db_at_version(db_path, [1])

        result = check(db_path, expected_version=3, db_name="registry")

        assert result.state is BootstrapState.NEEDS_MIGRATION
        assert result.ok is False
        assert result.current_version == 1
        assert result.expected_version == 3
        assert "migrate up --db registry" in result.recovery_command

    def test_version_above_expected_returns_code_too_old(self, tmp_path):
        db_path = tmp_path / "at_v5.db"
        _make_db_at_version(db_path, [1, 2, 3, 4, 5])

        result = check(db_path, expected_version=3, db_name="registry")

        assert result.state is BootstrapState.CODE_TOO_OLD
        assert result.ok is False
        assert result.current_version == 5
        assert result.recovery_command is None, (
            "CODE_TOO_OLD has no mechanical recovery — must be None"
        )

    def test_empty_schema_version_with_expected_zero_returns_ok(self, tmp_path):
        """Edge: MAX(version) on empty table is NULL -> 0. expected=0 -> OK."""
        db_path = tmp_path / "fresh.db"
        _make_db_with_tables(db_path, with_schema_version=True)

        result = check(db_path, expected_version=0, db_name="registry")

        assert result.state is BootstrapState.OK
        assert result.current_version == 0

    def test_empty_schema_version_with_expected_positive_returns_needs_migration(
        self, tmp_path
    ):
        """Patch B: empty _schema_version + expected>0 -> NEEDS_MIGRATION
        (not NEEDS_ADOPTION — the table exists, just has no rows)."""
        db_path = tmp_path / "fresh_but_empty.db"
        _make_db_with_tables(db_path, with_schema_version=True)

        result = check(db_path, expected_version=1, db_name="registry")

        assert result.state is BootstrapState.NEEDS_MIGRATION
        assert result.current_version == 0
        assert result.expected_version == 1


# ==========================================================================
# Recovery command formatting
# ==========================================================================

class TestRecoveryCommand:
    def test_db_missing_recovery_has_exact_form(self, tmp_path):
        db_path = tmp_path / "missing.db"
        result = check(db_path, expected_version=1, db_name="governance")

        assert result.recovery_command == (
            "python -m Gepetto.persistence migrate up --db governance"
        )

    def test_recovery_uses_db_name_not_db_path(self, tmp_path):
        """Recovery command must reference the symbolic db_name only."""
        db_path = tmp_path / "some" / "nested" / "specific_path.db"
        result = check(db_path, expected_version=1, db_name="registry")

        assert str(db_path) not in result.recovery_command
        assert "specific_path" not in result.recovery_command
        assert "--db registry" in result.recovery_command


# ==========================================================================
# Read-only guarantee
# ==========================================================================

class TestReadOnlyGuarantee:
    def test_missing_db_stays_missing(self, tmp_path):
        db_path = tmp_path / "never_created.db"
        check(db_path, expected_version=1, db_name="registry")
        assert not db_path.exists()
        # Parent directory also untouched.
        assert not db_path.parent.exists() or not any(
            db_path.parent.iterdir()
        )

    def test_pre_framework_db_schema_unchanged(self, tmp_path):
        """Calling check() on a NEEDS_ADOPTION DB must not add _schema_version
        or modify any existing table."""
        db_path = tmp_path / "legacy.db"
        _make_db_with_tables(db_path)

        before = _table_names(db_path)
        assert "_schema_version" not in before

        result = check(db_path, expected_version=1, db_name="registry")
        assert result.state is BootstrapState.NEEDS_ADOPTION

        after = _table_names(db_path)
        assert after == before, (
            f"check() must not mutate the DB. "
            f"Added: {after - before}. Removed: {before - after}"
        )


# ==========================================================================
# Corrupt DB handling
# ==========================================================================

class TestCorruptDB:
    def test_non_sqlite_file_propagates_database_error(self, tmp_path):
        """File exists but is not a valid SQLite DB.

        Outside the 6-state table; bootstrap deliberately does not invent
        a 7th classification. The sqlite3.DatabaseError propagates for the
        caller (CLI in AP-7) to handle.
        """
        db_path = tmp_path / "corrupt.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b"This is not a SQLite database" + b"\x00" * 200)

        with pytest.raises(sqlite3.DatabaseError):
            check(db_path, expected_version=1, db_name="registry")


# ==========================================================================
# BootstrapResult contract
# ==========================================================================

class TestResultContract:
    def test_result_is_frozen(self, tmp_path):
        db_path = tmp_path / "missing.db"
        result = check(db_path, expected_version=1, db_name="registry")

        with pytest.raises((FrozenInstanceError, AttributeError)):
            result.ok = True  # type: ignore[misc]

    @pytest.mark.parametrize("setup,expected_state,expected_ok", [
        ("missing",          BootstrapState.DB_MISSING,     False),
        ("empty",            BootstrapState.DB_EMPTY,       False),
        ("tables_no_ver",    BootstrapState.NEEDS_ADOPTION, False),
        ("at_v1",            BootstrapState.NEEDS_MIGRATION, False),
        ("at_v3",            BootstrapState.OK,             True),
        ("at_v5",            BootstrapState.CODE_TOO_OLD,   False),
    ])
    def test_ok_field_matches_state_across_all_outcomes(
        self, tmp_path, setup, expected_state, expected_ok
    ):
        db_path = tmp_path / f"{setup}.db"
        if setup == "missing":
            pass  # leave file missing
        elif setup == "empty":
            _make_empty_db(db_path)
        elif setup == "tables_no_ver":
            _make_db_with_tables(db_path)
        elif setup == "at_v1":
            _make_db_at_version(db_path, [1])
        elif setup == "at_v3":
            _make_db_at_version(db_path, [1, 2, 3])
        elif setup == "at_v5":
            _make_db_at_version(db_path, [1, 2, 3, 4, 5])

        result = check(db_path, expected_version=3, db_name="registry")

        assert result.state is expected_state
        assert result.ok is expected_ok
        # Consistency invariant: ok is True iff state == OK.
        assert result.ok == (result.state is BootstrapState.OK)

    def test_expected_version_is_preserved(self, tmp_path):
        db_path = tmp_path / "missing.db"
        result = check(db_path, expected_version=42, db_name="registry")
        assert result.expected_version == 42

    def test_db_name_is_preserved(self, tmp_path):
        db_path = tmp_path / "missing.db"
        result = check(db_path, expected_version=1, db_name="custom_name")
        assert result.db_name == "custom_name"


# ==========================================================================
# BootstrapState enum semantics
# ==========================================================================

class TestStateEnum:
    def test_state_is_str_enum(self):
        """StrEnum members are simultaneously enum values and strings."""
        assert BootstrapState.OK == "ok"
        assert isinstance(BootstrapState.DB_MISSING, str)
        # Identity via `is` must still work for enum members.
        assert BootstrapState.OK is BootstrapState.OK

    def test_state_values_unique(self):
        values = [s.value for s in BootstrapState]
        assert len(values) == len(set(values))

    def test_state_completeness(self):
        """All 6 states from Concept §3.6 plus OK are present."""
        expected = {
            "ok",
            "db_missing",
            "db_empty",
            "needs_adoption",
            "needs_migration",
            "code_too_old",
        }
        actual = {s.value for s in BootstrapState}
        assert actual == expected
