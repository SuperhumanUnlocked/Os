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
)
from .inventory import (
    INVENTORY_VERSION,
    V1_DIMENSIONS,
    AdmissionCriterion,
    TaskClassification,
    TaskInventoryEntry,
    V1TaskInventory,
    v1_task_inventory,
)

__all__ = [
    "SCHEMA_VERSION",
    "INVENTORY_VERSION",
    "V1_DIMENSIONS",
    "AdmissionCriterion",
    "AssessmentExecutionEngine",
    "AssessmentExecutionError",
    "AssessmentExecutionTarget",
    "AssessmentResult",
    "AssessmentSubject",
    "AssessmentTask",
    "ContractError",
    "TaskClassification",
    "TaskInventoryEntry",
    "V1TaskInventory",
    "canonical_json",
    "serialize",
    "v1_task_inventory",
]
