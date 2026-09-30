from __future__ import annotations

from dataclasses import fields

from Gepetto.MK.governance.authz_manifest import _ROLE_TO_COLUMN
from Gepetto.MK.governance.topology_plan import ClientProvision
from Gepetto.persistence.classification import load_manifest
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

_GOV = DEFAULT_DB_REGISTRY["governance"]

# Column -> reconstruction source for every seedable-public clients column.
# topology     = declared in client_topology.local.json, applied by apply_topology
#                (client_type is derived from client_kind at create_client).
# manifest     = authz_manifest.json grant, applied by apply_authz_manifest.
# column-default = create_client leaves it at the schema DEFAULT (seed pins
#                internal_0's value identically). No sourceless column may exist.
_SOURCE = {
    "client_id":             "topology",
    "client_kind":           "topology",
    "client_type":           "topology",
    "visible_in_ui":         "topology",
    "display_name":          "topology",
    "description":           "topology",
    "worker_authorized":     "manifest",
    "governance_authorized": "manifest",
    "registry_authorized":   "manifest",
    "max_lines":             "column-default",
    "max_bytes":             "column-default",
    "status":                "column-default",
}

# ClientProvision fields that map to a clients column (client_type is reconstructed
# from client_kind; bindings/workspace_root are not seedable-public columns).
_PROVISION_COLUMNS = {"client_id", "client_kind", "client_type", "visible_in_ui",
                      "display_name", "description"}


def _seedable_public_columns() -> set[str]:
    manifest = load_manifest(_GOV.manifest_path)
    clients = next(t for t in manifest.tables if t.table == "clients")
    return {c.column for c in clients.columns if c.column_class == "seedable-public"}


class TestReconstructionSweep:
    def test_every_public_column_has_a_source(self):
        # Zero SWEEP-OPEN: the sourced set equals the live projection exactly --
        # no unsourced public column, no phantom source entry.
        assert set(_SOURCE) == _seedable_public_columns()

    def test_topology_sources_are_backed_by_client_provision(self):
        topology_cols = {c for c, s in _SOURCE.items() if s == "topology"}
        assert topology_cols == _PROVISION_COLUMNS
        # each maps to a ClientProvision field (client_type via client_kind).
        provision_fields = {f.name for f in fields(ClientProvision)}
        assert (_PROVISION_COLUMNS - {"client_type"}) <= provision_fields

    def test_manifest_sources_are_the_authz_columns(self):
        manifest_cols = {c for c, s in _SOURCE.items() if s == "manifest"}
        assert manifest_cols == set(_ROLE_TO_COLUMN.values())
