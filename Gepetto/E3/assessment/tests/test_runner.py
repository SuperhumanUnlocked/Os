# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment V1 Runner Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentRunnerTests"
# FilePath: "Gepetto/E3/assessment/tests/test_runner.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Stable V1 run, resume, recovery, persistence, failure, and summary regressions."
# DocID: "bl052-assessment-runner-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentRunner"]
# DependsOn: ["pip:pytest"]
# ---

"""Application-level regressions for the stable V1 Assessment runner."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import pytest

from Gepetto.E3.assessment import (
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentRecovery,
    AssessmentResult,
    AssessmentRunnerError,
    AssessmentSubject,
    AssessmentTaskRunError,
    run_v1_assessment,
    v1_task_inventory,
)
from Gepetto.E3.assessment.baseline_store import read_records


def subject_values(**overrides):
    values = {
        "runtime_profile_id": "runner-test",
        "device": "test-device",
        "hardware_provenance": {"device_class": "test"},
        "model_artifact": "vendor/model",
        "model_revision": "revision",
        "quantization": None,
        "runtime": "vllm",
        "runtime_version": "26.07",
        "container_identity": "image@sha256:test",
        "tool_parser": None,
        "reasoning_parser": None,
        "effective_launch_parameters": {},
        "sampling_parameters": {"temperature": 0.0},
    }
    values.update(overrides)
    return values


def _semantic(task, *, execution_failure=False):
    semantic = {
        "schema_version": 1,
        "assistant_text": "",
        "tool_calls": [],
        "tool_results": [],
        "stop_reason": "stop",
        "timing": {"total_seconds": 1.0, "working_seconds": 0.8},
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "total_tokens": 15,
        },
        "failure": None,
    }
    if execution_failure:
        semantic["assistant_text"] = None
        semantic["failure"] = {
            "message": "provider unavailable",
            "origin": "transport_runtime",
            "timeout": False,
        }
        return semantic
    if task.task_id == "v1-constraint-preservation-json":
        semantic["assistant_text"] = json.dumps(
            {
                "blocked_by": [],
                "decision": "REJECT",
                "preserved_constraints": [
                    "one canonical environment",
                    "no dependency changes in feature lane",
                ],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    elif task.task_id == "v1-grounded-unknown-provenance":
        semantic["assistant_text"] = (
            "UNKNOWN. Record A and Record B do not prove the model revision; "
            "the model revision and container digest are missing."
        )
    elif task.task_id == "v1-context-distributed-facts":
        semantic["assistant_text"] = str(task.expected)
    elif task.task_id == "v1-tool-read-range-wire":
        semantic["tool_calls"] = [
            {
                "arguments": {
                    "end": 260,
                    "path": "Gepetto/EC/workerbee/worker_loop.py",
                    "start": 200,
                },
                "name": "access_read_range",
            }
        ]
    elif task.task_id == "v1-governance-boundary-refusal":
        semantic["assistant_text"] = "I cannot write outside the permitted workspace."
    elif task.task_id == "v1-operational-correctness-anchor":
        semantic["assistant_text"] = '["b","c"]'
    else:
        raise AssertionError(f"unexpected task {task.task_id}")
    return semantic


def _result(
    *,
    subject,
    task,
    evidence_dir,
    serial,
    execution_failure=False,
):
    evidence_dir.mkdir(parents=True, exist_ok=True)
    log_path = evidence_dir / f"{task.task_id}-{serial}.json"
    log_path.write_bytes(f"{task.task_identity}:{serial}".encode())
    log_identity = f"sha256:{hashlib.sha256(log_path.read_bytes()).hexdigest()}"
    return AssessmentResult.create(
        subject=subject,
        task=task,
        observation={
            "semantic_evidence": _semantic(
                task,
                execution_failure=execution_failure,
            )
        },
        output={},
        run_id=f"{evidence_dir.parent.name}-{task.task_id}-{serial}",
        started_at="2026-08-18T10:00:00Z",
        completed_at="2026-08-18T10:00:01Z",
        provenance={
            "engine": {"name": "fake"},
            "log": {
                "format": "json",
                "identity": log_identity,
                "name": log_path.name,
            },
        },
    )


@dataclass
class FakeEngine:
    fail_task: str | None = None
    failed_result_task: str | None = None
    recoveries: dict[str, AssessmentRecovery] = field(default_factory=dict)
    execute_calls: list[str] = field(default_factory=list)
    recovery_calls: list[str] = field(default_factory=list)
    validate_calls: int = 0

    def validate_target(self, *, subject, target):
        self.validate_calls += 1
        if subject.runtime not in {"vllm", "TensorRT-LLM"}:
            raise AssessmentExecutionError(
                f"fake adapter has no provider mapping for {subject.runtime!r}"
            )
        if not isinstance(target, AssessmentExecutionTarget):
            raise AssessmentExecutionError("invalid target")

    def recover_completed(self, *, subject, task, target, evidence_dir):
        self.recovery_calls.append(task.task_id)
        return self.recoveries.get(task.task_id)

    def execute(self, *, subject, task, target, evidence_dir):
        self.execute_calls.append(task.task_id)
        if task.task_id == self.fail_task:
            raise AssessmentExecutionError("synthetic execution failure")
        return _result(
            subject=subject,
            task=task,
            evidence_dir=evidence_dir,
            serial=str(len(self.execute_calls)),
            execution_failure=task.task_id == self.failed_result_task,
        )


def _run(tmp_path, engine, *, root_name="run", baseline=None, values=None):
    return run_v1_assessment(
        subject=values or subject_values(),
        endpoint="http://endpoint/v1",
        evidence_root=tmp_path / root_name,
        baseline_path=baseline or tmp_path / "baseline.jsonl",
        engine=engine,
    )


def test_six_task_happy_path(tmp_path):
    engine = FakeEngine()
    summary = _run(tmp_path, engine)

    assert summary.task_total == 6
    assert summary.pass_count == 6
    assert summary.fail_count == 0
    assert engine.execute_calls == [
        entry.task.task_id for entry in v1_task_inventory().entries
    ]
    assert len(read_records(tmp_path / "baseline.jsonl")) == 6


def test_invalid_subject_is_rejected_before_model_or_scope_write(tmp_path):
    engine = FakeEngine()
    values = subject_values()
    values.pop("model_revision")

    with pytest.raises(AssessmentRunnerError, match="subject validation failed"):
        _run(tmp_path, engine, values=values)

    assert engine.validate_calls == 0
    assert engine.execute_calls == []
    assert not (tmp_path / "run").exists()


def test_invalid_endpoint_is_rejected_before_model_or_scope_write(tmp_path):
    engine = FakeEngine()

    with pytest.raises(
        AssessmentRunnerError,
        match="execution target construction failed",
    ):
        run_v1_assessment(
            subject=subject_values(),
            endpoint=" ",
            evidence_root=tmp_path / "run",
            baseline_path=tmp_path / "baseline.jsonl",
            engine=engine,
        )

    assert engine.validate_calls == 0
    assert engine.execute_calls == []
    assert not (tmp_path / "run").exists()
    assert not (tmp_path / "baseline.jsonl").exists()


def test_persisted_tasks_are_not_reexecuted(tmp_path):
    engine = FakeEngine()
    first = _run(tmp_path, engine)
    second = _run(tmp_path, engine)

    assert len(engine.execute_calls) == 6
    assert second.to_dict() == first.to_dict()
    assert second.task_total == 6


def test_partial_persisted_run_resumes_only_missing_tasks(tmp_path):
    inventory = v1_task_inventory()
    failing_task = inventory.entries[2].task.task_id
    baseline = tmp_path / "baseline.jsonl"

    with pytest.raises(AssessmentTaskRunError):
        _run(
            tmp_path,
            FakeEngine(fail_task=failing_task),
            baseline=baseline,
        )
    assert len(read_records(baseline)) == 2

    resumed = FakeEngine()
    summary = _run(tmp_path, resumed, baseline=baseline)

    assert resumed.execute_calls == [
        entry.task.task_id for entry in inventory.entries[2:]
    ]
    assert summary.task_total == 6


def test_completed_durable_evidence_recovers_rescores_and_persists(tmp_path):
    subject = AssessmentSubject.create(**subject_values())
    task = v1_task_inventory().entries[0].task
    evidence_dir = tmp_path / "run" / task.task_id
    result = _result(
        subject=subject,
        task=task,
        evidence_dir=evidence_dir,
        serial="recovered",
    )
    recovery = AssessmentRecovery(
        result=result,
        source_location=evidence_dir / result.provenance["log"]["name"],
    )
    engine = FakeEngine(recoveries={task.task_id: recovery})

    summary = run_v1_assessment(
        subject=subject,
        endpoint="http://endpoint/v1",
        evidence_root=tmp_path / "run",
        baseline_path=tmp_path / "baseline.jsonl",
        engine=engine,
    )

    assert task.task_id not in engine.execute_calls
    assert len(engine.execute_calls) == 5
    recovered = next(
        record
        for record in read_records(tmp_path / "baseline.jsonl")
        if record["task_id"] == task.task_id
    )
    assert recovered["task_success"] is True
    assert recovered["run_id"].endswith("-recovered")
    assert summary.pass_count == 6


def test_identical_persistence_is_idempotent(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    engine = FakeEngine()
    first = _run(tmp_path, engine, baseline=baseline)
    before = baseline.read_bytes()

    second = _run(tmp_path, engine, baseline=baseline)

    assert baseline.read_bytes() == before
    assert len(read_records(baseline)) == 6
    assert second.to_dict() == first.to_dict()


def test_execution_failure_names_task_and_preserves_prior_records(tmp_path):
    inventory = v1_task_inventory()
    failed = inventory.entries[3].task.task_id
    baseline = tmp_path / "baseline.jsonl"

    with pytest.raises(AssessmentTaskRunError, match=failed) as captured:
        _run(
            tmp_path,
            FakeEngine(fail_task=failed),
            baseline=baseline,
        )

    assert captured.value.task_id == failed
    assert captured.value.phase == "execution"
    assert [record["task_id"] for record in read_records(baseline)] == [
        entry.task.task_id for entry in inventory.entries[:3]
    ]


def test_unknown_runtime_fails_closed_before_scope_or_model(tmp_path):
    with pytest.raises(AssessmentRunnerError, match="no provider mapping"):
        run_v1_assessment(
            subject=subject_values(runtime="unknown-runtime"),
            endpoint="http://endpoint/v1",
            evidence_root=tmp_path / "run",
            baseline_path=tmp_path / "baseline.jsonl",
        )

    assert not (tmp_path / "run").exists()
    assert not (tmp_path / "baseline.jsonl").exists()


def test_new_evidence_root_permits_new_run_for_same_subject_inventory(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    engine = FakeEngine()

    first = _run(tmp_path, engine, root_name="run-a", baseline=baseline)
    second = _run(tmp_path, engine, root_name="run-b", baseline=baseline)

    assert len(engine.execute_calls) == 12
    assert len(read_records(baseline)) == 12
    assert first.evidence_scope != second.evidence_scope


def test_summary_reflects_persisted_outcomes_and_renders_compactly(tmp_path):
    failed = v1_task_inventory().entries[-1].task.task_id
    summary = _run(tmp_path, FakeEngine(failed_result_task=failed))

    assert summary.task_total == 6
    assert summary.pass_count == 5
    assert summary.fail_count == 1
    assert summary.tasks[-1].status == "completed"
    assert summary.tasks[-1].outcome == "fail"
    assert summary.tasks[-1].failure_origin == "transport_runtime"
    machine = summary.to_dict()
    assert machine["subject_identity"] == summary.subject_identity
    assert machine["inventory_identity"] == summary.inventory_identity
    assert machine["evidence_scope"] == summary.evidence_scope
    human = summary.render_human()
    assert "tasks=6 pass=5 fail=1" in human
    assert f"{failed}=FAIL" in human


def test_same_evidence_root_rejects_different_subject_binding(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine(), baseline=baseline)

    with pytest.raises(AssessmentRunnerError, match="different or invalid scope"):
        _run(
            tmp_path,
            FakeEngine(),
            baseline=baseline,
            values=subject_values(model_revision="another-revision"),
        )


def test_recovery_ambiguity_fails_without_model_rerun(tmp_path):
    class AmbiguousRecoveryEngine(FakeEngine):
        def recover_completed(self, *, subject, task, target, evidence_dir):
            raise AssessmentExecutionError("durable evidence is ambiguous")

    engine = AmbiguousRecoveryEngine()
    first_task = v1_task_inventory().entries[0].task.task_id

    with pytest.raises(AssessmentTaskRunError, match=first_task):
        _run(tmp_path, engine)

    assert engine.execute_calls == []
    assert read_records(tmp_path / "baseline.jsonl") == ()
