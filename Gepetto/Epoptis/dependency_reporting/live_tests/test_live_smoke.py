# ---
# Header_Standard: "V1.4"
# Title: "Live ProArt Smoke Test"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.LiveTests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One live run against the real host proving the report succeeds, that all three worlds are observed with three checks each, and that all nineteen fingerprinted surfaces are byte-identical before and after."
# DocID: "38fd44ad0a429d41771558ecd18ed8d6"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""The live smoke.

A dependency reporter is exactly the kind of tool that could quietly mutate the
thing it observes — a stray ``uv sync``, a ``winget upgrade`` without
``--dry-run``, a lockfile touched by a resolver. This test asserts the opposite
by fingerprinting the machine before and after a full run.

It is marked ``live`` so the offline suite stays offline; run it explicitly.

BL-138 AP-X-3-FIX (F138-11) moved it here from ``../tests/``. Nothing about
the test changed: the move is what lets the offline directory be claimed by a
single catalog selector, since a directory member cannot exclude a file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting.adapters import STATUS_OK
from Gepetto.Epoptis.dependency_reporting.report import generate_report, write_report
from Gepetto.Epoptis.dependency_reporting.tests.fingerprint import (
    REPO_ROOT,
    drift,
    fingerprint,
)
from Gepetto.Epoptis.dependency_reporting.worlds import WORLD_CHECKS


@pytest.mark.live
def test_live_run_succeeds_and_mutates_nothing(tmp_path):
    before = fingerprint()

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")

    after = fingerprint()

    moved = drift(before, after)
    assert not moved, f"live run mutated machine state: {moved}"

    assert report["run"]["status"] == "SUCCESS"
    # 11 since BL-133 AP-4.7 WO-2 retired the `powershell-5-1` row with the
    # dual-edition matrix it governed. A floor, not an equality: it catches a
    # manifest that silently lost rows, and an addition never trips it.
    assert report["run"]["row_count"] >= 11
    assert all(o["observed_at"] for o in report["observations"])

    blob = json.dumps(report)
    for term in ("update_required", "recommended_version", "should_upgrade"):
        assert term not in blob

    # Evidence artefact for the report, written outside the repo.
    (tmp_path / "smoke_fingerprint.json").write_text(
        json.dumps({"before": before, "after": after}, indent=2), encoding="utf-8"
    )


@pytest.mark.live
def test_live_run_observes_both_worlds_with_three_checks_each(tmp_path):
    """The AP-4c shape: a world is three observations, not one echoed pin."""
    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    worlds = [o for o in report["observations"] if o["world_state"]]
    assert {o["id"] for o in worlds} == {"uv-world-root", "uv-world-device-agents", "uv-world-assessment"}

    for obs in worlds:
        state = obs["world_state"]
        names = [state[k]["check"] for k in ("lock_currency", "environment", "interpreter_conformity")]
        assert names == list(WORLD_CHECKS)

        # The projection has to name the groups it ran against, or "expected"
        # is a number with no stated scope.
        assert state["projection_groups"], obs["id"]

        # The reading that feeds comparison_declared must come from the
        # environment, never from the file the constraint is read out of.
        pin_source = state["interpreter_conformity"]["evidence"]["declared_pin_source"]
        interpreter = state["interpreter_conformity"]["evidence"]["environment_interpreter_source"]
        assert pin_source.endswith(".python-version")
        assert interpreter and interpreter != pin_source

    root = next(o for o in worlds if o["id"] == "uv-world-root")
    assert root["world_state"]["environment"]["evidence"]["expected_count"] > 0
    assert root["world_state"]["lock_currency"]["verdict"] == "conforms"


@pytest.mark.live
def test_live_run_observes_the_declared_packages_upstream(tmp_path):
    """The AP-4d axis against the real index, with the boundary held.

    Uses the shared cache directory rather than a per-test one: the point of the
    24-hour floor is that a manually triggered reporter does not become a polling
    client, and a test that bypassed it would be the first thing to break that.
    """
    report = generate_report(repo_root=REPO_ROOT)
    worlds = {o["id"]: o for o in report["observations"] if o["direct_declarations"] is not None}
    assert set(worlds) == {"uv-world-root", "uv-world-device-agents", "uv-world-assessment"}
    # 24 -> 27 at BL-161 AP-2: the DT2 provisioning superset adds `hypothesis`,
    # `z3-solver` and `ifbench` to the `assessment` group. `ifevalcode` adds none --
    # it is an extra on the `inspect-evals` declaration that was already there.
    # 27 -> 20 at BL-147 AP-1b: that group left the root and became the Assessment
    # world, which declares 18 (its seven, the eight root runtime names, three dev).
    assert len(worlds["uv-world-root"]["direct_declarations"]) == 20
    assert len(worlds["uv-world-device-agents"]["direct_declarations"]) == 7
    assert len(worlds["uv-world-assessment"]["direct_declarations"]) == 18

    for observation in worlds.values():
        for declaration in observation["direct_declarations"]:
            assert declaration["version_scheme"] == "pep440"
            # An unknown must always name its reason; anything else must have
            # actually been answered by the index.
            if declaration["comparison_upstream"] == "unknown":
                assert declaration["observation_status"] != "ok", declaration["name"]
                assert declaration["upstream_error"], declaration["name"]
            else:
                assert declaration["observation_status"] == "ok", declaration["name"]
                assert declaration["latest_observed_version"], declaration["name"]
            # A prerelease must never become the answer.
            assert declaration["latest_observed_version"] not in declaration["prereleases_seen"]

            # AP-4d-ADD: liveness facts, and only facts.
            liveness = declaration["upstream_liveness"]
            if declaration["observation_status"] == "ok":
                assert liveness is not None, declaration["name"]
                assert set(liveness) == {
                    "latest_release_date",
                    "recent_release_dates",
                    "deprecation_signals",
                }
                # Never an empty list presented as "no releases".
                assert liveness["recent_release_dates"] != []
                for signal in liveness["deprecation_signals"]:
                    assert signal["kind"] in ("project-status", "yanked-release")

    # The worlds themselves are still delegated: pep440 is for packages only.
    for observation in worlds.values():
        assert observation["version_scheme"] == "none"
        assert observation["comparison_upstream"] == "manager-delegated"


@pytest.mark.live
def test_live_run_writes_both_views(tmp_path):
    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    reports_dir = tmp_path / "reports"
    written = write_report(report, reports_dir)
    assert set(written) == {"latest_json", "latest_md"}
    assert written["latest_json"].is_file()
    assert written["latest_md"].is_file()
    # Exactly two artifacts. The timestamped series was removed in AP-4d-ADD.
    assert sorted(p.name for p in reports_dir.iterdir()) == ["latest.json", "latest.md"]

    md = written["latest_md"].read_text(encoding="utf-8")
    first = md.splitlines()[0]
    assert first.startswith("**Generated:**")
    assert "Regenerate before acting on it." in first
    # The retired self-updating age claim must not come back.
    assert "This view is" not in md
    assert "minutes old" not in md

    # What is asserted is the SPLIT, not a particular verdict. `caddy` was the
    # one `unmanaged-finding` row until BL-132 AP-2 put it under winget, and
    # the old form of this line hard-coded that answer -- so it kept passing
    # only for as long as the finding existed, and became a red live smoke the
    # moment the repository fixed the thing it was watching. Derived from the
    # report, it stays true either way and still fails if the section vanishes.
    findings = [
        o for o in report["observations"]
        if o.get("unmanaged_reason") == "unmanaged-finding"
    ]
    factual = [
        o for o in report["observations"]
        if o.get("unmanaged_reason")
        and o.get("unmanaged_reason") != "unmanaged-finding"
    ]
    assert "## Unmanaged rows" in md
    assert ("### Findings —" in md) == bool(findings)
    assert ("### Facts —" in md) == bool(factual)
    assert "Dependency tree" in md
    assert "uv world state" in md
    assert "lossy view" in md
    assert "Direct declarations — upstream axis" in md

    # Every unknown in the rendered view carries its reason inline.
    for line in md.splitlines():
        if line.startswith("| `") and "| ? " in line:
            assert "(" in line.split("| ? ")[1], f"bare unknown with no status: {line}"


@pytest.mark.live
def test_launcher_is_present_and_uses_no_uv():
    """The launcher is the canonical entry point; uv must not be in it."""
    launcher = Path(__file__).resolve().parent.parent / "Invoke-DependencyReport.ps1"
    assert launcher.is_file()
    text = launcher.read_text(encoding="utf-8")
    body = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#") and "uv run" not in line
    )
    # `uv` appears in the prose explaining why it is absent; it must not appear
    # as a command in anything the shell would execute.
    assert "& uv" not in body
    assert "uv.exe" not in body
    assert ".venv\\Scripts\\python.exe" in text or "'Scripts\\python.exe'" in text


# --------------------------------------------------------------------------
# runtime context (BL-133 AP-1): governed interpreters, host inventory, and the
# capabilities read out of them -- proven against the real host.
#
# These arrived here rather than beside their offline counterparts in
# `test_runtime_context.py` because a module that mixes live and offline tests can
# only be a catalog member at node granularity (BL-129 D22-b). This module is
# wholly live and named nowhere in the catalog, which is exactly where a live test
# belongs: it can never enter a gate by accident.
# --------------------------------------------------------------------------

@pytest.mark.live
def test_live_report_carries_the_runtime_context_block(tmp_path):

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    context = report["runtime_context"]

    worlds = {r["world_id"] for r in context["governed_runtimes"]}
    assert worlds == {"root", "device-agents", "assessment"}
    for runtime in context["governed_runtimes"]:
        assert runtime["observation_status"] == STATUS_OK
        assert runtime["interpreter_version"]
        assert runtime["is_virtual_environment"] is True

    sqlite = [c for c in context["embedded_capabilities"] if c["capability_id"] == "sqlite"][0]
    assert sqlite["management_class"] == "runtime-bundled"
    assert sqlite["evidence"]["status"] == "positive"
    assert sqlite["evidence"]["declared_floor"] == "3.35.0"
    assert {r["world_id"] for r in sqlite["runtime_observations"]} == worlds
    for reading in sqlite["runtime_observations"]:
        assert reading["observation_status"] == STATUS_OK
        assert reading["version"]
        assert reading["bundled_with_runtime"] is True
        assert reading["contract_conformity"] == "conforms"

    # The host row is categorised and CHECKED, and the check is asserted rather
    # than its outcome — and since BL-133 AP-2 that outcome no longer depends on
    # the launcher. The manifest used to declare a bare `python`, so the row
    # observed whichever interpreter led PATH: the Winget one under the reporter's
    # own launcher, the root world's under a wrapper that puts .venv\\Scripts
    # first. The declaration is now an absolute token path, so these assertions
    # hold under every invocation context — run this module through lane-exec and
    # it must still pass. That equivalence IS the repair.
    host = context["host_inventory"][0]
    assert host["row_id"] == "python"
    assert host["category"] == "host-bootstrap-inventory"
    assert host["probe_binary_resolution"] == "absolute path from the declaration"
    assert host["is_governed_runtime"] is False
    assert host["conflicting_sources"] == []
    located = Path(host["resolved_probe_binary"]).resolve()
    assert located not in {Path(p).resolve() for p in host["governed_interpreter_paths"]}


@pytest.mark.live
def test_the_pre_existing_report_shape_is_unchanged(tmp_path):
    """Additive means additive: every key an earlier consumer read is still there."""
    from Gepetto.Epoptis.dependency_reporting.manifest import load_manifest
    from Gepetto.Epoptis.dependency_reporting.report import MODULE_DIR

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")

    # `watchlist` joined `runtime_context` as an additive top-level key
    # (BL-133 AP-4.6). The assertion stays exact on purpose: additive means a
    # key may APPEAR here, and this line is where that has to be stated out
    # loud. What it forbids is a key silently going away.
    assert set(report) == {"run", "observations", "coverage", "runtime_context", "watchlist"}
    assert {
        "bl", "ap", "generated_at", "manifest_path", "repo_root_token", "host", "python", "status",
        "row_count", "observation_status_counts", "manager_failed_rows", "world_checks",
        "direct_declaration_counts",
    } <= set(report["run"])
    assert set(report["coverage"]) == {
        "covered_surfaces", "explicitly_deferred", "unresolved_discoveries", "discovery_errors",
        "conflicting_sources",
    }

    manifest = load_manifest(MODULE_DIR / "dependency_manifest.yaml")
    assert [o["id"] for o in report["observations"]] == [r["id"] for r in manifest.rows]
    assert report["run"]["row_count"] == len(manifest.rows)


@pytest.mark.live
def test_the_governed_runtimes_are_asked_not_the_host(tmp_path):
    """The reason the split exists, proven on this host.

    Both interpreters report the same Python version here. If they also bundled
    the same SQLite this test would prove nothing, so it asserts the mechanism —
    the reading's origin is the governed interpreter's own standard library, not
    the host's — rather than asserting a difference that may not hold forever.
    """

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    context = report["runtime_context"]
    prefixes = {
        r["world_id"]: Path(r["base_prefix"]) for r in context["governed_runtimes"] if r["base_prefix"]
    }
    sqlite = [c for c in context["embedded_capabilities"] if c["capability_id"] == "sqlite"][0]

    for reading in sqlite["runtime_observations"]:
        origin = Path(reading["module_origin"])
        assert prefixes[reading["world_id"]] in origin.parents
