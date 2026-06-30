# ---
# Header_Standard: "V1.4"
# Title: "Denied Read-Wire Render Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DeniedReadWire"
# FilePath: "Gepetto/EC/file_service/tests/test_denied_failure_class.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Read-wire render forward for denied reads (BL-075 Addendum C): the
#   http_common adapter carries (or omits) failure_class on the 403 body. The
#   reason->failure_class map and helpers moved to the EC tool-failure contract
#   in BL-076; their behaviour is covered by that module's contract tests.
# DocID: "bl075c-denied-readwire-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Adapters.HttpCommon"
# DependsOn:
#   - "pip:pytest"
# ---

"""Denied read-wire render-forward tests (BL-075 Addendum C)."""

from __future__ import annotations

from Gepetto.EC.file_service.adapters.http_common import (
    routed_read_multi_entry_to_http,
    routed_read_to_http,
)
from Gepetto.M2.flow.routed_results import RoutedReadResult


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


def test_routed_read_multi_entry_preserves_full_success_data_omits_diagnostics() -> None:
    # AP-7: the default requester body keeps data, omits audit diagnostics.
    routed = RoutedReadResult(
        outcome="success",
        data={
            "content": "abc",
            "lines_returned": 1,
            "total_lines": 3,
            "truncated": False,
            "extra_data": "kept",
        },
        diagnostics={"client_id": "internal_2", "resolved_path": "/abs/x"},
    )

    body = routed_read_multi_entry_to_http(routed, "x.txt")

    assert body["status"] == "success"
    assert body["path"] == "x.txt"
    assert body["content"] == "abc"
    assert body["extra_data"] == "kept"
    assert "client_id" not in body
    assert "resolved_path" not in body


def test_routed_read_multi_entry_preserves_denied_failure_class_omits_diagnostics() -> None:
    # AP-7: failure_class/reason are top-level (kept); diagnostics omitted.
    routed = RoutedReadResult(
        outcome="denied",
        failure_class="file_not_found",
        reason="file_not_found",
        diagnostics={"race_after_access_check": True, "resolved_path": "/abs/missing"},
    )

    body = routed_read_multi_entry_to_http(routed, "missing.txt")

    assert body["status"] == "denied"
    assert body["path"] == "missing.txt"
    assert body["failure_class"] == "file_not_found"
    assert body["reason"] == "file_not_found"
    assert "race_after_access_check" not in body
    assert "resolved_path" not in body


def test_routed_read_multi_entry_preserves_error_data_failure_class_omits_diagnostics() -> None:
    # AP-7: data + failure_class + reason kept; diagnostics omitted.
    routed = RoutedReadResult(
        outcome="error",
        data={"partial": True},
        failure_class="operation_failed",
        reason="read_failed",
        diagnostics={"client_id": "external_1"},
    )

    body = routed_read_multi_entry_to_http(routed, "x.txt")

    assert body["status"] == "error"
    assert body["path"] == "x.txt"
    assert body["partial"] is True
    assert body["failure_class"] == "operation_failed"
    assert body["reason"] == "read_failed"
    assert "client_id" not in body
