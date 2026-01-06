"""
---
Header_Standard: "V1.4"
Title: "Router Core Logic Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Services.Router.Core"
FilePath: "Gepetto/services/router/core/__init__.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Core routing logic for engine selection, health probing, and failover.
  Implements v1 behavioral rules for engine selection and error handling.
DocID: "e5f67890abcdef1234567890a1b2c3d4"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

from .engine import EngineSelector, EngineNotFoundError, BackendUnhealthyError
from .health import HealthProbe, HealthProber

__all__ = [
    "EngineSelector",
    "EngineNotFoundError",
    "BackendUnhealthyError",
    "HealthProbe",
    "HealthProber"
]
