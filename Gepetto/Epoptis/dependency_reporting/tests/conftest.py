# ---
# Header_Standard: "V1.4"
# Title: "Dependency Reporting Test Fixtures"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/conftest.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Builds a minimal but fully valid manifest in a tmp repo, plus mutators that break exactly one loader check at a time so each of the nine failures is proven in isolation."
# DocID: "18d9ae2f7d9cf7c90c201f61528ceb4d"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Offline fixtures.

The good manifest is built here rather than copied from the real one on
purpose: a fixture that tracks production would make the loader tests pass or
fail for reasons that have nothing to do with the loader. Each bad fixture
breaks exactly one check, so a failure names its own cause.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``live`` marker locally.

    Declared here rather than in the repo-root pytest.ini so the marker travels
    with the package that uses it: anyone running this package's tests gets it,
    and the offline suite stays selectable with ``-m "not live"`` without the
    root configuration having to know about it.
    """
    config.addinivalue_line(
        "markers", "live: touches the real host (network, installed tools); excluded from the offline suite"
    )

GOOD_META: dict[str, Any] = {
    "manifest_version": 1,
    "bl": "BL-121",
    "ap": "AP-4a",
    "purpose": "observation-metadata-only",
    "location_tokens": [
        {"token": "%GEPETTO_OS_ROOT%", "meaning": "repo root"},
        {"token": "%USERPROFILE%", "meaning": "user profile"},
    ],
    "classes": ["toolchain", "uv-world", "vendor-binary", "machine-layer", "pm-tooling"],
    "acquisition_kinds": ["winget", "uv", "npm-global", "github-release", "manual", "os"],
    "version_check_strategies": ["cli_regex", "file_read", "manager_query"],
    "version_schemes": [
        {"value": "semver", "comparison": ["equal", "behind", "ahead", "incomparable"]},
        # Required of every manifest this reporter loads, not only of the shipped
        # one: package observations compare under it, and generate_report
        # resolves its caps before the first row is observed.
        {"value": "pep440", "comparison": ["equal", "behind", "ahead", "incomparable"]},
        {"value": "os-build", "comparison": ["equal", "incomparable"]},
        {"value": "none", "comparison": ["manager-delegated"]},
        {"value": "opaque", "comparison": ["equal", "incomparable"]},
        {"value": "digest", "comparison": ["equal", "incomparable"]},
        {"value": "calver", "comparison": ["equal", "behind", "ahead", "incomparable"]},
    ],
    "unmanaged_reasons": [
        {"value": "os-delivered", "meaning": "ships with the OS"},
        {"value": "external-manager-no-row", "meaning": "managed elsewhere"},
        {"value": "manual-vendor-drop", "meaning": "hand placed"},
        {"value": "unmanaged-finding", "meaning": "a finding"},
    ],
}


def _row(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "sample",
        "class": "toolchain",
        "manager_ref": None,
        "unmanaged_reason": "os-delivered",
        "acquisition_kind": "os",
        "install_location": "%USERPROFILE%/bin",
        "declared_constraints": [],
        "version_check": {"strategy": "cli_regex", "bin": "sample", "args": ["--version"], "regex": r"^(\d+\.\d+\.\d+)"},
        "latest_source": None,
        "version_scheme": "semver",
        "prerequisite_notes": [],
        "aliases": [],
        "source_annotation": "fixture row",
    }
    base.update(over)
    return base


def _managed_row(**over: Any) -> dict[str, Any]:
    """A row with a manager. Must carry no unmanaged_reason at all (check 7)."""
    row = _row(**over)
    row.pop("unmanaged_reason", None)
    return row


GOOD_ROWS: list[dict[str, Any]] = [
    _row(id="mgr", **{"class": "machine-layer"}),
    _managed_row(
        id="child",
        manager_ref="mgr",
        acquisition_kind="winget",
        latest_source="winget:Vendor.Child",
    ),
]


@pytest.fixture
def good_doc() -> dict[str, Any]:
    return {"meta": copy.deepcopy(GOOD_META), "dependencies": copy.deepcopy(GOOD_ROWS)}


def write_manifest(path: Path, doc: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


@pytest.fixture
def manifest_factory(tmp_path: Path):
    def _make(doc: dict[str, Any], name: str = "dependency_manifest.yaml") -> Path:
        return write_manifest(tmp_path / name, doc)

    return _make
