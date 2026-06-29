# ---
# Header_Standard: "V1.4"
# Title: "CLI Integration Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_cli.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Integration tests for the persistence CLI (status, migrate up, adopt, seed)."
# DocID: "a1b2c3d4e5f67890123456789abc1005"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Integration tests for ``Gepetto.persistence.cli``.

Test classes follow Handoff §3.4:

  TestStatusCommand         : all-OK / NEEDS_MIGRATION / NEEDS_ADOPTION /
                              DB_MISSING / multi-DB registry
  TestMigrateUpCommand      : fresh apply / --dry-run / --target /
                              idempotent second run / MigrationError
  TestAdoptCommand          : success / already-adopted / fingerprint
                              mismatch with diff on stderr / missing version
  TestSeedCommand           : success / refusal / --force / seeds_dir is None
  TestCorruptDB             : corrupt DB in status + in migrate up
  TestArgparse              : unknown command / unknown --db / --help
  TestExitCodes             : operational failure vs. usage error contract
  TestEmptyMigrationsDir    : regression-guard for the empty
                              migrations_dir state

Dependency injection:
  Tests construct a ``DbSpec`` dict anchored at ``tmp_path`` and pass it
  via ``main(db_registry=...)``. The production ``_DEFAULT_DB_REGISTRY``
  is never touched.

Argparse failure semantics:
  argparse calls ``sys.exit()`` internally on usage errors and on
  ``--help``; those paths surface as ``SystemExit`` rather than an
  ``int`` return. Tests for those paths use ``pytest.raises(SystemExit)``
  and assert ``.code``. Tests for the happy path and for operational
  failures assert the integer return value of ``main()`` directly.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence.cli import DbSpec, main
from Gepetto.persistence.runner import MigrationRunner

# ==========================================================================
# Helpers
# ==========================================================================


def _write_sql_file(directory: Path, version: int, desc: str, sql: str) -> Path:
    """Write a ``NNN_<desc>.sql`` file under ``directory`` and return its path.

    Used for both migrations and seeds (they share the filename convention).
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{version:03d}_{desc}.sql"
    path.write_text(sql, encoding="utf-8")
    return path


def _spec(
    name: str,
    db_path: Path,
    migrations_dir: Path,
    seeds_dir: Path | None = None,
    db_role: str = "test_role",
    schema_owner: str = "TEST",
) -> DbSpec:
    """Construct a single ``DbSpec``."""
    return DbSpec(
        name=name,
        db_path=db_path,
        migrations_dir=migrations_dir,
        seeds_dir=seeds_dir,
        db_role=db_role,
        schema_owner=schema_owner,
    )


def _registry(*specs: DbSpec) -> dict[str, DbSpec]:
    """Build a ``db_registry`` dict from a list of ``DbSpec`` values."""
    return {s.name: s for s in specs}


def _apply_all_migrations(db_path: Path, migrations_dir: Path) -> None:
    """Run all discovered migrations against ``db_path`` via the runner.

    Leaves the DB in an "under framework control" state with a populated
    ``_schema_version`` table.
    """
    MigrationRunner(db_path, migrations_dir).migrate_up()


def _drop_schema_version(db_path: Path) -> None:
    """Drop the framework metadata table to simulate a pre-framework DB.

    The domain tables remain, matching what a legacy registry.db looks
    like prior to the adoption ritual.
    """
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("DROP TABLE IF EXISTS _schema_version")
        conn.commit()


def _create_legacy_db(db_path: Path, sql: str) -> None:
    """Create a DB by executing arbitrary DDL, without running the runner.

    Used to simulate a DB whose schema was NOT produced by migration 001,
    so that fingerprint verification fails.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(sql)
        conn.commit()


def _table_exists(db_path: Path, name: str) -> bool:
    with closing(sqlite3.connect(str(db_path))) as conn:
        row = conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        return row is not None


# A domain DDL used across many tests. Kept compact so the schema diff in
# failure paths stays readable.
_INITIAL_DDL = "CREATE TABLE models (model_id TEXT PRIMARY KEY);"

# Convenience: the same DDL reused as migration 001's body.
_MIGRATION_001 = _INITIAL_DDL


# ==========================================================================
# TestStatusCommand
# ==========================================================================


class TestStatusCommand:
    """``status`` command: 6-state classification surfaced as exit code."""

    def test_all_ok_exits_zero(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _apply_all_migrations(db_path, mig_dir)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)

        out, err = capsys.readouterr()
        assert rc == 0
        assert "registry | ok | current=1 | expected=1" in out
        # OK case must not suggest any recovery.
        assert "recovery:" not in out

    def test_needs_migration_exits_one_with_recovery(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _write_sql_file(mig_dir, 2, "next", "CREATE TABLE more (x INT);")
        # Apply only migration 1 by targeting it explicitly. DB ends at v1,
        # disk offers v2 -> NEEDS_MIGRATION.
        MigrationRunner(db_path, mig_dir).migrate_up(target=1)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 1
        assert "registry | needs_migration | current=1 | expected=2" in out
        assert "recovery: python -m Gepetto.persistence migrate up --db registry" in out

    def test_needs_adoption_exits_one_with_recovery(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _create_legacy_db(db_path, _INITIAL_DDL)  # tables but no _schema_version

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 1
        assert "registry | needs_adoption | current=- | expected=1" in out
        assert "adopt --db registry --as-version 1" in out

    def test_db_missing_exits_one_with_recovery(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        # db_path is NOT created.

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 1
        assert "registry | db_missing | current=- | expected=1" in out
        assert "migrate up --db registry" in out
        # Read-only: status must not have created the DB file.
        assert not db_path.exists()

    def test_multi_db_registry_iterates_all(self, tmp_path, capsys):
        """Status without --db reports every configured DB."""
        db1 = tmp_path / "a.db"
        mig1 = tmp_path / "mig_a"
        _write_sql_file(mig1, 1, "initial", _MIGRATION_001)
        _apply_all_migrations(db1, mig1)

        db2 = tmp_path / "b.db"
        mig2 = tmp_path / "mig_b"
        _write_sql_file(mig2, 1, "initial", "CREATE TABLE foo (y INT);")
        # Leave db2 missing -> one OK, one DB_MISSING -> overall exit 1.

        registry = _registry(
            _spec("alpha", db1, mig1),
            _spec("bravo", db2, mig2),
        )
        rc = main(["status"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 1
        assert "alpha | ok" in out
        assert "bravo | db_missing" in out


# ==========================================================================
# TestMigrateUpCommand
# ==========================================================================


class TestMigrateUpCommand:
    """``migrate up`` command: apply, dry-run, target, idempotency, errors."""

    def test_fresh_apply_all_migrations(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _write_sql_file(mig_dir, 2, "add_table", "CREATE TABLE x (y INT);")

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["migrate", "up", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "applied 001, 002" in out
        assert _table_exists(db_path, "models")
        assert _table_exists(db_path, "x")
        assert _table_exists(db_path, "_schema_version")

    def test_dry_run_prints_plan_does_not_apply(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["migrate", "up", "--db", "registry", "--dry-run"],
            db_registry=registry,
        )

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "would apply 001" in out
        # Dry-run guarantee: DB file must not have been created.
        assert not db_path.exists()

    def test_target_applies_up_to_version(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _write_sql_file(mig_dir, 2, "add_a", "CREATE TABLE a (x INT);")
        _write_sql_file(mig_dir, 3, "add_b", "CREATE TABLE b (y INT);")

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["migrate", "up", "--db", "registry", "--target", "2"],
            db_registry=registry,
        )

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "applied 001, 002" in out
        assert _table_exists(db_path, "a")
        assert not _table_exists(db_path, "b"), (
            "--target=2 must not apply migration 003"
        )

    def test_idempotent_second_run_reports_no_pending(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _apply_all_migrations(db_path, mig_dir)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["migrate", "up", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "no pending migrations" in out

    def test_migration_error_exits_one_on_stderr(self, tmp_path, capsys):
        """A migration that fails at execution time -> exit 1 on stderr.

        Note: SQLite is permissive about column-type identifiers, so
        something like ``CREATE TABLE t (X Y)`` is actually valid DDL
        (column ``X`` with arbitrary affinity ``Y``). We use a DROP on
        a non-existent table instead: syntactically clean, runtime
        failure, wrapped by the runner into a ``MigrationError``.
        """
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(
            mig_dir, 1, "bad",
            "DROP TABLE nonexistent_table_xyz;",
        )

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["migrate", "up", "--db", "registry"], db_registry=registry)

        _, err = capsys.readouterr()
        assert rc == 1
        assert "registry: migration failed" in err

    def test_target_exceeds_highest_exits_one(self, tmp_path, capsys):
        """--target above the highest available version is a MigrationError."""
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["migrate", "up", "--db", "registry", "--target", "9"],
            db_registry=registry,
        )

        _, err = capsys.readouterr()
        assert rc == 1
        assert "migration failed" in err


# ==========================================================================
# TestAdoptCommand
# ==========================================================================


class TestAdoptCommand:
    """``adopt`` command: success, refusal, fingerprint diff, missing version."""

    def test_success_records_adoption(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        # Build the DB via the runner (so schema matches the migration),
        # then drop _schema_version to simulate a pre-framework DB.
        _apply_all_migrations(db_path, mig_dir)
        _drop_schema_version(db_path)
        assert not _table_exists(db_path, "_schema_version")

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["adopt", "--db", "registry", "--as-version", "1"],
            db_registry=registry,
        )

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "adopted at version 1" in out
        assert _table_exists(db_path, "_schema_version")

    def test_already_adopted_exits_one(self, tmp_path, capsys):
        """Re-adoption of a framework-controlled DB is refused."""
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _apply_all_migrations(db_path, mig_dir)  # _schema_version populated

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["adopt", "--db", "registry", "--as-version", "1"],
            db_registry=registry,
        )

        _, err = capsys.readouterr()
        assert rc == 1
        assert "adoption failed" in err
        assert "already under framework control" in err

    def test_fingerprint_mismatch_prints_diff_on_stderr(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        # Live DB has a DIFFERENT schema than the migration defines.
        _create_legacy_db(db_path, "CREATE TABLE unrelated (x INT);")

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["adopt", "--db", "registry", "--as-version", "1"],
            db_registry=registry,
        )

        _, err = capsys.readouterr()
        assert rc == 1
        assert "adoption failed" in err
        # The diff itself must reach stderr. Both schemas should appear
        # somewhere in the unified diff.
        assert "models" in err
        assert "unrelated" in err

    def test_missing_version_exits_one(self, tmp_path, capsys):
        """--as-version with no matching migration file is a clean error."""
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _create_legacy_db(db_path, _INITIAL_DDL)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(
            ["adopt", "--db", "registry", "--as-version", "99"],
            db_registry=registry,
        )

        _, err = capsys.readouterr()
        assert rc == 1
        assert "No migration found for version 99" in err


# ==========================================================================
# TestSeedCommand
# ==========================================================================


class TestSeedCommand:
    """``seed`` command: success, non-empty refusal, --force, missing config."""

    def test_success_applies_seeds(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        seeds_dir = tmp_path / "seeds"

        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _write_sql_file(
            seeds_dir, 1, "initial_data",
            "INSERT INTO models(model_id) VALUES ('m1');",
        )
        _apply_all_migrations(db_path, mig_dir)

        registry = _registry(_spec("registry", db_path, mig_dir, seeds_dir))
        rc = main(["seed", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "applied 1 seed file(s)" in out
        assert "001_initial_data.sql" in out
        # Verify the data actually landed.
        with closing(sqlite3.connect(str(db_path))) as conn:
            rows = conn.execute("SELECT model_id FROM models").fetchall()
            assert rows == [("m1",)]

    def test_refuses_on_non_empty_domain_table(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        seeds_dir = tmp_path / "seeds"

        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _write_sql_file(
            seeds_dir, 1, "data",
            "INSERT INTO models(model_id) VALUES ('seeded');",
        )
        _apply_all_migrations(db_path, mig_dir)
        # Pre-populate models -> refusal.
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "INSERT INTO models(model_id) VALUES ('preexisting')"
            )
            conn.commit()

        registry = _registry(_spec("registry", db_path, mig_dir, seeds_dir))
        rc = main(["seed", "--db", "registry"], db_registry=registry)

        _, err = capsys.readouterr()
        assert rc == 1
        assert "seed failed" in err
        assert "non-empty domain tables" in err
        # Pre-existing data must be untouched; seed data must not have landed.
        with closing(sqlite3.connect(str(db_path))) as conn:
            rows = {r[0] for r in conn.execute("SELECT model_id FROM models")}
            assert rows == {"preexisting"}

    def test_force_overrides_non_empty_refusal(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        seeds_dir = tmp_path / "seeds"

        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        # Seed inserts a DIFFERENT row so we can detect that it ran.
        _write_sql_file(
            seeds_dir, 1, "data",
            "INSERT INTO models(model_id) VALUES ('from_seed');",
        )
        _apply_all_migrations(db_path, mig_dir)
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "INSERT INTO models(model_id) VALUES ('preexisting')"
            )
            conn.commit()

        registry = _registry(_spec("registry", db_path, mig_dir, seeds_dir))
        rc = main(
            ["seed", "--db", "registry", "--force"], db_registry=registry
        )

        out, _ = capsys.readouterr()
        assert rc == 0
        assert "applied 1 seed file(s)" in out
        # Both rows now present — seed SQL ran verbatim, no replace semantics.
        with closing(sqlite3.connect(str(db_path))) as conn:
            rows = {r[0] for r in conn.execute("SELECT model_id FROM models")}
            assert rows == {"preexisting", "from_seed"}

    def test_seeds_not_configured_exits_one(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        _apply_all_migrations(db_path, mig_dir)

        registry = _registry(_spec("registry", db_path, mig_dir, None))
        rc = main(["seed", "--db", "registry"], db_registry=registry)

        _, err = capsys.readouterr()
        assert rc == 1
        assert "seeds not configured" in err


# ==========================================================================
# TestCorruptDB
# ==========================================================================


class TestCorruptDB:
    """Corrupt DB files must surface as a clean exit 1, not a traceback."""

    def test_status_on_corrupt_db_exits_one(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        # Write a file that exists but is not a valid SQLite DB.
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b"this is not a sqlite database" + b"\x00" * 200)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 1
        assert "registry | file_header_corruption" in out
        assert "boot: no" in out

    def test_migrate_up_on_corrupt_db_exits_one(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b"not a sqlite db at all" + b"\x00" * 200)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["migrate", "up", "--db", "registry"], db_registry=registry)

        _, err = capsys.readouterr()
        assert rc == 1
        assert "migration failed" in err


# ==========================================================================
# TestArgparse
# ==========================================================================


class TestArgparse:
    """argparse usage errors and --help take the SystemExit path."""

    def test_unknown_command_exits_two(self, tmp_path):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        with pytest.raises(SystemExit) as exc_info:
            main(["no_such_command"], db_registry=registry)
        assert exc_info.value.code == 2

    def test_unknown_db_choice_exits_two(self, tmp_path):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        with pytest.raises(SystemExit) as exc_info:
            main(
                ["status", "--db", "does_not_exist"], db_registry=registry
            )
        assert exc_info.value.code == 2

    def test_help_exits_zero_and_prints_subcommands(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        with pytest.raises(SystemExit) as exc_info:
            main(["--help"], db_registry=registry)
        assert exc_info.value.code == 0

        out, _ = capsys.readouterr()
        for subcommand in ("status", "migrate", "adopt", "seed"):
            assert subcommand in out


# ==========================================================================
# TestExitCodes
# ==========================================================================


class TestExitCodes:
    """Decision #5 contract: 0 success, 1 operational, 2 usage."""

    def test_operational_failure_returns_one_not_two(self, tmp_path):
        """A missing DB is operational — must be 1, never 2."""
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)
        assert rc == 1

    def test_usage_error_raises_systemexit_with_two(self, tmp_path):
        """Unknown subcommand is a usage error — SystemExit with code 2."""
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)

        registry = _registry(_spec("registry", db_path, mig_dir))
        with pytest.raises(SystemExit) as exc_info:
            main(["bogus"], db_registry=registry)
        assert exc_info.value.code == 2


# ==========================================================================
# TestEmptyMigrationsDir — empty migrations_dir is a clean error
# ==========================================================================


class TestEmptyMigrationsDir:
    """Empty ``migrations_dir`` is a development-state error, not a crash.

    Production DBs always carry at least ``001_initial_schema.sql`` so this
    path is not exercised by them, but synthetic DbSpecs with empty
    migration directories will still exist in future tests.
    """

    def test_status_reports_no_migrations_configured(self, tmp_path, capsys):
        db_path = tmp_path / "registry.db"
        mig_dir = tmp_path / "migrations"
        mig_dir.mkdir()  # directory exists but is empty

        registry = _registry(_spec("registry", db_path, mig_dir))
        rc = main(["status", "--db", "registry"], db_registry=registry)

        out, _ = capsys.readouterr()
        assert rc == 1
        assert "registry | ERROR | No migrations configured" in out
        assert str(mig_dir) in out
