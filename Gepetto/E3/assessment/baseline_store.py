# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Baseline JSON Store"
# DocType: "Code"
# CodeType: "Store"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentBaselineStore"
# FilePath: "Gepetto/E3/assessment/baseline_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Canonical append-only JSONL boundary for version-bound Assessment facts."
# DocID: "bl052-assessment-baseline-store-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentContracts", "Gepetto.E3.AssessmentMeasurementRecords"]
# DependsOn: []
# ---

"""Canonical append-only JSONL storage for Assessment baseline facts."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    canonical_json,
)
from .inventory import V1TaskInventory
from .records import (
    EvaluationStatus,
    MeasurementObservation,
    TaskEvaluation,
    assessment_run_identity,
)

BASELINE_SCHEMA_VERSION = 2
_PACKAGE_ROOT = Path(__file__).resolve().parent
DEFAULT_BASELINE_PATH = _PACKAGE_ROOT / "baseline" / "assessment_baseline_v1.jsonl"
EVIDENCE_ROOT = _PACKAGE_ROOT / "evidence"
REPOSITORY_ROOT = _PACKAGE_ROOT.parents[2]

_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_FIELDS = frozenset(
    {
        "baseline_schema_version",
        "baseline_record_identity",
        "subject_identity",
        "runtime_profile_id",
        "assessment_run_identity",
        "model_artifact",
        "model_revision",
        "runtime",
        "runtime_version",
        "container_identity",
        "inventory_version",
        "inventory_identity",
        "task_id",
        "task_version",
        "task_identity",
        "run_id",
        "result_identity",
        "evaluation_identity",
        "measurement_identity",
        "task_success",
        "failure_origin",
        "diagnostics",
        "stop_reason",
        "tool_call_count",
        "unnecessary_tool_call_count",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "total_latency_seconds",
        "working_time_seconds",
        "ttcr_seconds",
        "runtime_error",
        "timeout",
        "missing_metrics",
        "log_identity",
        "source_location",
    }
)
_IDENTITY_FIELDS = (
    "assessment_run_identity",
    "inventory_identity",
    "run_id",
    "runtime_profile_id",
    "subject_identity",
    "task_identity",
)
_OPTIONAL_NUMERIC_FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "total_latency_seconds",
    "working_time_seconds",
    "ttcr_seconds",
)


class BaselineStoreError(ValueError):
    """A baseline record or JSONL store violates the closed V1 boundary."""


def _record_identity(record: Mapping[str, Any]) -> str:
    payload = {name: record[name] for name in _IDENTITY_FIELDS}
    framed = b"assessment-baseline-record-v2\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


def _plain(value: Any) -> Any:
    """Cross frozen Assessment values through the existing canonical boundary."""
    return json.loads(canonical_json(value))


def _validate_digest(value: Any, *, field: str) -> None:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise BaselineStoreError(f"{field} must be a canonical sha256 digest")


def _validate_optional_number(value: Any, *, field: str) -> None:
    if value is None:
        return
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise BaselineStoreError(f"{field} must be null or a finite non-negative number")
    if field.endswith("tokens") and type(value) is not int:
        raise BaselineStoreError(f"{field} must be null or a non-negative integer")


def _validate_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, Mapping):
        raise BaselineStoreError("baseline record must be a JSON object")
    if set(record) != _FIELDS:
        missing = sorted(_FIELDS - set(record))
        unknown = sorted(set(record) - _FIELDS)
        raise BaselineStoreError(
            f"baseline record fields do not match V1; missing={missing}, unknown={unknown}"
        )
    plain = _plain(record)
    if plain["baseline_schema_version"] != BASELINE_SCHEMA_VERSION:
        raise BaselineStoreError("unsupported baseline schema version")
    for field in (
        "baseline_record_identity",
        "subject_identity",
        "inventory_identity",
        "task_identity",
        "result_identity",
        "evaluation_identity",
        "measurement_identity",
        "log_identity",
        "assessment_run_identity",
    ):
        _validate_digest(plain[field], field=field)
    for field in (
        "runtime_profile_id",
        "model_artifact",
        "model_revision",
        "runtime",
        "runtime_version",
        "container_identity",
        "inventory_version",
        "task_id",
        "task_version",
        "run_id",
        "source_location",
    ):
        if not isinstance(plain[field], str) or not plain[field].strip():
            raise BaselineStoreError(f"{field} must be a non-empty string")
    if plain["baseline_record_identity"] != _record_identity(plain):
        raise BaselineStoreError("baseline_record_identity does not match record key")
    if type(plain["task_success"]) is not bool:
        raise BaselineStoreError("task_success must be boolean")
    if plain["failure_origin"] is not None and plain["failure_origin"] not in {
        "model",
        "policy_task",
        "completion_cap",
        "transport_runtime",
        "harness",
    }:
        raise BaselineStoreError("failure_origin is invalid")
    if plain["task_success"] != (plain["failure_origin"] is None):
        raise BaselineStoreError("task_success and failure_origin are inconsistent")
    if not isinstance(plain["diagnostics"], dict):
        raise BaselineStoreError("diagnostics must be a JSON object")
    if plain["stop_reason"] is not None and not isinstance(plain["stop_reason"], str):
        raise BaselineStoreError("stop_reason must be null or a string")
    for field in ("tool_call_count", "unnecessary_tool_call_count"):
        if type(plain[field]) is not int or plain[field] < 0:
            raise BaselineStoreError(f"{field} must be a non-negative integer")
    for field in _OPTIONAL_NUMERIC_FIELDS:
        _validate_optional_number(plain[field], field=field)
    for field in ("runtime_error", "timeout"):
        if type(plain[field]) is not bool:
            raise BaselineStoreError(f"{field} must be boolean")
    missing_metrics = plain["missing_metrics"]
    if (
        not isinstance(missing_metrics, list)
        or any(not isinstance(item, str) or not item for item in missing_metrics)
        or missing_metrics != sorted(set(missing_metrics))
    ):
        raise BaselineStoreError("missing_metrics must be sorted unique strings")
    return plain


def create_record(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    task: AssessmentTask,
    result: AssessmentResult,
    evaluation: TaskEvaluation,
    measurement: MeasurementObservation,
    source_location: str | Path,
    run_identity: str,
) -> dict[str, Any]:
    """Project existing Assessment authorities into one baseline JSON record.

    `run_identity` binds the record to its complete six-task Assessment run and
    can only be derived once every V1 result of that run exists, so records are
    normally built through `create_run_records`.
    """
    _validate_digest(run_identity, field="run_identity")
    if not isinstance(subject, AssessmentSubject):
        raise BaselineStoreError("subject must be an AssessmentSubject")
    if not isinstance(inventory, V1TaskInventory):
        raise BaselineStoreError("inventory must be a V1TaskInventory")
    if not isinstance(task, AssessmentTask):
        raise BaselineStoreError("task must be an AssessmentTask")
    if not isinstance(result, AssessmentResult):
        raise BaselineStoreError("result must be an AssessmentResult")
    if not isinstance(evaluation, TaskEvaluation):
        raise BaselineStoreError("evaluation must be a TaskEvaluation")
    if not isinstance(measurement, MeasurementObservation):
        raise BaselineStoreError("measurement must be a MeasurementObservation")
    inventory_tasks = {entry.task.task_identity: entry.task for entry in inventory.entries}
    if inventory_tasks.get(task.task_identity) != task:
        raise BaselineStoreError("task is not bound to the supplied inventory")
    if result.subject_identity != subject.subject_identity:
        raise BaselineStoreError("result is not bound to the supplied subject")
    if result.task_identity != task.task_identity:
        raise BaselineStoreError("result is not bound to the supplied task")
    if (
        evaluation.subject_identity != subject.subject_identity
        or evaluation.task_identity != task.task_identity
        or evaluation.result_identity != result.result_identity
    ):
        raise BaselineStoreError("evaluation bindings do not match result authority")
    if (
        measurement.evaluation_identity != evaluation.evaluation_identity
        or measurement.result_identity != result.result_identity
    ):
        raise BaselineStoreError("measurement bindings do not match evaluation authority")
    task_success = evaluation.status is EvaluationStatus.PASS
    if measurement.task_success is not task_success:
        raise BaselineStoreError("measurement task_success disagrees with evaluation")
    if measurement.failure_origin is not evaluation.failure_origin:
        raise BaselineStoreError("measurement failure_origin disagrees with evaluation")
    log = result.provenance.get("log")
    if not isinstance(log, Mapping):
        raise BaselineStoreError("result provenance lacks log evidence")
    log_identity = log.get("identity")
    _validate_digest(log_identity, field="result.provenance.log.identity")
    semantic = result.observation.get("semantic_evidence")
    if not isinstance(semantic, Mapping):
        raise BaselineStoreError("result lacks semantic evidence")
    measurement_data = measurement.to_dict()
    record: dict[str, Any] = {
        "baseline_schema_version": BASELINE_SCHEMA_VERSION,
        "baseline_record_identity": "",
        "subject_identity": subject.subject_identity,
        "runtime_profile_id": subject.runtime_profile_id,
        "assessment_run_identity": run_identity,
        "model_artifact": subject.model_artifact,
        "model_revision": subject.model_revision,
        "runtime": subject.runtime,
        "runtime_version": subject.runtime_version,
        "container_identity": subject.container_identity,
        "inventory_version": inventory.version,
        "inventory_identity": inventory.inventory_identity,
        "task_id": task.task_id,
        "task_version": task.task_version,
        "task_identity": task.task_identity,
        "run_id": result.run_id,
        "result_identity": result.result_identity,
        "evaluation_identity": evaluation.evaluation_identity,
        "measurement_identity": measurement.measurement_identity,
        "task_success": task_success,
        "failure_origin": (
            evaluation.failure_origin.value if evaluation.failure_origin else None
        ),
        "diagnostics": evaluation.to_dict()["diagnostics"],
        "stop_reason": semantic.get("stop_reason"),
        "tool_call_count": measurement_data["tool_call_count"],
        "unnecessary_tool_call_count": measurement_data[
            "unnecessary_tool_call_count"
        ],
        "input_tokens": measurement_data["input_tokens"],
        "output_tokens": measurement_data["output_tokens"],
        "total_tokens": measurement_data["total_tokens"],
        "total_latency_seconds": measurement_data["total_latency_seconds"],
        "working_time_seconds": measurement_data["working_time_seconds"],
        "ttcr_seconds": measurement_data["ttcr_seconds"],
        "runtime_error": measurement_data["runtime_error"],
        "timeout": measurement_data["timeout"],
        "missing_metrics": measurement_data["missing_metrics"],
        "log_identity": log_identity,
        "source_location": str(source_location),
    }
    record["baseline_record_identity"] = _record_identity(record)
    return _validate_record(record)


def run_identity_for(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    results: Mapping[str, AssessmentResult],
) -> str:
    """Derive the run identity of one complete V1 result set, in inventory order."""
    if not isinstance(subject, AssessmentSubject):
        raise BaselineStoreError("subject must be an AssessmentSubject")
    if not isinstance(inventory, V1TaskInventory):
        raise BaselineStoreError("inventory must be a V1TaskInventory")
    ordered = []
    for entry in inventory.entries:
        result = results.get(entry.task.task_identity)
        if not isinstance(result, AssessmentResult):
            raise BaselineStoreError(
                f"the run is missing a canonical result for task {entry.task.task_id!r}"
            )
        if result.subject_identity != subject.subject_identity:
            raise BaselineStoreError("a run result is bound to another subject")
        ordered.append((entry.task.task_identity, result.result_identity))
    try:
        return assessment_run_identity(
            subject_identity=subject.subject_identity,
            inventory_identity=inventory.inventory_identity,
            task_results=ordered,
        )
    except ValueError as error:
        raise BaselineStoreError(f"run identity could not be derived: {error}") from error


def create_run_records(
    *,
    subject: AssessmentSubject,
    inventory: V1TaskInventory,
    outcomes: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Build the complete record set of one Assessment run under one run identity.

    `outcomes` maps `task_identity` to the task's `result`, `evaluation`,
    `measurement` and `source_location`. Records are returned in inventory order.
    """
    results = {
        task_identity: outcome["result"]
        for task_identity, outcome in outcomes.items()
    }
    run_identity = run_identity_for(
        subject=subject, inventory=inventory, results=results
    )
    return tuple(
        create_record(
            subject=subject,
            inventory=inventory,
            task=entry.task,
            result=outcomes[entry.task.task_identity]["result"],
            evaluation=outcomes[entry.task.task_identity]["evaluation"],
            measurement=outcomes[entry.task.task_identity]["measurement"],
            source_location=outcomes[entry.task.task_identity]["source_location"],
            run_identity=run_identity,
        )
        for entry in inventory.entries
    )


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


def _single_durable_log(directory: Path) -> Path:
    logs = sorted(item for item in directory.iterdir() if item.is_file())
    if len(logs) != 1:
        raise BaselineStoreError(
            f"durable evidence directory must hold exactly one log: {directory}"
        )
    return logs[0]


def evidence_path(
    record: Mapping[str, Any],
    *,
    repository_root: str | Path = REPOSITORY_ROOT,
) -> Path:
    """Resolve one selected record's durable evidence inside the repository.

    `source_location` names either the durable log itself or a directory holding
    exactly one durable log. Absolute values — Temp paths, worktree paths — and
    anything escaping the repository are rejected: active truth is not allowed
    to depend on a location that does not travel with it.
    """
    root = Path(repository_root).resolve()
    location = Path(record["source_location"])
    if location.is_absolute() or location.drive:
        raise BaselineStoreError(
            f"source_location must be repository-relative, not {location}"
        )
    resolved = (root / location).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise BaselineStoreError(
            f"source_location escapes the repository: {location}"
        ) from error
    if resolved.is_dir():
        resolved = _single_durable_log(resolved)
    if not resolved.is_file():
        raise BaselineStoreError(f"durable evidence does not exist: {resolved}")
    return resolved


def validate_record_evidence(
    record: Mapping[str, Any],
    *,
    repository_root: str | Path = REPOSITORY_ROOT,
) -> Path:
    """Prove one record's durable evidence exists and still matches log_identity."""
    resolved = evidence_path(record, repository_root=repository_root)
    digest = _file_digest(resolved)
    if digest != record["log_identity"]:
        raise BaselineStoreError(
            f"durable evidence {resolved} hashes to {digest}, "
            f"not the recorded {record['log_identity']}"
        )
    return resolved


def validate_active_evidence(
    path: str | Path = DEFAULT_BASELINE_PATH,
    *,
    repository_root: str | Path = REPOSITORY_ROOT,
) -> dict[str, Path]:
    """Prove every selected record resolves to durable evidence with its digest."""
    return {
        record["baseline_record_identity"]: validate_record_evidence(
            record, repository_root=repository_root
        )
        for record in read_records(path)
    }


def read_records(path: str | Path = DEFAULT_BASELINE_PATH) -> tuple[dict[str, Any], ...]:
    """Read and validate canonical JSONL records in persisted order."""
    path = Path(path)
    if not path.exists():
        return ()
    if not path.is_file():
        raise BaselineStoreError(f"baseline path is not a file: {path}")
    records: list[dict[str, Any]] = []
    identities: set[str] = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line:
            raise BaselineStoreError(f"blank JSONL record at line {line_number}")
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            raise BaselineStoreError(
                f"invalid JSONL record at line {line_number}: {error}"
            ) from error
        record = _validate_record(raw)
        if canonical_json(record).decode("utf-8") != line:
            raise BaselineStoreError(f"non-canonical JSONL record at line {line_number}")
        identity = record["baseline_record_identity"]
        if identity in identities:
            raise BaselineStoreError(f"duplicate baseline identity at line {line_number}")
        identities.add(identity)
        records.append(record)
    return tuple(records)


def _write_records(path: Path, records: tuple[dict[str, Any], ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"".join(canonical_json(record) + b"\n" for record in records)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
    finally:
        if temporary_name is not None and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def append_record(
    record: Mapping[str, Any], path: str | Path = DEFAULT_BASELINE_PATH
) -> bool:
    """Append atomically; return False for an identical idempotent re-import."""
    candidate = _validate_record(record)
    path = Path(path)
    records = read_records(path)
    identity = candidate["baseline_record_identity"]
    for existing in records:
        if existing["baseline_record_identity"] != identity:
            continue
        if existing == candidate:
            return False
        raise BaselineStoreError(
            f"conflicting content for baseline identity {identity}"
        )
    _write_records(path, (*records, candidate))
    return True


def query_records(
    path: str | Path = DEFAULT_BASELINE_PATH,
    *,
    subject_identity: str | None = None,
    inventory_identity: str | None = None,
    task_identity: str | None = None,
    run_id: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Filter baseline facts by the four V1 identity dimensions."""
    filters = {
        "subject_identity": subject_identity,
        "inventory_identity": inventory_identity,
        "task_identity": task_identity,
        "run_id": run_id,
    }
    return tuple(
        record
        for record in read_records(path)
        if all(value is None or record[field] == value for field, value in filters.items())
    )


def _slot_of(record: Mapping[str, Any]) -> str:
    return record["runtime_profile_id"]


def validate_draw(records: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], ...]:
    """Accept one coherent run of one subject WITHOUT binding it to an inventory.

    BL-134 AP-11-V WO-21. A DRAW is a completed candidate run that votes on
    pass/fail beside other draws of the same subject. `validate_run` cannot
    serve as that gate: it also asks whether the run holds exactly one record
    for every entry of an inventory THIS process can construct, and a draw taken
    against an earlier definition of one task answers no. WO-21 has to keep such
    a draw and drop its vote FOR THAT TASK ALONE, so the inventory-bound half of
    the question is left to the caller and everything else is proved here:

      * every record is a valid V1 baseline record, its own identity recomputed;
      * the run binds exactly one profile, subject, inventory and run identity;
      * no task identity and no record identity repeats;
      * `assessment_run_identity` recomputes from the records themselves, so
        records from two different runs cannot be spliced into one draw and
        handed over as a second opinion.

    The recomputation runs in RECORD ORDER, not inventory order, because the
    inventory a draw was taken against may not exist here. That is not the
    weaker check it looks like: the runner persists a candidate's records in
    inventory order, so a draw whose record order was rearranged no longer
    recomputes -- and a rearranged draw is not the artefact the runner wrote.
    """
    if isinstance(records, Mapping) or not isinstance(records, Sequence):
        raise BaselineStoreError("a draw must be a sequence of records")
    draw = tuple(_validate_record(record) for record in records)
    if not draw:
        raise BaselineStoreError("a draw must contain records")
    for field in (
        "runtime_profile_id",
        "subject_identity",
        "inventory_identity",
        "assessment_run_identity",
    ):
        values = {record[field] for record in draw}
        if len(values) != 1:
            raise BaselineStoreError(
                f"a draw must bind exactly one {field}, found {sorted(values)}"
            )
    present = [record["task_identity"] for record in draw]
    if len(present) != len(set(present)):
        raise BaselineStoreError("a draw repeats a task")
    identities = {record["baseline_record_identity"] for record in draw}
    if len(identities) != len(draw):
        raise BaselineStoreError("a draw repeats a baseline record identity")
    try:
        recomputed = assessment_run_identity(
            subject_identity=draw[0]["subject_identity"],
            inventory_identity=draw[0]["inventory_identity"],
            task_results=[
                (record["task_identity"], record["result_identity"]) for record in draw
            ],
        )
    except ValueError as error:
        raise BaselineStoreError(f"run identity could not be derived: {error}") from error
    if recomputed != draw[0]["assessment_run_identity"]:
        raise BaselineStoreError(
            "assessment_run_identity does not match the draw's own result set; "
            "task records from different Assessment runs cannot be combined"
        )
    return draw


def validate_run(
    records: Sequence[Mapping[str, Any]], *, inventory: V1TaskInventory
) -> tuple[dict[str, Any], ...]:
    """Accept only one complete V1 run for exactly one subject and one slot."""
    if not isinstance(inventory, V1TaskInventory):
        raise BaselineStoreError("inventory must be a V1TaskInventory")
    if isinstance(records, Mapping) or not isinstance(records, Sequence):
        raise BaselineStoreError("a selected run must be a sequence of records")
    run = tuple(_validate_record(record) for record in records)
    if not run:
        raise BaselineStoreError("a selected run must contain records")
    for field in (
        "runtime_profile_id",
        "subject_identity",
        "inventory_identity",
        "assessment_run_identity",
    ):
        values = {record[field] for record in run}
        if len(values) != 1:
            raise BaselineStoreError(
                f"a selected run must bind exactly one {field}, found {sorted(values)}"
            )
    if run[0]["inventory_identity"] != inventory.inventory_identity:
        raise BaselineStoreError("a selected run is not bound to the supplied inventory")
    required = {entry.task.task_identity for entry in inventory.entries}
    present = [record["task_identity"] for record in run]
    if len(present) != len(set(present)):
        raise BaselineStoreError("a selected run repeats a V1 task")
    if set(present) != required:
        raise BaselineStoreError(
            "a selected run must hold exactly one record for every V1 task; "
            f"expected {len(required)}, found {len(present)}"
        )
    identities = {record["baseline_record_identity"] for record in run}
    if len(identities) != len(run):
        raise BaselineStoreError("a selected run repeats a baseline record identity")
    # Subject and inventory equality alone cannot separate two repetitions of the
    # same Subject, so the run identity is recomputed from the record contents.
    by_task = {record["task_identity"]: record for record in run}
    try:
        recomputed = assessment_run_identity(
            subject_identity=run[0]["subject_identity"],
            inventory_identity=run[0]["inventory_identity"],
            task_results=[
                (entry.task.task_identity, by_task[entry.task.task_identity]["result_identity"])
                for entry in inventory.entries
            ],
        )
    except ValueError as error:
        raise BaselineStoreError(f"run identity could not be derived: {error}") from error
    if recomputed != run[0]["assessment_run_identity"]:
        raise BaselineStoreError(
            "assessment_run_identity does not match the run's own result set; "
            "task records from different Assessment runs cannot be combined"
        )
    return run


def slot_records(
    path: str | Path = DEFAULT_BASELINE_PATH, *, runtime_profile_id: str
) -> tuple[dict[str, Any], ...]:
    """Return the persisted records of one runtime profile slot, in file order."""
    if not isinstance(runtime_profile_id, str) or not runtime_profile_id.strip():
        raise BaselineStoreError("runtime_profile_id must be a non-empty string")
    return tuple(
        record
        for record in read_records(path)
        if _slot_of(record) == runtime_profile_id
    )


def replace_active_run(
    records: Sequence[Mapping[str, Any]],
    path: str | Path = DEFAULT_BASELINE_PATH,
    *,
    inventory: V1TaskInventory,
) -> bool:
    """Atomically make one complete run the active baseline for its slot.

    Replacement is whole-run only: the supplied records must cover every V1 task
    for one subject, and every record previously held for that slot is dropped.
    Returns False when the slot already holds exactly this run.
    """
    run = validate_run(records, inventory=inventory)
    slot = _slot_of(run[0])
    path = Path(path)
    existing = read_records(path)
    if tuple(record for record in existing if _slot_of(record) == slot) == run:
        return False
    position = next(
        (index for index, record in enumerate(existing) if _slot_of(record) == slot),
        len(existing),
    )
    before = existing[:position]
    after = tuple(record for record in existing[position:] if _slot_of(record) != slot)
    _write_records(path, (*before, *run, *after))
    return True


def validate_active_baseline(
    path: str | Path = DEFAULT_BASELINE_PATH, *, inventory: V1TaskInventory
) -> dict[str, tuple[dict[str, Any], ...]]:
    """Assert the active-baseline retention contract and return records per slot.

    The active baseline is not a run ledger: every slot holds exactly one subject
    and exactly one complete V1 run. A partially persisted run is transient and
    fails this check until the run is activated.
    """
    slots: dict[str, tuple[dict[str, Any], ...]] = {}
    for record in read_records(path):
        slots.setdefault(_slot_of(record), ())
        slots[_slot_of(record)] += (record,)
    for slot, run in slots.items():
        try:
            validate_run(run, inventory=inventory)
        except BaselineStoreError as error:
            raise BaselineStoreError(f"slot {slot!r} is not one selected run: {error}") from error
    return slots
