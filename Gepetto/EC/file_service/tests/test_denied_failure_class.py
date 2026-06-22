# ---
# Header_Standard: "V1.4"
# Title: "Denied-Reason Failure-Class Contract Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Contracts.Tests.DeniedReasons"
# FilePath: "Gepetto/EC/file_service/tests/test_denied_failure_class.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for the BL-075 Addendum C denied-reason failure_class contract:
#   enum-membership of the map values (the guard that protects the string
#   literals), parity with the S5 tool_decode base table, reason
#   normalization, and the read-wire render forward.
# DocID: "bl075c-denied-reasons-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Contracts.DeniedReasons"
# DependsOn:
#   - "pip:pytest"
# ---

"""Contract tests for the denied-branch failure_class typing (BL-075 Addendum C)."""

from __future__ import annotations

from Gepetto.EC.file_service.adapters.http_common import routed_read_to_http
from Gepetto.EC.file_service.contracts.denied_reasons import (
    BASE_DENIED_REASON_FAILURE_CLASS_MAP,
    failure_class_for_denied_reason,
    reason_key,
)
from Gepetto.EC.workerbee.result_envelope import FailureClass
from Gepetto.EC.workerbee.tool_decode import _REASON_MAP
from Gepetto.M2.flow.routed_results import RoutedReadResult


# --- The guard: every mapped value must be a real FailureClass member ---


def test_every_map_value_is_a_failure_class_member() -> None:
    """Each map value resolves to a closed-taxonomy FailureClass. This is the
    real guard while the values are string literals (the canonical_* projections
    are total and would silently absorb a typo into their default)."""
    valid = {fc.value for fc in FailureClass}
    for reason, fc_value in BASE_DENIED_REASON_FAILURE_CLASS_MAP.items():
        assert fc_value in valid, f"{reason} -> {fc_value} is not a FailureClass"


def test_shared_map_matches_tool_decode_base_table() -> None:
    """Producer (this map) and S5 consumer fallback (_REASON_MAP) agree today.
    BL-076 collapses the two into one import; until then this parity test pins
    that the literals were transcribed correctly."""
    assert BASE_DENIED_REASON_FAILURE_CLASS_MAP == _REASON_MAP


# --- Reason normalization ---


def test_reason_key_strips_prefix_and_handles_none() -> None:
    assert reason_key("workspace_boundary_violation: /etc/passwd") == (
        "workspace_boundary_violation"
    )
    assert reason_key("file_not_found") == "file_not_found"
    assert reason_key(None) == ""
    assert reason_key("") == ""


# --- failure_class_for_denied_reason: mapped -> value, else None ---


def test_failure_class_for_mapped_reason() -> None:
    assert failure_class_for_denied_reason("file_not_found") == "file_not_found"
    assert failure_class_for_denied_reason("outside_client_root") == (
        "workspace_boundary_violation"
    )
    # Prefixed reason normalizes before lookup.
    assert failure_class_for_denied_reason(
        "workspace_boundary_violation: detail"
    ) == "workspace_boundary_violation"


def test_failure_class_for_unmapped_reason_is_none() -> None:
    # unknown_action is a denied reason but conceptually unmappable.
    assert failure_class_for_denied_reason("unknown_action") is None
    # identity/Gate-0a reasons are owned by BL-062, not classified here.
    assert failure_class_for_denied_reason("unknown_client") is None
    assert failure_class_for_denied_reason(None) is None


# --- Read-wire render forward (http_common.routed_read_to_http) ---


def test_routed_read_to_http_denied_forwards_failure_class() -> None:
    """A mapped denied read result carries failure_class on the 403 body;
    status and reason are unchanged."""
    routed = RoutedReadResult(
        outcome="denied",
        failure_class="file_not_found",
        reason="file_not_found",
        diagnostics={"resolved_path": "/abs/x"},
    )
    status, body = routed_read_to_http(routed)

    assert status == 403
    assert body["failure_class"] == "file_not_found"
    assert body["reason"] == "file_not_found"
    assert body["status"] == "denied"


def test_routed_read_to_http_denied_without_failure_class_omits_field() -> None:
    """An unmapped denied read result (failure_class None) renders the
    pre-Addendum-C shape: no failure_class key, 403/reason unchanged."""
    routed = RoutedReadResult(
        outcome="denied",
        reason="unknown_action",
    )
    status, body = routed_read_to_http(routed)

    assert status == 403
    assert "failure_class" not in body
    assert body["reason"] == "unknown_action"
    assert body["status"] == "denied"
