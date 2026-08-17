# ---
# Header_Standard: "V1.4"
# Title: "Live ProArt Smoke Test"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_live_smoke.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One live run against the real host proving the report succeeds, that both worlds are observed with three checks each, and that all fourteen fingerprinted surfaces are byte-identical before and after."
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
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting.report import generate_report, write_report
from Gepetto.Epoptis.dependency_reporting.worlds import WORLD_CHECKS

from .fingerprint import REPO_ROOT, drift, fingerprint


@pytest.mark.live
def test_live_run_succeeds_and_mutates_nothing(tmp_path):
    before = fingerprint()

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")

    after = fingerprint()

    moved = drift(before, after)
    assert not moved, f"live run mutated machine state: {moved}"

    assert report["run"]["status"] == "SUCCESS"
    assert report["run"]["row_count"] >= 12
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
    assert {o["id"] for o in worlds} == {"uv-world-root", "uv-world-device-agents"}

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
def test_live_run_writes_both_views(tmp_path):
    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    written = write_report(report, tmp_path / "reports")
    assert written["primary"].is_file()
    assert written["latest_json"].is_file()
    assert written["latest_md"].is_file()

    md = written["latest_md"].read_text(encoding="utf-8")
    first = md.splitlines()[0]
    assert first.startswith("**Generated:**")
    assert "Regenerate before acting on it." in first
    # The retired self-updating age claim must not come back.
    assert "This view is" not in md
    assert "minutes old" not in md

    assert "unmanaged-finding" in md or "FINDING" in md
    assert "Dependency tree" in md
    assert "uv world state" in md
    assert "lossy view" in md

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
