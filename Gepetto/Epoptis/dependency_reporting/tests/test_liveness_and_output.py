"""Liveness facts, capped rows, and the output contract.

Everything here runs offline against captured payload shapes. The states worth
testing — a project the index has marked archived, a yanked release above what
is installed, an index that dates nothing — are states pypi.org will not hold on
demand, and a suite that waited for one would never run.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import adapters as ad
from Gepetto.Epoptis.dependency_reporting import declarations as dec
from Gepetto.Epoptis.dependency_reporting.cache import ResponseCache
from Gepetto.Epoptis.dependency_reporting.render import render_markdown
from Gepetto.Epoptis.dependency_reporting.report import generate_report, write_report
from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

from . import host_observation_cache

REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"
REPO_ROOT = Path(__file__).resolve().parents[4]
PACKAGE_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _observe_host_once(monkeypatch):
    """Take the repository scan and the host probes once per process (D23).

    The tests in this module assert on how an observation is processed, so
    replaying the first real one costs them nothing and saves ~9 s each. See
    `host_observation_cache` for why this is a cache and not a fake.
    """
    host_observation_cache.install(monkeypatch)


def _payload(versions, files=(), status="active"):
    return {
        "name": "sample",
        "versions": list(versions),
        "files": [{"filename": f, "yanked": y, "upload-time": t} for f, y, t in files],
        "project-status": {"status": status},
        "meta": {"api-version": "1.4"},
    }


def _wheel(version, yanked=False, uploaded=None):
    return (f"sample-{version}-py3-none-any.whl", yanked, uploaded or f"20{version[0]}0-01-01T00:00:00Z")


# --------------------------------------------------------------------------
# MUST 1 / MUST 3 — the three facts, and where the dates come from
# --------------------------------------------------------------------------


def test_liveness_carries_exactly_the_three_authorised_keys():
    """The field group is authorised; nothing else in the schema is."""
    slim = ad.slim_simple_payload(_payload(["1.0"], files=[_wheel("1.0")]))
    facts = ad.liveness_facts(slim, installed="1.0")
    assert set(facts) == {"latest_release_date", "recent_release_dates", "deprecation_signals"}


def test_dates_come_from_the_pep_691_response_itself():
    """MUST 3 — no second endpoint is needed; PEP 700 upload-time is on the same body."""
    slim = ad.slim_simple_payload(
        _payload(
            ["1.0", "1.1"],
            files=[_wheel("1.0", uploaded="2020-01-01T00:00:00Z"), _wheel("1.1", uploaded="2021-06-02T09:00:00Z")],
        )
    )
    facts = ad.liveness_facts(slim, installed="1.0")
    assert facts["latest_release_date"] == "2021-06-02T09:00:00Z"
    assert facts["recent_release_dates"][0] == {"version": "1.1", "released": "2021-06-02T09:00:00Z"}


def test_recent_releases_are_newest_first_and_capped():
    versions = [f"1.{n}" for n in range(12)]
    slim = ad.slim_simple_payload(_payload(versions, files=[_wheel(v) for v in versions]))
    facts = ad.liveness_facts(slim, installed="1.0")
    assert len(facts["recent_release_dates"]) == ad.RECENT_RELEASE_COUNT
    assert [e["version"] for e in facts["recent_release_dates"]] == ["1.11", "1.10", "1.9", "1.8", "1.7"]


def test_prereleases_and_yanked_releases_are_not_in_the_recent_list():
    slim = ad.slim_simple_payload(
        _payload(
            ["1.0", "1.1rc1", "1.2"],
            files=[_wheel("1.0"), _wheel("1.1rc1"), ("sample-1.2-py3-none-any.whl", "bad", "2022-01-01T00:00:00Z")],
        )
    )
    facts = ad.liveness_facts(slim, installed="1.0")
    assert [e["version"] for e in facts["recent_release_dates"]] == ["1.0"]
    assert facts["latest_release_date"] == facts["recent_release_dates"][0]["released"]


# --------------------------------------------------------------------------
# MUST 4 — unavailable dates degrade, and an empty list is never a claim
# --------------------------------------------------------------------------


def test_an_index_that_dates_nothing_gives_null_not_an_empty_list():
    """`[]` would read as "this project has published no releases". It has."""
    slim = ad.slim_simple_payload(
        {"name": "sample", "versions": ["1.0"], "files": [{"filename": "sample-1.0-py3-none-any.whl"}]}
    )
    facts = ad.liveness_facts(slim, installed="1.0")
    assert facts["latest_release_date"] is None
    assert facts["recent_release_dates"] is None
    assert facts["recent_release_dates"] != []
    assert dec.liveness_is_undated(facts) is True


def test_no_package_channel_at_all_is_a_different_state_from_undated():
    """`upstream_liveness is None` and "dated nothing" must not collapse."""
    assert dec.liveness_is_undated(None) is False


def test_undated_liveness_does_not_downgrade_a_good_version_verdict(tmp_path, monkeypatch):
    """The version axis answered. Only the dates did not, and only that degrades."""
    _inject_installed_distributions(monkeypatch)

    class _Undated(ad.AdapterSet):
        def lookup(self, row, installed, roots):  # noqa: ARG002
            return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline")

        def lookup_package(self, package, installed=None):  # noqa: ARG002
            slim = ad.slim_simple_payload(
                {"name": package, "versions": ["99.0.0"], "files": [{"filename": f"{package}-99.0.0.tar.gz"}]}
            )
            return ad.PyPIAdapter._from_payload(slim, cache_age=None, installed=installed)

    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    stub = _Undated(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=stub,
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    declarations = [d for o in report["observations"] for d in (o["direct_declarations"] or [])]
    assert declarations
    for d in declarations:
        if d["index_resolution"] != dec.INDEX_DEFAULT:
            # BL-146. A declaration redirected off the default index is never
            # asked, so it has no verdict this stub could downgrade. It still has
            # to say why it was skipped rather than going quiet.
            assert d["observation_status"] == ad.STATUS_SOURCE_UNAVAILABLE, d["name"]
            assert d["upstream_error"], d["name"]
            continue
        assert d["observation_status"] == "ok", d["name"]
        assert d["comparison_upstream"] in ("behind", "ahead", "equal", "incomparable"), d["name"]
        assert d["upstream_liveness"]["recent_release_dates"] is None
        assert "release dates UNKNOWN" in d["upstream_note"]

    assert any("upstream_liveness dates unknown" in e for e in report["coverage"]["discovery_errors"])


# --------------------------------------------------------------------------
# MUST 5 — only what the index states
# --------------------------------------------------------------------------


def test_a_non_active_project_status_is_a_signal():
    slim = ad.slim_simple_payload(_payload(["1.0"], files=[_wheel("1.0")], status="archived"))
    signals = ad.liveness_facts(slim, installed="1.0")["deprecation_signals"]
    assert [s["kind"] for s in signals] == ["project-status"]
    assert "archived" in signals[0]["detail"]


def test_an_active_project_produces_no_status_signal():
    slim = ad.slim_simple_payload(_payload(["1.0"], files=[_wheel("1.0")]))
    assert ad.liveness_facts(slim, installed="1.0")["deprecation_signals"] == []


def test_a_yank_at_or_above_installed_carries_the_publishers_own_reason():
    slim = ad.slim_simple_payload(
        _payload(
            ["1.0", "1.1", "1.2"],
            files=[
                _wheel("1.0"),
                ("sample-1.1-py3-none-any.whl", "fatal regression when combined with pytest-cov", "2021-01-01T00:00:00Z"),
                _wheel("1.2"),
            ],
        )
    )
    signals = ad.liveness_facts(slim, installed="1.0")["deprecation_signals"]
    assert len(signals) == 1
    assert signals[0]["kind"] == "yanked-release"
    assert signals[0]["version"] == "1.1"
    assert signals[0]["detail"] == "fatal regression when combined with pytest-cov"


def test_a_yank_below_installed_is_archaeology_and_is_scoped_out():
    """inspect-ai yanked 0.0.1 years ago. Nobody on 0.3.258 needs to hear it."""
    slim = ad.slim_simple_payload(
        _payload(
            ["0.0.1", "1.0"],
            files=[("sample-0.0.1-py3-none-any.whl", "not a valid version", "2019-01-01T00:00:00Z"), _wheel("1.0")],
        )
    )
    assert ad.liveness_facts(slim, installed="1.0")["deprecation_signals"] == []
    # ... and the same payload DOES signal for someone still on the old version.
    assert len(ad.liveness_facts(slim, installed="0.0.1")["deprecation_signals"]) == 1


def test_a_yank_with_no_reason_says_the_index_gave_none_rather_than_inventing_one():
    slim = ad.slim_simple_payload(
        _payload(["1.0", "1.1"], files=[_wheel("1.0"), ("sample-1.1-py3-none-any.whl", True, "2021-01-01T00:00:00Z")])
    )
    signals = ad.liveness_facts(slim, installed="1.0")["deprecation_signals"]
    assert signals[0]["detail"] == "withdrawn by the publisher; the index states no reason"


# --------------------------------------------------------------------------
# MUST 2 / MUST 7 — no verdict, no duration
# --------------------------------------------------------------------------


JUDGEMENT_WORDS = ("stale", "abandoned", "unmaintained", "deprecated_score", "replace_with", "days_since")


def test_the_liveness_group_carries_no_judgement_vocabulary():
    slim = ad.slim_simple_payload(_payload(["1.0"], files=[_wheel("1.0")], status="archived"))
    blob = json.dumps(ad.liveness_facts(slim, installed="1.0")).lower()
    for word in JUDGEMENT_WORDS:
        assert word not in blob, word


def test_no_module_computes_a_drift_duration():
    """MUST 7 — a date may be printed; an elapsed time may not be derived.

    The computed report age was deleted because a duration baked at
    render time is a claim the file cannot keep true. Adding release dates is
    exactly the change that would tempt one back, so the absence is asserted
    rather than assumed.
    """
    banned = ("timedelta", "total_seconds()", "days_since", "days_old", "age_days", "_age_line")
    for source in sorted(PACKAGE_DIR.glob("*.py")):
        text = source.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{source.name} computes a duration: {token}"


def test_the_rendered_view_prints_dates_and_never_an_age(tmp_path):
    report = _stub_report(tmp_path)
    md = render_markdown(report)
    assert "last published" in md
    for phrase in ("ago", "days old", "months old", "years old"):
        assert phrase not in md, phrase


# --------------------------------------------------------------------------
# MUST 6 — declaration-capped rows
# --------------------------------------------------------------------------


def _observation(**over):
    base = {
        "name": "sample",
        "comparison_upstream": "behind",
        "installed_version": "1.0.0",
        "latest_observed_version": "2.0.0",
        "declared_specifier": "<2.0,>=1.0",
    }
    base.update(over)
    return base


def test_the_mcp_case_is_capped_by_its_own_declaration():
    """installed 1.28.1, published 2.0.0, declared <2.0 — the ceiling is local."""
    assert dec.declaration_is_ceiling(
        _observation(name="mcp", installed_version="1.28.1", latest_observed_version="2.0.0",
                     declared_specifier="<2.0,>=1.28")
    ) is True


def test_the_ruff_case_is_behind_and_conforming_but_not_capped():
    """Behind + conforming is NOT sufficient — 0.16.3 satisfies `>=0.16.1`.

    This is the case that makes the containment check necessary rather than
    decorative: without it, every behind-and-conforming row would be labelled
    capped and the label would mean nothing.
    """
    assert dec.declaration_is_ceiling(
        _observation(name="ruff", installed_version="0.16.2", latest_observed_version="0.16.3",
                     declared_specifier=">=0.16.1")
    ) is False


def test_a_row_that_is_not_behind_is_never_capped():
    assert dec.declaration_is_ceiling(_observation(comparison_upstream="equal")) is False
    assert dec.declaration_is_ceiling(_observation(comparison_upstream="unknown")) is False


def test_an_unconstrained_or_unreadable_declaration_is_cannot_tell_not_no():
    assert dec.declaration_is_ceiling(_observation(declared_specifier="(unconstrained)")) is None
    assert dec.declaration_is_ceiling(_observation(declared_specifier="not a specifier")) is None
    assert dec.declaration_is_ceiling(_observation(latest_observed_version=None)) is None


def test_no_verdict_field_was_added_to_the_record(tmp_path):
    """The capped fact is derived by whoever renders it, never stored."""
    report = _stub_report(tmp_path)
    declaration = [d for o in report["observations"] for d in (o["direct_declarations"] or [])][0]
    for forbidden in ("capped", "is_capped", "ceiling", "comparison_declared", "blocked_by"):
        assert forbidden not in declaration, forbidden


def test_both_views_show_a_capped_row(tmp_path, monkeypatch):
    """Nine names, and every one of them was announced.

    `fastmcp` was the only capped row until BL-120 adopted five
    development tools as `==` pins -- `basedpyright` and `ty` (AP-2, c9b66e95),
    `grimp` (AP-3, fd281a70), `deptry` (AP-4, e1405c61) and `complexipy`
    (AP-5, d0163478), PL ruling 2026-09-10.

    An exact pin is a ceiling by construction. `_next_micro` keeps every other
    row behind-but-permitted by answering one patch above installed, but no
    version satisfies `==` above the pinned one, so each of the five arrives
    here capped without the fixture asking for it.

    This is the shape axis of the tripwire the counts hold on the other side: a
    `==` pin entering the manifest changes this list, and that is announced
    here, never derived from the manifest. AP-6 WO-b will announce its own
    additions the same way.

    It did: AP-6 WO-b added `pytest-cov` and `pytest-timeout`, both `==` pinned
    into `dev` (PL ruling 2026-09-11), taking the capped list from six names to
    eight.

    AP-7 adds `import-linter==2.15` to `dev`, install-only -- adopted now, its
    contract deferred to `.importlinter` and never `pyproject.toml` (PL ruling
    2026-09-11). That is a ninth `==` pin, so it arrives here capped for the same
    structural reason as the others, taking the list from eight names to nine.

    BL-150 moved fastmcp's ceiling to `>=4.0.3,<5`. The list below is unchanged
    -- a range ceiling is still a ceiling -- but the fake upstream in
    `_stub_report` had to rise with it. Had it stayed at 4.0.0 this row would
    have quietly satisfied `<5`, left the capped list, and the assertion below
    would have reported a shape change that was really a stale fixture.

    BL-147 AP-1b: still nine names, but ten rows. The list is per declaration,
    and the Assessment world re-declares all eight root runtime dependencies with
    identical specifiers, so `fastmcp>=4.0.3,<5` is now a ceiling in two worlds.
    None of the eight `==` pins is re-declared there (its `dev` group carries only
    floors), so each still appears once.
    """
    _inject_installed_distributions(monkeypatch)
    report = _stub_report(tmp_path, capped=True)
    declarations = [d for o in report["observations"] for d in (o["direct_declarations"] or [])]
    capped = dec.capped_declarations(declarations)
    assert [d["name"] for d in capped] == [
        "basedpyright",
        "complexipy",
        "deptry",
        "fastmcp",
        "fastmcp",
        "grimp",
        "import-linter",
        "pytest-cov",
        "pytest-timeout",
        "ty",
    ]

    # JSON view: the existing note field carries it.
    note = next(d for d in declarations if d["name"] == "fastmcp")["upstream_note"]
    assert "ceiling is its own declaration" in note

    # Markdown view: the row is marked and called out separately.
    md = render_markdown(report)
    assert "CEILING: own declaration" in md
    assert "Capped by their own declaration" in md
    assert "ceiling is a line in this repository" in md


# --------------------------------------------------------------------------
# MUST 8 / 9 / 10 — two artifacts, atomic, and nothing ever deleted
# --------------------------------------------------------------------------


def _version_inside(specifier: str) -> str:
    """A version the declaration already permits.

    The lower bound is deterministic and stays inside any upper bound these
    worlds declare, so a micro-bump remains behind-but-permitted.
    """
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    if not specifier:
        return "1.0.0"
    spec = SpecifierSet(specifier)
    candidates: list[str] = []
    for clause in spec:
        if clause.operator in (">=", "==", "~=", "==="):
            candidates.append(clause.version)
        elif clause.operator == ">":
            release = list(Version(clause.version).release) or [0]
            while len(release) < 3:
                release.append(0)
            release[-1] += 1
            candidates.append(".".join(str(part) for part in release))
    for version in candidates:
        if spec.contains(version, prereleases=True):
            return version
    if spec.contains("1.0.0", prereleases=True):
        return "1.0.0"
    raise AssertionError(f"no installed version satisfies {specifier!r}")


def _declared_installed_versions(world_root: Path) -> dict[str, str]:
    """Installed versions derived from one world's declarations, not a host .venv."""
    return {
        declaration.name: _version_inside(declaration.specifier)
        for declaration in dec.enumerate_declarations(world_root)
    }


def _inject_installed_distributions(monkeypatch) -> None:
    """Fire the existing site-packages read with deterministic installed facts.

    `observe_declarations` skips `installed_distributions` when no site-packages
    directory exists. Answering that read per world from the world's own
    specifiers keeps enumeration, adapters and report assembly on the
    production path.
    """
    from Gepetto.Epoptis.dependency_reporting import declarations as declarations_mod

    monkeypatch.setattr(
        declarations_mod,
        "site_packages",
        lambda venv_dir: Path(venv_dir) / "Lib" / "site-packages",
    )

    def _installed(packages_dir: Path) -> dict[str, str]:
        # packages_dir is world_root / ".venv" / "Lib" / "site-packages"
        world_root = Path(packages_dir).parent.parent.parent
        return _declared_installed_versions(world_root)

    monkeypatch.setattr(declarations_mod, "installed_distributions", _installed)


def _next_micro(installed: str | None) -> str:
    """One patch above installed — behind upstream, and inside any sane bound.

    The first version of this stub answered `99.0.0` for everything, which made
    every declaration with an upper bound come out capped and the test look like
    a bug in the containment check. It was a bug in the fixture: `99.0.0` really
    does violate `<1.0`. Bumping the micro keeps every row behind-but-permitted,
    so a range-bounded row is capped only when it means to be.

    It cannot do that for an exact pin, and that is not a fixture bug either:
    every `==` pin is a ceiling by construction, because no version satisfies
    `==` above the pinned one. `fastmcp` was the only capped row until BL-120
    began pinning development tools exactly; the capped list is now eight `==`
    pins plus `fastmcp`, and it is announced at the assertion rather than
    derived here (BL-120 AP-7, F120-47).

    `fastmcp` is the one row this helper never answers for in the capped
    fixture: it is range-bounded, not `==` pinned, so the stub hands it an
    explicit version above its ceiling instead.
    """
    from packaging.version import InvalidVersion, Version

    try:
        release = list(Version(installed or "").release)
    except InvalidVersion:
        return "1.0.1"
    while len(release) < 3:
        release.append(0)
    release[-1] += 1
    return ".".join(str(part) for part in release)


def _stub_report(tmp_path, capped=False):
    class _Stub(ad.AdapterSet):
        def lookup(self, row, installed, roots):  # noqa: ARG002
            return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline")

        def lookup_package(self, package, installed=None):  # noqa: ARG002
            # Must sit ABOVE fastmcp's declared ceiling (`<5`) or the
            # capped-row test stops testing anything: a fake that satisfies the
            # ceiling drops the row out of the capped list silently.
            version = "5.0.0" if (capped and package == "fastmcp") else _next_micro(installed)
            slim = ad.slim_simple_payload(
                _payload([version], files=[(f"{package}-{version}-py3-none-any.whl", False, "2024-03-04T05:06:07Z")])
            )
            return ad.PyPIAdapter._from_payload(slim, cache_age=None, installed=installed)

    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    stub = _Stub(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )
    return generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=stub,
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )


def test_the_run_writes_exactly_two_artifacts(tmp_path):
    report = _stub_report(tmp_path)
    reports_dir = tmp_path / "reports"
    written = write_report(report, reports_dir)

    assert set(written) == {"latest_json", "latest_md"}
    assert sorted(p.name for p in reports_dir.iterdir()) == ["latest.json", "latest.md"]
    assert not list(reports_dir.glob("report_*.json")), "the timestamped series is gone"
    assert not list(reports_dir.glob("*.tmp")), "a successful write leaves no scratch file"


def test_a_second_run_replaces_rather_than_accumulating(tmp_path):
    reports_dir = tmp_path / "reports"
    write_report(_stub_report(tmp_path), reports_dir)
    write_report(_stub_report(tmp_path), reports_dir)
    assert sorted(p.name for p in reports_dir.iterdir()) == ["latest.json", "latest.md"]


def test_pre_existing_timestamped_files_are_never_removed(tmp_path):
    """MUST 10. The reporter does not tidy, ever — not even its own leftovers."""
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    survivor = reports_dir / "report_20260101_000000.json"
    survivor.write_text('{"old": true}', encoding="utf-8")
    unrelated = reports_dir / "operator-notes.md"
    unrelated.write_text("keep me", encoding="utf-8")

    write_report(_stub_report(tmp_path), reports_dir)

    assert survivor.is_file() and survivor.read_text(encoding="utf-8") == '{"old": true}'
    assert unrelated.is_file() and unrelated.read_text(encoding="utf-8") == "keep me"


def test_the_package_contains_no_deletion_call_at_all():
    """The guarantee, asserted against the source rather than trusted."""
    banned = ("os.remove", "os.unlink", ".unlink(", "shutil.rmtree", "rmdir(", "os.removedirs")
    for source in sorted(PACKAGE_DIR.glob("*.py")):
        text = source.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{source.name} can delete: {token}"


def test_the_two_views_use_distinct_scratch_names(tmp_path):
    """`with_suffix('.tmp')` maps latest.json AND latest.md onto latest.tmp.

    They would have raced each other through one scratch file, and the loser
    would have been a view rendered from the other view's bytes.
    """
    from Gepetto.Epoptis.dependency_reporting.report import _replace_atomically

    seen = []
    real_write = Path.write_text

    def spy(self, text, **kwargs):
        if self.name.endswith(".tmp"):
            seen.append(self.name)
        return real_write(self, text, **kwargs)

    Path.write_text = spy
    try:
        _replace_atomically(tmp_path / "latest.json", "{}")
        _replace_atomically(tmp_path / "latest.md", "#")
    finally:
        Path.write_text = real_write

    assert len(seen) == 2
    assert len(set(seen)) == 2, f"scratch names collided: {seen}"
    assert all(name.startswith(("latest.json.", "latest.md.")) for name in seen)


def test_a_partially_written_view_is_never_observable(tmp_path):
    """The old bytes stay whole until the new ones are complete."""
    from Gepetto.Epoptis.dependency_reporting.report import _replace_atomically

    target = tmp_path / "latest.json"
    target.write_text('{"generation": 1}', encoding="utf-8")

    real_write = Path.write_text

    def explode(self, text, **kwargs):
        real_write(self, text, **kwargs)
        if self.name.endswith(".tmp"):
            raise OSError("disk full half way through")

    Path.write_text = explode
    try:
        with pytest.raises(OSError):
            _replace_atomically(target, '{"generation": 2}')
    finally:
        Path.write_text = real_write

    # The reader still sees generation 1, whole.
    assert json.loads(target.read_text(encoding="utf-8")) == {"generation": 1}


# --------------------------------------------------------------------------
# MUST 12 — offline stays green
# --------------------------------------------------------------------------


def test_an_offline_run_still_succeeds_with_liveness_null(tmp_path):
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
    # BL-147 AP-1b: 34 -> 45 = root 20 + device 7 + assessment 18 (the root
    # `assessment` group became its own world, re-declaring the root runtime set).
    assert len(declarations) == 45
    for d in declarations:
        assert d["upstream_liveness"] is None, d["name"]
    md = render_markdown(report)
    assert "Direct declarations" in md


# --------------------------------------------------------------------------
# watchlist rendering — a question on the page, never an answer
# --------------------------------------------------------------------------


def _report_with_watchlist(entries):
    """The minimum report shape the renderer needs, plus a watchlist."""
    return {
        "run": {
            "generated_at": "2026-08-24T12:00:00+00:00",
            "manifest_path": "m.yaml",
            "host": "h",
            "status": "SUCCESS",
            "world_checks": [],
            "direct_declaration_counts": {},
        },
        "observations": [],
        "runtime_context": {"governed_runtimes": [], "host_inventory": [], "embedded_capabilities": []},
        "watchlist": entries,
        "coverage": {
            "covered_surfaces": [], "explicitly_deferred": [],
            "unresolved_discoveries": [], "discovery_errors": [], "conflicting_sources": [],
        },
    }


_WATCH = {
    "id": "caddy-2-11-5",
    "subject": "caddy",
    "kind": "release-threshold",
    "condition": "a caddy release at or above 2.11.5 exists",
    "rationale": "the advisory names a patched version that has not shipped",
    "recorded": "2026-08-24",
}


def test_the_watchlist_renders_what_was_declared():
    md = render_markdown(_report_with_watchlist([_WATCH]))
    assert "## Watchlist" in md
    assert "`caddy-2-11-5`" in md
    assert "a caddy release at or above 2.11.5 exists" in md
    assert "release threshold" in md
    assert "recorded 2026-08-24" in md


def test_the_watchlist_section_is_absent_when_nothing_is_watched():
    """No empty ceremony: a section with nothing in it trains readers to skip it."""
    assert "## Watchlist" not in render_markdown(_report_with_watchlist([]))


def test_the_watchlist_render_states_no_verdict():
    """P1 at the output boundary.

    The renderer must not do by juxtaposition what the schema forbids by field.
    Printing an installed version beside a threshold would let a reader take the
    pairing for a finding, which is the recommendation Epoptis may not make — so
    the section renders the declaration and nothing joined to it.
    """
    md = render_markdown(_report_with_watchlist([_WATCH]))
    section = md.split("## Watchlist", 1)[1]
    for word in ("met", "satisfied", "overdue", "action required", "should", "must upgrade", "outdated"):
        assert word not in section.lower(), f"watchlist section renders a verdict word: {word!r}"


def test_a_watchlist_entry_with_no_subject_renders_without_inventing_one():
    md = render_markdown(_report_with_watchlist([{**_WATCH, "id": "httpxr-maturity", "subject": None}]))
    assert "— (no row)" in md


# ---------------------------------------------------------------------------
# BL-162 WO-1-R2: module-local output defaults, explicit dirs from the launcher,
# and no persistence/config import (PL ruling b)
# ---------------------------------------------------------------------------


class _Captured(Exception):
    def __init__(self, path):
        super().__init__(str(path))
        self.path = Path(path)


def _capture(path, *_a, **_k):
    raise _Captured(path)


def _offline_adapters(tmp_path):
    class _Offline(ad.AdapterSet):
        def lookup(self, row, installed, roots):  # noqa: ARG002
            return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline")

        def lookup_package(self, package, installed=None):  # noqa: ARG002
            return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline")

    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    return _Offline(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )


class TestOutputDirs:
    def test_the_cache_default_is_the_module_local_folder(
        self, manifest_factory, good_doc, monkeypatch, tmp_path
    ):
        from Gepetto.Epoptis.dependency_reporting import CACHE_DIRNAME
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        monkeypatch.setattr(report_mod, "ResponseCache", _capture)
        with pytest.raises(_Captured) as got:
            generate_report(manifest_path=manifest_factory(good_doc), repo_root=tmp_path)
        assert got.value.path == report_mod.MODULE_DIR / CACHE_DIRNAME
        assert CACHE_DIRNAME == ".upstream_cache"

    @pytest.mark.parametrize("explicit", [False, True])
    def test_the_reports_dir_default_and_override(self, monkeypatch, tmp_path, explicit):
        from Gepetto.Epoptis.dependency_reporting import REPORTS_DIRNAME
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        monkeypatch.setattr(report_mod, "generate_report", lambda **_k: {"run": {}})
        monkeypatch.setattr(report_mod, "write_report", lambda _r, d: _capture(d))
        argv = ["--reports-dir", str(tmp_path / "out")] if explicit else []
        with pytest.raises(_Captured) as got:
            report_mod.main(argv)
        expected = tmp_path / "out" if explicit else report_mod.MODULE_DIR / REPORTS_DIRNAME
        assert got.value.path == expected

    @pytest.mark.parametrize("explicit", [False, True])
    def test_the_cache_dir_flag_is_forwarded(self, monkeypatch, tmp_path, explicit):
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        seen: dict = {}

        class _Stop(Exception):
            pass

        def fake_generate(**kwargs):
            seen.update(kwargs)
            raise _Stop

        monkeypatch.setattr(report_mod, "generate_report", fake_generate)
        argv = ["--cache-dir", str(tmp_path / "cache")] if explicit else []
        with pytest.raises(_Stop):
            report_mod.main(argv)
        assert seen["cache_dir"] == (tmp_path / "cache" if explicit else None)

    def test_both_flags_are_honoured_end_to_end(
        self, manifest_factory, good_doc, monkeypatch, tmp_path
    ):
        """The cache reaches ResponseCache and the reports reach write_report."""
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        monkeypatch.setattr(report_mod, "ResponseCache", _capture)
        argv = ["--manifest", str(manifest_factory(good_doc)), "--repo-root", str(tmp_path),
                "--cache-dir", str(tmp_path / "c"), "--reports-dir", str(tmp_path / "r")]
        with pytest.raises(_Captured) as got:
            report_mod.main(argv)
        assert got.value.path == tmp_path / "c"

    @pytest.mark.parametrize("flag", ["--reports-dir", "--cache-dir"])
    def test_an_output_dir_inside_a_release_is_refused_before_anything_runs(
        self, monkeypatch, tmp_path, capsys, flag
    ):
        """BL-168 AP-3: a release is observed, never written into."""
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        release = tmp_path / "releases" / "v9"
        release.mkdir(parents=True)
        (release / "release.json").write_text("{}", encoding="utf-8")
        target = release / "Gepetto" / "out"

        def never(**_k):
            raise AssertionError("generate_report ran although the output dir was refused")

        monkeypatch.setattr(report_mod, "generate_report", never)
        assert report_mod.main([flag, str(target)]) == report_mod.EXIT_OUTPUT_INSIDE_RELEASE
        assert not target.exists()
        err = capsys.readouterr().err
        assert "OUTPUT INSIDE A RELEASE" in err and "(given)" in err and str(release) in err

    def test_a_defaulted_output_dir_inside_a_release_is_refused_too(self, monkeypatch, tmp_path, capsys):
        """The module-local defaults would land inside the release the code runs from."""
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        release = tmp_path / "current"
        module_dir = release / "Gepetto" / "Epoptis" / "dependency_reporting"
        module_dir.mkdir(parents=True)
        (release / "release.json").write_text("{}", encoding="utf-8")
        monkeypatch.setattr(report_mod, "MODULE_DIR", module_dir)
        monkeypatch.setattr(report_mod, "generate_report", lambda **_k: pytest.fail("ran"))
        outside = tmp_path / "state" / "epoptis"
        # The reports dir is outside; the cache still defaults into the release.
        assert report_mod.main(["--reports-dir", str(outside / "reports")]) == 4
        assert "--cache-dir (defaulted)" in capsys.readouterr().err
        assert not (module_dir / "reports").exists() and not outside.exists()

    def test_output_dirs_outside_any_release_proceed(self, monkeypatch, tmp_path):
        """The non-vacuous half: the refusal keys on release.json, nothing else."""
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        seen: dict = {}

        class _Stop(Exception):
            pass

        def fake_generate(**kwargs):
            seen.update(kwargs)
            raise _Stop

        monkeypatch.setattr(report_mod, "generate_report", fake_generate)
        lookalike = tmp_path / "current"
        lookalike.mkdir()
        (lookalike / "release.files.sha256").write_text("", encoding="utf-8")
        with pytest.raises(_Stop):
            report_mod.main(["--reports-dir", str(lookalike / "r"), "--cache-dir", str(lookalike / "c")])
        assert seen["cache_dir"] == lookalike / "c"

    @pytest.mark.parametrize("explicit", [False, True])
    def test_the_tools_and_instance_roots_are_forwarded(self, monkeypatch, tmp_path, explicit):
        from Gepetto.Epoptis.dependency_reporting import report as report_mod

        seen: dict = {}

        class _Stop(Exception):
            pass

        def fake_generate(**kwargs):
            seen.update(kwargs)
            raise _Stop

        monkeypatch.setattr(report_mod, "generate_report", fake_generate)
        argv = ["--tools-root", str(tmp_path / "tools"), "--instance-root", str(tmp_path / "instance")]
        with pytest.raises(_Stop):
            report_mod.main(argv if explicit else [])
        assert seen["tools_root"] == (tmp_path / "tools" if explicit else None)
        assert seen["instance_root"] == (tmp_path / "instance" if explicit else None)
        assert seen["repo_root"] is None, "neither root may stand in for the observation target"

    def test_the_run_block_names_every_root_and_world_origin(self, manifest_factory, good_doc, tmp_path):
        """Tools-root resolution end to end: a row under the token resolves, or stays visibly unset."""
        row = json.loads(json.dumps(good_doc["dependencies"][0]))
        good_doc["dependencies"].append(row)
        row.update({
            "id": "tunnel-like",
            "class": "vendor-binary",
            "unmanaged_reason": "manual-vendor-drop",
            "install_location": "%GEPETTO_TOOLS_ROOT%/Drop",
            "version_check": {"strategy": "file_read", "path": "%GEPETTO_TOOLS_ROOT%/Drop/VERSION",
                              "regex": r"^(\d+\.\d+\.\d+)"},
        })
        good_doc["meta"]["location_tokens"].append({"token": "%GEPETTO_TOOLS_ROOT%", "meaning": "tools"})
        manifest = manifest_factory(good_doc)
        tools = tmp_path / "tools"
        (tools / "Drop").mkdir(parents=True)
        (tools / "Drop" / "VERSION").write_text("0.0.14\n", encoding="utf-8")
        instance = tmp_path / "instance"
        instance.mkdir()
        (instance / "runtime.local.json").write_text("{}", encoding="utf-8")

        def run(**roots):
            return generate_report(
                manifest_path=manifest, repo_root=tmp_path, adapters=_offline_adapters(tmp_path),
                cache_dir=tmp_path / "cache", world_observer=NullWorldObserver(), **roots,
            )

        given = run(tools_root=tools, instance_root=instance)
        observation = next(o for o in given["observations"] if o["id"] == "tunnel-like")
        assert observation["resolved_location"] == f"{tools}/Drop"
        assert observation["location_exists"] is True
        assert observation["installed_version"] == "0.0.14"
        roots = given["run"]["observed_roots"]
        assert roots["%GEPETTO_TOOLS_ROOT%"] == {"path": str(tools), "source": "--tools-root", "exists": True}
        assert roots["%GEPETTO_INSTANCE_ROOT%"]["files"] == {
            "runtime.local.json": True, "client_topology.local.json": False,
        }
        assert roots["%GEPETTO_OS_ROOT%"]["source"] == "--repo-root"

        unset = run()
        observation = next(o for o in unset["observations"] if o["id"] == "tunnel-like")
        assert observation["resolved_location"] == "%GEPETTO_TOOLS_ROOT%/Drop"
        assert observation["location_exists"] is False
        assert observation["installed_version"] is None
        assert unset["run"]["observed_roots"]["%GEPETTO_TOOLS_ROOT%"]["source"] == "not given"

    def test_importing_the_reporter_reads_no_config(self):
        """Epoptis is devinfra: importing it must not pull persistence or config
        onto the tooling side (the evidence-category flip of BL-162 AP-1)."""
        import subprocess
        import sys

        # Prefixes joined from parts: a dotted literal would read to the
        # consumer-map generator as an import edge into those packages.
        forbidden = tuple(".".join(("Gepetto", name)) for name in ("config", "persistence"))
        code = (
            "import sys, importlib; "
            "importlib.import_module('Gepetto.Epoptis.dependency_reporting.report'); "
            f"print(sorted(m for m in sys.modules if m.startswith({forbidden!r})))"
        )
        repo = Path(__file__).resolve().parents[4]
        done = subprocess.run([sys.executable, "-c", code], capture_output=True,
                              text=True, cwd=str(repo), timeout=120)
        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == "[]"



# --------------------------------------------------------------------------
# BL-168 AP-3 WO-3-C (D-2) — every observed-environment child, recorded
# --------------------------------------------------------------------------


def _scratch_release(root: Path) -> Path:
    import hashlib

    root.mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "0.1.0"\n', encoding="utf-8")
    (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (root / ".python-version").write_text("3.14\n", encoding="utf-8")
    manifest = {
        "schema_version": 1, "tag": "v9.9.9", "commit": "a" * 40,
        "source_digest": "sha256:" + "1" * 64, "tree_digest": "sha256:" + "2" * 64,
        "lock_digest": "sha256:" + hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest(),
        "python": "3.14.0", "uv_version": "0.12.2", "materializer_version": "b" * 40,
        "caddy": {"version": "2.11.4", "sha256": "c" * 64}, "venv_digest": "sha256:" + "3" * 64,
        "rehearsal": False, "materialized_at": "2026-10-16T00:00:00Z",
    }
    (root / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / ".venv" / "Scripts").mkdir(parents=True)
    (root / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    return root


def test_every_observed_environment_child_runs_inside_the_envelope(
    good_doc, manifest_factory, tmp_path, monkeypatch
):
    """A full report run with the real world observer and a recording spawner."""
    import subprocess

    world_row = json.loads(json.dumps(good_doc["dependencies"][0]))
    world_row.update({
        "id": "fixture-world", "class": "uv-world", "world_id": "fixture", "acquisition_kind": "uv",
        "install_location": "%GEPETTO_OS_ROOT%", "declared_constraints": [],
        "version_check": {"strategy": "cli_regex", "bin": "%GEPETTO_OS_ROOT%/.venv/Scripts/python.exe",
                          "args": ["--version"], "regex": r"^Python (\d+\.\d+\.\d+)"},
        "latest_source": None, "version_scheme": "none",
    })
    tool_row = json.loads(json.dumps(good_doc["dependencies"][0]))
    tool_row.update({
        "id": "tool-drop", "class": "vendor-binary", "unmanaged_reason": "manual-vendor-drop",
        "install_location": "%GEPETTO_TOOLS_ROOT%/Drop",
        "version_check": {"strategy": "cli_regex", "bin": "%GEPETTO_TOOLS_ROOT%/Drop/tool.exe",
                          "args": ["--version"], "regex": r"(\d+\.\d+\.\d+)"},
    })
    good_doc["dependencies"] = [world_row, tool_row]
    good_doc["meta"]["location_tokens"].append({"token": "%GEPETTO_TOOLS_ROOT%", "meaning": "tools"})
    release = _scratch_release(tmp_path / "release")
    cache = tmp_path / "cache"

    # The hostile parent: a checkout on PYTHONPATH, an EMPTIED UV_PROJECT, an
    # active venv and a foreign uv cache — everything WO-3-B had to strip.
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    monkeypatch.setenv("UV_PROJECT", "")
    monkeypatch.setenv("VIRTUAL_ENV", str(REPO_ROOT / ".venv"))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "foreign-uv-cache"))

    spawned: list[tuple[list[str], dict]] = []

    def recorder(argv, **kwargs):
        spawned.append((list(argv), kwargs))
        joined = " ".join(argv)
        if " tree " in f" {joined} ":
            out = json.dumps({"schema": {"version": "preview"}, "roots": [], "resolution": {}})
        elif argv[-1] == "--version" and "python" in argv[0].lower():
            out = "Python 3.14.0"
        elif argv[-1] == "--version":
            out = "tool 1.2.3"
        else:
            out = ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    monkeypatch.setattr(subprocess, "run", recorder)
    report = generate_report(
        manifest_path=manifest_factory(good_doc), repo_root=release, adapters=_offline_adapters(tmp_path),
        cache_dir=cache, tools_root=tmp_path / "tools",
    )

    kinds = {
        "uv export": lambda a: "export" in a,
        "uv tree --no-dev": lambda a: "tree" in a and "--no-dev" in a,
        "world interpreter -c": lambda a: "-c" in a,
        "row python --version": lambda a: a[-1] == "--version" and "python" in a[0].lower(),
        "row tool --version": lambda a: a[-1] == "--version" and "tool.exe" in a[0],
    }
    missing = [k for k, match in kinds.items() if not any(match(a) for a, _ in spawned)]
    assert missing == [], f"observed children never spawned: {missing}"
    assert sum("-c" in a for a, _ in spawned) >= 2, "interpreter version and runtime identity"

    for argv, kwargs in spawned:
        label = " ".join(argv)[:120]
        assert kwargs.get("cwd") == str(cache / "child-cwd"), label
        env = kwargs.get("env")
        assert env is not None, f"inherited the parent environment: {label}"
        assert env["PYTHONDONTWRITEBYTECODE"] == "1", label
        assert env["UV_CACHE_DIR"] == str(cache / "uv-cache"), label
        for name in ("PYTHONPATH", "UV_PROJECT", "VIRTUAL_ENV"):
            assert name not in env, f"{name} reached {label}"
    assert list((cache / "child-cwd").iterdir()) == []
    block = report["run"]["child_envelope"]
    assert block["cwd"] == str(cache / "child-cwd") and block["uv_cache_dir"] == str(cache / "uv-cache")
