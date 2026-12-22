"""Adapter behaviour under failure. Every test here runs offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import adapters as ad
from os_organism.Epoptis.dependency_reporting.cache import ResponseCache
from os_organism.Epoptis.dependency_reporting.report import (
    ObservationInvariantError,
    _enforce_status_invariant,
    generate_report,
    write_report,
)
from os_organism.Epoptis.dependency_reporting.worlds import NullWorldObserver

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


# --------------------------------------------------------------------------
# full run, offline
# --------------------------------------------------------------------------


REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"
REPO_ROOT = Path(__file__).resolve().parents[4]


# --------------------------------------------------------------------------
# observation_status — one fixture per value, end to end
#
# manager-failed is proven with the winget lookups below. The remaining three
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
    row["install_location"] = "%OS_ORGANISM_OS_ROOT%"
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


# --------------------------------------------------------------------------
# the data contract, and one offline run on a synthetic repository
# --------------------------------------------------------------------------

# latest.json is the contract its readers depend on: a field added, removed or
# renamed is a contract change and must be made here too.
REPORT_KEYS = {"coverage", "observations", "run", "runtime_context", "watchlist"}
RUN_KEYS = {"ap", "bl", "child_envelope", "direct_declaration_counts", "embedded_capability_conformity",
            "generated_at", "governed_runtimes", "host", "manager_failed_rows", "manifest_path",
            "observation_status_counts", "observed_roots", "python", "repo_root_token", "row_count", "status",
            "watchlist_count", "world_checks", "world_origins"}
RUNTIME_CONTEXT_KEYS = {"embedded_capabilities", "governed_runtimes", "host_inventory"}
COVERAGE_KEYS = {"conflicting_sources", "covered_surfaces", "discovery_errors", "explicitly_deferred",
                 "unresolved_discoveries"}
OBSERVATION_KEYS = {"acquisition_kind", "cache_age_seconds", "comparison_declared", "comparison_declared_reasons",
                    "comparison_upstream", "conflicting_sources", "consumer_count", "consumer_edges",
                    "declared_constraints", "direct_declarations", "distance", "id", "installed_probe_error",
                    "installed_version", "integrity", "latest_observed_version", "latest_release_date",
                    "location_exists", "manager_ref", "observation_status", "observed_at", "on_boot_path",
                    "on_deploy_path", "on_pm_access_path", "prereleases_seen", "release_channel",
                    "resolved_location", "row_class", "unmanaged_reason", "upstream_error", "upstream_note",
                    "version_scheme", "world_state", "cargo_state", "crate_facts"}


class _Disconnected(ad.AdapterSet):
    """Every upstream lookup fails the way a disconnected machine fails."""

    def lookup(self, row, installed, roots):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")

    def lookup_package(self, package, installed=None):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")


def _synthetic_offline_report(good_doc, manifest_factory, tmp_path, monkeypatch) -> dict:
    """The fixture manifest observed on an empty dev checkout, with no host binary to spawn."""
    from os_organism.Epoptis.dependency_reporting import (
        capabilities,
        probes,
        runtimes,
        worlds,
    )

    def no_binary(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
        return (False, f"binary not found: {argv[0]}", None)

    for module in (probes, ad, worlds, capabilities, runtimes):
        if getattr(module, "run_argv", None) is not None:
            monkeypatch.setattr(module, "run_argv", no_binary)
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    base = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    adapters = _Disconnected(winget=base.winget, github=base.github, npm=base.npm, uv_world=base.uv_world,
                             os_layer=base.os_layer)
    return generate_report(manifest_path=manifest_factory(good_doc), repo_root=repo, adapters=adapters,
                           cache_dir=tmp_path / "cache", world_observer=NullWorldObserver())


def test_the_dependency_report_schema_is_the_contract(good_doc, manifest_factory, tmp_path, monkeypatch):
    report = _synthetic_offline_report(good_doc, manifest_factory, tmp_path, monkeypatch)
    assert set(report) == REPORT_KEYS
    assert set(report["run"]) == RUN_KEYS
    assert set(report["runtime_context"]) == RUNTIME_CONTEXT_KEYS
    assert set(report["coverage"]) == COVERAGE_KEYS
    assert report["observations"] and all(set(o) == OBSERVATION_KEYS for o in report["observations"])


def test_an_offline_synthetic_run_reports_unknown_never_behind(good_doc, manifest_factory, tmp_path, monkeypatch):
    report = _synthetic_offline_report(good_doc, manifest_factory, tmp_path, monkeypatch)
    assert report["run"]["status"] == "SUCCESS"
    for obs in report["observations"]:
        assert obs["comparison_upstream"] == "unknown", obs["id"]
        assert obs["observation_status"] == ad.STATUS_SOURCE_UNAVAILABLE, obs["id"]
        assert obs["upstream_error"], obs["id"]
    out = write_report(report, tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["latest.json", "latest.md"]
    assert set(out) == {"latest_json", "latest_md"}


# --- rule tables ------------------------------------------------------------


def _rule_invariant_rejects_an_unexplained_unknown():
    with pytest.raises(ObservationInvariantError, match="must state why"):
        _enforce_status_invariant([{"id": "x", "comparison_upstream": "unknown", "observation_status": "ok"}])


def _rule_invariant_rejects_a_status_outside_the_vocabulary():
    with pytest.raises(ObservationInvariantError, match="outside the declared vocabulary"):
        _enforce_status_invariant([{"id": "x", "comparison_upstream": "equal", "observation_status": "fine-probably"}])


@pytest.mark.parametrize("rule", [
    _rule_invariant_rejects_an_unexplained_unknown,
    _rule_invariant_rejects_a_status_outside_the_vocabulary,
], ids=[
    'invariant_rejects_an_unexplained_unknown',
    'invariant_rejects_a_status_outside_the_vocabulary',
])
def test_output_invariant(rule, run_rule):
    """No UNKNOWN without a reason and no status outside the vocabulary reaches the output."""
    run_rule(rule)


def _rule_invariant_accepts_an_unknown_that_names_its_reason():
    _enforce_status_invariant(
        [{"id": "x", "comparison_upstream": "unknown", "observation_status": "source-unavailable"}]
    )


def _rule_status_parse_failed_when_the_answer_is_unreadable(good_doc, manifest_factory, tmp_path):
    """The source was read and said something the row cannot interpret.

    This is the distinction the enum exists for: an operator chasing a missing
    file and an operator chasing a changed output format are doing different
    work, and a single 'unknown' would have sent both to the same dead end.
    """
    (tmp_path / "probe.txt").write_text("not a version at all\n", encoding="utf-8")
    doc = _one_row(good_doc, path="%OS_ORGANISM_OS_ROOT%/probe.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
    obs = _observe_one(doc, manifest_factory, tmp_path, _StubOk)
    assert obs["observation_status"] == "parse-failed"
    assert obs["comparison_upstream"] == "unknown"
    assert "did not match output" in obs["installed_probe_error"]


def _rule_status_source_unavailable_when_the_version_source_is_missing(good_doc, manifest_factory, tmp_path):
    """Nothing to read: the source itself is not there."""
    doc = _one_row(good_doc, path="%OS_ORGANISM_OS_ROOT%/absent.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
    obs = _observe_one(doc, manifest_factory, tmp_path, _StubOk)
    assert obs["observation_status"] == "source-unavailable"
    assert obs["comparison_upstream"] == "unknown"
    assert "FileNotFoundError" in obs["installed_probe_error"]


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_invariant_accepts_an_unknown_that_names_its_reason,
    _rule_status_parse_failed_when_the_answer_is_unreadable,
    _rule_status_source_unavailable_when_the_version_source_is_missing,
], ids=[
    'invariant_accepts_an_unknown_that_names_its_reason',
    'status_parse_failed_when_the_answer_is_unreadable',
    'status_source_unavailable_when_the_version_source_is_missing',
])
def test_upstream_status_rules(rule, run_rule):
    run_rule(rule)


def _rule_drafts_are_excluded():
    releases = [
        {"tag_name": "v9.9.9", "prerelease": False, "draft": True, "published_at": None},
        {"tag_name": "v1.0.0", "prerelease": False, "draft": False, "published_at": "2026-01-01T00:00:00Z"},
    ]
    assert ad.GitHubAdapter._from_payload(releases, cache_age=None).latest_version == "1.0.0"


def _rule_prerelease_is_recorded_but_not_treated_as_latest():
    releases = [
        {"tag_name": "v3.0.0-rc1", "prerelease": True, "draft": False, "published_at": "2026-08-10T00:00:00Z"},
        {"tag_name": "v2.11.4", "prerelease": False, "draft": False, "published_at": "2026-08-01T00:00:00Z"},
    ]
    result = ad.GitHubAdapter._from_payload(releases, cache_age=None)
    assert result.latest_version == "2.11.4"
    assert "v3.0.0-rc1" in result.prereleases_seen
    assert result.release_channel == "stable"


def _rule_only_prereleases_yields_no_version_and_says_why():
    releases = [{"tag_name": "v0.1.0-beta", "prerelease": True, "draft": False, "published_at": None}]
    result = ad.GitHubAdapter._from_payload(releases, cache_age=None)
    assert result.status == ad.STATUS_SOURCE_UNAVAILABLE
    assert result.latest_version is None
    assert "no stable release published" in result.error


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_drafts_are_excluded,
    _rule_prerelease_is_recorded_but_not_treated_as_latest,
    _rule_only_prereleases_yields_no_version_and_says_why,
], ids=[
    'drafts_are_excluded',
    'prerelease_is_recorded_but_not_treated_as_latest',
    'only_prereleases_yields_no_version_and_says_why',
])
def test_release_selection_rules(rule, run_rule):
    run_rule(rule)


# --------------------------------------------------------------------------
# winget offers: what one `winget upgrade` listing can and cannot support
# --------------------------------------------------------------------------

_COUNT = "{} upgrades available."
_EMPTY = "No installed package found matching input criteria."
_EXPLICIT = "The following packages have an upgrade available, but require explicit targeting for upgrade:"
_OTHER = ("Other App 26.8.3.1", "Vendor.Other", "26.8.3.1", "26.8.4.1")
_CHILD = ("Child", "Vendor.Child", "1.0.0", "1.1.0")


def _table(*rows: tuple[str, str, str, str]) -> str:
    """The layout of a real response (winget 1.30, captured 2026-12-22, exit 0): padded columns, dashes, rows."""
    cells = [("Name", "Id", "Version", "Available", "Source"), *((*r, "winget") for r in rows)]
    widths = [max(len(c[i]) for c in cells) + 1 for i in range(5)]
    lines = ["".join(v.ljust(w) for v, w in zip(c, widths, strict=True)).rstrip() for c in cells]
    return "\n".join([lines[0], "-" * (sum(widths) - 1), *lines[1:]]) + "\n"


def _listing(*rows: tuple[str, str, str, str]) -> str:
    return _table(*rows) + _COUNT.format(len(rows)) + "\n"


def _winget(monkeypatch, text, rc=0, ran=True) -> list[list[str]]:
    calls: list[list[str]] = []

    def answer(argv, timeout=0, envelope=None):  # noqa: ARG001
        calls.append(list(argv))
        return ran, text, rc

    monkeypatch.setattr(ad, "run_argv", answer)
    return calls


_OFFERS = {
    # case: (text, exit code, probed version, outcome, latest, part of the error)
    "offered": (_listing(_OTHER, _CHILD), 0, "1.0.0", "UPDATE_AVAILABLE", "1.1.0", None),
    "offered under explicit targeting": (f"{_EMPTY}\n{_EXPLICIT}\n{_table(_CHILD)}", 0, "1.0.0",
                                         "UPDATE_AVAILABLE", "1.1.0", None),
    "absent": (_listing(_OTHER), 0, "1.0.0", "NO_UPDATE_OFFERED", None, None),
    "empty": (f"{_EMPTY}\n", 0, "1.0.0", "NO_UPDATE_OFFERED", None, None),
    # A real filtered `winget upgrade` without a match (winget 1.30.320, captured 2026-12-22), byte for byte.
    "empty with the no-match exit": (f"{_EMPTY}\r\n", 0x8A150014, "1.0.0", "NO_UPDATE_OFFERED", None, None),
    "no installed version, offered": (_listing(_CHILD), 0, None, "UNKNOWN", None, None),
    "no installed version, absent": (_listing(_OTHER), 0, None, "UNKNOWN", None, None),
    "absent beside withheld packages": (
        _listing(_OTHER) + "1 package(s) have pins that prevent upgrade. Use the 'winget pin' command.\n", 0, "1.0.0",
        "UNKNOWN", None, "incomplete"),
    "another installation": (_listing(("Child", "Vendor.Child", "0.9.0", "1.1.0")), 0, "1.0.0", "UNKNOWN", None,
                             "the probe read 1.0.0"),
    "winget cannot tell the version": (_listing(("Child", "Vendor.Child", "Unknown", "1.1.0")), 0, "1.0.0",
                                       "UNKNOWN", None, "cannot be matched"),
    "not newer": (_listing(("Child", "Vendor.Child", "1.0.0", "1.0.0")), 0, "1.0.0", "UNKNOWN", None, "not newer"),
    "listed twice": (_listing(_CHILD, _CHILD), 0, "1.0.0", "UNKNOWN", None, "ambiguous"),
}
_UNUSABLE = {
    # case: (text, exit code, started, status, part of the error)
    "non-zero exit with a complete table": (_listing(_OTHER), 1, True, ad.STATUS_MANAGER_FAILED, "exited 1"),
    "non-zero exit with the empty notice": (f"{_EMPTY}\n", 1, True, ad.STATUS_MANAGER_FAILED, "exited 1"),
    "no-match exit beside rows": (_listing(_OTHER), 0x8A150014, True, ad.STATUS_MANAGER_FAILED, "exited 2316632084"),
    "no-match exit with another message": (f"Failed when searching source: winget\n{_EMPTY}\n", 0x8A150014, True,
                                           ad.STATUS_MANAGER_FAILED, "exited 2316632084"),
    "not started": ("binary not found: winget", -1, False, ad.STATUS_MANAGER_FAILED, "binary not found"),
    "cut before the count": (_table(_OTHER), 0, True, ad.STATUS_PARSE_FAILED, "ends without"),
    "fewer rows than counted": (_table(_OTHER) + _COUNT.format(2), 0, True, ad.STATUS_PARSE_FAILED, "counts 2"),
    "truncated id": (_listing(("Child", "Vendor.Ch…", "1.0.0", "1.1.0")), 0, True, ad.STATUS_PARSE_FAILED, "truncated"),
    "shifted row": (_listing(_OTHER).replace("Other App", "Other Ap"), 0, True, ad.STATUS_PARSE_FAILED, "does not fit"),
    "a source did not answer": ("Failed when searching source: winget\n" + _listing(_OTHER), 0, True,
                                ad.STATUS_PARSE_FAILED, "unrecognised line"),
    "no output": ("", 0, True, ad.STATUS_PARSE_FAILED, "ends without"),
}


@pytest.mark.parametrize("case", list(_OFFERS))
def test_a_valid_listing_yields_an_offer_an_absence_or_a_stated_unknown(case, tmp_path, monkeypatch):
    """Catches absence read as equality, and an offer or absence stated without a matching installation.

    The listing is asked once and shared, then served from the cache; a v1
    entry (stored unvalidated) is never read.
    """
    text, rc, installed, outcome, latest, error = _OFFERS[case]
    calls = _winget(monkeypatch, text, rc)
    ResponseCache(tmp_path).put("winget:upgrade:v1", {"Vendor.Child": {"version": "1.0.0", "available": "9.9.9"}})
    for _run in range(2):
        adapter = ad.WingetAdapter(ResponseCache(tmp_path))
        for _row in range(2):
            result = adapter.lookup("Vendor.Child", installed)
            assert (ad.winget_offer(result.source_note), result.latest_version) == (outcome, latest)
            assert result.status == (ad.STATUS_OK if latest else ad.STATUS_SOURCE_UNAVAILABLE)
            assert (result.error is None) if error is None else (error in result.error)
    assert len(calls) == 1 and result.cache_age_seconds is not None


@pytest.mark.parametrize("case", list(_UNUSABLE))
def test_an_unusable_listing_is_a_failure_and_is_never_cached(case, tmp_path, monkeypatch):
    """Catches a failed or partial listing whose missing rows would read as "no offer" for a day."""
    text, rc, ran, status, error = _UNUSABLE[case]
    calls = _winget(monkeypatch, text, rc, ran)
    for _run in range(2):
        result = ad.WingetAdapter(ResponseCache(tmp_path)).lookup("Vendor.Child", "1.0.0")
        assert (result.status, result.latest_version) == (status, None) and error in result.error
        assert ad.winget_offer(result.source_note) == "UNKNOWN"
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("answer", "status", "comparison", "error", "cell"),
    [
        ((_listing(_OTHER), 0), "source-unavailable", "unknown", None, "? (NO_UPDATE_OFFERED)"),
        ((_listing(_CHILD), 0), "ok", "behind", None, "BEHIND (UPDATE_AVAILABLE)"),
        ((_listing(("Child", "Vendor.Child", "1.0.0.2", "1.0.0.3")), 0), "ok", "incomparable", None,
         "n/c (UPDATE_AVAILABLE)"),
        (("network down", 1), "manager-failed", "unknown", "exited 1", "? (UNKNOWN: mgr blind)"),
    ],
    ids=["no-offer", "offer", "offer-below-the-probes-precision", "failed"],
)
def test_a_winget_answer_reaches_only_the_rows_that_ask_winget(
    good_doc, manifest_factory, tmp_path, monkeypatch, answer, status, comparison, error, cell
):
    """A winget failure stays with winget lookups; children of the winget row asked elsewhere keep their answer.

    Catches the ancestry cascade (npm and GitHub rows never asked), a valid
    absence counted as an error or incomplete, and a false equality.
    """
    from os_organism.Epoptis.dependency_reporting import (
        capabilities,
        probes,
        runtimes,
        worlds,
    )
    from os_organism.Epoptis.dependency_reporting.render import render_markdown

    def child(argv, timeout=0, envelope=None):  # noqa: ARG001
        if argv[:2] == ["winget", "upgrade"]:
            return True, *answer
        if "view" in argv:
            return True, json.dumps({"dist-tags": {"latest": "1.2.0"}}), 0
        return False, f"binary not found: {argv[0]}", -1

    for module in (probes, ad, worlds, capabilities, runtimes):
        if getattr(module, "run_argv", None) is not None:
            monkeypatch.setattr(module, "run_argv", child)
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "version.txt").write_text("1.0.0\n", encoding="utf-8")
    manager, row = good_doc["dependencies"]
    row["version_check"] = {"strategy": "file_read", "path": "%OS_ORGANISM_OS_ROOT%/version.txt",
                            "regex": r"^(\d+\.\d+\.\d+)"}
    manager["id"] = row["manager_ref"] = "winget"
    good_doc["dependencies"] = [
        manager, row, {**row, "id": "by-npm", "manager_ref": "child", "latest_source": "npm:pkg"},
        {**row, "id": "by-github", "latest_source": "github:o/r"}]
    adapters = ad.AdapterSet.build(ResponseCache(tmp_path / "cache"))
    monkeypatch.setattr(adapters.github, "lookup",
                        lambda _repo: ad.UpstreamResult(latest_version="1.0.0", status=ad.STATUS_OK))
    report = generate_report(manifest_path=manifest_factory(good_doc), repo_root=repo, adapters=adapters,
                             cache_dir=tmp_path / "cache", world_observer=NullWorldObserver())
    rows = {o["id"]: o for o in report["observations"]}
    assert (rows["by-npm"]["comparison_upstream"], rows["by-github"]["comparison_upstream"]) == ("behind", "equal")
    held = rows["child"]
    assert (held["installed_version"], held["observation_status"], held["comparison_upstream"]) == (
        "1.0.0", status, comparison)
    assert report["run"]["manager_failed_rows"] == (["child"] if error else [])
    errors = [e for e in report["coverage"]["discovery_errors"] if e.startswith(("child", "by-", "winget"))]
    assert len(errors) == (1 if error else 0) and all(error in e for e in errors)
    text = render_markdown(report)
    assert f"| {cell} |" in next(line for line in text.splitlines() if line.startswith("| `child` |"))
    incomplete = text.partition("### Incomplete observations")[2].partition("\n## ")[0]
    assert ("`child`" in incomplete) is bool(error)


# --------------------------------------------------------------------------
# Rust rows through the real reporter path
# --------------------------------------------------------------------------

_CARGO_FILES = {
    "Cargo.toml": (
        '[package]\nname = "demo"\nversion = "0.0.0"\n\n[dependencies]\nserde = "1.0.229"\ntoml = "1.2.1"\n'
        'local = { path = "../local" }\n'
    ),
    "Cargo.lock": (
        'version = 4\n\n[[package]]\nname = "demo"\nversion = "0.0.0"\ndependencies = ["serde"]\n\n'
        '[[package]]\nname = "serde"\nversion = "1.0.229"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
        f'checksum = "{"a" * 64}"\n\n'
        '[[package]]\nname = "toml"\nversion = "1.2.1+spec-1.1.0"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
        f'checksum = "{"b" * 64}"\n'
    ),
    "rust-toolchain.toml": '[toolchain]\nchannel = "1.100.0"\n',
}


def _index(*entries: tuple[str, bool]) -> str:
    return "\n".join(json.dumps({"name": "x", "vers": v, "yanked": y, "deps": []}) for v, y in entries) + "\n"


# Recorded-shape responses (sparse index: newline JSON; API: {"version": {...}}).
# The toml crate's index is unreachable on purpose: one failed lookup.
_RESPONSES = {
    "https://index.crates.io/se/rd/serde": _index(
        ("1.0.228", False), ("1.0.229", False), ("1.0.230", True), ("1.1.0-rc.1", False)
    ),
    "https://crates.io/api/v1/crates/serde/1.0.229": json.dumps({"version": {"license": "MIT OR Apache-2.0"}}),
    "https://index.crates.io/ca/rg/cargo-fixture-tool": _index(
        ("0.9.0", True), ("0.9.1", False), ("0.10.0-alpha.1", False)
    ),
    "https://crates.io/api/v1/crates/cargo-fixture-tool/0.9.0": json.dumps({"version": {"license": "Apache-2.0"}}),
}


class _Recorded:
    """Answers only from the recorded responses and logs every URL asked. No network."""

    def __init__(self, responses: dict[str, str]):
        self.responses = responses
        self.asked: list[str] = []

    def __call__(self, url: str):
        self.asked.append(url)
        if url in self.responses:
            return self.responses[url], None, 200
        return None, "URLError: offline (recorded fixture)", None


def _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, *, world_id="cargo-world-fixture", files=None):
    """One cargo-world row and one cargo-tool row through the real dispatch, recorded responses, no binary."""
    from os_organism.Epoptis.dependency_reporting import (
        capabilities,
        probes,
        runtimes,
        worlds,
    )

    def no_binary(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
        return (False, f"binary not found: {argv[0]}", None)

    for module in (probes, ad, worlds, capabilities, runtimes):
        if getattr(module, "run_argv", None) is not None:
            monkeypatch.setattr(module, "run_argv", no_binary)
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "tool-version.txt").write_text("cargo-fixture-tool 0.9.0\n", encoding="utf-8")
    if files is not None:
        (repo / "proj").mkdir()
        for name, text in files.items():
            (repo / "proj" / name).write_text(text, encoding="utf-8")

    good_doc["meta"]["classes"] += ["cargo-world", "cargo-tool"]
    good_doc["meta"]["acquisition_kinds"] += ["cargo"]
    mgr, child = good_doc["dependencies"]
    check = {"strategy": "cli_regex", "bin": "rustc", "args": ["--version"], "regex": r"^rustc (\d+\.\d+\.\d+)"}
    world = {**child, "id": world_id, "class": "cargo-world", "manager_ref": "mgr", "acquisition_kind": "cargo",
             "install_location": "%OS_ORGANISM_OS_ROOT%/proj", "version_check": check, "latest_source": None,
             "version_scheme": "none"}
    tool_check = {"strategy": "file_read", "path": "%OS_ORGANISM_OS_ROOT%/tool-version.txt",
                  "regex": r"^cargo-fixture-tool (\d+\.\d+\.\d+)"}
    tool = {**child, "id": "cargo-fixture-tool", "class": "cargo-tool", "manager_ref": "mgr",
            "acquisition_kind": "cargo", "version_check": tool_check, "latest_source": "crates-io:cargo-fixture-tool"}
    good_doc["dependencies"] = [mgr, world, tool]
    cache = ResponseCache(tmp_path / "cache")
    recorded = _Recorded(_RESPONSES)
    adapters = ad.AdapterSet.build(cache)
    adapters.crates = ad.CratesIoAdapter(cache, fetch=recorded, sleep=lambda _s: None)
    adapters.rust_dist = ad.RustDistAdapter(cache, fetch=recorded)
    report = generate_report(manifest_path=manifest_factory(good_doc), repo_root=repo, adapters=adapters,
                             cache_dir=tmp_path / "cache", world_observer=NullWorldObserver())
    return report, {o["id"]: o for o in report["observations"]}, recorded


def test_cargo_world_crates_and_tool_facts_each_stand_alone(good_doc, manifest_factory, tmp_path, monkeypatch):
    """Per crate: locked vs latest, license, yanked; a failed lookup marks only its own entry."""
    report, rows, recorded = _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, files=_CARGO_FILES)
    world = rows["cargo-world-fixture"]
    cargo = world["cargo_state"]

    assert (cargo["applicability"], cargo["fault"], cargo["cache_population"]) == ("applicable", None, None)
    assert cargo["state"]["origin"]["kind"] == "dev-checkout"
    assert world["world_state"] is None and world["comparison_upstream"] == "manager-delegated"
    crates = {c["name"]: c for c in cargo["crates"]}
    serde, toml, local = crates["serde"], crates["toml"], crates["local"]
    # the prerelease 1.1.0-rc.1 and the yanked 1.0.230 are never the answer
    assert (serde["locked"], serde["latest"], serde["comparison"], serde["status"]) == (
        "1.0.229", "1.0.229", "equal", "ok"
    )
    assert serde["prereleases_seen"] == ["1.1.0-rc.1"]
    assert (serde["license"], serde["yanked"]) == ("MIT OR Apache-2.0", False)
    assert (toml["status"], toml["comparison"], toml["locked"]) == ("unknown", "unknown", "1.2.1+spec-1.1.0")
    assert "offline" in toml["reason"]
    assert (local["status"], local["locked"]) == ("not-applicable", None)
    assert local["requirement"] is None, "the key stays, the missing version is not invented"
    errors = report["coverage"]["discovery_errors"]
    assert [e for e in errors if e.startswith("cargo-world-fixture")] == [
        f"cargo-world-fixture → toml: upstream not observed — {toml['reason']}"
    ]

    tool = rows["cargo-fixture-tool"]
    assert (tool["installed_version"], tool["latest_observed_version"]) == ("0.9.0", "0.9.1")
    assert (tool["comparison_upstream"], tool["observation_status"]) == ("behind", ad.STATUS_OK)
    # yanked and license are carried as facts and change nothing above
    assert tool["crate_facts"] == {"version": "0.9.0", "license": "Apache-2.0", "yanked": True, "reason": None}
    assert tool["prereleases_seen"] == ["0.10.0-alpha.1"]
    assert rows["mgr"]["crate_facts"] is None and world["crate_facts"] is None
    assert not any(u.startswith("https://index.crates.io/lo") for u in recorded.asked), "a path crate is never asked"


@pytest.mark.parametrize(
    ("files", "applicability", "fault_file", "reason_part", "is_discovery_error"),
    [
        (None, "not-applicable", None, "is absent in the observed root", False),
        ({k: v for k, v in _CARGO_FILES.items() if k != "Cargo.lock"}, "applicable", "Cargo.lock",
         "file not found", True),
        ({**_CARGO_FILES, "rust-toolchain.toml": "channel = 1\n"}, "applicable", "rust-toolchain.toml",
         "no [toolchain] table", True),
    ],
)
def test_an_unreadable_cargo_world_is_stated_never_an_empty_world(
    good_doc, manifest_factory, tmp_path, monkeypatch, files, applicability, fault_file, reason_part,
    is_discovery_error,
):
    report, rows, _ = _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, files=files)
    cargo = rows["cargo-world-fixture"]["cargo_state"]

    assert cargo["applicability"] == applicability and cargo["state"] is None
    assert reason_part in cargo["reason"]
    if fault_file is None:
        assert cargo["fault"] is None
    else:
        # The shape and exclusions observer/src/collector/report.rs enforces.
        assert set(cargo["fault"]) == {"file", "reason"} and cargo["fault"]["file"] == fault_file
        assert reason_part in cargo["fault"]["reason"]
        assert cargo["cache_population"] is None and cargo["crates"] is None
    errors = [e for e in report["coverage"]["discovery_errors"] if e.startswith("cargo-world-fixture: Cargo project")]
    assert bool(errors) is is_discovery_error


@pytest.mark.parametrize("cached", [True, False])
def test_seed_cache_population_is_file_existence_or_unknown(good_doc, manifest_factory, tmp_path, monkeypatch, cached):
    if cached:
        index = tmp_path / "home" / ".cargo" / "registry" / "cache" / "index.crates.io-1949cf8c6b5b557f"
        index.mkdir(parents=True)
        (index / "toml-1.2.1+spec-1.1.0.crate").write_bytes(b"not hashed")
    _, rows, recorded = _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, world_id="cargo-world-seed",
                                     files=_CARGO_FILES)
    population = rows["cargo-world-seed"]["cargo_state"]["cache_population"]

    # The seed is never compared with upstream: no crates block, and the only
    # registry requests of the whole run are the tool row's own.
    assert rows["cargo-world-seed"]["cargo_state"]["crates"] is None
    assert recorded.asked and all("cargo-fixture-tool" in url for url in recorded.asked)

    assert (population["locked_crates_io"], population["not_looked_up"]) == (2, 1)
    if cached:
        assert population["status"] == "observed"
        assert (population["present"], population["absent"]) == (1, 1)
        assert population["absent_packages"] == ["serde 1.0.229"]
    else:
        assert population["status"] == "unknown" and "no crates.io registry cache" in population["reason"]
        assert population["present"] is None and population["absent_packages"] is None


# --------------------------------------------------------------------------
# crates.io and rust-dist adapters (recorded responses, no network)
# --------------------------------------------------------------------------


def test_crate_latest_skips_prereleases_and_yanked_and_orders_build_metadata_and_zero_x():
    versions = [
        {"vers": "1.2.1+spec-1.1.0", "yanked": False},
        {"vers": "1.2.2+spec-1.1.0", "yanked": False},
        {"vers": "1.3.0+spec-1.1.0", "yanked": True},
        {"vers": "2.0.0-beta.1", "yanked": False},
        {"vers": "not-a-version", "yanked": False},
    ]
    assert ad.choose_crate_latest(versions) == ("1.2.2+spec-1.1.0", ["2.0.0-beta.1"], 5)
    zero_x = [{"vers": v, "yanked": False} for v in ("0.9.152", "0.10.0", "0.9.99")]
    assert ad.choose_crate_latest(zero_x)[0] == "0.10.0"
    assert ad.choose_crate_latest([{"vers": "1.0.0", "yanked": True}])[0] is None
    assert [ad.sparse_index_path(n) for n in ("a", "ab", "abc", "Serde")] == ["1/a", "2/ab", "3/a/abc", "se/rd/serde"]


def test_crates_api_is_paced_and_cached(tmp_path, monkeypatch):
    """At most one API request per second; a second run inside the TTL asks nothing."""
    monkeypatch.setattr(ad.CratesIoAdapter, "_last_api_call", 0.0)
    ticks = iter([100.0, 100.0, 100.2, 100.2])
    slept: list[float] = []
    recorded = _Recorded({
        "https://crates.io/api/v1/crates/a-crate/1.0.0": json.dumps({"version": {"license": "MIT"}}),
        "https://crates.io/api/v1/crates/a-crate/1.0.1%2Bmeta": json.dumps({"version": {"license": "ISC"}}),
    })
    adapter = ad.CratesIoAdapter(ResponseCache(tmp_path), fetch=recorded, sleep=slept.append, clock=lambda: next(ticks))

    assert adapter.version_license("a-crate", "1.0.0") == ("MIT", None)
    assert adapter.version_license("a-crate", "1.0.1+meta") == ("ISC", None)
    assert slept == [pytest.approx(0.8)]
    assert adapter.version_license("a-crate", "1.0.0") == ("MIT", None)
    assert len(recorded.asked) == 2


def test_rust_dist_reads_the_stable_channel_manifest(tmp_path):
    manifest = 'manifest-version = "2"\ndate = "2026-11-12"\n[pkg.rust]\nversion = "1.100.0 (0ef1bc386 2026-11-09)"\n'
    recorded = _Recorded({"https://static.rust-lang.org/dist/channel-rust-stable.toml": manifest})
    result = ad.RustDistAdapter(ResponseCache(tmp_path), fetch=recorded).lookup("stable")
    assert (result.status, result.latest_version, result.latest_release_date) == (ad.STATUS_OK, "1.100.0", "2026-11-12")
    broken = ad.RustDistAdapter(ResponseCache(tmp_path / "b"), fetch=_Recorded({})).lookup("stable")
    assert broken.status == ad.STATUS_SOURCE_UNAVAILABLE and broken.latest_version is None
