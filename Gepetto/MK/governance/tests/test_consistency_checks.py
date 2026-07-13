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
#   - "pip:pytest@8.3.3"
# ---

from __future__ import annotations

from Gepetto.MK.governance.consistency_checks import RequiredRowCheck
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
