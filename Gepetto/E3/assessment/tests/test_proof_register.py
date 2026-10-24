"""The Assessment-world proof register resolves in its own world (Amendment v0.3).

The root-world validator (`Gepetto/EC/contracts/tests/test_proof_registers.py`)
reads this register as data for shape and cross-carrier uniqueness; only this
world's interpreter can say whether its associations name collected nodes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from Gepetto.E3.assessment.proof_register import ASSESSMENT_PROOFS
from Gepetto.EC.contracts import proof_records as pr

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_the_register_loads_in_the_record_shape() -> None:
    records = pr.records_from_rows(ASSESSMENT_PROOFS)
    pr.require_unique(records)
    assert {r.world for r in records} == {"assessment"}
    # PL R2: the cross-world WIRING id carries its counterexample as evidence.
    harness = next(r for r in records if r.proof_id == "E3.assessment.harness_equals_worker")
    assert harness.proposed_roles == ("WIRING",) and len(harness.evidence_associations) == 2


def test_every_association_resolves_to_a_node_collected_in_this_world() -> None:
    records = pr.records_from_rows(ASSESSMENT_PROOFS)
    selectors = sorted({s for r in records for s in r.evidence_associations})
    files = sorted({s.partition("::")[0] for s in selectors})
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_ADDOPTS", "PYTEST_XDIST"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *files],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    nodes = {line.strip() for line in done.stdout.splitlines() if "::" in line}
    assert [s for s in selectors if not pr.association_resolves(s, nodes)] == []
