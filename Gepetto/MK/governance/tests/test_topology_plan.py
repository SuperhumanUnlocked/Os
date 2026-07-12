# ---
# Header_Standard: "V1.4"
# Title: "Topology Planner (plan/execute split) Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_topology_plan.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-079 AP-1 planner suite: (a) plan/execute equivalence -- refactored apply
#   reproduces the pre-refactor DB state (golden captured 2026-07-12 before the
#   split); (b) planner coverage -- the plan touches every field apply writes
#   (regression guard vs apply gaining unplanned writes); (c) loader identity --
#   the planner consumes the exact topology/manifest objects apply loaded, no
#   re-parse, and is file/store-free.
# DocID: "bca6510a1b0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyPlan"
#   - "Gepetto.MK.Governance.TopologyApply"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import fields
from pathlib import Path

from Gepetto.MK.governance import topology_apply as ta
from Gepetto.MK.governance import topology_plan as tp
from Gepetto.MK.governance.authz_manifest import DEFAULT_MANIFEST_PATH, load_manifest
from Gepetto.MK.governance.identity import BindingKind, BindingSpec, LifecycleStatus
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.topology_apply import load_and_apply_topology
from Gepetto.MK.governance.topology_local import (
    ClientTopology,
    TopologyBinding,
    TopologyClient,
)
from Gepetto.MK.governance.topology_plan import (
    ClientProvision,
    GrantIntent,
    TopologyPlan,
    build_topology_plan,
)
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]

# Fixture exercising every apply write-path: create-missing (internal_4),
# replace-existing is covered by the reconstruction's create + re-derivation, a
# non-null workspace_root (internal_2, internal_4) AND clients with none
# (externals), plus the manifest grant step (internal_0 protected, internal_2
# worker). internal/ip_allowlist + external/process_anchor keep create_client's
# kind<->binding invariant happy.
_TOPOLOGY_CLIENTS = [
    {"client_id": "internal_2", "client_kind": "internal", "workspace_root": "D:\\Lab",
     "bindings": [
         {"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"},
         {"binding_kind": "ip_allowlist", "binding_value": "192.168.50.197", "status": "active"},
     ]},
    {"client_id": "external_1", "client_kind": "external", "workspace_root": None,
     "bindings": [
         {"binding_kind": "process_anchor", "binding_value": "anchor-external-1", "status": "active"},
     ]},
    {"client_id": "external_2", "client_kind": "external", "workspace_root": None,
     "bindings": [
         {"binding_kind": "process_anchor", "binding_value": "anchor-external-2", "status": "active"},
     ]},
    {"client_id": "internal_4", "client_kind": "internal", "workspace_root": "D:\\W4",
     "bindings": [
         {"binding_kind": "ip_allowlist", "binding_value": "10.0.0.4", "status": "active"},
     ]},
]

# GOLDEN: full governance.db state produced by the PRE-REFACTOR apply_topology on
# the fixture above (migrate -> seed(internal_0) -> apply-topology + shipped authz
# manifest). Captured 2026-07-12 before the plan/execute split; this is the
# equivalence oracle -- refactored apply must reproduce it byte-for-byte.
_GOLDEN_CLIENTS = {
    "external_1": {"client_kind": "external", "client_type": "external",
                   "worker_authorized": 0, "governance_authorized": 0,
                   "registry_authorized": 0, "workspace_root": None, "visible_in_ui": 1},
    "external_2": {"client_kind": "external", "client_type": "external",
                   "worker_authorized": 0, "governance_authorized": 0,
                   "registry_authorized": 0, "workspace_root": None, "visible_in_ui": 1},
    "internal_0": {"client_kind": "internal", "client_type": "internal",
                   "worker_authorized": 0, "governance_authorized": 1,
                   "registry_authorized": 1, "workspace_root": None, "visible_in_ui": 0},
    "internal_2": {"client_kind": "internal", "client_type": "internal",
                   "worker_authorized": 1, "governance_authorized": 0,
                   "registry_authorized": 0, "workspace_root": "D:\\Lab", "visible_in_ui": 1},
    "internal_4": {"client_kind": "internal", "client_type": "internal",
                   "worker_authorized": 0, "governance_authorized": 0,
                   "registry_authorized": 0, "workspace_root": "D:\\W4", "visible_in_ui": 1},
}
_GOLDEN_BINDINGS = {
    "external_1": {("process_anchor", "anchor-external-1", "active")},
    "external_2": {("process_anchor", "anchor-external-2", "active")},
    "internal_2": {("ip_allowlist", "127.0.0.1", "active"),
                   ("ip_allowlist", "192.168.50.197", "active")},
    "internal_4": {("ip_allowlist", "10.0.0.4", "active")},
}


def _write_topology(dir_path: Path) -> Path:
    p = dir_path / "client_topology.local.json"
    p.write_text(json.dumps({"version": 1, "clients": _TOPOLOGY_CLIENTS}), encoding="utf-8")
    return p


def _reconstruct(tmp_path: Path) -> Path:
    """Production chain: migrate -> seed(internal_0) -> apply-topology(fixture)."""
    db_path = tmp_path / "governance.db"
    MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    load_and_apply_topology(db_path=db_path, topology_path=_write_topology(tmp_path))
    return db_path


def _dump_state(db_path: Path):
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        clients = {}
        for r in conn.execute(
            "SELECT client_id, client_kind, client_type, worker_authorized, "
            "governance_authorized, registry_authorized, workspace_root, "
            "visible_in_ui FROM clients"
        ):
            d = dict(r)
            clients[d.pop("client_id")] = d
        bindings = {}
        for r in conn.execute(
            "SELECT client_id, binding_kind, binding_value, status FROM client_bindings"
        ):
            bindings.setdefault(r["client_id"], set()).add(
                (r["binding_kind"], r["binding_value"], r["status"])
            )
    return clients, bindings


def _make_topology() -> ClientTopology:
    """Hand-built ClientTopology (no file) -- proves the planner is I/O-free."""
    clients = tuple(
        TopologyClient(
            client_id=c["client_id"],
            client_kind=c["client_kind"],
            workspace_root=c["workspace_root"],
            bindings=tuple(
                TopologyBinding(b["binding_kind"], b["binding_value"], b["status"])
                for b in c["bindings"]
            ),
        )
        for c in _TOPOLOGY_CLIENTS
    )
    return ClientTopology(
        version=1, clients=clients, template_only=False, source_path=Path("in-memory"),
    )


# ---------------------------------------------------------------------------
# (a) plan/execute equivalence -- refactored apply == pre-refactor golden
# ---------------------------------------------------------------------------

class TestPlanExecuteEquivalence:
    def test_refactored_apply_reproduces_golden_state(self, tmp_path):
        clients, bindings = _dump_state(_reconstruct(tmp_path))
        # workspace_root: sqlite NULL -> None, matches golden's None.
        assert clients == _GOLDEN_CLIENTS
        assert bindings == _GOLDEN_BINDINGS

    def test_reapply_is_idempotent_against_golden(self, tmp_path):
        # Re-running plan->execute against the same file drifts nothing.
        db_path = _reconstruct(tmp_path)
        load_and_apply_topology(db_path=db_path, topology_path=_write_topology(tmp_path))
        clients, bindings = _dump_state(db_path)
        assert clients == _GOLDEN_CLIENTS
        assert bindings == _GOLDEN_BINDINGS


# ---------------------------------------------------------------------------
# (b) planner coverage -- plan touches every field apply writes
# ---------------------------------------------------------------------------

class TestPlannerCoverage:
    def test_provision_fields_are_exactly_the_planned_write_surface(self):
        # Regression guard: if apply starts writing a new clients field, this set
        # must grow with it (or apply and plan diverge). visible_in_ui is
        # deliberately ABSENT here -- AP-2 adds it to both apply and this set.
        assert {f.name for f in fields(ClientProvision)} == {
            "client_id", "client_kind", "bindings", "workspace_root",
        }

    def test_provisions_mirror_topology_per_client(self):
        plan = build_topology_plan(_make_topology(), load_manifest(DEFAULT_MANIFEST_PATH))
        by_id = {p.client_id: p for p in plan.clients}
        assert set(by_id) == {"internal_2", "external_1", "external_2", "internal_4"}
        assert by_id["internal_2"].client_kind == "internal"          # raw str (kind convert is execute-only)
        assert by_id["internal_2"].workspace_root == "D:\\Lab"
        assert by_id["external_1"].workspace_root is None
        assert by_id["internal_2"].bindings == (
            BindingSpec(BindingKind("ip_allowlist"), "127.0.0.1", LifecycleStatus("active")),
            BindingSpec(BindingKind("ip_allowlist"), "192.168.50.197", LifecycleStatus("active")),
        )
        assert by_id["external_1"].bindings == (
            BindingSpec(BindingKind("process_anchor"), "anchor-external-1", LifecycleStatus("active")),
        )

    def test_grants_cover_every_authz_column_the_manifest_sets(self):
        plan = build_topology_plan(_make_topology(), load_manifest(DEFAULT_MANIFEST_PATH))
        # Shipped manifest: internal_0 {worker0, gov1, reg1}, internal_2 {worker1, gov0, reg0}.
        assert set(plan.grants) == {
            GrantIntent("internal_0", "worker_authorized", False),
            GrantIntent("internal_0", "governance_authorized", True),
            GrantIntent("internal_0", "registry_authorized", True),
            GrantIntent("internal_2", "worker_authorized", True),
            GrantIntent("internal_2", "governance_authorized", False),
            GrantIntent("internal_2", "registry_authorized", False),
        }
        # Every manifest client's three authz columns are represented.
        for cid in ("internal_0", "internal_2"):
            cols = {g.column for g in plan.grants if g.client_id == cid}
            assert cols == {"worker_authorized", "governance_authorized", "registry_authorized"}

    def test_bootstrap_protected_strip_is_excluded_from_grants(self):
        # A manifest that tries to strip internal_0 gov/registry: apply refuses
        # those two writes, so the plan must not list them (worker still planned).
        manifest = {"version": 1, "roles": {
            "internal_0": {"required": True, "worker": False, "governance": False, "registry": False},
        }}
        plan = build_topology_plan(_make_topology(), manifest)
        assert plan.grants == (GrantIntent("internal_0", "worker_authorized", False),)


# ---------------------------------------------------------------------------
# (c) loader identity -- planner consumes apply's parsed objects, no re-parse
# ---------------------------------------------------------------------------

class TestLoaderIdentity:
    def test_planner_receives_the_exact_loaded_objects(self, tmp_path, monkeypatch):
        db_path = tmp_path / "governance.db"
        MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
        apply_seeds(
            db_path, seeds_dir=_GOVERNANCE_DIR / "seeds",
            expected_version=expected_version(_GOVERNANCE_SPEC), force=False,
            db_name="governance",
        )
        topo_path = _write_topology(tmp_path)

        real_load_topo = ta.load_client_topology
        real_load_manifest = ta.load_manifest
        real_build = ta.build_topology_plan
        seen: dict = {}

        def spy_load_topo(path, **kw):
            obj = real_load_topo(path, **kw)
            seen["loaded_topology"] = obj
            return obj

        def spy_load_manifest(path):
            obj = real_load_manifest(path)
            seen["loaded_manifest"] = obj
            return obj

        def spy_build(topology, authz_manifest):
            seen["build_topology"] = topology
            seen["build_manifest"] = authz_manifest
            return real_build(topology, authz_manifest)

        monkeypatch.setattr(ta, "load_client_topology", spy_load_topo)
        monkeypatch.setattr(ta, "load_manifest", spy_load_manifest)
        monkeypatch.setattr(ta, "build_topology_plan", spy_build)

        load_and_apply_topology(db_path=db_path, topology_path=topo_path)

        # Same objects, by identity -- the planner did not re-load or re-parse.
        assert seen["build_topology"] is seen["loaded_topology"]
        assert seen["build_manifest"] is seen["loaded_manifest"]

    def test_planner_module_is_file_and_store_free(self):
        # The planner owns no loader and no I/O surface: it cannot re-parse.
        assert not hasattr(tp, "load_client_topology")
        assert not hasattr(tp, "load_manifest")
        assert not hasattr(tp, "json")
        assert not hasattr(tp, "MKStore")

    def test_build_plan_consumes_parsed_structures_not_paths(self):
        # Pure call with hand-built objects (no files, no DB) yields a full plan.
        plan = build_topology_plan(_make_topology(), load_manifest(DEFAULT_MANIFEST_PATH))
        assert isinstance(plan, TopologyPlan)
        assert len(plan.clients) == 4
        assert len(plan.grants) == 6
