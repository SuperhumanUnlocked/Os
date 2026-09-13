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
from types import SimpleNamespace
from typing import Any, Mapping

from .baseline_store import (
    DEFAULT_BASELINE_PATH,
    REPOSITORY_ROOT,
    BaselineStoreError,
    create_run_records,
    replace_active_run,
    validate_draw,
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
from .inventory import (
    INVENTORY_VERSION,
    TaskClassification,
    V1TaskInventory,
    private_task_entries,
    v2_task_inventory,
)
from .observation import (
    AssessmentObservationError,
    ProvenanceVerdict,
    constitute_subject,
    evaluate_provenance,
    observe_container,
    observe_container_with_retry,
    run_binding_for,
    run_window,
    scratch_directory,
    validate_pre_observation,
)
from .records import TestDepthDecision, derive_test_depth, scratch_dir_name_for
from .rollup import DrawOutcomes, DrawTaskOutcome, rollup_from_run
from .scoring import evaluate_task, measure_result

_SCOPE_MANIFEST = ".assessment-v1-scope.json"
_CANDIDATE_ARTEFACT = ".assessment-v1-candidate.json"
# Version 2 (BL-134 AP-8/1). A run now covers a MIXED matrix while the V1
# baseline store still holds only the six private tasks, so one identity can
# no longer describe both. `inventory_identity` stays what it always was --
# the inventory the RECORDS bind to, which is what selection validates --
# and `run_inventory_identity` says which matrix actually ran in this scope.
# A v1 artefact is refused rather than reinterpreted: it cannot answer the
# second question, and guessing an answer for it would be a fabrication in
# the artefact selection trusts.
_CANDIDATE_SCHEMA_VERSION = 2
_CANDIDATE_FIELDS = frozenset(
    {
        "assessment_run_identity",
        "evidence_scope",
        "inventory_identity",
        "records",
        "run_inventory_identity",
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
class AssessmentCatalogTaskSummary:
    """Outcome for one STANDARDIZED task: upstream metrics, and no verdict.

    Deliberately NOT an `AssessmentTaskRunSummary`. That one carries
    `outcome` (pass/fail) and `baseline_record_identity`, and a catalog task has
    neither: its numbers come from the upstream scorer, and Gepetto's V1
    baseline store never sees it. Folding the two shapes together would put an
    upstream accuracy in the same column as a Gepetto pass/fail verdict, which
    is the exact authority mixing this slice separates.
    """

    task_id: str
    task_identity: str
    run_id: str
    status: str
    result_identity: str
    log_identity: str
    metrics: Mapping[str, Any]
    primary_metric: Any
    n_samples: Any
    n_capped: Any
    source_location: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "log_identity": self.log_identity,
            "metrics": json.loads(canonical_json(self.metrics)),
            "n_capped": self.n_capped,
            "n_samples": self.n_samples,
            "primary_metric": json.loads(canonical_json(self.primary_metric)),
            "result_identity": self.result_identity,
            "run_id": self.run_id,
            "source_location": self.source_location,
            "status": self.status,
            "task_id": self.task_id,
            "task_identity": self.task_identity,
        }


@dataclass(frozen=True, slots=True)
class AssessmentRunSummary:
    """Deterministic machine and compact human view of persisted scope outcomes.

    `provider_max_model_len` IS REPORTED HERE ON PURPOSE (BL-134 AP-10-P). It is
    the qualification's `context_max_technical`, and this run is the only place
    it is ever known: `_preflight` reads it off the live endpoint's own
    /v1/models and cross-checks it against the subject's declared launch
    parameters, and before this the bound target was dropped on the floor the
    moment the last task finished. A record needs the number and refuses to
    default one, so if the run does not hand it over the only remaining way to
    fill the field is for somebody to type in what they believe the runtime was
    serving. `None` means the engine bound no length -- reported as the absence
    it is, never as a zero and never as a guess.
    """

    subject_identity: str
    inventory_identity: str
    runtime_profile_id: str
    assessment_run_identity: str
    evidence_scope: str
    task_total: int
    pass_count: int
    fail_count: int
    tasks: tuple[AssessmentTaskRunSummary, ...]
    run_inventory_identity: str = ""
    catalog_tasks: tuple[AssessmentCatalogTaskSummary, ...] = ()
    provider_max_model_len: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "assessment_run_identity": self.assessment_run_identity,
            "catalog_tasks": [task.to_dict() for task in self.catalog_tasks],
            "evidence_scope": self.evidence_scope,
            "fail_count": self.fail_count,
            "inventory_identity": self.inventory_identity,
            "pass_count": self.pass_count,
            "provider_max_model_len": self.provider_max_model_len,
            "run_inventory_identity": self.run_inventory_identity,
            "runtime_profile_id": self.runtime_profile_id,
            "subject_identity": self.subject_identity,
            "task_total": self.task_total,
            "tasks": [task.to_dict() for task in self.tasks],
        }

    def render_human(self) -> str:
        outcomes = ", ".join(
            f"{task.task_id}={task.outcome.upper()}" for task in self.tasks
        )
        # Catalog tasks are printed separately and without a verdict, because
        # they do not have one: an upstream metric is a number, not a pass.
        catalog = ", ".join(
            f"{task.task_id}={task.status}" for task in self.catalog_tasks
        )
        line = (
            f"Assessment V1 candidate slot={self.runtime_profile_id} "
            f"subject={self.subject_identity} run={self.assessment_run_identity} "
            f"inventory={self.inventory_identity} scope={self.evidence_scope} "
            f"tasks={self.task_total} pass={self.pass_count} fail={self.fail_count} "
            f"max_model_len={self.provider_max_model_len} "
            f"| {outcomes}"
        )
        if catalog:
            line += f" || catalog({len(self.catalog_tasks)}): {catalog}"
        return line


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


# ---------------------------------------------------------------------------
# BL-134 AP-8/1 -- mixed dispatch
# ---------------------------------------------------------------------------
#
# One matrix, two authorities. A PRIVATE task is executed by the V1 engine and
# judged by `scoring.evaluate_task`, which is Gepetto-private scoring authority
# and knows exactly six task ids. A STANDARDIZED task is executed by the catalog
# engine and reported with the UPSTREAM scorer's own metrics; it never reaches
# `evaluate_task`, and `_SCORERS` is not widened to make room for it.
#
# Both halves of the split matter. Routing only the engine would still funnel a
# catalog result into `evaluate_task`, where it would fail closed on a missing
# scorer -- which is a refusal, not a measurement. Routing only the result path
# would run a catalog dataset through the V1 engine, which cannot construct it.

DISPATCH_PRIVATE = "private"
DISPATCH_CATALOG = "catalog"


def _dispatch_path(entry: Any) -> str:
    """Which engine and which result path one entry takes. No default branch.

    `is`, not `==`, and no `else` that guesses: a classification this function
    has never been taught is refused. The alternative -- treating an unknown
    classification as private -- would hand an unvetted task to Gepetto's own
    scoring authority, which is the one direction that must never happen by
    accident.
    """
    classification = getattr(entry, "classification", None)
    if classification is TaskClassification.PRIVATE:
        return DISPATCH_PRIVATE
    if classification is TaskClassification.STANDARDIZED:
        return DISPATCH_CATALOG
    raise AssessmentRunnerError(
        f"no dispatch path for task classification {classification!r}; "
        "the runner refuses rather than defaulting to Gepetto-private scoring"
    )


def v1_store_inventory() -> V1TaskInventory:
    """The private-only inventory the V1 BASELINE STORE binds to.

    Built here and not handed out by `inventory.py`, on purpose. It is not a
    second inventory authority -- it is the store's view of the one inventory,
    and it exists because `validate_run` means "exactly one record per entry"
    and the V1 store's entries are, and remain, the six private tasks. Its
    identity is byte-identical to the retired `v1_task_inventory()`, so every
    record already in `assessment_baseline_v1.jsonl` keeps validating.
    """
    return V1TaskInventory.create(
        version=INVENTORY_VERSION, entries=private_task_entries()
    )


def _catalog_outcome(
    *,
    task: AssessmentTask,
    result: AssessmentResult,
    source_location: Path,
) -> AssessmentCatalogTaskSummary:
    """Map one catalog result through the UPSTREAM numbers it already carries.

    Fail-closed in the same spirit as `_SCORERS`: a result that carries no
    upstream `metrics` block is refused rather than reported as an empty
    success. There is no Gepetto scorer standing behind these numbers, so the
    absence of the upstream ones leaves nothing to report at all.
    """
    observation = result.observation
    if not isinstance(observation, Mapping) or "metrics" not in observation:
        raise AssessmentRunnerError(
            f"catalog result for {task.task_id!r} carries no upstream metrics; "
            "a standardized task is reported from its own scorer or not at all"
        )
    log = result.provenance.get("log")
    if not isinstance(log, Mapping) or not log.get("identity"):
        raise AssessmentRunnerError(
            f"catalog result for {task.task_id!r} carries no durable log identity"
        )
    return AssessmentCatalogTaskSummary(
        task_id=task.task_id,
        task_identity=task.task_identity,
        run_id=result.run_id,
        status=str(observation.get("status", "unknown")),
        result_identity=result.result_identity,
        log_identity=str(log["identity"]),
        metrics=observation["metrics"],
        primary_metric=observation.get("primary_metric"),
        n_samples=observation.get("n_samples"),
        n_capped=observation.get("n_capped"),
        source_location=str(source_location),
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
    run_inventory: V1TaskInventory,
    evidence_root: Path,
    records: tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    return {
        "assessment_run_identity": records[0]["assessment_run_identity"],
        "evidence_scope": str(evidence_root),
        "inventory_identity": inventory.inventory_identity,
        "records": list(records),
        "run_inventory_identity": run_inventory.inventory_identity,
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


def read_draw(evidence_root: str | Path) -> DrawOutcomes:
    """Read one evidence scope as a DRAW: a completed run that may cast votes.

    BL-134 AP-11-V WO-21. VALID and COMPLETED are not this function's opinion.
    They are the two answers the package already gives:

      * COMPLETED is `read_candidate`'s -- the scope holds the candidate
        artefact, whole, at the schema version this runner writes. Its own
        refusal says exactly that: "evidence scope holds no completed candidate
        run". A scope still being executed has no such artefact and votes on
        nothing.
      * VALID is `validate_draw`'s -- every record is a V1 baseline record with
        its own identity recomputed, the records are ONE run of one subject, and
        `assessment_run_identity` is derived from the records rather than
        trusted, so two runs cannot be spliced into a second opinion.

    Then the candidate's own top-level metadata must agree with its records, the
    same four fields `select_v1_assessment` proves before it touches the active
    baseline.

    THE DECLARED `evidence_scope` IS NOT REQUIRED TO BE THE DIRECTORY READ. A
    draw is evidence, and evidence gets preserved somewhere other than the
    scratch directory it was produced in; refusing a moved draw would discard a
    measured vote over a path. Selection still demands the match, because
    `select_v1_assessment` is where a scope becomes active truth and that is the
    right place to insist on it.

    THE DURABLE LOGS ARE NOT RE-HASHED HERE, for the same reason: a preserved
    draw may travel without them. `_candidate_source` stays selection's gate on
    the run whose numbers are being adopted; a draw contributes no numbers.

    Only pass/fail and the task definition each vote was cast against come out.
    Every measured number stays behind in the scope it was measured in.
    """
    payload = read_candidate(evidence_root)
    try:
        records = validate_draw(payload["records"])
    except BaselineStoreError as error:
        raise AssessmentRunnerError(f"evidence scope is not a valid draw: {error}") from error
    for field in (
        "runtime_profile_id",
        "subject_identity",
        "inventory_identity",
        "assessment_run_identity",
    ):
        if payload[field] != records[0][field]:
            raise AssessmentRunnerError(
                f"draw {field} disagrees with its own records: "
                f"{payload[field]!r} declared, {records[0][field]!r} recorded"
            )
    return DrawOutcomes(
        draw_id=records[0]["assessment_run_identity"],
        subject_identity=records[0]["subject_identity"],
        outcomes=tuple(
            DrawTaskOutcome(
                task_id=record["task_id"],
                task_identity=record["task_identity"],
                passed=bool(record["task_success"]),
            )
            for record in records
        ),
    )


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
    run_inventory: V1TaskInventory,
    evidence_root: Path,
    records: tuple[dict[str, Any], ...],
    target: AssessmentExecutionTarget,
    catalog_tasks: tuple[AssessmentCatalogTaskSummary, ...] = (),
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
        run_inventory_identity=run_inventory.inventory_identity,
        catalog_tasks=catalog_tasks,
        provider_max_model_len=target.provider_max_model_len,
    )


def _preflight(
    engine: Any,
    *,
    label: str,
    subject: AssessmentSubject,
    target: AssessmentExecutionTarget,
) -> AssessmentExecutionTarget:
    if not isinstance(engine, AssessmentExecutionEngine):
        raise AssessmentRunnerError(
            f"{label} must implement the AssessmentExecutionEngine boundary"
        )
    try:
        bound = engine.preflight_target(subject=subject, target=target)
        if not isinstance(bound, AssessmentExecutionTarget):
            raise AssessmentExecutionError(
                "execution preflight returned a non-canonical target"
            )
    except Exception as error:
        raise AssessmentRunnerError(
            f"{label} target preflight failed: {error}"
        ) from error
    return bound


def run_assessment(
    *,
    subject: AssessmentSubject | Mapping[str, Any],
    endpoint: str,
    evidence_root: str | Path,
    api_key: str | None = None,
    engine: AssessmentExecutionEngine | None = None,
    catalog_engine: AssessmentExecutionEngine | None = None,
    inventory: V1TaskInventory | None = None,
) -> AssessmentRunSummary:
    """Run or resume one complete inventory and persist one candidate run.

    THE NAME IS NOW NARROWER THAN THE FUNCTION. Since AP-8/1 this drives a mixed
    matrix, not "the six V1 tasks"; renaming it is explicitly out of this slice's
    scope, so the name is reported rather than changed.

    Each entry is dispatched on its `classification` -- PRIVATE through the V1
    engine and Gepetto's own scorers, STANDARDIZED through the catalog engine and
    the upstream scorer's metrics. Only the private outcomes reach the V1
    baseline store, which still means exactly one record per private entry.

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

    run_inventory = inventory if inventory is not None else v2_task_inventory()
    if not isinstance(run_inventory, V1TaskInventory):
        raise AssessmentRunnerError("inventory must be a V1TaskInventory")
    paths = {entry.task.task_id: _dispatch_path(entry) for entry in run_inventory.entries}
    store_inventory = v1_store_inventory()

    selected_engine = engine if engine is not None else _default_engine()
    target = _preflight(
        selected_engine, label="engine", subject=bound_subject, target=target
    )
    catalog_target: AssessmentExecutionTarget | None = None
    if DISPATCH_CATALOG in paths.values():
        if catalog_engine is None:
            standardized = sorted(
                task_id for task_id, path in paths.items() if path == DISPATCH_CATALOG
            )
            raise AssessmentRunnerError(
                f"the inventory admits standardized tasks {standardized} but no "
                "catalog engine was supplied; the runner will not route them "
                "through the V1 engine"
            )
        catalog_target = _preflight(
            catalog_engine,
            label="catalog engine",
            subject=bound_subject,
            target=AssessmentExecutionTarget(endpoint=endpoint, api_key=api_key),
        )

    root = Path(evidence_root).resolve()
    if root.exists() and not root.is_dir():
        raise AssessmentRunnerError(f"evidence_root is not a directory: {root}")
    _bind_scope(root, subject=bound_subject, inventory=run_inventory)

    outcomes: dict[str, dict[str, Any]] = {}
    catalog_tasks: list[AssessmentCatalogTaskSummary] = []
    for entry in run_inventory.entries:
        task = entry.task
        path = paths[task.task_id]
        private = path == DISPATCH_PRIVATE
        task_engine = selected_engine if private else catalog_engine
        task_target = target if private else catalog_target
        phase = "durable recovery"
        try:
            evidence_dir = (root / task.task_id).resolve()
            evidence_dir.mkdir(parents=True, exist_ok=True)
            recovery = task_engine.recover_completed(
                subject=bound_subject,
                task=task,
                target=task_target,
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
                result = task_engine.execute(
                    subject=bound_subject,
                    task=task,
                    target=task_target,
                    evidence_dir=evidence_dir,
                )
                source_location = _execution_source(
                    result,
                    evidence_dir=evidence_dir,
                )

            phase = "scoring"
            _validate_result(result, subject=bound_subject, task=task)
            if private:
                evaluation = evaluate_task(task=task, result=result)
                outcomes[task.task_identity] = {
                    "result": result,
                    "evaluation": evaluation,
                    "measurement": measure_result(
                        result=result, evaluation=evaluation
                    ),
                    "source_location": source_location,
                }
            else:
                catalog_tasks.append(
                    _catalog_outcome(
                        task=task,
                        result=result,
                        source_location=source_location,
                    )
                )
        except Exception as error:
            if isinstance(error, AssessmentTaskRunError):
                raise
            raise AssessmentTaskRunError(task.task_id, phase, error) from error

    try:
        records = create_run_records(
            subject=bound_subject,
            inventory=store_inventory,
            outcomes=outcomes,
        )
        _write_candidate(
            root,
            _candidate_payload(
                subject=bound_subject,
                inventory=store_inventory,
                run_inventory=run_inventory,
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
        inventory=store_inventory,
        run_inventory=run_inventory,
        evidence_root=root,
        records=records,
        # The ENGINE's bound target, not the catalog engine's. The V1 engine is
        # the one whose endpoint produced the private outcomes this run is
        # qualified on; both preflight the same endpoint, so a divergence between
        # them would be a fact worth knowing rather than a number to average.
        target=target,
        catalog_tasks=tuple(catalog_tasks),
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
    # The V1 store's own inventory, not the run's. Selection applies the six
    # private records to the baseline; the catalog half of a mixed run has no
    # record here to select.
    inventory = v1_store_inventory()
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


# ---------------------------------------------------------------------------
# BL-134 AP-8/2 -- observation binding, run ordering, rollup
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RunDepthDecision:
    """How deep to go, or that there is no depth question to answer.

    `derive_test_depth` RAISES on an unchanged subject, and rightly so: asking
    how deep to re-test something that did not change is a malformed question.
    But re-running an unchanged subject is a perfectly ordinary thing to do --
    a repeat for variance, a re-run after an inconclusive one -- so the runner
    answers that question itself instead of letting an exception escape as if
    the caller had made a mistake.
    """

    repeat_run: bool
    depth: TestDepthDecision | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "depth": self.depth.to_dict() if self.depth is not None else None,
            "reason": self.reason,
            "repeat_run": self.repeat_run,
        }


def resolve_run_depth(
    previous: AssessmentSubject | None,
    subject: AssessmentSubject,
    *,
    affects: Mapping[str, tuple[str, ...]] | None = None,
) -> RunDepthDecision:
    """Subject equality is settled HERE, before `derive_test_depth` is asked."""
    if not isinstance(subject, AssessmentSubject):
        raise AssessmentRunnerError("run depth needs an AssessmentSubject")
    if previous is not None and not isinstance(previous, AssessmentSubject):
        raise AssessmentRunnerError("run depth needs an AssessmentSubject")
    if (
        previous is not None
        and previous.subject_identity == subject.subject_identity
    ):
        return RunDepthDecision(
            True,
            None,
            "subject_identity is unchanged: this is a repeat run of the same "
            "subject, not a depth question",
        )
    keywords = {} if affects is None else {"affects": affects}
    decision = derive_test_depth(previous, subject, **keywords)
    return RunDepthDecision(False, decision, decision.reason)


@dataclass(frozen=True, slots=True)
class ObservedRunSummary:
    """One completed run, with what produced it and what may be qualified.

    `dimension_outcomes` is EMPTY whenever provenance is not confirmed, and that
    is the whole point of this shape: there is no field a caller can read to get
    "the outcomes anyway". Blocked is not a weaker pass, and the only way to
    express it here is to have nothing to hand over.
    """

    subject: AssessmentSubject
    provenance: ProvenanceVerdict
    run_id: str
    scratch_dir_name: str
    scratch_directory: str
    run: AssessmentRunSummary | None
    depth: RunDepthDecision
    dimension_outcomes: tuple[Any, ...] = ()

    @property
    def qualifiable(self) -> bool:
        """One accessor, and it is the provenance verdict's own answer."""
        return self.provenance.qualifiable

    def to_dict(self) -> dict[str, Any]:
        return {
            "depth": self.depth.to_dict(),
            "dimension_outcomes": [
                outcome.to_dict() for outcome in self.dimension_outcomes
            ],
            "provenance": self.provenance.to_dict(),
            "qualifiable": self.qualifiable,
            "run": self.run.to_dict() if self.run is not None else None,
            "run_id": self.run_id,
            "scratch_dir_name": self.scratch_dir_name,
            "scratch_directory": self.scratch_directory,
            "subject_identity": self.subject.subject_identity,
        }


def run_observed_assessment(
    *,
    descriptor: Mapping[str, Any],
    endpoint: str,
    agent_url: str,
    workload_name: str,
    scratch_root: str | Path,
    started_at: str,
    api_key: str | None = None,
    engine: AssessmentExecutionEngine | None = None,
    catalog_engine: AssessmentExecutionEngine | None = None,
    inventory: V1TaskInventory | None = None,
    previous_subject: AssessmentSubject | None = None,
    affects: Mapping[str, tuple[str, ...]] | None = None,
    observer: Any = None,
    window_tolerance_seconds: float = 300.0,
) -> ObservedRunSummary:
    """The binding order, in the one order it is allowed to happen in.

        descriptor + pre-run observation
          -> validate (observed inside the run window; endpoint belongs to the
             observed workload)
          -> AssessmentSubject.create(container_identity=observation.image_id)
          -> preflight / execute
          -> post-run observation (one automatic retry on transport failure,
             taken BEFORE any verdict exists)

    THE SUBJECT IS CONSTITUTED AFTER THE OBSERVATION. The descriptor is
    intention and can never overwrite what was observed; that is why it is
    refused outright if it tries to name a container identity.

    The post-run observation is read before anything is rolled up, so a run
    whose provenance cannot be confirmed never reaches the point of having
    outcomes to be tempted by.
    """
    read = observer or observe_container
    read_again = observe_container_with_retry if observer is None else observer
    run_id = run_binding_for(subject_or_descriptor=descriptor, started_at=started_at)
    name = scratch_dir_name_for(run_id)
    if name is None:
        raise AssessmentRunnerError(
            f"run id {run_id!r} yields no scratch directory name"
        )
    window_start, window_end = run_window(
        started_at=started_at, tolerance_seconds=window_tolerance_seconds
    )

    try:
        pre = validate_pre_observation(
            read(
                agent_url=agent_url,
                workload_name=workload_name,
                target_endpoint=endpoint,
                run_binding=run_id,
            ),
            endpoint=endpoint,
            run_binding=run_id,
            window_start=window_start,
            window_end=window_end,
        )
        subject = constitute_subject(descriptor, pre)
    except AssessmentObservationError as error:
        raise AssessmentRunnerError(
            f"the subject could not be constituted from an observation: {error}"
        ) from error

    depth = resolve_run_depth(previous_subject, subject, affects=affects)
    scratch = scratch_directory(scratch_root, run_id)

    run_summary: AssessmentRunSummary | None = None
    try:
        run_summary = run_assessment(
            subject=subject,
            endpoint=endpoint,
            evidence_root=scratch,
            api_key=api_key,
            engine=engine,
            catalog_engine=catalog_engine,
            inventory=inventory,
        )
    finally:
        # Read even when the run raised: what was running is a fact about the
        # attempt, and losing it because the attempt failed is how a failure
        # becomes unexplainable.
        try:
            post = read_again(
                agent_url=agent_url,
                workload_name=workload_name,
                target_endpoint=endpoint,
                run_binding=run_id,
            )
        except AssessmentObservationError:
            post = None

    try:
        provenance = evaluate_provenance(pre, post)
    except AssessmentObservationError as error:
        raise AssessmentRunnerError(f"provenance could not be evaluated: {error}") from error

    outcomes: tuple[Any, ...] = ()
    if provenance.qualifiable and run_summary is not None:
        outcomes = _run_rollup(run_summary, inventory=inventory, scratch=scratch)

    return ObservedRunSummary(
        subject=subject,
        provenance=provenance,
        run_id=run_id,
        scratch_dir_name=name,
        scratch_directory=str(scratch),
        run=run_summary,
        depth=depth,
        dimension_outcomes=outcomes,
    )


def _run_rollup(
    summary: AssessmentRunSummary,
    *,
    inventory: V1TaskInventory | None,
    scratch: Path,
) -> tuple[Any, ...]:
    """Roll one completed run up, reading its own recorded outcomes back."""
    matrix = inventory if inventory is not None else v2_task_inventory()
    entries = {entry.task.task_id: entry for entry in matrix.entries}
    candidate = read_candidate(scratch)
    evaluations = {}
    measurements = {}
    for record in candidate["records"]:
        evaluations[record["task_id"]] = _RecordedEvaluation(record["failure_origin"])
        measurements[record["task_id"]] = _RecordedMeasurement(record)
    try:
        return rollup_from_run(
            entries=entries,
            evaluations=evaluations,
            measurements=measurements,
            catalog_summaries=summary.catalog_tasks,
        )
    except ValueError as error:
        raise AssessmentRunnerError(f"the run could not be rolled up: {error}") from error


@dataclass(frozen=True, slots=True)
class _RecordedEvaluation:
    """The one field the rollup reads back off a persisted record."""

    origin: str | None

    @property
    def failure_origin(self) -> Any:
        return SimpleNamespace(value=self.origin) if self.origin else None


@dataclass(frozen=True, slots=True)
class _RecordedMeasurement:
    """A persisted baseline record, read back through the rollup's field names."""

    record: Mapping[str, Any]

    @property
    def task_success(self) -> bool:
        return bool(self.record["task_success"])

    @property
    def output_tokens(self) -> Any:
        return self.record["output_tokens"]

    @property
    def working_time_seconds(self) -> Any:
        return self.record["working_time_seconds"]

    @property
    def ttcr_seconds(self) -> Any:
        return self.record["ttcr_seconds"]
