# ---
# Header_Standard: "V1.4"
# Title: "Manifest Loader Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_manifest_loader.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One fixture per loader check: each proves that a manifest breaking exactly that rule is rejected, and that the real shipped manifest passes all nine."
# DocID: "e40c4856291319fa3fa09063cb97bed9"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""The ten-check hard-fail contract.

Each test breaks one rule and asserts the loader names *that* check. Asserting
the check id rather than merely "it raised" is what keeps the tests honest: a
loader that rejected everything for the wrong reason would still pass a bare
``pytest.raises``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting.constraints import (
    ANCHOR_FAILED,
    ANCHOR_UNANCHORED,
    ANCHOR_VERIFIED,
    resolve_constraint,
    verify_all,
)
from Gepetto.Epoptis.dependency_reporting.manifest import (
    CHECKS,
    ManifestError,
    load_manifest,
)

REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"


def _expect(path: Path, check_prefix: str) -> ManifestError:
    with pytest.raises(ManifestError) as excinfo:
        load_manifest(path)
    assert excinfo.value.check == check_prefix, f"expected check {check_prefix}, got {excinfo.value.check}"
    return excinfo.value


def test_good_fixture_loads(good_doc, manifest_factory):
    manifest = load_manifest(manifest_factory(good_doc))
    assert len(manifest.rows) == 2
    assert manifest.by_id["child"]["manager_ref"] == "mgr"


def test_check_1_yaml_parse(tmp_path):
    bad = tmp_path / "dependency_manifest.yaml"
    bad.write_text("meta: {\n  broken: [unclosed\n", encoding="utf-8")
    _expect(bad, "1-yaml-parse")


def test_check_1_rejects_missing_sections(tmp_path, manifest_factory):
    _expect(manifest_factory({"meta": {}}), "1-yaml-parse")


def test_check_2_duplicate_ids(good_doc, manifest_factory):
    good_doc["dependencies"][1]["id"] = "mgr"
    _expect(manifest_factory(good_doc), "2-unique-ids")


def test_check_2_non_kebab_id(good_doc, manifest_factory):
    good_doc["dependencies"][0]["id"] = "Not_Kebab"
    _expect(manifest_factory(good_doc), "2-unique-ids")


def test_check_3_dangling_manager_ref(good_doc, manifest_factory):
    good_doc["dependencies"][1]["manager_ref"] = "does-not-exist"
    _expect(manifest_factory(good_doc), "3-manager-ref")


def test_check_4_cycle(good_doc, manifest_factory):
    good_doc["dependencies"][0]["manager_ref"] = "child"
    good_doc["dependencies"][0].pop("unmanaged_reason", None)
    good_doc["dependencies"][1]["manager_ref"] = "mgr"
    _expect(manifest_factory(good_doc), "4-no-cycles")


def test_check_5_absolute_path(good_doc, manifest_factory):
    good_doc["dependencies"][0]["install_location"] = "C:\\Program Files\\Sample"
    _expect(manifest_factory(good_doc), "5-no-absolute-paths")


def test_check_6_forbidden_term(good_doc, manifest_factory):
    good_doc["dependencies"][0]["source_annotation"] = "this row sets should_upgrade to true"
    _expect(manifest_factory(good_doc), "6-forbidden-terms")


def test_check_7_null_without_reason(good_doc, manifest_factory):
    good_doc["dependencies"][0].pop("unmanaged_reason")
    _expect(manifest_factory(good_doc), "7-unmanaged-reason-iff")


def test_check_7_managed_with_reason(good_doc, manifest_factory):
    good_doc["dependencies"][1]["unmanaged_reason"] = "os-delivered"
    _expect(manifest_factory(good_doc), "7-unmanaged-reason-iff")


def test_check_7_undeclared_reason_value(good_doc, manifest_factory):
    good_doc["dependencies"][0]["unmanaged_reason"] = "because-i-said-so"
    _expect(manifest_factory(good_doc), "7-unmanaged-reason-iff")


def test_check_8_undeclared_enum_value(good_doc, manifest_factory):
    good_doc["dependencies"][0]["version_scheme"] = "vibes"
    _expect(manifest_factory(good_doc), "8-enum-values")


def test_check_8_missing_required_field(good_doc, manifest_factory):
    good_doc["dependencies"][0].pop("aliases")
    _expect(manifest_factory(good_doc), "8-enum-values")


def test_check_9_untokenised_location(good_doc, manifest_factory):
    good_doc["dependencies"][0]["install_location"] = "some/relative/path"
    _expect(manifest_factory(good_doc), "9-location-tokens")


def test_check_10_a_line_number_anchor_is_refused(good_doc, manifest_factory):
    """The form BL-133 AP-2 removed cannot come back one entry at a time."""
    good_doc["dependencies"][0]["declared_constraints"] = [
        {"source": "pyproject.toml:31", "field": "[tool.uv] required-version"}
    ]
    error = _expect(manifest_factory(good_doc), "10-anchors")
    assert "line number" in error.detail


def test_check_10_a_malformed_anchor_is_refused(good_doc, manifest_factory):
    good_doc["dependencies"][0]["declared_constraints"] = [
        {"source": "pyproject.toml", "anchor": {"key": "a.b", "text": "x"}, "field": "two kinds"}
    ]
    _expect(manifest_factory(good_doc), "10-anchors")


def test_check_10_an_unknown_anchor_kind_is_refused(good_doc, manifest_factory):
    good_doc["dependencies"][0]["declared_constraints"] = [
        {"source": "pyproject.toml", "anchor": {"line": 31}, "field": "smuggled line"}
    ]
    _expect(manifest_factory(good_doc), "10-anchors")


def test_check_10_covers_integrity_provenance_too(good_doc, manifest_factory):
    """`expected_sha.provenance` is a citation like any other."""
    good_doc["dependencies"][0]["expected_sha"] = {
        "algorithm": "sha256",
        "value": "0" * 64,
        "artifact_kind": "archive",
        "artifact_name": "x.zip",
        "provenance": "vendor/SHA256SUMS.txt:18",
    }
    _expect(manifest_factory(good_doc), "10-anchors")


def test_all_ten_checks_have_a_test():
    """Guards the guard: an eleventh check must arrive with its own fixture."""
    assert len(CHECKS) == 10


# --------------------------------------------------------------------------
# caps are read from the manifest, never from code
# --------------------------------------------------------------------------


def test_comparison_caps_come_from_meta(good_doc, manifest_factory):
    good_doc["meta"]["version_schemes"] = [
        {"value": "semver", "comparison": ["equal", "incomparable"]},
        {"value": "os-build", "comparison": ["equal", "incomparable"]},
    ]
    good_doc["dependencies"][0]["version_scheme"] = "semver"
    good_doc["dependencies"][1]["version_scheme"] = "semver"
    manifest = load_manifest(manifest_factory(good_doc))
    # semver is normally orderable; here the manifest says otherwise and the
    # manifest wins. No constant in code may override it.
    assert manifest.comparison_caps("semver") == frozenset({"equal", "incomparable"})


# --------------------------------------------------------------------------
# the shipped manifest
# --------------------------------------------------------------------------


def test_real_manifest_passes_all_nine():
    manifest = load_manifest(REAL_MANIFEST)
    assert len(manifest.rows) >= 12
    assert manifest.comparison_caps("os-build") == frozenset({"equal", "incomparable"})
    assert manifest.comparison_caps("semver") == frozenset({"equal", "behind", "ahead", "incomparable"})


def test_scheme_none_is_declared_and_delegates():
    manifest = load_manifest(REAL_MANIFEST)
    assert manifest.comparison_caps("none") == frozenset({"manager-delegated"})
    assert "delegated" not in {e["value"] for e in manifest.meta["version_schemes"]}


def test_both_uv_worlds_carry_scheme_none_and_a_manager():
    """The two halves of the ruling: no own scheme, resolution via manager_ref."""
    manifest = load_manifest(REAL_MANIFEST)
    worlds = [r for r in manifest.rows if r["class"] == "uv-world"]
    assert len(worlds) == 2
    for row in worlds:
        assert row["version_scheme"] == "none", row["id"]
        assert isinstance(row["version_scheme"], str), row["id"]  # not YAML null
        assert row["manager_ref"] == "uv", row["id"]



# --------------------------------------------------------------------------
# provenance anchors (BL-133 AP-2, OD3)
#
# The migration's own proof. These run against the real repository because that
# is the only place the question means anything: an anchor is a claim about a
# file this package does not own, and only that file can settle it.
# --------------------------------------------------------------------------


REPO_ROOT = REAL_MANIFEST.parent.parent.parent.parent


def test_no_citation_anywhere_in_the_manifest_carries_a_line_number():
    """Grep-level, over the raw bytes: prose and machine fields alike.

    Deliberately not limited to `declared_constraints`. The audit found the same
    form in `expected_sha.provenance` and scattered through `prerequisite_notes`,
    where it goes stale exactly as quietly and misleads exactly as effectively.
    """
    import re

    pattern = re.compile(r"[A-Za-z0-9_./-]+\.(?:ps1|py|toml|json|md|yaml|yml|lock|sh|txt|cfg)[:]\d+")
    offenders = [
        (number, line.strip())
        for number, line in enumerate(REAL_MANIFEST.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []


def test_every_anchor_in_the_shipped_manifest_still_holds():
    """The acceptance property, asserted rather than eyeballed."""
    manifest = load_manifest(REAL_MANIFEST)
    verdicts = verify_all(manifest.rows, REPO_ROOT)
    failed = [v for v in verdicts if v["status"] == ANCHOR_FAILED]
    assert failed == [], failed
    assert any(v["status"] == ANCHOR_VERIFIED for v in verdicts)


def test_an_unanchored_entry_is_never_reported_as_verified():
    """Three outcomes, not two. `unanchored` must stay visibly distinct."""
    manifest = load_manifest(REAL_MANIFEST)
    verdicts = verify_all(manifest.rows, REPO_ROOT)
    unanchored = [v for v in verdicts if v["status"] == ANCHOR_UNANCHORED]
    assert unanchored, "the manifest still holds whole-file and external citations"
    for verdict in unanchored:
        assert verdict["anchor"] is None
        assert verdict["detail"]


def test_a_text_anchor_that_matches_twice_is_a_failure_not_a_first_match(tmp_path):
    """Ambiguity is the quiet-wrong-answer failure mode line numbers had."""
    (tmp_path / "f.ps1").write_text("$Floor = 7\n$Floor = 8\n", encoding="utf-8")
    resolved = resolve_constraint(
        {"source": "f.ps1", "anchor": {"text": "$Floor"}, "field": "floor"}, tmp_path
    )
    assert resolved.resolved is False
    assert "matches 2 lines" in resolved.note


def test_a_key_anchor_survives_reformatting(tmp_path):
    """The property a line number never had."""
    entry = {"source": "p.toml", "anchor": {"key": "tool.uv.required-version"}, "field": "required-version"}
    (tmp_path / "p.toml").write_text('[tool.uv]\nrequired-version = ">=0.12.2"\n', encoding="utf-8")
    before = resolve_constraint(entry, tmp_path)
    (tmp_path / "p.toml").write_text(
        '# a new header\n# and another\n\n[tool.uv]\n\nrequired-version = ">=0.12.2"\n', encoding="utf-8"
    )
    after = resolve_constraint(entry, tmp_path)
    assert before.resolved and after.resolved
    assert before.value == after.value == ">=0.12.2"


def test_the_python_row_probe_is_not_resolved_through_path():
    """F1: the reading must be the host's, whatever shell started the reporter."""
    row = load_manifest(REAL_MANIFEST).by_id["python"]
    binary = row["version_check"]["bin"]
    assert "/" in binary or "\\" in binary, binary
    assert binary.startswith("%USERPROFILE%"), binary
    assert row["install_location"] in binary, "the probe and the declared location must agree"
