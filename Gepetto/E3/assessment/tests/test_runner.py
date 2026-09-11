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
from pathlib import Path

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
    select_v1_assessment,
    v1_task_inventory,
)
from Gepetto.E3.assessment.baseline_store import (
    BaselineStoreError,
    read_records,
    replace_active_run,
    validate_active_evidence,
)
from Gepetto.E3.assessment.inspect_adapter import InspectExecutionEngine
from Gepetto.E3.assessment.runner import read_candidate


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
    preflight_calls: int = 0
    durable: dict[str, AssessmentRecovery] = field(default_factory=dict)

    def preflight_target(self, *, subject, target):
        self.preflight_calls += 1
        self.validate_target(subject=subject, target=target)
        return AssessmentExecutionTarget(
            endpoint=target.endpoint,
            api_key=target.api_key,
            provider_model_id="fake-provider-model",
        )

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
        preset = self.recoveries.get(task.task_id)
        if preset is not None:
            return preset
        return self.durable.get(str(Path(evidence_dir).resolve()))

    def execute(self, *, subject, task, target, evidence_dir):
        self.execute_calls.append(task.task_id)
        if task.task_id == self.fail_task:
            raise AssessmentExecutionError("synthetic execution failure")
        result = _result(
            subject=subject,
            task=task,
            evidence_dir=evidence_dir,
            serial=str(len(self.execute_calls)),
            execution_failure=task.task_id == self.failed_result_task,
        )
        self.durable[str(Path(evidence_dir).resolve())] = AssessmentRecovery(
            result=result,
            source_location=Path(evidence_dir) / result.provenance["log"]["name"],
        )
        return result


def _run(tmp_path, engine, *, root_name="run", values=None):
    return run_v1_assessment(
        subject=values or subject_values(),
        endpoint="http://endpoint/v1",
        evidence_root=tmp_path / root_name,
        engine=engine,
    )


def _select(tmp_path, *, root_name="run", baseline=None):
    # tmp_path stands in for the repository, so selected evidence normalizes
    # to paths relative to it exactly as it does in the real tree.
    return select_v1_assessment(
        evidence_root=tmp_path / root_name,
        baseline_path=baseline or tmp_path / "baseline.jsonl",
        repository_root=tmp_path,
    )


def _tamper_candidate(scope, **changes):
    artefact = scope / ".assessment-v1-candidate.json"
    payload = json.loads(artefact.read_text(encoding="utf-8"))
    payload.update(changes)
    artefact.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return artefact


def test_six_task_happy_path_produces_a_candidate_only(tmp_path):
    engine = FakeEngine()
    baseline = tmp_path / "baseline.jsonl"

    summary = _run(tmp_path, engine)

    assert summary.task_total == 6
    assert summary.pass_count == 6
    assert summary.fail_count == 0
    assert engine.execute_calls == [
        entry.task.task_id for entry in v1_task_inventory().entries
    ]
    assert not baseline.exists()
    candidate = read_candidate(tmp_path / "run")
    assert candidate["assessment_run_identity"] == summary.assessment_run_identity
    assert candidate["runtime_profile_id"] == "runner-test"
    assert len(candidate["records"]) == 6


def test_candidate_run_never_mutates_an_existing_active_baseline(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine(), root_name="first")
    _select(tmp_path, root_name="first", baseline=baseline)
    active = baseline.read_bytes()

    _run(tmp_path, FakeEngine(), root_name="second")

    assert baseline.read_bytes() == active
    assert read_candidate(tmp_path / "second")["assessment_run_identity"] != (
        read_candidate(tmp_path / "first")["assessment_run_identity"]
    )


def test_one_run_identity_is_shared_and_recomputed_for_six_records(tmp_path):
    inventory = v1_task_inventory()
    summary = _run(tmp_path, FakeEngine())
    records = read_candidate(tmp_path / "run")["records"]

    identities = {record["assessment_run_identity"] for record in records}
    assert identities == {summary.assessment_run_identity}
    assert len({record["run_id"] for record in records}) == 6
    assert (
        replace_active_run(records, tmp_path / "baseline.jsonl", inventory=inventory)
        is True
    )


@pytest.mark.parametrize(
    "field_name", ["runtime_profile_id", "assessment_run_identity"]
)
def test_mutating_the_slot_or_run_identity_fails_closed(tmp_path, field_name):
    _run(tmp_path, FakeEngine())
    records = read_candidate(tmp_path / "run")["records"]
    tampered = [
        {**record, field_name: f"{record[field_name]}-tampered"} for record in records
    ]

    with pytest.raises(BaselineStoreError):
        replace_active_run(
            tampered, tmp_path / "baseline.jsonl", inventory=v1_task_inventory()
        )
    assert not (tmp_path / "baseline.jsonl").exists()


def test_task_records_from_two_repetitions_cannot_be_combined(tmp_path):
    inventory = v1_task_inventory()
    _run(tmp_path, FakeEngine(), root_name="first")
    _run(tmp_path, FakeEngine(), root_name="second")
    first = read_candidate(tmp_path / "first")["records"]
    second = read_candidate(tmp_path / "second")["records"]

    assert first[0]["subject_identity"] == second[0]["subject_identity"]
    assert first[0]["assessment_run_identity"] != second[0]["assessment_run_identity"]

    mixed = [*first[:3], *second[3:]]
    with pytest.raises(BaselineStoreError, match="exactly one assessment_run_identity"):
        replace_active_run(mixed, tmp_path / "baseline.jsonl", inventory=inventory)

    relabelled = [
        {**record, "assessment_run_identity": first[0]["assessment_run_identity"]}
        for record in mixed
    ]
    with pytest.raises(BaselineStoreError):
        replace_active_run(relabelled, tmp_path / "baseline.jsonl", inventory=inventory)
    assert not (tmp_path / "baseline.jsonl").exists()


def test_explicit_selection_is_atomic_and_idempotent(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    summary = _run(tmp_path, FakeEngine())

    first = _select(tmp_path, baseline=baseline)
    written = baseline.read_bytes()
    second = _select(tmp_path, baseline=baseline)

    assert first.changed is True
    assert second.changed is False
    assert baseline.read_bytes() == written
    assert first.assessment_run_identity == summary.assessment_run_identity
    assert first.runtime_profile_id == "runner-test"
    assert first.record_total == 6
    assert len(read_records(baseline)) == 6
    assert "selected" in first.render_human()
    assert first.to_dict()["assessment_run_identity"] == first.assessment_run_identity


def test_selecting_a_repeat_replaces_only_its_own_slot(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    other = subject_values(
        runtime_profile_id="runner-test-other", model_artifact="vendor/other-model"
    )
    _run(tmp_path, FakeEngine(), root_name="other", values=other)
    _select(tmp_path, root_name="other", baseline=baseline)
    other_records = read_records(baseline)

    _run(tmp_path, FakeEngine(), root_name="first")
    _select(tmp_path, root_name="first", baseline=baseline)
    _run(tmp_path, FakeEngine(), root_name="second")
    second_identity = _select(
        tmp_path, root_name="second", baseline=baseline
    ).assessment_run_identity

    records = read_records(baseline)
    assert len(records) == 12
    assert records[:6] == other_records
    assert {record["runtime_profile_id"] for record in records[6:]} == {"runner-test"}
    assert {record["assessment_run_identity"] for record in records[6:]} == {
        second_identity
    }


def test_selection_requires_a_completed_candidate(tmp_path):
    (tmp_path / "empty").mkdir()

    with pytest.raises(AssessmentRunnerError, match="no completed candidate run"):
        _select(tmp_path, root_name="empty")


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
            engine=engine,
        )

    assert engine.validate_calls == 0
    assert engine.execute_calls == []
    assert not (tmp_path / "run").exists()


def test_declared_live_model_mismatch_fails_before_scope_or_candidate(
    monkeypatch, tmp_path
):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps({"data": [{"id": "another-model"}]}).encode()

    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.urlopen",
        lambda *_args, **_kwargs: Response(),
    )

    with pytest.raises(AssessmentRunnerError, match="absent from live model inventory"):
        run_v1_assessment(
            subject=subject_values(
                model_artifact="RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4",
                effective_launch_parameters={"served_model_name": "bl052-scout"},
            ),
            endpoint="http://endpoint/v1",
            evidence_root=tmp_path / "run",
            engine=InspectExecutionEngine(),
        )

    assert not (tmp_path / "run").exists()


def test_unreachable_endpoint_fails_before_scope_or_candidate(monkeypatch, tmp_path):
    def unreachable(*_args, **_kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr("Gepetto.E3.assessment.inspect_adapter.urlopen", unreachable)

    with pytest.raises(AssessmentRunnerError, match="could not reach endpoint"):
        run_v1_assessment(
            subject=subject_values(
                effective_launch_parameters={"served_model_name": "runner-test"}
            ),
            endpoint="http://endpoint/v1",
            evidence_root=tmp_path / "run",
            engine=InspectExecutionEngine(),
        )

    assert not (tmp_path / "run").exists()


def test_resume_preserves_candidate_identity_without_duplicate_model_calls(tmp_path):
    engine = FakeEngine()
    first = _run(tmp_path, engine)
    artefact = (tmp_path / "run" / ".assessment-v1-candidate.json").read_bytes()

    second = _run(tmp_path, engine)

    assert len(engine.execute_calls) == 6
    assert second.assessment_run_identity == first.assessment_run_identity
    assert second.to_dict() == first.to_dict()
    assert (tmp_path / "run" / ".assessment-v1-candidate.json").read_bytes() == artefact


def test_partial_run_resumes_only_missing_tasks_and_keeps_identity(tmp_path):
    inventory = v1_task_inventory()
    failing_task = inventory.entries[2].task.task_id
    engine = FakeEngine(fail_task=failing_task)

    with pytest.raises(AssessmentTaskRunError):
        _run(tmp_path, engine)
    assert not (tmp_path / "run" / ".assessment-v1-candidate.json").exists()

    engine.fail_task = None
    summary = _run(tmp_path, engine)

    assert engine.execute_calls == [
        entry.task.task_id for entry in inventory.entries[:3]
    ] + [entry.task.task_id for entry in inventory.entries[2:]]
    assert summary.task_total == 6
    assert read_candidate(tmp_path / "run")["assessment_run_identity"] == (
        summary.assessment_run_identity
    )


def test_completed_durable_evidence_recovers_and_rescores(tmp_path):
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
        engine=engine,
    )

    assert task.task_id not in engine.execute_calls
    assert len(engine.execute_calls) == 5
    recovered = next(
        record
        for record in read_candidate(tmp_path / "run")["records"]
        if record["task_id"] == task.task_id
    )
    assert recovered["task_success"] is True
    assert recovered["run_id"].endswith("-recovered")
    assert summary.pass_count == 6


def test_execution_failure_names_the_task_and_writes_no_candidate(tmp_path):
    inventory = v1_task_inventory()
    failed = inventory.entries[3].task.task_id

    with pytest.raises(AssessmentTaskRunError, match=failed) as captured:
        _run(tmp_path, FakeEngine(fail_task=failed))

    assert captured.value.task_id == failed
    assert captured.value.phase == "execution"
    assert not (tmp_path / "run" / ".assessment-v1-candidate.json").exists()
    assert not (tmp_path / "baseline.jsonl").exists()


def test_unknown_runtime_fails_closed_before_scope_or_model(tmp_path):
    # A runtime outside the closed provider map now reaches the generic
    # OpenAI-compatible route (BL-134 AP-2); what still has to fail before any
    # scope or model work is a runtime that cannot be a provider service token.
    with pytest.raises(AssessmentRunnerError, match="provider service"):
        run_v1_assessment(
            subject=subject_values(runtime="unknown runtime"),
            endpoint="http://endpoint/v1",
            evidence_root=tmp_path / "run",
        )

    assert not (tmp_path / "run").exists()


def test_summary_reflects_outcomes_and_renders_compactly(tmp_path):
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
    assert machine["assessment_run_identity"] == summary.assessment_run_identity
    assert machine["runtime_profile_id"] == "runner-test"
    human = summary.render_human()
    assert "tasks=6 pass=5 fail=1" in human
    assert f"{failed}=FAIL" in human
    assert summary.assessment_run_identity in human


def test_same_evidence_root_rejects_different_subject_binding(tmp_path):
    _run(tmp_path, FakeEngine())

    with pytest.raises(AssessmentRunnerError, match="different or invalid scope"):
        _run(
            tmp_path,
            FakeEngine(),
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
    assert not (tmp_path / "run" / ".assessment-v1-candidate.json").exists()


def test_selection_normalizes_evidence_to_repository_relative_paths(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    candidate = read_candidate(tmp_path / "run")

    assert all(
        Path(record["source_location"]).is_absolute()
        for record in candidate["records"]
    )

    _select(tmp_path, baseline=baseline)
    records = read_records(baseline)

    assert all(
        not Path(record["source_location"]).is_absolute() for record in records
    )
    resolved = validate_active_evidence(baseline, repository_root=tmp_path)
    assert len(resolved) == 6
    assert all(path.is_file() for path in resolved.values())


@pytest.mark.parametrize(
    "field_name",
    [
        "runtime_profile_id",
        "subject_identity",
        "inventory_identity",
        "assessment_run_identity",
    ],
)
def test_candidate_metadata_tampering_fails_before_selection(tmp_path, field_name):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    _tamper_candidate(tmp_path / "run", **{field_name: "tampered-value"})

    with pytest.raises(AssessmentRunnerError, match="disagrees with its own records|another task inventory"):
        _select(tmp_path, baseline=baseline)
    assert not baseline.exists()


def test_candidate_with_unknown_or_missing_fields_fails_before_selection(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    _tamper_candidate(tmp_path / "run", ranking="best")

    with pytest.raises(AssessmentRunnerError, match="do not match the candidate contract"):
        _select(tmp_path, baseline=baseline)
    assert not baseline.exists()


def test_candidate_declaring_another_scope_fails_before_selection(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    _tamper_candidate(tmp_path / "run", evidence_scope=str(tmp_path / "elsewhere"))

    with pytest.raises(AssessmentRunnerError, match="not the scope being selected"):
        _select(tmp_path, baseline=baseline)
    assert not baseline.exists()


def test_candidate_evidence_outside_the_scope_fails_before_selection(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    candidate = read_candidate(tmp_path / "run")
    outside = tmp_path / "outside.json"
    outside.write_bytes(b"elsewhere")
    records = [
        {**record, "source_location": str(outside)} for record in candidate["records"]
    ]
    _tamper_candidate(tmp_path / "run", records=records)

    with pytest.raises(AssessmentRunnerError, match="escapes its evidence scope"):
        _select(tmp_path, baseline=baseline)
    assert not baseline.exists()


def test_candidate_with_missing_evidence_fails_before_selection(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    candidate = read_candidate(tmp_path / "run")
    Path(candidate["records"][0]["source_location"]).unlink()

    with pytest.raises(AssessmentRunnerError, match="does not exist"):
        _select(tmp_path, baseline=baseline)
    assert not baseline.exists()


def test_candidate_with_rewritten_evidence_fails_before_selection(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())
    candidate = read_candidate(tmp_path / "run")
    Path(candidate["records"][-1]["source_location"]).write_bytes(b"rewritten")

    with pytest.raises(AssessmentRunnerError, match="not the recorded"):
        _select(tmp_path, baseline=baseline)
    assert not baseline.exists()


def test_selection_refuses_evidence_outside_the_repository(tmp_path):
    baseline = tmp_path / "baseline.jsonl"
    _run(tmp_path, FakeEngine())

    with pytest.raises(AssessmentRunnerError, match="inside the repository"):
        select_v1_assessment(
            evidence_root=tmp_path / "run",
            baseline_path=baseline,
            repository_root=tmp_path / "somewhere-else",
        )
    assert not baseline.exists()
