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
from typing import Any, Mapping

from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    canonical_json,
)
from .inventory import V1TaskInventory
from .records import EvaluationStatus, MeasurementObservation, TaskEvaluation

BASELINE_SCHEMA_VERSION = 1
DEFAULT_BASELINE_PATH = (
    Path(__file__).with_name("baseline") / "assessment_baseline_v1.jsonl"
)

_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_FIELDS = frozenset(
    {
        "baseline_schema_version",
        "baseline_record_identity",
        "subject_identity",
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
    "subject_identity",
    "inventory_identity",
    "task_identity",
    "run_id",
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
    framed = b"assessment-baseline-record-v1\0" + canonical_json(payload)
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
    ):
        _validate_digest(plain[field], field=field)
    for field in (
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
) -> dict[str, Any]:
    """Project existing Assessment authorities into one baseline JSON record."""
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
