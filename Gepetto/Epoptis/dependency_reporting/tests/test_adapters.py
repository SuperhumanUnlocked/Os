"""Adapter behaviour under failure. Every test here runs offline."""

from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import adapters as ad
from Gepetto.Epoptis.dependency_reporting.cache import ResponseCache
from Gepetto.Epoptis.dependency_reporting.report import (
    ObservationInvariantError,
    _enforce_status_invariant,
    generate_report,
    write_report,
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
                    "version_scheme", "world_state", "cargo_state"}


class _Disconnected(ad.AdapterSet):
    """Every upstream lookup fails the way a disconnected machine fails."""

    def lookup(self, row, installed, roots):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")

    def lookup_package(self, package, installed=None):  # noqa: D102, ARG002
        return ad.UpstreamResult(status=ad.STATUS_SOURCE_UNAVAILABLE, error="offline: name resolution failed")


def _synthetic_offline_report(good_doc, manifest_factory, tmp_path, monkeypatch) -> dict:
    """The fixture manifest observed on an empty dev checkout, with no host binary to spawn."""
    from Gepetto.Epoptis.dependency_reporting import (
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
    doc = _one_row(good_doc, path="%GEPETTO_OS_ROOT%/probe.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
    obs = _observe_one(doc, manifest_factory, tmp_path, _StubOk)
    assert obs["observation_status"] == "parse-failed"
    assert obs["comparison_upstream"] == "unknown"
    assert "did not match output" in obs["installed_probe_error"]


def _rule_status_source_unavailable_when_the_version_source_is_missing(good_doc, manifest_factory, tmp_path):
    """Nothing to read: the source itself is not there."""
    doc = _one_row(good_doc, path="%GEPETTO_OS_ROOT%/absent.txt", regex=r"^(\d+\.\d+\.\d+)\s*$")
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
# BL-183 AP-5: Rust rows through the real reporter path
# --------------------------------------------------------------------------

_CARGO_FILES = {
    "Cargo.toml": '[package]\nname = "demo"\nversion = "0.0.0"\n\n[dependencies]\nserde = "1.0.229"\n',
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


def _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, *, world_id="cargo-world-fixture", files=None):
    """One cargo-world row and one cargo-tool row, observed with the real adapter dispatch and no binary."""
    from Gepetto.Epoptis.dependency_reporting import (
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
    if files is not None:
        (repo / "proj").mkdir()
        for name, text in files.items():
            (repo / "proj" / name).write_text(text, encoding="utf-8")

    good_doc["meta"]["classes"] += ["cargo-world", "cargo-tool"]
    good_doc["meta"]["acquisition_kinds"] += ["cargo"]
    mgr, child = good_doc["dependencies"]
    check = {"strategy": "cli_regex", "bin": "rustc", "args": ["--version"], "regex": r"^rustc (\d+\.\d+\.\d+)"}
    world = {**child, "id": world_id, "class": "cargo-world", "manager_ref": "mgr", "acquisition_kind": "cargo",
             "install_location": "%GEPETTO_OS_ROOT%/proj", "version_check": check, "latest_source": None,
             "version_scheme": "none"}
    tool = {**child, "id": "cargo-fixture-tool", "class": "cargo-tool", "manager_ref": "mgr",
            "acquisition_kind": "cargo", "version_check": check, "latest_source": "crates-io:cargo-fixture-tool"}
    good_doc["dependencies"] = [mgr, world, tool]
    report = generate_report(manifest_path=manifest_factory(good_doc), repo_root=repo,
                             adapters=ad.AdapterSet.build(ResponseCache(tmp_path / "cache")),
                             cache_dir=tmp_path / "cache", world_observer=NullWorldObserver())
    return report, {o["id"]: o for o in report["observations"]}


def test_a_cargo_world_row_carries_cargo_state_and_tools_invent_no_upstream(
    good_doc, manifest_factory, tmp_path, monkeypatch
):
    report, rows = _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, files=_CARGO_FILES)
    world = rows["cargo-world-fixture"]
    cargo = world["cargo_state"]

    assert (cargo["applicability"], cargo["fault"], cargo["cache_population"]) == ("applicable", None, None)
    assert cargo["state"]["package_name"] == "demo"
    assert cargo["state"]["origin"]["kind"] == "dev-checkout"
    assert [d["name"] for d in cargo["state"]["direct"]] == ["serde"]
    assert world["world_state"] is None and world["comparison_upstream"] == "manager-delegated"
    assert all(rows[i]["cargo_state"] is None for i in ("mgr", "cargo-fixture-tool"))

    tool = rows["cargo-fixture-tool"]
    assert (tool["latest_observed_version"], tool["comparison_upstream"]) == (None, "unknown")
    assert tool["observation_status"] == ad.STATUS_SOURCE_UNAVAILABLE
    assert "no upstream channel yet" in tool["upstream_note"]
    assert tool["upstream_error"] is None
    assert not any(e.startswith(("cargo-fixture-tool", "cargo-world-fixture")) for e in report["coverage"]["discovery_errors"])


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
    report, rows = _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, files=files)
    cargo = rows["cargo-world-fixture"]["cargo_state"]

    assert cargo["applicability"] == applicability and cargo["state"] is None
    assert reason_part in cargo["reason"]
    assert (cargo["fault"] or {}).get("file") == fault_file
    errors = [e for e in report["coverage"]["discovery_errors"] if e.startswith("cargo-world-fixture: cargo world")]
    assert bool(errors) is is_discovery_error


@pytest.mark.parametrize("cached", [True, False])
def test_seed_cache_population_is_file_existence_or_unknown(good_doc, manifest_factory, tmp_path, monkeypatch, cached):
    if cached:
        index = tmp_path / "home" / ".cargo" / "registry" / "cache" / "index.crates.io-1949cf8c6b5b557f"
        index.mkdir(parents=True)
        (index / "toml-1.2.1+spec-1.1.0.crate").write_bytes(b"not hashed")
    _, rows = _rust_report(good_doc, manifest_factory, tmp_path, monkeypatch, world_id="cargo-world-seed",
                           files=_CARGO_FILES)
    population = rows["cargo-world-seed"]["cargo_state"]["cache_population"]

    assert (population["locked_crates_io"], population["not_looked_up"]) == (2, 1)
    if cached:
        assert population["status"] == "observed"
        assert (population["present"], population["absent"]) == (1, 1)
        assert population["absent_packages"] == ["serde 1.0.229"]
    else:
        assert population["status"] == "unknown" and "no crates.io registry cache" in population["reason"]
        assert population["present"] is None and population["absent_packages"] is None
