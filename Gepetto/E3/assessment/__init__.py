# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.Assessment"
# FilePath: "Gepetto/E3/assessment/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Public V1 assessment contract and engine-independent execution surface."
# DocID: "bl052-assessment-package-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentContracts", "Gepetto.E3.AssessmentExecution", "Gepetto.E3.AssessmentTaskInventory"]
# DependsOn: []
# ---

"""Public V1 E3 assessment contracts."""

from .contracts import (
    SCHEMA_VERSION,
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    ContractError,
    canonical_json,
    serialize,
)
from .execution import (
    AssessmentExecutionEngine,
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentRecovery,
)
from .inventory import (
    INVENTORY_VERSION,
    V1_DIMENSIONS,
    AdmissionCriterion,
    ContextScaleSpec,
    OutputMode,
    TaskClassification,
    TaskInventoryEntry,
    V1TaskInventory,
    catalog_portfolio_entries,
    private_task_entries,
    scale_context_task,
    v2_task_inventory,
)
from .records import (
    CalibrationObservation,
    CalibrationOutcome,
    CalibrationStoppingReason,
    EvaluationStatus,
    FailureOrigin,
    MeasurementObservation,
    TaskEvaluation,
    assessment_run_identity,
)
from .runner import (
    AssessmentRunnerError,
    AssessmentRunSummary,
    AssessmentSelectionSummary,
    AssessmentTaskRunError,
    AssessmentTaskRunSummary,
    read_candidate,
    run_v1_assessment,
    select_v1_assessment,
)
from .scoring import AssessmentEvaluationError, evaluate_task, measure_result

__all__ = [
    "SCHEMA_VERSION",
    "INVENTORY_VERSION",
    "V1_DIMENSIONS",
    "AdmissionCriterion",
    "AssessmentEvaluationError",
    "AssessmentExecutionEngine",
    "AssessmentExecutionError",
    "AssessmentExecutionTarget",
    "AssessmentRecovery",
    "AssessmentResult",
    "AssessmentRunnerError",
    "AssessmentRunSummary",
    "AssessmentSelectionSummary",
    "AssessmentSubject",
    "AssessmentTask",
    "AssessmentTaskRunError",
    "AssessmentTaskRunSummary",
    "ContractError",
    "ContextScaleSpec",
    "CalibrationObservation",
    "CalibrationOutcome",
    "CalibrationStoppingReason",
    "EvaluationStatus",
    "FailureOrigin",
    "MeasurementObservation",
    "OutputMode",
    "TaskClassification",
    "TaskInventoryEntry",
    "TaskEvaluation",
    "assessment_run_identity",
    "V1TaskInventory",
    "canonical_json",
    "catalog_portfolio_entries",
    "evaluate_task",
    "measure_result",
    "private_task_entries",
    "read_candidate",
    "run_v1_assessment",
    "select_v1_assessment",
    "scale_context_task",
    "serialize",
    "v2_task_inventory",
]
