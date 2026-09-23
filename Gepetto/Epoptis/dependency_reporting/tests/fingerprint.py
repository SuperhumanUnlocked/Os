# ---
# Header_Standard: "V1.4"
# Title: "Machine State Fingerprint"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/fingerprint.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The 19-field fingerprint of everything a dependency reporter could damage, in one place so every test that claims non-interference measures the same nineteen things."
# DocID: "5c1e83b7ad2f40c6be91d47f0a3e6b28"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""The 19-field machine-state fingerprint.

Extracted from ``test_live_smoke`` so the live smoke and the drift-fixture run
measure the same nineteen things. A non-interference claim is only as good as
the fields it watches, and the whole point of the incident that produced this
list is that a fingerprint which watches the wrong fields reports NO DRIFT while
a third of an environment disappears.

The ``site-packages`` fields are the ones that were missing then. uv removes
``Lib`` before it touches ``Scripts`` or ``pyvenv.cfg``, so a fingerprint built
from the metadata files alone came back clean. All three worlds' ``site-packages``
listings are in the fingerprint now, and they stay in it. BL-147 AP-1b added the
Assessment world's three files, venv config and listing: 14 -> 19.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]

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
    "Gepetto/E3/assessment/pyproject.toml",
    "Gepetto/E3/assessment/uv.lock",
    "Gepetto/E3/assessment/.python-version",
)

GUARDED_VENVS = (
    ".venv/pyvenv.cfg",
    "Gepetto/EC/device_agents/.venv/pyvenv.cfg",
    "Gepetto/E3/assessment/.venv/pyvenv.cfg",
)

GUARDED_SITE_PACKAGES = (
    ".venv/Lib/site-packages",
    "Gepetto/EC/device_agents/.venv/Lib/site-packages",
    "Gepetto/E3/assessment/.venv/Lib/site-packages",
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


def fingerprint(repo_root: Path | None = None) -> dict[str, str | None]:
    root = repo_root or REPO_ROOT
    fp: dict[str, str | None] = {}
    for rel in GUARDED_FILES + GUARDED_VENVS:
        fp[rel] = _sha(root / rel)
    for rel in GUARDED_SITE_PACKAGES:
        fp[f"__SITE__{rel}"] = _tree_listing(root / rel)
    fp["__PATH__"] = hashlib.sha256(os.environ.get("PATH", "").encode("utf-8")).hexdigest()
    fp["__DISTRIBUTIONS__"] = _installed_distributions()
    for tool, argv in (("uv", ["uv", "--version"]), ("git", ["git", "--version"])):
        try:
            out = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
            fp[f"__TOOL__{tool}"] = (out.stdout or out.stderr).strip()
        except (OSError, subprocess.TimeoutExpired):
            fp[f"__TOOL__{tool}"] = None
    return fp


def drift(before: dict[str, str | None], after: dict[str, str | None]) -> dict[str, tuple[str | None, str | None]]:
    return {k: (before[k], after[k]) for k in before if before[k] != after[k]}
