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

from Gepetto.Epoptis.dependency_reporting import adapters as ad
from Gepetto.Epoptis.dependency_reporting import declarations as dec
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


def test_no_manifest_row_uses_pep440_and_all_three_worlds_stay_none():
    """A world has no scalar version to order, and pep440 does not change that."""
    manifest = load_manifest(REAL_MANIFEST)
    assert not [r for r in manifest.rows if r["version_scheme"] == "pep440"]
    worlds = [r for r in manifest.rows if r["class"] == "uv-world"]
    # BL-147 AP-1b: 2 -> 3, the Assessment Center's own world.
    assert len(worlds) == 3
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
    """20, 7 and 18. A drift in any of them is a change nobody announced.

    The root split moved once, and it was announced: BL-138 AP-7a promoted
    `psutil` from `[dependency-groups] dev` to `[project] dependencies` so the
    EC bootstrap liveness probe could import it at runtime. The total did not
    change -- the declaration moved between sections.

    The root total moved once, and it was announced: BL-146 added
    `instruction-following-eval` to `assessment` with a `[tool.uv.sources]` Git
    address, because the package is not on PyPI and that address is the only one
    that resolves (PL ruling 2026-09-08).

    The root total moved again, and it is announced here: BL-120 adopted five
    development tools as direct `dev` declarations -- `basedpyright` and `ty`
    (AP-2, c9b66e95), `grimp` (AP-3, fd281a70), `deptry` (AP-4, e1405c61) and
    `complexipy` (AP-5, d0163478). The root total went 16 -> 21 and the `dev`
    group 4 -> 9; nothing left the manifest (PL ruling 2026-09-10). AP-6 WO-b
    will announce its own additions the same way.

    It did: AP-6 WO-b adopted the two test-execution aids qualified by WO-a --
    `pytest-cov` and `pytest-timeout`, both `==` pinned into `dev` (PL ruling
    2026-09-11). The root total went 21 -> 23 and the `dev` group 9 -> 11;
    nothing left the manifest.

    AP-7: `import-linter` enters `dev` as an `==` pin, install-only -- the tool is
    adopted now, its contract comes later and lives in `.importlinter`, never in
    `pyproject.toml` (PL ruling 2026-09-11). The root total went 23 -> 24 and the
    `dev` group 11 -> 12; nothing left the manifest. The same AP refreshed versions
    only (`basedpyright` 1.40.0 -> 1.40.1 among them), which moves no count.

    BL-161 AP-2: the DT2 provisioning superset adds `hypothesis`, `z3-solver` and
    `ifbench` to `assessment`, so the root total goes 24 -> 27 and that group 4 -> 7.
    `ifevalcode` moves no count -- it is an extra on the `inspect-evals` declaration
    that was already there. The device world is untouched by the wave (P2).

    BL-147 AP-1b split the world: the root `assessment` group left the root
    pyproject entirely and became the Assessment Center's own world at
    Gepetto/E3/assessment, so the root total goes 27 -> 20 and the group is gone.
    That world declares 18: the seven former `assessment` names, all eight root
    `[project].dependencies` with identical specifiers (the lock-parity tripwire
    compares them), and a three-name `dev` group. The device world is untouched.
    """
    root = dec.enumerate_declarations(REPO_ROOT)
    device = dec.enumerate_declarations(REPO_ROOT / "Gepetto" / "EC" / "device_agents")
    assessment = dec.enumerate_declarations(REPO_ROOT / "Gepetto" / "E3" / "assessment")
    assert len(root) == 20
    assert len(device) == 7
    assert len([d for d in root if d.group is None]) == 8
    assert len([d for d in root if d.group == "dev"]) == 12
    assert not [d for d in root if d.group == "assessment"]
    assert len(assessment) == 18
    assert len([d for d in assessment if d.group is None]) == 15
    assert len([d for d in assessment if d.group == "dev"]) == 3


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


# The one declaration in the real worlds that is deliberately NOT on the default
# index: `instruction-following-eval` is absent from PyPI, so BL-146 redirects it
# with a `[tool.uv.sources]` Git address (PL ruling 2026-09-08). Keyed by world,
# so device-agents keeps the unqualified guard.
# BL-161 AP-2 adds the second: `ifbench` is built and versioned upstream but has
# never been published to PyPI (404 under every normalization), and the repo
# carries no tags, so DT2's INSTALL disposition can only be met by a Git address
# pinned to a commit SHA. Announced here deliberately -- that is what this table
# is for.
# BL-147 AP-1b moved both sources, with the declarations they address, from the
# root pyproject into the Assessment world's, so the key moved with them and the
# root world now keeps the unqualified guard too.
_NON_DEFAULT_INDEX = {
    REPO_ROOT / "Gepetto" / "E3" / "assessment": {
        "instruction-following-eval": dec.INDEX_UV_SOURCE,
        "ifbench": dec.INDEX_UV_SOURCE,
    },
}


def test_every_real_world_resolves_to_the_default_index():
    for world in (
        REPO_ROOT,
        REPO_ROOT / "Gepetto" / "EC" / "device_agents",
        REPO_ROOT / "Gepetto" / "E3" / "assessment",
    ):
        expected_exceptions = _NON_DEFAULT_INDEX.get(world, {})
        matched: set[str] = set()
        for declaration in dec.enumerate_declarations(world):
            kind, note = dec.resolve_index(world, declaration)
            expected = expected_exceptions.get(declaration.name)
            if expected is None:
                assert kind == dec.INDEX_DEFAULT, (declaration.name, note)
                continue
            # Exactly the listed kind. A silent return to the default index is a
            # change to the address nobody announced, so it fails here too.
            matched.add(declaration.name)
            assert kind == expected, (declaration.name, kind, note)
        # An entry that no longer names a live declaration is stale permission.
        assert matched == set(expected_exceptions), (world, sorted(expected_exceptions))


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

    declared = (
        {d.name for d in dec.enumerate_declarations(REPO_ROOT)}
        | {d.name for d in dec.enumerate_declarations(REPO_ROOT / "Gepetto" / "EC" / "device_agents")}
        | {d.name for d in dec.enumerate_declarations(REPO_ROOT / "Gepetto" / "E3" / "assessment")}
    )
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
    # BL-161 AP-2: 31 -> 34 = root 27 + device 7 (DT2 superset, root only).
    # BL-147 AP-1b: 34 -> 45 = root 20 + device 7 + assessment 18. The seven
    # former root `assessment` names moved; the eight root runtime names and a
    # three-name `dev` group are declared again in the Assessment world.
    assert len(declarations) == 45
    for d in declarations:
        assert d["comparison_upstream"] == "unknown"
        assert d["observation_status"] != "ok", d["name"]
        assert d["upstream_error"], d["name"]

    counts = report["run"]["direct_declaration_counts"]
    assert counts["uv-world-root"]["unknown"] == 20
    assert counts["uv-world-device-agents"]["unknown"] == 7
    assert counts["uv-world-assessment"]["unknown"] == 18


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


def _declarations_section(md: str) -> str:
    """The declarations section alone -- heading to the next `## `, not to EOF.

    The bound is the point: four sections follow this one, and a transitive named
    in any of them is none of this guard's business.
    """
    return md.split("## Direct declarations — upstream axis", 1)[1].split("\n## ", 1)[0]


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
    # `mcp-types` arrived with the FastMCP 4 bump and is asserted by name for
    # the same reason: a NEW transitive package is exactly what slips into the
    # declarations section unannounced.
    for name in ("fastapi", "pytest-xdist", "inspect-ai", "fastmcp"):
        assert f"`{name}`" in md
    assert "`uvicorn[standard]`" in md
    assert "`mcp`" not in _declarations_section(md)
    assert "`mcp-types`" not in _declarations_section(md)


def test_the_transitive_guard_reads_the_table_and_not_the_prose_below_it(tmp_path):
    """A transitive named in a later section must not trip the guard above.

    The window used to run from the declarations heading to the end of the
    document, which put the dependency tree, the unmanaged rows, the watchlist
    and the coverage section inside it. Any of those may legitimately name a
    transitive -- the watchlist exists to talk about packages no declaration
    covers -- so the guard answered a question about the whole report while
    claiming to answer one about the table.
    """
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

    manifest = tmp_path / "dependency_manifest.yaml"
    source = REAL_MANIFEST.read_text(encoding="utf-8")
    marked = source.replace(
        "today datasets, huggingface-hub, ifbench and inspect-ai each still do",
        "today `datasets`, `huggingface-hub`, `ifbench` and `inspect-ai` each still do,"
        " and `mcp` and `mcp-types` no longer do",
    )
    assert marked != source, "the watchlist condition this case marks up has moved"
    manifest.write_text(marked, encoding="utf-8")

    md = render_markdown(
        generate_report(
            manifest_path=manifest,
            repo_root=REPO_ROOT,
            adapters=_answering(tmp_path),
            cache_dir=tmp_path / "cache",
            world_observer=NullWorldObserver(),
        )
    )

    # Rendered, and outside the window: both halves matter. Without the first the
    # case would pass on a report that simply never printed the names.
    assert "`mcp-types` no longer do" in md
    assert "`mcp`" not in _declarations_section(md)
    assert "`mcp-types`" not in _declarations_section(md)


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
    from Gepetto.Epoptis.dependency_reporting import worlds as w

    origin = w.classify_origin(world, world)
    stub = _recorder(tmp_path)
    observed = dec.observe_declarations(
        world, stub, PEP440_CAPS, compare_upstream, "pyproject.toml", origin=origin
    )
    return origin, stub, {o.name: o for o in observed}


class TestDeclarationsFollowOrigin:
    def test_a_release_does_not_expect_its_dev_group_installed(self, tmp_path):
        origin, stub, by_name = _observe_with_origin(_origin_world(tmp_path / "rel", release=True), tmp_path)
        assert origin.kind == "materialized-release"
        pytest_ = by_name["pytest"]
        assert pytest_.expected_installed is False
        assert pytest_.upstream_error is None, "an excluded group is not missing"
        assert "not expected installed" in pytest_.upstream_note
        assert pytest_.environment_origin == "materialized-release"
        assert stub.asked == ["fastapi"], "an excluded declaration is not asked upstream"
        assert by_name["fastapi"].expected_installed is True

    def test_a_dev_checkout_still_expects_and_reports_its_dev_group(self, tmp_path):
        origin, stub, by_name = _observe_with_origin(_origin_world(tmp_path / "lane", git=True), tmp_path)
        assert origin.kind == "dev-checkout"
        pytest_ = by_name["pytest"]
        assert pytest_.expected_installed is True
        assert stub.asked == ["fastapi", "pytest"]
        assert pytest_.environment_origin == "dev-checkout"

    def test_an_unknown_origin_excludes_nothing_and_says_why(self, tmp_path):
        origin, stub, by_name = _observe_with_origin(_origin_world(tmp_path / "bare"), tmp_path)
        assert origin.kind == "unknown"
        assert all(o.expected_installed for o in by_name.values())
        assert stub.asked == ["fastapi", "pytest"]
        assert by_name["pytest"].environment_origin == "unknown"

    def test_the_unknown_label_reaches_a_missing_declaration(self, tmp_path):
        """With an index that answers, a missing declaration names the unknown origin."""
        from Gepetto.Epoptis.dependency_reporting import worlds as w

        class _Answers(ad.AdapterSet):
            def lookup_package(self, package, installed=None):  # noqa: ARG002
                return ad.UpstreamResult(status=ad.STATUS_OK, latest_version="9.0.0", release_channel="stable")

        base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
        answers = _Answers(winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world,
                           os_layer=base.os_layer, pypi=base.pypi)
        for layout, labelled in (({}, True), ({"git": True}, False)):
            world = _origin_world(tmp_path / f"w{labelled}", **layout)
            observed = {o.name: o for o in dec.observe_declarations(
                world, answers, PEP440_CAPS, compare_upstream, "pyproject.toml",
                origin=w.classify_origin(world, world))}
            error = observed["pytest"].upstream_error
            assert "declared but not installed" in error
            assert ("environment origin unknown" in error) is labelled, error

    def test_the_installed_population_never_decides_the_expectation(self, tmp_path):
        """A release that happens to carry pytest still does not EXPECT it."""
        world = _origin_world(tmp_path / "rel", release=True, installed=("fastapi", "pytest"))
        _origin, _stub, by_name = _observe_with_origin(world, tmp_path)
        assert by_name["pytest"].expected_installed is False
        assert by_name["pytest"].installed_version == "1.0.0", "what is installed is still recorded"


def _origin_manifest(good_doc: dict) -> dict:
    row = good_doc["dependencies"][0]
    row.update({
        "id": "fixture-world", "class": "uv-world", "world_id": "fixture", "acquisition_kind": "uv",
        "install_location": "%GEPETTO_OS_ROOT%", "declared_constraints": [],
        "version_check": {"strategy": "file_read", "path": "%GEPETTO_OS_ROOT%/pyproject.toml",
                          "regex": r'version = "(\d+\.\d+\.\d+)"'},
        "latest_source": None, "version_scheme": "none",
    })
    good_doc["dependencies"] = [row]
    return good_doc


@pytest.mark.parametrize(("layout", "dev_reported"), [({"release": True}, False), ({"git": True}, True)])
def test_a_release_run_reports_no_dev_declaration_as_a_discovery_error(
    tmp_path, good_doc, manifest_factory, layout, dev_reported
):
    """End to end, the WO-3-B shape: the release's dev group leaves the error list; a lane's stays."""
    from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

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
