# ---
# Header_Standard: "V1.4"
# Title: "GovernanceWrapper DTO - Tests"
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
#   Pins the typed GovernanceWrapper SSoT (BL-062 AP-5): exact field_names()
#   membership, AUDIT_DIAGNOSTIC_KEYS derived (wrapper + race), the strict-subset
#   invariant, edit_details excluded-by-design, to_diagnostics/from_decision
#   round-trip, the two consumers source the DTO, and resolved_path stays
#   stripped from both the worker LLM body and the default HTTP/requester body.
# DocID: "bl069-governance-diagnostics-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.GovernanceDiagnostics"
# DependsOn:
#   - "pip:pytest"
# ---

"""SSoT tests for the typed GovernanceWrapper diagnostic DTO."""

from __future__ import annotations

import json

from Gepetto.EC.contracts.governance_diagnostics import (
    AUDIT_DIAGNOSTIC_KEYS,
    GovernanceWrapper,
)
from Gepetto.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)

# The six governance wrapper fields, written out once here as the explicit
# membership pin (the DTO derives AUDIT from its field list, so a literal guard
# here is the deliberate "edit me on purpose" tripwire).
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
        assert set(GovernanceWrapper.field_names()) == _EXPECTED_WRAPPER

    def test_audit_is_wrapper_plus_race(self):
        assert set(AUDIT_DIAGNOSTIC_KEYS) == (
            _EXPECTED_WRAPPER | {"race_after_access_check"}
        )

    def test_wrapper_subset_of_audit(self):
        # The load-bearing relationship: worker(6) ⊊ projection(7).
        assert GovernanceWrapper.field_names() <= AUDIT_DIAGNOSTIC_KEYS
        assert GovernanceWrapper.field_names() < AUDIT_DIAGNOSTIC_KEYS  # strict

    def test_race_is_audit_only_not_wrapper(self):
        assert "race_after_access_check" in AUDIT_DIAGNOSTIC_KEYS
        assert "race_after_access_check" not in GovernanceWrapper.field_names()

    def test_edit_details_excluded_by_design(self):
        # Functional, not audit — must survive default suppression.
        assert "edit_details" not in AUDIT_DIAGNOSTIC_KEYS
        assert "edit_details" not in GovernanceWrapper.field_names()


class TestDtoSerialisation:
    """from_decision / to_diagnostics round-trip and client_id conditional."""

    def _decision(self, **overrides):
        from Gepetto.EC.file_service.access_service import AccessDecision
        base = dict(
            status="allow", client_id="internal_2", client_type="internal",
            action="read_preview", path="x.txt",
            resolved_path="/abs/root/x.txt", client_workspace_root="/abs/root",
            requested_path_kind=RequestedPathKind.RELATIVE,
            approval_mode=ApprovalMode.AUTO,
            approval_outcome=ApprovalOutcome.APPROVED,
        )
        base.update(overrides)
        return AccessDecision(**base)

    def test_to_diagnostics_carries_all_six_when_present(self):
        w = GovernanceWrapper.from_decision(self._decision())
        d = w.to_diagnostics()
        assert set(d) == _EXPECTED_WRAPPER
        assert d["resolved_path"] == "/abs/root/x.txt"
        assert d["approval_outcome"] == "approved"

    def test_client_id_omitted_when_absent(self):
        # A decision with client_id=None -> the key is not surfaced (no null key).
        w = GovernanceWrapper.from_decision(self._decision(client_id=None))
        d = w.to_diagnostics()
        assert "client_id" not in d
        # The five base fields are still present (even if None).
        assert set(d) == _EXPECTED_WRAPPER - {"client_id"}

    def test_base_fields_present_even_when_none(self):
        w = GovernanceWrapper()  # all None
        d = w.to_diagnostics()
        assert set(d) == _EXPECTED_WRAPPER - {"client_id"}
        assert all(d[k] is None for k in d)


class TestSSoTConsumersUseTheDto:
    """The two production consumers source the DTO field list, not local copies."""

    def test_worker_strip_set_is_the_wrapper(self):
        from Gepetto.EC.workerbee.tool_result_projection import (
            _GOVERNANCE_DIAGNOSTIC_FIELDS,
        )

        assert set(_GOVERNANCE_DIAGNOSTIC_FIELDS) == set(
            GovernanceWrapper.field_names()
        )

    def test_projection_audit_set_is_the_audit_keys(self):
        from Gepetto.M2.flow.surface_projection import _AUDIT_DIAGNOSTIC_KEYS
        assert set(_AUDIT_DIAGNOSTIC_KEYS) == set(AUDIT_DIAGNOSTIC_KEYS)


class TestResolvedPathNotLeaked:
    """resolved_path must stay stripped from BOTH the worker LLM body and the
    default HTTP/requester body (information-exposure regression guard — the
    live wrapper is 6 fields incl. resolved_path)."""

    def test_resolved_path_in_worker_strip_set(self):
        from Gepetto.EC.workerbee.tool_result_projection import (
            _GOVERNANCE_DIAGNOSTIC_FIELDS,
        )

        assert "resolved_path" in _GOVERNANCE_DIAGNOSTIC_FIELDS

    def test_worker_strips_resolved_path_from_body(self):
        import json

        from Gepetto.EC.workerbee.tool_result_projection import strip_governance_fields

        body = json.dumps({
            "content": "file text", "resolved_path": "/abs/secret/x.txt",
            "approval_mode": "auto",
        })
        out = json.loads(strip_governance_fields(body))
        assert "resolved_path" not in out
        assert out["content"] == "file text"  # functional payload survives

    def test_default_http_body_drops_resolved_path(self):
        from Gepetto.M2.flow.surface_projection import filter_diagnostics
        diagnostics = {
            "resolved_path": "/abs/secret/x.txt",
            "edit_details": {"ok": True},  # functional -> survives
        }
        default_body = filter_diagnostics(diagnostics, include_audit=False)
        assert "resolved_path" not in default_body
        assert "edit_details" in default_body
        # Under debug, audit keys (incl. resolved_path) come back.
        debug_body = filter_diagnostics(diagnostics, include_audit=True)
        assert "resolved_path" in debug_body


class TestTruthAnchorInjection:
    """The REAL S1 injection builder emits exactly the wrapper keys.

    Anchors on `_diagnostics_from_decision`, the router's "sole producer of the
    diagnostic surface" (now built via GovernanceWrapper): it returns ONLY the
    governance dict, so its key set IS the injected wrapper, cleanly isolated
    and non-circular. Driven by a real AccessDecision.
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
            requested_path_kind=RequestedPathKind.RELATIVE,
            approval_mode=ApprovalMode.AUTO,
            approval_outcome=ApprovalOutcome.APPROVED,
        )

        injected = _diagnostics_from_decision(decision)

        assert set(injected) == set(GovernanceWrapper.field_names())


def _ad(**overrides):
    """A real AccessDecision for the boundary/round-trip tests."""
    from Gepetto.EC.file_service.access_service import AccessDecision
    base = dict(
        status="allow", client_id="internal_2", client_type="internal",
        action="read_preview", path="x.txt",
        resolved_path="/abs/root/x.txt", client_workspace_root="/abs/root",
        requested_path_kind=RequestedPathKind.RELATIVE,
        approval_mode=ApprovalMode.AUTO,
        approval_outcome=ApprovalOutcome.APPROVED,
    )
    base.update(overrides)
    return AccessDecision(**base)


class TestBl086ValueEnums:
    """The three values are typed enums at the DTO boundary; the single
    `.value` chokepoint (`to_diagnostics`) re-emits the exact wire literals."""

    def test_dto_fields_are_enum_members_before_projection(self):
        # Enum-identity at the DTO boundary (before-side).
        w = GovernanceWrapper.from_decision(_ad())
        assert w.approval_mode is ApprovalMode.AUTO
        assert w.approval_outcome is ApprovalOutcome.APPROVED
        assert w.requested_path_kind is RequestedPathKind.RELATIVE

    def test_projection_emits_wire_literals(self):
        # After-side: the projection body carries the literal strings.
        d = GovernanceWrapper.from_decision(_ad()).to_diagnostics()
        assert d["approval_mode"] == "auto"
        assert d["approval_outcome"] == "approved"
        assert d["requested_path_kind"] == "relative"

    def test_serialization_round_trip_over_real_projection(self):
        # REAL projection path (routed_results._diagnostics_from_decision ->
        # GovernanceWrapper.to_diagnostics), not a synthetic helper.
        from Gepetto.M2.flow.routed_results import _diagnostics_from_decision
        d = _diagnostics_from_decision(
            _ad(status="denied", approval_mode=ApprovalMode.NONE,
                approval_outcome=ApprovalOutcome.DENIED)
        )
        assert d["approval_outcome"] == "denied"
        assert d["approval_mode"] == "none"
        rt = json.loads(json.dumps(d))
        assert rt["approval_outcome"] == "denied"
        assert rt["approval_mode"] == "none"
        assert rt["requested_path_kind"] == "relative"

    def test_plain_enum_isolated_from_bare_string(self):
        # Plain Enum -> a member is NOT equal to the bare string, so the
        # cross-vocabulary string collisions cannot silently cross axes.
        assert (ApprovalOutcome.DENIED == "denied") is False
        assert ApprovalOutcome.DENIED.value == "denied"

    def test_none_is_distinct_from_mode_none(self):
        # Absent field (Python None) != ApprovalMode.NONE (the "none" member).
        absent = GovernanceWrapper()
        assert absent.approval_mode is None
        assert absent.to_diagnostics()["approval_mode"] is None
        explicit = GovernanceWrapper(approval_mode=ApprovalMode.NONE)
        assert explicit.approval_mode is ApprovalMode.NONE
        assert explicit.to_diagnostics()["approval_mode"] == "none"
