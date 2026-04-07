"""
---
Header_Standard: "V1.4"
Title: "Router Configuration Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Services.Router.Config"
FilePath: "Gepetto/services/router/config/__init__.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Configuration management for Router service. Handles YAML loading,
  Registry-based loading (AP-4), environment variable override, and validation.
  WP 3.4.1: SSH eliminated. SSHConfig removed.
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
    load_runtimes,
    load_from_registry,
    get_runtimes_config,
    set_runtimes_config,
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
    "load_runtimes",
    "load_from_registry",
    "get_runtimes_config",
    "set_runtimes_config",
    "ConfigurationError",
]
