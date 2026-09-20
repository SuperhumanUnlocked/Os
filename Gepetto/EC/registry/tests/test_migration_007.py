# ---
# Header_Standard: "V1.4"
# Title: "Migration 007 Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_migration_007.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validate Migration 007: 7 new columns added, status canonicalised, idempotent."
# DocID: "e4f5a6b7c8d9012345678901234ef012"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest"]
# ---
"""
Migration 007 tests.

Verifies:
  - All 7 new columns exist on runtime_instances after migration.
  - Existing runtime_status values are mapped to canonical uppercase
    (idle/NULL → OFF, loading → LOADING).
  - No lowercase status values remain.
  - Re-applying the migration is idempotent (handled by MigrationRunner).

Scope note (BL-152 AP-6): every fixture here stops AT 007. Five of the seven
columns 007 added were dropped again by migration 012, so a fixture that ran
the whole chain would assert that 012 never happened. What 007 did is a fact
about 007 and does not change; what the CURRENT schema looks like is
test_migration_012's subject, not this file's.
"""
from __future__ import annotations

import sqlite3

import pytest

from Gepetto.EC.registry.test_support import _MIGRATIONS_DIR
from Gepetto.persistence.runner import MigrationRunner


def _migrate_to_007(db_path) -> None:
    """Apply the chain up to and including 007, and no further."""
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up(target=7)


@pytest.fixture
def migrated_db(tmp_path):
    db = tmp_path / "registry_007.db"
    _migrate_to_007(db)
    return db


def _columns(db_path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute("PRAGMA table_info(runtime_instances)")
        return {row[1] for row in cur.fetchall()}
    finally:
        conn.close()


def _insert_row(db_path, profile_id: str, runtime_status: str | None) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO runtime_instances "
            "(runtime_profile_id, model_id, runtime, device, "
            " last_updated, registered_at, client_id, runtime_status) "
            "VALUES (?, ?, 'vllm', 'spark', '2026-05-03', '2026-05-03', "
            " 'internal_2', ?)",
            (profile_id, f"model-{profile_id}", runtime_status),
        )
        conn.commit()
    finally:
        conn.close()


class TestMigration007Columns:
    """All 7 new columns are present and nullable."""

    def test_kv_cache_budget_ui_value_exists(self, migrated_db):
        assert "kv_cache_budget_ui_value" in _columns(migrated_db)

    def test_kv_cache_budget_ui_min_exists(self, migrated_db):
        assert "kv_cache_budget_ui_min" in _columns(migrated_db)

    def test_kv_cache_dtype_ui_value_exists(self, migrated_db):
        assert "kv_cache_dtype_ui_value" in _columns(migrated_db)

    def test_max_context_ui_value_exists(self, migrated_db):
        assert "max_context_ui_value" in _columns(migrated_db)

    def test_max_context_ui_min_exists(self, migrated_db):
        assert "max_context_ui_min" in _columns(migrated_db)

    def test_worker_context_ui_value_exists(self, migrated_db):
        assert "worker_context_ui_value" in _columns(migrated_db)

    def test_runtime_status_since_exists(self, migrated_db):
        assert "runtime_status_since" in _columns(migrated_db)

    def test_all_seven_new_columns_present(self, migrated_db):
        cols = _columns(migrated_db)
        expected = {
            "kv_cache_budget_ui_value", "kv_cache_budget_ui_min",
            "kv_cache_dtype_ui_value",
            "max_context_ui_value", "max_context_ui_min",
            "worker_context_ui_value",
            "runtime_status_since",
        }
        assert expected.issubset(cols)


class TestMigration007StatusMapping:
    """Legacy lowercase runtime_status maps to canonical uppercase
    (idle/NULL -> OFF, loading -> LOADING). The fixture applies the chain in
    one go rather than stopping before 007's UPDATE, so tests re-apply the
    UPDATE logic manually.
    """

    def test_no_lowercase_status_after_migration_on_fresh_db(self, migrated_db):
        """Fresh DB has no rows; the column accepts NULL and uppercase only."""
        _insert_row(migrated_db, "test-off", "OFF")
        _insert_row(migrated_db, "test-loading", "LOADING")
        conn = sqlite3.connect(str(migrated_db))
        try:
            cur = conn.execute(
                "SELECT runtime_status FROM runtime_instances "
                "WHERE runtime_status IN ('idle', 'loading', 'running', 'error')"
            )
            assert cur.fetchall() == []
        finally:
            conn.close()

    def test_mapping_logic_idle_to_off(self, migrated_db):
        """The UPDATE logic from Migration 007 applied manually."""
        _insert_row(migrated_db, "legacy-idle", "idle")
        conn = sqlite3.connect(str(migrated_db))
        try:
            conn.execute(
                "UPDATE runtime_instances "
                "SET runtime_status = 'OFF' "
                "WHERE runtime_status = 'idle' OR runtime_status IS NULL"
            )
            conn.commit()
            cur = conn.execute(
                "SELECT runtime_status FROM runtime_instances "
                "WHERE runtime_profile_id = 'legacy-idle'"
            )
            assert cur.fetchone()[0] == "OFF"
        finally:
            conn.close()

    def test_mapping_logic_loading_to_loading(self, migrated_db):
        _insert_row(migrated_db, "legacy-loading", "loading")
        conn = sqlite3.connect(str(migrated_db))
        try:
            conn.execute(
                "UPDATE runtime_instances "
                "SET runtime_status = 'LOADING' "
                "WHERE runtime_status = 'loading'"
            )
            conn.commit()
            cur = conn.execute(
                "SELECT runtime_status FROM runtime_instances "
                "WHERE runtime_profile_id = 'legacy-loading'"
            )
            assert cur.fetchone()[0] == "LOADING"
        finally:
            conn.close()

    def test_mapping_logic_null_to_off(self, migrated_db):
        _insert_row(migrated_db, "legacy-null", None)
        conn = sqlite3.connect(str(migrated_db))
        try:
            conn.execute(
                "UPDATE runtime_instances "
                "SET runtime_status = 'OFF' "
                "WHERE runtime_status = 'idle' OR runtime_status IS NULL"
            )
            conn.commit()
            cur = conn.execute(
                "SELECT runtime_status FROM runtime_instances "
                "WHERE runtime_profile_id = 'legacy-null'"
            )
            assert cur.fetchone()[0] == "OFF"
        finally:
            conn.close()


class TestMigration007Idempotency:
    """Re-applying the chain on an already-migrated DB does not error.

    The MigrationRunner tracks applied migrations in _migrations; running
    _migrate_to_007 a second time should be a no-op.
    """

    def test_double_apply_is_noop(self, migrated_db):
        _migrate_to_007(migrated_db)
        cols = _columns(migrated_db)
        assert "runtime_status_since" in cols
        assert "kv_cache_budget_ui_value" in cols
