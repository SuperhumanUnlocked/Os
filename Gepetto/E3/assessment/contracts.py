# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Contracts"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentContracts"
# FilePath: "Gepetto/E3/assessment/contracts.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Closed V1 contracts for assessment subjects, tasks, and reproducible results."
# DocID: "bl052-assessment-contracts-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Versioned, deterministic, device-neutral E3 assessment contracts."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping, Self

SCHEMA_VERSION = 1
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


class ContractError(ValueError):
    """A value violates a closed assessment contract."""


def _schema(value: Any, *, contract: str) -> int:
    if type(value) is not int or value != SCHEMA_VERSION:
        raise ContractError(f"{contract}.schema_version must be {SCHEMA_VERSION}")
    return value


def _text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{field} must be a non-empty string")
    return value


def _strict_object(
    value: Any,
    *,
    required: tuple[str, ...],
    contract: str,
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractError(f"{contract} must be an object")
    keys = set(value)
    expected = set(required)
    missing = sorted(expected - keys)
    unknown = sorted(keys - expected)
    if missing or unknown:
        raise ContractError(
            f"{contract} fields do not match V1; missing={missing}, unknown={unknown}"
        )
    return value


def _digest(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ContractError(f"{field} must be a canonical sha256 digest")
    return value


def _freeze_json(value: Any, *, field: str) -> Any:
    """Validate JSON data and freeze it so contract identity cannot drift."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ContractError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, list):
        return tuple(
            _freeze_json(item, field=f"{field}[{index}]")
            for index, item in enumerate(value)
        )
    if isinstance(value, dict):
        frozen: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractError(f"{field} contains a non-string object key")
            frozen[key] = _freeze_json(item, field=f"{field}.{key}")
        return MappingProxyType(frozen)
    raise ContractError(
        f"{field} contains non-JSON value of type {type(value).__name__}"
    )


def _json_object(value: Any, *, field: str) -> Mapping[str, Any]:
    frozen = _freeze_json(value, field=field)
    if not isinstance(frozen, Mapping):
        raise ContractError(f"{field} must be a JSON object")
    return frozen


def _optional_json_object(value: Any, *, field: str) -> Mapping[str, Any] | None:
    """Accept explicit absence or a non-empty parser configuration object."""
    if value is None:
        return None
    frozen = _json_object(value, field=field)
    if not frozen:
        raise ContractError(f"{field} must be null or a non-empty JSON object")
    return frozen


def _plain_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _plain_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain_json(item) for item in value]
    return value


def canonical_json(value: Any) -> bytes:
    """Canonical UTF-8 JSON independent of host paths and dict insertion order."""
    try:
        return json.dumps(
            _plain_json(value),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ContractError(f"value is not canonically JSON serializable: {error}") from error


def _identity(domain: str, payload: Mapping[str, Any]) -> str:
    framed = domain.encode("ascii") + b"\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


@dataclass(frozen=True, slots=True)
class AssessmentSubject:
    """One complete runtime/device/model/configuration combination."""

    schema_version: int
    runtime_profile_id: str
    device: str
    hardware_provenance: Mapping[str, Any]
    model_artifact: str
    model_revision: str
    quantization: str | None
    runtime: str
    runtime_version: str
    container_identity: str
    tool_parser: Mapping[str, Any] | None
    reasoning_parser: Mapping[str, Any] | None
    effective_launch_parameters: Mapping[str, Any]
    sampling_parameters: Mapping[str, Any]
    subject_identity: str

    _FIELDS = (
        "schema_version", "runtime_profile_id", "device", "hardware_provenance",
        "model_artifact", "model_revision", "quantization", "runtime",
        "runtime_version", "container_identity", "tool_parser", "reasoning_parser",
        "effective_launch_parameters", "sampling_parameters", "subject_identity",
    )

    def __post_init__(self) -> None:
        _schema(self.schema_version, contract="AssessmentSubject")
        for field in (
            "runtime_profile_id", "device", "model_artifact", "model_revision",
            "runtime", "runtime_version", "container_identity",
        ):
            _text(getattr(self, field), field=f"subject.{field}")
        if self.quantization is not None:
            _text(self.quantization, field="subject.quantization")
        for field in (
            "hardware_provenance", "effective_launch_parameters", "sampling_parameters",
        ):
            object.__setattr__(
                self, field, _json_object(getattr(self, field), field=f"subject.{field}")
            )
        for field in ("tool_parser", "reasoning_parser"):
            object.__setattr__(
                self,
                field,
                _optional_json_object(getattr(self, field), field=f"subject.{field}"),
            )
        _digest(self.subject_identity, field="subject.subject_identity")
        if self.subject_identity != _identity("assessment-subject-v1", self._payload()):
            raise ContractError("subject_identity does not match the complete subject")

    def _payload(self) -> dict[str, Any]:
        return {
            "container_identity": self.container_identity,
            "device": self.device,
            "effective_launch_parameters": _plain_json(self.effective_launch_parameters),
            "hardware_provenance": _plain_json(self.hardware_provenance),
            "model_artifact": self.model_artifact,
            "model_revision": self.model_revision,
            "quantization": self.quantization,
            "reasoning_parser": _plain_json(self.reasoning_parser),
            "runtime": self.runtime,
            "runtime_profile_id": self.runtime_profile_id,
            "runtime_version": self.runtime_version,
            "sampling_parameters": _plain_json(self.sampling_parameters),
            "schema_version": self.schema_version,
            "tool_parser": _plain_json(self.tool_parser),
        }

    @classmethod
    def create(cls, **values: Any) -> Self:
        if "subject_identity" in values or "schema_version" in values:
            raise ContractError("create derives schema_version and subject_identity")
        required = cls._FIELDS[1:-1]
        item = _strict_object(values, required=required, contract="AssessmentSubject.create")
        payload = {"schema_version": SCHEMA_VERSION, **dict(item)}
        return cls(**payload, subject_identity=_identity("assessment-subject-v1", payload))

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"subject_identity": self.subject_identity}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = _strict_object(value, required=cls._FIELDS, contract="AssessmentSubject")
        return cls(**dict(item))


@dataclass(frozen=True, slots=True)
class AssessmentTask:
    """A scorer-independent, reproducible assessment task definition."""

    schema_version: int
    task_id: str
    task_version: str
    dimension: str
    inputs: Mapping[str, Any]
    assets: Mapping[str, Any]
    expected: Any | None
    task_identity: str

    _FIELDS = (
        "schema_version", "task_id", "task_version", "dimension", "inputs",
        "assets", "expected", "task_identity",
    )

    def __post_init__(self) -> None:
        _schema(self.schema_version, contract="AssessmentTask")
        for field in ("task_id", "task_version", "dimension"):
            _text(getattr(self, field), field=f"task.{field}")
        object.__setattr__(self, "inputs", _json_object(self.inputs, field="task.inputs"))
        object.__setattr__(self, "assets", _json_object(self.assets, field="task.assets"))
        object.__setattr__(self, "expected", _freeze_json(self.expected, field="task.expected"))
        _digest(self.task_identity, field="task.task_identity")
        if self.task_identity != _identity("assessment-task-v1", self._payload()):
            raise ContractError("task_identity does not match the complete task")

    def _payload(self) -> dict[str, Any]:
        return {
            "assets": _plain_json(self.assets),
            "dimension": self.dimension,
            "expected": _plain_json(self.expected),
            "inputs": _plain_json(self.inputs),
            "schema_version": self.schema_version,
            "task_id": self.task_id,
            "task_version": self.task_version,
        }

    @classmethod
    def create(cls, **values: Any) -> Self:
        if "task_identity" in values or "schema_version" in values:
            raise ContractError("create derives schema_version and task_identity")
        required = cls._FIELDS[1:-1]
        item = _strict_object(values, required=required, contract="AssessmentTask.create")
        payload = {"schema_version": SCHEMA_VERSION, **dict(item)}
        return cls(**payload, task_identity=_identity("assessment-task-v1", payload))

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"task_identity": self.task_identity}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = _strict_object(value, required=cls._FIELDS, contract="AssessmentTask")
        return cls(**dict(item))


@dataclass(frozen=True, slots=True)
class AssessmentResult:
    """One captured run bound to exactly one subject and one task version."""

    schema_version: int
    subject_identity: str
    task_identity: str
    observation: Mapping[str, Any]
    output: Any
    run_id: str
    started_at: str
    completed_at: str
    provenance: Mapping[str, Any]
    result_identity: str

    _FIELDS = (
        "schema_version", "subject_identity", "task_identity", "observation",
        "output", "run_id", "started_at",
        "completed_at", "provenance", "result_identity",
    )

    def __post_init__(self) -> None:
        _schema(self.schema_version, contract="AssessmentResult")
        _digest(self.subject_identity, field="result.subject_identity")
        _digest(self.task_identity, field="result.task_identity")
        for field in ("run_id", "started_at", "completed_at"):
            _text(getattr(self, field), field=f"result.{field}")
        object.__setattr__(
            self, "observation", _json_object(self.observation, field="result.observation")
        )
        object.__setattr__(self, "output", _freeze_json(self.output, field="result.output"))
        object.__setattr__(
            self, "provenance", _json_object(self.provenance, field="result.provenance")
        )
        _digest(self.result_identity, field="result.result_identity")
        if self.result_identity != _identity("assessment-result-v1", self._payload()):
            raise ContractError("result_identity does not match the complete result")

    def _payload(self) -> dict[str, Any]:
        return {
            "completed_at": self.completed_at,
            "observation": _plain_json(self.observation),
            "output": _plain_json(self.output),
            "provenance": _plain_json(self.provenance),
            "run_id": self.run_id,
            "schema_version": self.schema_version,
            "started_at": self.started_at,
            "subject_identity": self.subject_identity,
            "task_identity": self.task_identity,
        }

    @classmethod
    def create(
        cls,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        observation: Mapping[str, Any],
        output: Any,
        run_id: str,
        started_at: str,
        completed_at: str,
        provenance: Mapping[str, Any],
    ) -> Self:
        if not isinstance(subject, AssessmentSubject):
            raise ContractError("result subject must be an AssessmentSubject")
        if not isinstance(task, AssessmentTask):
            raise ContractError("result task must be an AssessmentTask")
        payload = {
            "schema_version": SCHEMA_VERSION,
            "subject_identity": subject.subject_identity,
            "task_identity": task.task_identity,
            "observation": observation,
            "output": output,
            "run_id": run_id,
            "started_at": started_at,
            "completed_at": completed_at,
            "provenance": provenance,
        }
        return cls(**payload, result_identity=_identity("assessment-result-v1", payload))

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"result_identity": self.result_identity}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = _strict_object(value, required=cls._FIELDS, contract="AssessmentResult")
        return cls(**dict(item))


def serialize(contract: Any) -> bytes:
    """Serialize one supported assessment contract deterministically."""
    if not isinstance(contract, (AssessmentSubject, AssessmentTask, AssessmentResult)):
        raise ContractError(f"unsupported contract type {type(contract).__name__}")
    return canonical_json(contract.to_dict())
