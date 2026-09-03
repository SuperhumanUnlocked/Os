# ---
# Header_Standard: "V1.4"
# Title: "Direct Declaration Upstream Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_declarations.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Enumeration of direct declarations, the default-index precondition, PEP 440 comparison, the PyPI slim/choose-latest logic against captured payloads, and the rule that a transitive package never receives an upstream verdict."
# DocID: "7d2fa9b41c6e40538ba2e07c95f13ba6"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""The upstream axis for direct declarations.

Every test here runs offline. The PyPI adapter is exercised against captured
payload shapes rather than the live index, because a suite that needs pypi.org to
pass is a suite that fails on a train — and because the interesting cases
(yanked-latest, prerelease-latest, an index with no ``versions`` key) are states
the live index will not hold on demand.
"""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import adapters as ad
from Gepetto.Epoptis.dependency_reporting import declarations as dec
from Gepetto.Epoptis.dependency_reporting import worlds
from Gepetto.Epoptis.dependency_reporting.cache import ResponseCache
from Gepetto.Epoptis.dependency_reporting.manifest import load_manifest
from Gepetto.Epoptis.dependency_reporting.observe import compare_upstream
from Gepetto.Epoptis.dependency_reporting.render import render_markdown
from Gepetto.Epoptis.dependency_reporting.report import generate_report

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


def test_pep440_is_registered_in_the_manifest_with_full_comparison():
    manifest = load_manifest(REAL_MANIFEST)
    assert manifest.comparison_caps("pep440") == PEP440_CAPS


def test_pep440_is_the_only_scheme_added():
    """The ruling authorised one value. Guard the rest of the vocabulary."""
    manifest = load_manifest(REAL_MANIFEST)
    declared = {entry["value"] for entry in manifest.meta["version_schemes"]}
    assert declared == {"semver", "calver", "opaque", "digest", "os-build", "none", "pep440"}


def test_no_manifest_row_uses_pep440_and_both_worlds_stay_none():
    """A world has no scalar version to order, and pep440 does not change that."""
    manifest = load_manifest(REAL_MANIFEST)
    assert not [r for r in manifest.rows if r["version_scheme"] == "pep440"]
    worlds = [r for r in manifest.rows if r["class"] == "uv-world"]
    assert len(worlds) == 2
    for row in worlds:
        assert row["version_scheme"] == "none"
        assert manifest.comparison_caps(row["version_scheme"]) == frozenset({"manager-delegated"})


def test_a_manifest_without_pep440_is_rejected_before_anything_is_observed(
    good_doc, manifest_factory, tmp_path
):
    """Caught by the drift fixtures, and worth keeping caught.

    The caps used to be resolved lazily, inside whichever world happened to be
    observed first, so a manifest missing the scheme raised a ManifestError from
    the middle of a run and named a row rather than the manifest. It is resolved
    once now, before the first observation.
    """
    from Gepetto.Epoptis.dependency_reporting.manifest import ManifestError

    good_doc["meta"]["version_schemes"] = [
        entry for entry in good_doc["meta"]["version_schemes"] if entry["value"] != "pep440"
    ]
    with pytest.raises(ManifestError, match="no declared caps for scheme 'pep440'"):
        generate_report(
            manifest_path=manifest_factory(good_doc), repo_root=tmp_path, cache_dir=tmp_path / "cache"
        )


def test_uv_row_records_the_experimental_projection_interface():
    """MUST 7 — the risk is recorded on the row that tracks uv's version."""
    manifest = load_manifest(REAL_MANIFEST)
    uv_row = manifest.by_id["uv"]
    notes = " ".join(uv_row["prerequisite_notes"])
    assert "json-output" in notes
    assert "experimental" in notes


# --------------------------------------------------------------------------
# PEP 440 comparison
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("installed", "latest", "verdict"),
    [
        ("26.2", "26.3", "behind"),
        ("26.3", "26.2", "ahead"),
        ("2.13.4", "2.13.4", "equal"),
        ("1.0", "1.0.0", "equal"),
        ("0.4.6", "0.4.6.post0", "behind"),
        ("2.13.4rc1", "2.13.4", "behind"),
        ("9.1.1", "9.1.1", "equal"),
    ],
)
def test_pep440_orders_versions_the_way_pypi_does(installed, latest, verdict):
    assert compare_upstream(installed, latest, "pep440", PEP440_CAPS)[0] == verdict


def test_pep440_two_part_versions_are_comparable_where_semver_would_refuse():
    """`16.1` is a real PyPI version and is not a semver core.

    Under the semver reader this pair came out `incomparable`, which would have
    silently hidden a real ageing. The scheme exists because the parsers differ.
    """
    assert compare_upstream("16.1", "16.2", "pep440", PEP440_CAPS)[0] == "behind"
    assert compare_upstream("16.1", "16.2", "semver", PEP440_CAPS)[0] == "incomparable"


def test_pep440_never_carries_a_distance():
    """major/minor/patch is a semver promise; PEP 440 makes no such promise."""
    for installed, latest in (("1.0.0", "2.0.0"), ("1.0.0", "1.1.0"), ("1.0.0", "1.0.1")):
        assert compare_upstream(installed, latest, "pep440", PEP440_CAPS)[1] is None


def test_an_unparseable_version_is_incomparable_not_behind():
    assert compare_upstream("not-a-version", "1.0.0", "pep440", PEP440_CAPS)[0] == "incomparable"


# --------------------------------------------------------------------------
# enumeration
# --------------------------------------------------------------------------


def _world(tmp_path: Path, body: str) -> Path:
    (tmp_path / "pyproject.toml").write_text(body, encoding="utf-8")
    return tmp_path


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


def test_the_real_worlds_declare_the_counts_the_work_order_states(tmp_path):
    """15 and 7. A drift in either is a change nobody announced.

    The root split moved once, and it was announced: BL-138 AP-7a promoted
    `psutil` from `[dependency-groups] dev` to `[project] dependencies` so the
    EC bootstrap liveness probe could import it at runtime. The total did not
    change -- the declaration moved between sections.
    """
    root = dec.enumerate_declarations(REPO_ROOT)
    device = dec.enumerate_declarations(REPO_ROOT / "Gepetto" / "EC" / "device_agents")
    assert len(root) == 15
    assert len(device) == 7
    assert len([d for d in root if d.group is None]) == 8
    assert len([d for d in root if d.group == "dev"]) == 4
    assert len([d for d in root if d.group == "assessment"]) == 3


def test_a_group_include_table_is_not_mistaken_for_a_declaration(tmp_path):
    world = _world(
        tmp_path,
        """
[project]
name = "x"
dependencies = []

[dependency-groups]
dev = ["pytest>=9.0", {include-group = "extra"}]
extra = ["psutil>=6"]
""",
    )
    assert sorted(d.name for d in dec.enumerate_declarations(world)) == ["psutil", "pytest"]


def test_a_world_without_a_pyproject_yields_nothing_rather_than_raising(tmp_path):
    assert dec.enumerate_declarations(tmp_path) == []


# --------------------------------------------------------------------------
# MUST 6 — the default-index precondition
# --------------------------------------------------------------------------


def test_both_real_worlds_resolve_to_the_default_index():
    for world in (REPO_ROOT, REPO_ROOT / "Gepetto" / "EC" / "device_agents"):
        for declaration in dec.enumerate_declarations(world):
            kind, note = dec.resolve_index(world, declaration)
            assert kind == dec.INDEX_DEFAULT, (declaration.name, note)


def test_a_direct_url_declaration_is_never_compared_against_pypi(tmp_path):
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


def test_a_tool_uv_source_redirect_is_never_compared_against_pypi(tmp_path):
    world = _world(
        tmp_path,
        """
[project]
name = "x"
dependencies = ["My_Pkg>=1.0"]

[tool.uv.sources]
my-pkg = { git = "https://example.invalid/my-pkg" }
""",
    )
    declaration = dec.enumerate_declarations(world)[0]
    kind, note = dec.resolve_index(world, declaration)
    assert kind == dec.INDEX_UV_SOURCE
    assert "my-pkg" in note


def test_a_configured_alternative_index_disqualifies_the_whole_world(tmp_path):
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


def test_a_non_default_index_declaration_is_not_even_asked(tmp_path):
    """`unknown` here must mean "not asked", not "asked and got nothing"."""
    root = tmp_path / "w"
    root.mkdir()
    world = _world(
        root,
        """
[project]
name = "x"
dependencies = ["fastapi>=0.104", "mypkg @ https://example.invalid/mypkg-1.0.tar.gz"]
""",
    )
    stub = _recorder(tmp_path)
    observed = dec.observe_declarations(world, stub, PEP440_CAPS, compare_upstream, "pyproject.toml")

    assert stub.asked == ["fastapi"], "the direct-URL declaration must never reach the index adapter"
    by_name = {o.name: o for o in observed}
    assert by_name["mypkg"].comparison_upstream == "unknown"
    assert by_name["mypkg"].observation_status != "ok"
    assert by_name["mypkg"].index_resolution == dec.INDEX_DIRECT_URL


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


def test_slim_attributes_yanks_to_versions_by_filename():
    payload = _payload(
        ["1.0", "1.1"],
        files=[
            ("sample-1.0-py3-none-any.whl", "bad build", "2020-01-01T00:00:00Z"),
            ("sample-1.0.tar.gz", "bad build", "2020-01-01T00:00:01Z"),
            ("sample-1.1-py3-none-any.whl", False, "2021-01-01T00:00:00Z"),
        ],
    )
    slim = ad.slim_simple_payload(payload)
    assert slim["yanked"] == ["1.0"]
    assert slim["upload_times"]["1.1"] == "2021-01-01T00:00:00Z"
    assert slim["project_status"] == "active"


def test_a_partially_yanked_release_is_still_usable():
    """One withdrawn wheel does not withdraw the release."""
    payload = _payload(
        ["1.0"],
        files=[
            ("sample-1.0-py3-none-any.whl", "bad wheel", "2020-01-01T00:00:00Z"),
            ("sample-1.0.tar.gz", False, "2020-01-01T00:00:01Z"),
        ],
    )
    assert ad.slim_simple_payload(payload)["yanked"] == []


def test_an_unparseable_legacy_artefact_never_contributes_a_yank():
    """psutil ships 450 of these. Not knowing must not become "withdrawn"."""
    payload = _payload(["1.0"], files=[("sample-1.0.win32-py2.7.exe", "yanked!", "2010-01-01T00:00:00Z")])
    assert ad.slim_simple_payload(payload)["yanked"] == []


def test_choose_latest_skips_prereleases_and_records_only_the_ones_ahead():
    slim = ad.slim_simple_payload(_payload(["25.0rc1", "26.2", "26.3rc1", "26.3rc2"]))
    latest, _uploaded, ahead, considered = ad.choose_latest(slim)
    assert latest == "26.2"
    assert ahead == ["26.3rc1", "26.3rc2"]
    assert "25.0rc1" not in ahead
    assert considered == 4


def test_choose_latest_skips_a_fully_yanked_newest_release():
    payload = _payload(
        ["1.0", "2.0"],
        files=[
            ("sample-1.0-py3-none-any.whl", False, "2020-01-01T00:00:00Z"),
            ("sample-2.0-py3-none-any.whl", "retracted", "2021-01-01T00:00:00Z"),
        ],
    )
    latest, _uploaded, _ahead, _considered = ad.choose_latest(ad.slim_simple_payload(payload))
    assert latest == "1.0"


def test_choose_latest_orders_by_pep_440_not_by_string():
    slim = ad.slim_simple_payload(_payload(["1.9", "1.10", "1.2"]))
    assert ad.choose_latest(slim)[0] == "1.10"


def test_a_project_with_only_prereleases_degrades_instead_of_promoting_one(tmp_path):
    adapter = ad.PyPIAdapter(ResponseCache(tmp_path / "cache"))
    result = adapter._from_payload(ad.slim_simple_payload(_payload(["1.0rc1"])), cache_age=None)
    assert result.latest_version is None
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert "no usable stable release" in result.error or "none is a usable stable release" in result.error
    assert result.prereleases_seen == ["1.0rc1"]


def test_a_non_active_project_status_reaches_the_note(tmp_path):
    adapter = ad.PyPIAdapter(ResponseCache(tmp_path / "cache"))
    result = adapter._from_payload(ad.slim_simple_payload(_payload(["1.0"], status="archived")), cache_age=None)
    assert "archived" in result.source_note


def test_the_adapter_uses_the_cache_and_never_touches_the_network_twice(tmp_path, monkeypatch):
    cache = ResponseCache(tmp_path / "cache")
    adapter = ad.PyPIAdapter(cache)
    calls = {"n": 0}

    def fake_urlopen(request, timeout=None):  # noqa: ARG001
        calls["n"] += 1
        raise AssertionError("must not be reached on a cache hit")

    cache.put("pypi:simple:sample:v2", ad.slim_simple_payload(_payload(["1.0", "1.1"])))
    monkeypatch.setattr(ad.urllib.request, "urlopen", fake_urlopen)
    result = adapter.lookup("Sample")
    assert calls["n"] == 0
    assert result.latest_version == "1.1"
    assert result.cache_age_seconds is not None


def test_a_response_without_the_pep_700_versions_key_is_a_parse_failure(tmp_path, monkeypatch):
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


def test_an_unreachable_index_degrades_to_unknown_rather_than_failing(tmp_path, monkeypatch):
    adapter = ad.PyPIAdapter(ResponseCache(tmp_path / "cache"))

    def boom(*_a, **_k):
        raise ad.urllib.error.URLError("name resolution failed")

    monkeypatch.setattr(ad.urllib.request, "urlopen", boom)
    result = adapter.lookup("sample")
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert result.latest_version is None
    assert "URLError" in result.error


def test_a_raising_adapter_is_degraded_by_the_set_not_propagated(tmp_path):
    class _Explodes:
        def lookup(self, package, installed=None):  # noqa: ARG002
            raise RuntimeError("boom")

    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    base.pypi = _Explodes()
    result = base.lookup_package("sample")
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert "RuntimeError" in result.error


# --------------------------------------------------------------------------
# MUST 4 — transitive packages receive no upstream observation at all
# --------------------------------------------------------------------------


class _AnswersEverything(ad.AdapterSet):
    """Would happily answer for any package, so the boundary has to hold."""

    asked: list[str]

    def lookup(self, row, installed, roots):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline")

    def lookup_package(self, package, installed=None):  # noqa: D102
        self.asked.append(package)
        return ad.UpstreamResult(latest_version="99.0.0", status=ad.STATUS_OK, release_channel="stable")


def _answering(tmp_path) -> _AnswersEverything:
    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    stub = _AnswersEverything(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )
    stub.asked = []
    return stub


def test_no_transitive_package_is_ever_asked_or_given_a_verdict(tmp_path):
    """The boundary, proven against the real worlds with a willing adapter.

    `anyio` and `starlette` are installed, locked and transitive. An adapter that
    answers for anything is used on purpose: if the enumeration leaked past the
    declared set, this adapter would happily manufacture a `behind` for a hundred
    packages and the test would catch it.
    """
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

    stub = _answering(tmp_path)
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=stub,
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )

    declared = {d.name for d in dec.enumerate_declarations(REPO_ROOT)} | {
        d.name for d in dec.enumerate_declarations(REPO_ROOT / "Gepetto" / "EC" / "device_agents")
    }
    assert set(stub.asked) <= declared
    for transitive in ("anyio", "starlette", "certifi", "botocore"):
        assert transitive not in stub.asked, transitive

    names_with_a_verdict = {
        d["name"]
        for o in report["observations"]
        for d in (o["direct_declarations"] or [])
    }
    assert names_with_a_verdict <= declared
    assert "anyio" not in json.dumps(
        [o["direct_declarations"] for o in report["observations"] if o["direct_declarations"]]
    )


def test_only_uv_world_rows_carry_a_declaration_list(tmp_path):
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_answering(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    for observation in report["observations"]:
        if observation["row_class"] == "uv-world":
            assert observation["direct_declarations"] is not None, observation["id"]
        else:
            assert observation["direct_declarations"] is None, observation["id"]


# --------------------------------------------------------------------------
# MUST 10 — the offline path stays green, and MUST 8 stays enforced
# --------------------------------------------------------------------------


def test_an_offline_run_reports_every_declaration_as_unknown_with_a_reason(tmp_path):
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

    class _Offline(ad.AdapterSet):
        def lookup(self, row, installed, roots):  # noqa: ARG002
            return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline")

        def lookup_package(self, package, installed=None):  # noqa: ARG002
            return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")

    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    offline = _Offline(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=offline,
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    assert report["run"]["status"] == "SUCCESS"

    declarations = [d for o in report["observations"] for d in (o["direct_declarations"] or [])]
    assert len(declarations) == 22
    for d in declarations:
        assert d["comparison_upstream"] == "unknown"
        assert d["observation_status"] != "ok", d["name"]
        assert d["upstream_error"], d["name"]

    counts = report["run"]["direct_declaration_counts"]
    assert counts["uv-world-root"]["unknown"] == 15
    assert counts["uv-world-device-agents"]["unknown"] == 7


def test_the_declaration_axis_carries_no_forbidden_decision_terms(tmp_path):
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_answering(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    blob = json.dumps(report) + render_markdown(report)
    for term in ("update_required", "recommended_version", "should_upgrade"):
        assert term not in blob


def test_the_markdown_prints_every_declaration_and_says_transitives_are_excluded(tmp_path):
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_answering(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    md = render_markdown(report)
    assert "## Direct declarations — upstream axis" in md
    assert "Transitive packages carry no upstream verdict at all" in md
    # The world table above it keeps its own lossy statement, unchanged.
    assert "This table is a lossy view." in md
    # BL-132 AP-6: the MCP boundary moved to standalone FastMCP. `fastmcp` is
    # the declared line; the MCP SDK is now pulled in beneath it and carries no
    # upstream verdict, so it must not be printed as a declaration.
    for name in ("fastapi", "pytest-xdist", "inspect-ai", "fastmcp"):
        assert f"`{name}`" in md
    assert "`uvicorn[standard]`" in md
    declarations_section = md.split("## Direct declarations — upstream axis", 1)[1]
    assert "`mcp`" not in declarations_section


# --------------------------------------------------------------------------
# S13 -- what is installed, read off the disk without asking the network
# --------------------------------------------------------------------------


def _dist_info(site_packages: Path, name: str, version: str, *, body: str = "") -> Path:
    """One `*.dist-info/METADATA` of the shape an installer writes."""
    directory = site_packages / f"{name}-{version}.dist-info"
    directory.mkdir(parents=True)
    header = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    (directory / "METADATA").write_text(
        header + ("\n" + body if body else ""), encoding="utf-8"
    )
    return directory


class TestInstalledMetadataIsRead:
    """The parser, against metadata this test wrote.

    `installed_distributions` is deliberately a filesystem read and not a uv or
    pip subprocess -- the one thing this observation must never do is reconcile
    the environment while measuring it. That makes the header parse the whole
    contract, and until now it was reachable only through `@pytest.mark.live`
    tests that no gate runs.
    """

    def test_a_dist_info_yields_its_canonical_name_and_version(self, tmp_path):
        _dist_info(tmp_path, "Some_Package", "1.2.3")
        assert worlds.installed_distributions(tmp_path) == {"some-package": "1.2.3"}

    def test_only_the_header_block_is_read(self, tmp_path):
        """A Description body can contain anything, including something that
        looks exactly like the header -- a README quoting an older release is
        enough. Reading past the blank line would report that release as
        installed."""
        _dist_info(
            tmp_path,
            "honest",
            "2.0.0",
            body="Name: impostor\nVersion: 0.0.1\n\nA README that quotes a header.",
        )
        assert worlds.installed_distributions(tmp_path) == {"honest": "2.0.0"}

    def test_the_first_value_of_a_repeated_field_wins(self, tmp_path):
        directory = tmp_path / "dup-1.0.0.dist-info"
        directory.mkdir()
        (directory / "METADATA").write_text(
            "Name: dup\nVersion: 1.0.0\nVersion: 9.9.9\n", encoding="utf-8"
        )
        assert worlds.installed_distributions(tmp_path) == {"dup": "1.0.0"}

    def test_a_dist_info_without_metadata_is_skipped_rather_than_fatal(self, tmp_path):
        (tmp_path / "broken-1.0.0.dist-info").mkdir()
        _dist_info(tmp_path, "intact", "1.0.0")
        # The broken neighbour must not take the readable one down with it.
        assert worlds.installed_distributions(tmp_path) == {"intact": "1.0.0"}

    def test_metadata_missing_either_field_is_not_reported(self, tmp_path):
        directory = tmp_path / "nameless-1.0.0.dist-info"
        directory.mkdir()
        (directory / "METADATA").write_text("Version: 1.0.0\n", encoding="utf-8")
        assert worlds.installed_distributions(tmp_path) == {}

    def test_site_packages_is_found_in_either_layout(self, tmp_path):
        windows = tmp_path / "win-venv" / "Lib" / "site-packages"
        windows.mkdir(parents=True)
        assert worlds.site_packages(tmp_path / "win-venv") == windows

        posix = tmp_path / "posix-venv" / "lib" / "python3.14" / "site-packages"
        posix.mkdir(parents=True)
        assert worlds.site_packages(tmp_path / "posix-venv") == posix

        (tmp_path / "empty-venv").mkdir()
        assert worlds.site_packages(tmp_path / "empty-venv") is None


class TestInstalledMetadataLive:
    """The same parser, against the environment this suite is running in.

    The class above would pass unchanged against a `.venv` that had been
    deleted. This one is the non-vacuity half: it reads the canonical world's
    real `site-packages` and cross-checks it against `importlib.metadata`, which
    answers the same question through an entirely different code path. A hand
    parser that drifted would disagree with the stdlib one, and nothing else in
    this package would notice.
    """

    @staticmethod
    def _canonical_world() -> Path:
        found = worlds.site_packages(REPO_ROOT / ".venv")
        if found is None:
            pytest.skip("the canonical world has no site-packages on this host")
        return found

    def test_the_canonical_world_reports_what_is_installed(self):
        installed = worlds.installed_distributions(self._canonical_world())
        assert installed, "the canonical world read as empty"
        # Both are certainly present: psutil is a runtime dependency since
        # BL-138 AP-7a, pytest is what is executing this line.
        assert "psutil" in installed
        assert "pytest" in installed

    def test_every_reading_agrees_with_the_stdlib_metadata_reader(self):
        installed = worlds.installed_distributions(self._canonical_world())
        compared = 0
        mismatches = []
        for name, version in sorted(installed.items()):
            try:
                stdlib = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                continue
            compared += 1
            if stdlib != version:
                mismatches.append((name, version, stdlib))
        assert not mismatches, f"disagrees with importlib.metadata: {mismatches}"
        assert compared > 20, (
            f"only {compared} distributions were cross-checked; the comparison is thin"
        )
