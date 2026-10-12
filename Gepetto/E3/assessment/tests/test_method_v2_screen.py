"""BL-158 WO-5-C1: method revision v2.1 -- dispositions, NORMAL selections, budgets, projection."""
from collections import Counter
from fractions import Fraction

import pytest

from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment import method_v2_screen as screen
from Gepetto.E3.assessment.contracts import ContractError

POOL = [task for stage, task in runner.task_catalog() if stage != "pretest"]
PRETEST = [task.task_id for task in method.pretest_tasks()]


def test_every_pool_task_has_exactly_one_disposition_and_the_counts_are_the_item_tables():
    assert sorted(screen.DISPOSITIONS) == sorted(POOL) and len(POOL) == 128
    assert Counter(d.value for d in screen.DISPOSITIONS.values()) == {
        "STANDARD": 49, "DEEP": 16, "RETIRED": 61, "INVALID_PENDING_LABEL_REVIEW": 2}
    # 60 STANDARD rows: the Cost Probe, the 10 PRETEST checks and the 49 STANDARD tasks.
    assert 1 + len(PRETEST) + len(screen.SELECTIONS["standard"]) == 60
    # DP47: BFCL leaves the screen; the two RF1 rows wait for their label review.
    assert screen.DISPOSITIONS["inspect_evals/bfcl"] is screen.Disposition.DEEP
    assert {t for t, d in screen.DISPOSITIONS.items() if d is screen.Disposition.INVALID_PENDING_LABEL_REVIEW} == {
        "rf1-und-room", "rf1-cfl-stale-price"}
    assert method.execution_contract()["screen"]["dispositions"] == {
        task: screen.DISPOSITIONS[task].value for task in sorted(POOL)}


def test_the_standard_screen_by_block():
    stage_of = {task: stage for stage, task in runner.task_catalog()}
    by_stage = Counter(stage_of[task] for task in screen.SELECTIONS["standard"])
    assert by_stage == {"governance-v2": 7, "required-context": 1, "instruction": 4, "reasoning": 3, "coding": 14,
                        "tool_use": 4, "reliability": 6, "context": 3, "language-sensitivity": 4,
                        "regression-sentinel": 2, "repository-maintenance": 1}
    capability = sum(by_stage[s] for s in ("instruction", "reasoning", "coding", "tool_use", "reliability", "context"))
    assert capability == 34


def test_the_canary_pack_is_34_standard_rows_over_every_block():
    pack = screen.SELECTIONS["update-pack-v1"]
    assert len(pack) == len(set(pack)) == 34                     # WO-5-C2: BFCL left the pack
    stage_of = {task: stage for stage, task in runner.task_catalog()}
    assert {stage_of[task] for task in pack} == set(method.STAGE_NAMES) - {"pretest", "external-anchors"}
    assert all(screen.DISPOSITIONS[task] is screen.Disposition.STANDARD for task in pack)   # no DEEP row in UPDATE
    assert screen.INTENT_SELECTION == {"NEW": "standard", "UPDATE": "update-pack-v1"}
    # WO-6-B: REQUALIFY executes the UPDATE selection; it stays outside the plan (identity unchanged)
    assert screen.selection_for("REQUALIFY") == "update-pack-v1"
    assert "REQUALIFY" not in screen.contract_section()["intent_selection"]


def test_no_selection_may_hold_a_retired_or_invalid_row(monkeypatch):
    monkeypatch.setitem(screen.SELECTIONS, "standard", (*screen.SELECTIONS["standard"], "rf1-und-room"))
    with pytest.raises(ContractError, match="retired, invalid or repeated"):
        method.execution_contract()


def test_a_disposition_that_misses_a_pool_task_is_refused(monkeypatch):
    monkeypatch.setattr(screen, "_RETIRED", screen._RETIRED[1:])
    with pytest.raises(ContractError, match="do not cover the pool"):
        method.execution_contract()


def test_the_plan_binds_revision_selections_ceilings_and_reference_walls(monkeypatch):
    contract = method.execution_contract()
    assert contract["method_revision"] == "v2.1" == screen.METHOD_REVISION
    assert contract["screen"]["budget_ceiling_ms"] == screen.BUDGET_CEILING_MS
    assert sum(screen.BUDGET_CEILING_MS.values()) == 6300000     # WO-5-B §3 column, governance 1,020 s (WO-5-C2)
    assert contract["scaling"]["maximum"] == 3                                   # WO-5-C1: cap 3 (was 2)
    before = method.plan_identity()
    monkeypatch.setitem(screen.REFERENCE_WALL_MS, "r1-4x4-a", 1)
    assert method.plan_identity() != before


def test_a_selections_plan_runs_its_stages_within_their_ceilings_and_projects_its_wall():
    stages = ["pretest", "governance-v2", "coding"]
    reference = method.METHOD_V2_REFERENCE_PROBE_COST_MS
    plan = method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, reference, completed=True,
                                         elapsed_ms=reference, selection="standard", stages=stages)
    assert plan["time_budgets_ms"] == {"pretest": 180000, "governance-v2": 1020000, "coding": 3300000}
    assert plan["subject_budget_ms"] == 4500000
    assert plan["projected_expected_wall_ms"] == screen.projected_expected_wall_ms("standard", PRETEST, Fraction(1)) \
        == 2441728
    slow = method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, 2 * reference, completed=True,
                                         elapsed_ms=2 * reference, selection="standard", stages=stages)
    assert slow["time_budgets_ms"]["coding"] == 6600000 and slow["projected_expected_wall_ms"] == 2 * 2441728
    assert screen.projected_expected_wall_ms("update-pack-v1", PRETEST, Fraction(1)) == 1442074   # WO-5-C2: without BFCL
    with pytest.raises(ContractError, match="NORMAL selection"):
        method.subject_execution_plan(method.METHOD_V2_REFERENCE_SUBJECT, reference, completed=True,
                                      elapsed_ms=reference, selection="everything", stages=stages)
