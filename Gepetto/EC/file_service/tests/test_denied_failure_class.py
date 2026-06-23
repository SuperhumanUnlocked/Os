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

from Gepetto.EC.file_service.adapters.http_common import routed_read_to_http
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
