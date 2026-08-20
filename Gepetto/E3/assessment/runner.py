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

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .baseline_store import (
    DEFAULT_BASELINE_PATH,
    REPOSITORY_ROOT,
    BaselineStoreError,
    create_run_records,
    replace_active_run,
    validate_run,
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
_CANDIDATE_ARTEFACT = ".assessment-v1-candidate.json"
_CANDIDATE_SCHEMA_VERSION = 1
_CANDIDATE_FIELDS = frozenset(
    {
        "assessment_run_identity",
        "evidence_scope",
        "inventory_identity",
        "records",
        "runtime_profile_id",
        "schema_version",
        "subject_identity",
    }
)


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
    runtime_profile_id: str
    assessment_run_identity: str
    evidence_scope: str
    task_total: int
    pass_count: int
    fail_count: int
    tasks: tuple[AssessmentTaskRunSummary, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "assessment_run_identity": self.assessment_run_identity,
            "evidence_scope": self.evidence_scope,
            "fail_count": self.fail_count,
            "inventory_identity": self.inventory_identity,
            "pass_count": self.pass_count,
            "runtime_profile_id": self.runtime_profile_id,
            "subject_identity": self.subject_identity,
            "task_total": self.task_total,
            "tasks": [task.to_dict() for task in self.tasks],
        }

    def render_human(self) -> str:
        outcomes = ", ".join(
            f"{task.task_id}={task.outcome.upper()}" for task in self.tasks
        )
        return (
            f"Assessment V1 candidate slot={self.runtime_profile_id} "
            f"subject={self.subject_identity} run={self.assessment_run_identity} "
            f"inventory={self.inventory_identity} scope={self.evidence_scope} "
            f"tasks={self.task_total} pass={self.pass_count} fail={self.fail_count} "
            f"| {outcomes}"
        )


@dataclass(frozen=True, slots=True)
class AssessmentSelectionSummary:
    """Outcome of one explicit Canonical Review selection."""

    runtime_profile_id: str
    subject_identity: str
    assessment_run_identity: str
    evidence_scope: str
    baseline_path: str
    record_total: int
    changed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "assessment_run_identity": self.assessment_run_identity,
            "baseline_path": self.baseline_path,
            "changed": self.changed,
            "evidence_scope": self.evidence_scope,
            "record_total": self.record_total,
            "runtime_profile_id": self.runtime_profile_id,
            "subject_identity": self.subject_identity,
        }

    def render_human(self) -> str:
        state = "selected" if self.changed else "already selected"
        return (
            f"Assessment V1 {state} slot={self.runtime_profile_id} "
            f"run={self.assessment_run_identity} records={self.record_total} "
            f"baseline={self.baseline_path}"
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
    except FileExistsError as error:
        if not manifest.is_file() or manifest.read_bytes() != payload:
            raise AssessmentRunnerError(
                f"evidence_root was concurrently bound to another scope: {root}"
            ) from error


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


def _candidate_payload(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    evidence_root: Path,
    records: tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    return {
        "assessment_run_identity": records[0]["assessment_run_identity"],
        "evidence_scope": str(evidence_root),
        "inventory_identity": inventory.inventory_identity,
        "records": list(records),
        "runtime_profile_id": subject.runtime_profile_id,
        "schema_version": _CANDIDATE_SCHEMA_VERSION,
        "subject_identity": subject.subject_identity,
    }


def _write_candidate(root: Path, payload: Mapping[str, Any]) -> None:
    """Persist the candidate run inside its own evidence scope, atomically."""
    body = canonical_json(payload) + bytes([10])
    artefact = root / _CANDIDATE_ARTEFACT
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=root, prefix=f".{_CANDIDATE_ARTEFACT}.", delete=False
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(body)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, artefact)
    finally:
        if temporary_name is not None and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def read_candidate(evidence_root: str | Path) -> dict[str, Any]:
    """Read the candidate run persisted in one evidence scope."""
    artefact = Path(evidence_root).resolve() / _CANDIDATE_ARTEFACT
    if not artefact.is_file():
        raise AssessmentRunnerError(
            f"evidence scope holds no completed candidate run: {artefact}"
        )
    try:
        payload = json.loads(artefact.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise AssessmentRunnerError(
            f"candidate run artefact cannot be read: {artefact}: {error}"
        ) from error
    if not isinstance(payload, Mapping) or set(payload) != _CANDIDATE_FIELDS:
        missing = sorted(_CANDIDATE_FIELDS - set(payload or ()))
        unknown = sorted(set(payload or ()) - _CANDIDATE_FIELDS)
        raise AssessmentRunnerError(
            f"candidate run artefact fields do not match the candidate contract; "
            f"missing={missing}, unknown={unknown}: {artefact}"
        )
    if payload["schema_version"] != _CANDIDATE_SCHEMA_VERSION:
        raise AssessmentRunnerError(
            f"unsupported candidate schema version: {artefact}"
        )
    if not isinstance(payload["records"], list):
        raise AssessmentRunnerError(f"candidate records must be a list: {artefact}")
    return dict(payload)


def _candidate_source(record: Mapping[str, Any], *, scope: Path) -> Path:
    """Resolve one candidate record's durable log inside its own evidence scope."""
    raw = Path(record["source_location"])
    location = raw if raw.is_absolute() else scope / raw
    resolved = location.resolve()
    try:
        resolved.relative_to(scope)
    except ValueError as error:
        raise AssessmentRunnerError(
            f"candidate evidence escapes its evidence scope: {raw}"
        ) from error
    if resolved.is_dir():
        logs = sorted(item for item in resolved.iterdir() if item.is_file())
        if len(logs) != 1:
            raise AssessmentRunnerError(
                f"candidate evidence directory must hold exactly one log: {resolved}"
            )
        resolved = logs[0]
    if not resolved.is_file():
        raise AssessmentRunnerError(f"candidate evidence does not exist: {resolved}")
    digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
    if f"sha256:{digest}" != record["log_identity"]:
        raise AssessmentRunnerError(
            f"candidate evidence {resolved} hashes to sha256:{digest}, "
            f"not the recorded {record['log_identity']}"
        )
    return resolved


def _summary(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    evidence_root: Path,
    records: tuple[dict[str, Any], ...],
) -> AssessmentRunSummary:
    tasks = tuple(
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
        for record in records
    )
    passed = sum(task.outcome == "pass" for task in tasks)
    return AssessmentRunSummary(
        subject_identity=subject.subject_identity,
        inventory_identity=inventory.inventory_identity,
        runtime_profile_id=subject.runtime_profile_id,
        assessment_run_identity=records[0]["assessment_run_identity"],
        evidence_scope=str(evidence_root),
        task_total=len(tasks),
        pass_count=passed,
        fail_count=len(tasks) - passed,
        tasks=tasks,
    )


def run_v1_assessment(
    *,
    subject: AssessmentSubject | Mapping[str, Any],
    endpoint: str,
    evidence_root: str | Path,
    api_key: str | None = None,
    engine: AssessmentExecutionEngine | None = None,
) -> AssessmentRunSummary:
    """Run or resume all six V1 tasks and persist one candidate run.

    The active baseline is never written here. A completed scope is a candidate
    until Canonical Review selects it through `select_v1_assessment`; durable
    Inspect logs inside the scope remain the recovery authority for a resume.
    """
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
        target = selected_engine.preflight_target(
            subject=bound_subject,
            target=target,
        )
        if not isinstance(target, AssessmentExecutionTarget):
            raise AssessmentExecutionError(
                "execution preflight returned a non-canonical target"
            )
    except Exception as error:
        raise AssessmentRunnerError(
            f"execution target preflight failed: {error}"
        ) from error

    root = Path(evidence_root).resolve()
    if root.exists() and not root.is_dir():
        raise AssessmentRunnerError(f"evidence_root is not a directory: {root}")
    _bind_scope(root, subject=bound_subject, inventory=inventory)

    outcomes: dict[str, dict[str, Any]] = {}
    for entry in inventory.entries:
        task = entry.task
        phase = "durable recovery"
        try:
            evidence_dir = (root / task.task_id).resolve()
            evidence_dir.mkdir(parents=True, exist_ok=True)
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

            phase = "scoring"
            _validate_result(result, subject=bound_subject, task=task)
            evaluation = evaluate_task(task=task, result=result)
            outcomes[task.task_identity] = {
                "result": result,
                "evaluation": evaluation,
                "measurement": measure_result(result=result, evaluation=evaluation),
                "source_location": source_location,
            }
        except Exception as error:
            if isinstance(error, AssessmentTaskRunError):
                raise
            raise AssessmentTaskRunError(task.task_id, phase, error) from error

    try:
        records = create_run_records(
            subject=bound_subject,
            inventory=inventory,
            outcomes=outcomes,
        )
        _write_candidate(
            root,
            _candidate_payload(
                subject=bound_subject,
                inventory=inventory,
                evidence_root=root,
                records=records,
            ),
        )
    except Exception as error:
        raise AssessmentRunnerError(
            f"the completed candidate run could not be persisted: {error}"
        ) from error

    return _summary(
        subject=bound_subject,
        inventory=inventory,
        evidence_root=root,
        records=records,
    )


def select_v1_assessment(
    *,
    evidence_root: str | Path,
    baseline_path: str | Path = DEFAULT_BASELINE_PATH,
    repository_root: str | Path = REPOSITORY_ROOT,
) -> AssessmentSelectionSummary:
    """Apply one explicit Canonical Review selection to the active baseline.

    This never compares candidates and never picks a newest or best run: the
    caller has already decided, and this only proves that decision is internally
    consistent and applies it atomically to the candidate's own profile slot.

    Everything is proven before the baseline is touched: the candidate's own
    top-level metadata must agree with its records, its declared scope must be
    the scope being selected, and every record's durable log must live inside
    that scope and still hash to its recorded identity. Selected locations are
    then normalized to repository-relative paths so active truth stays
    self-contained.
    """
    root = Path(evidence_root).resolve()
    repository = Path(repository_root).resolve()
    candidate = read_candidate(root)
    inventory = v1_task_inventory()
    try:
        records = validate_run(candidate["records"], inventory=inventory)
    except BaselineStoreError as error:
        raise AssessmentRunnerError(
            f"candidate run cannot be selected: {error}"
        ) from error
    if candidate["inventory_identity"] != inventory.inventory_identity:
        raise AssessmentRunnerError("candidate run is bound to another task inventory")
    for field in (
        "runtime_profile_id",
        "subject_identity",
        "inventory_identity",
        "assessment_run_identity",
    ):
        if candidate[field] != records[0][field]:
            raise AssessmentRunnerError(
                f"candidate {field} disagrees with its own records: "
                f"{candidate[field]!r} declared, {records[0][field]!r} recorded"
            )
    if Path(candidate["evidence_scope"]).resolve() != root:
        raise AssessmentRunnerError(
            f"candidate declares evidence scope {candidate['evidence_scope']}, "
            f"which is not the scope being selected: {root}"
        )

    normalized: list[dict[str, Any]] = []
    for record in records:
        source = _candidate_source(record, scope=root)
        try:
            durable = source.relative_to(repository)
        except ValueError as error:
            raise AssessmentRunnerError(
                f"selected evidence must live inside the repository so active "
                f"truth stays self-contained: {source}"
            ) from error
        normalized.append({**record, "source_location": str(durable)})

    baseline = Path(baseline_path)
    try:
        replaced = replace_active_run(normalized, baseline, inventory=inventory)
    except BaselineStoreError as error:
        raise AssessmentRunnerError(
            f"candidate run cannot be selected: {error}"
        ) from error
    return AssessmentSelectionSummary(
        runtime_profile_id=records[0]["runtime_profile_id"],
        subject_identity=records[0]["subject_identity"],
        assessment_run_identity=records[0]["assessment_run_identity"],
        evidence_scope=str(root),
        baseline_path=str(baseline),
        record_total=len(normalized),
        changed=replaced,
    )
