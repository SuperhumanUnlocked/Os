"""The import-boundary baseline is gate evidence (BL-147 AP-3, F-3 ruling).

`tools/check_import_boundaries.py` was an observation nobody was obliged to run:
it stood red from 2026-09-15 to 2026-09-23 (99 -> 110 cross-domain edges) and no
gate noticed. As the oracle of the product Family `e3_devtools.repository_hygiene`
it runs in every GLOBAL plan, every E3.DevTools owner sweep and on any edit of the
checker or this test, and a moved pinned cell, a new forbidden edge or a risen
total fails the gate.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.os_organism_proof("e3_devtools.repository_hygiene.oracle")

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
