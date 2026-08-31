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
  Configuration loader with precedence: Env > YAML > Default. Handles
  environment variable overrides with JSON parsing for whitelisted keys.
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
from urllib.parse import urlsplit, urlunsplit

import yaml

from Gepetto.config.errors import RuntimeConfigError
from Gepetto.config.loader import load_config as gepetto_load_config

from .schema import RouterConfig

logger = logging.getLogger(__name__)


# Explicit backend ID for Spark host override (no heuristic matching)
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
            config_dict = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"Invalid YAML syntax in {config_path}: {e}") from e

    if not isinstance(config_dict, dict):
        raise ValueError(f"Config file must contain a YAML object, got {type(config_dict)}")

    config_dict = _apply_gepetto_config(config_dict)
    config_dict = _apply_spark_host_override(config_dict)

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

    return config_dict


# Transitional AP-3 boundary: preserve current runtime-target mechanics without
# treating the Spark-named supplier/transport representation as AP-2 authority.
def _replace_url_host(url: str, new_host: str) -> str:
    """Replace host in URL, preserving scheme, port, and path."""
    parsed = urlsplit(url)
    new_netloc = f"{new_host}:{parsed.port}" if parsed.port else new_host
    return urlunsplit(parsed._replace(netloc=new_netloc))


def _apply_spark_host_override(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    ENV Bridge: override Spark backend base_url host via GEPETTO_SPARK_HOST.
    Config Layer (runtime.local.json) is SSOT; start.ps1 exports the host.
    Explicit id == SPARK_BACKEND_ID match only (no heuristic); preserves
    scheme/port/path. Unset -> config_dict unchanged (degraded default).
    """
    spark_host = os.environ.get("GEPETTO_SPARK_HOST")
    if not spark_host:
        return config_dict

    for backend in config_dict.get("backends", []):
        if backend.get("id") == SPARK_BACKEND_ID:
            original = backend["base_url"]
            backend["base_url"] = _replace_url_host(original, spark_host)
            break  # Explicit ID match — at most one hit

    return config_dict
