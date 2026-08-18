# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment V1 Runner"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentRunner"
# FilePath: "Gepetto/E3/assessment/runner.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Stable resumable V1 Assessment application entry point."
# DocID: "bl052-assessment-runner-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentExecution", "Gepetto.E3.AssessmentTaskInventory", "Gepetto.E3.AssessmentScoring", "Gepetto.E3.AssessmentBaselineStore"]
# DependsOn: []
# ---

"""Application-owned V1 Assessment execution, recovery, and persistence."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .baseline_store import (
    DEFAULT_BASELINE_PATH,
    append_record,
    create_record,
    read_records,
)
from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    canonical_json,
)
from .execution import (
    AssessmentExecutionEngine,
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentRecovery,
)
from .inventory import V1TaskInventory, v1_task_inventory
from .scoring import evaluate_task, measure_result

_SCOPE_MANIFEST = ".assessment-v1-scope.json"


class AssessmentRunnerError(RuntimeError):
    """The stable Assessment application entry could not complete safely."""


class AssessmentTaskRunError(AssessmentRunnerError):
    """One named V1 task failed before a canonical outcome was persisted."""

    def __init__(self, task_id: str, phase: str, cause: Exception) -> None:
        super().__init__(f"assessment task {task_id!r} failed during {phase}: {cause}")
        self.task_id = task_id
        self.phase = phase


@dataclass(frozen=True, slots=True)
class AssessmentTaskRunSummary:
    """Canonical persisted outcome for one task in one evidence scope."""

    task_id: str
    task_identity: str
    run_id: str
    status: str
    outcome: str
    baseline_record_identity: str
    result_identity: str
    failure_origin: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_record_identity": self.baseline_record_identity,
            "failure_origin": self.failure_origin,
            "outcome": self.outcome,
            "result_identity": self.result_identity,
            "run_id": self.run_id,
            "status": self.status,
            "task_id": self.task_id,
            "task_identity": self.task_identity,
        }


@dataclass(frozen=True, slots=True)
class AssessmentRunSummary:
    """Deterministic machine and compact human view of persisted scope outcomes."""

    subject_identity: str
    inventory_identity: str
    evidence_scope: str
    task_total: int
    pass_count: int
    fail_count: int
    tasks: tuple[AssessmentTaskRunSummary, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_scope": self.evidence_scope,
            "fail_count": self.fail_count,
            "inventory_identity": self.inventory_identity,
            "pass_count": self.pass_count,
            "subject_identity": self.subject_identity,
            "task_total": self.task_total,
            "tasks": [task.to_dict() for task in self.tasks],
        }

    def render_human(self) -> str:
        outcomes = ", ".join(
            f"{task.task_id}={task.outcome.upper()}" for task in self.tasks
        )
        return (
            f"Assessment V1 subject={self.subject_identity} "
            f"inventory={self.inventory_identity} scope={self.evidence_scope} "
            f"tasks={self.task_total} pass={self.pass_count} fail={self.fail_count} "
            f"| {outcomes}"
        )


def _construct_subject(
    value: AssessmentSubject | Mapping[str, Any],
) -> AssessmentSubject:
    if isinstance(value, AssessmentSubject):
        return value
    if not isinstance(value, Mapping):
        raise AssessmentRunnerError(
            "subject must be an AssessmentSubject or creation-value mapping"
        )
    try:
        return AssessmentSubject.create(**dict(value))
    except (TypeError, ValueError) as error:
        raise AssessmentRunnerError(f"subject validation failed: {error}") from error


def _default_engine() -> AssessmentExecutionEngine:
    from .inspect_adapter import InspectExecutionEngine

    return InspectExecutionEngine()


def _bind_scope(
    root: Path,
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / _SCOPE_MANIFEST
    payload = canonical_json(
        {
            "inventory_identity": inventory.inventory_identity,
            "schema_version": 1,
            "subject_identity": subject.subject_identity,
        }
    ) + b"\n"
    if manifest.exists():
        if not manifest.is_file() or manifest.read_bytes() != payload:
            raise AssessmentRunnerError(
                f"evidence_root is bound to a different or invalid scope: {root}"
            )
        return
    try:
        with manifest.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if not manifest.is_file() or manifest.read_bytes() != payload:
            raise AssessmentRunnerError(
                f"evidence_root was concurrently bound to another scope: {root}"
            )


def _inside_scope(location: str | Path, root: Path) -> Path | None:
    candidate = Path(location)
    if not candidate.is_absolute():
        return None
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    return resolved


def _task_scope_records(
    records: tuple[dict[str, Any], ...],
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    task: AssessmentTask,
    evidence_root: Path,
) -> tuple[dict[str, Any], ...]:
    matches = tuple(
        record
        for record in records
        if record["subject_identity"] == subject.subject_identity
        and record["inventory_identity"] == inventory.inventory_identity
        and record["task_identity"] == task.task_identity
        and _inside_scope(record["source_location"], evidence_root) is not None
    )
    if len(matches) > 1:
        raise AssessmentRunnerError(
            f"ambiguous baseline outcomes for task {task.task_id!r} "
            f"in evidence scope {evidence_root}"
        )
    return matches


def _validate_result(
    result: AssessmentResult,
    *,
    subject: AssessmentSubject,
    task: AssessmentTask,
) -> None:
    if not isinstance(result, AssessmentResult):
        raise AssessmentRunnerError("execution engine returned a non-canonical result")
    if result.subject_identity != subject.subject_identity:
        raise AssessmentRunnerError("execution result is bound to another subject")
    if result.task_identity != task.task_identity:
        raise AssessmentRunnerError("execution result is bound to another task")


def _execution_source(
    result: AssessmentResult,
    *,
    evidence_dir: Path,
) -> Path:
    log = result.provenance.get("log")
    name = log.get("name") if isinstance(log, Mapping) else None
    if not isinstance(name, str) or not name:
        raise AssessmentRunnerError("execution result lacks durable log location")
    location = (evidence_dir / name).resolve()
    try:
        location.relative_to(evidence_dir)
    except ValueError as error:
        raise AssessmentRunnerError(
            "execution result durable log escapes its task evidence directory"
        ) from error
    if not location.is_file():
        raise AssessmentRunnerError(
            f"execution result durable log does not exist: {location}"
        )
    return location


def _recovery_source(
    recovery: AssessmentRecovery,
    *,
    evidence_dir: Path,
) -> Path:
    location = recovery.source_location.resolve()
    try:
        location.relative_to(evidence_dir)
    except ValueError as error:
        raise AssessmentRunnerError(
            "recovered durable log escapes its task evidence directory"
        ) from error
    if not location.is_file():
        raise AssessmentRunnerError(
            f"recovered durable log does not exist: {location}"
        )
    return location


def _persist_result(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    task: AssessmentTask,
    result: AssessmentResult,
    source_location: Path,
    baseline_path: Path,
) -> None:
    evaluation = evaluate_task(task=task, result=result)
    measurement = measure_result(result=result, evaluation=evaluation)
    record = create_record(
        subject=subject,
        inventory=inventory,
        task=task,
        result=result,
        evaluation=evaluation,
        measurement=measurement,
        source_location=source_location,
    )
    append_record(record, baseline_path)


def _summary(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    evidence_root: Path,
    baseline_path: Path,
) -> AssessmentRunSummary:
    records = read_records(baseline_path)
    tasks: list[AssessmentTaskRunSummary] = []
    for entry in inventory.entries:
        task = entry.task
        matches = _task_scope_records(
            records,
            subject=subject,
            inventory=inventory,
            task=task,
            evidence_root=evidence_root,
        )
        if len(matches) != 1:
            raise AssessmentRunnerError(
                f"persisted outcome is missing for task {task.task_id!r}"
            )
        record = matches[0]
        tasks.append(
            AssessmentTaskRunSummary(
                task_id=record["task_id"],
                task_identity=record["task_identity"],
                run_id=record["run_id"],
                status="completed",
                outcome="pass" if record["task_success"] else "fail",
                baseline_record_identity=record["baseline_record_identity"],
                result_identity=record["result_identity"],
                failure_origin=record["failure_origin"],
            )
        )
    frozen = tuple(tasks)
    passed = sum(task.outcome == "pass" for task in frozen)
    return AssessmentRunSummary(
        subject_identity=subject.subject_identity,
        inventory_identity=inventory.inventory_identity,
        evidence_scope=str(evidence_root),
        task_total=len(frozen),
        pass_count=passed,
        fail_count=len(frozen) - passed,
        tasks=frozen,
    )


def run_v1_assessment(
    *,
    subject: AssessmentSubject | Mapping[str, Any],
    endpoint: str,
    evidence_root: str | Path,
    api_key: str | None = None,
    baseline_path: str | Path = DEFAULT_BASELINE_PATH,
    engine: AssessmentExecutionEngine | None = None,
) -> AssessmentRunSummary:
    """Run or resume all six V1 tasks and return persisted canonical outcomes."""
    bound_subject = _construct_subject(subject)
    try:
        target = AssessmentExecutionTarget(endpoint=endpoint, api_key=api_key)
    except AssessmentExecutionError as error:
        raise AssessmentRunnerError(
            f"execution target construction failed: {error}"
        ) from error
    inventory = v1_task_inventory()
    selected_engine = engine if engine is not None else _default_engine()
    if not isinstance(selected_engine, AssessmentExecutionEngine):
        raise AssessmentRunnerError(
            "engine must implement the AssessmentExecutionEngine boundary"
        )
    try:
        selected_engine.validate_target(subject=bound_subject, target=target)
    except Exception as error:
        raise AssessmentRunnerError(
            f"execution target validation failed: {error}"
        ) from error

    root = Path(evidence_root).resolve()
    if root.exists() and not root.is_dir():
        raise AssessmentRunnerError(f"evidence_root is not a directory: {root}")
    _bind_scope(root, subject=bound_subject, inventory=inventory)
    baseline = Path(baseline_path)

    for entry in inventory.entries:
        task = entry.task
        phase = "baseline lookup"
        try:
            records = read_records(baseline)
            existing = _task_scope_records(
                records,
                subject=bound_subject,
                inventory=inventory,
                task=task,
                evidence_root=root,
            )
            if existing:
                continue

            evidence_dir = (root / task.task_id).resolve()
            evidence_dir.mkdir(parents=True, exist_ok=True)
            phase = "durable recovery"
            recovery = selected_engine.recover_completed(
                subject=bound_subject,
                task=task,
                target=target,
                evidence_dir=evidence_dir,
            )
            if recovery is not None:
                result = recovery.result
                source_location = _recovery_source(
                    recovery,
                    evidence_dir=evidence_dir,
                )
            else:
                phase = "execution"
                result = selected_engine.execute(
                    subject=bound_subject,
                    task=task,
                    target=target,
                    evidence_dir=evidence_dir,
                )
                source_location = _execution_source(
                    result,
                    evidence_dir=evidence_dir,
                )

            phase = "scoring and persistence"
            _validate_result(result, subject=bound_subject, task=task)
            _persist_result(
                subject=bound_subject,
                inventory=inventory,
                task=task,
                result=result,
                source_location=source_location,
                baseline_path=baseline,
            )
        except Exception as error:
            if isinstance(error, AssessmentTaskRunError):
                raise
            raise AssessmentTaskRunError(task.task_id, phase, error) from error

    return _summary(
        subject=bound_subject,
        inventory=inventory,
        evidence_root=root,
        baseline_path=baseline,
    )
