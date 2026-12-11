"""The ten-check hard-fail contract.

Each test breaks one rule and asserts the loader names *that* check. Asserting
the check id rather than merely "it raised" is what keeps the tests honest: a
loader that rejected everything for the wrong reason would still pass a bare
``pytest.raises``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting.constraints import (
    ANCHOR_FAILED,
    verify_all,
)
from os_organism.Epoptis.dependency_reporting.manifest import (
    ManifestError,
    load_manifest,
)
from os_organism.Epoptis.dependency_reporting.worlds import observed_package

REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"


def _expect(path: Path, check_prefix: str) -> ManifestError:
    with pytest.raises(ManifestError) as excinfo:
        load_manifest(path)
    assert excinfo.value.check == check_prefix, f"expected check {check_prefix}, got {excinfo.value.check}"
    return excinfo.value


@pytest.mark.tier_b
def test_good_fixture_loads(good_doc, manifest_factory):
    manifest = load_manifest(manifest_factory(good_doc))
    assert len(manifest.rows) == 2
    assert manifest.by_id["child"]["manager_ref"] == "mgr"


# --------------------------------------------------------------------------
# check 11 — the watchlist observes, and cannot be made to grade
# --------------------------------------------------------------------------


def _watch(**overrides):
    entry = {
        "id": "some-watch",
        "subject": None,
        "kind": "release-threshold",
        "condition": "a release at or above 9.9.9 exists",
        "rationale": "because the advisory names a version that has not shipped",
        "recorded": "2026-08-24",
    }
    entry.update(overrides)
    return entry


@pytest.fixture
def watch_doc(good_doc):
    good_doc["meta"]["watchlist_kinds"] = [
        {"value": "release-threshold", "meaning": "watch for a release at or above a named version"},
    ]
    good_doc["watchlist"] = [_watch()]
    return good_doc


@pytest.mark.tier_b
@pytest.mark.parametrize(
    "verdict_key", ["verdict"]
)
def test_check_11_rejects_every_verdict_key(watch_doc, manifest_factory, verdict_key):
    """The P1 boundary, enforced rather than intended.

    This is the check that matters. A watch entry is the most natural place for
    observation-only to erode: ``status: met`` looks like bookkeeping and turns
    the section into a to-do list with a conclusion attached. Rejecting the key
    at load time means the erosion has to be argued for by editing the loader,
    not slipped in with a row.
    """
    watch_doc["watchlist"][0][verdict_key] = "anything at all"
    error = _expect(manifest_factory(watch_doc), "11-watchlist")
    assert verdict_key in str(error)


@pytest.mark.tier_b
@pytest.mark.parametrize("field", ["subject", "condition"])
def test_check_11_requires_every_field(watch_doc, manifest_factory, field):
    del watch_doc["watchlist"][0][field]
    _expect(manifest_factory(watch_doc), "11-watchlist")


# --------------------------------------------------------------------------
# provenance anchors (BL-133 AP-2, OD3)
#
# The migration's own proof. These run against the real repository because that
# is the only place the question means anything: an anchor is a claim about a
# file this package does not own, and only that file can settle it.
# --------------------------------------------------------------------------


REPO_ROOT = REAL_MANIFEST.parent.parent.parent.parent


def test_every_anchor_of_the_shipped_manifest_holds():
    """The shipped manifest's citations, verified as ``--verify-anchors`` does.

    A citation that stops holding (moved key, reworded line, renamed file)
    turns its declared constraint into ``unresolved``, and the pin silently
    drops out of ``comparison_declared``: the report then judges a version
    against nothing. No gate runs ``--verify-anchors``, so only this catches the
    edit that breaks one. Files only: no network, no host probe.
    """
    manifest = load_manifest(REAL_MANIFEST)
    package = observed_package(REPO_ROOT)
    verdicts = verify_all(manifest.rows, REPO_ROOT, None if package is None else REPO_ROOT / package)
    assert verdicts, "the shipped manifest cites nothing to verify"
    failed = [f"{v['row']}: {v['source']} {v['anchor']!r}: {v['detail']}"
              for v in verdicts if v["status"] == ANCHOR_FAILED]
    assert not failed, "anchors that no longer hold:\n" + "\n".join(failed)


# === BL-149 AP-3: a duplicate key is check 1, not a twelfth check ===

# --- rule tables ------------------------------------------------------------


def _rule_check_1_yaml_parse(tmp_path):
    bad = tmp_path / "dependency_manifest.yaml"
    bad.write_text("meta: {\n  broken: [unclosed\n", encoding="utf-8")
    _expect(bad, "1-yaml-parse")


def _rule_check_2_duplicate_ids(good_doc, manifest_factory):
    good_doc["dependencies"][1]["id"] = "mgr"
    _expect(manifest_factory(good_doc), "2-unique-ids")


def _rule_check_3_dangling_manager_ref(good_doc, manifest_factory):
    good_doc["dependencies"][1]["manager_ref"] = "does-not-exist"
    _expect(manifest_factory(good_doc), "3-manager-ref")


def _rule_check_4_cycle(good_doc, manifest_factory):
    good_doc["dependencies"][0]["manager_ref"] = "child"
    good_doc["dependencies"][0].pop("unmanaged_reason", None)
    good_doc["dependencies"][1]["manager_ref"] = "mgr"
    _expect(manifest_factory(good_doc), "4-no-cycles")


def _rule_check_5_absolute_path(good_doc, manifest_factory):
    good_doc["dependencies"][0]["install_location"] = "C:\\Program Files\\Sample"
    _expect(manifest_factory(good_doc), "5-no-absolute-paths")


def _rule_check_7_null_without_reason(good_doc, manifest_factory):
    good_doc["dependencies"][0].pop("unmanaged_reason")
    _expect(manifest_factory(good_doc), "7-unmanaged-reason-iff")


def _rule_check_8_missing_required_field(good_doc, manifest_factory):
    good_doc["dependencies"][0].pop("aliases")
    _expect(manifest_factory(good_doc), "8-enum-values")


def _rule_check_9_untokenised_location(good_doc, manifest_factory):
    good_doc["dependencies"][0]["install_location"] = "some/relative/path"
    _expect(manifest_factory(good_doc), "9-location-tokens")


def _rule_check_10_a_line_number_anchor_is_refused(good_doc, manifest_factory):
    """The form BL-133 AP-2 removed cannot come back one entry at a time."""
    good_doc["dependencies"][0]["declared_constraints"] = [
        {"source": "pyproject.toml:31", "field": "[tool.uv] required-version"}
    ]
    error = _expect(manifest_factory(good_doc), "10-anchors")
    assert "line number" in error.detail


def _rule_check_11_rejects_a_subject_that_resolves_to_no_row(watch_doc, manifest_factory):
    watch_doc["watchlist"][0]["subject"] = "no-such-row"
    _expect(manifest_factory(watch_doc), "11-watchlist")


def _rule_duplicate_inside_one_dependency_row_is_rejected(tmp_path):
    """Check 2 compares ids across the list, so it cannot see this one."""
    bad = tmp_path / "dependency_manifest.yaml"
    bad.write_text(
        "meta:\n"
        "  version_schemes: {}\n"
        "dependencies:\n"
        "  - id: x\n"
        "    id: y\n",
        encoding="utf-8",
    )

    error = _expect(bad, "1-yaml-parse")
    assert "duplicate key 'id'" in str(error)


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_check_1_yaml_parse,
    _rule_check_2_duplicate_ids,
    _rule_check_3_dangling_manager_ref,
    _rule_check_4_cycle,
    _rule_check_5_absolute_path,
    _rule_check_7_null_without_reason,
    _rule_check_8_missing_required_field,
    _rule_check_9_untokenised_location,
    _rule_check_10_a_line_number_anchor_is_refused,
    _rule_check_11_rejects_a_subject_that_resolves_to_no_row,
    _rule_duplicate_inside_one_dependency_row_is_rejected,
], ids=[
    'check_1_yaml_parse',
    'check_2_duplicate_ids',
    'check_3_dangling_manager_ref',
    'check_4_cycle',
    'check_5_absolute_path',
    'check_7_null_without_reason',
    'check_8_missing_required_field',
    'check_9_untokenised_location',
    'check_10_a_line_number_anchor_is_refused',
    'check_11_rejects_a_subject_that_resolves_to_no_row',
    'duplicate_inside_one_dependency_row_is_rejected',
])
def test_manifest_check_rules(rule, run_rule):
    """Each loader check refuses its own malformed manifest before anything is observed."""
    run_rule(rule)


# === the Rust vocabulary is declared, and only what is declared ===

_RUST_CLASSES = ("cargo-world", "cargo-tool")
_RUST_KINDS = ("rustup", "cargo")


def test_rust_vocabulary_loads_and_anything_undeclared_is_still_refused(good_doc, manifest_factory):
    """The shipped manifest declares and uses the AP-5 values; a near-miss spelling is check 8.

    The loader is vocabulary-driven: a class or kind is valid because meta lists
    it, so the refusal is proven against the shipped vocabulary rather than the
    fixture's narrower one, where any Rust value would fail for the trivial reason.
    """
    real = load_manifest(REAL_MANIFEST)
    assert set(_RUST_CLASSES) <= set(real.meta["classes"])
    assert set(_RUST_KINDS) <= set(real.meta["acquisition_kinds"])
    used = {(r["class"], r["acquisition_kind"]) for r in real.rows}
    assert {("cargo-world", "cargo"), ("cargo-tool", "cargo"), ("toolchain", "rustup")} <= used

    good_doc["meta"]["classes"] = list(real.meta["classes"])
    good_doc["meta"]["acquisition_kinds"] = list(real.meta["acquisition_kinds"])
    row = good_doc["dependencies"][1]
    row.update({"class": "cargo-world", "acquisition_kind": "cargo"})
    load_manifest(manifest_factory(good_doc, "declared.yaml"))

    for key, value in (("class", "cargo-crate"), ("acquisition_kind", "cargo-binstall")):
        bad = {**row, key: value}
        good_doc["dependencies"][1] = bad
        error = _expect(manifest_factory(good_doc, f"undeclared-{key}.yaml"), "8-enum-values")
        assert value in error.detail
