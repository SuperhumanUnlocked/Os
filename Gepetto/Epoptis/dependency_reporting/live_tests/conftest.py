# ---
# Header_Standard: "V1.4"
# Title: "Live Test Marker And Shared Fixtures"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.LiveTests.Conftest"
# FilePath: "Gepetto/Epoptis/dependency_reporting/live_tests/conftest.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Registers the `live` marker for this package and re-exports the offline
#   package's manifest fixtures, so moving the live tests out cost them no
#   fixtures and duplicated no fixture code.
# DocID: "bl138-apx3fix-epoptis-live-conftest"
# Visibility: "Visible"
# ---

"""Fixtures for the live tests, borrowed rather than copied.

BL-138 AP-X-3-FIX (F138-11) moved these tests out of `../tests/`. They kept
every fixture they had: `good_doc` and `manifest_factory` are imported from the
offline package's conftest, which is where the manifest fixtures are built and
must stay -- two copies of a fixture that describes a document format is exactly
the drift this AP is closing elsewhere.
"""

from __future__ import annotations

import pytest

from Gepetto.Epoptis.dependency_reporting.tests.conftest import (  # noqa: F401
    good_doc,
    manifest_factory,
)


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``live`` marker beside the tests that carry it.

    The same registration the offline package makes, and for the same reason:
    the marker travels with the package that uses it rather than living in the
    repo-root config, which is a global test-infrastructure surface every edit
    to broadens the planner to GLOBAL. A conftest does not reach a sibling
    directory, so this package declares its own.
    """
    config.addinivalue_line(
        "markers",
        "live: touches the real host (network, installed tools); excluded from "
        "the offline suite",
    )
