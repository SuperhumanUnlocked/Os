# ---
# Header_Standard: "V1.4"
# Title: "Live Property Visibility Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_live_visibility.py"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: "Inventory completeness and read-only visibility without live execution."
# DocID: "bl144-ap2-live-visibility-tests"
# ---
from __future__ import annotations

import ast
import json
from pathlib import Path

from Gepetto.Epoptis.dependency_reporting.live_tests import visibility

ROOT = Path(__file__).resolve().parents[4]


def test_every_maintained_live_assertion_has_one_disposition():
    measured = set()
    for path in (ROOT / "Gepetto/Epoptis/dependency_reporting/live_tests").glob("test_*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                ast.unparse(d) == "pytest.mark.live" for d in node.decorator_list
            ):
                measured.add(path.relative_to(ROOT).as_posix() + "::" + node.name)
    rows = visibility.LIVE_PROPERTIES
    assert len(rows) == len({r["node"] for r in rows})
    assert measured == {r["node"] for r in rows}
    for row in rows:
        assert row["disposition"] in {"COVERED", "UNIQUE_MATERIAL", "DIAGNOSTIC_ONLY", "NOT_MATERIAL"}
        assert row["property"] and row["reason"] and row["owner"] and row["family"]
        if row["disposition"] == "COVERED":
            assert row["normal_evidence"]


def test_every_named_normal_assertion_exists_and_is_not_live():
    for row in visibility.LIVE_PROPERTIES:
        for selector in row["normal_evidence"]:
            path, name = selector.split("::")
            tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
            node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
            assert all("mark.live" not in ast.unparse(d) for d in node.decorator_list)


def test_visibility_never_runs_the_report_or_claims_evidence(monkeypatch, capsys):
    from Gepetto.Epoptis.dependency_reporting import report, probes

    def forbidden(*args, **kwargs):
        raise AssertionError("visibility must not perform a live observation")

    monkeypatch.setattr(report, "generate_report", forbidden)
    monkeypatch.setattr(probes, "run_argv", forbidden)
    visibility.main()
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload["execution"] == "NOT_RUN"
    assert "outside release acceptance" in payload["purpose"]
    assert len(payload["properties"]) == len(visibility.LIVE_PROPERTIES)
    assert "RESULT=" not in output and "PASS" not in output
