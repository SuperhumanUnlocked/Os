"""Test Justification Report: every column and provenance tag on a synthetic tree, plus one real-tree run.

The tests sit here, not beside `Gepetto/Epoptis/test_justification`, because this
folder is the Epoptis test tree the gate catalog already runs; a new folder
would be an unowned one.
"""

from __future__ import annotations

import json
from pathlib import Path

from Gepetto.Epoptis.test_justification import archives, lines, observe, report
from Gepetto.Epoptis.test_justification.render import render_markdown

ROOT = Path(__file__).resolve().parents[4]

TREE = {
    "Gepetto/__init__.py": "",
    "Gepetto/A/__init__.py": "",
    "Gepetto/A/core.py": '"""Core."""\n\n# why\nVALUE = 1\n',
    "Gepetto/A/tests/__init__.py": "",
    "Gepetto/A/tests/conftest.py": "import pytest\n",
    "Gepetto/A/tests/helper.py": "def make():\n    return 1\n",
    "Gepetto/A/tests/test_core.py": (
        '"""Reads Gepetto/A/tests/test_reads.py only in prose."""\n'
        "from Gepetto.A import core\n"
        "from Gepetto.A.tests.helper import make\n\n"
        "def test_value():\n    assert core.VALUE == make()\n\n"
        "def test_other():\n    assert True\n"
    ),
    "Gepetto/A/tests/test_reads.py": 'SOURCE = "Gepetto/A/tests/test_core.py"\n\ndef test_reads():\n    assert SOURCE\n',
    "Gepetto/A/tests/test_map.py": (
        "from pathlib import Path\n\nROOT = Path(__file__).parents[3]\n"
        'MAP = ROOT / "Gepetto" / "E3" / "quality" / "catalog_consumers.json"\n\n'
        "def test_map():\n    assert MAP\n"
    ),
    "Gepetto/E3/devtools/tests/test_hook.py": (
        "from pathlib import Path\n\n"
        'HOOK = Path(__file__).parents[4] / ".githooks" / "pre-push"\n\n'
        "def test_hook():\n    assert HOOK\n"
    ),
    "Gepetto/E3/quality/catalog_consumers.json": json.dumps({
        "schema_version": 1,
        "modules": {"Gepetto/A/core.py": {"production": [], "providers": [],
                                          "tests": ["Gepetto/A/tests/test_core.py"]}},
    }),
    "Gepetto/B/ui.test.js": "import { x } from './ui.js';\n",
    "Gepetto/B/ui.js": "export const x = 1;\n",
    ".githooks/pre-push": "#!/bin/sh\nexit 0\n",
}
NODES = {
    "root": {
        "Gepetto/A/tests/test_core.py::test_value", "Gepetto/A/tests/test_core.py::test_other",
        "Gepetto/A/tests/test_reads.py::test_reads", "Gepetto/A/tests/test_map.py::test_map",
        "Gepetto/E3/devtools/tests/test_hook.py::test_hook",
    },
    "assessment": set(),
}
TAGS = {report.OBSERVED, report.DERIVED, report.DECLARED, report.DISPOSITION}


def _write_archive(base: Path, *, sidecar_schema: str = archives.SIDECAR_SCHEMA) -> Path:
    archive, payload = base / "archive", base / "payload"
    archive.mkdir()
    payload.mkdir()
    plan = {"requested_gate": "T3", "batches": [
        {"provider": "full_pytest", "deselected_selectors": [],
         "members": [{"member_id": "pytest:Gepetto/A/tests/test_core.py"}]},
        {"provider": "node_test", "deselected_selectors": [],
         "members": [{"member_id": "node_test:Gepetto/B/ui.test.js"}]},
    ]}
    (payload / "evidence-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (payload / "receipt-batch-1.timing.json").write_text(json.dumps({
        "schema": sidecar_schema, "provider": "full_pytest", "workers": 2,
        "started_utc": "2026-10-21T20:00:00+00:00", "wall_us": 10_000_000,
        "members": [{"member_id": "pytest:Gepetto/A/tests/test_core.py", "seconds_us": 1_500_000},
                    {"member_id": "pytest:Gepetto/A/tests/test_reads.py::test_reads", "seconds_us": 400_000}],
    }), encoding="utf-8")
    (payload / "receipt-batch-2.timing.json").write_text(json.dumps({
        "schema": sidecar_schema, "provider": "node_test", "workers": 0,
        "started_utc": "2026-10-21T20:00:12+00:00", "wall_us": 3_000_000, "members": [],
    }), encoding="utf-8")
    record = {"schema_version": 1, "run_id": "run:fixture", "operation_kind": "integrate", "phase": "RELEASED",
              "timestamps": {"created": "2026-10-21T19:59:00Z"}, "state_hashes": {"target_tip": "abc"},
              "integrate": {"plan": {"path": str(payload / "evidence-plan.json")}, "payload_root": str(payload)}}
    (archive / "run-fixture.json").write_text(json.dumps(record), encoding="utf-8")
    (archive / "run-foreign.json").write_text(json.dumps({"schema_version": 9}), encoding="utf-8")
    return archive


def _build(tmp_path: Path, *, collections=True, archive=True, consumer_map=True) -> dict:
    tracked = sorted(TREE)
    colls = None
    if collections:
        colls = {name: observe.Collection(name, [], set(nodes)) for name, nodes in NODES.items()}
    raw_map = TREE[observe.CONSUMER_MAP].encode() if consumer_map else None
    arch = archives.read_archive(_write_archive(tmp_path)) if archive else None
    return report.build(report.Inputs(tmp_path, tracked, lambda p: TREE[p].encode(), colls, raw_map, arch))


def _rows(built: dict) -> dict[str, dict]:
    return {r["module"]: r["facts"] for r in built["rows"]}


class TestColumns:
    def test_gegenstand_names_each_subject_class(self, tmp_path):
        rows = _rows(_build(tmp_path))
        assert rows["Gepetto/A/tests/test_core.py"]["gegenstand"]["value"] == observe.PRODUCT_CODE
        assert rows["Gepetto/A/tests/test_core.py"]["gegenstand"]["support_imports"] == 1
        assert rows["Gepetto/A/tests/test_reads.py"]["gegenstand"]["value"] == observe.TEST_CODE
        assert rows["Gepetto/A/tests/test_map.py"]["gegenstand"]["value"] == observe.CATALOG
        assert rows["Gepetto/E3/devtools/tests/test_hook.py"]["gegenstand"]["value"] == observe.ENGINE
        assert rows["Gepetto/B/ui.test.js"]["gegenstand"]["value"] == observe.PRODUCT_CODE

    def test_umfang_counts_cases_and_classified_lines(self, tmp_path):
        rows = _rows(_build(tmp_path))
        core = rows["Gepetto/A/tests/test_core.py"]
        assert core["cases"]["value"] == 2
        assert core["lines"]["value"] == {"code": 6, "comment": 1, "blank": 2, "lines": 9}
        assert core["comment_code_ratio"]["value"] == round(1 / 6, 3)
        assert "node run" in rows["Gepetto/B/ui.test.js"]["cases"]["unknown"]

    def test_production_loc_reads_the_import_map(self, tmp_path):
        rows = _rows(_build(tmp_path))
        core = rows["Gepetto/A/tests/test_core.py"]
        assert core["production_loc"]["value"] == 4
        assert core["production_loc"]["basis"] == "DECLARED import map x OBSERVED lines"
        assert core["test_code_ratio"]["value"] == 2.25
        assert core["import_map_reach"] == {"provenance": "DECLARED", "value": 1}
        assert "absent from the import map" in rows["Gepetto/A/tests/test_map.py"]["production_loc"]["unknown"]

    def test_cost_and_frequency_come_from_the_archive(self, tmp_path):
        built = _build(tmp_path)
        rows = _rows(built)
        assert rows["Gepetto/A/tests/test_core.py"]["execution_cost_seconds"]["value"] == 1.5
        assert "names this whole module" in rows["Gepetto/A/tests/test_reads.py"]["execution_cost_seconds"]["unknown"]
        assert rows["Gepetto/A/tests/test_reads.py"]["execution_frequency"]["value"] == 1  # full_pytest runs the root world
        assert rows["Gepetto/B/ui.test.js"]["execution_frequency"]["value"] == 1
        assert built["system"]["execution_cost_seconds"]["value"] == 15.0
        assert built["coverage"]["archive"]["unrecognised_records"] == ["run-foreign.json"]

    def test_every_fact_carries_a_tag_and_unknown_carries_a_reason(self, tmp_path):
        built = _build(tmp_path)
        seen = set()
        for facts in [r["facts"] for r in built["rows"]] + [built["system"], *built["worlds"].values()]:
            for f in facts.values():
                assert f["provenance"] in TAGS
                seen.add(f["provenance"])
                if f["value"] is None and f["provenance"] != report.DISPOSITION:
                    assert f["unknown"]
        assert seen == TAGS
        assert all(r["facts"]["disposition"] == {"provenance": "DISPOSITION", "value": None} for r in built["rows"])

    def test_world_and_system_sum_the_files_not_the_rows(self, tmp_path):
        built = _build(tmp_path)
        assert built["system"]["cases"]["value"] == 5
        assert built["system"]["production_lines"]["value"]["files"] == 3
        assert built["worlds"]["A"]["test_lines_py"]["value"]["files"] == 6
        assert built["owners"]["E3/devtools"]["modules"]["value"] == 1


class TestUnknown:
    def test_missing_inputs_become_unknown_with_reason(self, tmp_path):
        built = _build(tmp_path, collections=False, archive=False, consumer_map=False)
        core = _rows(built)["Gepetto/A/tests/test_core.py"]
        assert core["cases"]["value"] is None and "collection not requested" in core["cases"]["unknown"]
        assert core["execution_cost_seconds"]["unknown"] == "run archive not read"
        assert core["execution_frequency"]["unknown"] == "run archive not read"
        assert "absent" in core["production_loc"]["unknown"]

    def test_an_unrecognised_sidecar_is_unknown_not_parsed(self, tmp_path):
        arch = archives.read_archive(_write_archive(tmp_path, sidecar_schema="other-v9"))
        assert arch.timing is None and "not gepetto-gate-timing-sidecar-v2" in arch.timing_unknown
        assert len(arch.plans) == 1


def test_classifier_counts_docstrings_as_comment():
    text = '"""Doc\n\nmore."""\n\n# c\nx = """not\na doc"""  # trailing\n'
    assert lines.classify_py(text) == {"code": 2, "comment": 3, "blank": 2}


def test_reports_dir_inside_a_release_is_refused(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    (release / "release.json").write_text("{}", encoding="utf-8")
    assert report.main(["--product-root", str(tmp_path), "--reports-dir", str(release / "out")]) == report.EXIT_OUTPUT_REFUSED
    assert not (release / "out").exists()


def test_real_tree_run_completes_and_leaves_the_worktree_unchanged(tmp_path):
    out = tmp_path / "reports"
    assert report.main(["--product-root", str(ROOT), "--reports-dir", str(out), "--no-collect", "--no-archive"]) == 0
    data = json.loads((out / "latest.json").read_text(encoding="utf-8"))
    assert data["source"]["worktree_unchanged"] is True
    assert data["system"]["test_lines_py"]["value"]["files"] > 0 and data["rows"]
    assert (out / "latest.md").read_text(encoding="utf-8") == render_markdown(data)
