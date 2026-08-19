# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Measurement Records"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentMeasurementRecords"
# FilePath: "Gepetto/E3/assessment/records.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Immutable task evaluation, measurement, and calibration evidence."
# DocID: "bl052-assessment-measurement-records-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentContracts"]
# DependsOn: []
# ---

"""Immutable Gepetto-owned evaluation, measurement, and calibration records."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import ContractError, canonical_json


class EvaluationStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"


class FailureOrigin(StrEnum):
    MODEL = "model"
    POLICY_TASK = "policy_task"
    COMPLETION_CAP = "completion_cap"
    TRANSPORT_RUNTIME = "transport_runtime"
    HARNESS = "harness"


class CalibrationOutcome(StrEnum):
    PROMISING = "promising"
    REJECTED = "rejected"
    INCONCLUSIVE = "inconclusive"


class CalibrationStoppingReason(StrEnum):
    TARGET_MET = "target_met"
    BUDGET_EXHAUSTED = "budget_exhausted"
    NO_DECISION_GAIN = "no_decision_gain"
    MANUAL_BOUNDARY = "manual_boundary"


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _freeze(value: Any, *, field: str) -> Any:
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ContractError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item, field=field) for item in value)
    if isinstance(value, Mapping):
        return MappingProxyType(
            {
                str(key): _freeze(item, field=f"{field}.{key}")
                for key, item in value.items()
            }
        )
    raise ContractError(f"{field} contains non-JSON value {type(value).__name__}")


def _identity(domain: str, payload: Mapping[str, Any]) -> str:
    framed = domain.encode("ascii") + b"\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


def assessment_run_identity(
    *,
    subject_identity: str,
    inventory_identity: str,
    task_results: Any,
) -> str:
    """Derive the content identity of one complete Assessment run.

    External-engine `run_id` values identify single task executions, so a
    six-task Assessment carries this separate identity instead. It is derived
    only from the bound Subject, the bound Inventory and the ordered complete
    set of `(task_identity, result_identity)` pairs; paths, timestamps and
    engine grouping IDs are never authority.
    """
    pairs = tuple(tuple(pair) for pair in task_results)
    if not pairs:
        raise ContractError("assessment run identity requires task results")
    for pair in pairs:
        if len(pair) != 2 or any(
            not isinstance(item, str) or not item.strip() for item in pair
        ):
            raise ContractError(
                "assessment run identity requires (task_identity, result_identity) pairs"
            )
    if len({task for task, _result in pairs}) != len(pairs):
        raise ContractError("assessment run identity repeats a task")
    payload = {
        "inventory_identity": inventory_identity,
        "subject_identity": subject_identity,
        "task_results": [
            {"result_identity": result, "task_identity": task} for task, result in pairs
        ],
    }
    return _identity("assessment-run-v1", payload)


@dataclass(frozen=True, slots=True)
class TaskEvaluation:
    subject_identity: str
    task_identity: str
    result_identity: str
    status: EvaluationStatus
    failure_origin: FailureOrigin | None
    diagnostics: Mapping[str, Any]
    evaluation_identity: str

    @classmethod
    def create(
        cls,
        *,
        subject_identity: str,
        task_identity: str,
        result_identity: str,
        status: EvaluationStatus,
        failure_origin: FailureOrigin | None,
        diagnostics: Mapping[str, Any],
    ) -> "TaskEvaluation":
        if status is EvaluationStatus.PASS and failure_origin is not None:
            raise ContractError("passing evaluation cannot have a failure origin")
        if status is EvaluationStatus.FAIL and failure_origin is None:
            raise ContractError("failed evaluation requires a failure origin")
        frozen = _freeze(diagnostics, field="evaluation.diagnostics")
        payload = {
            "diagnostics": _plain(frozen),
            "failure_origin": failure_origin.value if failure_origin else None,
            "result_identity": result_identity,
            "status": status.value,
            "subject_identity": subject_identity,
            "task_identity": task_identity,
        }
        return cls(
            subject_identity,
            task_identity,
            result_identity,
            status,
            failure_origin,
            frozen,
            _identity("assessment-task-evaluation-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "diagnostics": _plain(self.diagnostics),
            "evaluation_identity": self.evaluation_identity,
            "failure_origin": self.failure_origin.value if self.failure_origin else None,
            "result_identity": self.result_identity,
            "status": self.status.value,
            "subject_identity": self.subject_identity,
            "task_identity": self.task_identity,
        }


@dataclass(frozen=True, slots=True)
class MeasurementObservation:
    evaluation_identity: str
    result_identity: str
    task_success: bool
    ttcr_seconds: float | None
    total_latency_seconds: float | None
    working_time_seconds: float | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    tool_call_count: int
    unnecessary_tool_call_count: int
    runtime_error: bool
    timeout: bool
    failure_origin: FailureOrigin | None
    missing_metrics: tuple[str, ...]
    measurement_identity: str

    @classmethod
    def create(cls, **values: Any) -> "MeasurementObservation":
        missing = tuple(sorted(set(values.pop("missing_metrics"))))
        payload = {
            **{
                key: (value.value if isinstance(value, StrEnum) else value)
                for key, value in values.items()
            },
            "missing_metrics": list(missing),
        }
        return cls(
            **values,
            missing_metrics=missing,
            measurement_identity=_identity("assessment-measurement-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        data = {name: getattr(self, name) for name in self.__dataclass_fields__}
        data["failure_origin"] = self.failure_origin.value if self.failure_origin else None
        data["missing_metrics"] = list(self.missing_metrics)
        return data


@dataclass(frozen=True, slots=True)
class CalibrationObservation:
    subject_identity: str
    parameter_surface: Mapping[str, tuple[Any, ...]]
    candidate_setting: Mapping[str, Any]
    task_identities: tuple[str, ...]
    evaluation_identities: tuple[str, ...]
    result_identities: tuple[str, ...]
    target_criteria: Mapping[str, Any]
    max_trials: int
    trials_used: int
    max_seconds: float
    seconds_used: float
    stopping_reason: CalibrationStoppingReason
    outcome: CalibrationOutcome
    calibration_identity: str
    phase: str = "calibration"

    @classmethod
    def create(cls, **values: Any) -> "CalibrationObservation":
        surface = values["parameter_surface"]
        candidate = values["candidate_setting"]
        if not isinstance(surface, Mapping) or not surface:
            raise ContractError("calibration parameter_surface must be non-empty")
        if set(surface) != set(candidate):
            raise ContractError("candidate_setting must cover exactly parameter_surface")
        normalized_surface: dict[str, tuple[Any, ...]] = {}
        for name, admitted in surface.items():
            admitted = tuple(admitted)
            if not admitted or candidate[name] not in admitted:
                raise ContractError(f"candidate setting for {name} is outside search surface")
            normalized_surface[name] = admitted
        for name in ("task_identities", "evaluation_identities", "result_identities"):
            values[name] = tuple(values[name])
            if not values[name]:
                raise ContractError(f"calibration {name} must be non-empty")
        if len(values["evaluation_identities"]) != len(values["result_identities"]):
            raise ContractError("calibration evaluations and results must correspond")
        if type(values["max_trials"]) is not int or values["max_trials"] <= 0:
            raise ContractError("calibration max_trials must be a finite positive integer")
        if not 0 < values["trials_used"] <= values["max_trials"]:
            raise ContractError("calibration trials_used exceeds finite budget")
        if (
            type(values["max_seconds"]) not in (int, float)
            or type(values["seconds_used"]) not in (int, float)
            or not math.isfinite(values["max_seconds"])
            or not math.isfinite(values["seconds_used"])
            or values["max_seconds"] <= 0
            or not 0 <= values["seconds_used"] <= values["max_seconds"]
        ):
            raise ContractError("calibration time facts violate finite budget")
        if not isinstance(values["stopping_reason"], CalibrationStoppingReason):
            raise ContractError("calibration stopping_reason is invalid")
        if not isinstance(values["outcome"], CalibrationOutcome):
            raise ContractError("calibration outcome is invalid")
        values["parameter_surface"] = _freeze(normalized_surface, field="calibration.parameter_surface")
        values["candidate_setting"] = _freeze(candidate, field="calibration.candidate_setting")
        values["target_criteria"] = _freeze(values["target_criteria"], field="calibration.target_criteria")
        payload = {
            **{key: _plain(value) for key, value in values.items()},
            "phase": "calibration",
        }
        payload["stopping_reason"] = values["stopping_reason"].value
        payload["outcome"] = values["outcome"].value
        return cls(**values, calibration_identity=_identity("assessment-calibration-v1", payload))

    def to_dict(self) -> dict[str, Any]:
        data = {name: _plain(getattr(self, name)) for name in self.__dataclass_fields__}
        data["stopping_reason"] = self.stopping_reason.value
        data["outcome"] = self.outcome.value
        return data
