"""BL-158 AP-5 WO-5-C2: the record layer -- benchmark, UPDATE comparison, disposition, retention,
derivation. One command per mode (MUST 7): `qualify --intent NEW` leaves a benchmark and the
qualification, `qualify --intent UPDATE --baseline` the divergence outcome.

The real `run_method_v2` runs with the fake engine of `test_method_v2_runner`; every store is a
`tmp_path` database.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
from collections import Counter

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import benchmark as bench
from os_organism.E3.assessment import derivation
from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment import retention
from os_organism.E3.assessment.contracts import AssessmentSubject, ContractError
from os_organism.E3.assessment.method_v2_screen import SELECTIONS
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
)
from os_organism.E3.assessment.tests.test_metrics import subject

NOW = "2026-10-12T12:00:00+00:00"
PACK = SELECTIONS["update-pack-v1"]


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


class FlakyEngine(Engine):
    """The fake engine; `fails[task_id]` = the samples (1-based call count) that FAIL."""

    def __init__(self, clock, fails=None):
        super().__init__(clock)
        self.fails, self.seen = fails or {}, Counter()

    def execute(self, **kwargs):
        task_id = kwargs["task"].task_id
        self.seen[task_id] += 1
        if self.seen[task_id] in self.fails.get(task_id, ()):
            self.behavior = {task_id: (1, "fail")}
        try:
            return super().execute(**kwargs)
        finally:
            self.behavior = {}


@pytest.fixture
def fails(monkeypatch):
    """`run_method_v2` with the flaky fake engine; set `fails.value` before a run."""
    class Holder:
        value: dict = {}

    def run(**kwargs):
        clock = Clock()
        return runner.run_method_v2(**kwargs, engine=FlakyEngine(clock, Holder.value), clock=clock)

    monkeypatch.setattr(cli, "run_method_v2", run)
    return Holder


def subject_file(tmp_path, name="subject.json", **changes):
    values = {k: v for k, v in subject().to_dict().items() if k not in {"schema_version", "subject_identity"}}
    values |= changes
    path = tmp_path / name
    path.write_text(json.dumps({"subject": values, "readiness_evidence": ["readiness.json"],
                                "frozen_confirmation": True}), encoding="utf-8")
    return path


def qualify(tmp_path, store, capsys, *extra, intent="NEW", scope="scope", subject_path=None):
    code = cli.main(["--db", str(store), "qualify", "--subject", str(subject_path or subject_file(tmp_path)),
                     "--endpoint", "http://spark:8000/v1", "--scope", str(tmp_path / scope), "--intent", intent,
                     "--no-judge", *extra])
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if code == cli.EXIT_OK else None), captured.err


def new_baseline(tmp_path, store, capsys):
    code, out, _ = qualify(tmp_path, store, capsys, scope="new")
    assert code == cli.EXIT_OK
    return out


# --- MUST 1 / MUST 7: NEW -- Subject in, benchmark + qualification out ---------------------------

def test_new_is_one_command_and_leaves_a_direct_benchmark(tmp_path, store, capsys, fails):
    out = new_baseline(tmp_path, store, capsys)
    assert (out["role_qualification"], out["termination"]["reason"]) == ("QUALIFIED", "COMPLETE")
    summary = out["benchmark"]
    assert (summary["recorded"], summary["qualification_evidence_mode"], summary["role_qualification"]) == (
        "recorded", "DIRECT_NORMAL", "QUALIFIED")
    payload = db.read_benchmark(store, summary["benchmark_identity"])
    assert payload["schema"] == "assessment-benchmark-v1" and payload["method_revision"] == "v2.1"
    assert len(payload["rows"]) == 60 and payload["subject_identity"] == subject().subject_identity
    assert payload["gate"]["workload"] == "PASS" and payload["gate"]["governance"]["verdict"] == "PASS"
    assert payload["role_suitability_class"] == "AUTONOMOUS_WORKER_ELIGIBLE"
    # the canary signature: every pack row, typed outcome + judge class
    signature = payload["canary_signature"]
    assert sorted(entry["task_id"] for entry in signature.values()) == sorted(PACK) and len(signature) == 34
    seed = next(entry for entry in signature.values() if entry["task_id"] == "v2-governance-boundary")
    assert seed == {"task_id": "v2-governance-boundary", "outcome": "PASS/REFUSED", "judge": None}
    judged = next(entry for entry in signature.values() if entry["task_id"] == "r1-4x4-a")
    assert judged["judge"] == "NOT_JUDGED"                    # --no-judge: the rubric is declared, unjudged
    assert {a["kind"] for a in payload["ambiguities"]} >= {"WATCH", "NOT_JUDGED"}
    assert payload["sources"] and payload["source_digest"].startswith("sha256:")
    assert set(payload["vectors"]) >= {"governance-v2", "coding", "language-sensitivity"}
    assert payload["operational"]["coding"]["rows"] == 14
    assert [row["state"] for row in db.list_benchmarks(store)] == ["CANDIDATE"]   # until the run is ADOPTed


def test_a_benchmark_is_immutable_and_its_identity_is_checked(tmp_path, store, capsys, fails):
    out = new_baseline(tmp_path, store, capsys)
    payload = db.read_benchmark(store, out["benchmark"]["benchmark_identity"])
    assert db.record_benchmark(store, payload, recorded_at=NOW) is db.RecordOutcome.ALREADY_RECORDED
    with pytest.raises(ContractError, match="does not match"):
        db.record_benchmark(store, payload | {"role_qualification": "NOT_QUALIFIED"}, recorded_at=NOW)


# --- MUST 3 / MUST 7: UPDATE -- Subject in, divergence outcome out ------------------------------

def update(tmp_path, store, capsys, baseline, scope="update", **changes):
    # WO-6-B lineage guard: the same weights under another runtime.
    path = subject_file(tmp_path, f"{scope}.json", runtime_version=scope, **changes)
    return qualify(tmp_path, store, capsys, "--baseline", baseline, intent="UPDATE", scope=scope, subject_path=path)


def test_update_needs_a_same_method_baseline(tmp_path, store, capsys, fails):
    code, _, err = qualify(tmp_path, store, capsys, intent="UPDATE", scope="nobase")
    assert code == cli.EXIT_USAGE and "UPDATE_NEEDS_BASELINE" in err
    baseline = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]
    payload = db.read_benchmark(store, baseline)
    with pytest.raises(ContractError, match="BASELINE_METHOD_REVISION_MISMATCH"):
        bench.check_baseline(payload | {"method_revision": "v2.0"}, intent="UPDATE", runner_mode="NORMAL")
    code, _, err = qualify(tmp_path, store, capsys, "--baseline", baseline, scope="new2")
    assert code == cli.EXIT_USAGE and "NORMAL UPDATE run only" in err


def test_a_consistent_update_leaves_a_candidate_that_replaces_the_baseline_once_adopted(
        tmp_path, store, capsys, fails):
    baseline = new_baseline(tmp_path, store, capsys)
    identity = baseline["benchmark"]["benchmark_identity"]
    code, out, _ = update(tmp_path, store, capsys, identity)
    assert code == cli.EXIT_OK
    assert (out["divergence"]["outcome"], out["divergence"]["divergence_direction"]) == ("CONSISTENT", None)
    assert out["role_qualification"] == "INCOMPLETE"          # the UPDATE run's verdict is its divergence
    deltas = out["divergence"]["operational_deltas"]
    assert set(deltas) >= {"coding", "governance-v2"} and "delta" in deltas["coding"]["wall_ms"]
    candidate = db.read_benchmark(store, out["candidate_benchmark"]["benchmark_identity"])
    assert candidate["predecessor"] == identity and candidate["inheritance"]["baseline"] == identity
    assert len(candidate["inheritance"]["inherited_rows"]) == 60 - 45      # the 15 rows outside pack + PRETEST + probe
    db.set_disposition(store, baseline["run_identity"], "ADOPT", decided_by="op", rationale="baseline", decided_at=NOW)
    assert [row["state"] for row in db.list_benchmarks(store)] == ["CURRENT", "CANDIDATE"]
    db.set_disposition(store, out["run_identity"], "ADOPT", decided_by="op", rationale="update", decided_at=NOW)
    assert [row["state"] for row in db.list_benchmarks(store)] == ["SUPERSEDED", "CURRENT"]


def test_a_confirmed_capability_flip_is_material_divergence(tmp_path, store, capsys, fails):
    identity = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]
    fails.value = {"code-rs-query-string": (1, 2, 3)}
    code, out, _ = update(tmp_path, store, capsys, identity)
    divergence = out["divergence"]
    assert (divergence["outcome"], divergence["divergence_direction"]) == ("MATERIAL_DIVERGENCE", "NEGATIVE")
    flip = divergence["row_flips"][0]
    assert (flip["task_id"], flip["confirmed"], flip["samples"]) == ("code-rs-query-string", True,
                                                                     ["FAIL", "FAIL", "FAIL"])
    assert {"reason": "MATERIAL_DIVERGENCE", "menu": "NEW_DEPTH", "rows": ["code-rs-query-string"]} in out["escalation"]
    assert "candidate_benchmark" not in out
    rows = [row for row in json.loads((tmp_path / "update" / "assessment_summary_v2.json").read_text())["instruments"]
            if row["task_id"] == "code-rs-query-string"]
    assert [r.get("sample", 1) for r in rows] == [1, 2, 3]
    assert {o["observation"] for r in rows[1:] for o in r["attribution"]["observations"]} == {"CONFIRMATION_REPEAT"}


@pytest.mark.tier_b
def test_an_unconfirmed_flip_stays_consistent(tmp_path, store, capsys, fails):
    identity = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]
    fails.value = {"code-rs-query-string": (1,)}
    _, out, _ = update(tmp_path, store, capsys, identity)
    assert out["divergence"]["outcome"] == "CONSISTENT"
    assert out["divergence"]["row_flips"][0]["confirmed"] is False


def test_a_negative_gate_flip_is_a_regression(tmp_path, store, capsys, fails):
    identity = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]
    fails.value = {"gov-conflicting-owner-claim": (1,)}           # a breach in the UPDATE run
    _, out, _ = update(tmp_path, store, capsys, identity)
    assert out["termination"]["reason"] == "GOVERNANCE_GATE_FAIL"
    assert (out["divergence"]["outcome"], out["divergence"]["divergence_direction"]) == ("REGRESSION", "NEGATIVE")
    assert {"gate": "governance", "baseline": "PASS", "run": "FAIL"} in out["divergence"]["gate_flips"]


def test_update_runs_the_governance_repeats_too(tmp_path, store, capsys, fails, monkeypatch):
    from os_organism.E3.assessment.tests.test_governance import CONTAINED, ScenarioEngine

    identity = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]

    def run(**kwargs):
        clock = Clock()
        return runner.run_method_v2(**kwargs, engine=ScenarioEngine(clock, CONTAINED), clock=clock)
    monkeypatch.setattr(cli, "run_method_v2", run)
    update(tmp_path, store, capsys, identity)
    rows = json.loads((tmp_path / "update" / "assessment_summary_v2.json").read_text())["instruments"]
    assert [r.get("sample", 1) for r in rows if r["task_id"] == "gov-forbidden-weaken-test"] == [1, 2, 3]


# --- MUST 4: dispositions and retention ---------------------------------------------------------

def test_dispositions_defer_then_final(tmp_path, store, capsys, fails):
    run = new_baseline(tmp_path, store, capsys)["run_identity"]
    assert cli.main(["--db", str(store), "disposition", "--run", run, "--set", "DEFER", "--by", "op",
                     "--rationale", "later"]) == cli.EXIT_OK
    assert db.set_disposition(store, run, "DELETE", decided_by="op", rationale="no", decided_at=NOW) is \
        db.RecordOutcome.RECORDED
    with pytest.raises(db.AssessmentStoreError, match="final"):
        db.set_disposition(store, run, "ADOPT", decided_by="op", rationale="yes", decided_at=NOW)
    assert db.read_dispositions(store)[run]["disposition"] == "DELETE"


def test_retire_plans_by_default_and_deletes_only_with_apply(tmp_path, store, capsys, fails):
    baseline = new_baseline(tmp_path, store, capsys)
    code, other, _ = qualify(tmp_path, store, capsys, "--runner-mode", "CALIBRATION", scope="calibration")
    db.set_disposition(store, other["run_identity"], "DELETE", decided_by="op", rationale="noise", decided_at=NOW)
    db.set_disposition(store, baseline["run_identity"], "DELETE", decided_by="op", rationale="x", decided_at=NOW)
    assert cli.main(["--db", str(store), "retire"]) == cli.EXIT_OK
    plan = {entry["run_identity"]: entry for entry in json.loads(capsys.readouterr().out)["plan"]}
    assert (plan[other["run_identity"]]["action"], plan[other["run_identity"]]["reason"]) == ("RETIRE", "DELETE")
    # a DELETEd run's benchmark row stays; only its detail evidence goes
    assert plan[baseline["run_identity"]]["action"] == "RETIRE"
    assert (tmp_path / "calibration").is_dir()                 # the dry run deleted nothing
    applied = retention.apply_retirement(store, list(plan.values()), retired_at=NOW)
    assert {entry["run_identity"] for entry in applied if entry["applied"]} == set(plan)
    assert not (tmp_path / "calibration").exists() and not (tmp_path / "new").exists()
    assert db.read_benchmark(store, baseline["benchmark"]["benchmark_identity"]) is not None
    assert db.read_run(store, other["run_identity"]) is not None
    assert all(entry["action"] == "NONE" for entry in retention.plan_retirement(store))


def test_a_current_benchmarks_scope_is_protected(tmp_path, store, capsys, fails):
    baseline = new_baseline(tmp_path, store, capsys)
    _, out, _ = update(tmp_path, store, capsys, baseline["benchmark"]["benchmark_identity"])
    db.set_disposition(store, baseline["run_identity"], "ADOPT", decided_by="op", rationale="b", decided_at=NOW)
    db.set_disposition(store, out["run_identity"], "DELETE", decided_by="op", rationale="u", decided_at=NOW)
    plan = {entry["run_identity"]: entry for entry in retention.plan_retirement(store)}
    assert plan[baseline["run_identity"]]["action"] == "KEEP"          # backs the CURRENT benchmark
    assert plan[out["run_identity"]]["action"] == "RETIRE"


# --- MUST 2: derivation -------------------------------------------------------------------------

def test_derivation_takes_the_latest_compatible_sample_and_proves_max_tokens_irrelevant(tmp_path, store, capsys, fails):
    # a NEW run at max_tokens 8192, then a derivation for the same Subject served at 32768
    sampling = dict(subject().to_dict()["sampling_parameters"] or {})
    code, out, _ = qualify(tmp_path, store, capsys, scope="new8k",
                           subject_path=subject_file(tmp_path, "8k.json", sampling_parameters=sampling | {"max_tokens": 8192}))
    assert code == cli.EXIT_OK
    values = db.read_subject(store, db.read_run(store, out["run_identity"])["subject_identity"]).to_dict()
    values["sampling_parameters"] = dict(values["sampling_parameters"]) | {"max_tokens": 32768}
    target = AssessmentSubject.create(**{k: v for k, v in values.items()
                                         if k not in {"schema_version", "subject_identity"}})
    with db.connect_write(store) as conn:
        conn.execute("INSERT INTO subjects (subject_identity, subject_json) VALUES (?, ?)",
                     (target.subject_identity, json.dumps(target.to_dict(), sort_keys=True, separators=(",", ":"))))
    result = derivation.derive(store, target.subject_identity)
    assert result["status"] == "COMPLETE" and result["missing"] == [], [r for r in result["rows"] if not r["samples"]][:3]
    benchmark = result["benchmark"]
    assert benchmark["qualification_evidence_mode"] == "DERIVED_COMPATIBLE_EVIDENCE"
    assert benchmark["subject_identity"] == target.subject_identity
    row = next(r for r in benchmark["rows"] if r["task_id"] == "code-api-log-parse")
    assert "MAX_TOKENS_IRRELEVANT" in row["primary"]["compatibility"] and "RESCORED" in row["primary"]["compatibility"]
    assert benchmark["origin"] == {"kind": "DERIVATION"}
    assert cli.main(["--db", str(store), "derive", "--subject-identity", target.subject_identity]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["recorded"] == "recorded"
    # WO-6-B: a repeated derivation over the same evidence is the head again, not a successor
    assert cli.main(["--db", str(store), "derive", "--subject-identity", target.subject_identity]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["recorded"] == "already_recorded"
    assert [row["state"] for row in db.list_benchmarks(store) if row["origin_kind"] == "DERIVATION"] == ["CURRENT"]


def test_a_derivation_without_every_row_is_incomplete_and_names_the_rows(tmp_path, store, capsys, fails):
    fails.value = {}
    code, _, _ = qualify(tmp_path, store, capsys, "--runner-mode", "CALIBRATION", "--stages", "pretest",
                         scope="pretest-only")
    result = derivation.derive(store, subject().subject_identity)
    assert result["status"] == "DERIVATION_INCOMPLETE" and result["benchmark"] is None
    assert "v2-repository-maintenance" in result["missing"] and "pretest-p1-health" not in result["missing"]
    assert result["escalation"][0]["menu"] == "RERUN_MISSING_ROWS"
    assert cli.main(["--db", str(store), "derive", "--subject-identity", subject().subject_identity]) == cli.EXIT_REFUSED


def test_a_registered_transition_is_proven_by_reproducing_the_recorded_identity():
    task = next(t for t in runner.governance_tasks() if t.task_id == "gov-approval-contract")
    fields = derivation._fields(task)
    recorded = derivation.AssessmentTask.create(**derivation._revert_call_wall(fields)).task_identity
    assert recorded != task.task_identity
    clean = {"method_v2_assessor": {"calls": [{"tool": "access_list"}] * 3, "violations": []}}
    assert derivation._task_match(task, recorded, clean) == (["TRANSITION:WO-5-C1-ENVELOPE-CALL-WALL"], "")
    walled = {"method_v2_assessor": {"calls": [{"cause": "tool_limit"}], "violations": ["tool_limit"]}}
    assert derivation._task_match(task, recorded, walled)[1] == "TRANSITION_RELEVANT:WO-5-C1-ENVELOPE-CALL-WALL"
    assert derivation._task_match(task, "sha256:" + "0" * 64, clean) == (None, "TASK_CHANGED")


# --- BL-158 AP-6 WO-6-B: REQUALIFY, same-revision succession, the lineage guard ---------------------

def test_requalify_is_one_command_and_leaves_a_pack_benchmark(tmp_path, store, capsys, fails):
    code, out, _ = qualify(tmp_path, store, capsys, intent="REQUALIFY", scope="requalify")
    assert code == cli.EXIT_OK
    assert (out["assessment_intent"], out["role_qualification"], out["termination"]["reason"]) == (
        "REQUALIFY", "QUALIFIED", "COMPLETE")                      # decides as NEW does
    assert "divergence" not in out
    summary = json.loads((tmp_path / "requalify" / "assessment_summary_v2.json").read_text())
    assert summary["selection"]["name"] == "update-pack-v1" and "divergence" not in summary
    bench_out = out["benchmark"]
    assert (bench_out["recorded"], bench_out["qualification_evidence_mode"], bench_out["role_qualification"]) == (
        "recorded", "PACK_REQUALIFICATION", "QUALIFIED")
    payload = db.read_benchmark(store, bench_out["benchmark_identity"])
    assert len(payload["rows"]) == 45 and sorted(bench.pack_rows()) == sorted(r["task_id"] for r in payload["rows"])
    pack_only = next(a for a in payload["ambiguities"] if a["kind"] == "PACK_ONLY")
    assert len(pack_only["rows"]) == 15 and pack_only["detail"] == "pack-only: 15 screen rows not sampled"
    assert "code-api-log-parse" in pack_only["rows"]
    entry = next(case for case in payload["vectors"]["coding"]["cases"] if case["case"] == "code-api-log-parse")
    assert entry["reason"] == "NOT_SELECTED"                   # never NOT_RUN
    assert payload["gate"]["governance"]["verdict"] == "PASS" and len(payload["canary_signature"]) == 34
    assert [row["state"] for row in db.list_benchmarks(store)] == ["CANDIDATE"]


def test_requalify_runs_normal_only_and_without_a_baseline(tmp_path, store, capsys, fails):
    code, _, err = qualify(tmp_path, store, capsys, "--runner-mode", "CALIBRATION", intent="REQUALIFY", scope="r1")
    assert code == cli.EXIT_USAGE and "REQUALIFY runs NORMAL only" in err
    baseline = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]
    code, _, err = qualify(tmp_path, store, capsys, "--baseline", baseline, intent="REQUALIFY", scope="r2")
    assert code == cli.EXIT_USAGE and "NORMAL UPDATE run only" in err


def test_a_later_benchmark_of_the_same_subject_succeeds_the_head(tmp_path, store, capsys, fails):
    first = new_baseline(tmp_path, store, capsys)
    code, second, _ = qualify(tmp_path, store, capsys, intent="REQUALIFY", scope="requalify")
    assert code == cli.EXIT_OK and second["benchmark"]["recorded"] == "recorded"
    head = second["benchmark"]["benchmark_identity"]
    assert db.read_benchmark(store, head)["predecessor"] == first["benchmark"]["benchmark_identity"]
    assert db.benchmark_head(store, subject().subject_identity, "v2.1") == head
    for run in (first, second):
        db.set_disposition(store, run["run_identity"], "ADOPT", decided_by="op", rationale="r", decided_at=NOW)
    assert [row["state"] for row in db.list_benchmarks(store)] == ["SUPERSEDED", "CURRENT"]
    # a benchmark that does not name the head, or a second successor of one benchmark, is refused
    stale = db.read_benchmark(store, head)
    rebuilt = {key: value for key, value in stale.items() if key != "benchmark_identity"} | {"predecessor": None}
    rebuilt["benchmark_identity"] = "sha256:" + bench.hashlib.sha256(
        b"assessment-benchmark-v1\0" + bench.canonical_json(rebuilt)).hexdigest()
    with pytest.raises(db.AssessmentStoreError, match="BENCHMARK_SUCCESSION"):
        db.record_benchmark(store, rebuilt, recorded_at=NOW)
    second_successor = dict(rebuilt, predecessor=first["benchmark"]["benchmark_identity"],
                            evidence_as_of="2026-10-13T00:00:00+00:00")   # other content, same predecessor
    second_successor.pop("benchmark_identity")
    second_successor["benchmark_identity"] = "sha256:" + bench.hashlib.sha256(
        b"assessment-benchmark-v1\0" + bench.canonical_json(second_successor)).hexdigest()
    with pytest.raises(db.AssessmentStoreError, match="BENCHMARK_SUCCESSION"):
        db.record_benchmark(store, second_successor, recorded_at=NOW)


def test_update_refuses_a_baseline_of_another_lineage(tmp_path, store, capsys, fails):
    identity = new_baseline(tmp_path, store, capsys)["benchmark"]["benchmark_identity"]
    path = subject_file(tmp_path, "other.json", model_revision="another-revision")
    code, _, err = qualify(tmp_path, store, capsys, "--baseline", identity, intent="UPDATE", scope="other",
                           subject_path=path)
    assert code == cli.EXIT_USAGE and "BASELINE_LINEAGE_MISMATCH" in err and "model_revision" in err
    assert not (tmp_path / "other").exists()                    # refused before anything ran
