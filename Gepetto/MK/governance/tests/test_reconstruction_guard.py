# ---
# Header_Standard: "V1.4"
# Title: "Governance Reconstruction Visibility Guard"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_reconstruction_guard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-088 AP-2b guard: pins the visible_in_ui distribution produced by the
#   full reconstruction chain (migrate -> seed(internal_0) -> apply-topology ->
#   authz manifest), NOT the SQLite column default. After the seed was reduced
#   to the internal_0 singleton, the active roster's visibility is coincidental
#   (create_client leaves visible_in_ui at the column DEFAULT 1); this test
#   makes that coincidence a bounded, tested invariant.
# DocID: "bca6510a160000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyApply"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Reconstruction visibility guard (BL-088 AP-2b, concept Testing/D4).

Exercises the canonical from-scratch chain on a scratch governance.db and
asserts the *reconstructed* visibility distribution:

  * internal_0 (bootstrap admin, seeded)      -> visible_in_ui = 0
  * active roster (internal_2 / external_1 /   -> visible_in_ui = 1
    external_2, provisioned via create_client)
  * dropped spares (external_3 / internal_3)   -> absent (no phantom rows)

Rationale (concept Design): the active roster's visible=1 survival holds only
while the column default is 1. This test pins the reconstruction truth so the
luck becomes a bounded invariant, decoupled from the SQLite default.
"""
from __future__ import annotations

import json
from pathlib import Path

from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.topology_apply import load_and_apply_topology
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

# tests/ -> governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]

# Active roster fixture: one internal (ip_allowlist) + two external
# (process_anchor) clients -- kind-consistent so create_client accepts them.
_TOPOLOGY = {
    "version": 1,
    "clients": [
        {
            "client_id": "internal_2",
            "client_kind": "internal",
            "workspace_root": None,
            "bindings": [{
                "binding_kind": "ip_allowlist",
                "binding_value": "127.0.0.1",
                "status": "active",
            }],
        },
        {
            "client_id": "external_1",
            "client_kind": "external",
            "workspace_root": None,
            "bindings": [{
                "binding_kind": "process_anchor",
                "binding_value": "anchor-external-1",
                "status": "active",
            }],
        },
        {
            "client_id": "external_2",
            "client_kind": "external",
            "workspace_root": None,
            "bindings": [{
                "binding_kind": "process_anchor",
                "binding_value": "anchor-external-2",
                "status": "active",
            }],
        },
    ],
}


def _reconstruct(tmp_path: Path) -> Path:
    """migrate -> seed(internal_0) -> apply-topology(fixture) + authz manifest."""
    db_path = tmp_path / "governance.db"
    MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    topo_path = tmp_path / "client_topology.local.json"
    topo_path.write_text(json.dumps(_TOPOLOGY), encoding="utf-8")
    # load_and_apply_topology applies the topology (stage 2) then the shipped
    # authz manifest (stage 3) -- the real reconstruction chain minus the
    # registry import (out of scope for a visibility guard).
    load_and_apply_topology(db_path=db_path, topology_path=topo_path)
    return db_path


class TestReconstructionVisibilityGuard:
    def test_bootstrap_admin_hidden(self, tmp_path):
        store = MKStore(_reconstruct(tmp_path))
        internal_0 = store.get_client("internal_0")
        assert internal_0 is not None
        assert internal_0.visible_in_ui is False

    def test_active_roster_visible(self, tmp_path):
        store = MKStore(_reconstruct(tmp_path))
        for cid in ("internal_2", "external_1", "external_2"):
            client = store.get_client(cid)
            assert client is not None, f"{cid} missing after reconstruction"
            assert client.visible_in_ui is True, (
                f"{cid} expected visible_in_ui=1 after reconstruction"
            )

    def test_no_phantom_spare_rows(self, tmp_path):
        store = MKStore(_reconstruct(tmp_path))
        assert store.get_client("external_3") is None
        assert store.get_client("internal_3") is None

    def test_reconstructed_roster_is_exactly_bootstrap_plus_topology(self, tmp_path):
        store = MKStore(_reconstruct(tmp_path))
        ids = {c.client_id for c in store.list_clients()}
        assert ids == {"internal_0", "internal_2", "external_1", "external_2"}
