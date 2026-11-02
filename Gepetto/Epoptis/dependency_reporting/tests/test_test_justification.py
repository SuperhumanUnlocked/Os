"""Test Justification Report: every column, tag and heuristic on a synthetic tree, plus one real-tree run.

The tests sit here, not beside `Gepetto/Epoptis/test_justification`, because this
folder is the Epoptis test tree the gate catalog already runs; a new folder
would be an unowned one.
"""

from __future__ import annotations

import json
from pathlib import Path

from Gepetto.Epoptis.test_justification import (
    archives,
    history,
    lines,
    observe,
    report,
    suspicion,
)
from Gepetto.Epoptis.test_justification.render import auffaelligkeiten, render_markdown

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


def _build(tmp_path: Path, *, collections=True, archive=True, consumer_map=True, tree=TREE,
           dirty=frozenset()) -> dict:
    tracked = sorted(tree)
    colls = None
    if collections:
        colls = {name: observe.Collection(name, [], set(nodes)) for name, nodes in NODES.items()}
    raw_map = tree[observe.CONSUMER_MAP].encode() if consumer_map else None
    arch = archives.read_archive(_write_archive(tmp_path)) if archive else None
    return report.build(report.Inputs(tmp_path, tracked, lambda p: tree[p].encode(), colls, raw_map, arch, dirty))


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
        assert core["import_map_reach"] == {"provenance": "DECLARED", "value": 1, "listed": True}
        # The map names a test only under what it imports: a committed module it omits imports nothing.
        assert rows["Gepetto/A/tests/test_map.py"]["import_map_reach"] == {"provenance": "DECLARED", "value": 0,
                                                                          "listed": False}
        (tmp_path / "dirty").mkdir()
        stale = _rows(_build(tmp_path / "dirty", dirty=frozenset({"Gepetto/A/tests/test_map.py"})))
        assert stale["Gepetto/A/tests/test_map.py"]["production_loc"]["unknown"] == report.STALE_MAP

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
    assert len(data["look_first"]) <= report.LOOK_FIRST
    snapshots, unreadable = history.load(out / history.SNAPSHOT_DIR)
    assert list(snapshots) == [data["history"]["snapshot"]] and unreadable == []
    taken = snapshots[data["history"]["snapshot"]]
    assert taken["provenance"] == history.OBSERVED and taken["identity"]["product_head"] == data["source"]["head"]
    assert taken["system"]["test_lines"]["lines"] == data["system"]["test_lines_py"]["value"]["lines"]
    assert data["history"]["previous"] is None


def test_the_seeded_baseline_snapshot_is_declared_and_well_formed():
    snapshots, unreadable = history.load(ROOT / report.DEFAULT_REPORTS_DIR.relative_to(ROOT) / history.SNAPSHOT_DIR)
    seed = snapshots["20261021-2045-bd1c5cc4ed96-4940b937b52a.json"]
    assert unreadable == []
    assert seed["provenance"] == history.DECLARED
    assert history.filename(seed) == "20261021-2045-bd1c5cc4ed96-4940b937b52a.json"
    lines_ = seed["system"]["test_lines"]
    assert lines_["code"] + lines_["comment"] + lines_["blank"] == lines_["lines"]
    assert sum(w["cases"] for w in seed["pytest_worlds"].values()) == seed["system"]["cases"]


# --- history: snapshots and the change since the last one -----------------------

def _report(tmp_path: Path, *, head: str = "a" * 40, at: str = "2026-10-24T10:05:00+00:00") -> dict:
    body = _build(tmp_path)
    return {"generated_at": at, "source": {"head": head, "dirty_entries_before": 0},
            "inputs": {"collection": {"root": {"nodes": 5, "unknown": None}}}, **body}


class TestHistory:
    def test_a_snapshot_carries_identity_and_per_scope_totals(self, tmp_path):
        snap = history.compact(_report(tmp_path), "b" * 40)
        assert history.filename(snap) == f"20261024-1005-{'a' * 12}-{'b' * 12}.json"
        assert snap["identity"] == {"product_head": "a" * 40, "devinfra_revision": "b" * 40, "worktree_clean": True}
        assert snap["system"]["cases"] == 5 and snap["pytest_worlds"] == {"root": {"cases": 5}}
        # test_core 2 + test_reads 1 + test_map 1 + test_hook 1; the node test has no Python functions.
        assert snap["system"]["functions"] == 5 and snap["worlds"]["A"]["functions"] == 4
        assert snap["worlds"]["B"]["functions"] is None and "no Python test module" in snap["worlds"]["B"]["unknown"]["functions"]
        assert snap["system"]["runtime_seconds"] == 15.0 and snap["system"]["runtime_run"] == "run:fixture"
        assert json.loads(history.dumps(snap)) == snap

    def test_a_run_that_stopped_early_gives_no_runtime(self, tmp_path):
        archive = _write_archive(tmp_path)
        (tmp_path / "payload" / "receipt-batch-2.timing.json").unlink()
        timing = archives.read_archive(archive).timing
        assert (len(timing.batches), timing.planned_batches) == (1, 2)
        (tmp_path / "build").mkdir()
        partial = _report(tmp_path / "build")
        partial["coverage"]["archive"]["timing_run"]["timed_batches"] = 1
        snap = history.compact(partial, None)
        assert snap["system"]["runtime_seconds"] is None
        assert snap["system"]["unknown"]["runtime_seconds"] == "run run:fixture timed 1 of 2 planned batches"

    def test_the_previous_one_is_the_newest_at_another_identity(self, tmp_path):
        current = history.compact(_report(tmp_path, head="c" * 40), "r" * 40)
        older = dict(current, identity=dict(current["identity"], product_head="a" * 40))
        same = dict(current, taken_at="2026-10-24T09:00:00+00:00")
        snapshots = {"20261020-0000-old.json": older, "20261023-0000-same.json": same}
        assert history.previous(snapshots, current) == "20261020-0000-old.json"
        # A dirty run at the same HEAD is another identity than the clean one.
        dirty = dict(current, identity=dict(current["identity"], worktree_clean=False))
        assert history.previous({"20261023-0000-same.json": same}, dirty) == "20261023-0000-same.json"

    def test_the_comparison_states_before_after_and_delta(self, tmp_path):
        current = history.compact(_report(tmp_path, head="c" * 40), "r" * 40)
        seed = json.loads(history.dumps(current))
        seed.update(provenance=history.DECLARED, identity=dict(current["identity"], product_head="a" * 40), worlds={})
        seed["system"] = dict(seed["system"], cases=7, functions=None, runtime_seconds=20.0)
        block = history.compare({"20261021-seed.json": seed, "20261024-now.json": current}, [], "20261024-now.json", current)
        assert block["previous"] == "20261021-seed.json" and block["previous_provenance"] == history.DECLARED
        system = next(r["metrics"] for r in block["rows"] if r["scope"] == "System")
        assert system["cases"] == {"before": 7, "after": 5, "delta": -2}
        assert system["runtime_seconds"] == {"before": 20.0, "after": 15.0, "delta": -5.0}
        assert system["functions"] == {"before": None, "after": 5, "delta": None}
        text = "\n".join(history.render(block))
        assert "## Veränderung seit dem letzten Schnappschuss" in text and "gesetzt aus der Baseline" in text
        assert "| System | 7 → 5 (-2) | UNKNOWN → 5 |" in text
        unchanged = [row["scope"] for row in block["rows"]
                     if all(cell["delta"] == 0 for cell in row["metrics"].values())]
        assert unchanged and all(f"| {scope} |" in text for scope in unchanged)
        changed = "\n".join(history.render(block, changed_only=True))
        assert "| System |" in changed and not any(f"| {scope} |" in changed for scope in unchanged)

    def test_without_an_earlier_snapshot_the_section_says_so(self, tmp_path):
        current = history.compact(_report(tmp_path), None)
        block = history.compare({}, ["broken.json"], history.filename(current), current)
        assert block["previous"] is None and history.filename(current).endswith("-none.json")
        assert history.render(block)[2].startswith("Kein Vergleich: no earlier snapshot with a different identity.")


# --- Reichweite, Verdacht, Hinweis ---------------------------------------------

PRODUCTION = {"Gepetto/A/core.py"}
HEAD = "from Gepetto.A.core import parse\n\nNAME = 'x'\n\n"


def _scan(body: str) -> dict[str, suspicion.TestFunction]:
    found = suspicion.scan("Gepetto/A/tests/test_s.py", (HEAD + body).encode(), PRODUCTION)
    assert found.unknown is None
    return {f.name: f for f in found.functions}


def _cross(**modules: str) -> suspicion.Suspicions:
    paths = {f"Gepetto/A/tests/{name}.py": body for name, body in modules.items()}
    return suspicion.cross_module({p: suspicion.scan(p, (HEAD + b).encode(), PRODUCTION) for p, b in paths.items()})


def _series_body(names: str, template: str = "def test_{c}():\n    assert parse('{c}') == ['{c}']\n\n") -> str:
    return "".join(template.format(c=c) for c in names)


class TestNeverFail:
    def test_no_assertion_is_flagged_and_a_checking_helper_is_not(self):
        found = _scan(
            "import pytest\n\n"
            "def _check(value):\n    assert value\n\n"
            "class TestX:\n    def _refuses(self, v):\n        assert not parse(v)\n\n"
            "    def test_method_helper(self):\n        self._refuses('a')\n\n"
            "def test_bare():\n    parse('a')\n\n"
            "def test_helper():\n    _check(parse('a'))\n\n"
            "def test_raises():\n    with pytest.raises(ValueError):\n        parse('a')\n")
        assert found["test_bare"].never_fail == [suspicion.NO_ASSERTION]
        assert found["test_helper"].never_fail == []
        assert found["TestX::test_method_helper"].never_fail == []
        assert found["test_raises"].never_fail == []
        assert found["test_raises"].checked == {"Gepetto/A/core.py::parse"}

    def test_tautology_is_flagged_and_a_determinism_check_is_not(self):
        found = _scan("def test_true():\n    assert True\n\n"
                      "def test_same():\n    x = parse('a')\n    assert x == x\n\n"
                      "def test_stable():\n    assert parse('a') == parse('a')\n")
        assert found["test_true"].never_fail == [suspicion.TAUTOLOGY]
        assert found["test_same"].never_fail == [suspicion.TAUTOLOGY]
        assert found["test_stable"].never_fail == []

    def test_constants_are_flagged_and_a_constant_against_production_is_not(self):
        found = _scan("def test_literal():\n    assert 'x' == NAME\n\n"
                      "def test_name():\n    assert NAME\n\n"
                      "def test_real():\n    assert parse(NAME) == NAME\n")
        assert found["test_literal"].never_fail == [suspicion.CONSTANT]
        assert found["test_name"].never_fail == [suspicion.CONSTANT]
        assert found["test_real"].never_fail == []

    def test_a_swallowing_catch_all_is_flagged_and_a_narrow_or_reraising_one_is_not(self):
        attempt = "    try:\n        assert parse('a')\n    except {kind}:\n        {then}\n\n"
        found = _scan("def test_swallow():\n" + attempt.format(kind="Exception", then="pass")
                      + "def test_narrow():\n" + attempt.format(kind="ValueError", then="pass")
                      + "def test_reraise():\n" + attempt.format(kind="Exception", then="raise"))
        assert found["test_swallow"].never_fail == [suspicion.CATCH_ALL]
        assert found["test_narrow"].never_fail == []
        assert found["test_reraise"].never_fail == []


class TestDuplicate:
    def test_identical_bodies_are_flagged_and_different_ones_are_not(self):
        same = "def test_{n}():\n    assert parse('a') == ['a']\n"
        found = _cross(test_one=same.format(n="a"), test_two=same.format(n="b"),
                       test_three="def test_c():\n    assert parse('z') != []\n")
        one = found.duplicates["Gepetto/A/tests/test_one.py"]
        assert [d["kind"] for d in one] == [suspicion.IDENTICAL_BODY]
        assert one[0]["partners"] == ["Gepetto/A/tests/test_two.py::test_b"]
        assert "Gepetto/A/tests/test_three.py" not in found.duplicates

    def test_the_same_check_with_the_same_values_is_flagged_and_other_values_are_not(self):
        check = "def test_{n}():\n    {var} = parse('{arg}')\n    assert {var} == {expected}\n"
        found = _cross(test_one=check.format(n="a", var="out", arg="a,b", expected="['a', 'b']"),
                       test_two=check.format(n="b", var="result", arg="a,b", expected="['a', 'b']"),
                       test_three=check.format(n="c", var="result", arg="x;y;z", expected="['x', 'y', 'z']"))
        one = found.duplicates["Gepetto/A/tests/test_one.py"]
        assert [(d["kind"], d["targets"]) for d in one] == [(suspicion.SAME_TARGET_SAME_CHECK,
                                                             ["Gepetto/A/core.py::parse"])]
        assert "Gepetto/A/tests/test_three.py" not in found.duplicates


class TestExampleSeries:
    def test_three_calls_differing_only_in_values_are_a_series(self):
        found = _cross(test_s=_series_body("abc"))
        assert found.series["Gepetto/A/tests/test_s.py"] == [{
            "targets": ["Gepetto/A/core.py::parse"], "checks": ["assert Eq"], "functions": 3,
            "names": ["test_a", "test_b", "test_c"]}]

    def test_two_calls_a_different_shape_or_parametrized_tests_are_not(self):
        shaped = _series_body("ab") + "def test_c():\n    assert len(parse('c')) == 1\n"
        param = "import pytest\n\n" + _series_body(
            "abc", "@pytest.mark.parametrize('v', [1])\ndef test_{c}(v):\n    assert parse('{c}') == ['{c}']\n\n")
        assert _cross(test_two=_series_body("ab"), test_shaped=shaped, test_param=param).series == {}


class TestHinweis:
    def test_reach_holes_and_hinweis_on_the_synthetic_tree(self, tmp_path):
        built = _build(tmp_path, tree=dict(TREE, **{"Gepetto/A/orphan.py": "def lonely():\n    return 1\n"}))
        rows = _rows(built)
        core = rows["Gepetto/A/tests/test_core.py"]
        assert core["reach"]["files"] == ["Gepetto/A/core.py"] and core["empty_reach"]["value"] is False
        assert core["never_fail_suspicion"]["functions"] == [
            {"function": "test_other", "line": 8, "reasons": [suspicion.TAUTOLOGY]}]
        assert core["hinweis"]["value"] == 1
        reads = rows["Gepetto/A/tests/test_reads.py"]
        assert reads["hinweis"]["value"] == 2
        assert reads["hinweis"]["signals"] == ["never_fail_suspicion", "empty_reach"]
        assert rows["Gepetto/E3/devtools/tests/test_hook.py"]["never_fail_suspicion"]["functions"][0]["reasons"] == [
            suspicion.TAUTOLOGY]
        assert "Python only" in rows["Gepetto/B/ui.test.js"]["hinweis"]["unknown"]
        holes = built["worlds"]["A"]["unreached_production_files"]
        assert holes["value"] == 1 and holes["files"] == [{"file": "Gepetto/A/orphan.py", "code": 2}]
        assert built["worlds"]["A"]["hinweis_2_3_modules"]["value"] == 2
        assert [x["hinweis"] for x in built["look_first"]] == [2, 2, 2, 1]
        view = "\n".join(auffaelligkeiten(built))
        assert "| `Gepetto/A/orphan.py` | 2 | A |" in view
        assert "| Gepetto/A/tests/test_reads.py | Testcode | 1 |" in view and "test_core.py | Produktcode" not in view
        assert "| Gepetto/A/tests/test_reads.py | 1 | 1/1 | 0 | 0 |" in view

    def test_an_empty_signal_leaves_the_view(self, tmp_path):
        headings = [line for line in auffaelligkeiten(_build(tmp_path, archive=False)) if line.startswith("### ")]
        # No archive: no known cost; no orphan: nothing unreached.
        assert not any("Ausführungszeit" in h or "Unerreichte" in h for h in headings)
        assert any(h.startswith("### Verdachtshinweise") for h in headings)

    def test_holes_are_unknown_while_any_reach_is_unknown(self, tmp_path):
        built = _build(tmp_path, consumer_map=False)
        assert "is UNKNOWN" in built["system"]["unreached_production_files"]["unknown"]

    def test_the_score_is_one_point_per_signal_capped_at_three(self):
        def signals(count, empty):
            on = {"provenance": "DERIVED", "value": count, "functions": count}
            return {"never_fail_suspicion": on, "duplicate_suspicion": on, "example_series": on,
                    "empty_reach": {"provenance": "DERIVED", "value": empty}}
        assert report.hinweis(signals(2, True))["value"] == 3
        assert report.hinweis(signals(0, False))["value"] == 0
