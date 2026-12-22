"""What the source inventory reads from Python owners, held to one set of vectors.

The Observer's Guard (``observer/src/source_reporting``) parses the line
``persistence release-identity`` prints and maps package directories to the
domains of ``tools/check_import_boundaries.py``. It never runs either, so a
changed producer would only show as a lost or misplaced Production inventory.
The vectors in ``../fixtures`` are the contract: here the real producers must
still give them, and the Guard's own tests must read them as stated.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from os_organism.persistence import cli, state_root
from os_organism.persistence.tests.test_state_root import junction, manifest_doc

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CHECKER = Path(__file__).resolve().parents[4] / "tools" / "check_import_boundaries.py"


def vectors(name: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", vectors("release-identity.json"), ids=lambda case: case["name"])
def test_the_release_owner_prints_the_line_the_guard_reads(case, tmp_path, monkeypatch, capsys):
    prod = tmp_path / "prod"
    root = prod / "releases" / "this"
    other = prod / "releases" / "other"
    for directory in (root, other):
        directory.mkdir(parents=True)
    junction(prod / "current", root if case["current"] else other)
    if case["package"] is not None:
        # The identity of an inactive or refused case stands in its line too.
        fields = dict(part.split("=", 1) for part in case["stdout"].strip().split(" | ") if "=" in part)
        layout = {} if case["package"] == "Gepetto" else {"schema_version": 2, "package": case["package"]}
        document = manifest_doc(tag=fields["tag"], commit=fields["commit"], rehearsal=case["rehearsal"], **layout)
        (root / "release.json").write_text(json.dumps(document), encoding="utf-8")
        (root / "release.files.sha256").write_text(f"{'a' * 64}  {case['package']}/__init__.py\n", encoding="utf-8")
    monkeypatch.setattr(state_root, "_code_root", lambda: root)
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: tmp_path / "state")

    assert cli.cmd_release_identity(argparse.Namespace(), {}) == 0

    assert capsys.readouterr().out == case["stdout"].replace("<root>", str(root.resolve()))


def test_the_guard_and_the_import_boundary_check_name_the_same_domains(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))  # the checker inserts its root
    spec = importlib.util.spec_from_file_location("check_import_boundaries", CHECKER)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    wire = {"SHARED": "Shared", "OTHER": "Unassigned"}
    cases = vectors("domains.json")

    found = {case["path"]: checker._domain(case["path"].removesuffix(".py").replace("/", ".")) for case in cases}

    assert {path: wire.get(domain, domain) for path, domain in found.items()} == {
        case["path"]: case["domain"] for case in cases}
    # Every directory the checker places has its vector.
    assert set(checker.ROOTS) <= {case["path"].split("/")[1] for case in cases}
