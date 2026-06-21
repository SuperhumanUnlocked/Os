# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-Failure Decode Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ToolDecode"
# FilePath: "Gepetto/EC/workerbee/tests/test_tool_decode.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Unit tests for the anti-corruption decode layer: denied-reason prefix
#   mapping, body-failure_class priority, Hub-token mapping, UNKNOWN fallback,
#   outcome/scope consistency, decode purity, and the separate pre-Epoptis
#   audit side-effect.
# DocID: "wb-test-tooldecode-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolDecode"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""Tests for the tool-failure decode layer (anti-corruption)."""

import logging

import pytest

from Gepetto.EC.workerbee.result_envelope import (
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_terminal_scope,
)
from Gepetto.EC.workerbee.tool_decode import (
    DecodedFailure,
    decode_tool_failure,
    maybe_emit_pre_epoptis_audit,
)


# ============================================================================
# Denied branch — reason-prefix mapping
# ============================================================================


@pytest.mark.parametrize("reason,exp_class,exp_outcome,exp_scope", [
    ("workspace_boundary_violation: ../etc/passwd",
     "workspace_boundary_violation", "denied", "call"),
    ("file_not_found", "file_not_found", "error", "call"),
    ("invalid_path: bad path", "invalid_path", "error", "call"),
    ("workspace_root_invalid: root gone",
     "client_root_unverifiable", "rejected", "task"),
    ("outside_client_root", "workspace_boundary_violation", "denied", "call"),
])
def test_decode_denied_reason_prefix(reason, exp_class, exp_outcome, exp_scope):
    decoded = decode_tool_failure(403, {"status": "denied", "reason": reason})
    assert isinstance(decoded, DecodedFailure)
    assert decoded.failure_class == exp_class
    assert decoded.outcome == exp_outcome
    assert decoded.terminal_scope == exp_scope
    assert decoded.remediation  # non-empty guidance


def test_decode_unmapped_reason_is_unknown():
    decoded = decode_tool_failure(403, {"status": "denied", "reason": "brand_new: x"})
    assert decoded.failure_class == FailureClass.UNKNOWN.value
    assert decoded.outcome == Outcome.ERROR.value


def test_decode_missing_reason_is_unknown():
    decoded = decode_tool_failure(403, {"status": "denied"})
    assert decoded.failure_class == FailureClass.UNKNOWN.value


# ============================================================================
# Error branch — body failure_class wins
# ============================================================================


def test_decode_prefers_body_failure_class_over_reason():
    decoded = decode_tool_failure(503, {
        "status": "error", "failure_class": "s1_unavailable",
        "reason": "workspace_boundary_violation: x",
    })
    assert decoded.failure_class == FailureClass.S1_UNAVAILABLE.value
    assert decoded.terminal_scope == TerminalScope.NONE.value  # transient


def test_decode_maps_known_hub_token_not_in_enum():
    # edit_invalid is a Hub token without an exact enum home -> mapped, NOT UNKNOWN.
    decoded = decode_tool_failure(422, {"status": "error", "failure_class": "edit_invalid"})
    assert decoded.failure_class == FailureClass.PATH_VALIDATION_ERROR.value
    assert decoded.outcome == Outcome.ERROR.value
    assert decoded.terminal_scope == TerminalScope.CALL.value


def test_decode_unknown_body_failure_class_is_unknown():
    decoded = decode_tool_failure(500, {"status": "error", "failure_class": "totally_new"})
    assert decoded.failure_class == FailureClass.UNKNOWN.value


def test_decode_empty_body_is_unknown():
    assert decode_tool_failure(500, {}).failure_class == FailureClass.UNKNOWN.value


def test_decode_non_dict_body_is_unknown():
    # Robustness: a non-JSON body must not throw.
    assert decode_tool_failure(500, None).failure_class == FailureClass.UNKNOWN.value


# ============================================================================
# Outcome / scope are always the canonical projection of the class
# ============================================================================


def test_decoded_outcome_and_scope_are_canonical():
    decoded = decode_tool_failure(403, {"reason": "workspace_boundary_violation: x"})
    assert decoded.outcome == canonical_outcome(decoded.failure_class)
    assert decoded.terminal_scope == canonical_terminal_scope(decoded.failure_class)


# ============================================================================
# Decode is pure; audit is a separate side-effect
# ============================================================================


def test_decode_is_pure_no_logging(caplog):
    with caplog.at_level(logging.DEBUG):
        decode_tool_failure(403, {"reason": "workspace_boundary_violation: x"})
    assert caplog.text == ""


def test_audit_fires_on_denial(caplog):
    decoded = decode_tool_failure(403, {"reason": "workspace_boundary_violation: x"})
    with caplog.at_level(logging.WARNING):
        maybe_emit_pre_epoptis_audit(decoded, trace_ref="tc-1", tool_name="access_read")
    assert "pre_epoptis_audit" in caplog.text


def test_audit_fires_on_task_terminal(caplog):
    decoded = decode_tool_failure(403, {"reason": "workspace_root_invalid: x"})
    assert decoded.terminal_scope == TerminalScope.TASK.value
    with caplog.at_level(logging.WARNING):
        maybe_emit_pre_epoptis_audit(decoded, trace_ref="tc-2", tool_name="access_read")
    assert "pre_epoptis_audit" in caplog.text


def test_audit_silent_on_plain_call_error(caplog):
    decoded = decode_tool_failure(404, {"reason": "file_not_found"})  # error, call
    with caplog.at_level(logging.WARNING):
        maybe_emit_pre_epoptis_audit(decoded, trace_ref="tc-3", tool_name="access_read")
    assert "pre_epoptis_audit" not in caplog.text
