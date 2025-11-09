# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Core Package Init"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Init"
# FilePath: "Gepetto/WorkerBee/__init__.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Worker Bee Core package initialization - exports public API."
# Version: "1.0.0"
# DocID: "workerbeeinit0000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
Worker Bee Core Package

Local reasoning engine for autonomous query handling.
Exports public API for WorkerBeeCore and data models.
"""

from Gepetto.WorkerBee.types import (
    # Enums
    Intent,
    Mode,
    ResponseMode,
    EscalationReason,
    # Request/Response
    QueryRequest,
    QueryResponse,
    # Sources
    SourceSnippet,
    ScoredSnippet,
    # Metadata
    ResponseMetadata,
    # Config
    OllamaConfig,
    WorkerConfig,
)

__version__ = "1.0.0"

__all__ = [
    # Enums
    "Intent",
    "Mode",
    "ResponseMode",
    "EscalationReason",
    # Request/Response
    "QueryRequest",
    "QueryResponse",
    # Sources
    "SourceSnippet",
    "ScoredSnippet",
    # Metadata
    "ResponseMetadata",
    # Config
    "OllamaConfig",
    "WorkerConfig",
]
