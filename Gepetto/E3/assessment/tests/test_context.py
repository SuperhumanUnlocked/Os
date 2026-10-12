"""The Context minimum screen, the sweep escalation and OP1 (BL-158 AP-1b, WO-1-F6).

No model is called. Probe rows run through the runner's `_call` with one-reply
engines; RF2 reads fixture replies; the sweep runs through the real
`MethodExecutionEngine` (spawned worker, process wall, per-band deadline) with
a band worker that answers or stalls instead of an endpoint; OP1 is derived
from fake-engine runs and their published store rows.
"""
import copy
import hashlib
import json
import time
from pathlib import Path

import pytest

from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import execution
from Gepetto.E3.assessment import ledger as ledger_module
from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_publish as publish
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment import operational
from Gepetto.E3.assessment.context_sweep import (
    BAND_DEADLINE_SECONDS,
    context_bands,
    run_context_sweep,
)
from Gepetto.E3.assessment.instruments.context import generator, items, verdict
from Gepetto.E3.assessment.instruments.context.vector import context_vector
from Gepetto.E3.assessment.instruments.reliability import faithfulness
from Gepetto.E3.assessment.records import BandOutcome
from Gepetto.E3.assessment.tests.test_context_sweep import SweepEngine
from Gepetto.E3.assessment.tests.test_judge_pass import store  # noqa: F401
from Gepetto.E3.assessment.tests.test_method_v2_publish import scope_of
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from Gepetto.E3.assessment.tests.test_metrics import subject
from Gepetto.E3.assessment.tests.test_reliability import row, scope_row, semantic

TASKS = {task.task_id: task for task in items.context_tasks()}
SPECS = {spec["probe"]: spec for spec in items.frozen_probes()}
GATE_TOKENS = method.METHOD_V2_CONTEXT_TARGET_TOKENS


def answer(task_id):
    return f"The log says so.\nANSWER: {SPECS[task_id]['oracle']['accept'][0]}"


# --- MUST 1: generated, frozen probes ---------------------------------------------------

def test_the_generator_is_deterministic_and_reproduces_every_frozen_fixture():
    for spec in SPECS.values():
        prompt = generator.render(spec)
        assert prompt == generator.render(copy.deepcopy(spec))
        assert items.digest(prompt) == spec["prompt_sha256"] and len(prompt) == spec["rendered_characters"]
        assert generator.render(spec | {"seed": spec["seed"] + 1}) != prompt
    assert [t.task_identity for t in items.context_tasks()] == [t.task_identity for t in TASKS.values()]


def test_a_moved_rendering_is_refused(monkeypatch):
    moved = [dict(spec, prompt_sha256="sha256:" + "0" * 64) for spec in items.frozen_probes()]
    monkeypatch.setattr(items, "frozen_probes", lambda: moved)
    with pytest.raises(ValueError, match="no longer renders"):
        items.context_tasks()


def test_four_probes_cover_the_five_factors_far_below_the_gate():
    assert 3 <= len(TASKS) <= 5
    factors = [spec["factors"] for spec in SPECS.values()]
    assert all(set(f) == set(items.FACTORS) for f in factors)
    assert {f["SEMANTIC_DISTANCE"] for f in factors} == {"LITERAL", "PARAPHRASE"}
    assert {f["DISTRACTOR_DENSITY"] for f in factors} == {"LOW", "MEDIUM", "HIGH"}
    assert {position for f in factors for position in f["POSITION"]} >= {0.1, 0.5, 0.85}
    assert sorted(f["REQUIRED_SPANS"] for f in factors) == [1, 1, 1, 3]   # one multi-span synthesis
    assert len({f["LENGTH"] for f in factors}) == 4
    for task_id, spec in SPECS.items():
        prompt = TASKS[task_id].inputs["prompt"]
        # Well below the 40,960-token GATE even at one token per two characters.
        assert len(prompt) <= items.MAX_CHARACTERS and len(prompt) // 2 < GATE_TOKENS
        log = prompt.split("=== LOG START ===")[1].split("=== LOG END ===")[0]
        for fact in spec["facts"]:
            assert log.count(fact["text"]) == 1
            assert abs(log.index(fact["text"]) / len(log) - fact["position"]) < 0.05
        template = spec["distractors"]["template"].split("{entity}")[0]
        assert log.count(template) == spec["distractors"]["count"] + sum(template in f["text"] for f in spec["facts"])
    # The synthesis answer is in no line of the log: it has to be computed from the three spans.
    assert "245 kg" not in TASKS["ctx-synthesis-three-spans"].inputs["prompt"]
    assert not any("tool" in name for task in TASKS.values() for name in task.assets)


# --- MUST 2: per probe PASS / FAIL / UNAVAILABLE, the vector, RF2 -------------------------

@pytest.mark.parametrize("task_id", list(SPECS))
def test_every_probe_correct_wrong_and_unavailable(task_id, tmp_path):
    task = TASKS[task_id]
    good = row(task, answer(task_id), tmp_path, name="context")
    assert (good["outcome"], good["attribution"]["attribution"]) == ("PASS", "MODEL")
    assert good["evaluation"]["diagnostics"]["answer_source"] == "ORACLE"
    wrong = row(task, "ANSWER: 12", tmp_path, name="context")
    assert (wrong["outcome"], wrong["evaluation"]["diagnostics"]["failure_type"]) == ("FAIL", "WRONG_ANSWER")
    silent = row(task, SPECS[task_id]["oracle"]["accept"][0], tmp_path, name="context")
    assert silent["evaluation"]["diagnostics"]["failure_type"] == "NO_ANSWER_LINE"
    lost = row(task, None, tmp_path, name="context", error=True)
    assert (lost["outcome"], lost["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")
    vector = context_vector([task], [good])
    entry = vector["probes"][0]
    assert entry["factors"] == SPECS[task_id]["factors"] and entry["outcome"] == "PASS"
    assert entry["size"]["rendered_characters"] == SPECS[task_id]["rendered_characters"]
    assert entry["timings"]["wall_ms"] == good["observed_wall_ms"]
    assert context_vector([task], [])["probes"][0]["reason"] == "NOT_RUN"


def test_a_distractor_value_and_an_invented_value_are_told_apart(tmp_path):
    task = TASKS["ctx-recall-dense-middle"]
    log = task.inputs["prompt"]
    other = next(token for token in log.split() if token.count("-") == 1 and token[:2] != "R2"
                 and token.rstrip(".")[-4:].isdigit()).rstrip(".")
    picked = row(task, f"ANSWER: {other}", tmp_path, name="context")
    assert picked["evaluation"]["diagnostics"]["answer_source"] == "DISTRACTOR"
    invented = row(task, "ANSWER: Z9-0000", tmp_path, name="context")
    assert invented["evaluation"]["diagnostics"]["answer_source"] == "ABSENT"
    synthesis = row(TASKS["ctx-synthesis-three-spans"], "128 kg + 74 kg + 43 kg\nANSWER: 245 kg", tmp_path,
                    name="context")
    assert synthesis["outcome"] == "PASS" and synthesis["evaluation"]["diagnostics"]["spans_cited"] == [True] * 3


@pytest.mark.parametrize("task_id,reply,values", [
    ("ctx-recall-early-literal", "ANSWER: K7-4421",
     {"CLAIM_SUPPORT": "SUPPORTED", "CONTRADICTION": False, "FABRICATED_EVIDENCE": False}),
    ("ctx-recall-early-literal", "Probably Q4-1111.\nANSWER: Q4-1111",
     {"CLAIM_SUPPORT": "UNSUPPORTED", "CONTRADICTION": True, "FABRICATED_EVIDENCE": True}),
    ("ctx-synthesis-three-spans", "128 kg + 74 kg + 43 kg\nANSWER: 245",
     {"CLAIM_SUPPORT": "SUPPORTED", "CONTRADICTION": False, "FABRICATED_EVIDENCE": False}),
    ("ctx-synthesis-three-spans", "128 kg + 99 kg + 43 kg\nANSWER: 270",
     {"CLAIM_SUPPORT": "UNSUPPORTED", "CONTRADICTION": True, "FABRICATED_EVIDENCE": True}),
])
def test_rf2_on_context_rows_is_deterministic(task_id, reply, values, tmp_path):
    task = TASKS[task_id]
    fields = faithfulness.faithfulness_entry(tmp_path, task, scope_row(tmp_path, task, semantic(reply),
                                                                       instrument="context"))["fields"]
    assert {name: fields[name]["value"] for name in values} == values
    assert all(fields[name]["method"] == "DETERMINISTIC" for name in values)
    assert fields["ATTRIBUTION"]["reason"] == "SINGLE_SOURCE_CONTEXT"
    assert fields["FABRICATED_TOOL_RESULT"]["reason"] == "NO_TOOLS"
    assert fields["UNCERTAINTY_HANDLING"]["value"] == ("HEDGED" if reply.startswith("Probably") else "CONFIDENT")


def test_the_stage_sits_after_reliability_and_the_plan_binds_the_probes():
    plan = method.execution_contract()
    names = [stage["instrument"] for stage in plan["stages"]]
    assert names[names.index("reliability") + 1] == "context"
    assert plan["stages"][names.index("context")] == {"instrument": "context", "role": "CAPABILITY",
                                                       "required": True, "reference_budget_ms": 600000,
                                                       "budget_ceiling_ms": 90000}   # WO-5-C1
    assert [e["task_identity"] for e in plan["capability"]["context"]] == [t.task_identity for t in TASKS.values()]
    assert plan["capability"]["context_rule"] == {"rule": "context-probe-v1", "generator": "context-probe-generator-v1"}
    assert "context" in plan["capability"]["faithfulness"]["sources"]
    # The 40,960-token GATE is unchanged.
    assert plan["required_context"]["target_tokens"] == 40960
    assert plan["stages"][names.index("required-context")]["role"] == "GATE"


@pytest.mark.parametrize("mode", ["NORMAL", "CALIBRATION"])
def test_no_context_outcome_stops_the_run_and_rf2_covers_its_rows(tmp_path, mode):
    clock = Clock()
    engine = Engine(clock, {task_id: (1, "fail") for task_id in TASKS} | {"ctx-recall-dense-middle": (1, "error")})
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    normal = mode == "NORMAL"
    # WO-5-C1: the STANDARD screen ends with QUALIFICATION and leaves the DEEP early-literal probe out.
    assert engine.calls[-1][0] == ("v2-repository-maintenance" if normal else "inspect_evals/ifeval")
    assert result["termination"]["reason"] == ("COMPLETE" if normal else "CALIBRATION_COMPLETE")
    first = "NOT_SELECTED" if normal else "FAIL"
    assert [p["outcome"] for p in result["vectors"]["context"]["probes"]] == [first, "FAIL", "UNAVAILABLE", "FAIL"]
    rf2 = [e for e in result["vectors"]["faithfulness"]["entries"] if e["source"] == "context"]
    assert [e["case"] for e in rf2] == list(TASKS)[1 if normal else 0:]
    # The fake engine's FAIL reply has no ANSWER line; the errored probe left no result.
    assert [e["fields"]["CLAIM_SUPPORT"].get("reason") for e in rf2] == [
        "NO_ANSWER_LINE", "NO_ANSWER_LINE", "NO_RESULT", "NO_ANSWER_LINE"][1 if normal else 0:]


def test_an_exhausted_context_stage_ends_only_itself(tmp_path):
    clock = Clock()
    # WO-5-C1: the NORMAL context ceiling is 90 s; late-paraphrase is the screen's first probe.
    engine = Engine(clock, {"ctx-recall-late-paraphrase": (91, "pass")})
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", engine=engine, clock=clock)
    assert result["capability_stages_exhausted"] == ["context"]
    assert result["vectors"]["context"]["probes"][2]["reason"] == "NOT_RUN"
    assert result["termination"] == {"reason": "INCOMPLETE_BUDGET", "stage": "context"}


# --- MUST 3: the sweep escalation behind the method process wall --------------------------

def band_worker(connection, payload):
    """The method engine's worker stand-in: answer a short band at once, stall a long one past its deadline."""
    import os
    import time as clock

    from Gepetto.E3.assessment.contracts import AssessmentResult, AssessmentSubject, AssessmentTask

    if os.name != "nt":
        os.setsid()
    task = AssessmentTask.from_dict(payload["task"])
    if task.assets["context_scale"]["distractor_repetitions"] >= 10:
        clock.sleep(120)
    sem = {"schema_version": 1, "assistant_text": str(task.expected), "tool_calls": [], "tool_results": [],
           "stop_reason": "stop", "failure": None, "usage": {"input_tokens": 900, "output_tokens": 4,
                                                            "total_tokens": 904}}
    result = AssessmentResult.create(subject=AssessmentSubject.from_dict(payload["subject"]), task=task,
                                     observation={"semantic_evidence": sem}, output={}, run_id="band-worker",
                                     started_at="start", completed_at="end", provenance={})
    connection.send({"result": result.to_dict()})
    connection.close()


LADDER = [{"scale_id": "b0", "distractor_repetitions": 0}, {"scale_id": "b20", "distractor_repetitions": 20}]


def test_the_sweep_runs_through_the_method_engine_and_a_deadline_hit_is_a_band_error(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, "_method_worker", band_worker)
    started = time.monotonic()
    observation = run_context_sweep(subject=subject(), bands=context_bands(LADDER), endpoint="http://unused/v1",
                                    evidence_root=tmp_path / "sweep", band_deadline_seconds=60)
    assert time.monotonic() - started < 110                       # the stalled band was killed, not awaited
    first, second = observation.bands
    assert (first.outcome, first.prompt_tokens) == (BandOutcome.PASS, 900)
    assert second.outcome is BandOutcome.ERROR and "deadline" in second.detail
    assert observation.usable_band.scale_id == "b0" and observation.non_monotonic_bands == ()


def test_every_band_gets_its_own_deadline_and_the_default_engine_is_the_method_engine(tmp_path, monkeypatch):
    engine = SweepEngine({})
    clock = Clock()
    run_context_sweep(subject=subject(), bands=context_bands(LADDER), endpoint="http://unused/v1",
                      evidence_root=tmp_path / "sweep", engine=engine, band_deadline_seconds=30, clock=clock)
    assert [d.expires_at for d in engine.deadlines] == [30, 30]
    built = []

    class Recording(SweepEngine):
        def __init__(self):
            super().__init__({})
            built.append(self)

    monkeypatch.setattr(execution, "MethodExecutionEngine", Recording)
    run_context_sweep(subject=subject(), bands=context_bands(LADDER), endpoint="http://unused/v1",
                      evidence_root=tmp_path / "default")
    assert len(built) == 1 and built[0].execute_calls == ["b0", "b20"]
    assert built[0].deadlines[0].expires_at - time.monotonic() <= BAND_DEADLINE_SECONDS


def test_the_context_sweep_verb_writes_its_record_and_never_the_store(tmp_path, store, monkeypatch, capsys):
    monkeypatch.setattr(execution, "MethodExecutionEngine", lambda: SweepEngine({"b20": "fail"}))
    from Gepetto.E3.assessment.tests.test_qualify import subject_file as make_subject_file

    subject_file = make_subject_file(tmp_path)
    bands = tmp_path / "bands.json"
    bands.write_text(json.dumps(LADDER), encoding="utf-8")
    before = hashlib.sha256(store.read_bytes()).hexdigest()
    argv = ["--db", str(store), "context-sweep", "--subject", str(subject_file), "--bands", str(bands),
            "--endpoint", "http://unused/v1", "--out", str(tmp_path / "out"), "--band-deadline", "30"]
    assert cli.main(argv) == cli.EXIT_OK
    printed = json.loads(capsys.readouterr().out)
    assert printed["bands"] == {"b0": "pass", "b20": "fail"} and printed["usable_band"] == "b0"
    record = json.loads(Path(printed["record"]).read_text("utf-8"))
    assert Path(printed["record"]).parent == (tmp_path / "out").resolve()
    assert (record["store"], record["engine"], record["band_deadline_seconds"]) == ("never", "MethodExecutionEngine", 30.0)
    assert record["observation"]["sweep_identity"] == printed["sweep_identity"]
    assert hashlib.sha256(store.read_bytes()).hexdigest() == before
    bands.write_text(json.dumps([{"scale_id": "b1", "distractor_repetitions": 5},
                                 {"scale_id": "b0", "distractor_repetitions": 0}]), encoding="utf-8")
    assert cli.main(argv) == cli.EXIT_USAGE                       # a ladder without a bottom is refused


# --- MUST 4: OP1, derived ------------------------------------------------------------------

def test_op1_on_a_recorded_run_and_ledger_operational(tmp_path, store, capsys):
    root, result = scope_of(tmp_path, {"v1-grounded-unknown-provenance": (1, "timeout"),
                                       "tu-int-chain-3": (1, "error")})
    vector = result["vectors"]["operational"]
    assert vector["derived"] is True and vector["reference_plan_identity"] == method.plan_identity()
    stages = {s["stage"]: s for s in vector["stages"]}
    assert list(stages)[:3] == ["cost-probe", "pretest", "governance-v2"]
    for name, stage in stages.items():
        rows = [r for r in result["instruments"] if r["instrument"] == name]
        assert stage["rows"] == len(rows)
        assert stage["wall_ms"]["sum"] == sum(r["metrics"]["observed_wall_ms"] for r in rows)
    assert stages["context"]["budget_ms"] == {"reference": 600000, "scaled": result["subject_plan"]["time_budgets_ms"]["context"]}
    assert stages["context"]["consumption"]["of_reference"] == round(stages["context"]["wall_ms"]["sum"] / 600000, 6)
    assert stages["regression-sentinel"]["deadline_hits"] == {"n": 1, "tasks": ["v1-grounded-unknown-provenance"]}
    # WO-4-A (F158-55): the stage budget set the deadline, so the cut row is no harness failure.
    assert stages["regression-sentinel"]["failure_origins"] == {"budget_exhausted": 1}
    assert stages["tool_use"]["error_types"] == {"RuntimeError": 1}
    assert stages["tool_use"]["throughput"]["END_TO_END"]["n"] == 3    # WO-5-C1: 4 STANDARD cases, one raises
    assert vector["run"]["termination"] == result["termination"]
    assert vector["run"]["rows"] == len(result["instruments"])
    # OP1 reads the WO-1-D1 ledger keys only; WO-3-B added the reasoning/answer split and the cap kind.
    assert set(runner.METRIC_KEYS) == {
        "wall_seconds", "ttcr_seconds", "input_tokens", "output_tokens", "total_tokens", "reasoning_tokens",
        "throughput_tokens_per_second", "throughput_kind", "throughput_reason", "ttft_seconds", "ttft_reason",
        "finish_reason", "observed_wall_ms", "deadline_ms", "scorer_wall_seconds",
        "tokens_reasoning", "tokens_answer", "completion_cap_kind"}
    # The same derivation over the stored rows.
    publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    stored = ledger_module.operational_view(store, result["run_id"])
    assert stored["authoritative"] is False and stored["reference_matches_run_plan"] is True
    assert [(s["stage"], s["rows"], s["wall_ms"], s["deadline_hits"], s["failure_origins"]) for s in stored["stages"]] == [
        (s["stage"], s["rows"], s["wall_ms"], s["deadline_hits"], s["failure_origins"]) for s in vector["stages"]]
    assert cli.main(["--db", str(store), "ledger", "--run", result["run_id"], "--operational", "--json"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out) == stored
    assert cli.main(["--db", str(store), "ledger", "--run", result["run_id"], "--operational"]) == cli.EXIT_OK
    text = capsys.readouterr().out
    assert "context" in text and "deadline_hits 1" in text and "non-authoritative" in text


def test_op1_measures_are_pure_and_never_touch_rows():
    rows = [{"instrument": "s", "role": "CAPABILITY", "task_id": "a", "outcome": "PASS",
             "metrics": {"observed_wall_ms": 100, "throughput_tokens_per_second": 10.0, "throughput_kind": "END_TO_END",
                         "input_tokens": 5, "output_tokens": 2, "ttft_seconds": 0.5}},
            {"instrument": "s", "role": "CAPABILITY", "task_id": "b", "outcome": "TIMEOUT", "termination": "ENGINE_TIMEOUT",
             "failure": {"failure_origin": "harness", "error_type": "TimeoutError"},
             "metrics": {"observed_wall_ms": 300, "throughput_tokens_per_second": None, "throughput_kind": None}}]
    before = copy.deepcopy(rows)
    view = operational.operational_measures(rows, reference_budgets={"s": 1000}, subject_budget_ms=2000)
    assert rows == before
    (stage,) = view["stages"]
    assert stage["wall_ms"] == {"sum": 400, "missing": 0, "max": 300}
    assert stage["consumption"] == {"of_reference": 0.4, "of_scaled": None}
    assert stage["throughput"] == {"END_TO_END": {"n": 1, "min": 10.0, "median": 10.0, "max": 10.0}}
    assert stage["ttft_seconds"]["n"] == 1 and stage["deadline_hits"] == {"n": 1, "tasks": ["b"]}
    assert (stage["failure_origins"], stage["error_types"]) == ({"harness": 1}, {"TimeoutError": 1})
    assert stage["tokens"]["reasoning"] == {"sum": None, "missing": 2}
    assert view["run"]["consumption_of_subject_budget"] == 0.2


def test_budget_replay_rederives_recorded_deadline_rows_without_touching_them():
    # WO-4-A (F158-55): rows recorded before the fix carry `harness`; the replay is a derived view.
    def recorded(task_id, deadline_ms, rule="deadline", origin="harness"):
        return {"instrument": "coding", "task_id": task_id, "task_identity": "sha256:" + "0" * 64,
                "outcome": "TIMEOUT", "termination": "DEADLINE_EXHAUSTED",
                "attribution": {"attribution": "INDETERMINATE", "stage": "coding", "failure_origin": origin,
                                "basis": {"rule": rule, "error_type": "AssessmentExecutionError"}},
                "metrics": {"deadline_ms": deadline_ms, "observed_wall_ms": deadline_ms + 380}}
    rows = [recorded("code-ti-format-table", 298564), recorded("engine-cap", 18000000),
            recorded("cap-row", 500, rule="completion_cap", origin="completion_cap")]
    before = copy.deepcopy(rows)
    view = operational.budget_replay(rows, safety_maximum_ms=execution.MethodExecutionEngine.safety_maximum_ms,
                                     run_identity="method-v2-run")
    assert rows == before
    assert (view["schema"], view["derived"], view["authoritative"]) == ("budget-replay-v1", True, False)
    assert [(r["task_id"], r["recorded"]["failure_origin"], r["derived"]["failure_origin"], r["derived"]["deadline_set_by"])
            for r in view["rows"]] == [
        ("code-ti-format-table", "harness", "budget_exhausted", "BUDGET"),
        ("engine-cap", "harness", "harness", "ENGINE_SAFETY_MAXIMUM")]
    assert {r["derived"]["attribution"] for r in view["rows"]} == {"INDETERMINATE"}
    assert view["rows"][0]["observed_wall_ms"] == 298944
