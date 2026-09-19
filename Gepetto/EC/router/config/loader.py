"""
---
Header_Standard: "V1.4"
Title: "Router Configuration Loader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.ConfigLoader"
FilePath: "Gepetto/EC/router/config/loader.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Router-owned YAML loader. MainHost bind topology and the Access CORS origin
  are projected from the typed Gepetto config; the retired general ROUTER_*
  source namespace and YAML runtime.host/runtime.port are rejected, not merged.
DocID: "d4e5f67890abcdef1234567890a1b2c3"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.ConfigSchema"
DependsOn:
  - "pip:pydantic"
  - "pip:pyyaml"
---
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict

import yaml

from Gepetto.config.errors import RuntimeConfigError
from Gepetto.config.loader import load_config as gepetto_load_config
from Gepetto.config.models import RuntimeCapability
from Gepetto.config.yaml_strict import strict_safe_load

from .schema import RouterConfig

logger = logging.getLogger(__name__)


# Explicit backend ID for the neutral runtime-target projection (no heuristic
# matching). Only this backend's routable address is projected; its scheme, port
# and path stay authoritative.
SPARK_BACKEND_ID = "spark-ollama"


class RouterConfigError(RuntimeConfigError):
    """A sanitized Router-local configuration boundary failure."""

    def __init__(self, source: str, reason: str) -> None:
        self.source = source
        self.reason = reason
        super().__init__(f"ROUTER_CONFIG_ERROR[{source}]: {reason}")


def _reject_legacy_router_env() -> None:
    legacy_keys = sorted(
        key for key, _value in os.environ.items() if key.startswith("ROUTER_")
    )
    if legacy_keys:
        raise RouterConfigError(
            "environment",
            "retired environment key(s) present: " + ", ".join(legacy_keys),
        )


def load_config(config_path: str = "router.yaml") -> RouterConfig:
    """
    Load Router-owned YAML and project MainHost topology from typed config.

    The retired general ROUTER_* source namespace fails before any config use.
    """
    _reject_legacy_router_env()
    config_file = Path(config_path)
    if not config_file.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(config_file, 'r') as f:
        try:
            config_dict = strict_safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"Invalid YAML syntax in {config_path}: {e}") from e

    if not isinstance(config_dict, dict):
        raise ValueError(f"Config file must contain a YAML object, got {type(config_dict)}")

    config_dict = _apply_gepetto_config(config_dict)
    try:
        return RouterConfig(**config_dict)
    except Exception as e:
        raise ValueError(f"Invalid configuration: {e}") from e


def _apply_gepetto_config(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Project Router bind topology and the Access origin from typed Gepetto config.

    router.yaml may carry additive CORS origins but cannot declare MainHost bind
    truth. A config without a ``runtime`` section is left for schema validation.
    """
    runtime = config_dict.get("runtime")
    if not isinstance(runtime, dict):
        return config_dict

    yaml_topology = sorted({"host", "port"}.intersection(runtime))
    if yaml_topology:
        raise RouterConfigError(
            "router.yaml",
            "retired MainHost topology key(s) present: "
            + ", ".join(f"runtime.{key}" for key in yaml_topology),
        )

    yaml_origins = runtime.get("cors_origins", [])
    if not isinstance(yaml_origins, list):
        raise RouterConfigError(
            "router.yaml", "runtime.cors_origins must be a YAML list"
        )

    gepetto = gepetto_load_config()
    runtime["host"] = gepetto.services.router.host
    runtime["port"] = gepetto.services.router.port
    access_origin = gepetto.services.access.http_url
    extras = [origin for origin in yaml_origins if origin != access_origin]
    runtime["cors_origins"] = [access_origin, *extras]

    for backend in config_dict.get("backends", []):
        if backend.get("id") == SPARK_BACKEND_ID:
            backend["base_url"] = gepetto.runtime_target.project(
                RuntimeCapability.OLLAMA_INFERENCE,
                backend["base_url"],
            ).endpoint
            break

    return config_dict
