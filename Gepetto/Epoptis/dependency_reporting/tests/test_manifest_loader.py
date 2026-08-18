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
"""The nine-check hard-fail contract.

Each test breaks one rule and asserts the loader names *that* check. Asserting
the check id rather than merely "it raised" is what keeps the tests honest: a
loader that rejected everything for the wrong reason would still pass a bare
``pytest.raises``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting.manifest import CHECKS, ManifestError, load_manifest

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


def test_all_nine_checks_have_a_test():
    """Guards the guard: a tenth check must arrive with its own fixture."""
    assert len(CHECKS) == 9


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


def test_real_manifest_has_exactly_one_finding():
    manifest = load_manifest(REAL_MANIFEST)
    findings = [r["id"] for r in manifest.rows if r.get("unmanaged_reason") == "unmanaged-finding"]
    assert findings == ["caddy"]
