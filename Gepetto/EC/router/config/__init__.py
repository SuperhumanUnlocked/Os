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
  Configuration management for Router service. Handles YAML loading,
  Registry-based loading, environment variable override, and validation.
  Spark transport: Agent2 HTTP (no SSH).
DocID: "b2c3d4e5f67890abcdef1234567890a1"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.5.0"
  - "pip:pyyaml@6.0.1"
---
"""

from .schema import RouterConfig
from .loader import load_config
from .runtimes_schema import (
    RuntimesConfig,
    HeavyState,
    SparkConfig,
    OllamaConfig,
    HeavyConfig,
    ProfileConfig,
)
from .runtimes_loader import (
    load_from_registry,
    ConfigurationError,
)

__all__ = [
    # Legacy (router.yaml)
    "RouterConfig",
    "load_config",
    # New (runtimes.yaml / Registry)
    "RuntimesConfig",
    "HeavyState",
    "SparkConfig",
    "OllamaConfig",
    "HeavyConfig",
    "ProfileConfig",
    "load_from_registry",
    "ConfigurationError",
]
