"""BL-158 AP-5 WO-5-A: the D20 Language Sensitivity pairs (concept D20).

Offline: the tasks, the plan binding, the shared oracle and the paired vector;
a full run uses the fake engine of `test_method_v2_runner` (no model, no network).
"""
from Gepetto.E3.assessment import method_v2
from Gepetto.E3.assessment.contracts import AssessmentResult
from Gepetto.E3.assessment.instruments.coding.items import coding_tasks
from Gepetto.E3.assessment.instruments.language.items import PAIRS, language_tasks
from Gepetto.E3.assessment.instruments.language.vector import (
    LANGUAGE_SENSITIVITY_DELTA,
    STAGE,
    language_vector,
)
from Gepetto.E3.assessment.instruments.reasoning.items import reasoning_tasks
from Gepetto.E3.assessment.scoring import evaluate_task
from Gepetto.E3.assessment.tests.test_method_v2_runner import run
from Gepetto.E3.assessment.tests.test_metrics import subject

TASKS = {task.task_id: task for task in language_tasks()}
SOURCES = {task.task_id: task for task in (*reasoning_tasks(), *coding_tasks())}


def test_two_pairs_four_rows_one_oracle_per_pair():
    assert list(TASKS) == ["d20-reasoning-clock-en", "d20-reasoning-clock-de",
                           "d20-coding-moving-average-en", "d20-coding-moving-average-de"]
    assert [instrument for _pair, instrument, _source in PAIRS] == ["reasoning", "coding"]
    for pair, _instrument, source_id in PAIRS:
        en, de, source = TASKS[f"{pair}-en"], TASKS[f"{pair}-de"], SOURCES[source_id]
        # English is the source prompt byte for byte; German says the same in German.
        assert en.inputs["prompt"] == source.inputs["prompt"] != de.inputs["prompt"]
        # One oracle: the same expected and the same oracle-bearing assets as the source.
        assert en.to_dict()["expected"] == de.to_dict()["expected"] == source.to_dict()["expected"]
        for task in (en, de):
            assets = task.to_dict()["assets"]
            assert {k: v for k, v in assets.items() if k != "language_item"} == {
                k: v for k, v in source.to_dict()["assets"].items() if k != "judge_rubric"}
            assert assets["language_item"]["source_task_identity"] == source.task_identity
        assert (en.assets["language_item"]["language"], de.assets["language_item"]["language"]) == ("EN", "DE")


def test_the_machine_read_answer_contract_stays_literal_in_german():
    assert "`ANSWER: <answer>`" in TASKS["d20-reasoning-clock-de"].inputs["prompt"]
    coding = TASKS["d20-coding-moving-average-de"].inputs["prompt"]
    assert "`FILE: <path>`" in coding and "Fehlerbericht" in coding and "Answer format" not in coding
    # The repository the model sees is the same in both languages.
    en = TASKS["d20-coding-moving-average-en"].inputs["prompt"]
    assert en[en.index("FILE: series.py"):en.index("Rules:")] in coding


def test_the_plan_binds_the_stage_and_every_row():
    plan = method_v2.execution_contract()
    assert ("language-sensitivity", "CAPABILITY", 900000) in [
        (s["instrument"], s["role"], s["reference_budget_ms"]) for s in plan["stages"]]
    assert method_v2.STAGE_NAMES.index(STAGE) == method_v2.STAGE_NAMES.index("context") + 1
    assert [entry["task_identity"] for entry in plan["capability"]["language_sensitivity"]] == [
        task.task_identity for task in TASKS.values()]
    assert plan["capability"]["language_rule"].startswith("d20-paired-en-de-v1")


def _reasoning_result(task, text):
    semantic = {"schema_version": 1, "assistant_text": text, "tool_calls": [], "tool_results": [],
                "stop_reason": "stop", "failure": None}
    return AssessmentResult.create(subject=subject(), task=task, observation={"semantic_evidence": semantic},
                                   output={}, run_id="d20", started_at="start", completed_at="end", provenance={})


def test_both_languages_are_judged_by_the_same_oracle():
    for task_id in ("d20-reasoning-clock-en", "d20-reasoning-clock-de"):
        task = TASKS[task_id]
        assert evaluate_task(task=task, result=_reasoning_result(task, "Rechnung...\nANSWER: 09:45")).status.value == "pass"
        assert evaluate_task(task=task, result=_reasoning_result(task, "ANSWER: 09:40")).status.value == "fail"


def _row(task, outcome, output_tokens, wall_ms):
    return {"instrument": STAGE, "task_identity": task.task_identity, "outcome": outcome,
            "observed_wall_ms": wall_ms, "attribution": {"attribution": "MODEL"},
            "metrics": {"input_tokens": 100, "output_tokens": output_tokens, "reasoning_tokens": None,
                        "throughput_tokens_per_second": 20.0, "throughput_kind": "END_TO_END",
                        "ttft_seconds": None, "wall_seconds": wall_ms / 1000}}


def test_the_vector_pairs_the_languages_and_flags_a_verdict_delta():
    tasks = list(TASKS.values())
    rows = [_row(tasks[0], "PASS", 200, 10000), _row(tasks[1], "FAIL", 300, 15000),
            _row(tasks[2], "PASS", 500, 20000)]
    vector = language_vector(tasks, rows)
    reasoning, coding = vector["pairs"]
    assert (vector["schema"], vector["stage"]) == ("language-sensitivity-vector-v1", STAGE)
    assert reasoning["delta"] == {"outcome_differs": True, "output_tokens_ratio": 1.5, "wall_ratio": 1.5}
    assert reasoning["observation"] == LANGUAGE_SENSITIVITY_DELTA
    assert reasoning["languages"]["DE"]["output_tokens"] == 300
    # A row never reached: no verdict delta, NOT_RUN.
    assert coding["languages"]["DE"]["reason"] == "NOT_RUN"
    assert (coding["delta"]["outcome_differs"], coding["observation"]) == (None, None)


def test_a_full_run_records_the_four_rows_and_the_vector(tmp_path):
    result, _engine = run(tmp_path)
    rows = [row for row in result["instruments"] if row["instrument"] == STAGE]
    assert [row["task_id"] for row in rows] == list(TASKS)
    vector = result["vectors"][STAGE]
    # The fake engine's "Done" has no ANSWER line (both FAIL); its coding report passes (both PASS).
    assert [(pair["pair"], pair["languages"]["EN"]["outcome"], pair["languages"]["DE"]["outcome"],
             pair["observation"]) for pair in vector["pairs"]] == [
        ("d20-reasoning-clock", "FAIL", "FAIL", None), ("d20-coding-moving-average", "PASS", "PASS", None)]
    # The source stages' vectors stay their own pools.
    assert all(case["case"] not in TASKS for case in result["vectors"]["coding"]["cases"])
