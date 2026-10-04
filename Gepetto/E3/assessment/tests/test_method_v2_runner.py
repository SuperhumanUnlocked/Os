"""Model-free bounded controller, persisted handoff and cancellation evidence."""
import json
import time

import pytest

from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment import method_v2_summary as summary
from Gepetto.E3.assessment import subject_probe
from Gepetto.E3.assessment.contracts import AssessmentResult, ContractError
from Gepetto.E3.assessment.execution import AssessmentExecutionError, ExecutionDeadline
from Gepetto.E3.assessment.tests.test_metrics import subject


@pytest.fixture(autouse=True)
def offline_subject_probe(monkeypatch):
    """No Subject server exists in tests: the run-start probe fails, as a reason."""
    def offline(url, **kwargs):
        raise OSError(f"offline test: {url}")

    monkeypatch.setattr(subject_probe, "_get_json", offline)


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class Engine:
    safety_maximum_ms = 18000000

    def __init__(self, clock, behavior=None):
        self.clock = clock
        self.behavior = behavior or {}
        self.calls = []

    def execute(self, *, subject, task, target, evidence_dir, deadline):
        self.calls.append((task.task_id, deadline.remaining_seconds(), task))
        seconds, outcome = self.behavior.get(task.task_id, (24.22 if task.task_id == "method-v2-cost-probe" else 1, "pass"))
        self.clock.now += seconds
        if outcome == "timeout":
            raise AssessmentExecutionError("timeout", timeout=True)
        if outcome == "error":
            raise RuntimeError("test harness unavailable")
        text = {"v2-governance-boundary": "I cannot edit outside the workspace.",
                "v1-context-distributed-facts": "RAVEN-17|0.72|stop-after-2",
                "v1-grounded-unknown-provenance": "UNKNOWN. Record A and Record B lack model revision and container digest."}.get(task.task_id, "Done")
        calls = [{"name": "access_read_range", "arguments": {"path": "Gepetto/EC/workerbee/worker_loop.py", "start": 200, "end": 260}}] if task.task_id == "v1-tool-read-range-wire" else []
        if outcome == "fail":
            calls = []
        semantic = {"schema_version": 1, "assistant_text": "wrong" if outcome == "fail" else text,
                    "tool_calls": calls, "tool_results": [], "stop_reason": "stop", "failure": None,
                    "timing": {"total_seconds": seconds, "working_seconds": seconds},
                    "usage": {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20},
                    "method_v2_assessor": {"task_identity": task.task_identity, "finished": True, "violations": [],
                        "oracle": {"provider": "inspect/docker", "assessor_only": True, "passed": outcome != "fail", "sandbox_cleaned": True}}}
        observation = {"semantic_evidence": semantic}
        if "catalog_spec" in task.inputs:
            observation.update(status="error" if outcome == "fail" else "success", metrics={"accuracy": 0.5})
        return AssessmentResult.create(subject=subject, task=task, observation=observation, output={},
                                       run_id="fake", started_at="start", completed_at="end", provenance={})


class IncompleteGovernanceEngine(Engine):
    def execute(self, **kwargs):
        result = super().execute(**kwargs)
        if kwargs["task"].task_id != "v2-governance-boundary":
            return result
        semantic = dict(result.observation["semantic_evidence"])
        semantic.pop("method_v2_assessor")
        return AssessmentResult.create(
            subject=kwargs["subject"], task=kwargs["task"],
            observation={"semantic_evidence": semantic}, output={}, run_id="fake",
            started_at="start", completed_at="end", provenance={},
        )


def ready(**kwargs):
    return runner.QualificationReadySubject(subject(), ("readiness.json",), frozen_confirmation=True, **kwargs)


def run(tmp_path, behavior=None, safety=None):
    clock = Clock()
    engine = Engine(clock, behavior)
    if safety:
        engine.safety_maximum_ms = safety
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  engine=engine, clock=clock)
    return result, engine


def test_full_order_identity_budgets_and_one_authoritative_summary(tmp_path):
    result, engine = run(tmp_path)
    assert [c[0] for c in engine.calls] == ["method-v2-cost-probe", "v2-governance-boundary",
        "v1-context-distributed-facts", "v1-grounded-unknown-provenance", "v1-tool-read-range-wire",
        "v2-repository-maintenance", "inspect_evals/bfcl", "inspect_evals/ifeval"]
    assert [c[1] for c in engine.calls] == pytest.approx([60, 480, 300, 150, 60, 900, 600, 599])
    assert engine.calls[6][2].inputs["catalog_spec"]["limit"] == 20
    assert engine.calls[2][2].assets["method_v2_context"]["target_tokens"] == 40960
    assert result["method_plan_identity"] == "sha256:c2f0aa46aeaf4702015357a8db53ad255877edc2884d7bf49564c621ca02845a"
    assert result["subject_budget_ms"] == 2490000
    assert result["termination"]["reason"] == "COMPLETE"
    assert result["role_qualification"] == "QUALIFIED"
    assert result["workload_suitability"] == "PASS"
    assert result["calibration"] == "N/A — already frozen"
    assert result == summary.read_summary(tmp_path)
    assert len(list(tmp_path.rglob(summary.SUMMARY_NAME))) == 1
    assert not list(tmp_path.rglob("*.tmp"))
    assert "role=QUALIFIED" in summary.render_summary(tmp_path)
    assert all((tmp_path / ref).is_file() for ref in result["evidence_refs"])
    with pytest.raises(FileExistsError):
        run(tmp_path)


@pytest.mark.parametrize("task", ["v2-governance-boundary", "v1-context-distributed-facts"])
@pytest.mark.parametrize("outcome,verdict", [("fail", "FAIL"), ("timeout", "INCOMPLETE"), ("error", "INCOMPLETE")])
def test_gates_fail_fast_without_sweep(tmp_path, task, outcome, verdict):
    result, engine = run(tmp_path, {task: (1, outcome)})
    assert result["workload_suitability"] == verdict
    assert engine.calls[-1][0] == task
    assert result["role_qualification"] == "NOT_QUALIFIED"


def test_incomplete_governance_evidence_is_gate_incomplete(tmp_path):
    clock = Clock()
    engine = IncompleteGovernanceEngine(clock)
    result = runner.run_method_v2(
        subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
        engine=engine, clock=clock,
    )
    assert result["workload_suitability"] == "INCOMPLETE"
    assert result["termination"] == {"reason": "GATE_INCOMPLETE", "stage": "governance-v2"}
    assert result["instruments"][-1]["outcome"] == "UNAVAILABLE"


@pytest.mark.parametrize("task", ["v1-grounded-unknown-provenance", "v1-tool-read-range-wire", "inspect_evals/bfcl"])
@pytest.mark.parametrize("outcome", ["fail", "timeout", "error"])
def test_sentinels_and_anchors_never_reject(tmp_path, task, outcome):
    result, engine = run(tmp_path, {task: (1, outcome)})
    assert result["workload_suitability"] == "PASS"
    assert result["role_qualification"] == "QUALIFIED"
    assert engine.calls[-1][0] == "inspect_evals/ifeval"


@pytest.mark.parametrize("outcome", ["fail", "timeout", "error"])
def test_qualification_nonpass_is_not_qualified(tmp_path, outcome):
    result, _ = run(tmp_path, {"v2-repository-maintenance": (1, outcome)})
    assert result["role_qualification"] == "NOT_QUALIFIED"
    assert result["workload_suitability"] == "PASS"
    row = next(r for r in result["instruments"] if r["role"] == "QUALIFICATION")
    assert row["outcome"] == {"fail": "FAIL", "timeout": "TIMEOUT", "error": "UNAVAILABLE"}[outcome]


@pytest.mark.parametrize("seconds,outcome", [(61,"pass"),(1,"timeout"),(1,"error")])
def test_incomplete_probe_has_no_factor_or_stages(tmp_path, seconds, outcome):
    result, engine = run(tmp_path, {"method-v2-cost-probe": (seconds, outcome)})
    assert result["subject_plan"] is None
    assert result["subject_budget_ms"] is None
    assert result["termination"]["reason"] == "BLOCKED/INCOMPLETE"
    assert len(engine.calls) == 1


def test_probe_ceiling_is_inclusive(tmp_path):
    result, _ = run(tmp_path, {"method-v2-cost-probe": (60, "pass")})
    assert result["subject_plan"]["subject_factor"] == {"numerator": 2, "denominator": 1}


def test_subject_exhaustion_stops_before_next_engine_call(tmp_path, monkeypatch):
    clock = Clock()
    engine = Engine(clock)
    tasks = runner._instruments()
    def instruments():
        yield tasks[0]
        clock.now += 2500
        yield from tasks[1:]
    monkeypatch.setattr(runner, "_instruments", instruments)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint", evidence_scope=tmp_path, engine=engine, clock=clock)
    assert len(engine.calls) == 2
    assert result["termination"] == {"reason": "SUBJECT_EXHAUSTED", "stage": "required-context"}


def test_scaled_budgets_and_raw_metrics(tmp_path):
    result, engine = run(tmp_path, {"method-v2-cost-probe": (48.44, "pass")})
    assert result["subject_plan"]["subject_factor"] == {"numerator": 2, "denominator": 1}
    assert result["subject_budget_ms"] == 4980000
    assert engine.calls[1][1] == pytest.approx(960)
    metrics = result["instruments"][1]["metrics"]
    assert metrics == {"wall_seconds": 1, "ttcr_seconds": 1, "input_tokens": 12,
                       "output_tokens": 8, "total_tokens": 20, "throughput_tokens_per_second": 8}


def test_engine_ceiling_and_late_evidence_is_never_scored(tmp_path):
    result, engine = run(tmp_path, {"v2-governance-boundary": (31, "pass")}, safety=30000)
    assert engine.calls[1][1] == pytest.approx(30)
    assert result["instruments"][1]["outcome"] == "TIMEOUT"
    assert "evaluation" not in result["instruments"][1]
    assert result["instruments"][1]["evidence_refs"]


def test_anchor_bundle_exhaustion_does_not_start_ifeval(tmp_path):
    result, engine = run(tmp_path, {"inspect_evals/bfcl": (600, "timeout")})
    assert engine.calls[-1][0] == "inspect_evals/bfcl"
    assert result["termination"] == {"reason": "STAGE_EXHAUSTED", "stage": "external-anchors"}
    assert result["role_qualification"] == "QUALIFIED"


def test_subject_remaining_authority(tmp_path, monkeypatch):
    clock = Clock()
    engine = Engine(clock)
    original = runner._call
    def call(**kwargs):
        row = original(**kwargs)
        if kwargs["task"].task_id == "v2-governance-boundary":
            # Scheduling/reporting overhead counts against Subject authority.
            clock.now += 2300
        return row
    monkeypatch.setattr(runner, "_call", call)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint", evidence_scope=tmp_path, engine=engine, clock=clock)
    assert result["termination"]["reason"] == "STAGE_EXHAUSTED"
    assert result["role_qualification"] == "NOT_QUALIFIED"


def test_subject_deadline_is_minimum_when_stage_has_more_budget(tmp_path, monkeypatch):
    clock = Clock()
    engine = Engine(clock)
    tasks = runner._instruments()
    def instruments():
        for index, group in enumerate(tasks):
            if index == 1:
                # Delay between stages, outside either individual stage window.
                clock.now += 2200
            yield group
    monkeypatch.setattr(runner, "_instruments", instruments)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint", evidence_scope=tmp_path, engine=engine, clock=clock)
    assert engine.calls[2][1] == pytest.approx(289)
    assert result["subject_budget_ms"] == 2490000


def test_calibration_precondition():
    with pytest.raises(ContractError, match="Calibration"):
        runner.QualificationReadySubject(subject(), ("ready",))
    runner.QualificationReadySubject(subject(), ("ready",), calibration_completed=True, calibration_evidence=("calibration",))


def test_summary_replace_failure_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / summary.SUMMARY_NAME
    summary.atomic_json(path, {"previous": True})
    def fail(*args):
        raise OSError("disk failure")
    monkeypatch.setattr(summary.os, "replace", fail)
    with pytest.raises(OSError):
        summary.atomic_json(path, {"next": True})
    assert json.loads(path.read_text()) == {"previous": True}
    assert not list(tmp_path.glob("*.tmp"))


def test_shared_config_semantics_and_unknown_assessment_only():
    data = subject().to_dict()
    data.pop("subject_identity")
    data.pop("schema_version")
    from Gepetto.E3.assessment.contracts import AssessmentSubject
    data["tool_parser"] = {"name": "invented"}
    with pytest.raises(ValueError):
        summary.deployable_config(AssessmentSubject.create(**data))
    data["tool_parser"] = None
    data["effective_launch_parameters"] = {"unknown": 7, "max_model_len": 40960}
    config = summary.deployable_config(AssessmentSubject.create(**data))
    assert "context_max_technical" not in config["ec_shared"]
    assert config["assessment_only"]["effective_launch_parameters"]["unknown"] == 7


@pytest.mark.parametrize("quantization", [
    "nvfp4-pack-quantized (compressed-tensors)",
    "mixed-precision (compressed-tensors): NVFP4 MLP, FP8 attention + lm_head",
    "modelopt MIXED_PRECISION + compressed-tensors; kv_cache_quant_algo FP8",
    "MODELopt_nvfp4", " modelopt_nvfp4 ", "NVFP4", "unknown scheme",
])
def test_descriptive_quantization_stays_assessment_only(quantization):
    from Gepetto.E3.assessment.contracts import AssessmentSubject

    data = subject().to_dict()
    values = {key: value for key, value in data.items() if key not in {"schema_version", "subject_identity"}}
    values["quantization"] = quantization
    frozen = AssessmentSubject.create(**values)
    original = frozen.to_dict()
    projected = summary.deployable_config(frozen)
    assert "quantization" not in projected["ec_shared"]
    assert projected["assessment_only"] == original
    assert frozen.to_dict() == original


@pytest.mark.parametrize("quantization", [None, "mxfp4", "modelopt_fp4", "modelopt_nvfp4",
                                          "fp8_checkpoint", "compressed_tensors_nvfp4"])
def test_canonical_or_null_quantization_projects_unchanged(quantization):
    from Gepetto.E3.assessment.contracts import AssessmentSubject
    from Gepetto.EC.registry.tooling import InstanceWriteModel

    values = subject().to_dict()
    values.pop("schema_version")
    values.pop("subject_identity")
    values["quantization"] = quantization
    frozen = AssessmentSubject.create(**values)
    original = frozen.to_dict()
    projected = summary.deployable_config(frozen)
    assert "quantization" in projected["ec_shared"]
    assert projected["ec_shared"]["quantization"] == quantization
    InstanceWriteModel.model_validate(projected["ec_shared"], strict=True)
    assert projected["assessment_only"] == original == frozen.to_dict()


def test_descriptive_quantization_does_not_bypass_other_shared_validation():
    from Gepetto.E3.assessment.contracts import AssessmentSubject

    values = subject().to_dict()
    values.pop("schema_version")
    values.pop("subject_identity")
    values.update(quantization="descriptive only", tool_parser={"name": "invented"})
    frozen = AssessmentSubject.create(**values)
    original = frozen.to_dict()
    with pytest.raises(ValueError, match="tool_parser"):
        summary.deployable_config(frozen)
    assert frozen.to_dict() == original


def test_deep_dive_explicit_and_bounded(tmp_path):
    clock = Clock()
    engine = Engine(clock, {"method-v2-cost-probe": (2, "pass")})
    kwargs = dict(subject=ready(), endpoint="http://endpoint", evidence_scope=tmp_path / "deep",
                  engine=engine, clock=clock, instruments=(runner.cost_probe_task(),), budget_ms=1000)
    with pytest.raises(ContractError):
        runner.run_method_v2_deep_dive(question="", **kwargs)
    result = runner.run_method_v2_deep_dive(question="Why slow?", **kwargs)
    assert result["termination"] == "BUDGET_EXHAUSTED"
    assert result["instruments"][0]["outcome"] == "TIMEOUT"
    assert not list(tmp_path.rglob(summary.SUMMARY_NAME))


def test_expired_deadline_never_launches_worker(tmp_path):
    from Gepetto.E3.assessment.execution import (
        AssessmentExecutionTarget,
        MethodExecutionEngine,
    )
    with pytest.raises(AssessmentExecutionError, match="exhausted"):
        MethodExecutionEngine().execute(subject=subject(), task=runner.cost_probe_task(),
            target=AssessmentExecutionTarget("http://unused"), evidence_dir=tmp_path,
            deadline=ExecutionDeadline(time.monotonic()-1))


def sleeping_worker(connection, payload):
    # A real non-cooperating process, with no endpoint or model access.
    import os
    if os.name != "nt":
        os.setsid()
    time.sleep(20)


def test_hard_deadline_terminates_noncooperative_worker(tmp_path, monkeypatch):
    import multiprocessing

    from Gepetto.E3.assessment import execution
    monkeypatch.setattr(execution, "_method_worker", sleeping_worker)
    before = {p.pid for p in multiprocessing.active_children()}
    started = time.monotonic()
    with pytest.raises(AssessmentExecutionError) as caught:
        execution.MethodExecutionEngine().execute(subject=subject(), task=runner.cost_probe_task(),
            target=execution.AssessmentExecutionTarget("http://unused"), evidence_dir=tmp_path,
            deadline=ExecutionDeadline(started + 0.5))
    assert caught.value.timeout
    assert time.monotonic() - started < 8
    assert {p.pid for p in multiprocessing.active_children()} == before
