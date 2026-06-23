# ---
# Header_Standard: "V1.4"
# Title: "Tool-Failure Contract Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.ToolFailureContract"
# FilePath: "Gepetto/EC/contracts/tests/test_tool_failure_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Behaviour of the denied-reason map helpers (reason_key,
#   failure_class_for_denied_reason): prefix normalization, mapped lookup,
#   and unmapped/identity -> None. The former membership-bridge test retired
#   (map values are FailureClass members by construction).
# DocID: "bl076-tool-failure-contract-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolFailureContract"
# DependsOn:
#   - "pip:pytest"
# ---

"""Contract tests for the tool-failure denied-reason map (BL-076)."""

from __future__ import annotations

from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    failure_class_for_denied_reason,
    reason_key,
)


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
    assert failure_class_for_denied_reason("file_not_found") == (
        FailureClass.FILE_NOT_FOUND.value
    )
    assert failure_class_for_denied_reason("outside_client_root") == (
        FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value
    )
    # Prefixed reason normalizes before lookup.
    assert failure_class_for_denied_reason(
        "workspace_boundary_violation: detail"
    ) == FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value


def test_failure_class_for_unmapped_reason_is_none() -> None:
    # A denied reason that is conceptually unmappable.
    assert failure_class_for_denied_reason("unknown_action") is None
    # identity/Gate-0a reasons are owned by BL-062, not classified here.
    assert failure_class_for_denied_reason("unknown_client") is None
    assert failure_class_for_denied_reason(None) is None
