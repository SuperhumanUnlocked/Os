# ---
# Header_Standard: "V1.4"
# Title: "Governance Diagnostic Field Sets - Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.GovernanceDiagnostics"
# FilePath: "Gepetto/EC/contracts/tests/test_governance_diagnostics.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Pins the governance diagnostic field-set SSoT: exact membership of the
#   wrapper and audit sets, the WRAPPER ⊆ AUDIT invariant, edit_details
#   excluded-by-design, and a truth-anchor that the real S1 injection builder
#   emits exactly the wrapper keys.
# DocID: "bl069-governance-diagnostics-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.GovernanceDiagnostics"
# DependsOn:
#   - "pip:pytest"
# ---

"""SSoT tests for the governance diagnostic field sets (BL-069 AP-11)."""

from __future__ import annotations

from Gepetto.EC.contracts.governance_diagnostics import (
    AUDIT_DIAGNOSTIC_KEYS,
    S1_GOVERNANCE_WRAPPER_FIELDS,
)

# The six S1 governance wrapper fields, written out once here as the explicit
# membership pin (the SSoT module derives AUDIT from this set, so a literal
# guard here is the deliberate "edit me on purpose" tripwire).
_EXPECTED_WRAPPER = {
    "resolved_path",
    "client_workspace_root",
    "requested_path_kind",
    "approval_mode",
    "approval_outcome",
    "client_id",
}


class TestFieldSetMembership:
    """Exact membership + the subset invariant."""

    def test_wrapper_is_exactly_the_six(self):
        assert set(S1_GOVERNANCE_WRAPPER_FIELDS) == _EXPECTED_WRAPPER

    def test_audit_is_wrapper_plus_race(self):
        assert set(AUDIT_DIAGNOSTIC_KEYS) == _EXPECTED_WRAPPER | {"race_after_access_check"}

    def test_wrapper_subset_of_audit(self):
        # The load-bearing relationship: worker(6) ⊊ projection(7).
        assert S1_GOVERNANCE_WRAPPER_FIELDS <= AUDIT_DIAGNOSTIC_KEYS
        assert S1_GOVERNANCE_WRAPPER_FIELDS < AUDIT_DIAGNOSTIC_KEYS  # strict

    def test_race_is_audit_only_not_wrapper(self):
        assert "race_after_access_check" in AUDIT_DIAGNOSTIC_KEYS
        assert "race_after_access_check" not in S1_GOVERNANCE_WRAPPER_FIELDS

    def test_edit_details_excluded_by_design(self):
        # Functional, not audit — must survive default suppression.
        assert "edit_details" not in AUDIT_DIAGNOSTIC_KEYS
        assert "edit_details" not in S1_GOVERNANCE_WRAPPER_FIELDS


class TestSSoTConsumersUseTheLeaf:
    """The two production consumers source the leaf sets, not local copies."""

    def test_worker_strip_set_is_the_wrapper(self):
        from Gepetto.EC.workerbee.worker_loop import _GOVERNANCE_DIAGNOSTIC_FIELDS
        assert set(_GOVERNANCE_DIAGNOSTIC_FIELDS) == set(S1_GOVERNANCE_WRAPPER_FIELDS)

    def test_projection_audit_set_is_the_audit_keys(self):
        from Gepetto.M2.flow.surface_projection import _AUDIT_DIAGNOSTIC_KEYS
        assert set(_AUDIT_DIAGNOSTIC_KEYS) == set(AUDIT_DIAGNOSTIC_KEYS)


class TestTruthAnchorInjection:
    """Truth-anchor: the REAL S1 injection emits exactly the wrapper keys.

    Harness note (BL-069 AP-11): the WO referenced the body-level harnesses
    (test_mcp_governance / test_http_adapter diag), but post-AP-7 those bodies
    either SUPPRESS the wrapper keys (default) or mix them with payload + meta
    (debug) — neither can isolate exactly the wrapper key set without circular
    filtering. Instead this anchors on `_diagnostics_from_decision`, which the
    router documents as "the sole producer of the diagnostic surface": it
    returns ONLY the governance dict, so its key set IS the injected wrapper,
    cleanly isolated and non-circular. Driven by a real AccessDecision.
    """

    def test_injection_builder_emits_exactly_the_wrapper(self):
        from Gepetto.EC.file_service.access_service import AccessDecision
        from Gepetto.M2.flow.routed_results import _diagnostics_from_decision

        decision = AccessDecision(
            status="allow",
            client_id="internal_2",
            client_type="internal",
            action="read_preview",
            path="x.txt",
            resolved_path="/abs/root/x.txt",
            client_workspace_root="/abs/root",
            requested_path_kind="relative",
            approval_mode="auto",
            approval_outcome="approved",
        )

        injected = _diagnostics_from_decision(decision)

        assert set(injected) == set(S1_GOVERNANCE_WRAPPER_FIELDS)
