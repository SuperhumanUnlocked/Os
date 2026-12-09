"""Audit suppression — projection-layer unit tests.

filter_diagnostics is the single source of the audit/functional split. The
audit set is exactly the worker's governance denylist (6 keys) plus
race_after_access_check; everything else in the diagnostics dict (e.g.
edit_details — per-edit dry-run correction feedback) is functional and must
survive default suppression. `meta` is a separate, always-functional field.
"""

import pytest

from os_organism.M2.flow.surface_projection import (
    _AUDIT_DIAGNOSTIC_KEYS,
    filter_diagnostics,
    project_poll_body,
    project_status_body,
)
from os_organism.M2.flow.wire_result import Issue, WireResult

pytestmark = [
    pytest.mark.os_organism_proof("m2.poll_projection.oracle"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring"),
]

_ALL_DIAGNOSTICS = {
    "resolved_path": "/abs/x",
    "client_workspace_root": "/abs",
    "requested_path_kind": "relative",
    "approval_mode": "auto",
    "approval_outcome": "approved",
    "client_id": "internal_2",
    "race_after_access_check": True,
    "edit_details": [{"index": 0, "error": "not_found"}],  # functional
}


class TestFilterDiagnostics:
    """The SSOT audit/functional split."""

    @pytest.mark.tier_b
    def test_audit_set_is_the_six_plus_race(self):
        assert _AUDIT_DIAGNOSTIC_KEYS == {
            "resolved_path", "client_workspace_root", "requested_path_kind",
            "approval_mode", "approval_outcome", "client_id",
            "race_after_access_check",
        }

    def test_default_drops_audit_keeps_functional(self):
        out = filter_diagnostics(_ALL_DIAGNOSTICS, include_audit=False)
        # Functional key survives.
        assert out == {"edit_details": [{"index": 0, "error": "not_found"}]}

    @pytest.mark.tier_b
    def test_include_audit_keeps_everything(self):
        out = filter_diagnostics(_ALL_DIAGNOSTICS, include_audit=True)
        assert out == _ALL_DIAGNOSTICS

    @pytest.mark.tier_b
    def test_none_and_empty_yield_empty(self):
        assert filter_diagnostics(None, include_audit=False) == {}
        assert filter_diagnostics({}, include_audit=True) == {}

    @pytest.mark.tier_b
    def test_returns_copy_not_alias(self):
        out = filter_diagnostics(_ALL_DIAGNOSTICS, include_audit=True)
        assert out is not _ALL_DIAGNOSTICS


@pytest.mark.tier_b
class TestProjectStatusBodyGating:
    """project_status_body: audit dropped by default, functional + meta kept."""

    def _wire(self):
        return WireResult(
            outcome="error",
            data={"content": "abc"},
            issue=Issue(code="edit_invalid", category="edit_invalid", message="bad"),
            diagnostics=dict(_ALL_DIAGNOSTICS),
            meta={"reason": "bad", "request_id": "req-1"},
        )

    def test_default_omits_audit_keeps_functional_and_meta(self):
        body = project_status_body(self._wire())
        # Audit keys gone.
        for key in _AUDIT_DIAGNOSTIC_KEYS:
            assert key not in body
        # Functional diagnostics + data + meta retained.
        assert body["edit_details"] == [{"index": 0, "error": "not_found"}]
        assert body["content"] == "abc"
        assert body["meta"]["request_id"] == "req-1"

    def test_include_audit_restores_audit_keys(self):
        body = project_status_body(self._wire(), include_audit=True)
        assert body["resolved_path"] == "/abs/x"
        assert body["approval_mode"] == "auto"
        assert body["race_after_access_check"] is True
        assert body["edit_details"] == [{"index": 0, "error": "not_found"}]


@pytest.mark.tier_b
class TestProjectPollBodyGating:
    """project_poll_body mirrors the status-body gating."""

    def test_default_omits_audit_keeps_meta(self):
        wire = WireResult(
            outcome="approved",
            diagnostics={"client_id": "internal_2"},
            meta={"repeat_original_call": True},
        )
        body = project_poll_body(wire)
        assert "client_id" not in body
        assert body["meta"]["repeat_original_call"] is True

    def test_include_audit_restores(self):
        wire = WireResult(
            outcome="approved",
            diagnostics={"client_id": "internal_2"},
            meta={"repeat_original_call": True},
        )
        body = project_poll_body(wire, include_audit=True)
        assert body["client_id"] == "internal_2"
