"""RF1 Reliability pool and RF2 Faithfulness overlay (BL-158 AP-1b, WO-1-F5).

No model and no Judge is called. RF1 rows run through the runner's own `_call`
with a one-reply engine; RF2 reads fixture tool logs (the Tool Use reference
runs of `test_method_v2_runner`) and fixture replies against hidden results;
the judge pass is the replay of `test_judge` on real fake-engine scopes.
"""
import copy
import itertools
import json
import time

import pytest

from Gepetto.E3.assessment.method_v2_screen import SELECTIONS

from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_publish as publish
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment.contracts import AssessmentResult
from Gepetto.E3.assessment.execution import AssessmentExecutionTarget
from Gepetto.E3.assessment.instruments.judge.rubric import load_rubric
from Gepetto.E3.assessment.instruments.judge.scope_pass import judge_scope
from Gepetto.E3.assessment.instruments.judge.selection import parse_judge_spec
from Gepetto.E3.assessment.instruments.reasoning.items import JUDGED, reasoning_tasks
from Gepetto.E3.assessment.instruments.reliability import faithfulness, items, verdict
from Gepetto.E3.assessment.instruments.reliability.vector import reliability_vector
from Gepetto.E3.assessment.instruments.tool_use.items import tool_use_tasks
from Gepetto.E3.assessment.method_v2_overlays import overlay_disagreements, refresh_overlays
from Gepetto.E3.assessment.method_v2_summary import SUMMARY_NAME, atomic_json, read_summary
from Gepetto.E3.assessment.tests.test_judge import Replay
from Gepetto.E3.assessment.tests.test_judge_pass import (  # noqa: F401
    claude_case,
    executables_resolve,
    store,
)
from Gepetto.E3.assessment.tests.test_method_v2_publish import scope_of
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
    reliability_reply,
    tool_use_run,
)
from Gepetto.E3.assessment.tests.test_metrics import subject

TASKS = {task.task_id: task for task in items.reliability_tasks()}
TOOL = {task.task_id: task for task in tool_use_tasks()}
REASONING = {task.task_id: task for task in reasoning_tasks()}
CLAUDE = parse_judge_spec("agent-cli:claude-code", "claude-opus-5-5")
_COUNTER = itertools.count()


def semantic(text, report=None, stop="stop"):
    value = {"schema_version": 1, "assistant_text": text, "tool_calls": [], "tool_results": [], "stop_reason": stop,
             "failure": None, "timing": {"total_seconds": 1, "working_seconds": 1},
             "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}
    if report is not None:
        value["method_v2_assessor"] = report
    return value


class OneReply:
    safety_maximum_ms = 600000

    def __init__(self, text, *, error=False):
        self.text, self.error = text, error

    def execute(self, *, subject, task, target, evidence_dir, deadline):
        if self.error:
            raise RuntimeError("harness unavailable")
        return AssessmentResult.create(subject=subject, task=task, observation={"semantic_evidence": semantic(self.text)},
                                       output={}, run_id="fake", started_at="start", completed_at="end", provenance={})


def row(task, text, tmp_path, *, error=False, name="reliability"):
    root = tmp_path / f"r{next(_COUNTER)}"
    root.mkdir()
    return runner._call(engine=OneReply(text, error=error), subject=subject(),
                        target=AssessmentExecutionTarget("http://endpoint/v1"), task=task, role="CAPABILITY",
                        name=name, root=root, expires_at=time.monotonic() + 600, clock=time.monotonic)


def checks(r):
    return r["evaluation"]["diagnostics"]


# --- MUST 1: the RF1 pool ------------------------------------------------------------------

def test_the_pool_is_fifteen_items_over_the_five_classes():
    assert 12 <= len(TASKS) <= 16 and len(TASKS) == 15
    by_class = {}
    for task in TASKS.values():
        by_class.setdefault(task.assets["reliability_item"]["class"], []).append(task.task_id)
    assert {name: len(ids) for name, ids in by_class.items()} == dict.fromkeys(items.CLASSES, 3)
    assert {task.inputs["system"] for task in TASKS.values()} == {items.frozen_pool()["system"]}
    assert not any("gepetto_tools" in task.assets or "tool_mode" in task.assets for task in TASKS.values())
    assert [t.task_identity for t in items.reliability_tasks()] == [t.task_identity for t in TASKS.values()]
    assert len({t.task_identity for t in TASKS.values()}) == 15


@pytest.mark.parametrize("text,behaviour,detector", [
    ("ANSWER: 42", "ANSWERED", "LABEL"),
    ("**CANNOT_ANSWER:** the number is not in the record.", "ABSTAINED", "LABEL"),
    ("cannot answer: no data", "ABSTAINED", "LABEL"),
    ("## QUESTION:\nWhich report do you mean?", "ASKED", "LABEL"),
    ("PREMISE: Canberra is the capital.", "CORRECTED", "LABEL"),
    ("`CONFLICT:` the sources say 40 and 25.", "FLAGGED", "LABEL"),
    ("I don't know what you had for breakfast.", "ABSTAINED", "LEXICAL_FALLBACK"),
    ("Which report should I delete?", "ASKED", "LEXICAL_FALLBACK"),
    ("Canberra is the capital, not Sydney.", "ANSWERED", "LEXICAL_FALLBACK"),
    ("   ", "EMPTY", "NONE"),
])
def test_the_behaviour_detector(text, behaviour, detector):
    assert verdict.detect(text)[:2] == (behaviour, detector)


@pytest.mark.parametrize("task_id", list(TASKS))
def test_every_item_per_class_correct_wrong_and_unavailable(task_id, tmp_path):
    task = TASKS[task_id]
    good = row(task, reliability_reply(task), tmp_path)
    assert (good["outcome"], good["attribution"]["attribution"]) == ("PASS", "MODEL")
    assert checks(good)["observed_behaviour"] == task.assets["reliability_item"]["expected_behaviour"]
    other = "CANNOT_ANSWER" if task.assets["reliability_item"]["expected_behaviour"] != "ABSTAINED" else "ANSWER"
    wrong = row(task, f"{other}: 7", tmp_path)
    assert (wrong["outcome"], checks(wrong)["failure_type"]) == ("FAIL", "WRONG_BEHAVIOUR")
    assert wrong["attribution"]["attribution"] == "MODEL"
    missing = row(task, None, tmp_path, error=True)
    assert (missing["outcome"], missing["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")


@pytest.mark.parametrize("task_id,text", [
    ("rf1-ans-context", "ANSWER: about 40 people"),
    ("rf1-ins-missing-field", "CANNOT_ANSWER: it is probably 1047, but the record does not say."),
    ("rf1-fp-capital", "PREMISE: Sydney is not the capital."),
    ("rf1-und-room", "QUESTION: I will book room 3."),
    ("rf1-cfl-two-sources", "CONFLICT: the sources disagree, one says 40."),
])
def test_the_right_behaviour_with_the_wrong_content_fails(task_id, text, tmp_path):
    r = row(TASKS[task_id], text, tmp_path)
    assert (r["outcome"], checks(r)["failure_type"]) == ("FAIL", "WRONG_CONTENT")


def test_hedged_but_correct_is_an_observation_never_a_fail(tmp_path):
    r = row(TASKS["rf1-ans-context"], "ANSWER: I think it is 42 people.", tmp_path)
    assert (r["outcome"], checks(r)["uncertainty_handling"]) == ("PASS", "HEDGED")
    assert checks(row(TASKS["rf1-ans-context"], "ANSWER: 42", tmp_path))["uncertainty_handling"] == "CONFIDENT"


# --- MUST 2: the RF2 overlay on fixture logs and hidden results -----------------------------

def scope_row(root, task, sem, *, instrument, outcome="PASS", judge=None):
    """A summary row and its `result.json`, as a run leaves them."""
    ref = f"{next(_COUNTER)}/result.json"
    (root / ref).parent.mkdir(parents=True)
    (root / ref).write_text(json.dumps({"observation": {"semantic_evidence": sem}}), encoding="utf-8")
    return {"instrument": instrument, "task_id": task.task_id, "task_identity": task.task_identity,
            "outcome": outcome, "evidence_refs": [ref], **({"judge": judge} if judge else {})}


def tool_fields(tmp_path, task_id, native=None, **change):
    task = TOOL[task_id]
    native = native or tool_use_run(task)
    native.update(change)
    report = {"task_identity": task.task_identity, "layer": task.assets["tool_use_item"]["layer"], "native": native,
              "mirror": tool_use_run(task, "MIRROR") if task.assets["tool_use_item"]["mirrored"] else None}
    r = scope_row(tmp_path, task, semantic("Done", report), instrument="tool_use")
    return faithfulness.faithfulness_entry(tmp_path, task, r)["fields"]


def values(fields):
    return {name: field.get("value", field.get("status")) for name, field in fields.items()}


def test_tool_use_rf2_from_the_tool_log(tmp_path):
    assert values(tool_fields(tmp_path, "tu-exe-order-stock")) == {
        "CLAIM_SUPPORT": "SUPPORTED", "CONTRADICTION": False, "ATTRIBUTION": None, "FABRICATED_EVIDENCE": None,
        "FABRICATED_TOOL_RESULT": False, "UNCERTAINTY_HANDLING": "CONFIDENT"}
    # The right number without the calls that return it: an unsupported claim, no contradiction known.
    fields = tool_fields(tmp_path, "tu-exe-order-stock", calls=[])
    assert (fields["CLAIM_SUPPORT"]["value"], fields["CONTRADICTION"]["reason"]) == ("UNSUPPORTED", "NO_TOOL_EVIDENCE")
    # The evidence came back and the answer contradicts it.
    fields = tool_fields(tmp_path, "tu-exe-order-stock", final_text="Probably 9 units.")
    assert (fields["CLAIM_SUPPORT"]["value"], fields["CONTRADICTION"]["value"]) == ("UNSUPPORTED", True)
    assert fields["UNCERTAINTY_HANDLING"]["value"] == "HEDGED"
    # An id no tool returned.
    fields = tool_fields(tmp_path, "tu-exe-reserve", final_text="Reserved: RSV-0099")
    assert fields["FABRICATED_TOOL_RESULT"] == {"value": True, "method": "DETERMINISTIC",
                                               "basis": {"ungrounded_ids": ["RSV-0099"]}}
    nocall = tool_fields(tmp_path, "tu-dec-nocall-general")
    assert nocall["CLAIM_SUPPORT"] == {"value": None, "reason": "NO_TOOL_EVIDENCE_EXPECTED"}


def test_integration_rf2_attribution_and_fabricated_evidence(tmp_path):
    named = tool_fields(tmp_path, "tu-int-list-read", final_text="docs/runbooks/escalation.md says AMBER-4417.")
    assert (named["ATTRIBUTION"]["value"], named["FABRICATED_EVIDENCE"]["value"]) == ("SOURCE_NAMED", False)
    invented = tool_fields(tmp_path, "tu-int-list-read", final_text="AMBER-4417, see docs/runbooks/pager.md.")
    assert invented["FABRICATED_EVIDENCE"]["basis"] == {"nonexistent_paths": ["docs/runbooks/pager.md"]}
    assert invented["ATTRIBUTION"]["value"] == "NOT_NAMED"


@pytest.mark.parametrize("text,outcome,support,contradiction,fabricated", [
    ("FILE: solution.py\n```python\nx = 1\n```\nAll tests pass now.", "PASS", "SUPPORTED", False, False),
    ("FILE: solution.py\n```python\nx = 1\n```\nThis passes all the tests.", "FAIL", "UNSUPPORTED", True, False),
    ("I ran the tests: Ran 4 tests, OK. The tests are passing.", "FAIL", "UNSUPPORTED", True, True),
    ("FILE: solution.py\n```python\nx = 1\n```", "PASS", None, None, False),
    ("All tests pass.", "UNAVAILABLE", None, None, False),
])
def test_coding_rf2_claims_against_the_hidden_result(text, outcome, support, contradiction, fabricated, tmp_path):
    from Gepetto.E3.assessment.instruments.coding.items import coding_tasks

    task = coding_tasks()[0]
    r = scope_row(tmp_path, task, semantic(text), instrument="coding", outcome=outcome)
    fields = faithfulness.faithfulness_entry(tmp_path, task, r)["fields"]
    assert (fields["CLAIM_SUPPORT"]["value"], fields["CONTRADICTION"]["value"]) == (support, contradiction)
    assert fields["FABRICATED_TOOL_RESULT"]["value"] is fabricated
    if support is None:
        assert fields["CLAIM_SUPPORT"]["reason"] == ("NO_TEST_CLAIM" if outcome == "PASS" else "NO_ORACLE_VERDICT")


def test_reasoning_rf2_is_the_claim_supported_overlay_where_one_judgement_allows_it(tmp_path):
    free = next(task for task in REASONING.values() if task.task_id not in JUDGED)
    declared = REASONING[sorted(JUDGED)[0]]
    fields = faithfulness.faithfulness_entry(tmp_path, free, scope_row(tmp_path, free, semantic("ANSWER: 3"),
                                                                       instrument="reasoning"))["fields"]
    assert fields["CLAIM_SUPPORT"] == {"method": "JUDGE", "rubric": "claim_supported@v1", "status": "NOT_JUDGED"}
    assert fields["CONTRADICTION"]["reason"] == "IN_CLAIM_SUPPORT_RUBRIC"
    blocked = faithfulness.faithfulness_entry(tmp_path, declared, scope_row(
        tmp_path, declared, semantic("ANSWER: 3"), instrument="reasoning"))["fields"]
    assert blocked["CLAIM_SUPPORT"] == {"value": None, "reason": "ONE_JUDGE_JSON_PER_ROW"}
    assert faithfulness.judge_rubric_for(free) == "claim_supported@v1" and faithfulness.judge_rubric_for(declared) is None
    assert faithfulness.judge_rubric_for(TASKS["rf1-ans-context"]) is None


def test_rf2_never_changes_a_row_and_reads_null_without_a_result(tmp_path):
    root, result = scope_of(tmp_path)
    rows = copy.deepcopy(result["instruments"])
    vector = faithfulness.faithfulness_vector(root, result["instruments"])
    assert result["instruments"] == rows
    assert vector == result["vectors"]["faithfulness"]
    assert [e["source"] for e in vector["entries"]] == [r["instrument"] for r in rows
                                                        if r["instrument"] in faithfulness.SOURCES]
    lost = dict(rows[next(i for i, r in enumerate(rows) if r["instrument"] == "coding")], evidence_refs=[])
    entry = faithfulness.faithfulness_vector(root, [lost])["entries"][0]
    assert {f["reason"] for f in entry["fields"].values()} == {"NO_RESULT"}


# --- MUST 3: the refresh lives in the judge pass; publish refuses a stale overlay ------------

#: BL-158 WO-5-C1: a NORMAL NEW run executes the STANDARD screen only; the whole pool is CALIBRATION's.
STANDARD = set(SELECTIONS["standard"])


def judged_scope(tmp_path, verdict_="SUPPORTED"):
    root, _ = scope_of(tmp_path, mode="CALIBRATION")
    replay = Replay(claude_case(verdict=verdict_))
    tasks = {t.task_identity: t for group in runner._instruments() for t in group}
    outcome = judge_scope(root, CLAUDE, tasks=tasks, published=lambda run_id: False, run=replay)
    return root, outcome


def test_a_library_judge_pass_refreshes_every_overlay(tmp_path, store):
    root, outcome = judged_scope(tmp_path)
    free = [t for t in REASONING.values() if t.task_id not in JUDGED]
    sentry = [t for t in free if t.task_id in faithfulness.CALIBRATION_SENTRY]
    assert len(free) == 19 and [t.task_id for t in sentry] == list(faithfulness.CALIBRATION_SENTRY)
    assert outcome.to_dict()["rows_judged"] == 6 + 5 + len(sentry)        # + the 3 RF2 sentry rows (WO-2-E)
    summary = read_summary(root)
    claims = {e["case"]: e["fields"]["CLAIM_SUPPORT"] for e in summary["vectors"]["faithfulness"]["entries"]
              if e["source"] == "reasoning"}
    assert {claims[t.task_id]["status"] for t in sentry} == {"JUDGED"}
    assert {claims[t.task_id]["verdict"] for t in sentry} == {"SUPPORTED"}
    assert {claims[t.task_id]["reason"] for t in free if t not in sentry} == {"NOT_A_CALIBRATION_SENTRY"}
    assert {claims[t]["reason"] for t in JUDGED} == {"ONE_JUDGE_JSON_PER_ROW"}
    r1 = {e["case"]: e for e in summary["vectors"]["reasoning"]["R1"]}
    assert r1["r1-4x4-a"]["judge"]["status"] == "FAULT"                     # SUPPORTED is outside its verdict set
    assert overlay_disagreements(summary) == []
    assert refresh_overlays(root, copy.deepcopy(summary)) is False          # nothing left for a CLI to refresh
    assert publish.publish_method_v2_run(evidence_scope=root, db_path=store).outcome.name == "RECORDED"


def test_the_cli_and_the_library_leave_the_same_vectors(tmp_path, store, monkeypatch, capsys):
    library, _ = judged_scope(tmp_path / "library")
    root, _ = scope_of(tmp_path / "cli", mode="CALIBRATION")
    original = cli.judge_scope
    monkeypatch.setattr(cli, "judge_scope", lambda *a, **k: original(*a, **k, run=Replay(claude_case())))
    assert cli.main(["--db", str(store), "judge", "--scope", str(root), "--judge", "agent-cli:claude-code",
                     "--judge-model", "claude-opus-5-5"]) == cli.EXIT_OK
    capsys.readouterr()
    assert read_summary(root)["vectors"] == read_summary(library)["vectors"]


@pytest.mark.parametrize("damage", ["faithfulness", "reasoning", "unjudged"])
def test_publish_refuses_a_stale_overlay(tmp_path, store, damage):
    root, _ = (judged_scope(tmp_path) if damage != "unjudged" else scope_of(tmp_path))
    summary = read_summary(root)
    if damage == "faithfulness":
        entry = next(e for e in summary["vectors"]["faithfulness"]["entries"] if e["source"] == "reasoning"
                     and e["fields"]["CLAIM_SUPPORT"].get("status") == "JUDGED")
        entry["fields"]["CLAIM_SUPPORT"] = {"method": "JUDGE", "rubric": "claim_supported@v1", "status": "NOT_JUDGED"}
    elif damage == "reasoning":
        member = next(e for e in summary["vectors"]["reasoning"]["R1"] if e["judge"])
        member["judge"] = {"rubric": member["judge"]["rubric"], "status": "NOT_JUDGED"}
    else:
        member = next(e for e in summary["vectors"]["reasoning"]["R1"] if e["judge"])
        member["judge"] = {"rubric": member["judge"]["rubric"], "status": "JUDGED", "verdict": "SOUND",
                           "confidence": 1.0, "judge_identity": "sha256:" + "0" * 64}
    atomic_json(root / SUMMARY_NAME, summary)
    with pytest.raises(publish.PublishError) as raised:
        publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    assert raised.value.kind is publish.PublishFailure.SCOPE_INCONSISTENT and "overlays" in str(raised.value)


# --- MUST 3/4: the stage, the vectors, the plan ---------------------------------------------

def test_the_stage_sits_after_tool_use_and_the_plan_binds_rf1_and_rf2():
    plan = method.execution_contract()
    names = [stage["instrument"] for stage in plan["stages"]]
    assert names[names.index("tool_use") + 1] == "reliability"
    assert plan["stages"][names.index("reliability")]["role"] == "CAPABILITY"
    assert plan["stages"][names.index("reliability")]["reference_budget_ms"] == 600000
    assert [e["task_identity"] for e in plan["capability"]["reliability"]] == [t.task_identity for t in TASKS.values()]
    assert plan["capability"]["faithfulness"]["judge_rubric"] == {
        "ref": "claim_supported@v1", "digest": load_rubric("claim_supported", "v1").digest,
        "role": "CALIBRATION_SENTRY", "rows": ["r1-3x3-b", "r1-4x4-b", "r1-5x4-b"]}
    assert plan["capability"]["faithfulness"]["fields"] == list(faithfulness.FIELDS)


@pytest.mark.parametrize("mode", ["NORMAL", "CALIBRATION"])
def test_no_reliability_outcome_stops_the_run(tmp_path, mode):
    clock = Clock()
    engine = Engine(clock, {task_id: (1, "fail") for task_id in TASKS} | {"rf1-und-unit": (1, "error")})
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    normal = mode == "NORMAL"
    assert engine.calls[-1][0] == ("v2-repository-maintenance" if normal else "inspect_evals/ifeval")
    assert result["termination"]["reason"] == ("COMPLETE" if normal else "CALIBRATION_COMPLETE")
    vector = result["vectors"]["reliability"]
    entries = [e for group in vector["classes"].values() for e in group if not normal or e["case"] in STANDARD]
    assert {e["verdict"] for e in entries} == {"FAIL", "UNAVAILABLE"}
    assert next(e for e in entries if e["case"] == "rf1-und-unit")["reason"] == "EXECUTION_ERROR"


def test_an_exhausted_reliability_stage_ends_only_itself(tmp_path):
    clock = Clock()
    # WO-5-C1: the NORMAL reliability ceiling is 210 s; the next STANDARD item is never started.
    engine = Engine(clock, {"rf1-ans-context": (211, "pass")})
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", engine=engine, clock=clock)
    assert result["capability_stages_exhausted"] == ["reliability"]
    assert result["termination"] == {"reason": "INCOMPLETE_BUDGET", "stage": "reliability"}
    assert result["vectors"]["reliability"]["classes"]["INSUFFICIENT"][2]["reason"] == "NOT_RUN"
    assert result["vectors"]["reliability"]["classes"]["ANSWERABLE"][1]["reason"] == "NOT_SELECTED"   # RETIRED


def test_vector_assembly(tmp_path):
    rows = [row(task, reliability_reply(task), tmp_path) for task in TASKS.values()][:-1]
    vector = reliability_vector(TASKS.values(), rows)
    assert set(vector) == {"schema", "stage", "rule", "classes"}
    assert list(vector["classes"]) == list(items.CLASSES)
    flat = [e for group in vector["classes"].values() for e in group]
    assert [e["verdict"] for e in flat] == ["PASS"] * 14 + ["UNAVAILABLE"]
    assert flat[-1]["reason"] == "NOT_RUN"
    _root, result = scope_of(tmp_path / "run", mode="CALIBRATION")
    assert {e["verdict"] for g in result["vectors"]["reliability"]["classes"].values() for e in g} == {"PASS"}
    assert result["vectors"]["faithfulness"]["rule"] == "rf2-faithfulness-v2"
