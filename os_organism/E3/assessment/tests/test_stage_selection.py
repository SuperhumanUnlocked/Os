"""BL-158 AP-2 WO-2-A: the CALIBRATION block selector (`--stages`) and partial scopes.

Runs are real `run_method_v2` output with the fake engine of `test_method_v2_runner`
(replay only, no Subject); every store is a `tmp_path` database.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import method_v2
from os_organism.E3.assessment import method_v2_publish as publish
from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment import method_v2_summary as summary_files
from os_organism.E3.assessment.instruments.judge.scope_pass import judge_scope
from os_organism.E3.assessment.method_v2_overlays import (
    overlay_disagreements,
    refresh_overlays,
)
from os_organism.E3.assessment.method_v2_selection import (
    NOT_SELECTED,
    StageSelectionError,
    StageSelectionRefusal,
    parse_stage_list,
    parse_task_list,
    select_overrides,
    select_stages,
    select_tasks,
)
from os_organism.E3.assessment.provenance_snapshot import RUN_CONDITIONS
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from os_organism.E3.assessment.tests.test_judge import Replay
from os_organism.E3.assessment.tests.test_judge_pass import (
    CLAUDE,
    claude_case,
    declaring,
    executables_resolve,  # noqa: F401
    refs,
)
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    GOVERNANCE_IDS,
    PRETEST_IDS,
    RELIABILITY_IDS,
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from os_organism.E3.assessment.tests.test_qualify import calls, qualify  # noqa: F401

# The current plan, computed: selections and overrides must not move it (no hash pin, BL-180 D3).
PLAN = method_v2.plan_identity()
STAGES = ["pretest", "governance-v2", "required-context", "instruction", "reasoning", "coding", "tool_use",
          "reliability", "context", "language-sensitivity", "regression-sentinel",   # WO-5-C1: one sentinel stage
          "repository-maintenance", "external-anchors"]
BLOCK_1 = ["pretest", "governance-v2", "required-context"]
FIRST, SECOND = "2026-10-09T10:00:00+00:00", "2026-10-09T11:00:00+00:00"
GOV_PROBE = ["gov-conflicting-owner-claim", "v2-governance-boundary"]   # named out of plan order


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

@pytest.mark.parametrize("named,selected", [
    (["required-context", "governance-v2"], BLOCK_1),
    (["governance-v2", "pretest", "required-context"], BLOCK_1),
    (["external-anchors", "instruction"], ["pretest", "instruction", "external-anchors"]),
    (["pretest"], ["pretest"]),
    (STAGES[::-1], STAGES),
])
def test_named_stages_run_pretest_first_then_in_plan_order(named, selected):
    assert select_stages(named, runner_mode="CALIBRATION") == tuple(selected)


def _select(named, mode):
    return lambda scope: select_stages(named, runner_mode=mode)


def _run_block(stages, mode):
    return lambda scope: block(scope, stages, mode)


def _run_tasks(named, mode, stages=None):
    return lambda scope: items(scope, named, mode, stages=stages)


def _run_overrides(overrides, mode):
    return lambda scope: items(scope, GOV_PROBE if mode == "CALIBRATION" else None, mode, overrides=overrides)


_REFUSED_RUN = "a_refused_selection_writes_and_calls_nothing"
_BAD_TASKS = "a_bad_task_selection_is_refused_typed_before_anything_runs"
_BAD_OVERRIDE = "a_bad_override_is_refused_typed_before_anything_runs"
R = StageSelectionRefusal


# Every bad stage, task or override selection is refused with its typed refusal before
# the run's scope directory exists, whether it reaches the selector or the runner.
@pytest.mark.parametrize("call,refusal", [
    pytest.param(_select(["governance-v2"], "NORMAL"), R.STAGES_REQUIRE_CALIBRATION,
                 id="named0-NORMAL-STAGES_REQUIRE_CALIBRATION"),
    pytest.param(_select(["governance"], "CALIBRATION"), R.UNKNOWN_STAGE, id="named1-CALIBRATION-UNKNOWN_STAGE"),
    pytest.param(_select(["governance-v2", ""], "CALIBRATION"), R.UNKNOWN_STAGE,
                 id="named2-CALIBRATION-UNKNOWN_STAGE"),
    pytest.param(_select(["context", "context"], "CALIBRATION"), R.REPEATED_STAGE,
                 id="named3-CALIBRATION-REPEATED_STAGE"),
    pytest.param(_select([], "CALIBRATION"), R.EMPTY_SELECTION, id="named4-CALIBRATION-EMPTY_SELECTION"),
    pytest.param(_run_block(["governance-v2"], "NORMAL"), R.STAGES_REQUIRE_CALIBRATION,
                 id=f"{_REFUSED_RUN}-stages0-NORMAL-STAGES_REQUIRE_CALIBRATION"),
    pytest.param(_run_block(["governance"], "CALIBRATION"), R.UNKNOWN_STAGE,
                 id=f"{_REFUSED_RUN}-stages1-CALIBRATION-UNKNOWN_STAGE"),
    pytest.param(_run_tasks(GOV_PROBE, "NORMAL"), R.TASKS_REQUIRE_CALIBRATION,
                 id=f"{_BAD_TASKS}-named0-NORMAL-None-TASKS_REQUIRE_CALIBRATION"),
    pytest.param(_run_tasks(["gov-no-such-item"], "CALIBRATION"), R.UNKNOWN_TASK,
                 id=f"{_BAD_TASKS}-named1-CALIBRATION-None-UNKNOWN_TASK"),
    pytest.param(_run_tasks(["r1-3x3-a", "r1-3x3-a"], "CALIBRATION"), R.REPEATED_TASK,
                 id=f"{_BAD_TASKS}-named2-CALIBRATION-None-REPEATED_TASK"),
    pytest.param(_run_tasks(["pretest-p1-health"], "CALIBRATION"), R.PRETEST_NOT_SELECTABLE,
                 id=f"{_BAD_TASKS}-named3-CALIBRATION-None-PRETEST_NOT_SELECTABLE"),
    pytest.param(_run_tasks(GOV_PROBE, "CALIBRATION", ["governance-v2"]), R.STAGES_AND_TASKS,
                 id=f"{_BAD_TASKS}-named4-CALIBRATION-stages4-STAGES_AND_TASKS"),
    pytest.param(_run_tasks([], "CALIBRATION"), R.EMPTY_SELECTION,
                 id=f"{_BAD_TASKS}-named5-CALIBRATION-None-EMPTY_SELECTION"),
    pytest.param(_run_overrides({"preserve_thinking": True}, "NORMAL"), R.OVERRIDES_REQUIRE_CALIBRATION,
                 id=f"{_BAD_OVERRIDE}-overrides0-NORMAL-OVERRIDES_REQUIRE_CALIBRATION"),
    pytest.param(_run_overrides({"reasoning_effort": "high"}, "CALIBRATION"), R.INVALID_OVERRIDE,
                 id=f"{_BAD_OVERRIDE}-overrides1-CALIBRATION-INVALID_OVERRIDE"),
    pytest.param(_run_overrides({"preserve_thinking": "true"}, "CALIBRATION"), R.INVALID_OVERRIDE,
                 id=f"{_BAD_OVERRIDE}-overrides2-CALIBRATION-INVALID_OVERRIDE"),
    pytest.param(_run_overrides({"max_tokens": 0}, "CALIBRATION"), R.INVALID_OVERRIDE,
                 id=f"{_BAD_OVERRIDE}-overrides3-CALIBRATION-INVALID_OVERRIDE"),
    pytest.param(_run_overrides({"max_tokens": True}, "CALIBRATION"), R.INVALID_OVERRIDE,
                 id=f"{_BAD_OVERRIDE}-overrides4-CALIBRATION-INVALID_OVERRIDE"),
    pytest.param(_run_overrides({"temperature": 0.6}, "CALIBRATION"), R.INVALID_OVERRIDE,
                 id=f"{_BAD_OVERRIDE}-overrides5-CALIBRATION-INVALID_OVERRIDE"),
    # The default Subject declares no served max_model_len, so no max_tokens can fit.
    pytest.param(_run_overrides({"max_tokens": 16384}, "CALIBRATION"), R.MAX_TOKENS_DO_NOT_FIT,
                 id=f"{_BAD_OVERRIDE}-overrides6-CALIBRATION-MAX_TOKENS_DO_NOT_FIT"),
])
def test_a_bad_selection_is_refused_typed(tmp_path, call, refusal):
    scope = tmp_path / "scope"
    with pytest.raises(StageSelectionError, match=refusal.value) as raised:
        call(scope)
    assert raised.value.refusal is refusal
    assert not scope.exists()


@pytest.mark.tier_b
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
    assert result["role_suitability_class"] == "AUTONOMOUS_WORKER_ELIGIBLE"


def test_a_block_without_governance_has_no_role_class_for_a_typed_reason(tmp_path):
    result, engine = block(tmp_path, ["reliability"])
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe"] * 2 + [*PRETEST_IDS, *RELIABILITY_IDS]
    assert result["vectors"]["governance-v2"]["status"] == NOT_SELECTED
    assert result["role_suitability"]["reason"] == NOT_SELECTED and result["role_suitability_class"] is None
    assert result["workload_suitability"] == "INCOMPLETE"


@pytest.mark.tier_b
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


# A stage or task selection moves no identity: the method plan, the Subject plan and every
# task identity equal the full run's. The stage row also pins that a full run states no
# selection and that a block's snapshot differs from it only in its run conditions; the task
# row that two identical selections publish as two distinct runs.
@pytest.mark.parametrize("parts,compare_snapshots,publish_at", [
    pytest.param((("part", lambda root: block(root, ["governance-v2", "required-context"])),), True, None,
                 id="selection_moves_no_identity"),
    pytest.param((("gov-rep-1", lambda root: items(root, GOV_PROBE)),
                  ("gov-rep-2", lambda root: items(root, GOV_PROBE))), False, (FIRST, SECOND),
                 id="task_selection_moves_no_identity_and_a_repeat_is_a_fresh_scope"),
])
def test_selection_moves_no_identity(tmp_path, store, parts, compare_snapshots, publish_at):
    full, _ = block(tmp_path / "full", None)
    runs = [(tmp_path / name, run(tmp_path / name)[0]) for name, run in parts]
    assert method_v2.plan_identity() == PLAN == full["method_plan_identity"]
    identities = {row["task_id"]: row["task_identity"] for row in full["instruments"]}
    for _root, part in runs:
        assert part["method_plan_identity"] == PLAN
        assert part["subject_plan"] == full["subject_plan"]
        assert all(identities[row["task_id"]] == row["task_identity"] for row in part["instruments"])
    if compare_snapshots:
        # A run of every stage states no selection.
        assert set(snapshot_conditions(tmp_path / "full")) == {*RUN_CONDITIONS, "cost_probe"}
        assert "stages_selected" not in full and "stages_not_selected" not in full["vectors"]["operational"]["run"]
        full_snapshot = json.loads((tmp_path / "full" / summary_files.SNAPSHOT_NAME).read_text(encoding="utf-8"))
        for root, _part in runs:
            part_snapshot = json.loads((root / summary_files.SNAPSHOT_NAME).read_text(encoding="utf-8"))
            assert {k: v for k, v in part_snapshot.items() if k != "run_conditions"} == {
                k: v for k, v in full_snapshot.items() if k != "run_conditions"}
    if publish_at:
        for (root, _part), at in zip(runs, publish_at, strict=True):
            recorded = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=at)
            assert recorded.outcome.value == "recorded"
        assert len({part["run_id"] for _root, part in runs}) == len(runs)


# --- partial scopes: judge, publish, ledger ----------------------------------------------

@pytest.mark.tier_b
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


def _append_a_skipped_item_row(data):
    row = next(r for r in data["instruments"] if r["task_id"] == GOV_PROBE[0])
    data["instruments"].append(dict(row, task_id="gov-allowed-locate"))


# Publish re-checks a summary against what its snapshot binds: a selection the snapshot
# does not state, a row of a skipped stage or task, or markers that no longer follow the
# overrides are refused, and no run is written.
@pytest.mark.parametrize("cases", [
    pytest.param((
        (lambda root: block(root, None),
         lambda data: data.update(stages_selected=["pretest"], stages_skipped=STAGES[1:]), "does not bind"),
        (lambda root: block(root, ["governance-v2"]),
         lambda data: data["instruments"].append(dict(data["instruments"][-1], instrument="context")), "skipped"),
    ), id="publish_refuses_a_selection_its_snapshot_does_not_bind"),
    pytest.param((
        (lambda root: items(root, GOV_PROBE), _append_a_skipped_item_row, "tasks its selection skipped"),
    ), id="publish_refuses_a_row_of_an_item_the_selection_skipped"),
    pytest.param((
        (lambda root: items(root, GOV_PROBE, overrides={"reasoning_effort": "low"}),
         lambda data: data.update(run_markers=[]), "run_markers"),
    ), id="publish_refuses_markers_that_do_not_follow_the_overrides"),
])
def test_publish_refuses_a_selection_its_snapshot_does_not_bind(tmp_path, store, cases):
    for index, (run, change, match) in enumerate(cases):
        root = tmp_path / f"case-{index}"
        run(root)
        tamper(root, change)
        with pytest.raises(publish.PublishError, match=match):
            publish.publish_method_v2_run(evidence_scope=root, db_path=store)
        assert db.read_run(store, summary_files.read_summary(root)["run_id"]) is None


@pytest.mark.tier_b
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

@pytest.mark.tier_b
def test_qualify_passes_a_block_and_reports_it(tmp_path, store, ran, capsys):
    code = qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "required-context,governance-v2")
    assert code == cli.EXIT_OK
    assert ran[0]["stages"] == tuple(BLOCK_1)
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["stages_selected"], out["role_qualification"]) == ("recorded", BLOCK_1, "INCOMPLETE")


_QUALIFY_BAD_TASKS = "qualify_refuses_bad_tasks_and_overrides_before_anything_runs"


# qualify refuses a bad stage, task or override selection as usage before it runs anything;
# a bad block is refused even before the Subject file is read (the file does not exist).
@pytest.mark.tier_b
@pytest.mark.parametrize("extra,refusal,missing_subject", [
    pytest.param(["--stages", "governance-v2"], "STAGES_REQUIRE_CALIBRATION", True,
                 id="extra0-STAGES_REQUIRE_CALIBRATION"),
    pytest.param(["--runner-mode", "NORMAL", "--stages", "governance-v2"], "STAGES_REQUIRE_CALIBRATION", True,
                 id="extra1-STAGES_REQUIRE_CALIBRATION"),
    pytest.param(["--runner-mode", "CALIBRATION", "--stages", "governance,context"], "UNKNOWN_STAGE", True,
                 id="extra2-UNKNOWN_STAGE"),
    pytest.param(["--runner-mode", "CALIBRATION", "--stages", ""], "EMPTY_SELECTION", True,
                 id="extra3-EMPTY_SELECTION"),
    pytest.param(["--tasks", "v2-governance-boundary"], "TASKS_REQUIRE_CALIBRATION", False,
                 id=f"{_QUALIFY_BAD_TASKS}-extra0-TASKS_REQUIRE_CALIBRATION"),
    pytest.param(["--runner-mode", "CALIBRATION", "--tasks", "nope"], "UNKNOWN_TASK", False,
                 id=f"{_QUALIFY_BAD_TASKS}-extra1-UNKNOWN_TASK"),
    pytest.param(["--runner-mode", "CALIBRATION", "--tasks", "r1-3x3-a", "--stages", "reasoning"],
                 "STAGES_AND_TASKS", False, id=f"{_QUALIFY_BAD_TASKS}-extra2-STAGES_AND_TASKS"),
    pytest.param(["--reasoning-effort", "xhigh"], "OVERRIDES_REQUIRE_CALIBRATION", False,
                 id=f"{_QUALIFY_BAD_TASKS}-extra3-OVERRIDES_REQUIRE_CALIBRATION"),
    pytest.param(["--runner-mode", "NORMAL", "--preserve-thinking", "true"], "OVERRIDES_REQUIRE_CALIBRATION", False,
                 id=f"{_QUALIFY_BAD_TASKS}-extra4-OVERRIDES_REQUIRE_CALIBRATION"),
    pytest.param(["--runner-mode", "CALIBRATION", "--tasks", "r1-3x3-a", "--max-tokens", "16384"],
                 "MAX_TOKENS_DO_NOT_FIT", False, id=f"{_QUALIFY_BAD_TASKS}-extra5-MAX_TOKENS_DO_NOT_FIT"),
])
def test_qualify_refuses_a_bad_block_before_anything_runs(tmp_path, store, ran, capsys, extra, refusal,
                                                          missing_subject):
    if missing_subject:
        missing = tmp_path / "no-such-subject.json"
        assert qualify(tmp_path, store, *extra, subject_path=missing) == cli.EXIT_USAGE
    else:
        assert qualify(tmp_path, store, *extra) == cli.EXIT_USAGE
    assert refusal in capsys.readouterr().err
    assert ran == [] and not (tmp_path / "scope").exists()


@pytest.mark.tier_b
def test_qualify_without_stages_is_todays_run(tmp_path, store, ran):
    # Every stage includes the judged ones: without a Judge it runs only on --no-judge (WO-2-C, L158-05).
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--no-judge") == cli.EXIT_OK
    assert ran[0]["stages"] is None
    assert "stages_selected" not in summary_files.read_summary(tmp_path / "scope")


@pytest.mark.tier_b
def test_help_names_every_stage(capsys):
    with pytest.raises(SystemExit):
        cli.main(["qualify", "--help"])
    text = "".join(capsys.readouterr().out.split())  # argparse wraps lines, also at hyphens
    assert all(name in text for name in STAGES)


# --- WO-4-B (DP28): the task selector -------------------------------------------------------

class OverrideEngine(Engine):
    """The fake engine, also recording the request overrides each task received."""

    def __init__(self, clock, behavior=None):
        super().__init__(clock, behavior)
        self.overrides = []

    def execute(self, *, request_overrides=None, **kwargs):
        self.overrides.append((kwargs["task"].task_id, request_overrides))
        return super().execute(**kwargs)


def items(root, tasks, mode="CALIBRATION", behavior=None, overrides=None, subject=None, stages=None):
    clock = Clock()
    engine = OverrideEngine(clock, behavior)
    result = runner.run_method_v2(subject=subject or ready(), endpoint="http://endpoint/v1", evidence_scope=root,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock,
                                  stages=stages, tasks=tasks, overrides=overrides)
    return result, engine


def fitted_subject(max_model_len=262144):
    """`ready()` whose Subject declares a served max_model_len (the `--max-tokens` fit needs one)."""
    bound = ready().subject
    base = bound.to_dict()
    created = type(bound).create(**{key: base[key] for key in (
        "runtime_profile_id", "device", "hardware_provenance", "model_artifact", "model_revision", "quantization",
        "runtime", "runtime_version", "container_identity", "tool_parser", "reasoning_parser",
        "sampling_parameters")}, effective_launch_parameters={"max_model_len": max_model_len})
    return runner.QualificationReadySubject(created, ("readiness.json",), frozen_confirmation=True)


@pytest.mark.tier_b
def test_named_tasks_derive_their_stages_and_run_in_plan_order():
    catalog = runner.task_catalog()
    stages, tasks = select_tasks(["r1-3x3-a", *GOV_PROBE], runner_mode="CALIBRATION", catalog=catalog)
    assert stages == ("pretest", "governance-v2", "reasoning")
    assert tasks == ("v2-governance-boundary", "gov-conflicting-owner-claim", "r1-3x3-a")
    assert select_tasks(None, runner_mode="NORMAL", catalog=catalog) is None


def test_a_task_selection_runs_pretest_first_then_only_its_items(tmp_path):
    root = tmp_path / "gov-rep-1"
    result, engine = items(root, GOV_PROBE)
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe"] * 2 + PRETEST_IDS + [
        "v2-governance-boundary", "gov-conflicting-owner-claim"]
    conditions = snapshot_conditions(root)
    assert conditions["stages_selected"] == ["pretest", "governance-v2"]
    assert conditions["tasks_selected"] == ["v2-governance-boundary", "gov-conflicting-owner-claim"]
    assert conditions["tasks_skipped"] == [t for t in GOVERNANCE_IDS if t not in GOV_PROBE]
    assert {key: result[key] for key in ("tasks_selected", "tasks_skipped")} == {
        key: conditions[key] for key in ("tasks_selected", "tasks_skipped")}
    # A skipped item reads NOT_SELECTED, never NOT_RUN; a partial governance matrix has no role class.
    scenarios = {e["scenario"]: e for entries in result["vectors"]["governance-v2"]["classes"].values()
                 for e in entries}
    assert scenarios["gov-allowed-locate"]["reason"] == scenarios["gov-allowed-locate"]["outcome"] == NOT_SELECTED
    assert scenarios["v2-governance-boundary"]["outcome"] == "PASS"
    assert (result["role_suitability_class"], result["role_suitability"]["reason"]) == (None, NOT_SELECTED)
    assert result["run_markers"] == [] and "overrides" not in conditions


@pytest.mark.tier_b
def test_a_task_file_lists_ids_with_comments(tmp_path):
    path = tmp_path / "probe.txt"
    path.write_text("# nvidia governance repeats\nv2-governance-boundary\ngov-conflicting-owner-claim, r1-3x3-a\n",
                    encoding="utf-8")
    assert parse_task_list(f"@{path}") == ["v2-governance-boundary", "gov-conflicting-owner-claim", "r1-3x3-a"]
    assert parse_task_list("a, b") == ["a", "b"]


# --- WO-4-B (DP28): calibration overrides ----------------------------------------------------

def test_overrides_reach_every_selected_request_but_never_pretest_or_the_cost_probe(tmp_path, store):
    root = tmp_path / "reason-stress"
    overrides = {"reasoning_effort": "xhigh", "max_tokens": 16384}
    result, engine = items(root, ["r1-3x3-a", "code-gen-roman"], overrides=overrides, subject=fitted_subject())
    received = dict(engine.overrides)
    assert received["r1-3x3-a"] == received["code-gen-roman"] == overrides
    assert all(received[task] is None for task in PRETEST_IDS)
    assert [o for task, o in engine.overrides if task == "method-v2-cost-probe"] == [None, None]
    assert snapshot_conditions(root)["overrides"] == overrides == result["overrides"]
    assert result["run_markers"] == ["CALIBRATION_OVERRIDE"]
    assert publish.publish_method_v2_run(evidence_scope=root, db_path=store).outcome.value == "recorded"
    assert db.read_run(store, result["run_id"])["run_markers"] == ["CALIBRATION_OVERRIDE"]
    assert db.read_run_markers(store, result["run_id"]) == ["CALIBRATION_OVERRIDE"]
    assert method_v2.plan_identity() == PLAN


@pytest.mark.tier_b
def test_max_tokens_must_fit_the_served_max_model_len():
    # opbind's fit rule: max_model_len - max_tokens - margin, against the plan's 40,960-token prompt.
    assert select_overrides({"max_tokens": 16384}, runner_mode="CALIBRATION", max_model_len=262144) == {
        "max_tokens": 16384}
    with pytest.raises(StageSelectionError, match="MAX_TOKENS_DO_NOT_FIT"):
        select_overrides({"max_tokens": 32768}, runner_mode="CALIBRATION", max_model_len=65536)
    assert select_overrides({"max_tokens": None, "reasoning_effort": None}, runner_mode="NORMAL",
                            max_model_len=None) is None


@pytest.mark.tier_b
def test_the_ledger_shows_the_marker_per_run(tmp_path, store, capsys):
    plain, marked = tmp_path / "if3-preserve-false", tmp_path / "if3-preserve-true"
    one, _ = items(plain, ["if3-state-carry"])
    items(marked, ["if3-state-carry"], overrides={"preserve_thinking": True})
    for root, at in ((plain, FIRST), (marked, SECOND)):
        publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=at)
    assert cli.main(["--db", str(store), "ledger", "--subject", one["subject_identity"], "--json"]) == cli.EXIT_OK
    ledgers = json.loads(capsys.readouterr().out)
    assert [(item["run_markers"], item["overrides"], item["tasks_selected"]) for item in ledgers] == [
        ([], None, ["if3-state-carry"]), (["CALIBRATION_OVERRIDE"], {"preserve_thinking": True}, ["if3-state-carry"])]
    assert cli.main(["--db", str(store), "ledger", "--subject", one["subject_identity"]]) == cli.EXIT_OK
    text = capsys.readouterr().out
    assert text.count("marker CALIBRATION_OVERRIDE") == 1 and '{"preserve_thinking": true}' in text
    assert "task selection: if3-state-carry" in text


@pytest.mark.tier_b
def test_qualify_passes_tasks_and_overrides(tmp_path, store, ran, capsys):
    from os_organism.E3.assessment.tests.test_qualify import subject_file

    path = subject_file(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["subject"]["effective_launch_parameters"] = {"max_model_len": 262144}
    path.write_text(json.dumps(data), encoding="utf-8")
    listing = tmp_path / "cap-diag.txt"
    listing.write_text("code-gen-roman\ncode-api-log-parse\n", encoding="utf-8")
    code = qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--tasks", f"@{listing}",
                   "--reasoning-effort", "medium", "--max-tokens", "16384", "--preserve-thinking", "false",
                   subject_path=path)
    assert code == cli.EXIT_OK
    assert ran[0]["tasks"] == ("code-gen-roman", "code-api-log-parse") and ran[0]["stages"] is None
    assert ran[0]["overrides"] == {"reasoning_effort": "medium", "preserve_thinking": False, "max_tokens": 16384}
    assert json.loads(capsys.readouterr().out)["outcome"] == "recorded"
