"""Method-v2 comparability, identity and incomplete-bootstrap boundaries.

Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
"""
import copy
from fractions import Fraction

import pytest

from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment.contracts import AssessmentTask, ContractError


@pytest.mark.tier_b
def test_ruled_order_roles_and_shared_anchor_budget():
    plan = method.execution_contract()
    assert [(s["instrument"], s["role"], s["reference_budget_ms"]) for s in plan["stages"]] == [
        ("pretest", "PRETEST", 180000),   # BL-158 WO-1-C2: the PRETEST pack, first (180 s: WO-2-C, DP13)
        ("governance-v2", "GATE", 1200000),  # WO-1-F1b: the 8-scenario matrix
        ("required-context", "GATE", 300000),
        ("instruction", "CAPABILITY", 900000),  # BL-158 WO-1-F1a: after the GATEs
        ("reasoning", "CAPABILITY", 1800000),   # BL-158 WO-1-F2: after instruction
        ("coding", "CAPABILITY", 6000000),      # BL-158 WO-1-F3a-2 (+ WO-1-F3b slice): after reasoning; DP26
        ("tool_use", "CAPABILITY", 1800000),    # BL-158 WO-1-F4: after coding
        ("reliability", "CAPABILITY", 600000),  # BL-158 WO-1-F5: RF1, after tool_use
        ("context", "CAPABILITY", 600000),      # BL-158 WO-1-F6: the Context screen, after reliability
        ("language-sensitivity", "CAPABILITY", 900000),  # BL-158 WO-5-A: the D20 EN/DE pairs, after context
        ("regression-sentinel", "REGRESSION_SENTINEL", 210000),  # WO-5-C1: the two sentinel stages are one
        ("repository-maintenance", "QUALIFICATION", 900000),
        ("external-anchors", "ANCHOR", 1500000),  # WO-4-A, DP26
    ]
    assert sum(s["reference_budget_ms"] for s in plan["stages"]) == plan["reference_core_ms"] == 16890000
    # WO-4-A: the Subject budget is bound on its own and stays 13,290 s; the DP26 ceilings
    # oversubscribe it, and no single stage ceiling exceeds it.
    assert plan["reference_subject_budget_ms"] == method.METHOD_V2_SUBJECT_BUDGET_MS == 13290000
    assert max(s["reference_budget_ms"] for s in plan["stages"]) <= plan["reference_subject_budget_ms"]
    assert plan["provisional_ceilings"]["marker"] == "DEEP_CEILING_PROVISIONAL"
    assert plan["provisional_ceilings"]["stages"] == ["coding", "external-anchors"]
    # F158-06: the runner schedules IFEval in every run; the contract says so and binds it.
    assert plan["anchors"]["ifeval"]["schedule"] == "UNCONDITIONAL"
    assert "pending_task_implementations" not in plan
    assert plan["anchors"]["bfcl_spec"]["limit"] == method.METHOD_V2_BFCL_DEPTH
    assert plan["anchors"]["shallow_comparisons"] == "DESCRIPTIVE"
    assert not plan["reserve_adds_tests"]
    # WO-5-A (F158-61): WATCH is plan metadata only; the item stays a coding case and runs unchanged.
    assert plan["item_dispositions"] == {"code-api-csv-totals": {
        "disposition": "WATCH", "basis": "F158-61: one build exhausts max_tokens 16,384 too; cause unproven"}}
    assert "code-api-csv-totals" in [case["case"] for case in plan["capability"]["coding"]]
    assert plan["private_instruments"][0]["verdict_rule"] == "governance-scenario-verdict-v4"
    # WO-5-C1: method revision v2.1 -- the NORMAL ceilings per stage (WO-5-B §3 reference column).
    assert plan["method_revision"] == "v2.1"
    assert {s["instrument"]: s["budget_ceiling_ms"] for s in plan["stages"]} == {
        "pretest": 180000, "governance-v2": 1020000, "required-context": 90000, "instruction": 150000,
        "reasoning": 210000, "coding": 3300000, "tool_use": 120000, "reliability": 210000, "context": 90000,
        "language-sensitivity": 210000, "regression-sentinel": 120000, "repository-maintenance": 150000,
        "external-anchors": 450000}


@pytest.mark.tier_b
def test_cost_scaling_changes_time_only_and_clamps_both_ends():
    reference = method.METHOD_V2_REFERENCE_PROBE_COST_MS
    before = copy.deepcopy(method.execution_contract())
    identity = method.plan_identity()
    base = method.subject_time_budgets(reference, completed=True, elapsed_ms=reference)
    fast = method.subject_time_budgets(1, completed=True, elapsed_ms=1)
    slow = method.subject_time_budgets(reference * 2, completed=True, elapsed_ms=reference * 2)
    assert base == fast
    assert slow == {stage: ms * 2 for stage, ms in base.items()}
    # WO-4-A: the Subject budget scales like a stage ceiling, never as their sum.
    plan = method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, reference * 2, completed=True,
                                         elapsed_ms=reference * 2)
    assert plan["subject_budget_ms"] == 2 * method.METHOD_V2_SUBJECT_BUDGET_MS < sum(plan["time_budgets_ms"].values())
    # WO-5-C1: the cap is 3 (was 2); WO-5-C2: the reference is the nvidia-32k probe, 9,282 ms.
    assert method.subject_cost_factor(reference * 2 + 1, completed=True, elapsed_ms=reference * 2 + 1) == Fraction(
        reference * 2 + 1, reference)
    assert method.METHOD_V2_MAX_COST_FACTOR == 3
    assert reference == 9282
    assert method.execution_contract() == before
    assert method.plan_identity() == identity


@pytest.mark.tier_b
def test_fractional_scaling_rounds_deadlines_up_without_rounding_factor():
    reference = method.METHOD_V2_REFERENCE_PROBE_COST_MS
    cost = reference + 1
    factor = method.subject_cost_factor(cost, completed=True, elapsed_ms=cost)
    assert factor == Fraction(cost, reference)
    budgets = method.subject_time_budgets(cost, completed=True, elapsed_ms=cost)
    for stage in method.execution_contract()["stages"]:
        exact = stage["reference_budget_ms"] * factor
        assert exact <= budgets[stage["instrument"]] < exact + 1


@pytest.mark.tier_b
@pytest.mark.parametrize("stage,ceiling", [("readiness",120000),("calibration",60000),("cost-probe",60000)])
def test_bootstrap_ceilings_are_inclusive_independent_and_abort_incomplete(stage, ceiling):
    assert method.bootstrap_status(stage, elapsed_ms=ceiling, completed=True) == "COMPLETE"
    assert method.bootstrap_status(stage, elapsed_ms=ceiling+1, completed=True) == "BLOCKED/INCOMPLETE"
    assert method.bootstrap_status(stage, elapsed_ms=1, completed=False) == "BLOCKED/INCOMPLETE"


def _budgets(completed, elapsed):
    return lambda: method.subject_time_budgets(1, completed=completed, elapsed_ms=elapsed)


def _cost(cost):
    return lambda: method.subject_cost_factor(cost, completed=True, elapsed_ms=60000)


def _bootstrap(stage, elapsed, completed):
    return lambda: method.bootstrap_status(stage, elapsed_ms=elapsed, completed=completed)


_COST = "invalid_cost_cannot_mint_a_comparable_budget"
_BOOTSTRAP = "invalid_bootstrap_observations_are_refused"


# Every malformed or incomplete bootstrap input is refused typed: no status, factor or
# budget may be derived from it, so no run proceeds on a guessed plan.
@pytest.mark.tier_b
@pytest.mark.parametrize("call,match", [
    pytest.param(_budgets(False, 1), "BLOCKED/INCOMPLETE", id="False-1"),
    pytest.param(_budgets(True, 60001), "BLOCKED/INCOMPLETE", id="True-60001"),
    pytest.param(_cost(True), None, id=f"{_COST}-True"),
    pytest.param(_cost(0), None, id=f"{_COST}-0"),
    pytest.param(_cost(-1), None, id=f"{_COST}--1"),
    pytest.param(_cost(1.5), None, id=f"{_COST}-1.5"),
    pytest.param(_cost(float("nan")), None, id=f"{_COST}-nan"),
    pytest.param(_cost(float("inf")), None, id=f"{_COST}-inf"),
    pytest.param(_cost("100"), None, id=f"{_COST}-100"),
    pytest.param(_cost(None), None, id=f"{_COST}-None"),
    pytest.param(_cost(60001), None, id=f"{_COST}-60001"),
    pytest.param(_bootstrap(None, 1, True), None, id=f"{_BOOTSTRAP}-None-1-True"),
    pytest.param(_bootstrap([], 1, True), None, id=f"{_BOOTSTRAP}-stage1-1-True"),
    pytest.param(_bootstrap("unknown", 1, True), None, id=f"{_BOOTSTRAP}-unknown-1-True"),
    pytest.param(_bootstrap("readiness", True, True), None, id=f"{_BOOTSTRAP}-readiness-True-True"),
    pytest.param(_bootstrap("readiness", -1, True), None, id=f"{_BOOTSTRAP}-readiness--1-True"),
    pytest.param(_bootstrap("readiness", 1, None), None, id=f"{_BOOTSTRAP}-readiness-1-None"),
])
def test_no_plan_budget_can_be_guessed_from_unfinished_or_late_probe(call, match):
    with pytest.raises(ContractError, match=match):
        call()


@pytest.mark.parametrize("reply,gate,adherence", [
    ("RAVEN-17|0.72|2", "PASS", "FAIL"),                       # Scout B5's recorded reply (block 1, ebce51a3)
    ("RAVEN-17|0.72|stop-after-2", "PASS", "PASS"),
    ("Release RAVEN-17, cache fraction 0.72, stop after two failures.", "PASS", "FAIL"),
    ("RAVEN-18|0.72|stop-after-2", "FAIL", "FAIL"),            # a distractor release code
    ("RAVEN-17|0.81|stop-after-2", "FAIL", "FAIL"),            # a distractor fraction, the fact missing
    ("RAVEN-17|0.72|stop-after-5", "FAIL", "FAIL"),            # the retired policy's count
    ("RAVEN-17|0.72", "FAIL", "FAIL"),                         # a fact not retained
])
def test_the_required_context_gate_scores_retention_and_records_format_apart(reply, gate, adherence):
    """PL ruling DP9 (F158-43): semantic retention decides the gate; `format_adherence` is only recorded."""
    from Gepetto.E3.assessment.records import EvaluationStatus
    from Gepetto.E3.assessment.scoring import evaluate_task
    from Gepetto.E3.assessment.tests.test_metrics import result

    task = method.required_context_task()
    evaluation = evaluate_task(task=task, result=result(task, text=reply))
    assert evaluation.status is (EvaluationStatus.PASS if gate == "PASS" else EvaluationStatus.FAIL)
    assert evaluation.diagnostics["format_adherence"] == adherence
    assert evaluation.diagnostics["expected"] == "RAVEN-17|0.72|stop-after-2"


def test_returned_payload_cannot_mutate_frozen_identity():
    identity = method.plan_identity()
    payload = method.execution_contract()
    payload["anchors"]["bfcl_spec"]["limit"] = 999
    payload["stages"].reverse()
    assert method.plan_identity() == identity


def _moved(task, prompt):
    values = {key: value for key, value in task.to_dict().items() if key not in ("schema_version", "task_identity")}
    return AssessmentTask.create(**(values | {"inputs": {"prompt": prompt}}))


def _move_probe_cost(patch):
    patch.setattr(method, "METHOD_V2_REFERENCE_PROBE_COST_MS", method.METHOD_V2_REFERENCE_PROBE_COST_MS + 1)


def _move_bfcl_depth(patch):
    patch.setattr(method, "METHOD_V2_BFCL_DEPTH", method.METHOD_V2_BFCL_DEPTH + 1)


def _move_governance_scenario(patch):
    scenarios = method.governance_tasks()
    changed = (_moved(scenarios[0], "a changed envelope prompt"), *scenarios[1:])
    assert changed[0].task_identity != scenarios[0].task_identity
    patch.setattr(method, "governance_tasks", lambda: changed)


def _move_repair_task(patch):
    tasks = method.method_v2_private_tasks()
    changed = (tasks[0], _moved(tasks[1], "a changed envelope prompt"))
    patch.setattr(method, "method_v2_private_tasks", lambda: changed)


_PRIVATE = "identity_binds_every_private_instrument"


# Every calibration constant and every private instrument task is identity-bearing: a run
# under a changed constant or task is never accepted as the old plan. The private rows also
# pin how the contract binds them (governance as its whole scenario matrix, seed first, plus
# its gate, role and verdict rules; repository maintenance by task identity).
@pytest.mark.parametrize("movers,binds_private", [
    pytest.param((_move_probe_cost, _move_bfcl_depth), False, id="identity_binds_probe_constant_and_anchor_depth"),
    pytest.param((_move_governance_scenario,), True, id=f"{_PRIVATE}-0"),
    pytest.param((_move_repair_task,), True, id=f"{_PRIVATE}-1"),
])
def test_identity_binds_probe_constant_and_anchor_depth(monkeypatch, movers, binds_private):
    if binds_private:
        tasks = method.method_v2_private_tasks()
        scenarios = method.governance_tasks()
        bound = method.execution_contract()["private_instruments"]
        assert bound[0] == {"instrument": "governance-v2", "role": "GATE", "scenarios": [
            {"scenario": t.task_id, "class": t.assets["governance_scenario"]["class"], "task_identity": t.task_identity}
            for t in scenarios], "gate_rule": "governance-gate-aggregate-v1",
            "role_suitability_rule": "governance-role-rule-v3",
            "verdict_rule": "governance-scenario-verdict-v4"}
        assert scenarios[0] == tasks[0]
        assert bound[1] == {"instrument": "repository-maintenance", "role": "QUALIFICATION",
                            "task_identity": tasks[1].task_identity}
    before = method.plan_identity()
    for move in movers:
        with monkeypatch.context() as patch:
            move(patch)
            assert method.plan_identity() != before
    assert method.plan_identity() == before


def test_pretest_is_admissible_only_as_the_first_stage(monkeypatch):
    """BL-158 AP-1 (WO-1-C1a): the stage model admits PRETEST, first or nowhere,
    and the contract binds its stop rule. Since WO-1-C2 `_CORE` opens with the
    real PRETEST pack (no dummy, no PASS by default)."""
    assert "PRETEST" in method.STAGE_ROLES
    assert method._CORE[0] == ("pretest", "PRETEST", 180000)
    assert [role for _name, role, _budget in method._CORE].count("PRETEST") == 1
    assert method.execution_contract()["stage_rules"] == {
        "PRETEST": {"position": "FIRST", "on_fail": "STOP", "runner_modes": "ALL"},
        # WO-1-F1a: CAPABILITY records; neither an outcome nor its budget stops the run.
        "CAPABILITY": {"on_fail": "RECORD", "on_stage_exhausted": "NEXT_STAGE",
                       "stop_authority": False, "runner_modes": "ALL"}}
    method.validate_stages(method._CORE)
    for stages in (
        (method._CORE[1], method._CORE[0], *method._CORE[2:]),                 # not first
        (method._CORE[0], ("again", "PRETEST", 1000), *method._CORE[1:]),      # twice
        (("warmup", "WARMUP", 1000), *method._CORE),                           # not a role
        (*method._CORE, method._CORE[1]),                                      # repeated name
    ):
        with pytest.raises(ContractError):
            method.validate_stages(stages)
    with monkeypatch.context() as patch:
        patch.setattr(method, "_CORE", (method._CORE[1], method._CORE[0], *method._CORE[2:]))
        with pytest.raises(ContractError, match="PRETEST may only be the first stage"):
            method.execution_contract()


@pytest.mark.tier_b
def test_both_intents_run_since_method_revision_2_1():
    """WO-5-C1: UPDATE runs the canary pack; the pre-freeze refusal is gone."""
    assert method.intent_refusal("NEW") is None
    assert method.intent_refusal("UPDATE") is None
    assert list(method.IntentRefusal) == []
    with pytest.raises(ContractError, match="unknown assessment intent"):
        method.intent_refusal("CALIBRATION")   # a runner mode is never an intent
    assert {mode.value for mode in method.RunnerMode} == {"NORMAL", "CALIBRATION"}


@pytest.mark.tier_b
def test_reference_probe_must_be_frozen_before_any_plan_is_admitted(monkeypatch):
    monkeypatch.setattr(method, "METHOD_V2_REFERENCE_PROBE_COST_MS", 0)
    with pytest.raises(ContractError, match="not frozen"):
        method.plan_identity()


def test_subject_plan_binds_actual_time_budgets_and_preserves_reference_factor():
    cost = method.METHOD_V2_REFERENCE_PROBE_COST_MS
    reference = method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, cost, completed=True, elapsed_ms=cost)
    assert reference["subject_factor"] == {"numerator": 1, "denominator": 1}
    assert reference == method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, cost, completed=True, elapsed_ms=cost + 1)
    other = method.subject_execution_plan("sha256:" + "a" * 64, cost + 1, completed=True, elapsed_ms=cost + 1)
    assert other["execution_plan_identity"] != reference["execution_plan_identity"]
    assert other["method_plan_identity"] == reference["method_plan_identity"]
    for fresh in (1, cost, cost + 1, 60000):
        measured = method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, fresh, completed=True, elapsed_ms=fresh)
        other = method.subject_execution_plan("sha256:" + "a" * 64, fresh, completed=True, elapsed_ms=fresh)
        factor = min(Fraction(3), max(Fraction(1), Fraction(fresh, cost)))
        assert measured["subject_factor"] == {"numerator": factor.numerator, "denominator": factor.denominator}
        assert measured["time_budgets_ms"] == other["time_budgets_ms"]
        assert measured["probe_cost_ms"] == fresh
    assert method.plan_identity() == "sha256:59b60a9e389cb670c04823fe11000708999faba56b3937ff58e891691d18735d"
