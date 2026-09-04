# ---
# Header_Standard: "V1.4"
# Title: "Observation Semantics Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_observation.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Comparison caps, integrity verdicts including not_pinned for an extracted exe, declared-constraint violation, and the rule that a prerelease never drives a behind verdict."
# DocID: "f0236ccd42642ca91c586387c557a745"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Semantics that a reader of the report depends on being true."""

from __future__ import annotations

import hashlib

import pytest

from Gepetto.Epoptis.dependency_reporting.adapters import (
    STATUS_MANAGER_FAILED,
    STATUS_OK,
    STATUS_PARSE_FAILED,
    STATUS_SOURCE_UNAVAILABLE,
)
from Gepetto.Epoptis.dependency_reporting.constraints import (
    DeclaredConstraint,
    evaluate_declared,
)
from Gepetto.Epoptis.dependency_reporting.observe import (
    compare_upstream,
    evaluate_integrity,
    resolve_observation_status,
)

SEMVER_CAPS = frozenset({"equal", "behind", "ahead", "incomparable"})
CAPPED = frozenset({"equal", "incomparable"})
DELEGATED_CAPS = frozenset({"manager-delegated"})


# --------------------------------------------------------------------------
# comparison caps
# --------------------------------------------------------------------------


def test_semver_behind_with_distance():
    verdict, distance = compare_upstream("2.10.2", "2.11.4", "semver", SEMVER_CAPS)
    assert verdict == "behind"
    assert distance == "minor"


@pytest.mark.parametrize(
    ("installed", "latest", "expected"),
    [("1.0.0", "2.0.0", "major"), ("1.0.0", "1.0.3", "patch"), ("1.2.0", "1.5.0", "minor")],
)
def test_distance_only_for_semver(installed, latest, expected):
    _, distance = compare_upstream(installed, latest, "semver", SEMVER_CAPS)
    assert distance == expected


def test_os_build_never_reports_behind():
    """The core cap test: two orderable-looking builds must stay incomparable."""
    verdict, distance = compare_upstream("1.29.290", "1.30.400", "os-build", CAPPED)
    assert verdict == "incomparable"
    assert distance is None


def test_os_build_equal_is_still_allowed():
    verdict, _ = compare_upstream("1.29.290", "1.29.290", "os-build", CAPPED)
    assert verdict == "equal"


def test_scheme_none_delegates_instead_of_comparing():
    """A uv world has no scalar of its own; the manager answers for it.

    The distinction this replaced matters: `incomparable` would have claimed
    these two strings cannot be ordered, when the truth is that neither string
    is the row's version in the first place.
    """
    verdict, distance = compare_upstream("3.14.7", None, "none", DELEGATED_CAPS)
    assert verdict == "manager-delegated"
    assert distance is None


def test_scheme_none_delegates_even_with_two_orderable_values():
    """The cap decides, not the shape of the data."""
    verdict, _ = compare_upstream("3.14.6", "3.14.7", "none", DELEGATED_CAPS)
    assert verdict == "manager-delegated"


def test_unknown_when_a_side_is_missing():
    assert compare_upstream(None, "1.0.0", "semver", SEMVER_CAPS)[0] == "unknown"
    assert compare_upstream("1.0.0", None, "semver", SEMVER_CAPS)[0] == "unknown"


def test_non_numeric_version_is_incomparable_not_behind():
    verdict, _ = compare_upstream("0.0.10+105e17a7", "nightly-build", "semver", SEMVER_CAPS)
    assert verdict == "incomparable"


def test_cap_overrides_a_real_ordering():
    """Even a genuine ordering is discarded when the scheme forbids ordering."""
    verdict, _ = compare_upstream("1.0.0", "9.9.9", "opaque", CAPPED)
    assert verdict == "incomparable"


# --------------------------------------------------------------------------
# observation_status precedence
# --------------------------------------------------------------------------


def test_status_ok_only_when_nothing_failed():
    assert resolve_observation_status(False, None, STATUS_OK) == STATUS_OK


def test_manager_failure_outranks_everything():
    """A row nobody asked cannot be described by what the asking would have hit."""
    assert resolve_observation_status(True, STATUS_PARSE_FAILED, STATUS_OK) == STATUS_MANAGER_FAILED
    assert resolve_observation_status(True, None, STATUS_SOURCE_UNAVAILABLE) == STATUS_MANAGER_FAILED


def test_local_probe_failure_outranks_the_upstream_one():
    """The row's own reading is the primary observation; both errors survive as fields."""
    assert resolve_observation_status(False, STATUS_PARSE_FAILED, STATUS_SOURCE_UNAVAILABLE) == STATUS_PARSE_FAILED


def test_upstream_status_is_reported_when_the_local_side_succeeded():
    assert resolve_observation_status(False, None, STATUS_SOURCE_UNAVAILABLE) == STATUS_SOURCE_UNAVAILABLE
    assert resolve_observation_status(False, None, STATUS_PARSE_FAILED) == STATUS_PARSE_FAILED


# --------------------------------------------------------------------------
# integrity
# --------------------------------------------------------------------------


def _tracked_row(expected: str) -> dict:
    return {
        "id": "vendored",
        "expected_sha": {
            "algorithm": "sha256",
            "value": expected,
            "artifact_kind": "tracked-binary",
            "provenance": "README.md:40",
        },
        "version_check": {"bin": "%GEPETTO_OS_ROOT%/artifact.bin"},
    }


def test_integrity_sha_match(tmp_path):
    artifact = tmp_path / "artifact.bin"
    artifact.write_bytes(b"gepetto")
    digest = hashlib.sha256(b"gepetto").hexdigest()
    verdict, conflicts = evaluate_integrity(_tracked_row(digest), str(artifact))
    assert verdict == "sha_match"
    assert conflicts == []


def test_integrity_sha_mismatch_reports_a_conflict(tmp_path):
    artifact = tmp_path / "artifact.bin"
    artifact.write_bytes(b"tampered")
    verdict, conflicts = evaluate_integrity(_tracked_row("0" * 64), str(artifact))
    assert verdict == "sha_mismatch"
    assert len(conflicts) == 1
    assert "does not match on-disk" in conflicts[0]


def test_integrity_not_pinned_for_extracted_exe(tmp_path):
    """The tunnel-client case: the pin covers an archive, the file is an exe.

    Reporting sha_match here would be the worst possible failure — a green
    integrity line for a binary whose digest was never actually checked.
    """
    artifact = tmp_path / "tunnel-client.exe"
    artifact.write_bytes(b"binary")
    row = {
        "id": "tunnel-client",
        "expected_sha": {
            "algorithm": "sha256",
            "value": "5e64a056f1d96786da0a6f8db1da5f5f4a03fd19a90d951a25cf2ca8d9093d00",
            "artifact_kind": "archive",
            "artifact_name": "tunnel-client-v0.0.10-windows-amd64.zip",
            "covers_installed_executable": False,
        },
        "version_check": {"bin": "%GEPETTO_OS_ROOT%/tunnel-client.exe"},
    }
    verdict, conflicts = evaluate_integrity(row, str(artifact))
    assert verdict == "not_pinned(archive)"
    assert conflicts == []


def test_integrity_not_applicable_without_a_pin():
    verdict, conflicts = evaluate_integrity({"id": "uv"}, None)
    assert verdict == "not_applicable"
    assert conflicts == []


# --------------------------------------------------------------------------
# declared constraints
# --------------------------------------------------------------------------


def test_declared_violation_is_the_f01_pattern():
    """Installed 3.14.7 against a .python-version pin of 3.14.6."""
    constraints = [
        DeclaredConstraint(source=".python-version:1", field="interpreter pin, root world", value="3.14.6", resolved=True)
    ]
    verdict, reasons = evaluate_declared("3.14.7", constraints)
    assert verdict == "violates"
    assert "pins 3.14.6" in reasons[0]
    assert "installed is 3.14.7" in reasons[0]


def test_declared_conforms_when_pin_matches():
    constraints = [DeclaredConstraint(".python-version:1", "interpreter pin", "3.14.6", True)]
    assert evaluate_declared("3.14.6", constraints)[0] == "conforms"


def test_ranges_are_observed_but_not_judged():
    """A PEP 440 range is not evaluated: this reporter is not a resolver."""
    constraints = [DeclaredConstraint("pyproject.toml:4", "[project] requires-python", ">=3.14,<3.15", True)]
    verdict, reasons = evaluate_declared("3.14.7", constraints)
    assert verdict == "no-declaration"
    assert "ranges are not evaluated" in reasons[0]


def test_no_declaration_when_none_cited():
    assert evaluate_declared("1.0.0", [])[0] == "no-declaration"


def test_unknown_when_installed_missing():
    constraints = [DeclaredConstraint(".python-version:1", "interpreter pin", "3.14.6", True)]
    assert evaluate_declared(None, constraints)[0] == "unknown"
