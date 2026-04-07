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
  WP 3.4.1: SSH eliminated. RuntimeManager uses Agent2 HTTP (AD-3.18).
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
