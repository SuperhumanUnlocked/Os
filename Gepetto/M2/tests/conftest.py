# ---
# Header_Standard: "V1.4"
# Title: "M2 test fixtures — caller-gate bypass"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Conftest"
# FilePath: "Gepetto/M2/tests/conftest.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Shared M2 test fixtures. The pre-existing execute()/result-GET suites predate
#   the fail-closed caller gate; an autouse fixture bypasses it (permissive) so
#   each keeps testing its own concern. Tests that assert gate behavior opt out
#   with the `real_caller_gate` marker and drive the real gate.
# DocID: "m2-tests-conftest-001"
# Visibility: "Visible"
# ---

"""Shared M2 test fixtures — permissive caller-gate bypass (marker opt-out)."""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_caller_gate: run against the real M2 caller gate (no permissive bypass)",
    )


@pytest.fixture(autouse=True)
def _bypass_caller_gate(request, monkeypatch):
    """Bypass the caller gate unless the test opts into the real one. Patches the
    service-level facade so both direct-call and TestClient suites pass without a
    transport/roster. Production `_run_caller_gate` is never affected."""
    if request.node.get_closest_marker("real_caller_gate"):
        return
    from Gepetto.M2 import service
    monkeypatch.setattr(service, "_run_caller_gate", lambda *a, **k: None)
