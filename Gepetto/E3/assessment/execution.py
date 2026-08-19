# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Execution Boundary"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentExecution"
# FilePath: "Gepetto/E3/assessment/execution.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Replaceable Gepetto-owned boundary for assessment execution and recovery."
# DocID: "bl052-assessment-execution-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentContracts"]
# DependsOn: []
# ---

"""Gepetto-owned execution seam for replaceable assessment engines."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from .contracts import AssessmentResult, AssessmentSubject, AssessmentTask
from .records import FailureOrigin


class AssessmentExecutionError(RuntimeError):
    """An engine could not produce a canonical assessment result."""

    def __init__(
        self,
        message: str,
        *,
        failure_origin: FailureOrigin = FailureOrigin.HARNESS,
        timeout: bool = False,
    ) -> None:
        super().__init__(message)
        self.failure_origin = failure_origin
        self.timeout = timeout


@dataclass(frozen=True, slots=True)
class AssessmentRecovery:
    """One completed durable execution remapped by its owning adapter."""

    result: AssessmentResult
    source_location: Path

    def __post_init__(self) -> None:
        if not isinstance(self.result, AssessmentResult):
            raise AssessmentExecutionError(
                "recovery result must be an AssessmentResult"
            )
        object.__setattr__(self, "source_location", Path(self.source_location))


@dataclass(frozen=True, slots=True)
class AssessmentExecutionTarget:
    """Connection material for an already-running assessment endpoint."""

    endpoint: str
    api_key: str | None = field(default=None, repr=False)
    provider_model_id: str | None = None
    provider_max_model_len: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.endpoint, str) or not self.endpoint.strip():
            raise AssessmentExecutionError("execution target endpoint must be non-empty")
        if self.api_key is not None and (
            not isinstance(self.api_key, str) or not self.api_key
        ):
            raise AssessmentExecutionError(
                "execution target api_key must be null or non-empty"
            )
        if self.provider_model_id is not None and (
            not isinstance(self.provider_model_id, str)
            or not self.provider_model_id.strip()
        ):
            raise AssessmentExecutionError(
                "execution target provider_model_id must be null or non-empty"
            )
        if self.provider_max_model_len is not None and (
            isinstance(self.provider_max_model_len, bool)
            or not isinstance(self.provider_max_model_len, int)
            or self.provider_max_model_len <= 0
        ):
            raise AssessmentExecutionError(
                "execution target provider_max_model_len must be null or positive"
            )


@runtime_checkable
class AssessmentExecutionEngine(Protocol):
    """Preflight, validate, recover, or execute through one engine adapter."""

    def preflight_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> AssessmentExecutionTarget: ...

    def validate_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> None: ...

    def recover_completed(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentRecovery | None: ...

    def execute(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentResult: ...
