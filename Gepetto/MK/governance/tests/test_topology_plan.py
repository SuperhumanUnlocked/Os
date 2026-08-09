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
#   BL-079 AP-1/AP-2 planner suite: (a) plan/execute equivalence -- the real apply
#   (via the reconstruction oracle) reproduces the captured full DB state incl.
#   approvals + visibility (golden regenerated 2026-07-12 via the pre-capture
#   procedure after AP-2); (b) planner coverage -- the plan touches every field
#   apply writes (regression guard); (c) loader identity -- planner + oracle
#   consume the exact topology/manifest objects apply loaded, no re-parse.
# DocID: "bca6510a1b0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyPlan"
#   - "Gepetto.MK.Governance.TopologyApply"
#   - "Gepetto.MK.Governance.ReconstructionOracle"
# DependsOn:
#   - "pip:pytest"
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
from Gepetto.MK.governance.reconstruction_oracle import build_reconstruction_oracle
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

# Fixture exercising every apply write-path: create-missing (internal_4);
# workspace_root non-null (internal_2, internal_4) AND null (externals); the
# manifest grant step (worker internal_2-only; approvals revoked 0/0 for all --
# AP-3 posture); all three visibility inputs -- declared true (external_1),
# declared false on a CREATED client (external_2), absent => default true
# (internal_2, internal_4); and display_name declared (Spark/Claude/Node4) vs
# absent => no write / column NULL (external_2). internal_0 is seeded, not in-topology.
_TOPOLOGY_CLIENTS = [
    {"client_id": "internal_2", "client_kind": "internal", "workspace_root": "D:\\Lab",
     "display_name": "Spark", "description": "Local LLMs on Spark via HTTP",
     "bindings": [
         {"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"},
         {"binding_kind": "ip_allowlist", "binding_value": "192.168.50.197", "status": "active"},
     ]},
    {"client_id": "external_1", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True, "display_name": "Claude",
     "bindings": [
         {"binding_kind": "process_anchor", "binding_value": "anchor-external-1", "status": "active"},
     ]},
    {"client_id": "external_2", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": False,
     "bindings": [
         {"binding_kind": "process_anchor", "binding_value": "anchor-external-2", "status": "active"},
     ]},
    {"client_id": "internal_4", "client_kind": "internal", "workspace_root": "D:\\W4",
     "display_name": "Node4",
     "bindings": [
         {"binding_kind": "ip_allowlist", "binding_value": "10.0.0.4", "status": "active"},
     ]},
]

# GOLDEN: full governance.db state the production chain (migrate -> seed(internal_0)
# -> apply real topology+manifest) produces on the fixture above. REGENERATED
# 2026-07-12 via the pre-capture procedure after AP-5x (description into topology;
# only internal_2 declares one, the rest stay NULL) -- captured, never hand-edited.
# This is the equivalence oracle: the real apply must reproduce it byte-for-byte.
_GOLDEN_CLIENTS = {
    "external_1": {"display_name": "Claude", "description": None, "client_kind": "external", "client_type": "external",
                   "worker_authorized": 0, "governance_authorized": 0, "registry_authorized": 0,
                   "read_auto_approve": 0, "write_auto_approve": 0,
                   "workspace_root": None, "visible_in_ui": 1},
    "external_2": {"display_name": None, "description": None, "client_kind": "external", "client_type": "external",
                   "worker_authorized": 0, "governance_authorized": 0, "registry_authorized": 0,
                   "read_auto_approve": 0, "write_auto_approve": 0,
                   "workspace_root": None, "visible_in_ui": 0},
    "internal_0": {"display_name": "Gepetto_UI", "description": None, "client_kind": "internal", "client_type": "internal",
                   "worker_authorized": 0, "governance_authorized": 1, "registry_authorized": 1,
                   "read_auto_approve": 0, "write_auto_approve": 0,
                   "workspace_root": None, "visible_in_ui": 0},
    "internal_2": {"display_name": "Spark", "description": "Local LLMs on Spark via HTTP", "client_kind": "internal", "client_type": "internal",
                   "worker_authorized": 1, "governance_authorized": 0, "registry_authorized": 0,
                   "read_auto_approve": 0, "write_auto_approve": 0,
                   "workspace_root": "D:\\Lab", "visible_in_ui": 1},
    "internal_4": {"display_name": "Node4", "description": None, "client_kind": "internal", "client_type": "internal",
                   "worker_authorized": 0, "governance_authorized": 0, "registry_authorized": 0,
                   "read_auto_approve": 0, "write_auto_approve": 0,
                   "workspace_root": "D:\\W4", "visible_in_ui": 1},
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


def _dump_state(db_path: Path):
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        clients = {}
        for r in conn.execute(
            "SELECT client_id, display_name, description, client_kind, client_type, "
            "worker_authorized, governance_authorized, registry_authorized, "
            "read_auto_approve, write_auto_approve, workspace_root, visible_in_ui "
            "FROM clients"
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
            visible_in_ui=c.get("visible_in_ui", True),
            display_name=c.get("display_name", None),
            description=c.get("description", None),
        )
        for c in _TOPOLOGY_CLIENTS
    )
    return ClientTopology(
        version=1, clients=clients, template_only=False, source_path=Path("in-memory"),
    )


# ---------------------------------------------------------------------------
# (a) plan/execute equivalence -- real apply reproduces the regenerated golden
# ---------------------------------------------------------------------------

class TestPlanExecuteEquivalence:
    def test_apply_reproduces_golden_state(self, tmp_path):
        db_path = build_reconstruction_oracle(tmp_path, topology_path=_write_topology(tmp_path)).db_path
        clients, bindings = _dump_state(db_path)
        assert clients == _GOLDEN_CLIENTS
        assert bindings == _GOLDEN_BINDINGS

    def test_reapply_is_idempotent_against_golden(self, tmp_path):
        topo = _write_topology(tmp_path)
        db_path = build_reconstruction_oracle(tmp_path, topology_path=topo).db_path
        # Re-run apply against the same file: plan->execute drifts nothing.
        ta.load_and_apply_topology(db_path=db_path, topology_path=topo)
        clients, bindings = _dump_state(db_path)
        assert clients == _GOLDEN_CLIENTS
        assert bindings == _GOLDEN_BINDINGS


# ---------------------------------------------------------------------------
# (b) planner coverage -- plan touches every field apply writes
# ---------------------------------------------------------------------------

class TestPlannerCoverage:
    def test_provision_fields_are_exactly_the_planned_write_surface(self):
        # Regression guard: if apply starts writing a new clients field, this set
        # must grow with it (or apply and plan diverge). Approvals are NOT here --
        # they are per-client grants carried in plan.grants, not per-provision.
        assert {f.name for f in fields(ClientProvision)} == {
            "client_id", "client_kind", "bindings", "workspace_root",
            "visible_in_ui", "display_name", "description",
        }

    def test_provisions_mirror_topology_per_client(self):
        plan = build_topology_plan(_make_topology(), load_manifest(DEFAULT_MANIFEST_PATH))
        by_id = {p.client_id: p for p in plan.clients}
        assert set(by_id) == {"internal_2", "external_1", "external_2", "internal_4"}
        assert by_id["internal_2"].client_kind == "internal"     # raw str (kind convert is execute-only)
        assert by_id["internal_2"].workspace_root == "D:\\Lab"
        assert by_id["external_1"].workspace_root is None
        assert by_id["external_1"].visible_in_ui is True         # declared true
        assert by_id["external_2"].visible_in_ui is False        # declared false
        assert by_id["internal_2"].visible_in_ui is True         # absent -> default true
        assert by_id["internal_2"].display_name == "Spark"       # declared
        assert by_id["external_2"].display_name is None          # absent -> no write
        assert by_id["internal_2"].description == "Local LLMs on Spark via HTTP"
        assert by_id["external_1"].description is None           # absent -> no write
        assert by_id["internal_2"].bindings == (
            BindingSpec(BindingKind("ip_allowlist"), "127.0.0.1", LifecycleStatus("active")),
            BindingSpec(BindingKind("ip_allowlist"), "192.168.50.197", LifecycleStatus("active")),
        )

    def test_grants_cover_every_column_the_manifest_sets(self):
        plan = build_topology_plan(_make_topology(), load_manifest(DEFAULT_MANIFEST_PATH))
        # Shipped manifest (post AP-2): internal_0, internal_2, external_2, each
        # carrying the 5 grant columns (3 authz + 2 approvals).
        assert set(plan.grants) == {
            GrantIntent("internal_0", "worker_authorized", False),
            GrantIntent("internal_0", "governance_authorized", True),
            GrantIntent("internal_0", "registry_authorized", True),
            GrantIntent("internal_0", "read_auto_approve", False),
            GrantIntent("internal_0", "write_auto_approve", False),
            GrantIntent("internal_2", "worker_authorized", True),
            GrantIntent("internal_2", "governance_authorized", False),
            GrantIntent("internal_2", "registry_authorized", False),
            GrantIntent("internal_2", "read_auto_approve", False),
            GrantIntent("internal_2", "write_auto_approve", False),
            GrantIntent("external_2", "worker_authorized", False),
            GrantIntent("external_2", "governance_authorized", False),
            GrantIntent("external_2", "registry_authorized", False),
            GrantIntent("external_2", "read_auto_approve", False),
            GrantIntent("external_2", "write_auto_approve", False),
        }
        for cid in ("internal_0", "internal_2", "external_2"):
            cols = {g.column for g in plan.grants if g.client_id == cid}
            assert cols == {
                "worker_authorized", "governance_authorized", "registry_authorized",
                "read_auto_approve", "write_auto_approve",
            }

    def test_bootstrap_protected_strip_is_excluded_from_grants(self):
        # A manifest that tries to strip internal_0 gov/registry: apply refuses
        # those two, so the plan must not list them (worker + approvals stay).
        manifest = {"version": 1, "roles": {
            "internal_0": {"required": True, "worker": False,
                           "governance": False, "registry": False,
                           "read_auto_approve": True, "write_auto_approve": False},
        }}
        plan = build_topology_plan(_make_topology(), manifest)
        assert set(plan.grants) == {
            GrantIntent("internal_0", "worker_authorized", False),
            GrantIntent("internal_0", "read_auto_approve", True),
            GrantIntent("internal_0", "write_auto_approve", False),
        }


# ---------------------------------------------------------------------------
# (c) loader identity -- planner consumes apply's parsed objects, no re-parse
# ---------------------------------------------------------------------------

class TestLoaderIdentity:
    def test_planner_receives_the_exact_loaded_objects(self, tmp_path, monkeypatch):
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

        build_reconstruction_oracle(tmp_path, topology_path=topo_path)

        # Same objects, by identity -- the planner did not re-load or re-parse,
        # and the oracle drove apply through those same loaders.
        assert seen["build_topology"] is seen["loaded_topology"]
        assert seen["build_manifest"] is seen["loaded_manifest"]

    def test_planner_module_is_file_and_store_free(self):
        assert not hasattr(tp, "load_client_topology")
        assert not hasattr(tp, "load_manifest")
        assert not hasattr(tp, "json")
        assert not hasattr(tp, "MKStore")

    def test_build_plan_consumes_parsed_structures_not_paths(self):
        plan = build_topology_plan(_make_topology(), load_manifest(DEFAULT_MANIFEST_PATH))
        assert isinstance(plan, TopologyPlan)
        assert len(plan.clients) == 4
        assert len(plan.grants) == 15   # 3 manifest clients x 5 grant columns


# ---------------------------------------------------------------------------
# Reconstruction oracle (AP-2)
# ---------------------------------------------------------------------------

# The 4 reconstruct-owned clients (concept 2.8). internal_0 seeded + in-topology
# (replace path, visibility seed-owned); the rest created.
_ORACLE_TOPOLOGY = {"version": 1, "clients": [
    {"client_id": "internal_0", "client_kind": "internal", "workspace_root": None,
     "visible_in_ui": False,
     "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"}]},
    {"client_id": "internal_2", "client_kind": "internal", "workspace_root": "D:\\Lab",
     "visible_in_ui": True,
     "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"}]},
    {"client_id": "external_1", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True,
     "bindings": [{"binding_kind": "process_anchor", "binding_value": "anchor-e1", "status": "active"}]},
    {"client_id": "external_2", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True,
     "bindings": [{"binding_kind": "process_anchor", "binding_value": "anchor-e2", "status": "active"}]},
]}


class TestReconstructionOracle:
    def _oracle(self, tmp_path):
        topo = tmp_path / "topo.json"
        topo.write_text(json.dumps(_ORACLE_TOPOLOGY), encoding="utf-8")
        return build_reconstruction_oracle(tmp_path, topology_path=topo)

    def test_yields_the_four_row_roster(self, tmp_path):
        store = self._oracle(tmp_path).store()
        ids = {c.client_id for c in store.list_clients()}
        assert ids == {"internal_0", "internal_2", "external_1", "external_2"}

    def test_row_state_matches_the_plan(self, tmp_path):
        topo = tmp_path / "topo.json"
        topo.write_text(json.dumps(_ORACLE_TOPOLOGY), encoding="utf-8")
        oracle = build_reconstruction_oracle(tmp_path, topology_path=topo)
        from Gepetto.MK.governance.topology_local import load_client_topology
        plan = build_topology_plan(load_client_topology(topo), load_manifest(DEFAULT_MANIFEST_PATH))

        store = oracle.store()
        for prov in plan.clients:
            client = store.get_client(prov.client_id)
            assert client is not None, f"{prov.client_id} missing from oracle"
            # visibility: reconstructed verbatim except the seed-owned bootstrap.
            assert client.visible_in_ui is prov.visible_in_ui
        # manifest grants reflected in the scratch DB: approvals revoked (AP-3
        # posture), gov retained for the bootstrap admin.
        assert store.get_client("external_2").read_auto_approve is False
        assert store.get_client("internal_0").governance_authorized is True

    def test_oracle_writes_only_under_workdir(self, tmp_path):
        oracle = self._oracle(tmp_path)
        # The reconstructed DB lives in the caller's scratch dir -- never live.
        assert oracle.db_path.parent == tmp_path
        assert oracle.db_path.exists()

    def test_oracle_uses_same_loaders_as_apply(self, tmp_path, monkeypatch):
        # The oracle reconstructs THROUGH the apply path, so the AP-1 loader
        # identity holds transitively: build_topology_plan sees the loaded objects.
        topo = tmp_path / "topo.json"
        topo.write_text(json.dumps(_ORACLE_TOPOLOGY), encoding="utf-8")
        seen: dict = {}
        real_build = ta.build_topology_plan
        real_topo = ta.load_client_topology
        real_manifest = ta.load_manifest

        def spy_build(topology, manifest):
            seen["topology"] = topology
            seen["manifest"] = manifest
            return real_build(topology, manifest)

        def spy_topo(path, **kw):
            obj = real_topo(path, **kw)
            seen["loaded_topology"] = obj
            return obj

        def spy_manifest(path):
            obj = real_manifest(path)
            seen["loaded_manifest"] = obj
            return obj

        monkeypatch.setattr(ta, "build_topology_plan", spy_build)
        monkeypatch.setattr(ta, "load_client_topology", spy_topo)
        monkeypatch.setattr(ta, "load_manifest", spy_manifest)

        build_reconstruction_oracle(tmp_path, topology_path=topo)

        assert seen["topology"] is seen["loaded_topology"]
        assert seen["manifest"] is seen["loaded_manifest"]
