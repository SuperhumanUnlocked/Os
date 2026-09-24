# ---
# Header_Standard: "V1.4"
# Title: "Import Boundary Baseline Holds"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Devtools.Tests.ImportBoundaries"
# FilePath: "Gepetto/E3/devtools/tests/test_import_boundaries.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Runs tools/check_import_boundaries.py and refuses a red result, so the pinned cross-domain import baseline is gate evidence (member of dev.ownership_ratchet) rather than a periodic check nobody runs."
# DocID: "bl147-ap3-import-boundaries-v1"
# Visibility: "Visible"
# Calls: ["tools/check_import_boundaries.py"]
# DependsOn: ["pip:pytest", "pip:grimp"]
# ---

"""The import-boundary baseline is gate evidence (BL-147 AP-3, F-3 ruling).

`tools/check_import_boundaries.py` was an observation nobody was obliged to run:
it stood red from 2026-09-15 to 2026-09-23 (99 -> 110 cross-domain edges) and no
gate noticed. As a member of `dev.ownership_ratchet` it runs wherever that
Family does -- every GLOBAL plan and every test-module edit -- and a moved pinned
cell, a new forbidden edge or a risen total fails the gate.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
CHECKER = REPO_ROOT / "tools" / "check_import_boundaries.py"


def test_the_import_boundary_baseline_holds():
    completed = subprocess.run(
        [sys.executable, "-B", str(CHECKER)],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, (
        "the cross-domain import baseline moved -- rule the new edges and update "
        "BASELINE in tools/check_import_boundaries.py, or remove them:\n"
        + completed.stdout[-3000:] + completed.stderr[-1500:]
    )
