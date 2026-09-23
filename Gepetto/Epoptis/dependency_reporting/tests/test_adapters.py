# ---
# Header_Standard: "V1.4"
# Title: "Adapter and Failure-Semantics Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_adapters.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Offline degradation to unknown with a successful run, cascade failure across a manager subtree, winget column parsing, prerelease suppression, cache TTL floor and GITHUB_TOKEN whitespace handling."
# DocID: "dd0dd2485fceba0934ecab817b8f7134"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Adapter behaviour under failure. Every test here runs offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import adapters as ad
from Gepetto.Epoptis.dependency_reporting.cache import ResponseCache
from Gepetto.Epoptis.dependency_reporting.render import render_markdown
from Gepetto.Epoptis.dependency_reporting.report import (
    ObservationInvariantError,
    _enforce_status_invariant,
    generate_report,
)
from Gepetto.Epoptis.dependency_reporting.worlds import NullWorldObserver

from . import host_observation_cache

# Every generate_report call in this module installs NullWorldObserver. World
# observation shells out to uv, and this is the offline suite — it must not
# spawn a package manager to prove something about a cache or a regex. The null
# observer returns three explicit unknowns rather than three silent conformances,
# so forgetting the real one in a test that needs it fails instead of passing.


# --------------------------------------------------------------------------
# cache
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _observe_host_once(monkeypatch):
    """Take the repository scan and the host probes once per process (D23).

    The tests in this module assert on how an observation is processed, so
    replaying the first real one costs them nothing and saves ~9 s each. See
    `host_observation_cache` for why this is a cache and not a fake.
    """
    host_observation_cache.install(monkeypatch)


def test_cache_ttl_floor_is_enforced(tmp_path):
    with pytest.raises(ValueError, match="24h"):
        ResponseCache(tmp_path, ttl_seconds=60)


def test_cache_roundtrip_and_miss(tmp_path):
    cache = ResponseCache(tmp_path)
    assert cache.get("absent") is None
    cache.put("k", {"v": 1})
    entry = cache.get("k")
    assert entry is not None and entry.payload == {"v": 1} and entry.hit


# --------------------------------------------------------------------------
# GITHUB_TOKEN
# --------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_blank_github_token_counts_as_unset(monkeypatch, value):
    monkeypatch.setenv("GITHUB_TOKEN", value)
    assert ad.github_token() is None


def test_real_github_token_is_read(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "  ghp_example  ")
    assert ad.github_token() == "ghp_example"


def test_absent_github_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert ad.github_token() is None


# --------------------------------------------------------------------------
# winget parsing
# --------------------------------------------------------------------------


WINGET_WITH_UPGRADES = """Name             Id                Version   Available Source
-------------------------------------------------------------------
uv               astral-sh.uv      0.12.5    0.13.0    winget
Git              Git.Git           2.55.0.3  2.56.0.1  winget
"""

WINGET_EMPTY = "No installed package found matching input criteria.\n"


def test_winget_parses_available_column():
    table = ad.parse_winget_upgrade(WINGET_WITH_UPGRADES)
    assert table["astral-sh.uv"]["available"] == "0.13.0"
    assert table["Git.Git"]["version"] == "2.55.0.3"


def test_winget_empty_result_is_a_valid_enumeration():
    """No upgrades is a result, not a failure — it means everything is current."""
    assert ad.parse_winget_upgrade(WINGET_EMPTY) == {}


def test_winget_unparseable_output_raises():
    with pytest.raises(ValueError):
        ad.parse_winget_upgrade("something went badly wrong\nand no header appeared\n")


def test_winget_absent_row_reports_equal_not_unknown(tmp_path):
    cache = ResponseCache(tmp_path)
    cache.put("winget:upgrade:v1", {})
    adapter = ad.WingetAdapter(cache)
    result = adapter.lookup("astral-sh.uv", installed="0.12.5")
    assert result.status == ad.STATUS_OK
    assert result.latest_version == "0.12.5"


# --------------------------------------------------------------------------
# github: prereleases never drive behind
# --------------------------------------------------------------------------


def test_prerelease_is_recorded_but_not_treated_as_latest():
    releases = [
        {"tag_name": "v3.0.0-rc1", "prerelease": True, "draft": False, "published_at": "2026-08-10T00:00:00Z"},
        {"tag_name": "v2.11.4", "prerelease": False, "draft": False, "published_at": "2026-08-01T00:00:00Z"},
    ]
    result = ad.GitHubAdapter._from_payload(releases, cache_age=None)
    assert result.latest_version == "2.11.4"
    assert "v3.0.0-rc1" in result.prereleases_seen
    assert result.release_channel == "stable"


def test_drafts_are_excluded():
    releases = [
        {"tag_name": "v9.9.9", "prerelease": False, "draft": True, "published_at": None},
        {"tag_name": "v1.0.0", "prerelease": False, "draft": False, "published_at": "2026-01-01T00:00:00Z"},
    ]
    assert ad.GitHubAdapter._from_payload(releases, cache_age=None).latest_version == "1.0.0"


def test_only_prereleases_yields_no_version_and_says_why():
    releases = [{"tag_name": "v0.1.0-beta", "prerelease": True, "draft": False, "published_at": None}]
    result = ad.GitHubAdapter._from_payload(releases, cache_age=None)
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert result.latest_version is None
    assert "no stable release published" in result.error


# --------------------------------------------------------------------------
# degradation and the manager subtree
# --------------------------------------------------------------------------


def test_any_adapter_exception_degrades_to_unknown(tmp_path):
    """The escalation condition, made structurally impossible.

    A live run raised ModuleNotFoundError from inside an HTTP client
    because the project environment was incomplete. No narrow except clause
    would have caught that, so degradation is enforced at the dispatch seam.
    """
    cache = ResponseCache(tmp_path)
    adapters = ad.AdapterSet.build(cache)

    class _Exploding:
        def lookup(self, *_a, **_k):
            raise ModuleNotFoundError("No module named 'httpcore'")

    adapters.github = _Exploding()
    row = {"id": "caddy", "class": "vendor-binary", "latest_source": "github:caddyserver/caddy"}
    result = adapters.lookup(row, installed="2.10.2", roots={})
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert result.status != ad.STATUS_OK
    assert "ModuleNotFoundError" in result.error


def test_manager_subtree_is_transitive():
    rows = (
        {"id": "winget", "manager_ref": None},
        {"id": "uv", "manager_ref": "winget"},
        {"id": "git", "manager_ref": "winget"},
        {"id": "world-a", "manager_ref": "uv"},
        {"id": "lonely", "manager_ref": None},
    )
    assert ad.manager_subtree(rows, "winget") == {"uv", "git", "world-a"}


# --------------------------------------------------------------------------
# full run, offline
# --------------------------------------------------------------------------


class _OfflineAdapters(ad.AdapterSet):
    """Every upstream lookup fails the way a disconnected machine fails.

    Both entry points are overridden. `lookup_package` is the direct-declaration
    path, and leaving it live would have put PyPI on the offline
    suite's critical path — 23 HTTPS requests to prove something about a regex.
    """

    def lookup(self, row, installed, roots):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")

    def lookup_package(self, package, installed=None):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")


class _BrokenWinget(ad.WingetAdapter):
    def _load(self) -> None:
        self._loaded = True
        self._table = None
        self._error = "winget enumeration failed: binary not found: winget"


REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"
REPO_ROOT = Path(__file__).resolve().parents[4]


def _offline_set(tmp_path) -> ad.AdapterSet:
    cache = ResponseCache(tmp_path / "cache")
    base = ad.AdapterSet.build(cache)
    return _OfflineAdapters(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )


def test_offline_run_succeeds_with_unknown_upstream(tmp_path):
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_offline_set(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    assert report["run"]["status"] == "SUCCESS"
    # 11 since BL-133 AP-4.7 WO-2 retired the `powershell-5-1` row with the
    # dual-edition matrix it governed. A floor, not an equality: it catches a
    # manifest that silently lost rows, and an addition never trips it.
    assert report["run"]["row_count"] >= 11
    # Every row is either uncomparable-by-delegation or unknown-with-a-reason.
    for o in report["observations"]:
        assert o["comparison_upstream"] in ("unknown", "manager-delegated"), o["id"]
        if o["comparison_upstream"] == "unknown":
            assert o["observation_status"] != "ok", o["id"]
    # Offline is a discovery error, not a run failure.
    assert report["coverage"]["discovery_errors"]


def test_offline_never_produces_a_false_behind(tmp_path):
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_offline_set(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    assert not [o for o in report["observations"] if o["comparison_upstream"] == "behind"]


def _broken_manager_report(tmp_path) -> dict:
    cache = ResponseCache(tmp_path / "cache")
    base = ad.AdapterSet.build(cache)
    broken = ad.AdapterSet(
        winget=_BrokenWinget(cache),
        github=base.github,
        npm=base.npm,
        uv_world=base.uv_world,
        os_layer=base.os_layer,
    )
    return generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=broken,
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )


def test_broken_manager_gives_children_unknown_plus_manager_failed(tmp_path):
    """The replacement for the cascade_failure verdict.

    A blind manager no longer invents a comparison value of its own. The
    comparison is plainly `unknown` — nobody asked — and the reason lives in
    observation_status, where manager_ref makes it traceable to the row that
    actually broke.
    """
    report = _broken_manager_report(tmp_path)
    assert report["run"]["status"] == "SUCCESS"
    by_id = {o["id"]: o for o in report["observations"]}

    for child in ("uv", "python", "git", "powershell-7"):
        assert by_id[child]["comparison_upstream"] == "unknown", child
        assert by_id[child]["observation_status"] == ad.STATUS_MANAGER_FAILED, child
        # Traceability: the status is only useful if the edge names the culprit.
        assert by_id[child]["manager_ref"] == "winget", child

    # Transitive: the uv worlds hang off uv, which hangs off winget.
    for grandchild in ("uv-world-root", "uv-world-device-agents", "uv-world-assessment"):
        assert by_id[grandchild]["observation_status"] == ad.STATUS_MANAGER_FAILED, grandchild
        assert by_id[grandchild]["manager_ref"] == "uv", grandchild

    # A row outside the subtree is untouched. `caddy` is no longer such a row:
    # BL-132 AP-2 gave it `manager_ref: winget`, so it is a winget child now and
    # belongs in the failed set below. `windows-terminal` has no manager at all.
    assert by_id["windows-terminal"]["observation_status"] != ad.STATUS_MANAGER_FAILED
    assert report["run"]["manager_failed_rows"] == sorted(
        [
            "uv",
            "python",
            "git",
            "powershell-7",
            "caddy",
            "uv-world-root",
            "uv-world-device-agents",
            "uv-world-assessment",
        ]
    )
    assert any("winget could not enumerate" in e for e in report["coverage"]["discovery_errors"])


def test_no_cascade_vocabulary_survives_anywhere_in_the_output(tmp_path):
    """The retired marker must not reappear in JSON, markdown or run metadata."""
    report = _broken_manager_report(tmp_path)
    blob = json.dumps(report) + render_markdown(report)
    for term in ("cascade_failure", "CASCADE_FAILURE", "CASCADE", "cascade"):
        assert term not in blob, term


def test_report_contains_no_forbidden_terms(tmp_path):
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_offline_set(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    blob = json.dumps(report)
    for term in ("update_required", "recommended_version", "should_upgrade"):
        assert term not in blob, term


# --------------------------------------------------------------------------
# observation_status — one fixture per value, end to end
#
# manager-failed is proven above against the real manifest. The remaining three
# are proven on a single-row fixture manifest, so each test isolates exactly the
# condition it names instead of depending on what the host happens to have
# installed.
# --------------------------------------------------------------------------


class _StubOk(ad.AdapterSet):
    """Upstream always answers, and answers with whatever is installed."""

    def lookup(self, row, installed, roots):  # noqa: D102, ARG002
        return ad.UpstreamResult(latest_version=installed, status=ad.STATUS_OK, release_channel="stable")

    def lookup_package(self, package, installed=None):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: stub")


def _one_row(good_doc: dict, *, path: str, regex: str) -> dict:
    row = good_doc["dependencies"][0]
    row["id"] = "probe-subject"
    row["install_location"] = "%GEPETTO_OS_ROOT%"
    row["version_check"] = {"strategy": "file_read", "path": path, "regex": regex}
    row["latest_source"] = None
    good_doc["dependencies"] = [row]
    return good_doc


def _observe_one(doc, manifest_factory, tmp_path, adapter_cls) -> dict:
    cache = ResponseCache(tmp_path / "cache")
    base = ad.AdapterSet.build(cache)
    adapters = adapter_cls(
        winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world, os_layer=base.os_layer
    )
    report = generate_report(
        manifest_path=manifest_factory(doc),
        repo_root=tmp_path,
        adapters=adapters,
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    return report["observations"][0]


def test_status_ok_when_both_sides_answer(good_doc, manifest_factory, tmp_path):
    (tmp_path / "probe.txt").write_text("1.2.3\n", encoding="utf-8")
    doc = _one_row(good_doc, path="%GEPETTO_OS_ROOT%/probe.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
    obs = _observe_one(doc, manifest_factory, tmp_path, _StubOk)
    assert obs["observation_status"] == "ok"
    assert obs["comparison_upstream"] == "equal"


def test_status_source_unavailable_when_the_version_source_is_missing(good_doc, manifest_factory, tmp_path):
    """Nothing to read: the source itself is not there."""
    doc = _one_row(good_doc, path="%GEPETTO_OS_ROOT%/absent.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
    obs = _observe_one(doc, manifest_factory, tmp_path, _StubOk)
    assert obs["observation_status"] == "source-unavailable"
    assert obs["comparison_upstream"] == "unknown"
    assert "FileNotFoundError" in obs["installed_probe_error"]


def test_status_parse_failed_when_the_answer_is_unreadable(good_doc, manifest_factory, tmp_path):
    """The source was read and said something the row cannot interpret.

    This is the distinction the enum exists for: an operator chasing a missing
    file and an operator chasing a changed output format are doing different
    work, and a single 'unknown' would have sent both to the same dead end.
    """
    (tmp_path / "probe.txt").write_text("not a version at all\n", encoding="utf-8")
    doc = _one_row(good_doc, path="%GEPETTO_OS_ROOT%/probe.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
    obs = _observe_one(doc, manifest_factory, tmp_path, _StubOk)
    assert obs["observation_status"] == "parse-failed"
    assert obs["comparison_upstream"] == "unknown"
    assert "did not match output" in obs["installed_probe_error"]


# --------------------------------------------------------------------------
# the invariant itself
# --------------------------------------------------------------------------


def test_invariant_rejects_an_unexplained_unknown():
    with pytest.raises(ObservationInvariantError, match="must state why"):
        _enforce_status_invariant([{"id": "x", "comparison_upstream": "unknown", "observation_status": "ok"}])


def test_invariant_rejects_a_status_outside_the_vocabulary():
    with pytest.raises(ObservationInvariantError, match="outside the declared vocabulary"):
        _enforce_status_invariant([{"id": "x", "comparison_upstream": "equal", "observation_status": "fine-probably"}])


def test_invariant_accepts_an_unknown_that_names_its_reason():
    _enforce_status_invariant(
        [{"id": "x", "comparison_upstream": "unknown", "observation_status": "source-unavailable"}]
    )


def test_real_run_upholds_the_invariant_offline(tmp_path):
    """generate_report enforces it internally; this proves it is reached."""
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_offline_set(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    _enforce_status_invariant(report["observations"])


def test_conflicting_sources_surface_from_a_sha_mismatch(tmp_path, monkeypatch):
    """A tampered tracked binary must reach coverage.conflicting_sources."""
    from Gepetto.Epoptis.dependency_reporting import observe as obs_mod

    real = obs_mod.evaluate_integrity

    def fake(row, resolved_location):
        if row["id"] == "caddy":
            return "sha_mismatch", ["expected_sha 4465d5a6…  does not match on-disk deadbeef…"]
        return real(row, resolved_location)

    monkeypatch.setattr(obs_mod, "evaluate_integrity", fake)
    report = generate_report(
        manifest_path=REAL_MANIFEST,
        repo_root=REPO_ROOT,
        adapters=_offline_set(tmp_path),
        cache_dir=tmp_path / "cache",
        world_observer=NullWorldObserver(),
    )
    conflicts = report["coverage"]["conflicting_sources"]
    assert any(c.startswith("caddy:") for c in conflicts)
    assert {o["id"]: o for o in report["observations"]}["caddy"]["integrity"] == "sha_mismatch"
