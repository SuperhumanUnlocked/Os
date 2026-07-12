# ---
# Header_Standard: "V1.4"
# Title: "Workerbee M2-integration test fixtures — caller-gate bypass"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Workerbee.Tests.Integration.Conftest"
# FilePath: "Gepetto/EC/workerbee/tests/integration/conftest.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   These e2e tests drive M2's gated /execute rail. Mirror the permissive
#   caller-gate autouse bypass so they keep testing M2->S5/S2 routing, not the
#   gate. Pattern owner (canonical copy + rationale): Gepetto/M2/tests/conftest.py.
# DocID: "workerbee-integration-conftest-001"
# Visibility: "Visible"
# ---

"""Permissive caller-gate bypass for M2-integration e2e tests (marker opt-out)."""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_caller_gate: run against the real M2 caller gate (no permissive bypass)",
    )


@pytest.fixture(autouse=True)
def _bypass_caller_gate(request, monkeypatch):
    """Bypass M2's caller gate unless the test opts into the real one. Mirrors
    Gepetto/M2/tests/conftest.py. Production `_run_caller_gate` is never affected."""
    if request.node.get_closest_marker("real_caller_gate"):
        return
    from Gepetto.M2 import service
    monkeypatch.setattr(service, "_run_caller_gate", lambda *a, **k: None)
