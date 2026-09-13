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

from .context_sweep import (
    AssessmentSweepError,
    BandOutcome,
    BandResult,
    ContextBand,
    ContextSweepObservation,
    context_bands,
    run_context_sweep,
)
from .contracts import (
    SCHEMA_VERSION,
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    ContractError,
    canonical_json,
    serialize,
)
from .ec_bridge import (
    PROVISIONING_REQUIRED,
    AssessmentEcBridgeError,
    EcVerification,
    EcWriteSheet,
    emit_ec_write_sheet,
    verify_ec_write,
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
from .observation import (
    AssessmentObservationError,
    ContainerObservation,
    ProvenanceState,
    ProvenanceVerdict,
    constitute_subject,
    evaluate_provenance,
    observe_container,
)
from .records import (
    CONSTITUTIVE_FIELDS,
    CalibrationObservation,
    CalibrationOutcome,
    CalibrationStoppingReason,
    EvaluationStatus,
    FailureOrigin,
    MeasurementObservation,
    OperatorInput,
    OperatorValue,
    TaskEvaluation,
    assessment_run_identity,
    is_qualified,
    unrecorded_constitutive_fields,
)
from .rollup import (
    AssessmentRollupError,
    TaskRollupInput,
    roll_up_dimensions,
)
from .runner import (
    AssessmentRunnerError,
    AssessmentRunSummary,
    AssessmentSelectionSummary,
    AssessmentTaskRunError,
    AssessmentTaskRunSummary,
    ObservedRunSummary,
    RunDepthDecision,
    read_candidate,
    resolve_run_depth,
    run_assessment,
    run_observed_assessment,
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
    "AssessmentObservationError",
    "AssessmentRecovery",
    "AssessmentEcBridgeError",
    "AssessmentRollupError",
    "AssessmentSweepError",
    "AssessmentResult",
    "AssessmentRunnerError",
    "AssessmentRunSummary",
    "AssessmentSelectionSummary",
    "AssessmentSubject",
    "AssessmentTask",
    "AssessmentTaskRunError",
    "AssessmentTaskRunSummary",
    "BandOutcome",
    "BandResult",
    "CONSTITUTIVE_FIELDS",
    "ContainerObservation",
    "ContextBand",
    "ContextSweepObservation",
    "ContractError",
    "ContextScaleSpec",
    "CalibrationObservation",
    "CalibrationOutcome",
    "CalibrationStoppingReason",
    "EvaluationStatus",
    "FailureOrigin",
    "MeasurementObservation",
    "ObservedRunSummary",
    "EcVerification",
    "EcWriteSheet",
    "OperatorInput",
    "OperatorValue",
    "OutputMode",
    "PROVISIONING_REQUIRED",
    "ProvenanceState",
    "ProvenanceVerdict",
    "RunDepthDecision",
    "TaskRollupInput",
    "TaskClassification",
    "TaskInventoryEntry",
    "TaskEvaluation",
    "assessment_run_identity",
    "V1TaskInventory",
    "canonical_json",
    "catalog_portfolio_entries",
    "emit_ec_write_sheet",
    "evaluate_task",
    "is_qualified",
    "measure_result",
    "private_task_entries",
    "constitute_subject",
    "context_bands",
    "evaluate_provenance",
    "observe_container",
    "read_candidate",
    "resolve_run_depth",
    "roll_up_dimensions",
    "run_context_sweep",
    "run_observed_assessment",
    "run_assessment",
    "select_v1_assessment",
    "scale_context_task",
    "serialize",
    "unrecorded_constitutive_fields",
    "verify_ec_write",
    "v2_task_inventory",
]
