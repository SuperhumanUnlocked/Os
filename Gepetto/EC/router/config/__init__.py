"""
---
Header_Standard: "V1.4"
Title: "Router Configuration Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.EC.Router.Config"
FilePath: "Gepetto/EC/router/config/__init__.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Configuration management for Router service. Router-owned router.yaml plus
  Registry-based runtime loading and validation; MainHost topology comes from
  typed Gepetto config. Spark transport: Agent2 HTTP (no SSH).
DocID: "b2c3d4e5f67890abcdef1234567890a1"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic"
  - "pip:pyyaml"
---
"""

from .loader import load_config
from .runtimes_loader import (
    ConfigurationError,
    ProfileProjectionErrorCode,
    ProfileProjectionIssue,
    load_from_registry,
)
from .runtimes_schema import (
    HeavyConfig,
    HeavyState,
    OllamaConfig,
    ProfileConfig,
    RuntimesConfig,
)
from .schema import RouterConfig

__all__ = [
    # Router-owned YAML (backends, engines, health)
    "RouterConfig",
    "load_config",
    # Registry-sourced runtime profiles
    "RuntimesConfig",
    "HeavyState",
    "OllamaConfig",
    "HeavyConfig",
    "ProfileConfig",
    "load_from_registry",
    "ConfigurationError",
    # Contained per-row projection failures (consumed by deploy-state readers)
    "ProfileProjectionIssue",
    "ProfileProjectionErrorCode",
]
