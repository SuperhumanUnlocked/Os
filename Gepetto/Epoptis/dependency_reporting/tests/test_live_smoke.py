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
# Summary: "One live run against the real host proving the report succeeds and that environments, lockfiles, installations and PATH are byte-identical before and after."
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

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting.report import generate_report, write_report

REPO_ROOT = Path(__file__).resolve().parents[4]
MODULE_DIR = Path(__file__).resolve().parent.parent

# Files whose bytes must not move. Lockfiles and pins are the ones that would
# hurt; pyproject is included because a resolver that rewrote it would be the
# most damaging failure of all.
GUARDED_FILES = (
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    "Gepetto/EC/device_agents/pyproject.toml",
    "Gepetto/EC/device_agents/uv.lock",
    "Gepetto/EC/device_agents/.python-version",
)

GUARDED_VENVS = (
    ".venv/pyvenv.cfg",
    "Gepetto/EC/device_agents/.venv/pyvenv.cfg",
)

# Both worlds' package trees, listed rather than merely counted.
#
# This is not defensive padding. During the AP-4b build a bare `uv run` deleted
# roughly a third of the root world's site-packages while trying to reconcile a
# pin, and the fingerprint of the day reported NO DRIFT — because it watched
# pyvenv.cfg and Scripts, and uv removes Lib first. A guard that misses the
# thing that actually happened is worse than none, so the contents of both Lib
# trees are now part of the fingerprint.
GUARDED_SITE_PACKAGES = (
    ".venv/Lib/site-packages",
    "Gepetto/EC/device_agents/.venv/Lib/site-packages",
)


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _tree_listing(root: Path) -> str | None:
    """Hash of the sorted top-level entry names under a site-packages dir."""
    try:
        names = sorted(p.name for p in root.iterdir())
    except OSError:
        return None
    return hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()


def _installed_distributions() -> str:
    """A stable fingerprint of what is installed in the canonical venv."""
    import importlib.metadata as md

    names = sorted(f"{d.metadata['Name']}=={d.version}" for d in md.distributions() if d.metadata.get("Name"))
    return hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()


def _fingerprint() -> dict[str, str | None]:
    fp: dict[str, str | None] = {}
    for rel in GUARDED_FILES + GUARDED_VENVS:
        fp[rel] = _sha(REPO_ROOT / rel)
    for rel in GUARDED_SITE_PACKAGES:
        fp[f"__SITE__{rel}"] = _tree_listing(REPO_ROOT / rel)
    fp["__PATH__"] = hashlib.sha256(os.environ.get("PATH", "").encode("utf-8")).hexdigest()
    fp["__DISTRIBUTIONS__"] = _installed_distributions()
    for tool, argv in (("uv", ["uv", "--version"]), ("git", ["git", "--version"])):
        try:
            out = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
            fp[f"__TOOL__{tool}"] = (out.stdout or out.stderr).strip()
        except (OSError, subprocess.TimeoutExpired):
            fp[f"__TOOL__{tool}"] = None
    return fp


@pytest.mark.live
def test_live_run_succeeds_and_mutates_nothing(tmp_path):
    before = _fingerprint()

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")

    after = _fingerprint()

    drift = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
    assert not drift, f"live run mutated machine state: {drift}"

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
def test_live_run_writes_both_views(tmp_path):
    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    written = write_report(report, tmp_path / "reports")
    assert written["primary"].is_file()
    assert written["latest_json"].is_file()
    assert written["latest_md"].is_file()

    md = written["latest_md"].read_text(encoding="utf-8")
    assert md.splitlines()[0].startswith("**This view is ")
    assert "unmanaged-finding" in md or "FINDING" in md
    assert "Dependency tree" in md

    # Every unknown in the rendered view carries its reason inline.
    for line in md.splitlines():
        if line.startswith("| `") and "| ? " in line:
            assert "(" in line.split("| ? ")[1], f"bare unknown with no status: {line}"
