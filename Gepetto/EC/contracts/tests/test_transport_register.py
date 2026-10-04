"""The transport-difference register (BL-165 AP-6, AC5): its shape, its
rules, and that every cited test exists in the tree.

The row-level behaviour is pinned by the cited tests (most in
``test_transport_pins.py``); this module proves the register itself.
"""

from __future__ import annotations

import ast
import dataclasses
import re
from functools import lru_cache
from pathlib import Path

import pytest

from Gepetto.EC.contracts import transport_register as reg
from Gepetto.EC.contracts.transport_register import (
    DIMENSIONS,
    STATUSES,
    TRANSPORT_DIFFERENCES,
    Difference,
    difference,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
ROWS = TRANSPORT_DIFFERENCES
_CLOSING_AP = re.compile(r"Closed in BL-165 AP-\d")


def test_the_register_holds_exactly_the_wo_0_b_rows_in_order() -> None:
    assert [row.id for row in ROWS] == [f"R{n}" for n in range(1, 35)]


def test_each_row_has_exactly_one_known_status_and_dimension() -> None:
    assert STATUSES == ("CLOSED", "INHERENT", "DEBT")
    for row in ROWS:
        assert row.status in STATUSES, row.id
        assert row.dimension in DIMENSIONS, row.id
        assert row.description.strip(), row.id


def test_the_status_split_is_the_ruled_one() -> None:
    """PL 2026-10-04: these close in BL-165, these stay owned debt, the rest is
    inherent. A status change is a ruling, so it shows up here first."""
    by_status = {s: {r.id for r in ROWS if r.status == s} for s in STATUSES}
    assert by_status["CLOSED"] == {"R3", "R11", "R17", "R18", "R19", "R22"}
    assert by_status["DEBT"] == {"R6", "R9", "R12"}
    assert len(by_status["INHERENT"]) == 25


def test_inherent_and_debt_rows_cite_a_test_and_debt_names_its_owner() -> None:
    for row in ROWS:
        if row.status in ("INHERENT", "DEBT"):
            assert row.test_ref, row.id
        if row.status == "DEBT":
            assert row.owner == "BL-106", row.id
        else:
            assert row.owner is None, row.id


def test_every_closed_row_names_the_ap_that_closed_it() -> None:
    for row in ROWS:
        if row.status == "CLOSED":
            assert _CLOSING_AP.search(row.description), row.id


@lru_cache(maxsize=None)
def _test_nodes(path: str) -> frozenset[str]:
    """Every collectable test node name in ``path``: ``test_x`` and
    ``TestY::test_x`` (methods of Test classes)."""
    tree = ast.parse((REPO_ROOT / path).read_text(encoding="utf-8"))
    nodes: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            nodes.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    nodes.add(f"{node.name}::{item.name}")
    return frozenset(nodes)


@pytest.mark.parametrize("row", [r for r in ROWS if r.test_ref], ids=lambda r: r.id)
def test_every_test_ref_resolves_to_a_test_node(row: Difference) -> None:
    path, sep, name = row.test_ref.partition("::")
    assert sep and name, row.test_ref
    assert path.startswith("Gepetto/") and path.endswith(".py"), row.test_ref
    assert (REPO_ROOT / path).is_file(), row.test_ref
    assert name in _test_nodes(path), row.test_ref


def test_a_row_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        ROWS[0].status = "DEBT"  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"status": "UNDECLARED", "test_ref": "x"}, "status"),
        ({"status": "INHERENT"}, "needs a test_ref"),
        ({"status": "DEBT", "test_ref": "x"}, "needs an owner"),
        ({"status": "CLOSED", "owner": "BL-106"}, "only a DEBT row"),
        ({"status": "CLOSED", "dimension": "elsewhere"}, "dimension"),
    ],
)
def test_a_row_that_breaks_a_rule_is_refused(kwargs, match) -> None:
    base = {"id": "Rx", "dimension": "tool_set", "description": "d", "status": "CLOSED"}
    with pytest.raises(ValueError, match=match):
        Difference(**{**base, **kwargs})


def test_lookup_by_id() -> None:
    assert difference("R17").status == "CLOSED"
    with pytest.raises(KeyError):
        difference("R35")


def test_the_register_is_a_dumb_declaration() -> None:
    """Stdlib only: the register names tests, it imports nothing they measure."""
    tree = ast.parse(Path(reg.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module in ("__future__", "dataclasses", "typing"), node.module
        elif isinstance(node, ast.Import):
            pytest.fail(f"unexpected import {[a.name for a in node.names]}")
