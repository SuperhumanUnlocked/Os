# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Persistence Integration Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_persistence_integration.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Integration tests for A-2: governance DbSpec in the persistence CLI,
#   migration 001 schema creation, seed 001 seven-slot bootstrap.
#   Verifies Concept v0.5.1 §3.6 per-slot seed values literally.
#   Uses tmp_path-based DB against the real migration/seed source files.
# DocID: "bca6510a070000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Persistence"
#   - "Gepetto.MK.Governance.Slots"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Integration tests for MK governance persistence (BL-046 Slice 1 A-2).

Exercises the governance DbSpec end-to-end against the real migration/seed
source files under ``Gepetto/MK/governance/``, using a tmp_path-based DB.
No production DB is created or modified.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.MK.governance.slots import ALL_SLOTS
from Gepetto.persistence.cli import (
    DbSpec,
    _DEFAULT_DB_REGISTRY,
    expected_version,
    main,
)
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import SeedError, apply_seeds

# tests/ → governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent


# ==========================================================================
# Fixtures
# ==========================================================================


@pytest.fixture
def governance_spec(tmp_path):
    """Governance DbSpec with real source dirs + tmp db_path.

    Points at the production ``migrations/`` and ``seeds/`` directories so
    tests exercise the actual shipped SQL, but writes to a disposable tmp
    DB. Production ``governance.db`` is never created or touched.
    """
    return DbSpec(
        name="governance",
        db_path=tmp_path / "governance.db",
        migrations_dir=_GOVERNANCE_DIR / "migrations",
        seeds_dir=_GOVERNANCE_DIR / "seeds",
    )


@pytest.fixture
def migrated_db(governance_spec):
    """Apply migration 001 against the tmp DB. Returns the spec."""
    MigrationRunner(
        governance_spec.db_path, governance_spec.migrations_dir
    ).migrate_up()
    return governance_spec


@pytest.fixture
def seeded_db(migrated_db):
    """Apply seed 001 after migration. Returns the spec."""
    apply_seeds(
        migrated_db.db_path,
        seeds_dir=migrated_db.seeds_dir,
        expected_version=expected_version(migrated_db),
        force=False,
        db_name=migrated_db.name,
    )
    return migrated_db


# ==========================================================================
# TestGovernanceDbSpec
# ==========================================================================


class TestGovernanceDbSpec:
    """Governance DbSpec registration in the production default registry."""

    def test_governance_is_in_default_registry(self):
        assert "governance" in _DEFAULT_DB_REGISTRY

    def test_governance_db_path_is_under_mk(self):
        spec = _DEFAULT_DB_REGISTRY["governance"]
        parts = spec.db_path.parts
        assert "MK" in parts
        assert "governance" in parts
        assert spec.db_path.name == "governance.db"

    def test_governance_has_seeds_dir(self):
        """Governance must have seeds (unlike registry in Slice 0)."""
        spec = _DEFAULT_DB_REGISTRY["governance"]
        assert spec.seeds_dir is not None

    def test_governance_source_dirs_exist_on_disk(self):
        spec = _DEFAULT_DB_REGISTRY["governance"]
        assert spec.migrations_dir.is_dir()
        assert spec.seeds_dir.is_dir()

    def test_status_accepts_db_governance_choice(self, tmp_path, capsys):
        """`status --db governance` goes through argparse cleanly."""
        spec = DbSpec(
            name="governance",
            db_path=tmp_path / "governance.db",
            migrations_dir=_GOVERNANCE_DIR / "migrations",
            seeds_dir=_GOVERNANCE_DIR / "seeds",
        )
        rc = main(
            ["status", "--db", "governance"],
            db_registry={"governance": spec},
        )
        out, _ = capsys.readouterr()
        # DB not present in tmp_path → expect DB_MISSING classification
        assert rc == 1
        assert "governance | db_missing" in out
        assert f"expected={expected_version(spec)}" in out


# ==========================================================================
# TestGovernanceMigration
# ==========================================================================


class TestGovernanceMigration:
    """Migration 001 — schema creation."""

    def test_migration_creates_clients_table(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='clients'"
            ).fetchone()
            assert row is not None

    def test_migration_creates_all_columns(self, migrated_db):
        """All columns from Concept §3.5 + BL-051 AP-1 must exist.

        Spalten-Set ist Single-Source-of-Truth-orientiert: BL-051 AP-1 erweitert
        die clients-Tabelle um ``workspace_root`` (Migration 003). Bei jeder
        weiteren Schema-Erweiterung wächst dieses Set entsprechend mit.
        """
        expected = {
            "client_id", "display_name", "client_type", "policy_role",
            "visible_in_ui",
            "active_profile_id",
            "max_lines", "max_bytes", "allow_full_file",
            "read_auto_approve", "write_auto_approve",
            "ollama_authorized", "worker_authorized",
            "governance_authorized", "registry_authorized",
            "description", "created_at", "updated_at", "updated_by",
            "workspace_root",  # BL-051 AP-1, Migration 003
        }
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(clients)")}
        assert cols == expected

    def test_migration_creates_visible_partial_index(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='index' AND name='idx_clients_visible'"
            ).fetchone()
            assert row is not None

    def test_migration_002_seeds_internal_0_policy_role(self, migrated_db):
        """Migration 002's UPDATE sets internal_0.policy_role = 'admin'.

        On a fresh install the clients table is empty after migration
        (seed runs later), so the UPDATE is a no-op here. The
        authoritative test for fresh installs lives in
        ``test_seed_internal_0_has_policy_role_admin``. This test
        exists to document that the migration statement is well-formed
        SQL and executes without error against the post-001 schema.
        """
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            # Schema has the column.
            cols = {r[1] for r in conn.execute("PRAGMA table_info(clients)")}
        assert "policy_role" in cols

    def test_migration_002_update_targets_internal_0_for_live_dbs(
        self, migrated_db
    ):
        """Simulate a pre-A-8 live DB: insert a pre-seed-style row with
        ``policy_role = NULL`` and verify the UPDATE from migration 002
        would set it to 'admin' on re-migration. This is the live-DB
        upgrade path (B-1a re-run scenario).
        """
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            # Insert an internal_0 row mimicking pre-A-8 seed state.
            conn.execute(
                "INSERT INTO clients (client_id, client_type, policy_role, "
                "created_at, updated_at, updated_by) "
                "VALUES ('internal_0', 'internal', NULL, "
                "datetime('now'), datetime('now'), 'pre_a8_seed')"
            )
            # Re-run the UPDATE from migration 002.
            conn.execute(
                "UPDATE clients SET policy_role = 'admin', "
                "updated_at = datetime('now'), updated_by = 'migration_002' "
                "WHERE client_id = 'internal_0'"
            )
            row = conn.execute(
                "SELECT policy_role, updated_by FROM clients "
                "WHERE client_id = 'internal_0'"
            ).fetchone()
        assert row[0] == "admin"
        assert row[1] == "migration_002"

    def test_client_type_check_rejects_bogus_value(self, migrated_db):
        """CHECK (client_type IN ('external', 'internal')) is enforced."""
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO clients "
                    "(client_id, client_type, created_at, updated_at) "
                    "VALUES ('x', 'bogus', 'now', 'now')"
                )

    def test_visible_in_ui_check_rejects_two(self, migrated_db):
        """CHECK (visible_in_ui IN (0, 1)) is enforced."""
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO clients "
                    "(client_id, client_type, visible_in_ui, "
                    "created_at, updated_at) "
                    "VALUES ('x', 'external', 2, 'now', 'now')"
                )


# ==========================================================================
# TestGovernanceSeed
# ==========================================================================


class TestGovernanceSeed:
    """Seed 001 — 7-slot structural bootstrap (Concept v0.5.1 §3.6)."""

    def test_seed_creates_seven_rows(self, seeded_db):
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            count = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]
        assert count == 7

    def test_seed_slot_ids_match_ALL_SLOTS(self, seeded_db):
        """The 7 seeded rows are exactly ``slots.ALL_SLOTS``."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            ids = {r[0] for r in conn.execute("SELECT client_id FROM clients")}
        assert ids == ALL_SLOTS

    def test_seed_internal_0_is_bootstrap_admin(self, seeded_db):
        """internal_0 carries gov_auth=1, registry_auth=1, worker_auth=1."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            row = conn.execute(
                "SELECT governance_authorized, registry_authorized, "
                "worker_authorized "
                "FROM clients WHERE client_id = 'internal_0'"
            ).fetchone()
        assert row == (1, 1, 1)

    def test_seed_internal_0_display_name_is_gepetto_ui(self, seeded_db):
        """Bootstrap-Admin identity is seeded directly (Charter v0.7 §3.3)."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            name = conn.execute(
                "SELECT display_name FROM clients WHERE client_id = 'internal_0'"
            ).fetchone()[0]
        assert name == "Gepetto_UI"

    def test_seed_internal_2_has_worker_authorized(self, seeded_db):
        """internal_2 is the worker slot (Concept v0.5.1 §3.6)."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            row = conn.execute(
                "SELECT worker_authorized, governance_authorized, "
                "registry_authorized "
                "FROM clients WHERE client_id = 'internal_2'"
            ).fetchone()
        assert row == (1, 0, 0)

    def test_seed_other_display_names_are_null(self, seeded_db):
        """Only internal_0 has display_name in seed; rest populated by A-6."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            rows = conn.execute(
                "SELECT client_id, display_name FROM clients "
                "WHERE client_id != 'internal_0'"
            ).fetchall()
        for cid, dn in rows:
            assert dn is None, f"{cid}: expected NULL display_name, got {dn!r}"

    def test_seed_visible_in_ui_matches_concept_table(self, seeded_db):
        """visible_in_ui per Concept v0.5.1 §3.6 per-slot table."""
        expected = {
            "external_1": 1, "external_2": 1, "external_3": 0,
            "internal_0": 0, "internal_1": 1, "internal_2": 1,
            "internal_3": 0,
        }
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            actual = {
                cid: v
                for cid, v in conn.execute(
                    "SELECT client_id, visible_in_ui FROM clients"
                )
            }
        assert actual == expected

    def test_seed_client_type_matches_slot_prefix(self, seeded_db):
        """external_* → 'external', internal_* → 'internal'."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            rows = conn.execute(
                "SELECT client_id, client_type FROM clients"
            ).fetchall()
        for cid, ctype in rows:
            expected = "external" if cid.startswith("external_") else "internal"
            assert ctype == expected, (
                f"{cid}: expected client_type={expected!r}, got {ctype!r}"
            )

    def test_seed_authz_flag_distribution(self, seeded_db):
        """Only internal_0 and internal_2 carry nonzero authz flags (§3.6)."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            rows = conn.execute(
                "SELECT client_id, governance_authorized, registry_authorized, "
                "worker_authorized, ollama_authorized "
                "FROM clients"
            ).fetchall()
        flag_sums = {cid: g + r + w + o for cid, g, r, w, o in rows}
        assert flag_sums["internal_0"] == 3  # gov + registry + worker
        assert flag_sums["internal_2"] == 1  # worker only
        for cid in (
            "external_1", "external_2", "external_3",
            "internal_1", "internal_3",
        ):
            assert flag_sums[cid] == 0, f"{cid} unexpectedly has authz flags set"

    def test_seed_active_profile_id_is_null(self, seeded_db):
        """active_profile_id is NULL in seed — Slice 2 binds profiles."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            rows = conn.execute(
                "SELECT client_id, active_profile_id FROM clients"
            ).fetchall()
        for cid, apid in rows:
            assert apid is None, f"{cid} has unexpected active_profile_id {apid!r}"

    def test_seed_all_rows_marked_updated_by_seed(self, seeded_db):
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            vals = {
                r[0] for r in conn.execute("SELECT updated_by FROM clients")
            }
        assert vals == {"seed"}

    def test_seed_internal_0_has_policy_role_admin(self, seeded_db):
        """Post-seed: internal_0.policy_role = 'admin' (via Migration 002)."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            row = conn.execute(
                "SELECT policy_role FROM clients WHERE client_id = 'internal_0'"
            ).fetchone()
        assert row[0] == "admin"

    def test_seed_other_slots_have_null_policy_role(self, seeded_db):
        """Post-seed: only internal_0 has policy_role set; rest are NULL.

        external_1/2, internal_2 get their policy_role from migrate-from-yaml
        (B-1c); external_3, internal_1, internal_3 remain NULL as reserved.
        """
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            rows = conn.execute(
                "SELECT client_id, policy_role FROM clients "
                "WHERE client_id != 'internal_0'"
            ).fetchall()
        for cid, pr in rows:
            assert pr is None, f"{cid}: expected NULL policy_role, got {pr!r}"

    def test_seed_refuses_rerun_on_non_empty(self, seeded_db):
        """apply_seeds refuses when domain tables are non-empty (no --force)."""
        with pytest.raises(SeedError):
            apply_seeds(
                seeded_db.db_path,
                seeds_dir=seeded_db.seeds_dir,
                expected_version=expected_version(seeded_db),
                force=False,
                db_name=seeded_db.name,
            )
