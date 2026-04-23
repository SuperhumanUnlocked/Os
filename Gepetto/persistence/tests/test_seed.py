# ---
# Header_Standard: "V1.4"
# Title: "Seed Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_seed.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for seed.apply_seeds: pre-checks, version, non-empty, atomicity, validation."
# DocID: "a1b2c3d4e5f67890123456789abc1006"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Unit tests for ``Gepetto.persistence.seed``.

Test classes:

  TestPreChecks               : missing DB, missing seeds_dir, empty dir
  TestVersionCheck            : matching / below / above / no-version
  TestNonEmptyRefusal         : empty OK, non-empty refuses, force bypass
  TestFrameworkTableExclusion : _schema_version filtered; _schema_meta NOT
                                 filtered (intentional, no blanket _* rule)
  TestDiscovery               : sort order, malformed, duplicate, non-sql
  TestAtomicity               : all-success, mid-run rollback,
                                 validation-failure blocks all DB writes
  TestValidation              : BEGIN / CREATE TRIGGER rejected in seeds
  TestReturnValue             : filenames returned in applied order
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import (
    SeedError,
    SeedNonEmptyError,
    SeedVersionMismatchError,
    apply_seeds,
)

# ==========================================================================
# Helpers
# ==========================================================================

DOMAIN_SCHEMA_SQL = """\
CREATE TABLE clients (
    client_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL
);
CREATE TABLE permissions (
    client_id TEXT NOT NULL,
    perm TEXT NOT NULL,
    PRIMARY KEY (client_id, perm)
);
"""


def _setup_db_at_v1(tmp_path: Path) -> tuple[Path, Path]:
    """Create DB migrated to v1 with domain schema, plus empty seeds dir.

    Returns ``(db_path, seeds_dir)``.
    """
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    (migrations_dir / "001_schema.sql").write_text(
        DOMAIN_SCHEMA_SQL, encoding="utf-8"
    )

    db_path = tmp_path / "data" / "registry.db"
    MigrationRunner(db_path, migrations_dir).migrate_up()

    seeds_dir = tmp_path / "seeds"
    seeds_dir.mkdir()
    return db_path, seeds_dir


def _setup_db_at_v2(tmp_path: Path) -> tuple[Path, Path]:
    """Create DB migrated to v2 (two migrations applied)."""
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    (migrations_dir / "001_schema.sql").write_text(
        DOMAIN_SCHEMA_SQL, encoding="utf-8"
    )
    (migrations_dir / "002_add_notes.sql").write_text(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT);",
        encoding="utf-8",
    )

    db_path = tmp_path / "data" / "registry.db"
    MigrationRunner(db_path, migrations_dir).migrate_up()

    seeds_dir = tmp_path / "seeds"
    seeds_dir.mkdir()
    return db_path, seeds_dir


def _setup_pre_framework_db(tmp_path: Path) -> tuple[Path, Path]:
    """Create a DB with domain tables but no ``_schema_version`` table."""
    db_path = tmp_path / "data" / "registry.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(DOMAIN_SCHEMA_SQL)
    seeds_dir = tmp_path / "seeds"
    seeds_dir.mkdir()
    return db_path, seeds_dir


def _write_seed(seeds_dir: Path, name: str, sql: str) -> Path:
    seeds_dir.mkdir(parents=True, exist_ok=True)
    p = seeds_dir / name
    p.write_text(sql, encoding="utf-8")
    return p


def _count(db_path: Path, table: str) -> int:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


# ==========================================================================
# Pre-checks
# ==========================================================================

class TestPreChecks:
    def test_missing_db_raises_seed_error(self, tmp_path):
        seeds_dir = tmp_path / "seeds"
        seeds_dir.mkdir()
        _write_seed(seeds_dir, "001_s.sql", "SELECT 1;")
        with pytest.raises(SeedError, match="does not exist"):
            apply_seeds(
                tmp_path / "missing.db",
                seeds_dir=seeds_dir,
                expected_version=1,
            )

    def test_missing_seeds_dir_raises_seed_error(self, tmp_path):
        db_path, _ = _setup_db_at_v1(tmp_path)
        with pytest.raises(SeedError, match="Seeds directory not found"):
            apply_seeds(
                db_path,
                seeds_dir=tmp_path / "does_not_exist",
                expected_version=1,
            )

    def test_empty_seeds_dir_returns_empty_list(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == []


# ==========================================================================
# Version check
# ==========================================================================

class TestVersionCheck:
    def test_matching_version_succeeds(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir,
            "001_init.sql",
            "INSERT INTO clients VALUES ('alice', 'Alice');",
        )
        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == ["001_init.sql"]

    def test_version_below_expected_raises(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(seeds_dir, "001_s.sql", "SELECT 1;")
        with pytest.raises(SeedVersionMismatchError, match="version 2"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=2
            )

    def test_version_above_expected_raises(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v2(tmp_path)
        _write_seed(seeds_dir, "001_s.sql", "SELECT 1;")
        with pytest.raises(SeedVersionMismatchError, match="version 1"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

    def test_db_without_schema_version_raises(self, tmp_path):
        """Pre-framework DB: bootstrap returns NEEDS_ADOPTION, seed refuses."""
        db_path, seeds_dir = _setup_pre_framework_db(tmp_path)
        _write_seed(seeds_dir, "001_s.sql", "SELECT 1;")
        with pytest.raises(SeedVersionMismatchError, match="needs_adoption"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )


# ==========================================================================
# Non-empty refusal + force bypass
# ==========================================================================

class TestNonEmptyRefusal:
    def test_empty_domain_tables_can_be_seeded(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir,
            "001_init.sql",
            "INSERT INTO clients VALUES ('a', 'A');",
        )
        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == ["001_init.sql"]
        assert _count(db_path, "clients") == 1

    def test_non_empty_domain_table_refuses(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        # Pre-populate a row.
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "INSERT INTO clients VALUES ('existing', 'X')"
            )
            conn.commit()
        _write_seed(
            seeds_dir,
            "001_init.sql",
            "INSERT INTO clients VALUES ('alice', 'Alice');",
        )
        with pytest.raises(SeedNonEmptyError, match=r"clients\(1 rows\)"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

    def test_force_bypasses_non_empty_refusal(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute("INSERT INTO clients VALUES ('existing', 'X')")
            conn.commit()
        _write_seed(
            seeds_dir,
            "001_init.sql",
            "INSERT INTO clients VALUES ('alice', 'Alice');",
        )

        result = apply_seeds(
            db_path,
            seeds_dir=seeds_dir,
            expected_version=1,
            force=True,
        )
        assert result == ["001_init.sql"]
        # Both rows present: force bypasses refusal only, no delete semantics.
        assert _count(db_path, "clients") == 2


# ==========================================================================
# Framework table exclusion — strict enumeration, no blanket _* rule
# ==========================================================================

class TestFrameworkTableExclusion:
    def test_schema_version_row_does_not_trigger_refusal(self, tmp_path):
        """_schema_version always has a row after migrate_up (version 1).
        That must not count as a non-empty domain table."""
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        # Verify _schema_version has exactly 1 row.
        with closing(sqlite3.connect(str(db_path))) as conn:
            sv_count = conn.execute(
                "SELECT COUNT(*) FROM _schema_version"
            ).fetchone()[0]
        assert sv_count == 1

        _write_seed(
            seeds_dir,
            "001_init.sql",
            "INSERT INTO clients VALUES ('a', 'A');",
        )

        # Should NOT refuse — _schema_version is explicitly excluded.
        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == ["001_init.sql"]

    def test_legacy_schema_meta_row_does_trigger_refusal(self, tmp_path):
        """Intentional: no blanket _* filter. ``_schema_meta`` is NOT an
        explicitly whitelisted framework table, so its rows count as
        non-empty domain data. Documented behavior."""
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        # Add a legacy _schema_meta table with a row.
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "CREATE TABLE _schema_meta ("
                "  key TEXT PRIMARY KEY, value TEXT NOT NULL"
                ")"
            )
            conn.execute(
                "INSERT INTO _schema_meta VALUES ('legacy', '1')"
            )
            conn.commit()

        _write_seed(seeds_dir, "001_s.sql", "SELECT 1;")

        with pytest.raises(SeedNonEmptyError, match="_schema_meta"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )


# ==========================================================================
# Discovery
# ==========================================================================

class TestDiscovery:
    def test_sorted_by_numeric_order(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        # Write out of order.
        _write_seed(
            seeds_dir, "003_third.sql",
            "INSERT INTO clients VALUES ('c', 'C');",
        )
        _write_seed(
            seeds_dir, "001_first.sql",
            "INSERT INTO clients VALUES ('a', 'A');",
        )
        _write_seed(
            seeds_dir, "002_second.sql",
            "INSERT INTO clients VALUES ('b', 'B');",
        )

        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == [
            "001_first.sql", "002_second.sql", "003_third.sql"
        ]

    @pytest.mark.parametrize("bad_name", [
        "1_foo.sql",
        "0001_foo.sql",
        "001foo.sql",
        "001_.sql",
        "001_bar-baz.sql",
    ])
    def test_malformed_filename_raises(self, tmp_path, bad_name):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(seeds_dir, bad_name, "SELECT 1;")
        with pytest.raises(SeedError, match="Malformed seed filename"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

    def test_duplicate_order_raises(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(seeds_dir, "001_a.sql", "SELECT 1;")
        _write_seed(seeds_dir, "001_b.sql", "SELECT 1;")
        with pytest.raises(SeedError, match="Duplicate seed order 1"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

    def test_ignores_non_sql_files(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir, "001_ok.sql",
            "INSERT INTO clients VALUES ('a', 'A');",
        )
        (seeds_dir / "README.txt").write_text("notes", encoding="utf-8")
        (seeds_dir / "data.json").write_text("{}", encoding="utf-8")

        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == ["001_ok.sql"]


# ==========================================================================
# Atomicity — single transaction across all seed files
# ==========================================================================

class TestAtomicity:
    def test_all_success_commits_everything(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir, "001_clients.sql",
            "INSERT INTO clients VALUES ('a', 'A');\n"
            "INSERT INTO clients VALUES ('b', 'B');\n",
        )
        _write_seed(
            seeds_dir, "002_perms.sql",
            "INSERT INTO permissions VALUES ('a', 'read');\n"
            "INSERT INTO permissions VALUES ('b', 'write');\n",
        )

        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == ["001_clients.sql", "002_perms.sql"]
        assert _count(db_path, "clients") == 2
        assert _count(db_path, "permissions") == 2

    def test_mid_run_failure_rolls_back_earlier_inserts(self, tmp_path):
        """Seed 1 succeeds, seed 2 has a PK-collision INSERT. Everything
        must be rolled back — including seed 1's inserts."""
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir, "001_first.sql",
            "INSERT INTO clients VALUES ('a', 'Alice');",
        )
        _write_seed(
            seeds_dir, "002_collides.sql",
            # Same PK 'a' — will fail on INSERT.
            "INSERT INTO clients VALUES ('a', 'DuplicatePK');",
        )

        with pytest.raises(SeedError, match="Seed run failed"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

        assert _count(db_path, "clients") == 0, (
            "Seed 1's insert must have been rolled back when seed 2 failed"
        )

    def test_validation_failure_fails_before_any_db_write(self, tmp_path):
        """Seed 2 contains a forbidden BEGIN statement. Validation runs
        BEFORE the write transaction opens, so seed 1 must never touch
        the DB even though its SQL is valid."""
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir, "001_valid.sql",
            "INSERT INTO clients VALUES ('a', 'Alice');",
        )
        _write_seed(
            seeds_dir, "002_forbidden.sql",
            "BEGIN;\nINSERT INTO clients VALUES ('b', 'Bob');",
        )

        with pytest.raises(SeedError, match="Validation failed"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

        assert _count(db_path, "clients") == 0


# ==========================================================================
# Validation — forbidden constructs rejected (reuses runner's validator)
# ==========================================================================

class TestValidation:
    def test_begin_in_seed_rejected(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir, "001_bad.sql",
            "BEGIN;\nINSERT INTO clients VALUES ('a', 'A');",
        )
        with pytest.raises(SeedError, match="forbidden transaction control"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )

    def test_create_trigger_in_seed_rejected(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        _write_seed(
            seeds_dir, "001_trg.sql",
            "CREATE TRIGGER audit AFTER INSERT ON clients "
            "BEGIN SELECT 1; END;",
        )
        with pytest.raises(SeedError, match="CREATE TRIGGER"):
            apply_seeds(
                db_path, seeds_dir=seeds_dir, expected_version=1
            )


# ==========================================================================
# Return value contract
# ==========================================================================

class TestReturnValue:
    def test_returns_applied_filenames_in_order(self, tmp_path):
        db_path, seeds_dir = _setup_db_at_v1(tmp_path)
        # Write out of filesystem order; result should reflect NNN order.
        _write_seed(
            seeds_dir, "003_c.sql",
            "INSERT INTO clients VALUES ('c', 'C');",
        )
        _write_seed(
            seeds_dir, "001_a.sql",
            "INSERT INTO clients VALUES ('a', 'A');",
        )
        _write_seed(
            seeds_dir, "002_b.sql",
            "INSERT INTO clients VALUES ('b', 'B');",
        )

        result = apply_seeds(
            db_path, seeds_dir=seeds_dir, expected_version=1
        )
        assert result == ["001_a.sql", "002_b.sql", "003_c.sql"]
