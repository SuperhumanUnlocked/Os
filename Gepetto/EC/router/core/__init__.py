"""
---
Header_Standard: "V1.4"
Title: "Router Core Logic Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.EC.Router.Core"
FilePath: "Gepetto/EC/router/core/__init__.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Core routing logic for engine selection, health probing, and failover.
  Implements behavioral rules for engine selection and error handling.
  Spark transport: Agent2 HTTP (no SSH).
DocID: "e5f67890abcdef1234567890a1b2c3d4"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

from .engine import EngineSelector, EngineNotFoundError, BackendUnhealthyError
from .health import HealthProbe, HealthProber
from .runtime_manager import RuntimeManager

__all__ = [
    # Engine selection
    "EngineSelector",
    "EngineNotFoundError",
    "BackendUnhealthyError",
    # Health probing
    "HealthProbe",
    "HealthProber",
    # Runtime management
    "RuntimeManager",
]
