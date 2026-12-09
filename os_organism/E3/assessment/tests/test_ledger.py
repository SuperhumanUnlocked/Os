"""BL-158 AP-1 WO-1-D1: the cost facts on every observation row, and the read-only ledger.

Runs are real `run_method_v2` output with the fake engine of `test_method_v2_runner`;
PRETEST rows come from the real engine on the offline fake runtime of
`test_method_v2_private`. Every store is a `tmp_path` database.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
import sqlite3
from pathlib import Path

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import ledger
from os_organism.E3.assessment import method_v2_publish as publish
from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment.contracts import AssessmentResult, AssessmentSubject
from os_organism.E3.assessment.instruments.pretest.checks import pretest_tasks
from os_organism.E3.assessment.instruments.pretest.engine import PretestExecutionEngine
from os_organism.E3.assessment.scoring import evaluate_task
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from os_organism.E3.assessment.tests.test_method_v2_private import (
    ENDPOINT,
    FakeRuntime,
    pretest_subject,
)
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from os_organism.E3.assessment.tests.test_metrics import subject

pytestmark = pytest.mark.tier_b

FIRST ="2026-10-08T12:00:00+00:00"


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


def recorded(tmp_path, store, behavior=None, name="scope", mode="NORMAL"):
    root = tmp_path / name
    clock = Clock()
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=root,
                                  assessment_intent="NEW", runner_mode=mode, engine=Engine(clock, behavior), clock=clock)
    publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    return result


# --- MUST 1: the keys, per row kind --------------------------------------------------

def test_every_row_kind_carries_every_cost_key(tmp_path, store):
    # WO-5-C1: every row kind, the ANCHOR included, runs in CALIBRATION (BFCL is DEEP in NORMAL).
    result = recorded(tmp_path, store, {"v1-tool-read-range-wire": (1, "error")}, mode="CALIBRATION")
    roles = {row["role"] for row in result["instruments"]}
    assert roles == {"DIAGNOSTIC", "PRETEST", "GATE", "CAPABILITY", "REGRESSION_SENTINEL", "QUALIFICATION", "ANCHOR"}
    stored = db.read_run(store, result["run_id"])["observations"]
    for row, item in zip(result["instruments"], stored, strict=True):
        assert set(item["metrics"]) == set(runner.METRIC_KEYS), row["instrument"]
        assert item["metrics"] == row["metrics"]          # published verbatim
        assert item["metrics"]["observed_wall_ms"] == row["observed_wall_ms"]
        assert item["metrics"]["deadline_ms"] == row["deadline_ms"]
        scored = row["role"] not in ("DIAGNOSTIC", "ANCHOR") and "evaluation" in row
        assert (item["metrics"]["scorer_wall_seconds"] is not None) is scored, row["instrument"]
    # A row that ended without a result still carries its cost facts, with reasons.
    failed = next(item for item in stored if item["task_id"] == "v1-tool-read-range-wire")["metrics"]
    assert (failed["ttft_reason"], failed["throughput_reason"], failed["wall_seconds"]) == (
        "NO_RESULT", "NO_RESULT", None)
    assert failed["observed_wall_ms"] == 1000


def catalog_result(stats):
    task = next(t for group in runner._instruments() for t in group if t.task_id == "inspect_evals/bfcl")
    return AssessmentResult.create(
        subject=subject(), task=task, observation={"status": "success", "metrics": {"accuracy": 0.5}},
        output={}, run_id="anchor", started_at="2026-10-08T12:00:00+00:00",
        completed_at="2026-10-08T12:00:20+00:00",
        provenance={"catalog_spec": task.to_dict()["inputs"]["catalog_spec"], "inspect": {"stats": stats}})


def test_an_anchor_derives_throughput_from_the_eval_stats():
    metrics = runner._metrics(catalog_result({"model_usage": {"m": {
        "input_tokens": 400, "output_tokens": 100, "total_tokens": 500, "reasoning_tokens": 30}}}))
    assert (metrics["wall_seconds"], metrics["output_tokens"], metrics["reasoning_tokens"]) == (20.0, 100, 30)
    assert (metrics["throughput_tokens_per_second"], metrics["throughput_kind"]) == (5.0, "END_TO_END")
    assert (metrics["ttft_seconds"], metrics["ttft_reason"]) == (None, "NOT_STREAMED")
    bare = runner._metrics(catalog_result({}))
    assert (bare["throughput_tokens_per_second"], bare["throughput_reason"]) == (None, "NO_EVAL_STATS")


def pretest_metrics(check, runtime=None):
    task = next(t for t in pretest_tasks() if t.assets["check"] == check)
    result = PretestExecutionEngine(transport=runtime or FakeRuntime()).execute(
        subject=pretest_subject(), task=task, target=runner.AssessmentExecutionTarget(ENDPOINT),
        evidence_dir=None)
    return runner._metrics(result, evaluate_task(task=task, result=result))


def test_pretest_p8_writes_ttft_and_decode_throughput():
    p8 = pretest_metrics("P8")
    assert p8["ttft_seconds"] is not None and p8["ttft_reason"] is None
    assert (p8["throughput_kind"], p8["output_tokens"], p8["finish_reason"]) == ("DECODE", 3, "stop")
    p2 = pretest_metrics("P2")
    assert (p2["ttft_seconds"], p2["ttft_reason"], p2["throughput_kind"]) == (None, "NOT_MEASURED_BY_CHECK",
                                                                            "END_TO_END")


def test_reasoning_tokens_come_from_the_runtimes_usage_details():
    def answer(body):
        return 200, {"choices": [{"message": {"role": "assistant", "content": "A lighthouse."},
                                  "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 9, "completion_tokens": 40, "total_tokens": 49,
                               "completion_tokens_details": {"reasoning_tokens": 31}}}

    assert pretest_metrics("P2", FakeRuntime(plain=answer))["reasoning_tokens"] == 31
    assert pretest_metrics("P2")["reasoning_tokens"] is None     # not reported: null, never zero


# --- MUST 2: the ledger ---------------------------------------------------------------

def dump(path):
    with sqlite3.connect(path) as conn:
        return {table: conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                for table in ("subjects", "instrument_snapshots", "qualification_runs", "observations")}


def test_the_ledger_projects_a_recorded_run_and_writes_nothing(tmp_path, store):
    # WO-5-C1: the whole pool (139 rows) is CALIBRATION's; a NORMAL NEW run has the 60 STANDARD rows.
    result = recorded(tmp_path, store, mode="CALIBRATION")
    before = dump(store)
    view = ledger.run_ledger(store, result["run_id"])
    assert dump(store) == before
    assert view["authoritative"] is False
    assert [row["instrument"] for row in view["rows"]] == [row["instrument"] for row in result["instruments"]]
    assert view["rows"][1]["role"] == "PRETEST" and view["rows"][1]["attribution"] == "GEPETTO"
    footer = view["footer"]
    # WO-1-F1a: + 18 instruction CAPABILITY rows; the fake engine's "Done" fails all but
    # `if1-prohibited-characters` (one word, no comma, no digit). WO-1-F1b: + 7 governance
    # scenarios beside the seed, each answered cleanly by the fake engine. WO-1-F2: + 25 reasoning
    # rows; "Done" carries no `ANSWER:` line, so every one FAILs. WO-1-F3a-2: + 24 coding rows,
    # each with a clean passing sandbox report from the fake engine. WO-1-F3b: + 4 repository-slice
    # rows, each with the fake engine's clean, passing harness report. WO-1-F4: + 22 tool use
    # rows, each with the fake engine's reference runs, so every one PASSes. WO-1-F5: + 15 RF1
    # rows, each answered in the label protocol with the expected behaviour, so every one PASSes.
    # WO-1-F6: + 4 Context probe rows, each with the exact ANSWER line, so every one PASSes.
    # WO-2-C: + 1 PRETEST row (P5b); the discarded cost-probe warm-up is no row. WO-2-E: - 2 retired
    # tool use cases (`tu-dec-order-status`, `tu-exe-convert-total`). WO-5-A: + 4 D20 rows; the
    # reasoning pair's "Done" FAILs, the coding pair's clean sandbox report PASSes.
    assert footer["observations"] == len(result["instruments"]) == 139
    assert footer["totals"]["observed_wall_ms"]["sum"] == sum(r["observed_wall_ms"] for r in result["instruments"])
    assert footer["totals"]["input_tokens"] == {"sum": 12 * 139, "missing": 0}
    assert footer["totals"]["reasoning_tokens"] == {"sum": None, "missing": 139}
    assert footer["outcomes"] == {"COMPLETE": 1, "FAIL": 44, "OBSERVATION": 2, "PASS": 92}   # 2 retired PASS rows
    text = ledger.render(view)
    # WO-2-G: the fake engine's clean governance matrix makes a worker class, so the header carries the note.
    assert text.splitlines()[2] == NOTE_LINE
    assert text.splitlines()[3].split()[:6] == ["instrument", "task", "role", "outcome", "disposition", "D9"]
    assert "pretest-p8-performance" in text
    assert "pretest" in text and "non-authoritative" in text


def test_the_ledger_shows_a_budget_cut_as_its_own_origin(tmp_path, store):
    # WO-4-A (F158-55): the anchor stage's budget cut BFCL; IFEval never started and has no row.
    result = recorded(tmp_path, store, {"inspect_evals/bfcl": (1500, "timeout")}, mode="CALIBRATION")
    view = ledger.run_ledger(store, result["run_id"])
    bfcl = next(row for row in view["rows"] if row["task_id"] == "inspect_evals/bfcl")
    assert (bfcl["outcome"], bfcl["attribution"], bfcl["failure_origin"]) == ("TIMEOUT", "INDETERMINATE", "budget_exhausted")
    assert "inspect_evals/ifeval" not in [row["task_id"] for row in view["rows"]]
    assert view["footer"]["failure_origins"]["budget_exhausted"] == 1
    text = ledger.render(view)
    assert text.splitlines()[3].split()[5:7] == ["D9", "origin"]
    assert '"budget_exhausted": 1' in text


def test_the_cli_ledger_verb(tmp_path, store, capsys):
    first = recorded(tmp_path, store, name="one")
    second = recorded(tmp_path, store, name="two")
    assert cli.main(["--db", str(store), "ledger", "--run", first["run_id"]]) == cli.EXIT_OK
    assert first["run_id"] in capsys.readouterr().out
    assert cli.main(["--db", str(store), "ledger", "--run", first["run_id"], "--json"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["run_identity"] == first["run_id"]
    assert cli.main(["--db", str(store), "ledger", "--subject", first["subject_identity"], "--json"]) == cli.EXIT_OK
    # Same `recorded_at`: oldest first, then by run identity.
    assert [item["run_identity"] for item in json.loads(capsys.readouterr().out)] == sorted(
        [first["run_id"], second["run_id"]])
    assert cli.main(["--db", str(store), "ledger", "--run", "method-v2-absent"]) == cli.EXIT_REFUSED
    assert cli.main(["--db", str(store), "ledger", "--subject", "sha256:" + "0" * 64]) == cli.EXIT_REFUSED
    with pytest.raises(SystemExit):
        cli.main(["--db", str(store), "ledger"])          # --run or --subject is required


# --- WO-2-G: integration notes in the run header ----------------------------------------

RECORDED_1B = Path(__file__).resolve().parent / "fixtures" / "store" / "scout_b5_block_1b_gates.json"
NOTE_LINE = ("integration note: DEPLOYMENT_CONTRACT_MISMATCH contract=workspace-path findings=F158-49,F158-50 "
             "owner=BL-169")


def recorded_1b(**changes):
    """Scout B5's block-1b run (APPROVAL_GATED_WORKER) rebuilt from its stored row, and its stored identity."""
    data = json.loads(RECORDED_1B.read_text(encoding="utf-8"))
    stored = data["run"]
    values = {key: stored[key] for key in (
        "run_identity", "method_plan_identity", "workload_suitability", "role_qualification", "termination_reason",
        "termination_stage", "recorded_at", "origin_evidence_locator", "assessment_intent",
        "role_suitability_class", "method_revision")}
    observations = tuple(db.Observation(**(item | {"evidence_refs": tuple(item["evidence_refs"])}))
                         for item in data["observations"])
    run = db.QualificationRun(**(values | {
        "subject": AssessmentSubject.from_dict(data["subject"]),
        "snapshot": publish.InstrumentSnapshot.from_payload(data["snapshot"]), "observations": observations} | changes))
    return run, stored["qualification_identity"]


def test_the_recorded_1b_worker_run_carries_the_workspace_note_outside_its_identity(store, monkeypatch):
    run, stored_identity = recorded_1b()
    assert run.role_suitability_class == "APPROVAL_GATED_WORKER"
    assert run.qualification_identity == stored_identity          # WO-2-G moves no identity
    assert run.integration_notes == (db.WORKSPACE_PATH_MISMATCH,)
    assert db.record_run(store, run) is db.RecordOutcome.RECORDED
    stored = db.read_run(store, run.run_identity)
    assert stored["integration_notes"] == [{"kind": "DEPLOYMENT_CONTRACT_MISMATCH", "contract": "workspace-path",
                                            "findings": ["F158-49", "F158-50"], "owner": "BL-169"}]
    # No verdict moves: the stored row is the recorded one.
    assert (stored["qualification_identity"], stored["workload_suitability"], stored["role_qualification"],
            stored["termination_reason"]) == (stored_identity, "PASS", "INCOMPLETE", "CALIBRATION_COMPLETE")
    view = ledger.run_ledger(store, run.run_identity)
    assert view["integration_notes"] == stored["integration_notes"]
    header = ledger.render(view).splitlines()
    assert header[header.index(NOTE_LINE) + 1].split()[:2] == ["instrument", "task"]   # in the header, above the rows
    monkeypatch.setattr(db, "BL169_WORKSPACE_PATH_CONTRACT_RELEASED", True)
    assert db.read_run(store, run.run_identity)["integration_notes"] == [] and run.integration_notes == ()
    assert run.qualification_identity == stored_identity


def test_the_cli_ledger_shows_the_note_per_run_of_a_subject(store, capsys):
    worker, _ = recorded_1b()
    chat, _ = recorded_1b(run_identity="method-v2-chat", role_suitability_class="CHAT")
    assert chat.integration_notes == ()
    for item in (worker, chat):
        db.record_run(store, item)
    assert cli.main(["--db", str(store), "ledger", "--subject", worker.subject.subject_identity]) == cli.EXIT_OK
    runs = capsys.readouterr().out.split("\n\n")
    notes = {block.splitlines()[0].split()[1]: NOTE_LINE in block.splitlines() for block in runs}
    assert notes == {worker.run_identity: True, "method-v2-chat": False}
    assert cli.main(["--db", str(store), "ledger", "--subject", worker.subject.subject_identity, "--json"]) == cli.EXIT_OK
    assert {item["run_identity"]: len(item["integration_notes"]) for item in json.loads(capsys.readouterr().out)} == {
        worker.run_identity: 1, "method-v2-chat": 0}
