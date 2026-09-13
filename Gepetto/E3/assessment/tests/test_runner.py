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
    run_assessment,
    select_v1_assessment,
)
from Gepetto.E3.assessment import runner as runner_module
from Gepetto.E3.assessment.baseline_store import (
    BaselineStoreError,
    read_records,
    replace_active_run,
    validate_active_evidence,
)
from Gepetto.E3.assessment.inspect_adapter import InspectExecutionEngine
from Gepetto.E3.assessment.inventory import (
    INVENTORY_VERSION,
    TaskClassification,
    V1TaskInventory,
    catalog_portfolio_entries,
    private_task_entries,
)
from Gepetto.E3.assessment.observation import (
    OBSERVATION_PATH,
    ContainerObservation,
    ProvenanceState,
)
from Gepetto.E3.assessment.runner import (
    DISPATCH_CATALOG,
    DISPATCH_PRIVATE,
    _dispatch_path,
    read_candidate,
    resolve_run_depth,
    run_observed_assessment,
    v1_store_inventory,
)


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
    # What preflight binds off the live endpoint. `None` by default, which is the
    # pre-AP-10-P behaviour of an engine that binds no length.
    provider_max_model_len: int | None = None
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
            provider_max_model_len=self.provider_max_model_len,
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


def _run(tmp_path, engine, *, root_name="run", values=None, inventory=None, catalog_engine=None):
    # AP-8/1: the runner's default matrix is now the mixed `v2_task_inventory()`.
    # These tests are about the V1 store path, so they bind the private-only
    # matrix explicitly rather than silently inheriting whichever one is default.
    return run_assessment(
        subject=values or subject_values(),
        endpoint="http://endpoint/v1",
        evidence_root=tmp_path / root_name,
        engine=engine,
        catalog_engine=catalog_engine,
        inventory=inventory if inventory is not None else v1_store_inventory(),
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
        entry.task.task_id for entry in private_task_entries()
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
    inventory = v1_store_inventory()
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
            tampered, tmp_path / "baseline.jsonl", inventory=v1_store_inventory()
        )
    assert not (tmp_path / "baseline.jsonl").exists()


def test_task_records_from_two_repetitions_cannot_be_combined(tmp_path):
    inventory = v1_store_inventory()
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
        run_assessment(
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
        run_assessment(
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
        run_assessment(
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
    inventory = v1_store_inventory()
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
    task = private_task_entries()[0].task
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

    summary = run_assessment(
        subject=subject,
        endpoint="http://endpoint/v1",
        evidence_root=tmp_path / "run",
        engine=engine,
        inventory=v1_store_inventory(),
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
    inventory = v1_store_inventory()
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
        run_assessment(
            subject=subject_values(runtime="unknown runtime"),
            endpoint="http://endpoint/v1",
            evidence_root=tmp_path / "run",
        )

    assert not (tmp_path / "run").exists()


def test_summary_reflects_outcomes_and_renders_compactly(tmp_path):
    failed = private_task_entries()[-1].task.task_id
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


def test_the_summary_surfaces_the_bound_max_model_len(tmp_path):
    """AP-10-P: the run is the only place the qualification's token count exists.

    `_preflight` reads it off the live endpoint and the bound target used to be
    discarded when the last task finished. A `QualificationRecord` refuses to
    default this field, so a summary that does not report it leaves the operator
    typing in a number from memory -- which is the failure the record's refusal
    is there to make impossible.
    """
    summary = _run(tmp_path, FakeEngine(provider_max_model_len=131072))

    assert summary.provider_max_model_len == 131072
    assert summary.to_dict()["provider_max_model_len"] == 131072
    assert "max_model_len=131072" in summary.render_human()


def test_an_unbound_max_model_len_is_reported_as_absent_not_as_zero(tmp_path):
    summary = _run(tmp_path, FakeEngine())

    assert summary.provider_max_model_len is None
    assert summary.to_dict()["provider_max_model_len"] is None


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
    first_task = private_task_entries()[0].task.task_id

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


# ---------------------------------------------------------------------------
# BL-134 AP-8/1 -- mixed dispatch
# ---------------------------------------------------------------------------


CATALOG_ENTRY = catalog_portfolio_entries()[0]
CATALOG_TASK_ID = CATALOG_ENTRY.task.task_id


def mixed_inventory():
    """The smallest LEGAL mixed matrix: the six private entries plus one catalog.

    Not one-and-one, because `V1TaskInventory.create` requires an inventory to
    cover exactly the five V1 dimensions and two entries cannot. Six-plus-one is
    the minimum the contract admits, and it still proves the thing that matters:
    one run, two classifications, two engines, two result paths.
    """
    return V1TaskInventory.create(
        version=INVENTORY_VERSION,
        entries=private_task_entries() + (CATALOG_ENTRY,),
    )


@dataclass
class FakeCatalogEngine:
    """Stands in for `CatalogExecutionEngine`: upstream metrics, no Gepetto verdict."""

    execute_calls: list = field(default_factory=list)
    recovery_calls: list = field(default_factory=list)
    preflight_calls: int = 0

    def preflight_target(self, *, subject, target):
        self.preflight_calls += 1
        self.validate_target(subject=subject, target=target)
        return AssessmentExecutionTarget(
            endpoint=target.endpoint,
            api_key=target.api_key,
            provider_model_id="fake-catalog-model",
        )

    def validate_target(self, *, subject, target):
        if not isinstance(target, AssessmentExecutionTarget):
            raise AssessmentExecutionError("invalid target")

    def recover_completed(self, *, subject, task, target, evidence_dir):
        self.recovery_calls.append(task.task_id)
        return None

    def execute(self, *, subject, task, target, evidence_dir):
        self.execute_calls.append(task.task_id)
        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        log_path = evidence_dir / f"{task.task_id.replace('/', '_')}.json"
        log_path.write_bytes(b"catalog-log")
        identity = f"sha256:{hashlib.sha256(log_path.read_bytes()).hexdigest()}"
        return AssessmentResult.create(
            subject=subject,
            task=task,
            observation={
                "schema_version": 1,
                "status": "success",
                "metrics": {"accuracy": 0.625, "stderr": 0.11},
                "primary_metric": {"scorer": "choice", "metric": "accuracy"},
                "n_samples": 8,
                "n_epochs": 1,
                "n_capped": 0,
                "reasoning_present": False,
                "error": None,
                "error_identity": None,
            },
            output={},
            run_id=f"catalog-{task.task_id}",
            started_at="2026-09-12T10:00:00Z",
            completed_at="2026-09-12T10:00:05Z",
            provenance={
                "engine": {"name": "inspect_evals-catalog"},
                "log": {
                    "format": "json",
                    "identity": identity,
                    "name": log_path.name,
                },
            },
        )


def test_a_mixed_run_sends_each_task_down_its_own_engine_and_result_path(tmp_path):
    """One run, two classifications, two engines, two result paths."""
    engine = FakeEngine()
    catalog = FakeCatalogEngine()

    summary = _run(
        tmp_path, engine, inventory=mixed_inventory(), catalog_engine=catalog
    )

    # Engine path: neither engine ever saw the other's tasks.
    assert engine.execute_calls == [entry.task.task_id for entry in private_task_entries()]
    assert catalog.execute_calls == [CATALOG_TASK_ID]
    assert CATALOG_TASK_ID not in engine.execute_calls
    assert CATALOG_TASK_ID not in engine.recovery_calls

    # Result path: six scored Gepetto verdicts, one upstream metric block.
    assert summary.task_total == 6
    assert summary.pass_count == 6
    assert {task.task_id for task in summary.tasks} == {
        entry.task.task_id for entry in private_task_entries()
    }
    assert len(summary.catalog_tasks) == 1
    catalog_summary = summary.catalog_tasks[0]
    assert catalog_summary.task_id == CATALOG_TASK_ID
    assert catalog_summary.metrics["accuracy"] == 0.625
    assert catalog_summary.status == "success"
    # No verdict and no baseline record: those belong to the other authority.
    assert not hasattr(catalog_summary, "outcome")
    assert not hasattr(catalog_summary, "baseline_record_identity")

    # Both matrices are named, and they are different.
    assert summary.inventory_identity == v1_store_inventory().inventory_identity
    assert summary.run_inventory_identity == mixed_inventory().inventory_identity
    assert summary.inventory_identity != summary.run_inventory_identity


def test_the_v1_store_never_sees_a_standardized_task(tmp_path):
    """`one record per entry` still means the six private entries, and only those."""
    summary = _run(
        tmp_path,
        FakeEngine(),
        inventory=mixed_inventory(),
        catalog_engine=FakeCatalogEngine(),
    )
    candidate = read_candidate(tmp_path / "run")
    task_ids = {record["task_id"] for record in candidate["records"]}
    assert task_ids == {entry.task.task_id for entry in private_task_entries()}
    assert CATALOG_TASK_ID not in task_ids
    assert candidate["inventory_identity"] == v1_store_inventory().inventory_identity
    assert candidate["run_inventory_identity"] == mixed_inventory().inventory_identity
    assert summary.evidence_scope == str((tmp_path / "run").resolve())


def test_a_standardized_task_never_reaches_evaluate_task(tmp_path, monkeypatch):
    """The scoring authority is Gepetto-private, and the dispatch is what keeps it so."""
    seen: list[str] = []
    original = runner_module.evaluate_task

    def spy(*, task, result):
        seen.append(task.task_id)
        return original(task=task, result=result)

    monkeypatch.setattr(runner_module, "evaluate_task", spy)
    _run(
        tmp_path,
        FakeEngine(),
        inventory=mixed_inventory(),
        catalog_engine=FakeCatalogEngine(),
    )
    assert seen == [entry.task.task_id for entry in private_task_entries()]
    assert CATALOG_TASK_ID not in seen


def test_the_standardized_task_produces_its_own_durable_evidence(tmp_path):
    _run(
        tmp_path,
        FakeEngine(),
        inventory=mixed_inventory(),
        catalog_engine=FakeCatalogEngine(),
    )
    scope = (tmp_path / "run" / CATALOG_TASK_ID).resolve()
    logs = [item for item in scope.iterdir() if item.is_file()]
    assert len(logs) == 1


def test_a_mixed_inventory_without_a_catalog_engine_is_refused(tmp_path):
    with pytest.raises(AssessmentRunnerError, match="no catalog engine was supplied"):
        _run(tmp_path, FakeEngine(), inventory=mixed_inventory())
    assert not (tmp_path / "run" / CATALOG_TASK_ID).exists()


def test_a_standardized_task_is_never_routed_through_the_v1_engine(tmp_path):
    """The refusal names the tasks rather than quietly running them somewhere."""
    with pytest.raises(AssessmentRunnerError, match=CATALOG_TASK_ID):
        _run(tmp_path, FakeEngine(), inventory=mixed_inventory())


def test_dispatch_is_closed_and_has_no_default_branch():
    """An unknown classification refuses; it does not fall into private scoring."""
    private = private_task_entries()[0]
    assert _dispatch_path(private) == DISPATCH_PRIVATE
    assert _dispatch_path(CATALOG_ENTRY) == DISPATCH_CATALOG

    class Stub:
        classification = "private"  # the string, not the enum member

    with pytest.raises(AssessmentRunnerError, match="no dispatch path"):
        _dispatch_path(Stub())
    with pytest.raises(AssessmentRunnerError, match="no dispatch path"):
        _dispatch_path(object())


def test_every_classification_the_enum_admits_has_a_dispatch_path():
    """A sixth classification added later turns this red, not silently private."""
    covered = {TaskClassification.PRIVATE, TaskClassification.STANDARDIZED}
    assert set(TaskClassification) == covered


def test_the_store_inventory_identity_is_the_wo12_value():
    """The store inventory is the six private entries, and it hashes with them.

    Pinned, not derived, for the same reason it always was: this is the identity
    every V1 baseline record binds to, so it may never drift by accident.

    It moved once, deliberately. BL-134 AP-10-P WO-12 added the restatement
    instruction to `v1-constraint-preservation-json`, and prompt text sits inside
    `task_identity` (P2), so the private set rehashes from
    `sha256:c41bf963…` -- the AP-8/1 value, when retiring `v1_task_inventory()`
    moved nothing -- to the value below. It is the same identity
    `test_inventory.py` pins for `private_inventory()`, and the two must agree:
    the store inventory and the private accessor are the same six entries.
    """
    assert v1_store_inventory().inventory_identity == (
        "sha256:3b6aa5ed9c1324cfdf471ca18319f2d0ee354239444ecfd7eea3d80d40e11f66"
    )
    assert len(private_task_entries()) == 6


def test_the_default_inventory_is_the_single_v2_authority(tmp_path):
    """No argument means the mixed matrix, which is the only inventory authority."""
    from Gepetto.E3.assessment import v2_task_inventory

    engine = FakeEngine()
    with pytest.raises(AssessmentRunnerError, match="no catalog engine was supplied"):
        run_assessment(
            subject=subject_values(),
            endpoint="http://endpoint/v1",
            evidence_root=tmp_path / "run",
            engine=engine,
        )
    assert v2_task_inventory().requires_inspect_evals is True


def test_a_mixed_run_still_selects_cleanly_into_the_v1_baseline(tmp_path):
    """The V1 store carries on unchanged: six records, and no Stage-2 semantics."""
    _run(
        tmp_path,
        FakeEngine(),
        inventory=mixed_inventory(),
        catalog_engine=FakeCatalogEngine(),
    )
    summary = _select(tmp_path)
    assert summary.record_total == 6
    assert summary.changed is True
    records = read_records(tmp_path / "baseline.jsonl")
    assert {record["task_id"] for record in records} == {
        entry.task.task_id for entry in private_task_entries()
    }
    assert all(
        record["inventory_identity"] == v1_store_inventory().inventory_identity
        for record in records
    )
    validate_active_evidence(tmp_path / "baseline.jsonl", repository_root=tmp_path)


# ---------------------------------------------------------------------------
# BL-134 AP-8/2 -- observation binding, run ordering, exclusion, repeat runs
# ---------------------------------------------------------------------------

AGENT_URL = "http://spark-509a:9101"
WORKLOAD = "ocicek"
OBSERVED_ENDPOINT = "http://spark-509a:8001/v1"
RUN_STARTED_AT = "2026-09-12T10:00:00+00:00"


def observed_descriptor(**overrides):
    values = dict(subject_values())
    values.pop("container_identity", None)
    values["device"] = "spark-509a"
    values.update(overrides)
    return values


class RecordingObserver:
    """Stands in for the HTTP read. Returns a queued observation per call."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, *, agent_url, workload_name, target_endpoint, run_binding, timeout=None):
        self.calls.append(run_binding)
        index = min(len(self.calls) - 1, len(self.results) - 1)
        result = self.results[index]
        if isinstance(result, Exception):
            raise result
        if result is None:
            return None
        return ContainerObservation(
            container_id=result[0],
            image_id=result[1],
            observed_at=RUN_STARTED_AT,
            source_route=agent_url + OBSERVATION_PATH.format(name=workload_name),
            target_endpoint=target_endpoint,
            run_binding=run_binding,
        )


ALIVE = ("container-7f3a", "sha256:the-image-actually-running")
MOVED_IMAGE = ("container-7f3a", "sha256:a-different-image")
MOVED_CONTAINER = ("container-0000", "sha256:the-image-actually-running")


def _observed(tmp_path, observer, **kwargs):
    values = {
        "descriptor": observed_descriptor(),
        "endpoint": OBSERVED_ENDPOINT,
        "agent_url": AGENT_URL,
        "workload_name": WORKLOAD,
        "scratch_root": tmp_path / "scratch",
        "started_at": RUN_STARTED_AT,
        "engine": FakeEngine(),
        "inventory": v1_store_inventory(),
        "observer": observer,
    }
    values.update(kwargs)
    (values["scratch_root"]).mkdir(parents=True, exist_ok=True)
    return run_observed_assessment(**values)


def test_the_subject_is_constituted_after_the_observation(tmp_path):
    """Descriptor is intention; the observed image is what the subject carries."""
    observer = RecordingObserver(ALIVE, ALIVE)
    summary = _observed(tmp_path, observer)
    assert summary.subject.container_identity == ALIVE[1]
    assert summary.provenance.state is ProvenanceState.CONFIRMED
    assert summary.qualifiable is True
    # Two reads: one before the run, one after.
    assert len(observer.calls) == 2
    assert observer.calls[0] == observer.calls[1] == summary.run_id


def test_an_unknown_pre_observation_means_no_run_at_all(tmp_path):
    observer = RecordingObserver(None)
    engine = FakeEngine()
    with pytest.raises(AssessmentRunnerError, match="cannot be constituted"):
        _observed(tmp_path, observer, engine=engine)
    assert engine.execute_calls == []
    assert engine.preflight_calls == 0
    assert len(observer.calls) == 1


def test_an_unknown_post_observation_excludes_every_result(tmp_path):
    """THE DANGEROUS CASE. Blocked, not failed -- and nothing usable comes out."""
    observer = RecordingObserver(ALIVE, None)
    summary = _observed(tmp_path, observer)

    # The run happened and its evidence exists.
    assert summary.run is not None
    assert summary.run.task_total == 6
    assert summary.run.pass_count == 6

    # And nothing from it may be qualified.
    assert summary.provenance.state is ProvenanceState.UNCONFIRMED
    assert summary.qualifiable is False
    assert summary.dimension_outcomes == ()
    assert summary.to_dict()["dimension_outcomes"] == []
    assert summary.to_dict()["qualifiable"] is False


def test_nothing_from_an_unconfirmed_run_can_reach_a_qualification(tmp_path):
    """There is no field to read that hands the outcomes over anyway."""
    from Gepetto.E3.assessment.records import DimensionOutcome

    summary = _observed(tmp_path, RecordingObserver(ALIVE, None))
    assert summary.qualifiable is False
    exported = summary.to_dict()
    assert exported["dimension_outcomes"] == []
    # No attribute anywhere on the summary carries DimensionOutcome values.
    for name in dir(summary):
        if name.startswith("_"):
            continue
        value = getattr(summary, name, None)
        if isinstance(value, tuple):
            assert not any(isinstance(entry, DimensionOutcome) for entry in value)


@pytest.mark.parametrize("post", [MOVED_IMAGE, MOVED_CONTAINER])
def test_a_moved_identity_breaks_provenance_and_excludes_everything(tmp_path, post):
    summary = _observed(tmp_path, RecordingObserver(ALIVE, post))
    assert summary.provenance.state is ProvenanceState.PROVENANCE_BROKEN
    assert summary.qualifiable is False
    assert summary.dimension_outcomes == ()


def test_a_confirmed_run_produces_the_dimension_rollup(tmp_path):
    summary = _observed(tmp_path, RecordingObserver(ALIVE, ALIVE))
    assert summary.qualifiable is True
    assert summary.dimension_outcomes
    pairs = {(o.dimension, o.output_mode) for o in summary.dimension_outcomes}
    assert ("capability_quality", "structured") in pairs
    for outcome in summary.dimension_outcomes:
        assert "\n" not in outcome.rationale


def test_the_scratch_directory_is_the_hex_part_of_the_run_id(tmp_path):
    summary = _observed(tmp_path, RecordingObserver(ALIVE, ALIVE))
    assert summary.run_id.startswith("run:")
    assert summary.scratch_dir_name == summary.run_id.removeprefix("run:")
    assert ":" not in summary.scratch_dir_name
    directory = Path(summary.scratch_directory)
    assert directory.name == summary.scratch_dir_name
    assert directory.is_dir()
    assert directory.parent == (tmp_path / "scratch")


def test_both_run_id_and_scratch_dir_name_are_carried(tmp_path):
    summary = _observed(tmp_path, RecordingObserver(ALIVE, ALIVE))
    exported = summary.to_dict()
    assert exported["run_id"].startswith("run:")
    assert exported["scratch_dir_name"] == exported["run_id"].removeprefix("run:")


def test_the_post_observation_is_read_even_when_the_run_fails(tmp_path):
    """Losing what was running because the attempt failed makes it unexplainable."""
    observer = RecordingObserver(ALIVE, ALIVE)
    engine = FakeEngine(fail_task="v1-context-distributed-facts")
    with pytest.raises(AssessmentTaskRunError):
        _observed(tmp_path, observer, engine=engine)
    assert len(observer.calls) == 2


# --- subject equality before derive_test_depth ----------------------------------


def test_an_identical_subject_is_a_repeat_run_not_an_exception():
    """`derive_test_depth` raises on an unchanged subject; the runner answers first."""
    subject = AssessmentSubject.create(**subject_values())
    decision = resolve_run_depth(subject, subject)
    assert decision.repeat_run is True
    assert decision.depth is None
    assert "repeat run" in decision.reason


def test_a_repeat_run_completes_through_the_runner(tmp_path):
    previous = None
    first = _observed(tmp_path, RecordingObserver(ALIVE, ALIVE))
    previous = first.subject
    second = _observed(
        tmp_path,
        RecordingObserver(ALIVE, ALIVE),
        previous_subject=previous,
        scratch_root=tmp_path / "scratch2",
    )
    assert second.subject.subject_identity == previous.subject_identity
    assert second.depth.repeat_run is True
    assert second.depth.depth is None


def test_a_changed_subject_still_gets_a_depth_decision():
    from Gepetto.E3.assessment.records import TestDepth

    previous = AssessmentSubject.create(**subject_values())
    changed = AssessmentSubject.create(**subject_values(device="another-device"))
    decision = resolve_run_depth(previous, changed)
    assert decision.repeat_run is False
    assert decision.depth is not None
    assert decision.depth.depth is TestDepth.FULL
    assert "device" in decision.reason


def test_no_previous_subject_is_a_full_depth_decision_not_a_repeat():
    from Gepetto.E3.assessment.records import TestDepth

    decision = resolve_run_depth(None, AssessmentSubject.create(**subject_values()))
    assert decision.repeat_run is False
    assert decision.depth.depth is TestDepth.FULL


def test_a_real_mixed_run_yields_a_stack_qualifiable_rollup(tmp_path):
    """The defect WO-7-B1 repairs, proven end to end on the frozen portfolio.

    `capability_quality / free` holds only catalog tasks, so before this WO the
    cell rolled to UNRECORDED: its upstream numbers were dropped and the LEGACY
    fence made a full V2 run unqualifiable. Now it is OBSERVED_UPSTREAM, keeps
    its numbers, and a STACK record built from the rollup is admitted.
    """
    from Gepetto.E3.assessment.records import (
        AdoptionRuling,
        QualificationRecord,
        Tier,
        Verdict,
    )
    from Gepetto.E3.assessment.rollup import UPSTREAM_METRICS_KEY

    summary = _observed(
        tmp_path,
        RecordingObserver(ALIVE, ALIVE),
        inventory=mixed_inventory(),
        catalog_engine=FakeCatalogEngine(),
    )
    assert summary.qualifiable is True
    by_pair = {(o.dimension, o.output_mode): o for o in summary.dimension_outcomes}

    catalog_cell = by_pair[("capability_quality", "free")]
    assert catalog_cell.verdict is Verdict.OBSERVED_UPSTREAM
    assert catalog_cell.metrics[UPSTREAM_METRICS_KEY][CATALOG_TASK_ID]["accuracy"] == 0.625

    # Every cell that holds a private entry still carries a Gepetto verdict.
    assert by_pair[("capability_quality", "structured")].verdict is Verdict.PASS
    assert any(
        outcome.verdict in (Verdict.PASS, Verdict.FAIL)
        for outcome in summary.dimension_outcomes
    )

    record = QualificationRecord.create(
        subject_identity=summary.subject.subject_identity,
        model_artifact=summary.subject.model_artifact,
        dimension_outcomes=summary.dimension_outcomes,
        container_image_ref="registry/vllm:0.11.0",
        observed_image_id=summary.provenance.pre.image_id,
        model_revision=summary.subject.model_revision,
        quantization=summary.subject.quantization,
        tool_parser=None,
        reasoning_parser=None,
        container_id=summary.provenance.pre.container_id,
        run_id=summary.run_id,
        scratch_dir_name=summary.scratch_dir_name,
        purge_status="retained",
        candidate_readiness={
            name: Verdict.PASS
            for name in ("CR1", "CR2", "CR3", "CR4", "CR5")
        },
        test_depth=summary.depth.depth,
        spec_fingerprints={"assessment_spec": "sha256:spec"},
        tier=Tier.STACK,
        # AP-8/4: the ruling comes first and the tier follows it.
        adoption_ruling=AdoptionRuling.create(
            subject_identity=summary.subject.subject_identity,
            ruled_on="2026-09-12T09:30:00+00:00",
            ruled_by="Mirko Kubin",
            rationale="every judged cell passed and the upstream cell is recorded",
        ),
    )
    assert record.tier is Tier.STACK
    assert record.adoption_ruling is not None
