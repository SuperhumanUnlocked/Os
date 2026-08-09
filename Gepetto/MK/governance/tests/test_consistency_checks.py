# ---
# Header_Standard: "V1.4"
# Title: "C2 Required-Row Check Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_consistency_checks.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-079 C2 tests: manifest required:true row present-and-correct passes; absent
#   row -> required_row_missing; wrong authz flag -> required_field_mismatch;
#   optional (required:false) absence is no fault; detail payload carried.
# DocID: "bca6510a210000000000000000000000"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import copy
import json

import pytest

from Gepetto.MK.governance.consistency_checks import (
    _CLASSIFICATION_MANIFEST,
    _PROJECTION_CLASSES,
    ReconstructionDriftCheck,
    RequiredRowCheck,
)
from Gepetto.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from Gepetto.persistence.baseline import project_curated
from Gepetto.persistence.classification import load_manifest
from Gepetto.persistence.seed_validation import (
    ExportGateFault,
    SemanticOperation,
    SemanticValidationContext,
)

# Shipped manifest requires internal_0 (worker=0, gov=1, reg=1); internal_2 is
# optional. A well-formed candidate internal_0 row (seedable-public projection).
_GOOD_I0 = {"client_id": "internal_0", "worker_authorized": 0,
            "governance_authorized": 1, "registry_authorized": 1}


def _ctx(rows):
    return SemanticValidationContext(
        operation=SemanticOperation.EXPORT, target_db="governance",
        subject={"tables": {"clients": {"rows": rows}}},
    )


def test_clean_when_required_row_present_and_correct():
    assert RequiredRowCheck().check(_ctx([_GOOD_I0])) == []


def test_required_row_missing():
    faults = RequiredRowCheck().check(_ctx([]))
    assert [f.code for f in faults] == [ExportGateFault.REQUIRED_ROW_MISSING]
    d = faults[0].structured
    assert (d.check, d.owner, d.row_id, d.expected_source) == (
        "C2", "MK/governance", "internal_0", "authz_manifest.json")


def test_required_field_mismatch():
    stripped = dict(_GOOD_I0, governance_authorized=0)
    faults = RequiredRowCheck().check(_ctx([stripped]))
    assert [f.code for f in faults] == [ExportGateFault.REQUIRED_FIELD_MISMATCH]
    d = faults[0].structured
    assert (d.field, d.expected, d.actual) == ("governance_authorized", "1", "0")


def test_optional_client_absence_is_not_a_fault():
    # internal_2 (required:false) absent alongside a correct internal_0 -> clean.
    assert RequiredRowCheck().check(_ctx([_GOOD_I0])) == []


_TOPOLOGY = {"version": 1, "clients": [
    {"client_id": "internal_0", "client_kind": "internal", "workspace_root": None,
     "visible_in_ui": False,
     "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"}]},
    {"client_id": "internal_2", "client_kind": "internal", "workspace_root": None,
     "visible_in_ui": True, "display_name": "Spark",
     "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.2", "status": "active"}]},
    {"client_id": "external_1", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True, "display_name": "Claude",
     "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e1", "status": "active"}]},
    {"client_id": "external_2", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True,
     "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e2", "status": "active"}]},
]}


@pytest.fixture
def drift(tmp_path):
    topo = tmp_path / "topo.json"
    topo.write_text(json.dumps(_TOPOLOGY), encoding="utf-8")
    oracle = build_reconstruction_oracle(tmp_path, topology_path=topo)
    tables = project_curated(
        oracle.db_path, load_manifest(_CLASSIFICATION_MANIFEST), classes=_PROJECTION_CLASSES)

    def make(subject_tables):
        return SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="governance",
            subject={"tables": subject_tables}, oracle=oracle)
    return oracle, tables, make


class TestReconstructionDrift:
    def test_clean_four_state_has_no_faults(self, drift):
        _, tables, make = drift
        assert ReconstructionDriftCheck().check(make(copy.deepcopy(tables))) == []

    def test_extra_member_is_roster_unexpected(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = dict(t["clients"]["rows"][0])
        row["client_id"] = "external_9"
        t["clients"]["rows"].append(row)
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.ROSTER_MEMBER_UNEXPECTED]
        assert faults[0].structured.row_id == "external_9"

    def test_missing_member_is_roster_missing(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        removed = t["clients"]["rows"].pop(0)["client_id"]
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.ROSTER_MEMBER_MISSING]
        assert faults[0].structured.row_id == removed

    def test_extra_and_missing_are_distinct_subcodes(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = dict(t["clients"]["rows"][0])
        row["client_id"] = "external_9"
        t["clients"]["rows"].append(row)
        t["clients"]["rows"] = [r for r in t["clients"]["rows"] if r["client_id"] != "external_2"]
        codes = {f.code for f in ReconstructionDriftCheck().check(make(t))}
        assert codes == {ExportGateFault.ROSTER_MEMBER_UNEXPECTED,
                         ExportGateFault.ROSTER_MEMBER_MISSING}

    def test_field_drift_carries_expected_actual_source(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = next(r for r in t["clients"]["rows"] if r["client_id"] == "internal_2")
        row["visible_in_ui"] = 0  # oracle has 1
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.FIELD_DRIFT]
        d = faults[0].structured
        assert (d.field, d.expected, d.actual, d.expected_source) == (
            "visible_in_ui", "1", "0", "reconstruction_oracle")

    def test_single_report_roster_member_yields_no_field_drift(self, drift):
        # An extra member with a bogus field is reported once (roster), not twice.
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = dict(t["clients"]["rows"][0])
        row["client_id"] = "external_9"
        row["visible_in_ui"] = 99
        t["clients"]["rows"].append(row)
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.ROSTER_MEMBER_UNEXPECTED]

    def test_projection_excludes_runtime_never_seed_columns(self, drift):
        # approvals + audit triple are outside the projection -> cannot drift.
        _, tables, _ = drift
        cols = set(tables["clients"]["columns"])
        assert cols.isdisjoint(
            {"read_auto_approve", "write_auto_approve", "created_at", "updated_at", "updated_by"})
