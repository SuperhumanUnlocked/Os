# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Test-DB Factory Tests"
# DocType: "Test"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests.Testing"
# FilePath: "Gepetto/MK/governance/tests/test_testing.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Contract tests for make_test_governance_db. Pins the
#   workspace_root resolution heuristic for SlotActivation: explicit
#   activation value wins, else default applies to bound slots only.
# Version: "1.0.0"
# DocID: "test-mk-governance-testing-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""Contract tests for the MK governance test-DB factory.

Scope: workspace_root resolution heuristic. Older fields (display_name,
approvals, governance_authorized) are exercised indirectly by every test
fixture in the repo and need no dedicated contract test here.
"""

from __future__ import annotations

from pathlib import Path

from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _read_workspace_root(db_path: Path, slot: str) -> str | None:
    """Return ``clients.workspace_root`` for one slot, or None."""
    store = MKStore(db_path)
    client = store.get_client(slot)
    assert client is not None, f"slot {slot} missing from seeded DB"
    return client.workspace_root


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestDefaultWorkspaceRoot:
    """BL-051 AP-6 default_workspace_root resolution heuristic (beta)."""

    def test_default_applied_to_bound_slots(self, tmp_path):
        """Bound slot (display_name set) without explicit workspace_root
        receives the factory's default_workspace_root."""
        ws = tmp_path / "ws"
        ws.mkdir()
        db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=ws,
            activate=[
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                ),
            ],
        )
        assert _read_workspace_root(db, "external_1") == str(ws)

    def test_unbound_slot_stays_null(self, tmp_path):
        """Reserved/unbound slot (display_name is None) keeps
        workspace_root=NULL even when default_workspace_root is set.

        SlotActivation here only sets governance_authorized — no
        display_name is provided, so the slot is not bound.
        """
        ws = tmp_path / "ws"
        ws.mkdir()
        db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=ws,
            activate=[
                SlotActivation(
                    slot="external_3",
                    governance_authorized=True,
                ),
            ],
        )
        assert _read_workspace_root(db, "external_3") is None

    def test_explicit_workspace_root_overrides_default(self, tmp_path):
        """An explicit non-None SlotActivation.workspace_root wins
        over the factory default — even when the slot is bound."""
        ws = tmp_path / "ws"
        ws.mkdir()
        explicit = tmp_path / "explicit"
        explicit.mkdir()
        db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=ws,
            activate=[
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                    workspace_root=str(explicit),
                ),
            ],
        )
        assert _read_workspace_root(db, "external_1") == str(explicit)

    def test_no_default_no_explicit_stays_null(self, tmp_path):
        """Without default_workspace_root and without explicit value,
        even bound slots stay NULL — backward-compatible behaviour for
        existing fixtures that have not adopted the new parameter yet.
        """
        db = provision_test_governance_db(
            tmp_path,
            activate=[
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                ),
            ],
        )
        assert _read_workspace_root(db, "external_1") is None

    def test_default_applied_to_seed_bound_slot_without_display_name_in_activation(self, tmp_path):
        """Heuristic β': internal_0 carries display_name='Gepetto_UI' from
        Seed 001 + Migration 002. An activation that only toggles approvals
        (no explicit display_name) must still trigger the default workspace
        root, because the slot IS bound at the DB level.

        Regression guard for BL-051 AP-6 fixture migration: many test
        fixtures activate internal_0 only via approval flags and rely on
        this heuristic to receive a workspace boundary.
        """
        ws = tmp_path / "ws"
        ws.mkdir()
        db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=ws,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
        )
        assert _read_workspace_root(db, "internal_0") == str(ws)


class TestProvisionBootstrapOnly:
    """BL-088 AP-1 shared helper: bootstrap-only base + create_client roster.

    Proves the helper does NOT apply the 7-slot production seed — a DB built
    this way contains only internal_0 plus the explicitly requested roster,
    each provisioned through the public create_client path.
    """

    def test_no_roster_is_bootstrap_singleton(self, tmp_path):
        """With no roster, the DB holds exactly internal_0 (bootstrap-only)."""
        db = provision_test_governance_db(tmp_path)
        store = MKStore(db)
        assert {c.client_id for c in store.list_clients()} == {"internal_0"}

    def test_bootstrap_row_matches_seed_shape(self, tmp_path):
        """internal_0 carries its Bootstrap-Admin fields (mirrors Seed 001)."""
        db = provision_test_governance_db(tmp_path)
        boot = MKStore(db).get_client("internal_0")
        assert boot is not None
        assert boot.display_name == "Gepetto_UI"
        assert boot.worker_authorized is True
        assert boot.governance_authorized is True
        assert boot.registry_authorized is True
        assert boot.visible_in_ui is False

    def test_requested_roster_created_with_dummy_bindings(self, tmp_path):
        """Requested slots exist as active clients with a kind-correct binding;
        no phantom seed slots appear."""
        db = provision_test_governance_db(
            tmp_path, clients=["internal_2", "external_1"]
        )
        store = MKStore(db)
        assert {c.client_id for c in store.list_clients()} == {
            "internal_0", "internal_2", "external_1",
        }
        internal_binding = store.list_bindings("internal_2", active_only=True)
        external_binding = store.list_bindings("external_1", active_only=True)
        assert [b.binding_kind for b in internal_binding] == ["ip_allowlist"]
        assert [b.binding_kind for b in external_binding] == ["process_anchor"]

    def test_activation_provisions_and_sets_fields(self, tmp_path):
        """A slot named only in activate= is provisioned, then its setters run."""
        db = provision_test_governance_db(
            tmp_path,
            activate=[SlotActivation(slot="external_1", display_name="Claude")],
        )
        store = MKStore(db)
        assert {c.client_id for c in store.list_clients()} == {
            "internal_0", "external_1",
        }
        assert store.get_client("external_1").display_name == "Claude"
