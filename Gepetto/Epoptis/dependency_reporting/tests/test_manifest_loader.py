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


def test_check_1_rejects_missing_sections(manifest_factory):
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


def test_check_10_rejects_a_line_number_in_prose(good_doc, manifest_factory):
    """The ban covers free text, because free text is where it came back.

    AP-2 migrated the structured citations and the form promptly survived in two
    ``prerequisite_notes`` entries — one of them naming lines that held entirely
    unrelated content. A rule enforced only on the fields that were already
    cleaned teaches the habit to move somewhere the check cannot see.
    """
    good_doc["dependencies"][0]["prerequisite_notes"] = [
        "Gitignored machine-local drop (.gitignore:166-168); not restored by clone."
    ]
    _expect(manifest_factory(good_doc), "10-anchors")


def test_check_10_leaves_host_and_port_alone(good_doc, manifest_factory):
    """The other half of the rule: ``host:port`` is not a citation.

    A bare ``<word>:<digits>`` ban would have made this manifest unable to state
    the two facts it most needs to state about a networked vendor binary — the
    address it dials out to, and the port its health surface would collide with.
    The check therefore matches only the file kinds this manifest actually cites.
    """
    good_doc["dependencies"][0]["prerequisite_notes"] = [
        "Outbound only to api.openai.com:443; the health default 127.0.0.1:8080 collides with the proxy port.",
    ]
    load_manifest(manifest_factory(good_doc))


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


def test_check_11_accepts_a_well_formed_watchlist(watch_doc, manifest_factory):
    manifest = load_manifest(manifest_factory(watch_doc))
    assert len(manifest.watchlist) == 1
    assert manifest.watchlist[0]["id"] == "some-watch"


def test_check_11_watchlist_is_optional(good_doc, manifest_factory):
    """A manifest with no watch conditions is a valid manifest."""
    manifest = load_manifest(manifest_factory(good_doc))
    assert manifest.watchlist == ()


@pytest.mark.parametrize(
    "verdict_key", ["status", "verdict", "met", "satisfied", "triggered", "action", "priority"]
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


def test_check_11_rejects_an_undeclared_kind(watch_doc, manifest_factory):
    watch_doc["watchlist"][0]["kind"] = "vibes-based"
    _expect(manifest_factory(watch_doc), "11-watchlist")


def test_check_11_rejects_a_subject_that_resolves_to_no_row(watch_doc, manifest_factory):
    watch_doc["watchlist"][0]["subject"] = "no-such-row"
    _expect(manifest_factory(watch_doc), "11-watchlist")


def test_check_11_accepts_a_subject_that_names_a_row(watch_doc, manifest_factory):
    watch_doc["watchlist"][0]["subject"] = "mgr"
    assert load_manifest(manifest_factory(watch_doc)).watchlist[0]["subject"] == "mgr"


def test_check_11_rejects_duplicate_watch_ids(watch_doc, manifest_factory):
    watch_doc["watchlist"].append(_watch())
    _expect(manifest_factory(watch_doc), "11-watchlist")


@pytest.mark.parametrize("field", ["id", "subject", "kind", "condition", "rationale", "recorded"])
def test_check_11_requires_every_field(watch_doc, manifest_factory, field):
    del watch_doc["watchlist"][0][field]
    _expect(manifest_factory(watch_doc), "11-watchlist")


def test_check_11_rejects_an_empty_condition(watch_doc, manifest_factory):
    watch_doc["watchlist"][0]["condition"] = "   "
    _expect(manifest_factory(watch_doc), "11-watchlist")


def test_check_11_rejects_a_non_iso_recorded_date(watch_doc, manifest_factory):
    watch_doc["watchlist"][0]["recorded"] = "yesterday"
    _expect(manifest_factory(watch_doc), "11-watchlist")


def test_the_real_watchlist_carries_no_verdict(  # noqa: D103
):
    manifest = load_manifest(REAL_MANIFEST)
    assert manifest.watchlist, "the shipped manifest declares watch conditions"
    for entry in manifest.watchlist:
        assert not (set(entry) & {"status", "verdict", "met", "satisfied", "triggered", "action"})


def test_all_eleven_checks_have_a_test():
    """Guards the guard: a twelfth check must arrive with its own fixture."""
    assert len(CHECKS) == 11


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
    # 11 since BL-133 AP-4.7 WO-2 retired the `powershell-5-1` row with the
    # dual-edition matrix it governed. A floor, not an equality: it catches a
    # manifest that silently lost rows, and an addition never trips it.
    assert len(manifest.rows) >= 11
    assert manifest.comparison_caps("os-build") == frozenset({"equal", "incomparable"})
    assert manifest.comparison_caps("semver") == frozenset({"equal", "behind", "ahead", "incomparable"})


def test_scheme_none_is_declared_and_delegates():
    manifest = load_manifest(REAL_MANIFEST)
    assert manifest.comparison_caps("none") == frozenset({"manager-delegated"})
    assert "delegated" not in {e["value"] for e in manifest.meta["version_schemes"]}


def test_every_uv_world_carries_scheme_none_and_a_manager():
    """The two halves of the ruling: no own scheme, resolution via manager_ref."""
    manifest = load_manifest(REAL_MANIFEST)
    worlds = [r for r in manifest.rows if r["class"] == "uv-world"]
    # BL-147 AP-1b: 2 -> 3, the Assessment Center's own world.
    assert len(worlds) == 3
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


# === BL-149 AP-3: a duplicate key is check 1, not a twelfth check ===

def test_check_1_rejects_a_duplicate_key(tmp_path):
    """Owner semantics unchanged: the existing handler reports `1-yaml-parse`.

    A duplicate is a parse failure, so it reuses check 1 rather than adding a
    check. `CHECKS` stays at eleven and no call site changed.

    Raw text on purpose: `manifest_factory` round-trips through `yaml.safe_dump`,
    which cannot emit a duplicate key.
    """
    bad = tmp_path / "dependency_manifest.yaml"
    bad.write_text(
        "meta:\n"
        "  version_schemes: {}\n"
        "  version_schemes: {}\n"
        "dependencies:\n"
        "  - id: x\n",
        encoding="utf-8",
    )

    error = _expect(bad, "1-yaml-parse")
    assert "duplicate key 'version_schemes'" in str(error)


def test_duplicate_inside_one_dependency_row_is_rejected(tmp_path):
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


def test_check_count_is_unchanged():
    """Strictness reused check 1; it did not introduce a twelfth."""
    assert len(CHECKS) == 11
    assert CHECKS[0] == "1-yaml-parse"


def test_the_real_manifest_still_loads():
    """The shipped manifest carries no duplicate key and is unaffected."""
    assert load_manifest(REAL_MANIFEST).rows


# --------------------------------------------------------------------------
# BL-168 AP-3 — the tunnel drop under the tools root
# --------------------------------------------------------------------------


def _tunnel_row():
    return next(r for r in load_manifest(REAL_MANIFEST).rows if r["id"] == "tunnel-client")


def test_both_machine_local_tokens_are_declared():
    tokens = load_manifest(REAL_MANIFEST).location_tokens()
    assert "%GEPETTO_TOOLS_ROOT%" in tokens
    assert "%GEPETTO_INSTANCE_ROOT%" in tokens


def test_the_tunnel_row_resolves_through_the_tools_root_and_nowhere_in_a_repository():
    row = _tunnel_row()
    assert row["install_location"] == "%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient"
    assert row["version_check"]["bin"].startswith("%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient/")
    text = REAL_MANIFEST.read_text(encoding="utf-8")
    assert "EC/Tools/OpenAITunnelclient" not in text, "a citation of the former in-repository drop survived"


def test_the_stale_gitignore_anchor_is_gone_and_nothing_artificial_replaced_it():
    row = _tunnel_row()
    assert row["declared_constraints"] == []
    # BL-180 WO-T2 (D7): the digests name the staged 0.0.19 target; the local
    # witness stays the running 0.0.14 executable until the PL cutover, so
    # target and running identity are never conflated into a green reading.
    assert row["expected_sha"]["value"] == "1d0ecc3a54f2a51e27a635ac155f40fbb95df58c52cdeddf6c75532cc0bbeb25"
    assert row["expected_sha"]["artifact_name"] == "tunnel-client-v0.0.19-windows-amd64.zip"
    assert [(d["value"], d["covers_installed_executable"]) for d in row["vendor_attested_digests"]] == [
        ("7e93a39a567c87154a0aef2091b81100d78f9093c4603412cc2b55bed3dfe5ea", False)
    ]
    assert [(d["value"], d["covers_installed_executable"]) for d in row["local_witness_digests"]] == [
        ("fcc85a69ec0ad82518e4f8964f60c45e31787957782a0fc9c1b0c44e82d61b9b", True)
    ]


def test_verify_anchors_judges_the_tunnel_provenance_external_not_failed():
    """The vendor's sums file is outside every repository: `unanchored`, never `failed`."""
    verdicts = [v for v in verify_all(load_manifest(REAL_MANIFEST).rows, REPO_ROOT) if v["row"] == "tunnel-client"]
    assert len(verdicts) == 1
    (verdict,) = verdicts
    assert verdict["status"] == ANCHOR_UNANCHORED
    assert verdict["source"].startswith("github:openai/tunnel-client")
    assert "outside this repository" in verdict["detail"]


def test_no_tunnel_citation_points_into_a_repository_any_more():
    """The drop left every repository; no verdict on its row may name a repository file."""
    verdicts = [v for v in verify_all(load_manifest(REAL_MANIFEST).rows, REPO_ROOT) if v["row"] == "tunnel-client"]
    assert verdicts
    assert all(not (REPO_ROOT / v["source"]).is_file() for v in verdicts)
