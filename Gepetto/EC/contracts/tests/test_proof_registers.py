"""The product proof registers (Amendment v0.3): one shape, one vocabulary, real evidence.

Carriers proven here: the transport register, the root-world register, the
Epoptis live-property rows, and -- read as data, never imported, because the
Assessment package does not import in this world -- the Assessment register.
Every root-world association must name a node pytest really collects at
HEAD; the Assessment register's own test does the same in its world.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.EC.contracts import proof_records as pr
from Gepetto.EC.contracts import proof_register_root as root_register
from Gepetto.EC.contracts import transport_register as tr
from Gepetto.Epoptis.dependency_reporting.live_tests import visibility

REPO_ROOT = Path(__file__).resolve().parents[4]
ASSESSMENT_REGISTER = REPO_ROOT / "Gepetto/E3/assessment/proof_register.py"
REGISTER_FILES = (Path(root_register.__file__), ASSESSMENT_REGISTER)


def _literal(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {path}")


def _carriers() -> dict[str, tuple[pr.ProofRecord, ...]]:
    return {
        "transport": pr.transport_records(tr.TRANSPORT_DIFFERENCES, tr.REGISTER_COMPLETENESS),
        "root": pr.records_from_rows(root_register.ROOT_PROOFS),
        "live": pr.live_records(visibility.LIVE_PROPERTIES),
        "assessment": pr.records_from_rows(_literal(ASSESSMENT_REGISTER, "ASSESSMENT_PROOFS")),
    }


def test_every_proof_id_is_unique_across_all_carriers() -> None:
    carriers = _carriers()
    records = pr.require_unique(*carriers.values())
    assert {name: len(c) for name, c in carriers.items()} == {"transport": 35, "root": 19, "live": 11, "assessment": 2}
    assert len(records) == 67


def test_each_carrier_holds_only_its_world() -> None:
    carriers = _carriers()
    assert {r.world for r in carriers["assessment"]} == {"assessment"}
    assert {r.world for name in ("transport", "root", "live") for r in carriers[name]} == {"root"}


def test_the_transport_rows_carry_their_proof_ids_and_roles() -> None:
    records = {r.proof_id: r for r in _carriers()["transport"]}
    assert sorted(records) == sorted([f"EC.contracts.R{n}" for n in range(1, 35)]
                                     + ["EC.contracts.transport_register.complete"])
    for row in tr.TRANSPORT_DIFFERENCES:
        record = records[row.proof_id]
        assert record.evidence_associations == (row.test_ref,)
        assert record.owner == "EC.Contracts" and record.proposed_roles == tr.PROPOSED_ROLES[row.id]


def test_every_owner_is_a_known_product_owner_or_explicitly_open() -> None:
    records = [r for c in _carriers().values() for r in c]
    assert all(r.owner in pr.KNOWN_OWNERS for r in records if r.owner is not None)
    # PL R3: the one owner left open, with the ruling recorded on the row.
    assert {r.proof_id: r.owner_open for r in records if r.owner is None} == {
        "M2.ui_endpoint.response_model": "PL R3: owner/admission of Gepetto/tests/ awaits the joint ruling"}


def test_the_disputed_bindings_are_listed_with_their_current_evidence() -> None:
    """PL R5: borderline bindings are recorded, not frozen, and not silently promoted."""
    records = pr.require_unique(*_carriers().values())
    listed = root_register.DISPUTED
    assert len({entry["binding"] for entry in listed}) == len(listed)
    assert {r.proof_id for r in records.values() if r.status == "disputed"} <= {e["proof_id"] for e in listed}
    for entry in listed:
        assert entry["proposed"] in ("a", "b", "c")
        assert (entry["proof_id"] is None) == (entry["proposed"] == "c"), entry
        record = records.get(entry["proof_id"])
        recorded = record is not None and entry["selector"] in record.evidence_associations
        assert recorded == entry["recorded"], entry
    assert sorted(e["binding"] for e in listed) == [125, 128, 130, 147, 148, 149, 284, 302, 325, 345, 364]


def _collected(paths: list[str]) -> set[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_ADDOPTS", "PYTEST_XDIST"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *paths],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return {line.strip() for line in done.stdout.splitlines() if "::" in line}


def test_every_root_world_association_resolves_to_a_collected_node() -> None:
    records = [r for name, c in _carriers().items() if name != "assessment" for r in c]
    selectors = sorted({s for r in records for s in r.evidence_associations})
    files = sorted({s.partition("::")[0] for s in selectors})
    assert all((REPO_ROOT / f).is_file() for f in files), [f for f in files if not (REPO_ROOT / f).is_file()]
    nodes = _collected(files)
    unresolved = [s for s in selectors if not pr.association_resolves(s, nodes)]
    assert unresolved == []


def test_the_registers_are_dumb_declarations() -> None:
    """The world registers import nothing; the loader imports only the stdlib."""
    for path in REGISTER_FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))], path
    tree = ast.parse(Path(pr.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module in ("__future__", "dataclasses", "typing"), node.module
        elif isinstance(node, ast.Import):
            pytest.fail(f"unexpected import {[a.name for a in node.names]}")


_GOOD = {"proof_id": "M2.x", "property": "p", "owner": "M2", "world": "root",
         "evidence_associations": ("Gepetto/M2/tests/test_x.py",), "proposed_roles": ("ORACLE",)}


@pytest.mark.parametrize("change, match", [
    ({"proof_id": "flat"}, "dotted"),
    ({"world": "device"}, "world"),
    ({"owner": "Somebody"}, "known product owner"),
    ({"owner": None}, "owner may stay open only"),
    ({"owner_open": "ruling"}, "owner_open only"),
    ({"evidence_associations": ()}, "no evidence"),
    ({"evidence_associations": ("tools/x.py",)}, "repo-relative test path"),
    ({"proposed_roles": ("GUESS",)}, "proposed role"),
    ({"proposed_roles": ()}, "no proposed role"),
    ({"status": "frozen"}, "status"),
    ({"family": "m2.x"}, "unknown key"),
])
def test_a_row_that_breaks_the_shape_is_refused(change, match) -> None:
    pr.records_from_rows([_GOOD])
    with pytest.raises(ValueError, match=match):
        pr.records_from_rows([{**_GOOD, **change}])


def test_a_duplicate_proof_id_is_refused() -> None:
    record = pr.records_from_rows([_GOOD])
    with pytest.raises(ValueError, match="duplicate proof id"):
        pr.require_unique(record, record)


def test_an_association_resolves_only_against_a_real_node() -> None:
    nodes = {"Gepetto/a/test_x.py::TestY::test_z[1]"}
    for selector in ("Gepetto/a/test_x.py", "Gepetto/a/test_x.py::TestY", "Gepetto/a/test_x.py::TestY::test_z"):
        assert pr.association_resolves(selector, nodes)
    for selector in ("Gepetto/a/test_x", "Gepetto/a/test_x.py::TestYY", "Gepetto/a/test_x.py::TestY::test"):
        assert not pr.association_resolves(selector, nodes)
