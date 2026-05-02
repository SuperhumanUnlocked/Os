# ---
# Header_Standard: "V1.4"
# Title: "MKStore Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for MKStore read API (BL-046 Slice 1 A-3). Covers init
#   failure modes, get_client lookup semantics, list_clients filtering
#   and ordering, and Client dataclass projection completeness.
# DocID: "bca6510a080000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Models"
#   - "Gepetto.MK.Governance.Slots"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``Gepetto.MK.governance.store.MKStore`` (BL-046 Slice 1 A-3)."""
from __future__ import annotations

from dataclasses import FrozenInstanceError, fields, is_dataclass
from pathlib import Path

import pytest

from Gepetto.MK.governance.models import Client
from Gepetto.MK.governance.slots import ALL_SLOTS
from Gepetto.MK.governance.store import MKStore
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

# tests/ -> governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]


# ==========================================================================
# Fixtures
# ==========================================================================


@pytest.fixture
def seeded_db_path(tmp_path):
    """Tmp-path DB with migration 001 + seed 001 applied."""
    db_path = tmp_path / "governance.db"
    MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    return db_path


@pytest.fixture
def mkstore(seeded_db_path):
    return MKStore(seeded_db_path)


# ==========================================================================
# TestMKStoreInit
# ==========================================================================


class TestMKStoreInit:
    """Constructor behaviour — fail-fast on missing DB."""

    def test_raises_filenotfound_on_missing_db(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            MKStore(tmp_path / "does_not_exist.db")

    def test_accepts_seeded_db(self, seeded_db_path):
        store = MKStore(seeded_db_path)
        assert store.db_path == seeded_db_path

    def test_error_message_suggests_persistence_cli_bootstrap(self, tmp_path):
        """The error guides the operator to the recovery command."""
        with pytest.raises(FileNotFoundError, match="migrate up"):
            MKStore(tmp_path / "missing.db")


# ==========================================================================
# TestGetClient
# ==========================================================================


class TestGetClient:
    """``get_client`` — single-row lookup semantics."""

    def test_returns_client_for_valid_slot(self, mkstore):
        client = mkstore.get_client("internal_0")
        assert isinstance(client, Client)
        assert client.client_id == "internal_0"

    def test_returns_none_for_unknown_slot(self, mkstore):
        assert mkstore.get_client("external_99") is None

    def test_returns_none_for_legacy_client_id(self, mkstore):
        """Legacy IDs replaced by Slice 1 return None (no DB row)."""
        for legacy in (
            "spark_llm", "claude_desktop", "chatgpt_desktop", "gepetto_ui",
        ):
            assert mkstore.get_client(legacy) is None, (
                f"{legacy} should not be findable"
            )

    def test_returns_none_for_empty_string(self, mkstore):
        assert mkstore.get_client("") is None

    def test_sql_injection_attempt_returns_none(self, mkstore):
        """Parameterised query — injection string is a literal lookup miss."""
        assert mkstore.get_client("'; DROP TABLE clients; --") is None
        # Verify clients table still has its rows
        assert len(mkstore.list_clients()) == 7

    def test_internal_0_carries_bootstrap_admin_identity(self, mkstore):
        """Post-seed, internal_0 is the Gepetto_UI admin with all authz set."""
        client = mkstore.get_client("internal_0")
        assert client is not None
        assert client.display_name == "Gepetto_UI"
        assert client.client_type == "internal"
        assert client.visible_in_ui is False
        assert client.governance_authorized is True
        assert client.registry_authorized is True
        assert client.worker_authorized is True

    def test_internal_2_is_worker_slot(self, mkstore):
        """internal_2 has worker_authorized=1 only (Concept v0.5.1 §3.6)."""
        client = mkstore.get_client("internal_2")
        assert client is not None
        assert client.worker_authorized is True
        assert client.governance_authorized is False
        assert client.registry_authorized is False

    def test_external_slot_display_name_is_null_post_seed(self, mkstore):
        """Non-admin display_names are NULL until A-6 runs migrate-from-yaml."""
        client = mkstore.get_client("external_1")
        assert client is not None
        assert client.display_name is None

    def test_internal_0_has_policy_role_admin(self, mkstore):
        """Migration 002 seeds internal_0.policy_role = 'admin'."""
        client = mkstore.get_client("internal_0")
        assert client is not None
        assert client.policy_role == "admin"

    def test_workspace_root_is_null_post_migration(self, mkstore):
        """BL-051 AP-1: Migration 003 is schema-only, no pre-fill.

        Every slot starts at NULL after migration. Pre-fill happens via
        ``bootstrap.pre_fill_workspace_root_bl051`` (operator-invoked CLI
        subcommand), which runs separately. The Read-API surface
        ``MKStore.get_client`` projects NULL through as Python ``None``.
        """
        for slot in (
            "external_1", "external_2", "external_3",
            "internal_0", "internal_1", "internal_2", "internal_3",
        ):
            client = mkstore.get_client(slot)
            assert client is not None
            assert client.workspace_root is None, (
                f"{slot}.workspace_root expected None, "
                f"got {client.workspace_root!r}"
            )

    def test_reserved_and_unmigrated_slots_have_null_policy_role(self, mkstore):
        """All slots except internal_0 have policy_role=None post-seed.

        external_1/2 and internal_2 will be set by migrate-from-yaml (B-1c);
        external_3, internal_1, internal_3 remain NULL as reserved slots.
        """
        for slot in (
            "external_1", "external_2", "external_3",
            "internal_1", "internal_2", "internal_3",
        ):
            client = mkstore.get_client(slot)
            assert client is not None
            assert client.policy_role is None, (
                f"{slot}.policy_role expected None, got {client.policy_role!r}"
            )

    def test_boolean_fields_are_python_bools(self, mkstore):
        """SQLite INTEGER 0/1 is cast to Python bool for type fidelity."""
        client = mkstore.get_client("internal_0")
        assert client is not None
        assert isinstance(client.governance_authorized, bool)
        assert isinstance(client.visible_in_ui, bool)
        assert isinstance(client.allow_full_file, bool)
        # Identity checks — not just truthy
        assert client.governance_authorized is True
        assert client.visible_in_ui is False


# ==========================================================================
# TestListClients
# ==========================================================================


class TestListClients:
    """``list_clients`` — bulk read with optional visibility filter."""

    def test_returns_seven_slots(self, mkstore):
        assert len(mkstore.list_clients()) == 7

    def test_slot_ids_equal_ALL_SLOTS(self, mkstore):
        clients = mkstore.list_clients()
        assert {c.client_id for c in clients} == ALL_SLOTS

    def test_ordered_by_client_id_ascending(self, mkstore):
        ids = [c.client_id for c in mkstore.list_clients()]
        assert ids == sorted(ids)

    def test_returns_list_not_generator(self, mkstore):
        result = mkstore.list_clients()
        assert isinstance(result, list)

    def test_visible_only_filters_correctly(self, mkstore):
        """All returned clients have visible_in_ui=True."""
        visible = mkstore.list_clients(visible_only=True)
        for c in visible:
            assert c.visible_in_ui is True

    def test_visible_only_matches_concept_v051_spec(self, mkstore):
        """Per Concept v0.5.1 §3.6: external_1/2 + internal_1/2 visible."""
        visible = mkstore.list_clients(visible_only=True)
        assert {c.client_id for c in visible} == {
            "external_1", "external_2", "internal_1", "internal_2",
        }

    def test_visible_only_false_returns_all(self, mkstore):
        assert len(mkstore.list_clients(visible_only=False)) == 7
        # Default kwarg = False
        assert len(mkstore.list_clients()) == 7


# ==========================================================================
# TestClientProjection
# ==========================================================================


class TestClientProjection:
    """Row-to-Client projection completeness."""

    def test_returned_client_is_frozen_dataclass(self, mkstore):
        client = mkstore.get_client("internal_0")
        assert is_dataclass(client)
        with pytest.raises(FrozenInstanceError):
            client.client_id = "mutated"  # type: ignore[misc]

    def test_projection_populates_every_dataclass_field(self, mkstore):
        """No Client field is silently missing from the SQL projection."""
        client = mkstore.get_client("internal_0")
        assert client is not None
        expected = {f.name for f in fields(Client)}
        actual = set(vars(client).keys())
        assert actual == expected

    def test_list_and_get_return_same_type(self, mkstore):
        single = mkstore.get_client("internal_0")
        listed = mkstore.list_clients()
        assert isinstance(single, Client)
        assert all(isinstance(c, Client) for c in listed)
