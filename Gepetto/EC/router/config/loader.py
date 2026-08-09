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

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlsplit, urlunsplit

import yaml

from Gepetto.config.loader import load_config as gepetto_load_config

from .schema import RouterConfig

logger = logging.getLogger(__name__)


# Only these keys are JSON-parsed from env; all else stays literal.
JSON_PARSE_WHITELIST = {"cors_origins"}

# Explicit backend ID for Spark host override (no heuristic matching)
SPARK_BACKEND_ID = "spark-ollama"

# Fallbacks when the Gepetto config layer is unreachable. They mirror
# config/runtime.json services.router.port / services.access.{host,port}; the
# CORS default must never degrade to empty or the Workbench UI loses Access.
DEFAULT_RUNTIME_PORT = 8000
DEFAULT_ACCESS_ORIGIN = "http://127.0.0.1:8100"


def load_config(config_path: str = "router.yaml") -> RouterConfig:
    """
    Load router config with precedence: env > Gepetto config layer > YAML > default.
    Env pattern ROUTER_<SECTION>_<KEY> (e.g. ROUTER_RUNTIME_PORT=8001).
    JSON parsing only for whitelisted keys (cors_origins); all else literal.
    """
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
    config_dict = _apply_env_overrides(config_dict)
    config_dict = _apply_spark_host_override(config_dict)

    try:
        return RouterConfig(**config_dict)
    except Exception as e:
        raise ValueError(f"Invalid configuration: {e}") from e


def _apply_gepetto_config(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Source the listen port and the Access CORS origin from the Gepetto config
    layer (runtime.json -> runtime.local.json -> ENV), which owns every port.

    router.yaml carries neither literal; any cors_origins it does list are kept
    as extras after the derived Access origin. Applied before the ROUTER_* env
    pass so an explicit ROUTER_RUNTIME_PORT still wins. A config without a
    ``runtime`` section is left untouched so schema validation still rejects it.
    """
    runtime = config_dict.get("runtime")
    if not isinstance(runtime, dict):
        return config_dict

    try:
        gepetto = gepetto_load_config()
    except Exception as e:
        logger.warning("Gepetto config layer unavailable, using defaults: %s", e)
        gepetto = {}

    services = gepetto.get("services", {})
    router_svc = services.get("router") or {}
    access_svc = services.get("access") or {}

    runtime["port"] = int(router_svc.get("port") or DEFAULT_RUNTIME_PORT)

    if access_svc.get("host") and access_svc.get("port"):
        access_origin = f"http://{access_svc['host']}:{access_svc['port']}"
    else:
        access_origin = DEFAULT_ACCESS_ORIGIN
    extras = [o for o in runtime.get("cors_origins", []) if o != access_origin]
    runtime["cors_origins"] = [access_origin, *extras]

    return config_dict


def _apply_env_overrides(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Apply ROUTER_* env overrides. Format ROUTER_<SECTION>_<KEY>.
    e.g. ROUTER_RUNTIME_PORT=9999 -> runtime.port = 9999.
    JSON parsing only for keys in JSON_PARSE_WHITELIST.
    """
    for env_key, env_value in os.environ.items():
        if not env_key.startswith("ROUTER_"):
            continue
        
        # Parse env key: ROUTER_SECTION_KEY → section.key
        parts = env_key[7:].lower().split("_", 1)

        if len(parts) != 2:
            continue

        section, key = parts

        if section not in config_dict:
            config_dict[section] = {}

        if key in JSON_PARSE_WHITELIST:
            try:
                parsed_value = json.loads(env_value)
                config_dict[section][key] = parsed_value
            except json.JSONDecodeError:
                # Fallback to literal string (will likely fail validation)
                config_dict[section][key] = env_value
        else:
            # Infer type: int -> float -> bool -> str.
            try:
                config_dict[section][key] = int(env_value)
            except ValueError:
                try:
                    config_dict[section][key] = float(env_value)
                except ValueError:
                    if env_value.lower() in ("true", "false"):
                        config_dict[section][key] = env_value.lower() == "true"
                    else:
                        config_dict[section][key] = env_value
    
    return config_dict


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
