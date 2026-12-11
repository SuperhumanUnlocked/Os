"""Governance DbSpec integration against the real migration/seed source files under ``os_organism/MK/governance/``; tmp_path DB, production governance.db never created or modified."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.persistence import state_root
from os_organism.persistence.cli import main
from os_organism.persistence.db_registry import (
    _DEFAULT_DB_REGISTRY,
    DbSpec,
    expected_version,
)
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.seed import SeedError, apply_seeds

pytestmark = pytest.mark.os_organism_proof("persistence.managed_database_lifecycle.wiring.mk")

# tests/ → governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def governance_spec(tmp_path):
    """Real production ``migrations/`` + ``seeds/`` dirs, disposable tmp DB; production ``governance.db`` never created or touched."""
    return DbSpec(
        name="governance",
        db_path=tmp_path / "governance.db",
        migrations_dir=_GOVERNANCE_DIR / "migrations",
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        db_role="governance",
        schema_owner="MK",
    )


@pytest.fixture
def migrated_db(governance_spec):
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


class TestGovernanceDbSpec:

    @pytest.mark.os_organism_proof("cross.persistence_library_surface.non_vacuity")
    def test_governance_is_in_default_registry(self):
        assert "governance" in _DEFAULT_DB_REGISTRY

    def test_governance_db_path_is_on_the_state_root(self, tmp_path, monkeypatch):
        """BL-162 WO-1a-A: live state on the configured root, not under MK/.
        The ambient root is seeded to tmp so the operator's config is never read."""
        monkeypatch.setitem(state_root._CACHE, None, tmp_path / "state")
        spec = _DEFAULT_DB_REGISTRY["governance"]
        assert spec.db_path == tmp_path / "state" / "governance" / "governance.db"
        assert spec.db_path.parent == state_root.store_dir("governance")

    @pytest.mark.tier_b
    def test_governance_has_seeds_dir(self):
        """Governance must have seeds (unlike registry in Slice 0)."""
        spec = _DEFAULT_DB_REGISTRY["governance"]
        assert spec.seeds_dir is not None

    @pytest.mark.tier_b
    def test_governance_source_dirs_exist_on_disk(self):
        spec = _DEFAULT_DB_REGISTRY["governance"]
        assert spec.migrations_dir.is_dir()
        assert spec.seeds_dir.is_dir()

    @pytest.mark.tier_b
    def test_status_accepts_db_governance_choice(self, tmp_path, capsys):
        """`status --db governance` goes through argparse cleanly."""
        spec = DbSpec(
            name="governance",
            db_path=tmp_path / "governance.db",
            migrations_dir=_GOVERNANCE_DIR / "migrations",
            seeds_dir=_GOVERNANCE_DIR / "seeds",
            db_role="governance",
            schema_owner="MK",
        )
        rc = main(
            ["status", "--db", "governance"],
            db_registry={"governance": spec},
        )
        out, _ = capsys.readouterr()
        # DB not present in tmp_path → expect DB_MISSING classification
        assert rc == 1
        assert "governance | missing_empty" in out
        assert f"expected={expected_version(spec)}" in out


@pytest.mark.os_organism_proof("cross.persistence_library_surface.oracle")
class TestGovernanceMigration:

    def test_migration_creates_clients_table(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='clients'"
            ).fetchone()
            assert row is not None

    def test_migration_creates_all_columns(self, migrated_db):
        """All columns must exist; this set grows with each schema extension."""
        expected = {
            "client_id", "display_name", "client_type", "client_kind",
            "visible_in_ui",
            "max_lines", "max_bytes",
            "grants",  # Migration 007: replaces the two legacy approval columns
            "worker_authorized",
            "governance_authorized", "registry_authorized",
            "status",
            "description", "created_at", "updated_at", "updated_by",
            "workspace_root",  # Migration 003
        }  # Migration 006: +client_kind +status; -allow_full_file -ollama_authorized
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
                    "(client_id, client_type, client_kind, visible_in_ui, "
                    "created_at, updated_at) "
                    "VALUES ('external_9', 'external', 'external', 2, "
                    "'now', 'now')"
                )


class TestBl062Schema:
    """Migration 006: client_kind row-CHECK, status CHECK, client_bindings."""

    def _insert_client(self, conn, client_id, client_kind):
        conn.execute(
            "INSERT INTO clients "
            "(client_id, client_type, client_kind, created_at, updated_at) "
            "VALUES (?, ?, ?, 'now', 'now')",
            (client_id, client_kind, client_kind),
        )

    @pytest.mark.tier_b
    def test_client_kind_check_accepts_matching_prefix(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            self._insert_client(conn, "internal_9", "internal")
            self._insert_client(conn, "external_9", "external")
            rows = conn.execute(
                "SELECT client_id, client_kind FROM clients "
                "WHERE client_id IN ('internal_9', 'external_9') ORDER BY client_id"
            ).fetchall()
        assert rows == [("external_9", "external"), ("internal_9", "internal")]

    def test_client_kind_check_rejects_prefix_mismatch(self, migrated_db):
        """Row-CHECK pins client_kind to the client_id prefix."""
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                self._insert_client(conn, "external_9", "internal")

    def test_client_kind_check_rejects_bogus_kind(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                self._insert_client(conn, "internal_9", "bogus")

    def test_status_check_rejects_bogus_value(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO clients "
                    "(client_id, client_type, client_kind, status, "
                    "created_at, updated_at) "
                    "VALUES ('internal_9', 'internal', 'internal', 'bogus', "
                    "'now', 'now')"
                )

    @pytest.mark.tier_b
    def test_client_bindings_table_exists(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='client_bindings'"
            ).fetchone()
            assert row is not None

    @pytest.mark.tier_b
    def test_binding_kind_check_allows_active_modes(self, migrated_db):
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            self._insert_client(conn, "internal_9", "internal")
            for kind, value in (
                ("ip_allowlist", "127.0.0.1"),
                ("process_anchor", "anchor1"),
            ):
                conn.execute(
                    "INSERT INTO client_bindings "
                    "(client_id, binding_kind, binding_value) "
                    "VALUES ('internal_9', ?, ?)",
                    (kind, value),
                )
            kinds = {r[0] for r in conn.execute(
                "SELECT binding_kind FROM client_bindings WHERE client_id = 'internal_9'")}
        assert kinds == {"ip_allowlist", "process_anchor"}

    @pytest.mark.parametrize("reserved", ["signed_token", "hmac", "bogus"])
    def test_binding_kind_check_rejects_reserved(self, migrated_db, reserved):
        """Reserved crypto kinds are NOT permitted by the CHECK (comment-only
        seam)."""
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            self._insert_client(conn, "internal_9", "internal")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO client_bindings "
                    "(client_id, binding_kind, binding_value) "
                    "VALUES ('internal_9', ?, 'x')",
                    (reserved,),
                )

    def test_client_bindings_fk_enforced(self, migrated_db):
        """FK to clients rejects a binding for an unknown client (FK ON)."""
        with closing(sqlite3.connect(str(migrated_db.db_path))) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO client_bindings "
                    "(client_id, binding_kind, binding_value) "
                    "VALUES ('nonexistent_9', 'ip_allowlist', '127.0.0.1')"
                )


class TestGovernanceSeed:
    """Seed 001 — internal_0 bootstrap singleton. The former 7-slot
    roster was retired; the active roster is reconstructed via create_client on
    the apply-topology path, not from this seed."""

    @pytest.mark.tier_b
    def test_seed_creates_only_internal_0(self, seeded_db):
        """Exactly one row — the internal_0 bootstrap singleton."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            ids = [
                r[0] for r in conn.execute(
                    "SELECT client_id FROM clients"
                )
            ]
        assert ids == ["internal_0"]

    def test_seed_internal_0_is_bootstrap_admin(self, seeded_db):
        """internal_0 carries gov_auth=1, registry_auth=1, worker_auth=0
        (BL-079: admin interface, not a worker target)."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            row = conn.execute(
                "SELECT governance_authorized, registry_authorized, "
                "worker_authorized "
                "FROM clients WHERE client_id = 'internal_0'"
            ).fetchone()
        assert row == (1, 1, 0)

    @pytest.mark.tier_b
    def test_seed_internal_0_display_name_is_gepetto_ui(self, seeded_db):
        """Bootstrap-Admin identity is seeded directly (Charter v0.7 §3.3)."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            name = conn.execute(
                "SELECT display_name FROM clients WHERE client_id = 'internal_0'"
            ).fetchone()[0]
        assert name == "Gepetto_UI"

    @pytest.mark.tier_b
    def test_seed_internal_0_hidden_from_ui(self, seeded_db):
        """visible_in_ui=0 is pinned explicitly in the seed, not defaulted."""
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            v = conn.execute(
                "SELECT visible_in_ui FROM clients WHERE client_id = 'internal_0'"
            ).fetchone()[0]
        assert v == 0

    @pytest.mark.tier_b
    def test_seed_internal_0_is_internal_type(self, seeded_db):
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            row = conn.execute(
                "SELECT client_type, client_kind FROM clients "
                "WHERE client_id = 'internal_0'"
            ).fetchone()
        assert row == ("internal", "internal")

    @pytest.mark.tier_b
    def test_seed_row_marked_updated_by_seed(self, seeded_db):
        with closing(sqlite3.connect(str(seeded_db.db_path))) as conn:
            vals = {
                r[0] for r in conn.execute("SELECT updated_by FROM clients")
            }
        assert vals == {"seed"}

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
