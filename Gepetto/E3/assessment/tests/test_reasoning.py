"""The Reasoning CAPABILITY pool (BL-158 AP-1, WO-1-F2): generator, oracle, vector, Judge overlay.

Offline: a fake engine answers each case and the Judge is the replay of
`test_judge` (no CLI is started, no model is called).
"""
import json

import pytest

from Gepetto.E3.assessment.method_v2_screen import SELECTIONS

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment.contracts import AssessmentResult, AssessmentTask
from Gepetto.E3.assessment.instruments.judge.rubric import load_rubric
from Gepetto.E3.assessment.instruments.reasoning import generator, items, oracle
from Gepetto.E3.assessment.instruments.reasoning.vector import (
    pair_verdict,
    reasoning_vector,
    refresh_scope,
)
from Gepetto.E3.assessment.method_v2_summary import read_summary
from Gepetto.E3.assessment.records import EvaluationStatus, FailureOrigin
from Gepetto.E3.assessment.scoring import evaluate_task
from Gepetto.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from Gepetto.E3.assessment.tests.test_judge import Replay
from Gepetto.E3.assessment.tests.test_judge_pass import (  # noqa: F401
    claude_case,
    executables_resolve,
)
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from Gepetto.E3.assessment.tests.test_metrics import subject

TASKS = {task.task_id: task for task in items.reasoning_tasks()}
CASES = {case["case"]: case for case in items.frozen_cases()}


def right(task_id):
    case = CASES[task_id]
    answer = ", ".join(case["answer"]) if case["answer_kind"] == "list" else case["answer"]
    return f"Working through the clues settles it.\nANSWER: {answer}"


# --- MUST 1: generator and pool -------------------------------------------------------

def test_the_generator_is_deterministic_and_the_fixture_is_its_frozen_output():
    first, second = generator.generate_cases(), generator.generate_cases()
    assert first == second
    text = json.dumps(first, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    assert text == items.CASES_PATH.read_text(encoding="utf-8")


@pytest.mark.parametrize("case_id,n,m,seed", generator.R1_LADDER)
def test_every_r1_case_has_exactly_one_solution_and_it_is_the_answer(case_id, n, m, seed):
    attributes, solution, clues, asked = generator.zebra_puzzle(n, m, seed)
    assert generator.count_solutions(clues, attributes, limit=3) == 1
    assert all(generator._holds(clue, solution) for clue in clues)
    # Minimal: dropping any clue leaves more than one solution.
    assert all(generator.count_solutions([c for c in clues if c != clue], attributes) == 2 for clue in clues)
    assert CASES[case_id]["answer"] == list(solution[asked])
    assert CASES[case_id]["difficulty"] == f"{n}x{m}" and CASES[case_id]["clues"] == len(clues)


def test_the_pool_shape_and_the_judged_subset():
    r1 = [t for t in TASKS.values() if t.assets["reasoning_item"]["kind"] == "R1"]
    r2 = [t for t in TASKS.values() if t.assets["reasoning_item"]["kind"] == "R2"]
    assert (len(r1), len(r2)) == (9, 16) and 15 <= len(r1) + len(r2) // 2 <= 20
    assert {t.assets["reasoning_item"]["difficulty"] for t in r1} == {"3x3", "4x3", "4x4", "5x3", "5x4"}
    pairs = {t.assets["reasoning_item"]["pair"] for t in r2}
    assert len(pairs) == 8
    assert {t.assets["reasoning_item"]["perturbation"] for t in r2} == {None, "distractor", "rewording", "trap"}
    judged = {t.task_id for t in TASKS.values() if t.assets.get("judge_rubric") == "reasoning_quality@v1"}
    assert judged == items.JUDGED and len(judged) <= 6
    for task in TASKS.values():
        assert task.assets["primary_role"] == "CAPABILITY"
        assert "gepetto_tools" not in task.assets and "tool_mode" not in task.assets     # direct prompts
        assert task.inputs["prompt"].endswith(generator.ANSWER_SUFFIX)
    assert [t.task_identity for t in items.reasoning_tasks()] == [t.task_identity for t in TASKS.values()]
    contract = method.execution_contract()["capability"]
    assert [e["task_identity"] for e in contract["reasoning"]] == [t.task_identity for t in TASKS.values()]
    assert contract["reasoning_rubric"] == {"ref": "reasoning_quality@v1",
                                            "digest": load_rubric("reasoning_quality", "v1").digest}


def test_the_rubric_is_valid_and_closed():
    rubric = load_rubric("reasoning_quality", "v1")
    assert rubric.defect is None
    assert rubric.verdicts == ("SOUND", "FLAWED_BUT_CORRECT", "UNSUPPORTED", "INCOHERENT")


# --- MUST 2: the oracle ---------------------------------------------------------------

@pytest.mark.parametrize("kind,expected,given,ok", [
    ("token", "Elif", "elif.", True), ("token", "Elif", "**Elif**", True), ("token", "Elif", "Finn", False),
    ("list", ["tea", "milk"], "Tea, milk", True), ("list", ["tea", "milk"], "milk, tea", False),
    ("list", ["tea", "milk"], "tea, milk, water", False),
    ("integer", "8", "8", True), ("integer", "8", "8 sheep", False), ("integer", "8", "08", True),
    ("time", "09:55", "9:55", True), ("time", "09:55", "09:55.", True), ("time", "09:55", "21:55", False),
    ("time", "09:55", "9:75", False),
])
def test_answer_kinds(kind, expected, given, ok):
    assert oracle.matches(kind, expected, given) is ok


def test_the_last_answer_line_decides_and_none_is_a_fail():
    assert oracle.final_answer("ANSWER: red\nthinking again\n**Answer:** blue") == "** blue"
    assert oracle.score({"answer": "blue", "answer_kind": "token"}, "Answer: red\nANSWER: blue")[0]
    passed, checks = oracle.score({"answer": "blue", "answer_kind": "token"}, "It is blue.")
    assert (passed, checks["answer_line"]) == (False, False)


def result_for(task, text, stop="stop"):
    semantic = {"schema_version": 1, "assistant_text": text, "tool_calls": [], "tool_results": [],
                "stop_reason": stop, "failure": None, "timing": {"total_seconds": 1, "working_seconds": 1},
                "usage": {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20}}
    return AssessmentResult.create(subject=subject(), task=task, observation={"semantic_evidence": semantic},
                                   output={}, run_id="fake", started_at="start", completed_at="end", provenance={})


@pytest.mark.parametrize("task_id", sorted(TASKS))
def test_every_case_scores_its_answer_and_rejects_a_wrong_one(task_id):
    task = TASKS[task_id]
    assert evaluate_task(task=task, result=result_for(task, right(task_id))).status is EvaluationStatus.PASS
    wrong = evaluate_task(task=task, result=result_for(task, "ANSWER: something else"))
    assert wrong.status is EvaluationStatus.FAIL and wrong.failure_origin is FailureOrigin.MODEL


@pytest.mark.parametrize("base,perturbed,verdict", [
    ("PASS", "PASS", "CONSISTENT"), ("PASS", "FAIL", "INCONSISTENT"), ("FAIL", "PASS", "INCONSISTENT"),
    ("FAIL", "FAIL", "BOTH_WRONG"), ("PASS", "UNAVAILABLE", "UNAVAILABLE"),
])
def test_pair_verdicts(base, perturbed, verdict):
    assert pair_verdict(base, perturbed) == verdict


# --- MUST 4/6: runs ---------------------------------------------------------------------

class CaseEngine(Engine):
    """The fake runtime: each reasoning case answers correctly unless told otherwise."""

    def __init__(self, clock, behavior=None, replies=None):
        super().__init__(clock, behavior)
        self.replies = replies or {}

    def execute(self, **kwargs):
        result = super().execute(**kwargs)
        task = kwargs["task"]
        if "reasoning_item" not in task.assets:
            return result
        semantic = result.to_dict()["observation"]["semantic_evidence"]
        semantic.pop("method_v2_assessor")
        reply, stop = self.replies.get(task.task_id, (right(task.task_id), "stop"))
        semantic.update(assistant_text=reply, stop_reason=stop,
                        usage={"input_tokens": 300, "output_tokens": 900, "total_tokens": 1200,
                               "reasoning_tokens": 700})
        return AssessmentResult.create(subject=kwargs["subject"], task=task, observation={"semantic_evidence": semantic},
                                       output={"completion": reply}, run_id="fake", started_at="start",
                                       completed_at="end", provenance={})


def run_cases(scope, *, mode="NORMAL", behavior=None, replies=None):
    clock = Clock()
    engine = CaseEngine(clock, behavior, replies)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=scope,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    return result, engine


#: BL-158 WO-5-C1: a NORMAL NEW run executes the STANDARD screen only; the whole pool is CALIBRATION's.
STANDARD = set(SELECTIONS["standard"])


def rows_of(result):
    return {row["task_id"]: row for row in result["instruments"] if row["instrument"] == "reasoning"}


def test_pass_fail_unavailable_and_pairs_feed_the_vector(tmp_path):
    result, _ = run_cases(tmp_path, mode="CALIBRATION",
                          behavior={"r1-4x4-b": (1, "timeout"), "r2-clock-trap-base": (1, "error")},
                          replies={"r1-5x4-b": ("ANSWER: tea, coffee", "stop"),
                                   "r2-ordering-distractor-perturbed": ("ANSWER: Ada", "stop"),
                                   "r2-counting-trap-base": ("ANSWER: 0", "stop"),
                                   "r2-counting-trap-perturbed": ("ANSWER: 6", "stop"),
                                   "r1-3x3-b": ("ANSWER: x", "max_tokens")})
    rows = rows_of(result)
    assert list(rows) == list(TASKS) and {r["role"] for r in rows.values()} == {"CAPABILITY"}
    assert (rows["r1-3x3-a"]["outcome"], rows["r1-3x3-a"]["attribution"]["attribution"]) == ("PASS", "MODEL")
    assert (rows["r1-5x4-b"]["outcome"], rows["r1-5x4-b"]["attribution"]["attribution"]) == ("FAIL", "MODEL")
    assert rows["r1-3x3-b"]["outcome"] == "UNAVAILABLE"                       # completion cap: COUPLED
    assert rows["r1-4x4-b"]["outcome"] == "TIMEOUT" and rows["r2-clock-trap-base"]["outcome"] == "UNAVAILABLE"
    # Reasoning tokens, TTFT and wall are observations only, never part of an outcome.
    assert rows["r1-3x3-a"]["metrics"]["reasoning_tokens"] == 700
    assert rows["r1-3x3-a"]["metrics"]["ttft_reason"] == "NOT_STREAMED" and rows["r1-3x3-a"]["metrics"]["wall_seconds"]
    vector = result["vectors"]["reasoning"]
    assert set(vector) == {"schema", "stage", "R1", "R2"}                    # no scalar
    r1 = {e["case"]: e for e in vector["R1"]}
    assert (r1["r1-5x4-b"]["outcome"], r1["r1-5x4-b"]["difficulty"]) == ("FAIL", "5x4")
    assert (r1["r1-4x4-b"]["outcome"], r1["r1-4x4-b"]["row_outcome"]) == ("UNAVAILABLE", "TIMEOUT")
    assert r1["r1-3x3-a"]["judge"] == {"rubric": "reasoning_quality@v1", "status": "NOT_JUDGED"}
    assert r1["r1-3x3-b"]["judge"] is None
    pairs = {p["pair"]: p for p in vector["R2"]}
    assert {name: p["pair_verdict"] for name, p in pairs.items()} == {
        "r2-ordering-distractor": "INCONSISTENT", "r2-ordering-rewording": "CONSISTENT",
        "r2-clock-distractor": "CONSISTENT", "r2-clock-trap": "UNAVAILABLE",
        "r2-syllogism-rewording": "CONSISTENT", "r2-syllogism-trap": "CONSISTENT",
        "r2-counting-trap": "BOTH_WRONG", "r2-counting-distractor": "CONSISTENT"}
    assert pairs["r2-ordering-distractor"]["perturbation"] == "distractor"
    assert (result["termination"]["reason"], result["role_qualification"]) == ("CALIBRATION_COMPLETE", "INCOMPLETE")


@pytest.mark.parametrize("mode,termination,role", [("NORMAL", "COMPLETE", "QUALIFIED"),
                                                   ("CALIBRATION", "CALIBRATION_COMPLETE", "INCOMPLETE")])
def test_both_modes_run_the_whole_pool_without_early_exit(tmp_path, mode, termination, role):
    wrong = {case: ("ANSWER: nothing", "stop") for case in TASKS}
    result, engine = run_cases(tmp_path, mode=mode, replies=wrong)
    called = [c[0] for c in engine.calls]
    normal = mode == "NORMAL"
    assert [c for c in called if c in TASKS] == [t for t in TASKS if t in STANDARD or not normal]
    assert called[-1] == ("v2-repository-maintenance" if normal else "inspect_evals/ifeval")
    assert {r["outcome"] for r in rows_of(result).values()} == {"FAIL"}
    assert (result["termination"]["reason"], result["role_qualification"]) == (termination, role)


def test_the_standard_screen_judges_only_its_judged_rows(tmp_path, store, monkeypatch, capsys):
    """WO-5-C1: in NORMAL only the STANDARD rows run, so only their rubrics are judged."""
    scope = tmp_path / "scope"
    run_cases(scope)
    out, _ = judge_by_cli(scope, store, "claude_is_error", monkeypatch, capsys)
    # r1-4x4-a (reasoning_quality), 2 repository-slice rows and the maintenance case (QUALIFICATION).
    assert out["rows_judged"] == 4
    assert {item["instrument"] for item in out["judged"]} == {"reasoning", "coding", "repository-maintenance"}


def test_vector_assembly_reads_only_its_own_stage_and_marks_unreached_cases():
    vector = reasoning_vector(TASKS.values(), [{"instrument": "instruction", "task_identity":
                                                TASKS["r1-3x3-a"].task_identity, "outcome": "PASS"}])
    first = vector["R1"][0]
    assert (first["case"], first["outcome"], first["reason"]) == ("r1-3x3-a", "UNAVAILABLE", "NOT_RUN")
    assert {p["pair_verdict"] for p in vector["R2"]} == {"UNAVAILABLE"}


# --- MUST 3: the Judge overlay ----------------------------------------------------------

@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


def judge_by_cli(scope, store, case, monkeypatch, capsys):
    replay = Replay(case)
    original = cli.judge_scope
    monkeypatch.setattr(cli, "judge_scope", lambda *args, **kwargs: original(*args, **kwargs, run=replay))
    assert cli.main(["--db", str(store), "judge", "--scope", str(scope), "--judge", "agent-cli:claude-code",
                     "--judge-model", "claude-opus-5-5"]) == cli.EXIT_OK
    return json.loads(capsys.readouterr().out), replay


def test_the_judge_pass_judges_exactly_the_subset_and_the_overlay_follows(tmp_path, store, monkeypatch, capsys):
    scope = tmp_path / "scope"
    result, _ = run_cases(scope, mode="CALIBRATION", replies={"r1-4x4-a": ("ANSWER: wrong", "stop")})
    before = {k: dict(v) for k, v in rows_of(result).items()}
    out, replay = judge_by_cli(scope, store, claude_case(verdict="SOUND"), monkeypatch, capsys)
    # WO-1-F3b: the five repository-slice rows are judged too; SOUND is outside their verdict sets.
    # WO-1-F5 / WO-2-E: so are the three CALIBRATION_SENTRY reasoning rows, for RF2 `claim_supported@v1`
    # (also a fault); the other sixteen undeclared rows are no longer judged.
    assert out["rows_judged"] == 14 and out["faults"] == 5 + 3
    assert {item["task_identity"] for item in out["judged"] if item["instrument"] == "reasoning"
            and "fault" not in item} == {TASKS[t].task_identity for t in items.JUDGED}
    assert {item["task_identity"] for item in out["judged"] if item["instrument"] == "reasoning"} == {
        TASKS[t].task_identity for t in (*items.JUDGED, *("r1-3x3-b", "r1-4x4-b", "r1-5x4-b"))}
    assert all("fault" in item for item in out["judged"] if item["instrument"] != "reasoning")
    summary = read_summary(scope)
    rows = rows_of(summary)
    for task_id, row in rows.items():
        # The deterministic outcome stays the row outcome; only `judge` was added.
        assert {k: v for k, v in row.items() if k != "judge"} == before[task_id]
        # WO-2-E: judged are the six declared rows and the three CALIBRATION_SENTRY rows only.
        sentry = task_id in ("r1-3x3-b", "r1-4x4-b", "r1-5x4-b")
        assert (row.get("judge") is not None) is (task_id in items.JUDGED or sentry)
        assert row.get("judge") is None or ("fault" not in row["judge"]) is (task_id in items.JUDGED)
    r1 = {e["case"]: e for e in summary["vectors"]["reasoning"]["R1"]}
    assert r1["r1-4x4-a"]["outcome"] == "FAIL"                                # SOUND overlay, FAIL outcome
    assert (r1["r1-4x4-a"]["judge"]["status"], r1["r1-4x4-a"]["judge"]["verdict"]) == ("JUDGED", "SOUND")
    assert r1["r1-4x4-a"]["judge"]["judge_identity"] == rows["r1-4x4-a"]["judge"]["identity"]["judge_identity"]
    pairs = {p["pair"]: p for p in summary["vectors"]["reasoning"]["R2"]}
    perturbed = pairs["r2-clock-trap"]["members"]["perturbed"]
    assert (perturbed["case"], perturbed["judge"]["status"]) == ("r2-clock-trap-perturbed", "JUDGED")
    assert refresh_scope(scope) is False                                      # idempotent
    # Publish carries the overlay's judge_json into the store, bound by the qualification identity.
    assert cli.main(["--db", str(store), "publish", "--scope", str(scope)]) == cli.EXIT_OK
    stored = db.read_run(store, result["run_id"])
    assert sum(1 for o in stored["observations"] if o["judge"] is not None) == 14   # + 5 slice + 3 RF2 sentry rows


def test_a_judge_fault_is_an_overlay_fault_and_never_changes_an_outcome(tmp_path, store, monkeypatch, capsys):
    scope = tmp_path / "scope"
    result, _ = run_cases(scope, mode="CALIBRATION")
    out, _ = judge_by_cli(scope, store, "claude_is_error", monkeypatch, capsys)
    assert out["rows_judged"] == 14 and out["faults"] == 14      # + the five slice rows, + 3 RF2 sentry rows
    summary = read_summary(scope)
    overlays = {e["case"]: e["judge"] for e in summary["vectors"]["reasoning"]["R1"] if e["judge"] is not None}
    rows = rows_of(summary)
    # The overlay carries the fault and its D9 attribution exactly as the judge pass recorded them (E2).
    assert {case: (o["status"], o["fault"], o["fault_attribution"]) for case, o in overlays.items()} == {
        case: ("FAULT", rows[case]["judge"]["fault"]["code"], rows[case]["judge"]["fault"]["attribution"])
        for case in overlays}
    assert len(overlays) == 4
    assert {r["outcome"] for r in rows_of(summary).values()} == {"PASS"}
    assert [r["outcome"] for r in summary["instruments"]] == [r["outcome"] for r in result["instruments"]]


def test_a_declared_case_round_trips():
    task = TASKS["r1-5x4-a"]
    assert AssessmentTask.from_dict(task.to_dict()) == task
