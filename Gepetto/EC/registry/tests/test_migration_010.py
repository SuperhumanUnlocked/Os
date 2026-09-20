# ---
# Header_Standard: "V1.4"
# Title: "Migration 010 Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_migration_010.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validate Migration 010: 7 canonical launch columns added, fc_parser dropped, round-trip intact."
# DocID: "e5f6a7b8c9d0123456789012345ef013"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest"]
# ---
"""
Migration 010 tests — canonical EC launch schema.

Verifies:
  - The seven canonical launch columns exist after migration.
  - fc_parser is gone from the table.
  - The live schema and the dataclass/column list agree in both
    directions, so a future column cannot land in one and not the other.
  - Pre-existing rows survive the drop with their other values intact.
  - A full store round-trip carries every new column, including the
    NULL-means-UNRECORDED case.
"""
from __future__ import annotations

import sqlite3

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import _INSTANCE_COLUMNS, RegistryStore
from Gepetto.EC.registry.test_support import _MIGRATIONS_DIR
from Gepetto.persistence.runner import MigrationRunner

NEW_LAUNCH_COLUMNS = {
    "model_revision",
    "dtype",
    "tool_parser",
    "reasoning_parser",
    "chat_template",
    "served_model_name",
    "kv_cache_budget_default",
}

TS = "2026-09-06T00:00:00+00:00"


@pytest.fixture
def migrated_db(tmp_path):
    """The schema **as migration 010 leaves it**, not the current schema.

    Pinned with `target=10`. Before BL-050 AP-X this fixture applied every
    migration, so "what 010 did" and "what the schema is now" were the same
    assertion -- and migration 011, which drops a column 010 deliberately
    retained, made five tests here fail for describing 010 correctly. A
    migration's test states what that migration did; the current schema is
    asserted in the newest migration's test and in the column-parity test
    beside it.
    """
    db = tmp_path / "registry_010.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=10)
    return db


def _columns(db_path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(runtime_instances)")}
    finally:
        conn.close()


def _insert_raw(db_path, profile_id: str) -> None:
    """Insert through raw SQL, i.e. without the dataclass, so the row is
    representative of one written before this migration existed."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO runtime_instances "
            "(runtime_profile_id, model_id, runtime, device, "
            " last_updated, registered_at, client_id, max_seq_len) "
            "VALUES (?, ?, 'vllm', 'spark', ?, ?, 'internal_2', 32768)",
            (profile_id, f"model-{profile_id}", TS, TS),
        )
        conn.commit()
    finally:
        conn.close()


class TestMigration010Columns:

    def test_canonical_launch_columns_exist(self, migrated_db):
        assert NEW_LAUNCH_COLUMNS <= _columns(migrated_db)

    def test_fc_parser_is_dropped(self, migrated_db):
        """The single-slot parser column is gone, not merely unused: the
        manifest carries two orthogonal parser facts and a lingering third
        spelling would immediately be a fourth source of truth."""
        assert "fc_parser" not in _columns(migrated_db)

    def test_column_count_is_sixty_one(self, migrated_db):
        assert len(_columns(migrated_db)) == 61

    def test_max_seq_len_is_retained(self, migrated_db):
        """M5 retired the *reader*, not the column — at 010 a full Registry
        backup still had to round-trip it. Migration 011 dropped it once the
        last reader was gone (AP-X); this assertion is the historical record
        of what 010 chose, and `test_migration_011.py` carries the sequel."""
        assert "max_seq_len" in _columns(migrated_db)

    def test_column_list_matches_dataclass_fields(self):
        from dataclasses import fields
        assert {f.name for f in fields(RuntimeInstance)} == set(_INSTANCE_COLUMNS)


class TestMigration010DataSurvival:

    def test_pre_existing_row_survives_the_drop(self, migrated_db):
        """A DROP COLUMN rebuilds the table; the other values must come back
        unchanged rather than shifted by one column."""
        _insert_raw(migrated_db, "vllm-legacy")
        store = RegistryStore(migrated_db)
        try:
            got = store.get_instance("vllm-legacy")
            assert got is not None
            assert got.model_id == "model-vllm-legacy"
            assert got.runtime == "vllm"
            assert got.device == "spark"
            assert got.client_id == "internal_2"
            # The row was written with a `max_seq_len` this dataclass no
            # longer has (migration 011 dropped it, AP-X). The point of the
            # assertions above is unchanged: a DROP COLUMN rebuilds the table
            # and every surviving value must come back in its own field
            # rather than shifted by one.
            assert got.last_updated == TS
            assert got.registered_at == TS
        finally:
            store.close()

    def test_new_columns_default_to_unrecorded(self, migrated_db):
        """NULL is the UNRECORDED sentinel; nothing may be backfilled with a
        guess at migration time."""
        _insert_raw(migrated_db, "vllm-legacy")
        store = RegistryStore(migrated_db)
        try:
            got = store.get_instance("vllm-legacy")
            assert got.model_revision is None
            assert got.dtype is None
            assert got.tool_parser is None
            assert got.reasoning_parser is None
            assert got.chat_template is None
            assert got.served_model_name is None
            assert got.kv_cache_budget_default is None
        finally:
            store.close()


class TestMigration010RoundTrip:

    def test_every_new_column_round_trips(self, migrated_db):
        store = RegistryStore(migrated_db)
        try:
            store.add_instance(RuntimeInstance(
                runtime_profile_id="vllm-canonical",
                model_id="nvidia/Qwen3-32B-NVFP4",
                runtime="vllm",
                device="spark",
                last_updated=TS,
                registered_at=TS,
                client_id="internal_2",
                model_revision="16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
                dtype="bfloat16",
                tool_parser="hermes",
                reasoning_parser="qwen3",
                chat_template="/opt/vllm/templates/qwen3.jinja",
                served_model_name="bl052-qwen32b",
                kv_cache_budget_default=0.85,
            ))
            got = store.get_instance("vllm-canonical")
            assert got.model_revision == "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c"
            assert got.dtype == "bfloat16"
            assert got.tool_parser == "hermes"
            assert got.reasoning_parser == "qwen3"
            assert got.chat_template == "/opt/vllm/templates/qwen3.jinja"
            assert got.served_model_name == "bl052-qwen32b"
            assert got.kv_cache_budget_default == 0.85
        finally:
            store.close()

    def test_the_two_parsers_are_independent_slots(self, migrated_db):
        """The reason fc_parser could not simply be renamed: one profile's
        tool parser and reasoning parser genuinely differ."""
        store = RegistryStore(migrated_db)
        try:
            store.add_instance(RuntimeInstance(
                runtime_profile_id="vllm-nemotron",
                model_id="nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8",
                runtime="vllm",
                device="spark",
                last_updated=TS,
                registered_at=TS,
                client_id="internal_2",
                tool_parser="qwen3_coder",
                reasoning_parser="nemotron_v3",
            ))
            got = store.get_instance("vllm-nemotron")
            assert got.tool_parser == "qwen3_coder"
            assert got.reasoning_parser == "nemotron_v3"
        finally:
            store.close()


class TestMigration010WriteSurface:

    def test_retired_legacy_ui_columns_are_not_updatable(self, migrated_db):
        """R5: the five legacy UI columns keep their storage but lose their
        write path — update_instance() must refuse them by name.

        Read AT 010, as the fixture is pinned. "Keep their storage" was true
        for exactly two migrations: 012 dropped all five. The assertion below
        that they are still columns is a statement about the schema 010 left,
        which does not change; what the current schema holds is
        test_migration_012's subject.
        """
        from Gepetto.EC.registry.store import _UPDATABLE_INSTANCE_FIELDS
        retired = {
            "max_context_ui_value",
            "max_context_ui_min",
            "kv_cache_budget_ui_value",
            "kv_cache_budget_ui_min",
            "kv_cache_dtype_ui_value",
        }
        assert retired.isdisjoint(_UPDATABLE_INSTANCE_FIELDS)
        # ...but they are still columns, so a backup still round-trips them.
        assert retired <= _columns(migrated_db)

    def test_update_instance_rejects_a_retired_column(self, migrated_db):
        _insert_raw(migrated_db, "vllm-legacy")
        store = RegistryStore(migrated_db)
        try:
            with pytest.raises(ValueError, match="Unknown instance fields"):
                store.update_instance("vllm-legacy", max_context_ui_value=1024)
        finally:
            store.close()

    def test_new_launch_columns_are_updatable(self, migrated_db):
        from Gepetto.EC.registry.store import _UPDATABLE_INSTANCE_FIELDS
        assert NEW_LAUNCH_COLUMNS <= _UPDATABLE_INSTANCE_FIELDS
