"""The upstream axis for direct declarations.

Every test here runs offline. The PyPI adapter is exercised against captured
payload shapes rather than the live index, because a suite that needs pypi.org to
pass is a suite that fails on a train — and because the interesting cases
(yanked-latest, prerelease-latest, an index with no ``versions`` key) are states
the live index will not hold on demand.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import adapters as ad
from os_organism.Epoptis.dependency_reporting import declarations as dec
from os_organism.Epoptis.dependency_reporting.cache import ResponseCache
from os_organism.Epoptis.dependency_reporting.observe import compare_upstream
from os_organism.Epoptis.dependency_reporting.render import render_markdown
from os_organism.Epoptis.dependency_reporting.report import generate_report

from . import host_observation_cache

REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"
REPO_ROOT = Path(__file__).resolve().parents[4]

PEP440_CAPS = frozenset({"equal", "behind", "ahead", "incomparable"})


# --------------------------------------------------------------------------
# MUST 1 / MUST 2 — the one authorised enum value, and where it may not go
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _observe_host_once(monkeypatch):
    """Take the repository scan and the host probes once per process (D23).

    The tests in this module assert on how an observation is processed, so
    replaying the first real one costs them nothing and saves ~9 s each. See
    `host_observation_cache` for why this is a cache and not a fake.
    """
    host_observation_cache.install(monkeypatch)


# --------------------------------------------------------------------------
# PEP 440 comparison
# --------------------------------------------------------------------------


@pytest.mark.tier_b
@pytest.mark.parametrize(
    ("installed", "latest", "verdict"),
    [
        ("26.3", "26.2", "ahead"),
        ("1.0", "1.0.0", "equal"),
        ("0.4.6", "0.4.6.post0", "behind"),
        ("2.13.4rc1", "2.13.4", "behind"),
    ],
)
def test_pep440_orders_versions_the_way_pypi_does(installed, latest, verdict):
    assert compare_upstream(installed, latest, "pep440", PEP440_CAPS)[0] == verdict


# --------------------------------------------------------------------------
# enumeration
# --------------------------------------------------------------------------


def _world(tmp_path: Path, body: str) -> Path:
    (tmp_path / "pyproject.toml").write_text(body, encoding="utf-8")
    return tmp_path


@pytest.mark.tier_b
def test_enumeration_covers_project_dependencies_and_every_group(tmp_path):
    world = _world(
        tmp_path,
        """
[project]
name = "x"
dependencies = ["fastapi>=0.104,<1.0", "uvicorn[standard]>=0.24"]

[dependency-groups]
dev = ["pytest>=9.0"]
assessment = ["openai>=2.45.0"]
""",
    )
    found = dec.enumerate_declarations(world)
    assert [d.name for d in found] == ["fastapi", "uvicorn", "pytest", "openai"]
    assert [d.group for d in found] == [None, None, "dev", "assessment"]
    assert found[1].extras == ["standard"]
    assert found[0].specifier == "<1.0,>=0.104"


# --------------------------------------------------------------------------
# MUST 6 — the default-index precondition
# --------------------------------------------------------------------------


class _NeverAsked(ad.AdapterSet):
    """Records every package it was asked about, and answers nothing."""

    asked: list[str]

    def lookup_package(self, package, installed=None):  # noqa: D102
        self.asked.append(package)
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="stub")


def _recorder(tmp_path) -> _NeverAsked:
    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    stub = _NeverAsked(
        winget=base.winget,
        github=base.github,
        npm=base.npm,
        uv_world=base.uv_world,
        os_layer=base.os_layer,
        pypi=base.pypi,
    )
    stub.asked = []
    return stub


# --------------------------------------------------------------------------
# the PyPI adapter, against captured payload shapes
# --------------------------------------------------------------------------


def _payload(versions, files=(), status="active"):
    return {
        "name": "sample",
        "versions": list(versions),
        "files": [{"filename": f, "yanked": y, "upload-time": t} for f, y, t in files],
        "project-status": {"status": status},
        "meta": {"api-version": "1.4"},
    }


# --------------------------------------------------------------------------
# BL-168 AP-3 WO-3-C (D-1) — the declarations axis follows the evidenced origin
#
# WO-3-B observed the live release reporting its 12 `dev` declarations as
# "declared but not installed". A release is synced `--no-dev`; its `dev`
# group is absent by contract. Every layout below is a scratch directory, and
# the same pyproject is judged under each origin.
# --------------------------------------------------------------------------

_ORIGIN_PYPROJECT = """
[project]
name = "proj"
version = "0.1.0"
dependencies = ["fastapi>=0.1"]

[dependency-groups]
dev = ["pytest>=9"]
"""
_ORIGIN_LOCK = "version = 1\n# scratch lock\n"


def _origin_world(root: Path, *, git: bool = False, release: bool = False,
                  installed: tuple[str, ...] = ("fastapi",)) -> Path:
    import hashlib

    root.mkdir(parents=True)
    (root / "pyproject.toml").write_text(_ORIGIN_PYPROJECT, encoding="utf-8")
    (root / "uv.lock").write_bytes(_ORIGIN_LOCK.encode("utf-8"))
    if git:
        (root / ".git").mkdir()
    if release:
        manifest = {
            "schema_version": 1, "tag": "v9.9.9", "commit": "a" * 40,
            "source_digest": "sha256:" + "1" * 64, "tree_digest": "sha256:" + "2" * 64,
            "lock_digest": "sha256:" + hashlib.sha256(_ORIGIN_LOCK.encode("utf-8")).hexdigest(),
            "python": "3.14.0", "uv_version": "0.12.2", "materializer_version": "b" * 40,
            "caddy": {"version": "2.11.4", "sha256": "c" * 64}, "venv_digest": "sha256:" + "3" * 64,
            "rehearsal": False, "materialized_at": "2026-10-16T00:00:00Z",
        }
        (root / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    site = root / ".venv" / "Lib" / "site-packages"
    site.mkdir(parents=True)
    for name in installed:
        dist = site / f"{name}-1.0.0.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(f"Name: {name}\nVersion: 1.0.0\n\n", encoding="utf-8")
    return root


def _observe_with_origin(world: Path, tmp_path: Path):
    from os_organism.Epoptis.dependency_reporting import worlds as w

    origin = w.classify_origin(world, world)
    stub = _recorder(tmp_path)
    observed = dec.observe_declarations(
        world, stub, PEP440_CAPS, compare_upstream, "pyproject.toml", origin=origin
    )
    return origin, stub, {o.name: o for o in observed}


def _origin_manifest(good_doc: dict) -> dict:
    row = good_doc["dependencies"][0]
    row.update({
        "id": "fixture-world", "class": "uv-world", "world_id": "fixture", "acquisition_kind": "uv",
        "install_location": "%OS_ORGANISM_OS_ROOT%", "declared_constraints": [],
        "version_check": {"strategy": "file_read", "path": "%OS_ORGANISM_OS_ROOT%/pyproject.toml",
                          "regex": r'version = "(\d+\.\d+\.\d+)"'},
        "latest_source": None, "version_scheme": "none",
    })
    good_doc["dependencies"] = [row]
    return good_doc


@pytest.mark.tier_b
@pytest.mark.parametrize(("layout", "dev_reported"), [({"release": True}, False), ({"git": True}, True)])
def test_a_release_run_reports_no_dev_declaration_as_a_discovery_error(
    tmp_path, good_doc, manifest_factory, layout, dev_reported
):
    """End to end, the WO-3-B shape: the release's dev group leaves the error list; a lane's stays."""
    from os_organism.Epoptis.dependency_reporting.worlds import NullWorldObserver

    world = _origin_world(tmp_path / "root", **layout)
    report = generate_report(
        manifest_path=manifest_factory(_origin_manifest(good_doc)),
        repo_root=world,
        adapters=_recorder(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    errors = report["coverage"]["discovery_errors"]
    assert any("→ fastapi:" in e for e in errors), "non-vacuity: the stub index leaves runtime declarations unanswered"
    assert any("→ pytest:" in e for e in errors) is dev_reported, errors
    md = render_markdown(report)
    assert ("Not installed by this environment's origin" in md) is (not dev_reported)


# --- rule tables ------------------------------------------------------------


def _rule_a_dev_checkout_still_expects_and_reports_its_dev_group(tmp_path):
    origin, stub, by_name = _observe_with_origin(_origin_world(tmp_path / "lane", git=True), tmp_path)
    assert origin.kind == "dev-checkout"
    pytest_ = by_name["pytest"]
    assert pytest_.expected_installed is True
    assert stub.asked == ["fastapi", "pytest"]
    assert pytest_.environment_origin == "dev-checkout"


def _rule_a_release_does_not_expect_its_dev_group_installed(tmp_path):
    origin, stub, by_name = _observe_with_origin(_origin_world(tmp_path / "rel", release=True), tmp_path)
    assert origin.kind == "materialized-release"
    pytest_ = by_name["pytest"]
    assert pytest_.expected_installed is False
    assert pytest_.upstream_error is None, "an excluded group is not missing"
    assert "not expected installed" in pytest_.upstream_note
    assert pytest_.environment_origin == "materialized-release"
    assert stub.asked == ["fastapi"], "an excluded declaration is not asked upstream"
    assert by_name["fastapi"].expected_installed is True


def _rule_the_installed_population_never_decides_the_expectation(tmp_path):
    """A release that happens to carry pytest still does not EXPECT it."""
    world = _origin_world(tmp_path / "rel", release=True, installed=("fastapi", "pytest"))
    _origin, _stub, by_name = _observe_with_origin(world, tmp_path)
    assert by_name["pytest"].expected_installed is False
    assert by_name["pytest"].installed_version == "1.0.0", "what is installed is still recorded"


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_dev_checkout_still_expects_and_reports_its_dev_group,
    _rule_a_release_does_not_expect_its_dev_group_installed,
    _rule_the_installed_population_never_decides_the_expectation,
], ids=[
    'a_dev_checkout_still_expects_and_reports_its_dev_group',
    'a_release_does_not_expect_its_dev_group_installed',
    'the_installed_population_never_decides_the_expectation',
])
def test_origin_expectation_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_configured_alternative_index_disqualifies_the_whole_world(tmp_path):
    world = _world(
        tmp_path,
        """
[project]
name = "x"
dependencies = ["fastapi>=0.104"]

[[tool.uv.index]]
name = "internal"
url = "https://packages.example.invalid/simple"
""",
    )
    declaration = dec.enumerate_declarations(world)[0]
    kind, note = dec.resolve_index(world, declaration)
    assert kind == dec.INDEX_CUSTOM
    assert "[tool.uv] index" in note


def _rule_a_direct_url_declaration_is_never_compared_against_pypi(tmp_path):
    world = _world(
        tmp_path,
        """
[project]
name = "x"
dependencies = ["mypkg @ https://example.invalid/mypkg-1.0.tar.gz"]
""",
    )
    declaration = dec.enumerate_declarations(world)[0]
    kind, note = dec.resolve_index(world, declaration)
    assert kind == dec.INDEX_DIRECT_URL
    assert "example.invalid" in note


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_configured_alternative_index_disqualifies_the_whole_world,
    _rule_a_direct_url_declaration_is_never_compared_against_pypi,
], ids=[
    'a_configured_alternative_index_disqualifies_the_whole_world',
    'a_direct_url_declaration_is_never_compared_against_pypi',
])
def test_declaration_source_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_partially_yanked_release_is_still_usable():
    """One withdrawn wheel does not withdraw the release."""
    payload = _payload(
        ["1.0"],
        files=[
            ("sample-1.0-py3-none-any.whl", "bad wheel", "2020-01-01T00:00:00Z"),
            ("sample-1.0.tar.gz", False, "2020-01-01T00:00:01Z"),
        ],
    )
    assert ad.slim_simple_payload(payload)["yanked"] == []


def _rule_a_project_with_only_prereleases_degrades_instead_of_promoting_one(tmp_path):
    adapter = ad.PyPIAdapter(ResponseCache(tmp_path / "cache"))
    result = adapter._from_payload(ad.slim_simple_payload(_payload(["1.0rc1"])), cache_age=None)
    assert result.latest_version is None
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert "no usable stable release" in result.error or "none is a usable stable release" in result.error
    assert result.prereleases_seen == ["1.0rc1"]


def _rule_choose_latest_skips_a_fully_yanked_newest_release():
    payload = _payload(
        ["1.0", "2.0"],
        files=[
            ("sample-1.0-py3-none-any.whl", False, "2020-01-01T00:00:00Z"),
            ("sample-2.0-py3-none-any.whl", "retracted", "2021-01-01T00:00:00Z"),
        ],
    )
    latest, _uploaded, _ahead, _considered = ad.choose_latest(ad.slim_simple_payload(payload))
    assert latest == "1.0"


def _rule_choose_latest_skips_prereleases_and_records_only_the_ones_ahead():
    slim = ad.slim_simple_payload(_payload(["25.0rc1", "26.2", "26.3rc1", "26.3rc2"]))
    latest, _uploaded, ahead, considered = ad.choose_latest(slim)
    assert latest == "26.2"
    assert ahead == ["26.3rc1", "26.3rc2"]
    assert "25.0rc1" not in ahead
    assert considered == 4


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_partially_yanked_release_is_still_usable,
    _rule_a_project_with_only_prereleases_degrades_instead_of_promoting_one,
    _rule_choose_latest_skips_a_fully_yanked_newest_release,
    _rule_choose_latest_skips_prereleases_and_records_only_the_ones_ahead,
], ids=[
    'a_partially_yanked_release_is_still_usable',
    'a_project_with_only_prereleases_degrades_instead_of_promoting_one',
    'choose_latest_skips_a_fully_yanked_newest_release',
    'choose_latest_skips_prereleases_and_records_only_the_ones_ahead',
])
def test_release_choice_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_raising_adapter_is_degraded_by_the_set_not_propagated(tmp_path):
    class _Explodes:
        def lookup(self, package, installed=None):  # noqa: ARG002
            raise RuntimeError("boom")

    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    base.pypi = _Explodes()
    result = base.lookup_package("sample")
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert "RuntimeError" in result.error


def _rule_a_response_without_the_pep_700_versions_key_is_a_parse_failure(tmp_path, monkeypatch):
    adapter = ad.PyPIAdapter(ResponseCache(tmp_path / "cache"))

    class _Resp:
        def read(self):
            return b'{"name": "sample", "files": []}'

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(ad.urllib.request, "urlopen", lambda *a, **k: _Resp())
    result = adapter.lookup("sample")
    assert result.status == ad.STATUS_PARSE_FAILED
    assert "PEP 700" in result.error


def _rule_an_unreachable_index_degrades_to_unknown_rather_than_failing(tmp_path, monkeypatch):
    adapter = ad.PyPIAdapter(ResponseCache(tmp_path / "cache"))

    def boom(*_a, **_k):
        raise ad.urllib.error.URLError("name resolution failed")

    monkeypatch.setattr(ad.urllib.request, "urlopen", boom)
    result = adapter.lookup("sample")
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert result.latest_version is None
    assert "URLError" in result.error


def _rule_an_unparseable_version_is_incomparable_not_behind():
    assert compare_upstream("not-a-version", "1.0.0", "pep440", PEP440_CAPS)[0] == "incomparable"


def _rule_a_manifest_without_pep440_is_rejected_before_anything_is_observed(
    good_doc, manifest_factory, tmp_path
):
    """Caught by the drift fixtures, and worth keeping caught.

    The caps used to be resolved lazily, inside whichever world happened to be
    observed first, so a manifest missing the scheme raised a ManifestError from
    the middle of a run and named a row rather than the manifest. It is resolved
    once now, before the first observation.
    """
    from os_organism.Epoptis.dependency_reporting.manifest import ManifestError

    good_doc["meta"]["version_schemes"] = [
        entry for entry in good_doc["meta"]["version_schemes"] if entry["value"] != "pep440"
    ]
    with pytest.raises(ManifestError, match="no declared caps for scheme 'pep440'"):
        generate_report(
            manifest_path=manifest_factory(good_doc), repo_root=tmp_path, cache_dir=tmp_path / "cache"
        )


def _rule_pep440_never_carries_a_distance():
    """major/minor/patch is a semver promise; PEP 440 makes no such promise."""
    for installed, latest in (("1.0.0", "2.0.0"), ("1.0.0", "1.1.0"), ("1.0.0", "1.0.1")):
        assert compare_upstream(installed, latest, "pep440", PEP440_CAPS)[1] is None


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_raising_adapter_is_degraded_by_the_set_not_propagated,
    _rule_a_response_without_the_pep_700_versions_key_is_a_parse_failure,
    _rule_an_unreachable_index_degrades_to_unknown_rather_than_failing,
    _rule_an_unparseable_version_is_incomparable_not_behind,
    _rule_a_manifest_without_pep440_is_rejected_before_anything_is_observed,
    _rule_pep440_never_carries_a_distance,
], ids=[
    'a_raising_adapter_is_degraded_by_the_set_not_propagated',
    'a_response_without_the_pep_700_versions_key_is_a_parse_failure',
    'an_unreachable_index_degrades_to_unknown_rather_than_failing',
    'an_unparseable_version_is_incomparable_not_behind',
    'a_manifest_without_pep440_is_rejected_before_anything_is_observed',
    'pep440_never_carries_a_distance',
])
def test_declaration_degradation_rules(rule, run_rule):
    run_rule(rule)
