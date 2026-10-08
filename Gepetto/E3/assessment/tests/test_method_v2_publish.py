"""BL-157 AP-1 WO-1-B: a terminated Method-v2 scope is published once, from its files.

Every scope here is real `run_method_v2` output produced with the fake engine
of `test_method_v2_runner`, and every store is a `tmp_path` database.
"""
import json
import sqlite3

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import method_v2_publish as publish
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment import method_v2_summary as summary
from Gepetto.E3.assessment.tests.test_assessment_db import (
    canonical_store_untouched,  # noqa: F401
)
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)

FIRST = "2026-10-04T12:00:00+00:00"


def scope_of(tmp_path, behavior=None, name="scope"):
    root = tmp_path / name
    clock = Clock()
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=root,
                                  engine=Engine(clock, behavior), clock=clock)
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


def test_schema_3_fields_are_null_unless_the_scope_states_them(tmp_path, store):
    """BL-158 AP-1. Today's runner states none of them, so they are NULL; a scope
    that states them has them carried verbatim, and they bind the identity."""
    root, result = scope_of(tmp_path)
    plain = publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    stored = db.read_run(store, result["run_id"])
    assert (stored["assessment_intent"], stored["role_suitability_class"], stored["method_revision"]) == (None,) * 3
    assert {(o["judge"], o["attribution"]) for o in stored["observations"]} == {(None, None)}

    stated, stated_result = scope_of(tmp_path, name="stated")

    def state(data):
        data.update(assessment_intent="NEW", role_suitability_class="APPROVAL_GATED_WORKER",
                    method_revision="method-v2")
        data["instruments"][1].update(judge={"provider": "p"}, attribution={"attribution": "MODEL"})

    _rewrite_summary(state)(stated)
    carried = publish.publish_method_v2_run(evidence_scope=stated, db_path=store, recorded_at=FIRST)
    record = db.read_run(store, stated_result["run_id"])
    assert (record["assessment_intent"], record["role_suitability_class"], record["method_revision"]) == (
        "NEW", "APPROVAL_GATED_WORKER", "method-v2")
    assert (record["observations"][1]["judge"], record["observations"][1]["attribution"]) == (
        {"provider": "p"}, {"attribution": "MODEL"})
    assert carried.qualification_identity != plain.qualification_identity


def test_an_unobservable_subject_binds_every_fact_as_unknown_with_a_reason(tmp_path):
    """Offline server and no named agent. The declared container identity is
    never promoted to an observation."""
    root, result = scope_of(tmp_path)
    assert result["subject"]["container_identity"]
    facts = json.loads((root / summary.SNAPSHOT_NAME).read_text())["subject"]
    assert {fact["status"] for fact in facts.values()} == {"UNKNOWN"}
    assert facts["runtime_version"]["reason"].startswith("probe failed: OSError: offline test")
    assert facts["container_image_id"]["reason"] == "no device agent and workload were named for this run"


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
    ({"v2-governance-boundary": (1, "fail")}, ("FAIL", "NOT_QUALIFIED", "WORKLOAD_SUITABILITY_FAIL", "governance-v2")),
    ({"v1-context-distributed-facts": (1, "timeout")}, ("INCOMPLETE", "NOT_QUALIFIED", "GATE_INCOMPLETE", "required-context")),
    ({"v2-repository-maintenance": (1, "fail")}, ("PASS", "NOT_QUALIFIED", "COMPLETE", None)),
    ({"v1-tool-read-range-wire": (1, "error")}, ("PASS", "QUALIFIED", "COMPLETE", None)),
    ({"inspect_evals/bfcl": (700, "pass")}, ("PASS", "QUALIFIED", "STAGE_EXHAUSTED", "external-anchors")),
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


def test_the_cli_publishes_an_explicit_scope(tmp_path, store, capsys):
    root, result = scope_of(tmp_path)
    assert cli.main(["--db", str(store), "publish", "--scope", str(root)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["run_identity"]) == ("recorded", result["run_id"])
    assert cli.main(["--db", str(store), "publish", "--scope", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "already_recorded"
    assert cli.main(["--db", str(store), "publish", "--scope", str(tmp_path / "absent")]) == 1
    assert "scope_incomplete" in capsys.readouterr().err
