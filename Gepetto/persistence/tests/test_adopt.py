# ---
# Header_Standard: "V1.4"
# Title: "Adopt Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_adopt.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for adopt: pre-checks, refusal, fingerprint, schema filter, normalization, idempotency."
# DocID: "a1b2c3d4e5f67890123456789abc1004"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Unit tests for ``Gepetto.persistence.adopt``.

Test classes:

  TestPreChecks        : DB missing, migration version missing, empty dir
  TestRefusalLayer     : already-adopted refusal + when NOT to refuse
  TestFingerprintLayer : matching / missing / extra / column-diff / index-diff
  TestSuccessPath      : row written, legacy _schema_meta ignored,
                         bootstrap reports OK, AdoptResult fields
  TestSchemaFilter     : sqlite_% and _% exclusion from comparison
  TestNormalization    : whitespace/semicolon tolerated, real diffs rejected
  TestIdempotency      : second adopt raises AdoptAlreadyError
  TestMultiVersion     : as_version>1 correctly aggregates migrations
  TestAtomicity        : _record_adoption rolls back DDL + INSERT together
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence.adopt import (
    AdoptAlreadyError,
    AdoptError,
    AdoptFingerprintError,
    AdoptResult,
    adopt,
)
from Gepetto.persistence.bootstrap import BootstrapState, check

# ==========================================================================
# Helpers
# ==========================================================================

# Standard domain schema used by most tests. Matches what a future
# 001_initial_schema.sql might look like for the EC registry.
DOMAIN_SCHEMA_SQL = """\
CREATE TABLE models (
    model_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL
);
CREATE TABLE runtime_instances (
    runtime_profile_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL REFERENCES models(model_id)
);
CREATE INDEX idx_ri_model ON runtime_instances(model_id);
"""


def _write_migration(migrations_dir: Path, name: str, sql: str) -> Path:
    migrations_dir.mkdir(parents=True, exist_ok=True)
    p = migrations_dir / name
    p.write_text(sql, encoding="utf-8")
    return p


def _setup_standard_migrations(tmp_path: Path) -> Path:
    """Create migrations_dir with the standard 001_initial_schema."""
    migrations_dir = tmp_path / "migrations"
    _write_migration(migrations_dir, "001_initial_schema.sql", DOMAIN_SCHEMA_SQL)
    return migrations_dir


def _create_live_db(db_path: Path, sql: str) -> None:
    """Create a DB by directly applying SQL (simulates a pre-framework DB)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(sql)


def _table_names(db_path: Path) -> set[str]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table'"
            )
        }


def _schema_version_rows(db_path: Path) -> list[tuple]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        if conn.execute(
            "SELECT 1 FROM sqlite_schema "
            "WHERE type='table' AND name='_schema_version'"
        ).fetchone() is None:
            return []
        return conn.execute(
            "SELECT version, applied_at, description "
            "FROM _schema_version ORDER BY version"
        ).fetchall()


# ==========================================================================
# Pre-checks
# ==========================================================================

class TestPreChecks:
    def test_missing_db_raises_adopt_error(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        with pytest.raises(AdoptError, match="does not exist"):
            adopt(
                tmp_path / "nope.db",
                as_version=1,
                migrations_dir=migrations_dir,
            )

    def test_missing_migration_version_raises_adopt_error(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)
        with pytest.raises(AdoptError, match="No migration found for version 99"):
            adopt(db_path, as_version=99, migrations_dir=migrations_dir)

    def test_empty_migrations_dir_raises_adopt_error(self, tmp_path):
        migrations_dir = tmp_path / "migrations"
        migrations_dir.mkdir()
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)
        with pytest.raises(AdoptError, match="No migration found"):
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)


# ==========================================================================
# Refusal Layer
# ==========================================================================

class TestRefusalLayer:
    def test_refuses_when_schema_version_has_rows(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        # First adoption succeeds.
        adopt(db_path, as_version=1, migrations_dir=migrations_dir)

        # Second adoption refuses.
        with pytest.raises(
            AdoptAlreadyError, match="already under framework control"
        ):
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)

    def test_does_not_refuse_when_schema_version_exists_but_empty(
        self, tmp_path
    ):
        """Empty ``_schema_version`` is not "adopted" — proceeds to fingerprint."""
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        sv_plus_domain = DOMAIN_SCHEMA_SQL + """
CREATE TABLE _schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);
"""
        _create_live_db(db_path, sv_plus_domain)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1

    def test_does_not_refuse_when_no_schema_version_table(self, tmp_path):
        """Pre-framework DB (no ``_schema_version`` table at all) adopts cleanly."""
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1


# ==========================================================================
# Fingerprint Layer
# ==========================================================================

class TestFingerprintLayer:
    def test_matching_schema_succeeds(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1

    def test_missing_table_triggers_fingerprint_error(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        # Only one of the two expected tables.
        _create_live_db(
            db_path,
            "CREATE TABLE models ("
            "  model_id TEXT PRIMARY KEY, "
            "  display_name TEXT NOT NULL"
            ");",
        )

        with pytest.raises(AdoptFingerprintError) as exc_info:
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)

        assert "runtime_instances" in exc_info.value.diff
        assert exc_info.value.diff.startswith("---") or \
               "---" in exc_info.value.diff  # unified diff header

    def test_extra_table_triggers_fingerprint_error(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(
            db_path,
            DOMAIN_SCHEMA_SQL + "\nCREATE TABLE bogus (x INTEGER);\n",
        )

        with pytest.raises(AdoptFingerprintError) as exc_info:
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert "bogus" in exc_info.value.diff

    def test_different_column_triggers_fingerprint_error(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        different_sql = """\
CREATE TABLE models (
    model_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    extra_column INTEGER
);
CREATE TABLE runtime_instances (
    runtime_profile_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL REFERENCES models(model_id)
);
CREATE INDEX idx_ri_model ON runtime_instances(model_id);
"""
        _create_live_db(db_path, different_sql)

        with pytest.raises(AdoptFingerprintError) as exc_info:
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert "extra_column" in exc_info.value.diff

    def test_different_index_triggers_fingerprint_error(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        different_sql = DOMAIN_SCHEMA_SQL.replace(
            "idx_ri_model", "idx_ri_model_wrong_name"
        )
        _create_live_db(db_path, different_sql)

        with pytest.raises(AdoptFingerprintError) as exc_info:
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert (
            "idx_ri_model" in exc_info.value.diff
            or "idx_ri_model_wrong_name" in exc_info.value.diff
        )


# ==========================================================================
# Success Path
# ==========================================================================

class TestSuccessPath:
    def test_writes_single_schema_version_row(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        adopt(db_path, as_version=1, migrations_dir=migrations_dir)

        rows = _schema_version_rows(db_path)
        assert len(rows) == 1
        version, applied_at, description = rows[0]
        assert version == 1
        assert description == "initial_schema"
        assert applied_at  # ISO timestamp, non-empty

    def test_legacy_schema_meta_excluded_from_fingerprint(self, tmp_path):
        """DQ-1 resolution: _schema_meta (legacy) is excluded, adoption succeeds,
        legacy table stays untouched."""
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        with_legacy = DOMAIN_SCHEMA_SQL + """
CREATE TABLE _schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT INTO _schema_meta (key, value) VALUES ('schema_version', '1');
"""
        _create_live_db(db_path, with_legacy)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1

        # Legacy table persists (adoption never deletes).
        tables = _table_names(db_path)
        assert "_schema_meta" in tables
        assert "_schema_version" in tables

        # Legacy row preserved.
        with closing(sqlite3.connect(str(db_path))) as conn:
            row = conn.execute(
                "SELECT value FROM _schema_meta WHERE key='schema_version'"
            ).fetchone()
        assert row == ("1",)

    def test_bootstrap_reports_ok_after_adoption(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        adopt(
            db_path,
            as_version=1,
            migrations_dir=migrations_dir,
            db_name="registry",
        )

        result = check(db_path, expected_version=1, db_name="registry")
        assert result.state is BootstrapState.OK
        assert result.current_version == 1

    def test_returns_adopt_result_with_correct_fields(self, tmp_path):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)

        assert isinstance(result, AdoptResult)
        assert result.db_path == db_path
        assert result.adopted_version == 1
        assert result.description == "initial_schema"


# ==========================================================================
# Schema Filter (DQ-1 Variant A)
# ==========================================================================

class TestSchemaFilter:
    def test_sqlite_sequence_filtered_from_comparison(self, tmp_path):
        """AUTOINCREMENT creates sqlite_sequence; it must be excluded from
        the fingerprint on both sides."""
        migrations_dir = tmp_path / "migrations"
        autoinc_sql = """\
CREATE TABLE things (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL
);
"""
        _write_migration(migrations_dir, "001_autoinc.sql", autoinc_sql)

        db_path = tmp_path / "live.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.executescript(autoinc_sql)
            conn.execute("INSERT INTO things (name) VALUES ('x')")
            conn.commit()

        # Setup precondition: sqlite_sequence present in live DB.
        assert "sqlite_sequence" in _table_names(db_path)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1

    def test_underscore_prefix_framework_tables_filtered(self, tmp_path):
        """Any ``_*`` named table in the live DB (legacy framework or
        manually-added) is excluded from fingerprint comparison."""
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(
            db_path,
            DOMAIN_SCHEMA_SQL + "CREATE TABLE _custom_metadata (k TEXT);\n",
        )

        # Should adopt successfully — _custom_metadata is filtered out.
        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1


# ==========================================================================
# Normalization
# ==========================================================================

class TestNormalization:
    def test_whitespace_differences_tolerated(self, tmp_path):
        migrations_dir = tmp_path / "migrations"
        multiline = """\
CREATE TABLE  models   (
    model_id      TEXT    PRIMARY KEY,
    display_name  TEXT    NOT NULL
);
"""
        _write_migration(migrations_dir, "001_ws.sql", multiline)

        db_path = tmp_path / "live.db"
        # Same structure, different whitespace.
        single_line = (
            "CREATE TABLE models ("
            "model_id TEXT PRIMARY KEY, "
            "display_name TEXT NOT NULL"
            ");"
        )
        _create_live_db(db_path, single_line)

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1

    def test_trailing_semicolon_differences_tolerated(self, tmp_path):
        migrations_dir = tmp_path / "migrations"
        _write_migration(
            migrations_dir,
            "001_nosemi.sql",
            "CREATE TABLE foo (x INTEGER);\n",
        )

        db_path = tmp_path / "live.db"
        # Live DB was hand-created without trailing semicolon.
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute("CREATE TABLE foo (x INTEGER)")
            conn.commit()

        result = adopt(db_path, as_version=1, migrations_dir=migrations_dir)
        assert result.adopted_version == 1

    def test_real_structural_difference_still_fails(self, tmp_path):
        """Whitespace normalization does NOT hide real schema drift."""
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        wrong_sql = """\
CREATE TABLE models (
    model_id TEXT PRIMARY KEY,
    wrong_name TEXT NOT NULL
);
CREATE TABLE runtime_instances (
    runtime_profile_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL REFERENCES models(model_id)
);
CREATE INDEX idx_ri_model ON runtime_instances(model_id);
"""
        _create_live_db(db_path, wrong_sql)

        with pytest.raises(AdoptFingerprintError):
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)


# ==========================================================================
# Idempotency / Double-Adopt Protection
# ==========================================================================

class TestIdempotency:
    def test_second_adopt_raises_already_and_does_not_duplicate_row(
        self, tmp_path
    ):
        migrations_dir = _setup_standard_migrations(tmp_path)
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)

        adopt(db_path, as_version=1, migrations_dir=migrations_dir)

        with pytest.raises(AdoptAlreadyError):
            adopt(db_path, as_version=1, migrations_dir=migrations_dir)

        rows = _schema_version_rows(db_path)
        assert len(rows) == 1, (
            "second adopt must not have inserted a second row"
        )


# ==========================================================================
# Multi-Version Adoption
# ==========================================================================

class TestMultiVersion:
    def test_adopt_as_version_2_aggregates_both_migrations(self, tmp_path):
        """Adopting at version 2 requires expected schema = migrations 1+2."""
        migrations_dir = tmp_path / "migrations"
        _write_migration(
            migrations_dir,
            "001_base.sql",
            "CREATE TABLE foo (x INTEGER);\n",
        )
        _write_migration(
            migrations_dir,
            "002_add_bar.sql",
            "CREATE TABLE bar (y INTEGER);\n",
        )

        db_path = tmp_path / "live.db"
        # Live DB has both tables (as if both migrations were applied).
        _create_live_db(
            db_path,
            "CREATE TABLE foo (x INTEGER);\n"
            "CREATE TABLE bar (y INTEGER);\n",
        )

        result = adopt(db_path, as_version=2, migrations_dir=migrations_dir)
        assert result.adopted_version == 2
        assert result.description == "add_bar"

        # Verify _schema_version has one row for v2 (adoption records only
        # the target version, not the intermediate ones).
        rows = _schema_version_rows(db_path)
        assert len(rows) == 1
        assert rows[0][0] == 2


class TestAtomicity:
    """Regression: ``_record_adoption`` rolls back atomically on failure.

    Before FIX-1 the function opened a default-isolation connection and
    issued ``CREATE TABLE IF NOT EXISTS`` followed by ``INSERT`` and
    ``conn.commit()``. If the INSERT (or anything between it and the
    commit) failed, the CREATE TABLE had already been executed outside
    an explicit transaction and persisted — leaving an empty
    ``_schema_version`` table behind. That orphan table then confuses
    downstream bootstrap logic.

    FIX-1 wraps DDL + INSERT in an explicit ``BEGIN``/``COMMIT``, with
    ``ROLLBACK`` in the exception path — mirroring
    ``runner._apply_one`` (Patch B from AP-3).
    """

    def test_record_adoption_rolls_back_ddl_when_insert_fails(
        self, tmp_path, monkeypatch
    ):
        """DDL must be rolled back when INSERT-parameter prep raises.

        Forces ``_now_iso`` to raise. Python evaluates arguments to
        ``conn.execute`` before dispatching the INSERT, so the exception
        fires after ``BEGIN`` and after ``CREATE TABLE IF NOT EXISTS``
        but before the INSERT reaches SQLite. The exception path must
        issue ROLLBACK, which discards the CREATE TABLE as well.
        """
        from Gepetto.persistence import adopt as adopt_module
        from Gepetto.persistence.runner import MigrationRunner

        # Pre-framework DB: domain tables only, no _schema_version.
        db_path = tmp_path / "live.db"
        _create_live_db(db_path, DOMAIN_SCHEMA_SQL)
        assert "_schema_version" not in _table_names(db_path)

        # Migration object with matching schema and version=1.
        migrations_dir = tmp_path / "migrations"
        _write_migration(migrations_dir, "001_base.sql", DOMAIN_SCHEMA_SQL)
        migration = MigrationRunner(
            db_path, migrations_dir
        ).discover_migrations()[0]

        def _boom() -> str:
            raise RuntimeError("forced failure mid-record")

        monkeypatch.setattr(adopt_module, "_now_iso", _boom)

        with pytest.raises(RuntimeError, match="forced failure"):
            adopt_module._record_adoption(db_path, migration)

        # Both the CREATE TABLE and the (never-executed) INSERT were
        # inside the explicit transaction; ROLLBACK discards both.
        assert "_schema_version" not in _table_names(db_path)

    def test_record_adoption_preserves_existing_rows_on_pk_collision(
        self, tmp_path
    ):
        """A sqlite-side INSERT failure must not corrupt prior state.

        This exercises a different failure mode than the previous test:
        the INSERT actually reaches SQLite and fails there (primary-key
        collision). The transaction wrapper must still roll back cleanly.

        Note: this unit test calls the private ``_record_adoption``
        directly. The public ``adopt()`` would refuse earlier via
        ``_refuse_if_already_adopted``; that refusal is covered by
        ``TestRefusalLayer``. Here we verify the atomicity contract of
        the record-write itself.
        """
        from Gepetto.persistence import adopt as adopt_module
        from Gepetto.persistence.runner import MigrationRunner

        # DB already has _schema_version with one row.
        db_path = tmp_path / "live.db"
        _create_live_db(
            db_path,
            DOMAIN_SCHEMA_SQL
            + "CREATE TABLE _schema_version ("
            + "    version INTEGER PRIMARY KEY,"
            + "    applied_at TEXT NOT NULL,"
            + "    description TEXT NOT NULL);"
            + "INSERT INTO _schema_version "
            + "VALUES (1, '2026-01-01T00:00:00+00:00', 'pre-existing');",
        )

        migrations_dir = tmp_path / "migrations"
        _write_migration(migrations_dir, "001_base.sql", DOMAIN_SCHEMA_SQL)
        migration = MigrationRunner(
            db_path, migrations_dir
        ).discover_migrations()[0]

        # Attempting to record version=1 again collides on the primary key.
        with pytest.raises(sqlite3.IntegrityError):
            adopt_module._record_adoption(db_path, migration)

        # Original row must remain untouched.
        rows = _schema_version_rows(db_path)
        assert len(rows) == 1
        assert rows[0][0] == 1
        assert rows[0][2] == "pre-existing"
