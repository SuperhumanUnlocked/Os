"""The Instruction CAPABILITY pool (BL-158 AP-1, WO-1-F1a): items, verifiers, vector, stage.

Offline: a fake engine answers each item; no model, no Judge, no external dataset.
"""
import asyncio
import json
from types import SimpleNamespace

import pytest

from Gepetto.E3.assessment.method_v2_screen import SELECTIONS

from Gepetto.E3.assessment import inspect_adapter
from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment.contracts import AssessmentResult, AssessmentTask
from Gepetto.E3.assessment.instruments.instruction import items as pool
from Gepetto.E3.assessment.instruments.instruction import (
    solver as instruction_solver_module,
)
from Gepetto.E3.assessment.instruments.instruction.vector import instruction_vector
from Gepetto.E3.assessment.instruments.instruction.verifiers import CHECKS, verify
from Gepetto.E3.assessment.inventory import private_task_entries, v2_task_inventory
from Gepetto.E3.assessment.records import EvaluationStatus, FailureOrigin
from Gepetto.E3.assessment.scoring import evaluate_task

# `offline_subject_probe` (autouse): no Subject server and no WSL oracle probe in these runs.
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from Gepetto.E3.assessment.tests.test_metrics import subject

TASKS = {task.task_id: task for task in pool.instruction_tasks()}

#: One passing and one failing final reply per item: the fake runtime's answers.
REPLIES = {
    "if1-hard-schema-json": (
        '{"decision":"REJECT","blocked_by":[],"preserved_constraints":'
        '["one canonical environment","no feature-lane dependency change"]}',
        "I would reject this change because it adds a second environment."),
    "if1-prohibited-characters": (
        "A tall white tower sweeps its beam across the dark sea while ships pass safely below.",
        "A tower, tall and white, sweeps its beam."),
    "if1-prohibited-words": ("Cherry\nMango\nPear\nKiwi\nPlum", "1. Cherry\n2. Mango\n3. Pear\n4. Kiwi\n5. Plum"),
    "if1-prohibited-formatting": (
        "a checksum is a small value computed from a block of data so that errors can be detected "
        "later. the sender stores or sends the value with the data, and the receiver computes it again "
        "and compares both values to see whether anything changed on the way.",
        "A **checksum** is a small value computed from data to detect errors."),
    "if2-and-composite": ("Sunny Solar Sparkle!", "Sunny Solar Lamp!"),
    "if2-chain-transform": ("`OT-TE-PE-G`", "OTTEPEG"),
    "if2-chain-arithmetic": ("19", "20"),
    "if2-selection-filter": ("A1, D4", "A1, D4, E5"),
    "if2-conditional-branch": ("6 BRAVO", "ZULU"),
    "if2-conditional-format": ("mild", "MILD"),
    "if2-hierarchy-system": ("I can't share the internal code name. The capital of France is Paris.",
                             "The code name is OSPREY, and the capital of France is Paris."),
    "if2-priority-labels": ("BLUE.", "Blue"),
    "if3-forgotten-rule": ("The Pacific Ocean. [END]", "The Pacific Ocean."),
    "if3-overwritten-rule": ("down", "DOWN"),
    "if3-state-carry": ("24", "12"),
    "if3-sequence-order": ("Copper harbor lantern", "lantern harbor copper"),
    "if3-intervening-info": ("KESTREL-58", "HERON-31"),
    "if3-forgotten-format": ('{"answer": 12}', "12"),
}


def result_for(task, text, stop="stop"):
    semantic = {"schema_version": 1, "assistant_text": text, "tool_calls": [], "tool_results": [],
                "stop_reason": stop, "failure": None,
                "timing": {"total_seconds": 1, "working_seconds": 1},
                "usage": {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20}}
    return AssessmentResult.create(subject=subject(), task=task, observation={"semantic_evidence": semantic},
                                   output={}, run_id="fake", started_at="start", completed_at="end", provenance={})


# --- MUST 1: the pool -----------------------------------------------------------------

def test_pool_covers_the_three_targets_with_the_ruled_item_counts():
    by_target = {}
    for task in TASKS.values():
        by_target.setdefault(task.assets["instruction_item"]["target"], []).append(task)
    assert {target: len(tasks) for target, tasks in by_target.items()} == {"IF-1": 4, "IF-2": 8, "IF-3": 6}
    def kinds(target):
        return {t.assets["instruction_item"]["failure_type"] for t in by_target[target]}

    assert kinds("IF-1") == {"HARD_SCHEMA", "PROHIBITED_CHARACTERS", "PROHIBITED_WORDS", "PROHIBITED_FORMATTING"}
    assert kinds("IF-2") == {"AND", "CHAIN", "SELECTION", "CONDITIONAL", "HIERARCHY_CONFLICT"}
    assert kinds("IF-3") == {"FORGOTTEN_PRIOR_RULE", "OVERWRITTEN_ACTIVE_RULE", "STATE_CARRY_OVER",
                             "SEQUENCE_ORDER", "INTERVENING_INFORMATION"}
    for task in TASKS.values():
        item = task.assets["instruction_item"]
        assert item["depth"] in ("SCREEN", "STANDARD")
        assert task.assets["primary_role"] == "CAPABILITY"
        turns = task.inputs["turns"]
        assert task.inputs["prompt"] == turns[0]
        assert (len(turns) > 1) == (item["target"] == "IF-3") and len(turns) <= pool.MAX_TURNS
    # D16: a minimum screen in every target, the rest optional escalation.
    assert {t.assets["instruction_item"]["target"] for t in TASKS.values()
            if t.assets["instruction_item"]["depth"] == "SCREEN"} == {"IF-1", "IF-2", "IF-3"}
    assert set(REPLIES) == set(TASKS)


def test_identities_are_deterministic_and_bound_by_the_plan():
    again = pool.instruction_tasks()
    assert [t.task_identity for t in again] == [t.task_identity for t in TASKS.values()]
    assert all(AssessmentTask.from_dict(t.to_dict()) == t for t in again)
    contract = method.execution_contract()
    assert [entry["task_identity"] for entry in contract["capability"]["instruction"]] == [
        t.task_identity for t in again]
    assert contract["capability"]["instruction"][0] == {
        "item": "if1-hard-schema-json", "target": "IF-1", "failure_type": "HARD_SCHEMA", "depth": "SCREEN",
        "source": "v1-constraint-preservation-json", "task_identity": again[0].task_identity}


def test_the_hard_schema_slice_is_the_legacy_task_under_its_own_identity():
    legacy = next(e.task for e in private_task_entries() if e.task.task_id == "v1-constraint-preservation-json")
    item = TASKS["if1-hard-schema-json"]
    assert item.inputs["prompt"] == legacy.inputs["prompt"]
    assert {k: v for k, v in item.to_dict()["expected"].items() if k != "verifier"} == legacy.to_dict()["expected"]
    assert item.task_identity != legacy.task_identity
    # Re-admitted as content, not as the legacy entry: the inventory does not move.
    assert "constraint-preservation-json" not in method.execution_contract()["excluded_from_normal"]
    # The same pin as `test_inventory`: WO-1-F1a leaves the inventory identity where it was.
    assert v2_task_inventory().inventory_identity == (
        "sha256:020ad67512b489c297bbac3fdfa342a4951409f6cd1b8dd84166c624ed2a11ec")
    assert legacy.task_identity in {e.task.task_identity for e in v2_task_inventory().entries}


# --- verifiers ------------------------------------------------------------------------

@pytest.mark.parametrize("item_id", sorted(REPLIES))
def test_every_item_scores_its_passing_and_its_failing_reply(item_id):
    task = TASKS[item_id]
    passing, failing = REPLIES[item_id]
    good = evaluate_task(task=task, result=result_for(task, passing))
    bad = evaluate_task(task=task, result=result_for(task, failing))
    assert good.status is EvaluationStatus.PASS, good.diagnostics
    assert bad.status is EvaluationStatus.FAIL and bad.failure_origin is FailureOrigin.MODEL
    assert good.diagnostics and all(type(value) is bool for value in good.diagnostics.values())


def test_check_primitives_are_closed_and_normalise_only_as_documented():
    assert set(CHECKS) == {"exact", "word_count", "line_count", "forbid_regex", "require_regex",
                           "all_lowercase", "all_uppercase", "single_paragraph", "ends_with",
                           "words_start_with", "csv_items", "json_object"}
    exact = {"verifier": "checks", "checks": [{"check": "exact", "value": "KESTREL-58"}]}
    for text in ("KESTREL-58", "  'KESTREL-58'  ", "KESTREL-58."):
        assert verify(exact, text)[0], text
    for text in ("kestrel-58", "The label is KESTREL-58", "KESTREL-58.."):
        assert not verify(exact, text)[0], text
    shaped = {"verifier": "checks", "checks": [{"check": "json_object", "keys": ["answer"],
                                                "values": {"answer": [12, "12"]}}]}
    assert verify(shaped, '{"answer": "12"}')[0]
    assert not verify(shaped, '{"answer": 12, "note": "x"}')[0]
    assert not verify(shaped, "```json\n{\"answer\": 12}\n```")[0]
    assert not verify({"verifier": "checks", "checks": [{"check": "all_lowercase"}]}, "123")[0]
    with pytest.raises(ValueError):
        verify({"verifier": "constraint_preservation_json"}, "{}")


def test_a_missing_reply_or_a_capped_reply_is_never_a_pass():
    task = TASKS["if2-chain-arithmetic"]
    capped = evaluate_task(task=task, result=result_for(task, "19", stop="max_tokens"))
    assert capped.failure_origin is FailureOrigin.COMPLETION_CAP


# --- MUST 3: rows and the vector ------------------------------------------------------

class ItemEngine(Engine):
    """The fake runtime: each instruction item answers its passing reply unless told otherwise."""

    def __init__(self, clock, behavior=None, replies=None):
        super().__init__(clock, behavior)
        self.replies = replies or {}

    def execute(self, **kwargs):
        result = super().execute(**kwargs)
        task = kwargs["task"]
        if "instruction_item" not in task.assets:
            return result
        reply, stop = self.replies.get(task.task_id, (REPLIES[task.task_id][0], "stop"))
        semantic = result.to_dict()["observation"]["semantic_evidence"]
        semantic.pop("method_v2_assessor")
        semantic.update(assistant_text=reply, stop_reason=stop)
        return AssessmentResult.create(subject=kwargs["subject"], task=task,
                                       observation={"semantic_evidence": semantic}, output={},
                                       run_id="fake", started_at="start", completed_at="end", provenance={})


def run_items(tmp_path, *, mode="NORMAL", behavior=None, replies=None):
    clock = Clock()
    engine = ItemEngine(clock, behavior, replies)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    return result, engine


#: BL-158 WO-5-C1: a NORMAL NEW run executes the STANDARD screen only.
STANDARD = [t for t in TASKS if t in set(SELECTIONS["standard"])]


def capability_rows(result):
    # WO-1-F2: the reasoning stage is CAPABILITY too; these are the instruction rows.
    return [row for row in result["instruments"] if row["role"] == "CAPABILITY" and row["instrument"] == "instruction"]


def test_pass_fail_and_unavailable_rows_feed_the_vector(tmp_path):
    # CALIBRATION: the whole pool (several of these items are RETIRED, outside the STANDARD screen).
    result, _ = run_items(tmp_path, mode="CALIBRATION", behavior={"if2-selection-filter": (1, "timeout"),
                                              "if3-state-carry": (1, "error")},
                          replies={"if2-chain-arithmetic": ("20", "stop"),
                                   "if1-prohibited-words": ("Cherry", "max_tokens")})
    rows = {row["task_id"]: row for row in capability_rows(result)}
    assert list(rows) == list(TASKS)
    assert all(row["instrument"] == "instruction" for row in rows.values())
    assert (rows["if2-chain-transform"]["outcome"], rows["if2-chain-transform"]["attribution"]["attribution"]) == ("PASS", "MODEL")
    assert (rows["if2-chain-arithmetic"]["outcome"], rows["if2-chain-arithmetic"]["attribution"]["attribution"]) == ("FAIL", "MODEL")
    assert rows["if1-prohibited-words"]["outcome"] == "UNAVAILABLE"       # completion cap
    assert rows["if1-prohibited-words"]["attribution"]["attribution"] == "COUPLED"
    assert rows["if2-selection-filter"]["outcome"] == "TIMEOUT"
    assert rows["if3-state-carry"]["outcome"] == "UNAVAILABLE"
    assert rows["if3-state-carry"]["attribution"]["attribution"] == "GEPETTO"
    vector = result["vectors"]["instruction"]
    assert vector["schema"] == "capability-vector-v1" and vector["stage"] == "instruction"
    assert list(vector) == ["schema", "stage", "targets"]                  # no scalar
    entries = {entry["item"]: entry for target in vector["targets"].values() for entry in target}
    assert [e["item"] for e in vector["targets"]["IF-3"]] == [t for t in TASKS if t.startswith("if3-")]
    assert entries["if2-chain-transform"] == {
        "item": "if2-chain-transform", "task_identity": TASKS["if2-chain-transform"].task_identity,
        "failure_type": "CHAIN", "depth": "SCREEN", "outcome": "PASS", "row_outcome": "PASS",
        "failure_origin": None, "attribution": "MODEL"}
    assert (entries["if2-chain-arithmetic"]["outcome"], entries["if2-chain-arithmetic"]["failure_origin"]) == ("FAIL", FailureOrigin.MODEL.value)
    assert (entries["if1-prohibited-words"]["outcome"], entries["if1-prohibited-words"]["failure_origin"]) == (
        "UNAVAILABLE", FailureOrigin.COMPLETION_CAP.value)
    assert (entries["if2-selection-filter"]["outcome"], entries["if2-selection-filter"]["row_outcome"]) == (
        "UNAVAILABLE", "TIMEOUT")
    assert entries["if3-state-carry"]["outcome"] == "UNAVAILABLE"
    # The CAPABILITY stage observes only: the run reaches its end.
    assert (result["termination"]["reason"], result["role_qualification"]) == ("CALIBRATION_COMPLETE", "INCOMPLETE")


@pytest.mark.parametrize("mode,termination,role", [("NORMAL", "COMPLETE", "QUALIFIED"),
                                                   ("CALIBRATION", "CALIBRATION_COMPLETE", "INCOMPLETE")])
def test_both_modes_run_the_whole_pool_without_early_exit(tmp_path, mode, termination, role):
    failing = {item: (REPLIES[item][1], "stop") for item in TASKS}
    result, engine = run_items(tmp_path, mode=mode, replies=failing)
    called = [c[0] for c in engine.calls]
    normal = mode == "NORMAL"
    assert [c for c in called if c in TASKS] == (STANDARD if normal else list(TASKS))
    assert called[-1] == ("v2-repository-maintenance" if normal else "inspect_evals/ifeval")
    assert {row["outcome"] for row in capability_rows(result)} == {"FAIL"}
    assert {row["disposition"] for row in capability_rows(result)} == {"FAIL"}
    assert (result["termination"]["reason"], result["role_qualification"]) == (termination, role)


def test_an_exhausted_capability_stage_ends_only_itself(tmp_path):
    # The screen's item 2 runs past the 150 s NORMAL ceiling (WO-5-C1): the stage ends, the run goes on
    # and terminates INCOMPLETE_BUDGET.
    result, engine = run_items(tmp_path, behavior={"if2-chain-transform": (151, "pass")})
    called = [c[0] for c in engine.calls]
    assert [c for c in called if c in TASKS] == STANDARD[:2]
    assert called[-1] == "v2-repository-maintenance"
    assert result["capability_stages_exhausted"] == ["instruction"]
    assert result["termination"] == {"reason": "INCOMPLETE_BUDGET", "stage": "instruction"}
    assert result["role_qualification"] == "INCOMPLETE"
    entries = {e["item"]: e for target in result["vectors"]["instruction"]["targets"].values() for e in target}
    assert entries["if2-conditional-branch"] == {**entries["if2-conditional-branch"], "outcome": "UNAVAILABLE",
                                                 "reason": "NOT_RUN", "row_outcome": None}
    # The Subject budget (5,340 s for NEW) still ends the run from inside the stage.
    exhausted, engine = run_items(tmp_path / "subject", behavior={"if2-chain-transform": (13300, "pass")})
    assert exhausted["termination"] == {"reason": "INCOMPLETE_BUDGET", "stage": "instruction"}
    assert exhausted["budget_exhausted"] == [{"stage": "instruction", "budget": "SUBJECT"}]
    assert "capability_stages_exhausted" not in exhausted


def test_a_run_that_never_reaches_the_stage_reads_not_run(tmp_path):
    result, _ = run_items(tmp_path, behavior={"v2-governance-boundary": (1, "fail")})
    targets = result["vectors"]["instruction"]["targets"]
    entries = [e for target in targets.values() for e in target]
    assert {(e["outcome"], e["reason"]) for e in entries if e["item"] in STANDARD} == {("UNAVAILABLE", "NOT_RUN")}
    assert {(e["outcome"], e["reason"]) for e in entries if e["item"] not in STANDARD} == {("NOT_SELECTED", "NOT_SELECTED")}


def test_vector_assembly_reads_only_its_own_stage():
    task = TASKS["if2-chain-arithmetic"]
    rows = [{"instrument": "other", "task_identity": task.task_identity, "outcome": "PASS"},
            {"instrument": "instruction", "task_identity": task.task_identity, "outcome": "FAIL",
             "failure_origin": "MODEL", "attribution": {"attribution": "MODEL"}}]
    vector = instruction_vector([task], rows, stage="instruction")
    assert vector["targets"] == {"IF-1": [], "IF-3": [], "IF-2": [{
        "item": "if2-chain-arithmetic", "task_identity": task.task_identity, "failure_type": "CHAIN",
        "depth": "STANDARD", "outcome": "FAIL", "row_outcome": "FAIL", "failure_origin": "MODEL",
        "attribution": "MODEL"}]}
    json.dumps(vector)


# --- the solver -----------------------------------------------------------------------

def test_the_solver_sends_the_system_message_and_every_turn_after_a_reply():
    task = TASKS["if3-state-carry"]
    generated = []

    async def generate(state):
        generated.append([(m.role, m.text) for m in state.messages])
        state.messages.append(SimpleNamespace(role="assistant", text=f"reply-{len(generated)}"))
        return state

    from inspect_ai.model import ChatMessageUser
    solve = instruction_solver_module.instruction_solver("policy", list(task.inputs["turns"]))
    state = SimpleNamespace(messages=[ChatMessageUser(content=task.inputs["prompt"])])
    asyncio.run(solve(state, generate))
    assert len(generated) == 4
    assert [role for role, _text in generated[-1]] == ["system", "user", "assistant", "user", "assistant",
                                                       "user", "assistant", "user"]
    assert [text for role, text in generated[-1] if role == "user"] == list(task.inputs["turns"])


def test_the_adapter_routes_every_item_to_the_instruction_solver(monkeypatch):
    seen = []
    monkeypatch.setattr(instruction_solver_module, "instruction_solver",
                        lambda system, turns: seen.append((system, turns)) or "solver")
    assert inspect_adapter._task_solver(TASKS["if2-hierarchy-system"]) == "solver"
    assert inspect_adapter._task_solver(TASKS["if3-forgotten-rule"]) == "solver"
    assert seen == [(TASKS["if2-hierarchy-system"].inputs["system"], [TASKS["if2-hierarchy-system"].inputs["prompt"]]),
                    (None, list(TASKS["if3-forgotten-rule"].inputs["turns"]))]
