# ---
# Header_Standard: "V1.4"
# Title: "Lane Lifecycle Drill Marker Registration"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Tests.Conftest"
# FilePath: "Gepetto/E3/tests/conftest.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Registers the `process` marker for the lane-lifecycle drill tree, whose cases drive real git and PowerShell subprocesses and are deselected from a substituting development Full-pytest run."
# DocID: "bl129-e3-drill-tests-conftest-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""Local marker registration for the lane-lifecycle drill package."""

from __future__ import annotations

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``process`` marker beside the drills that carry it.

    Declared here rather than in the repo-root ``pytest.ini`` for the reason the
    devtools package declares its own: the root config is a global
    test-infrastructure surface, and every edit to it broadens the planner
    fail-closed to GLOBAL. Registration only removes the unknown-marker warning
    and gives the marker a written meaning; ``-m "not process"`` selects against
    it either way.
    """
    config.addinivalue_line(
        "markers",
        "process: drives a real shell/git subprocess matrix; minutes per module, "
        "so a substituting development Full-pytest run deselects it and the "
        "planner keeps its members on their own standard batch",
    )
