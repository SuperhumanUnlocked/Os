# ---
# Header_Standard: "V1.4"
# Title: "Migration 011 — drop max_seq_len"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_migration_011.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Migration 011 drops the retired max_seq_len column, and the five surfaces
#   that describe a row (DB, dataclass, _INSTANCE_COLUMNS, backup DTO,
#   classification manifest, seed) stay equal afterwards.
# DocID: "4a1b2c3d4e5f678901234567890cd4a1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn:
#   - "pip:pytest"
#   - "Gepetto.EC.Registry"
#   - "Gepetto.Persistence"
# ---

"""Migration 011: the retired context column leaves the schema.

010 added the canonical launch columns and kept `max_seq_len` "for backup
round-trip". By WO-3-B1b it had no semantic reader at all — the Router and M²
both read `context_ui_max` — and what remained was plumbing carrying a value
nobody consulted. A retained column with no reader is a worse contract than an
absent one: it is the obvious thing to set when a ceiling needs setting, and
setting it changes nothing that launches.

Two things are asserted here, and the second is the one that keeps the change
honest over time:

  * the column is gone and the surviving data is intact;
  * **the surfaces that describe a row all agree**. A row's shape is stated in
    five places — the live table, `RuntimeInstance`, `_INSTANCE_COLUMNS`, the
    backup DTO in `tooling.py`, and the classification manifest — plus the
    committed seed. Dropping a column from four of them and forgetting the
    fifth is the failure mode of this kind of change, and it surfaces as a
    `KeyError` in a restore path months later.

`max_seq_len` as a *wire name* is untouched and must stay: Router
`ProfileConfig.max_seq_len`, `HeavyProfileResponse.max_seq_len` and M²
`UnifiedProfileDTO.max_seq_len` are all fed from `context_ui_max` and are UI
contracts, not this table's. The last test states that explicitly, so a future
sweep of the identifier does not take them with it.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import fields
from pathlib import Path

import pytest
import yaml

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import _INSTANCE_COLUMNS, RegistryStore
from Gepetto.EC.registry.test_support import _MIGRATIONS_DIR
from Gepetto.persistence.runner import MigrationRunner

TS = "2026-09-07T00:00:00+00:00"
_REGISTRY = Path(__file__).resolve().parent.parent
_RETIRED = "max_seq_len"


@pytest.fixture
def db_at_010(tmp_path):
    """The schema immediately before this migration."""
    db = tmp_path / "registry_010.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=10)
    return db


@pytest.fixture
def db_at_011(tmp_path):
    """The schema immediately after this migration and nothing later.

    Pinned so this file's claim about 011 stays a claim about 011. The full
    chain moved on — 012 dropped five more columns — and a test that read the
    head of the chain would have had to be rewritten every time a later
    migration touched this table, which is how a count assertion stops
    meaning anything.
    """
    db = tmp_path / "registry_011_only.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=11)
    return db


@pytest.fixture
def migrated_db(tmp_path):
    """Every migration applied — the current schema."""
    db = tmp_path / "registry_011.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
    return db


def _columns(db_path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(runtime_instances)")}
    finally:
        conn.close()


class TestTheColumnIsGone:

    def test_it_was_there_at_010(self, db_at_010):
        """Non-vacuity: without this, a migration that dropped nothing would
        satisfy every assertion below."""
        assert _RETIRED in _columns(db_at_010)

    def test_it_is_gone_after_011(self, migrated_db):
        assert _RETIRED not in _columns(migrated_db)

    def test_column_count_is_sixty(self, db_at_011):
        """60 is what 011 leaves behind, measured at 011. The current schema
        is narrower — see test_migration_012."""
        assert len(_columns(db_at_011)) == 60

    def test_no_index_or_view_referenced_it(self, migrated_db):
        """The precondition the native DROP COLUMN needed. Asserted after the
        fact too, because a later migration adding an index on a dropped
        column would fail here rather than at the next migration run."""
        conn = sqlite3.connect(str(migrated_db))
        try:
            rows = conn.execute(
                "SELECT name, sql FROM sqlite_master "
                "WHERE tbl_name = 'runtime_instances' AND sql IS NOT NULL"
            ).fetchall()
        finally:
            conn.close()
        offenders = [name for name, sql in rows if _RETIRED in sql]
        assert not offenders, offenders


class TestDataSurvivesTheDrop:

    def test_surrounding_values_are_not_shifted(self, tmp_path):
        """A row written while the column existed comes back intact.

        SQLite's native DROP COLUMN rewrites the table; the risk it carries is
        values landing one field over. Written through raw SQL at 010 — i.e.
        in the shape a pre-migration row really had, `max_seq_len` and all —
        then read back through the current dataclass after 011.
        """
        db = tmp_path / "carry.db"
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=10)
        conn = sqlite3.connect(str(db))
        try:
            conn.execute(
                "INSERT INTO runtime_instances "
                "(runtime_profile_id, model_id, runtime, device, last_updated,"
                " registered_at, client_id, max_seq_len, context_ui_max, port) "
                "VALUES ('vllm-legacy', 'nvidia/X', 'vllm', 'spark', ?, ?, "
                "        'internal_2', 32768, 131072, 8001)",
                (TS, TS),
            )
            conn.commit()
        finally:
            conn.close()

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        store = RegistryStore(db)
        try:
            got = store.get_instance("vllm-legacy")
            assert got is not None
            assert got.model_id == "nvidia/X"
            assert got.runtime == "vllm"
            assert got.device == "spark"
            assert got.client_id == "internal_2"
            assert got.port == 8001
            # The ceiling that survives is the one with readers.
            assert got.context_ui_max == 131072
            assert got.last_updated == TS
            assert got.registered_at == TS
        finally:
            store.close()

    def test_a_row_still_round_trips_through_the_store(self, migrated_db):
        store = RegistryStore(migrated_db)
        try:
            store.add_instance(RuntimeInstance(
                runtime_profile_id="vllm-new",
                model_id="nvidia/Y",
                runtime="vllm",
                device="spark",
                last_updated=TS,
                registered_at=TS,
                client_id="internal_2",
                context_ui_max=40960,
            ))
            assert store.get_instance("vllm-new").context_ui_max == 40960
        finally:
            store.close()


class TestEverySurfaceAgrees:
    """The five descriptions of a row must not diverge (F1)."""

    def test_dataclass_matches_the_column_list(self):
        assert {f.name for f in fields(RuntimeInstance)} == set(_INSTANCE_COLUMNS)

    def test_live_schema_matches_the_column_list(self, migrated_db):
        """Both directions. A column in the DB but not the list is never
        selected; one in the list but not the DB raises at the first SELECT."""
        assert _columns(migrated_db) == set(_INSTANCE_COLUMNS)

    def test_the_retired_column_is_absent_from_every_surface(self, migrated_db):
        surfaces = {
            "live schema": _columns(migrated_db),
            "dataclass": {f.name for f in fields(RuntimeInstance)},
            "_INSTANCE_COLUMNS": set(_INSTANCE_COLUMNS),
            "classification manifest": _manifest_columns(),
            "seed baseline": _seed_columns(),
        }
        still_there = [name for name, cols in surfaces.items() if _RETIRED in cols]
        assert not still_there, (
            f"{_RETIRED} was dropped from the table but survives in: "
            f"{still_there}. All five surfaces describe one row; a leftover "
            "here becomes a KeyError in a restore path, not a test failure."
        )

    def test_the_backup_dto_does_not_carry_it(self):
        """`tooling.py`'s export dict and its Pydantic write model both used
        to name the column. Read as source rather than executed: building a
        real export needs a store, and the question here is only whether the
        identifier is still written down."""
        source = (_REGISTRY / "tooling.py").read_text(encoding="utf-8")
        assert _RETIRED not in source, (
            "tooling.py still names the dropped column; a backup export or a "
            "validated write would carry a field the table does not have."
        )

    def test_the_seed_rows_match_the_seed_column_list(self):
        """Internal consistency of the committed seed, independent of the DB:
        an `import-baseline` zips these together."""
        doc = _seed_doc()
        table = doc["tables"]["runtime_instances"]
        width = len(table["columns"])
        assert all(len(row) == width for row in table["rows"])


class TestTheWireNameIsNotTheColumn:

    def test_downstream_dtos_keep_the_name(self):
        """`max_seq_len` survives as a UI field name fed from context_ui_max.

        Pinned so a future sweep of the identifier does not follow it out of
        the Router and M² contracts, which are published to the UI and have
        nothing to do with this table.
        """
        router_schema = (
            _REGISTRY.parent / "router" / "config" / "runtimes_schema.py"
        ).read_text(encoding="utf-8")
        assert "max_seq_len" in router_schema

        m2_dto = (
            _REGISTRY.parent.parent / "M2" / "dtos" / "ui" / "profiles.py"
        ).read_text(encoding="utf-8")
        assert "max_seq_len" in m2_dto


# --- surface readers -------------------------------------------------------


def _manifest_columns() -> set[str]:
    doc = yaml.safe_load(
        (_REGISTRY / "classification_manifest.yaml").read_text(encoding="utf-8")
    )
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if "column" in node and isinstance(node["column"], str):
                found.add(node["column"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(doc)
    return found


def _seed_doc() -> dict:
    return json.loads(
        (_REGISTRY / "seeds" / "registry_baseline.json").read_text(encoding="utf-8")
    )


def _seed_columns() -> set[str]:
    return set(_seed_doc()["tables"]["runtime_instances"]["columns"])
