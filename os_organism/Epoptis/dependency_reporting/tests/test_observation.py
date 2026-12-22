"""Semantics that a reader of the report depends on being true."""

from __future__ import annotations

import hashlib

import pytest

from os_organism.Epoptis.dependency_reporting.adapters import (
    STATUS_PARSE_FAILED,
    STATUS_SOURCE_UNAVAILABLE,
)
from os_organism.Epoptis.dependency_reporting.constraints import (
    DeclaredConstraint,
    constraint_state,
    evaluate_declared,
    resolve_all,
)
from os_organism.Epoptis.dependency_reporting.consumers import OBSERVED, UNKNOWN
from os_organism.Epoptis.dependency_reporting.consumers import scan as scan_consumers
from os_organism.Epoptis.dependency_reporting.observe import (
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


@pytest.mark.tier_b
@pytest.mark.parametrize(
    ("installed", "latest", "expected"),
    [("1.0.0", "2.0.0", "major"), ("1.0.0", "1.0.3", "patch")],
)
def test_distance_only_for_semver(installed, latest, expected):
    _, distance = compare_upstream(installed, latest, "semver", SEMVER_CAPS)
    assert distance == expected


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
        "version_check": {"bin": "%OS_ORGANISM_OS_ROOT%/artifact.bin"},
    }


# --- rule tables ------------------------------------------------------------


def _rule_semver_behind_with_distance():
    verdict, distance = compare_upstream("2.10.2", "2.11.4", "semver", SEMVER_CAPS)
    assert verdict == "behind"
    assert distance == "minor"


def _rule_declared_violation_is_the_f01_pattern():
    """Installed 3.14.7 against a .python-version pin of 3.14.6."""
    constraints = [
        DeclaredConstraint(source=".python-version:1", field="interpreter pin, root world", value="3.14.6", resolved=True)
    ]
    verdict, reasons = evaluate_declared("3.14.7", constraints)
    assert verdict == "violates"
    assert "pins 3.14.6" in reasons[0]
    assert "installed is 3.14.7" in reasons[0]


def _rule_unknown_when_a_side_is_missing():
    assert compare_upstream(None, "1.0.0", "semver", SEMVER_CAPS)[0] == "unknown"
    assert compare_upstream("1.0.0", None, "semver", SEMVER_CAPS)[0] == "unknown"


def _rule_integrity_sha_mismatch_reports_a_conflict(tmp_path):
    artifact = tmp_path / "artifact.bin"
    artifact.write_bytes(b"tampered")
    verdict, conflicts = evaluate_integrity(_tracked_row("0" * 64), str(artifact))
    assert verdict == "sha_mismatch"
    assert len(conflicts) == 1
    assert "does not match on-disk" in conflicts[0]


@pytest.mark.parametrize("rule", [
    _rule_semver_behind_with_distance,
    _rule_declared_violation_is_the_f01_pattern,
    _rule_unknown_when_a_side_is_missing,
    _rule_integrity_sha_mismatch_reports_a_conflict,
], ids=[
    'semver_behind_with_distance',
    'declared_violation_is_the_f01_pattern',
    'unknown_when_a_side_is_missing',
    'integrity_sha_mismatch_reports_a_conflict',
])
def test_row_verdicts(rule, run_rule):
    """Per-row verdict facts: behind with distance, a violated pin, UNKNOWN on a missing side, a digest conflict."""
    run_rule(rule)


@pytest.mark.parametrize("package", ["os_organism", "Gepetto"])
def test_consumer_facts_count_repository_call_sites_and_flag_the_paths(tmp_path, package):
    """The five consumer fields of a row: edges, their count and the three path flags.

    Mentions under an excluded directory, inside the reporter itself, in
    documentation or in an unscanned suffix are not edges; a row named nowhere
    stays ``unknown``. The
    path flags follow the scanned tree's package: a v1 tree (``Gepetto``) is on
    its boot and deploy paths just as a checkout is.
    """
    files = {
        f"{package}/setup.ps1": "frobctl --version\n",
        f"{package}/EC/device_agents/deploy/ops.py": "import zzfrob\n",
        f"{package}/EC/file_service/adapters/mcp_adapter.py": "PLONK = 'plonkd'\n",
        "tools/use.cmd": "ZZFROB is used here.\n",
        "tools/notes.md": "zzfrob, plonkd\n",
        f"{package}/EC/README.MD": "zzfrob\n",
        ".venv/Lib/zzfrob.py": "zzfrob\n",
        f"{package}/Epoptis/dependency_reporting/manifest.json": '{"id": "zzfrob"}\n',
        "tools/notes.txt": "zzfrob\n",
    }
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    rows = (
        {"id": "zzfrob", "aliases": ["frobctl"]},
        {"id": "plonkd"},
        {"id": "quuxnever"},
    )

    facts = scan_consumers(rows, tmp_path, package)

    frob = facts["zzfrob"]
    assert frob.consumer_edges == [
        f"{package}/EC/device_agents/deploy/ops.py",
        f"{package}/setup.ps1",
        "tools/use.cmd",
    ]
    assert frob.consumer_count == 3
    assert (frob.on_boot_path, frob.on_deploy_path, frob.on_pm_access_path) == (OBSERVED, OBSERVED, UNKNOWN)
    plonk = facts["plonkd"]
    assert plonk.consumer_count == 1
    assert (plonk.on_boot_path, plonk.on_deploy_path, plonk.on_pm_access_path) == (UNKNOWN, UNKNOWN, OBSERVED)
    never = facts["quuxnever"]
    assert (never.consumer_count, never.consumer_edges) == (0, [])
    assert (never.on_boot_path, never.on_deploy_path, never.on_pm_access_path) == (UNKNOWN, UNKNOWN, UNKNOWN)


def _rule_os_build_never_reports_behind():
    """The core cap test: two orderable-looking builds must stay incomparable."""
    verdict, distance = compare_upstream("1.29.290", "1.30.400", "os-build", CAPPED)
    assert verdict == "incomparable"
    assert distance is None


def _rule_scheme_none_delegates_instead_of_comparing():
    """A uv world has no scalar of its own; the manager answers for it.

    The distinction this replaced matters: `incomparable` would have claimed
    these two strings cannot be ordered, when the truth is that neither string
    is the row's version in the first place.
    """
    verdict, distance = compare_upstream("3.14.7", None, "none", DELEGATED_CAPS)
    assert verdict == "manager-delegated"
    assert distance is None


def _rule_non_numeric_version_is_incomparable_not_behind():
    verdict, _ = compare_upstream("0.0.10+105e17a7", "nightly-build", "semver", SEMVER_CAPS)
    assert verdict == "incomparable"


def _rule_cap_overrides_a_real_ordering():
    """Even a genuine ordering is discarded when the scheme forbids ordering."""
    verdict, _ = compare_upstream("1.0.0", "9.9.9", "opaque", CAPPED)
    assert verdict == "incomparable"


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_os_build_never_reports_behind,
    _rule_scheme_none_delegates_instead_of_comparing,
    _rule_non_numeric_version_is_incomparable_not_behind,
    _rule_cap_overrides_a_real_ordering,
], ids=[
    'os_build_never_reports_behind',
    'scheme_none_delegates_instead_of_comparing',
    'non_numeric_version_is_incomparable_not_behind',
    'cap_overrides_a_real_ordering',
])
def test_comparison_cap_rules(rule, run_rule):
    run_rule(rule)


def _rule_local_probe_failure_outranks_the_upstream_one():
    """The row's own reading is the primary observation; both errors survive as fields."""
    assert resolve_observation_status(STATUS_PARSE_FAILED, STATUS_SOURCE_UNAVAILABLE) == STATUS_PARSE_FAILED


def _rule_upstream_status_is_reported_when_the_local_side_succeeded():
    assert resolve_observation_status(None, STATUS_SOURCE_UNAVAILABLE) == STATUS_SOURCE_UNAVAILABLE
    assert resolve_observation_status(None, STATUS_PARSE_FAILED) == STATUS_PARSE_FAILED


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_local_probe_failure_outranks_the_upstream_one,
    _rule_upstream_status_is_reported_when_the_local_side_succeeded,
], ids=[
    'local_probe_failure_outranks_the_upstream_one',
    'upstream_status_is_reported_when_the_local_side_succeeded',
])
def test_observation_status_rules(rule, run_rule):
    run_rule(rule)


def _rule_integrity_sha_match(tmp_path):
    artifact = tmp_path / "artifact.bin"
    artifact.write_bytes(b"gepetto")
    digest = hashlib.sha256(b"gepetto").hexdigest()
    verdict, conflicts = evaluate_integrity(_tracked_row(digest), str(artifact))
    assert verdict == "sha_match"
    assert conflicts == []


def _rule_integrity_not_applicable_without_a_pin():
    verdict, conflicts = evaluate_integrity({"id": "uv"}, None)
    assert verdict == "not_applicable"
    assert conflicts == []


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_integrity_sha_match,
    _rule_integrity_not_applicable_without_a_pin,
], ids=[
    'integrity_sha_match',
    'integrity_not_applicable_without_a_pin',
])
def test_integrity_rules(rule, run_rule):
    run_rule(rule)


def _rule_declared_conforms_when_pin_matches():
    constraints = [DeclaredConstraint(".python-version:1", "interpreter pin", "3.14.6", True)]
    assert evaluate_declared("3.14.6", constraints)[0] == "conforms"


def _rule_ranges_are_observed_but_not_judged():
    """A PEP 440 range is not evaluated: this reporter is not a resolver."""
    constraints = [DeclaredConstraint("pyproject.toml:4", "[project] requires-python", ">=3.14,<3.15", True)]
    verdict, reasons = evaluate_declared("3.14.7", constraints)
    assert verdict == "no-declaration"
    assert "ranges are not evaluated" in reasons[0]


def _rule_unknown_when_installed_missing():
    constraints = [DeclaredConstraint(".python-version:1", "interpreter pin", "3.14.6", True)]
    assert evaluate_declared(None, constraints)[0] == "unknown"


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_declared_conforms_when_pin_matches,
    _rule_ranges_are_observed_but_not_judged,
    _rule_unknown_when_installed_missing,
], ids=[
    'declared_conforms_when_pin_matches',
    'ranges_are_observed_but_not_judged',
    'unknown_when_installed_missing',
])
def test_declared_constraint_rules(rule, run_rule):
    run_rule(rule)


@pytest.mark.parametrize(
    ("entries", "states", "verdict"),
    [
        ([], [], "no-declaration"),
        ([{"source": "gone.txt", "anchor": {"whole_file": True}, "field": "version pin"}],
         ["unresolved-anchor"], "no-declaration"),
        ([{"source": "setup.txt", "anchor": {"text": "#Requires -Version"}, "field": "floor"},
          {"source": "launch.txt", "anchor": {"text": "Major -lt"}, "field": "major floor"}],
         ["recorded-not-evaluated"] * 2, "no-declaration"),
        ([{"source": "setup.txt", "field": "whole block"}], ["whole-file-reference"], "no-declaration"),
        ([{"source": "wrong.txt", "anchor": {"whole_file": True}, "field": "version pin"}], ["exact-pin"], "violates"),
        ([{"source": "right.txt", "anchor": {"whole_file": True}, "field": "version pin"}], ["exact-pin"], "conforms"),
    ],
    ids=["none", "unresolved-anchor", "independent-floors", "unanchored", "wrong-pin", "correct-pin"],
)
def test_a_missing_declaration_an_unresolved_anchor_and_a_floor_read_apart(tmp_path, entries, states, verdict):
    """Catches a broken anchor or a recorded floor reported as if the row declared nothing (or only a range)."""
    for name, text in {"setup.txt": "#Requires -Version 7.4\n", "launch.txt": "if (Major -lt 7) {\n",
                       "wrong.txt": "7.5.0\n", "right.txt": "7.6.1\n"}.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    constraints = resolve_all({"declared_constraints": entries}, tmp_path)
    assert [constraint_state(c) for c in constraints] == states
    found, reasons = evaluate_declared("7.6.1", constraints)
    assert found == verdict
    if verdict == "no-declaration":
        assert [r.split(" ", 1)[0] for r in reasons] == [e["source"] for e in entries], "one reason per constraint"


@pytest.mark.parametrize(
    ("installed", "latest", "expected"),
    [
        ("1.2.1+spec-1.1.0", "1.2.2+spec-1.1.0", ("behind", "patch")),
        ("1.2.1+spec-1.1.0", "1.2.1+spec-1.1.0", ("equal", None)),
        ("0.7.20", "0.8.0", ("behind", "minor")),
        ("0.10.0", "0.9.152", ("ahead", "minor")),
    ],
)
def test_crate_versions_with_build_metadata_and_zero_x_compare_by_core(installed, latest, expected):
    """SemVer build metadata never orders; 0.x orders numerically, not as text."""
    assert compare_upstream(installed, latest, "semver", SEMVER_CAPS) == expected
