"""
Unit tests for ``os_organism.persistence.bootstrap``.

Test classes map onto the 6-state classification plus
the invariants added during the review round:

  test_check_classifies_the_db_state : every state, `ok`, versions and
                            recovery tell (Patch B: empty _schema_version with
                            expected > 0 is NEEDS_MIGRATION)
  TestDBEmpty            : Patch A, sqlite_% tables filtered
  TestRecoveryCommand    : recovery_command uses db_name, not db_path
  TestReadOnlyGuarantee  : no filesystem creation, no schema mutation
  TestCorruptDB          : sqlite3.DatabaseError propagates (not swallowed)
  TestResultContract     : BootstrapResult frozen
  TestStateEnum          : the closed state set
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from os_organism.persistence.bootstrap import (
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

_SETUPS = {
    "missing": lambda db: None,
    "empty": _make_empty_db,
    "tables_no_ver": _make_db_with_tables,
    "empty_schema_version": lambda db: _make_db_with_tables(db, with_schema_version=True),
    "at_v1": lambda db: _make_db_at_version(db, [1]),
    "at_v2": lambda db: _make_db_at_version(db, [1, 2]),
    "at_v5": lambda db: _make_db_at_version(db, [1, 2, 3, 4, 5]),
}

# One row per state: the DB as built, the expected version, the state, `ok`
# (True iff OK), the current version, and the recovery command's tell (None =
# no mechanical recovery). Patch B: an empty `_schema_version` with expected > 0
# is NEEDS_MIGRATION, not NEEDS_ADOPTION.
_STATES = [
    ("missing", 1, BootstrapState.DB_MISSING, False, None, "migrate up --db registry"),
    ("empty", 1, BootstrapState.DB_EMPTY, False, None, "migrate up --db registry"),
    ("tables_no_ver", 3, BootstrapState.NEEDS_ADOPTION, False, None, "adopt --db registry --as-version 3"),
    ("at_v2", 2, BootstrapState.OK, True, 2, None),
    ("at_v1", 3, BootstrapState.NEEDS_MIGRATION, False, 1, "migrate up --db registry"),
    ("at_v5", 3, BootstrapState.CODE_TOO_OLD, False, 5, None),
    ("empty_schema_version", 0, BootstrapState.OK, True, 0, None),
    ("empty_schema_version", 1, BootstrapState.NEEDS_MIGRATION, False, 0, "migrate up --db registry"),
]


@pytest.mark.parametrize(("setup", "expected_version", "state", "ok", "current", "recovery"), _STATES)
def test_check_classifies_the_db_state(tmp_path, setup, expected_version, state, ok, current, recovery):
    db_path = tmp_path / f"{setup}.db"
    _SETUPS[setup](db_path)

    result = check(db_path, expected_version=expected_version, db_name="registry")

    assert result.state is state
    assert result.ok is ok
    assert result.current_version == current
    assert result.expected_version == expected_version
    if recovery is None:
        assert result.recovery_command is None
    else:
        assert recovery in result.recovery_command


class TestDBEmpty:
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
# Recovery command formatting
# ==========================================================================

class TestRecoveryCommand:
    @pytest.mark.tier_b
    def test_db_missing_recovery_has_exact_form(self, tmp_path):
        db_path = tmp_path / "missing.db"
        result = check(db_path, expected_version=1, db_name="governance")

        assert result.recovery_command == (
            "python -m os_organism.persistence migrate up --db governance"
        )

    @pytest.mark.tier_b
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
        caller to handle.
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
    @pytest.mark.tier_b
    def test_result_is_frozen(self, tmp_path):
        db_path = tmp_path / "missing.db"
        result = check(db_path, expected_version=1, db_name="registry")

        with pytest.raises((FrozenInstanceError, AttributeError)):
            result.ok = True  # type: ignore[misc]

# ==========================================================================
# BootstrapState enum semantics
# ==========================================================================

class TestStateEnum:
    @pytest.mark.tier_b
    def test_state_completeness(self):
        """All 6 states plus OK are present."""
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
