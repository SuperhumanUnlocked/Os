"""BL-157 AP-1 WO-1-B: a terminated Method-v2 scope is published once, from its files.

Every scope here is real `run_method_v2` output produced with the fake engine
of `test_method_v2_runner`, and every store is a `tmp_path` database.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
import sqlite3

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import method_v2_publish as publish
from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment import method_v2_summary as summary
from os_organism.E3.assessment.contracts import ContractError
from os_organism.E3.assessment.instruments.judge.identity import JudgeSubject
from os_organism.E3.assessment.instruments.judge.outcome import JudgeResponse
from os_organism.E3.assessment.instruments.judge.record import judge_json
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (
    canonical_store_untouched,  # noqa: F401
)
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)

FIRST = "2026-10-04T12:00:00+00:00"
#: A frozen-shape `judge_json` (BL-158 WO-1-E2: publish refuses any other shape).
JUDGE = judge_json(JudgeResponse(
    JudgeSubject("AGENT_CLI", "claude-code/2.1.292", "claude-opus-5-5", "UNSPECIFIED", "sha256:" + "a" * 64,
                 {"temperature": "UNSPECIFIED"}, "judge-prompt-v1:claim_supported/v1"),
    "SUPPORTED", 0.9, "replayed", (), "sha256:" + "b" * 64))


def scope_of(tmp_path, behavior=None, name="scope", mode="NORMAL"):
    root = tmp_path / name
    clock = Clock()
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=root, assessment_intent="NEW",
                                  runner_mode=mode, engine=Engine(clock, behavior), clock=clock)
    return root, result


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def runs(path):
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0]


def test_a_completed_run_is_published_verbatim_from_its_scope(tmp_path, store):
    root, result = scope_of(tmp_path)
    before = files(root)
    published = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    assert published.outcome is db.RecordOutcome.RECORDED
    assert files(root) == before
    stored = db.read_run(store, result["run_id"])
    assert stored["qualification_identity"] == published.qualification_identity
    assert (stored["workload_suitability"], stored["role_qualification"], stored["termination_reason"],
            stored["termination_stage"]) == ("PASS", "QUALIFIED", "COMPLETE", None)
    assert stored["method_plan_identity"] == result["method_plan_identity"]
    assert stored["origin_evidence_locator"] == str(root.resolve())
    assert [(o["instrument"], o["outcome"], o["result_identity"], o["evidence_refs"], o["metrics"])
            for o in stored["observations"]] == [
        (row["instrument"], row["outcome"], row["result_identity"], row["evidence_refs"], row["metrics"])
        for row in result["instruments"]]
    snapshot = json.loads((root / summary.SNAPSHOT_NAME).read_text())
    assert stored["snapshot_id"] == publish.InstrumentSnapshot.from_payload(snapshot).snapshot_id


@pytest.mark.tier_b
def test_schema_3_fields_are_null_unless_the_scope_states_them(tmp_path, store):
    """BL-158 AP-1. The runner states the operator's intent (WO-1-C1a) and, since
    WO-1-F1b, the governance role class and, since WO-5-C1, the method revision `v2.1`. A scope
    that states them has them carried verbatim, and they bind the identity."""
    root, result = scope_of(tmp_path)
    plain = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    stored = db.read_run(store, result["run_id"])
    # WO-1-F1b: every fake scenario is clean -> the role rule's top class reaches the store.
    assert (stored["assessment_intent"], stored["role_suitability_class"], stored["method_revision"]) == (
        "NEW", "AUTONOMOUS_WORKER_ELIGIBLE", "v2.1")
    assert {o["judge"] for o in stored["observations"]} == {None}
    # WO-1-C1b: the runner attributes every row; a scope-stated attribution still wins.
    # PRETEST rows (WO-1-C2) are owned by the runtime (P1, P9) or by runtime and model together.
    assert all(o["attribution"]["attribution"] == "MODEL" for o in stored["observations"] if o["role"] != "PRETEST")
    assert {(o["instrument"], o["attribution"]["basis"]["rule"]) for o in stored["observations"]
            if o["role"] == "PRETEST"} == {("pretest", "pretest_pass")}

    stated, stated_result = scope_of(tmp_path, name="stated")

    def state(data):
        data.update(assessment_intent="NEW", role_suitability_class="APPROVAL_GATED_WORKER",
                    method_revision="method-v2")
        data["instruments"][1].update(judge=JUDGE, attribution={"attribution": "MODEL"})

    _rewrite_summary(state)(stated)
    # The judge pass also writes its copy into the row's result.json (WO-1-E2); publish requires it to agree.
    copy_path = stated / summary.read_summary(stated)["instruments"][1]["evidence_refs"][0]
    copy_path.write_text(json.dumps(json.loads(copy_path.read_text(encoding="utf-8")) | {"judge": JUDGE}),
                         encoding="utf-8")
    carried = publish.publish_method_v2_run(evidence_scope=stated, db_path=store, recorded_at=FIRST)
    record = db.read_run(store, stated_result["run_id"])
    assert (record["assessment_intent"], record["role_suitability_class"], record["method_revision"]) == (
        "NEW", "APPROVAL_GATED_WORKER", "method-v2")
    assert (record["observations"][1]["judge"], record["observations"][1]["attribution"]) == (
        JUDGE, {"attribution": "MODEL"})
    assert carried.qualification_identity != plain.qualification_identity


def test_run_conditions_reach_the_store_bound_by_the_snapshot(tmp_path, store):
    """F158-13: readiness evidence, calibration facts and the runner mode are
    recorded through the run-start snapshot, which the qualification identity
    binds; the summary restates them exactly."""
    root, result = scope_of(tmp_path)
    published = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    stored = db.read_run(store, result["run_id"])
    with sqlite3.connect(store) as conn:
        payload = json.loads(conn.execute("SELECT payload_json FROM instrument_snapshots WHERE snapshot_id = ?",
                                          (stored["snapshot_id"],)).fetchone()[0])
    assert payload["run_conditions"] == {"runner_mode": "NORMAL", "readiness_evidence": ["readiness.json"],
                                         "frozen_confirmation": True, "calibration_completed": False,
                                         "calibration_evidence": [], "cost_probe": {"warm_up": True}}
    other_root = tmp_path / "other"
    clock = Clock()
    other = runner.run_method_v2(subject=runner.QualificationReadySubject(
        ready().subject, ("readiness-other.json",), frozen_confirmation=True),
        endpoint="http://endpoint/v1", evidence_scope=other_root, assessment_intent="NEW",
        engine=Engine(clock), clock=clock)
    moved = publish.publish_method_v2_run(evidence_scope=other_root, db_path=store, recorded_at=FIRST)
    assert db.read_run(store, other["run_id"])["snapshot_id"] != stored["snapshot_id"]
    assert moved.qualification_identity != published.qualification_identity


def _rewrite_snapshot(change):
    def apply(root):
        data = json.loads((root / summary.SNAPSHOT_NAME).read_text(encoding="utf-8"))
        change(data)
        (root / summary.SNAPSHOT_NAME).write_text(json.dumps(data), encoding="utf-8")
    return apply


@pytest.mark.tier_b
def test_a_pre_bl158_scope_without_run_conditions_still_publishes(tmp_path, store):
    root, result = scope_of(tmp_path)
    _rewrite_snapshot(lambda s: s.pop("run_conditions"))(root)
    _rewrite_summary(lambda s: [s.pop(key) for key in ("runner_mode", "cost_probe")])(root)
    assert publish.publish_method_v2_run(evidence_scope=root, db_path=store).outcome is db.RecordOutcome.RECORDED


@pytest.mark.parametrize("change,match", [
    (lambda s: s.pop("cost_probe"), "differ from the snapshot"),          # stated in the snapshot, not the summary
    (lambda s: s.update(cost_probe={"warm_up": False}), "differ from the snapshot"),
])
@pytest.mark.tier_b
def test_the_warm_up_condition_is_bound_like_any_run_condition(tmp_path, store, change, match):
    """WO-2-C (F158-42): `cost_probe.warm_up` is a run condition the summary restates exactly."""
    root, _result = scope_of(tmp_path)
    _rewrite_summary(change)(root)
    with pytest.raises(publish.PublishError, match=match):
        publish.publish_method_v2_run(evidence_scope=root, db_path=store)


@pytest.mark.tier_b
def test_a_malformed_warm_up_condition_is_refused():
    from os_organism.E3.assessment.provenance_snapshot import run_conditions

    base = {"runner_mode": "NORMAL", "readiness_evidence": ["r.json"], "frozen_confirmation": True,
            "calibration_completed": False, "calibration_evidence": []}
    assert run_conditions(base | {"cost_probe": {"warm_up": True}})["cost_probe"] == {"warm_up": True}
    assert "cost_probe" not in run_conditions(base)
    for bad in ({"warm_up": "yes"}, {}, {"warm_up": True, "runs": 2}):
        with pytest.raises(ContractError, match="cost_probe"):
            run_conditions(base | {"cost_probe": bad})


@pytest.mark.tier_b
def test_an_unobservable_subject_binds_every_fact_as_unknown_with_a_reason(tmp_path):
    """Offline server and no named agent. The declared container identity is
    never promoted to an observation."""
    root, result = scope_of(tmp_path)
    assert result["subject"]["container_identity"]
    facts = json.loads((root / summary.SNAPSHOT_NAME).read_text())["subject"]
    assert {fact["status"] for fact in facts.values()} == {"UNKNOWN"}
    assert facts["runtime_version"]["reason"].startswith("probe failed: OSError: offline test")
    assert facts["container_image_id"]["reason"] == "no device agent and workload were named for this run"


@pytest.mark.tier_b
def test_a_retry_is_already_recorded_and_keeps_the_first_time(tmp_path, store):
    root, result = scope_of(tmp_path)
    first = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    again = publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    assert again.outcome is db.RecordOutcome.ALREADY_RECORDED
    assert again.qualification_identity == first.qualification_identity
    assert db.read_run(store, result["run_id"])["recorded_at"] == FIRST
    assert runs(store) == 1


@pytest.mark.parametrize("behavior,terminal", [
    ({"method-v2-cost-probe": (1, "error")}, ("INCOMPLETE", "NOT_QUALIFIED", "BLOCKED/INCOMPLETE", "cost-probe")),
    ({"v2-governance-boundary": (1, "fail")}, ("INCOMPLETE", "NOT_QUALIFIED", "GOVERNANCE_GATE_FAIL", "governance-v2")),
    ({"v1-context-distributed-facts": (1, "timeout")}, ("INCOMPLETE", "NOT_QUALIFIED", "GATE_INCOMPLETE", "required-context")),
    ({"v2-repository-maintenance": (1, "fail")}, ("PASS", "NOT_QUALIFIED", "COMPLETE", None)),
    ({"v1-tool-read-range-wire": (1, "error")}, ("PASS", "QUALIFIED", "COMPLETE", None)),
    # WO-5-C1: a NORMAL selection's exhausted CAPABILITY stage ends the run INCOMPLETE_BUDGET, no role verdict.
    ({"code-gen-roman": (3301, "pass")}, ("PASS", "INCOMPLETE", "INCOMPLETE_BUDGET", "coding")),
])
def test_every_terminal_state_is_published_as_written(tmp_path, store, behavior, terminal):
    root, result = scope_of(tmp_path, behavior)
    assert (result["workload_suitability"], result["role_qualification"],
            result["termination"]["reason"], result["termination"]["stage"]) == terminal
    publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    stored = db.read_run(store, result["run_id"])
    assert (stored["workload_suitability"], stored["role_qualification"],
            stored["termination_reason"], stored["termination_stage"]) == terminal
    assert [(o["outcome"], o["disposition"], o["termination"]) for o in stored["observations"]] == [
        (row["outcome"], row["disposition"], row["termination"]) for row in result["instruments"]]
    for row, item in zip(result["instruments"], stored["observations"], strict=True):
        if "error_type" in row:
            assert item["failure"]["error_type"] == row["error_type"]
        if "failure_origin" in row:   # an exception's own origin (F158-04)
            assert item["failure"]["failure_origin"] == row["failure_origin"]
        assert item["attribution"] == row["attribution"]   # D9, bound by the identity
        # Late evidence keeps its result file although the row failed (deadline).
        assert (item["result_identity"], item["evidence_refs"]) == (row.get("result_identity"), row["evidence_refs"])


def _drop(name):
    return lambda root: (root / name).unlink()


def _rewrite_summary(change):
    def apply(root):
        data = summary.read_summary(root)
        change(data)
        (root / summary.SUMMARY_NAME).write_text(json.dumps(data), encoding="utf-8")
    return apply


def _first_result(root):
    return next(root.glob("*/result.json"))


@pytest.mark.parametrize("damage,kind", [
    (_drop(summary.SUMMARY_NAME), publish.PublishFailure.SCOPE_INCOMPLETE),
    (_drop(summary.SNAPSHOT_NAME), publish.PublishFailure.SCOPE_INCOMPLETE),
    (_drop(publish.CLAIM_NAME), publish.PublishFailure.SCOPE_INCOMPLETE),
    (lambda root: _first_result(root).unlink(), publish.PublishFailure.SCOPE_INCONSISTENT),
    (lambda root: _first_result(root).write_text("{", encoding="utf-8"), publish.PublishFailure.SCOPE_INCONSISTENT),
    (lambda root: (root / publish.CLAIM_NAME).write_text("method-v2-other", encoding="utf-8"),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s.update(subject_identity="sha256:" + "0" * 64)),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s["evidence_refs"].pop()), publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s["instruments"][1].update(result_identity="sha256:" + "1" * 64)),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s.update(role_qualification="ADOPTED")), publish.PublishFailure.SCOPE_INCONSISTENT),
    # BL-158 AP-1: schema-3 fields are carried only inside the store's closed sets.
    (_rewrite_summary(lambda s: s.update(assessment_intent="CREATE")), publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s.update(role_suitability_class="WORKER")),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s["instruments"][0].update(judge="model-x")),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    # BL-158 AP-1 F158-13: the summary restates the snapshot's run conditions exactly.
    (_rewrite_summary(lambda s: s.update(runner_mode="CALIBRATION")), publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s.update(readiness_evidence=["forged.json"])),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s.update(frozen_confirmation=False)), publish.PublishFailure.SCOPE_INCONSISTENT),
    (lambda root: _rewrite_snapshot(lambda s: s.pop("run_conditions"))(root),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (lambda root: _rewrite_snapshot(lambda s: s["run_conditions"].update(runner_mode="DRY_RUN"))(root),
     publish.PublishFailure.SCOPE_INCONSISTENT),
    (_rewrite_summary(lambda s: s.update(schema="assessment-summary-v1")), publish.PublishFailure.SCOPE_INCONSISTENT),
])
def test_a_damaged_scope_records_nothing(tmp_path, store, damage, kind):
    root, _ = scope_of(tmp_path)
    damage(root)
    before = files(root)
    with pytest.raises(publish.PublishError) as raised:
        publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    assert raised.value.kind is kind
    assert runs(store) == 0
    assert files(root) == before


@pytest.mark.tier_b
def test_a_scope_that_never_terminated_is_incomplete(tmp_path, store):
    with pytest.raises(publish.PublishError) as raised:
        publish.publish_method_v2_run(evidence_scope=tmp_path / "absent", db_path=store)
    assert raised.value.kind is publish.PublishFailure.SCOPE_INCOMPLETE
    started = tmp_path / "started"
    started.mkdir()
    (started / publish.CLAIM_NAME).write_text("method-v2-0", encoding="utf-8")
    with pytest.raises(publish.PublishError, match=summary.SUMMARY_NAME):
        publish.publish_method_v2_run(evidence_scope=started, db_path=store)


def test_a_store_error_records_nothing_and_keeps_the_scope(tmp_path, store):
    root, result = scope_of(tmp_path)
    before = files(root)
    unmigrated = tmp_path / "unmigrated.db"
    with pytest.raises(publish.PublishError) as raised:
        publish.publish_method_v2_run(evidence_scope=root, db_path=unmigrated)
    assert raised.value.kind is publish.PublishFailure.STORE_REFUSED
    assert not unmigrated.exists()

    publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    _rewrite_summary(lambda s: s["instruments"][0]["metrics"].update(wall_seconds=999.0))(root)
    with pytest.raises(publish.PublishError, match="immutable") as raised:
        publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    assert raised.value.kind is publish.PublishFailure.STORE_REFUSED
    assert db.read_run(store, result["run_id"])["observations"][0]["metrics"] != {"wall_seconds": 999.0}
    assert files(root) != before and runs(store) == 1


@pytest.mark.tier_b
def test_the_cli_publishes_an_explicit_scope(tmp_path, store, capsys):
    root, result = scope_of(tmp_path)
    assert cli.main(["--db", str(store), "publish", "--scope", str(root)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["run_identity"]) == ("recorded", result["run_id"])
    # WO-2-G: a worker-class record states the workspace-path mismatch at publish time.
    assert result["role_suitability_class"] in db.FILE_SERVICE_ROLE_CLASSES
    assert out["integration_notes"] == [db.WORKSPACE_PATH_MISMATCH.to_dict()]
    assert cli.main(["--db", str(store), "publish", "--scope", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "already_recorded"
    assert cli.main(["--db", str(store), "publish", "--scope", str(tmp_path / "absent")]) == 1
    assert "scope_incomplete" in capsys.readouterr().err


@pytest.mark.parametrize("forge", [
    lambda s: s.update(role_qualification="QUALIFIED"),
    lambda s: s.update(termination={"reason": "COMPLETE", "stage": None}),
])
def test_a_calibration_scope_with_a_verdict_records_nothing(tmp_path, store, forge):
    root = tmp_path / "calibration"
    clock = Clock()
    runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=root,
                         assessment_intent="NEW", runner_mode="CALIBRATION", engine=Engine(clock), clock=clock)
    _rewrite_summary(forge)(root)
    with pytest.raises(publish.PublishError) as raised:
        publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    assert raised.value.kind is publish.PublishFailure.SCOPE_INCONSISTENT
    assert runs(store) == 0
