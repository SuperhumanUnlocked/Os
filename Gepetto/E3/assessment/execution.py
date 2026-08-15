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
# Summary: "Replaceable Gepetto-owned boundary for one assessment execution."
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
class AssessmentExecutionTarget:
    """Connection material for an already-running assessment endpoint."""

    endpoint: str
    api_key: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.endpoint, str) or not self.endpoint.strip():
            raise AssessmentExecutionError("execution target endpoint must be non-empty")
        if self.api_key is not None and (
            not isinstance(self.api_key, str) or not self.api_key
        ):
            raise AssessmentExecutionError(
                "execution target api_key must be null or non-empty"
            )


@runtime_checkable
class AssessmentExecutionEngine(Protocol):
    """Execute one authoritative Gepetto task against one Gepetto subject."""

    def execute(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentResult: ...
