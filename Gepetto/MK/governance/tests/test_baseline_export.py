# ---
# Header_Standard: "V1.4"
# Title: "Governance Baseline Export Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_baseline_export.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Verifies the governance classification manifest matches the live clients schema and exports only seedable-public columns (BL-054 AP-4)."
# DocID: "b1c2d3e4f5a6789012345678901bcf11"
# Visibility: "Visible"
# Calls: ["Gepetto.MK.Governance", "Gepetto.Persistence"]
# DependsOn: ["Gepetto.MK.Governance", "Gepetto.Persistence"]
# ---
"""
Tests for the governance baseline export (BL-054 AP-4).

The central test runs ``export_baseline`` against a DB built from the real
governance migrations + seeds. Because export runs the full classification
enforcement first, a passing export proves the hand-written manifest covers
exactly the live ``clients`` schema (no unclassified or stale column) — this
is the verification that the manifest matches reality, not just that it
parses.
"""
from __future__ import annotations

from Gepetto.MK.governance.testing import make_test_governance_db
from Gepetto.persistence.baseline import export_baseline
from Gepetto.persistence.classification import load_manifest
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy

GOV = DEFAULT_DB_REGISTRY["governance"]
MANIFEST = load_manifest(GOV.manifest_path)
POLICY = load_resilience_policy().policy
PUBLIC = frozenset({"seedable-public"})

PUBLIC_COLS = {
    "client_id", "display_name", "client_type", "client_kind", "visible_in_ui",
    "max_lines", "max_bytes", "read_auto_approve", "write_auto_approve",
    "worker_authorized", "governance_authorized", "registry_authorized",
    "status", "description",
}


def _export(tmp_path) -> dict:
    db = make_test_governance_db(tmp_path)
    stamp_identity(db, db_role="governance", schema_owner="MK")
    return export_baseline(db, MANIFEST, POLICY, classes=PUBLIC)


class TestGovernanceBaseline:
    def test_manifest_matches_live_schema(self, tmp_path):
        # export runs full validate_manifest first; no raise == the manifest
        # covers exactly the live clients schema (coverage + staleness).
        data = _export(tmp_path)
        assert set(data["tables"]) == {"clients"}
        assert data["db_role"] == "governance"
        assert data["schema_owner"] == "MK"

    def test_only_public_columns(self, tmp_path):
        data = _export(tmp_path)
        assert set(data["tables"]["clients"]["columns"]) == PUBLIC_COLS

    def test_non_public_columns_stripped(self, tmp_path):
        # workspace_root is seedable-local; created_at/updated_at/updated_by
        # are the runtime-never-seed audit triple. None may appear in a
        # seedable-public export.
        data = _export(tmp_path)
        for row in data["tables"]["clients"]["rows"]:
            assert "workspace_root" not in row
            assert "created_at" not in row
            assert "updated_at" not in row
            assert "updated_by" not in row

    def test_seeded_slots_exported(self, tmp_path):
        data = _export(tmp_path)
        # BL-088: Seed 001 creates only the internal_0 bootstrap singleton.
        rows = data["tables"]["clients"]["rows"]
        assert len(rows) == 1
        assert rows[0]["client_id"] == "internal_0"
