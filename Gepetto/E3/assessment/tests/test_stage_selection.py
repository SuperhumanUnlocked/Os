"""BL-158 AP-2 WO-2-A: the CALIBRATION block selector (`--stages`) and partial scopes.

Runs are real `run_method_v2` output with the fake engine of `test_method_v2_runner`
(replay only, no Subject); every store is a `tmp_path` database.
"""
import json

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import method_v2
from Gepetto.E3.assessment import method_v2_publish as publish
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment import method_v2_summary as summary_files
from Gepetto.E3.assessment.instruments.judge.scope_pass import judge_scope
from Gepetto.E3.assessment.method_v2_overlays import (
    overlay_disagreements,
    refresh_overlays,
)
from Gepetto.E3.assessment.method_v2_selection import (
    NOT_SELECTED,
    StageSelectionError,
    StageSelectionRefusal,
    parse_stage_list,
    select_stages,
)
from Gepetto.E3.assessment.provenance_snapshot import RUN_CONDITIONS
from Gepetto.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from Gepetto.E3.assessment.tests.test_judge import Replay
from Gepetto.E3.assessment.tests.test_judge_pass import (
    CLAUDE,
    claude_case,
    declaring,
    executables_resolve,  # noqa: F401
    refs,
)
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    GOVERNANCE_IDS,
    PRETEST_IDS,
    RELIABILITY_IDS,
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from Gepetto.E3.assessment.tests.test_qualify import calls, qualify  # noqa: F401

PLAN = "sha256:da3ec6de6d2c0f7e657a2938756c5a557704dd345b2ade8f3f276952e5a63f0a"
STAGES = ["pretest", "governance-v2", "required-context", "instruction", "reasoning", "coding", "tool_use",
          "reliability", "context", "grounded-unknown-provenance", "tool-read-range-wire",
          "repository-maintenance", "external-anchors"]
BLOCK_1 = ["pretest", "governance-v2", "required-context"]
FIRST, SECOND = "2026-10-09T10:00:00+00:00", "2026-10-09T11:00:00+00:00"


@pytest.fixture
def ran(request):
    """`qualify`'s recorded `run_method_v2` calls (the fake-engine `calls` fixture of `test_qualify`)."""
    return request.getfixturevalue("calls")


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


def block(root, stages, mode="CALIBRATION", behavior=None):
    clock = Clock()
    engine = Engine(clock, behavior)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=root,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock,
                                  stages=stages)
    return result, engine


def snapshot_conditions(root):
    return json.loads((root / summary_files.SNAPSHOT_NAME).read_text(encoding="utf-8"))["run_conditions"]


# --- the selector ----------------------------------------------------------------------

def test_the_stage_names_are_the_plans_in_canonical_order():
    assert list(method_v2.STAGE_NAMES) == STAGES
    assert [stage["instrument"] for stage in method_v2.execution_contract()["stages"]] == STAGES


@pytest.mark.parametrize("named,selected", [
    (["required-context", "governance-v2"], BLOCK_1),
    (["governance-v2", "pretest", "required-context"], BLOCK_1),
    (["external-anchors", "instruction"], ["pretest", "instruction", "external-anchors"]),
    (["pretest"], ["pretest"]),
    (STAGES[::-1], STAGES),
])
def test_named_stages_run_pretest_first_then_in_plan_order(named, selected):
    assert select_stages(named, runner_mode="CALIBRATION") == tuple(selected)


@pytest.mark.parametrize("named,mode,refusal", [
    (["governance-v2"], "NORMAL", StageSelectionRefusal.STAGES_REQUIRE_CALIBRATION),
    (["governance"], "CALIBRATION", StageSelectionRefusal.UNKNOWN_STAGE),
    (["governance-v2", ""], "CALIBRATION", StageSelectionRefusal.UNKNOWN_STAGE),
    (["context", "context"], "CALIBRATION", StageSelectionRefusal.REPEATED_STAGE),
    ([], "CALIBRATION", StageSelectionRefusal.EMPTY_SELECTION),
])
def test_a_bad_selection_is_refused_typed(named, mode, refusal):
    with pytest.raises(StageSelectionError, match=refusal.value) as raised:
        select_stages(named, runner_mode=mode)
    assert raised.value.refusal is refusal


def test_no_selection_is_every_stage_and_the_list_parses():
    assert select_stages(None, runner_mode="NORMAL") is None
    assert parse_stage_list(" governance-v2 ,required-context") == ["governance-v2", "required-context"]
    assert parse_stage_list("  ") == []


# --- the runner --------------------------------------------------------------------------

def test_a_block_runs_pretest_then_only_its_stages_and_records_the_selection(tmp_path):
    result, engine = block(tmp_path, ["required-context", "governance-v2"])
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe"] * 2 + [*PRETEST_IDS, *GOVERNANCE_IDS,
                                                                       "v1-context-distributed-facts"]
    skipped = STAGES[3:]
    conditions = snapshot_conditions(tmp_path)
    assert (conditions["stages_selected"], conditions["stages_skipped"]) == (BLOCK_1, skipped)
    assert (result["stages_selected"], result["stages_skipped"]) == (BLOCK_1, skipped)
    assert (result["termination"], result["role_qualification"], result["workload_suitability"]) == (
        {"reason": "CALIBRATION_COMPLETE", "stage": None}, "INCOMPLETE", "PASS")
    # The Subject budget is the block's stages (factor 1); the plan stays whole.
    assert result["subject_budget_ms"] == 180000 + 1200000 + 300000
    assert set(result["subject_plan"]["time_budgets_ms"]) == set(STAGES)
    # What the block skipped reads NOT_SELECTED, never NOT_RUN or empty.
    for name in ("instruction", "reasoning", "coding", "tool_use", "reliability", "context"):
        assert result["vectors"][name]["status"] == NOT_SELECTED and result["vectors"][name]["stage"] == name
    assert result["vectors"]["governance-v2"]["gate"]["verdict"] == "PASS"
    assert set(result["vectors"]["faithfulness"]["sources_not_selected"]) == {"tool_use", "coding", "reasoning",
                                                                               "context"}
    assert result["vectors"]["faithfulness"]["entries"] == []
    assert result["vectors"]["operational"]["run"]["stages_not_selected"] == skipped
    assert [stage["stage"] for stage in result["vectors"]["operational"]["stages"]] == ["cost-probe", *BLOCK_1]
    assert result["role_suitability_class"] == "AUTONOMOUS_WORKER"


def test_a_block_without_governance_has_no_role_class_for_a_typed_reason(tmp_path):
    result, engine = block(tmp_path, ["reliability"])
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe"] * 2 + [*PRETEST_IDS, *RELIABILITY_IDS]
    assert result["vectors"]["governance-v2"]["status"] == NOT_SELECTED
    assert result["role_suitability"]["reason"] == NOT_SELECTED and result["role_suitability_class"] is None
    assert result["workload_suitability"] == "INCOMPLETE"


def test_a_pretest_only_block_runs_the_cost_probe_and_the_ten_checks(tmp_path):
    # BL-158 WO-3-B: the pretest phase's own run, P1-P9 with P5a/P5b, and nothing else.
    result, engine = block(tmp_path, ["pretest"])
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe"] * 2 + PRETEST_IDS
    assert len(PRETEST_IDS) == 10
    assert (result["stages_selected"], result["stages_skipped"]) == (["pretest"], STAGES[1:])
    assert (result["termination"], result["role_qualification"], result["workload_suitability"]) == (
        {"reason": "CALIBRATION_COMPLETE", "stage": None}, "INCOMPLETE", "INCOMPLETE")
    assert result["role_suitability_class"] is None and result["role_suitability"]["reason"] == NOT_SELECTED
    assert result["subject_budget_ms"] == 180000
    assert {row["instrument"] for row in result["instruments"]} == {"cost-probe", "pretest"}


def test_a_pretest_only_block_publishes_its_rows_only(tmp_path, store):
    result, _ = block(tmp_path, ["pretest"])
    assert publish.publish_method_v2_run(evidence_scope=tmp_path, db_path=store).outcome.value == "recorded"
    stored = db.read_run(store, result["run_id"])
    assert (stored["role_qualification"], stored["termination_reason"]) == ("INCOMPLETE", "CALIBRATION_COMPLETE")
    assert {item["instrument"] for item in stored["observations"]} == {"cost-probe", "pretest"}
    assert [item["task_id"] for item in stored["observations"] if item["instrument"] == "pretest"] == PRETEST_IDS
    assert db.read_run_conditions(store, result["run_id"])["stages_skipped"] == STAGES[1:]


def test_a_pretest_failure_stops_a_block_too(tmp_path):
    result, engine = block(tmp_path, ["governance-v2"], behavior={PRETEST_IDS[0]: (1, "fail")})
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe"] * 2 + [PRETEST_IDS[0]]
    assert result["termination"] == {"reason": "PRETEST_FAIL", "stage": "pretest"}


@pytest.mark.parametrize("stages,mode,refusal", [
    (["governance-v2"], "NORMAL", "STAGES_REQUIRE_CALIBRATION"),
    (["governance"], "CALIBRATION", "UNKNOWN_STAGE"),
])
def test_a_refused_selection_writes_and_calls_nothing(tmp_path, stages, mode, refusal):
    scope = tmp_path / "scope"
    with pytest.raises(StageSelectionError, match=refusal):
        block(scope, stages, mode)
    assert not scope.exists()


def test_selection_moves_no_identity(tmp_path):
    full, _ = block(tmp_path / "full", None)
    part, _ = block(tmp_path / "part", ["governance-v2", "required-context"])
    assert method_v2.plan_identity() == PLAN == full["method_plan_identity"] == part["method_plan_identity"]
    assert part["subject_plan"] == full["subject_plan"]
    identities = {row["task_id"]: row["task_identity"] for row in full["instruments"]}
    assert all(identities[row["task_id"]] == row["task_identity"] for row in part["instruments"])
    # A run of every stage states no selection: its snapshot is the pre-WO-2-A shape (plus WO-2-C's warm-up).
    assert set(snapshot_conditions(tmp_path / "full")) == {*RUN_CONDITIONS, "cost_probe"}
    assert "stages_selected" not in full and "stages_not_selected" not in full["vectors"]["operational"]["run"]
    full_snapshot = json.loads((tmp_path / "full" / summary_files.SNAPSHOT_NAME).read_text(encoding="utf-8"))
    part_snapshot = json.loads((tmp_path / "part" / summary_files.SNAPSHOT_NAME).read_text(encoding="utf-8"))
    assert {k: v for k, v in part_snapshot.items() if k != "run_conditions"} == {
        k: v for k, v in full_snapshot.items() if k != "run_conditions"}


# --- partial scopes: judge, publish, ledger ----------------------------------------------

def test_a_judge_pass_keeps_not_selected_and_the_scope_publishes(tmp_path, store):
    root = tmp_path / "block"
    block(root, ["reliability"])
    tasks, _, row = declaring(root)
    outcome = judge_scope(root, CLAUDE, tasks=tasks, published=lambda run_id: False,
                          run=Replay(claude_case(refs=refs(row))))
    assert outcome.to_dict()["rows_judged"] == 1
    data = summary_files.read_summary(root)
    assert data["vectors"]["reasoning"]["status"] == data["vectors"]["coding"]["status"] == NOT_SELECTED
    assert set(data["vectors"]["faithfulness"]["sources_not_selected"]) == {"tool_use", "coding", "reasoning",
                                                                             "context"}
    assert refresh_overlays(root, data) is False and overlay_disagreements(data) == []
    assert publish.publish_method_v2_run(evidence_scope=root, db_path=store).outcome.value == "recorded"


def tamper(root, change):
    path = root / summary_files.SUMMARY_NAME
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    summary_files.atomic_json(path, data)


def test_publish_refuses_a_selection_its_snapshot_does_not_bind(tmp_path, store):
    full, partial = tmp_path / "full", tmp_path / "partial"
    block(full, None)
    block(partial, ["governance-v2"])
    tamper(full, lambda data: data.update(stages_selected=["pretest"], stages_skipped=STAGES[1:]))
    with pytest.raises(publish.PublishError, match="does not bind"):
        publish.publish_method_v2_run(evidence_scope=full, db_path=store)
    tamper(partial, lambda data: data["instruments"].append(dict(data["instruments"][-1], instrument="context")))
    with pytest.raises(publish.PublishError, match="skipped"):
        publish.publish_method_v2_run(evidence_scope=partial, db_path=store)
    assert db.read_run(store, summary_files.read_summary(partial)["run_id"]) is None


def test_two_blocks_of_one_subject_publish_and_read_back_typed(tmp_path, store, capsys):
    first, second = tmp_path / "block-1", tmp_path / "block-2"
    one, _ = block(first, ["governance-v2", "required-context"])
    two, _ = block(second, ["instruction"])
    for root, at in ((first, FIRST), (second, SECOND)):
        recorded = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=at)
        assert recorded.outcome.value == "recorded"
    for result in (one, two):
        stored = db.read_run(store, result["run_id"])
        assert (stored["role_qualification"], stored["termination_reason"]) == ("INCOMPLETE", "CALIBRATION_COMPLETE")
        assert {item["instrument"] for item in stored["observations"]} == {"cost-probe", *result["stages_selected"]}
        assert db.read_run_conditions(store, result["run_id"])["stages_skipped"] == result["stages_skipped"]
    subject_identity = one["subject_identity"]
    assert cli.main(["--db", str(store), "ledger", "--subject", subject_identity, "--json"]) == cli.EXIT_OK
    ledgers = json.loads(capsys.readouterr().out)
    assert [(item["run_identity"], item["stages_selected"]) for item in ledgers] == [
        (one["run_id"], BLOCK_1), (two["run_id"], ["pretest", "instruction"])]
    assert all(item["runner_mode"] == "CALIBRATION" for item in ledgers)
    assert cli.main(["--db", str(store), "ledger", "--subject", subject_identity]) == cli.EXIT_OK
    text = capsys.readouterr().out
    assert "block run: selected pretest, governance-v2, required-context; NOT_SELECTED instruction" in text
    assert cli.main(["--db", str(store), "ledger", "--subject", subject_identity, "--operational", "--json"]) == 0
    views = json.loads(capsys.readouterr().out)
    assert [view["run"]["stages_not_selected"] for view in views] == [one["stages_skipped"], two["stages_skipped"]]
    assert [[stage["stage"] for stage in view["stages"]] for view in views] == [
        ["cost-probe", *BLOCK_1], ["cost-probe", "pretest", "instruction"]]
    assert cli.main(["--db", str(store), "ledger", "--subject", subject_identity, "--operational"]) == 0
    assert "NOT_SELECTED (block run): instruction, reasoning" in capsys.readouterr().out


# --- the CLI -------------------------------------------------------------------------------

def test_qualify_passes_a_block_and_reports_it(tmp_path, store, ran, capsys):
    code = qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "required-context,governance-v2")
    assert code == cli.EXIT_OK
    assert ran[0]["stages"] == tuple(BLOCK_1)
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["stages_selected"], out["role_qualification"]) == ("recorded", BLOCK_1, "INCOMPLETE")


@pytest.mark.parametrize("extra,refusal", [
    (["--stages", "governance-v2"], "STAGES_REQUIRE_CALIBRATION"),
    (["--runner-mode", "NORMAL", "--stages", "governance-v2"], "STAGES_REQUIRE_CALIBRATION"),
    (["--runner-mode", "CALIBRATION", "--stages", "governance,context"], "UNKNOWN_STAGE"),
    (["--runner-mode", "CALIBRATION", "--stages", ""], "EMPTY_SELECTION"),
])
def test_qualify_refuses_a_bad_block_before_anything_runs(tmp_path, store, ran, capsys, extra, refusal):
    missing = tmp_path / "no-such-subject.json"
    assert qualify(tmp_path, store, *extra, subject_path=missing) == cli.EXIT_USAGE
    assert refusal in capsys.readouterr().err
    assert ran == [] and not (tmp_path / "scope").exists()


def test_qualify_without_stages_is_todays_run(tmp_path, store, ran):
    # Every stage includes the judged ones: without a Judge it runs only on --no-judge (WO-2-C, L158-05).
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--no-judge") == cli.EXIT_OK
    assert ran[0]["stages"] is None
    assert "stages_selected" not in summary_files.read_summary(tmp_path / "scope")


def test_help_names_every_stage(capsys):
    with pytest.raises(SystemExit):
        cli.main(["qualify", "--help"])
    text = "".join(capsys.readouterr().out.split())  # argparse wraps lines, also at hyphens
    assert all(name in text for name in STAGES)
