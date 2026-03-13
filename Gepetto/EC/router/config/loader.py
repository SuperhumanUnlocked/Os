"""
---
Header_Standard: "V1.4"
Title: "Router Configuration Loader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.ConfigLoader"
FilePath: "Gepetto/services/router/config/loader.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Configuration loader with precedence: Env > YAML > Default. Handles
  environment variable overrides with JSON parsing for whitelisted keys.
DocID: "d4e5f67890abcdef1234567890a1b2c3"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.ConfigSchema"
DependsOn:
  - "pip:pydantic@2.5.0"
  - "pip:pyyaml@6.0.1"
---
"""

import os
import json
import yaml
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlsplit, urlunsplit
from .schema import RouterConfig


# Whitelisted keys for JSON parsing from environment variables
# ONLY these keys get JSON parsing - everything else stays literal string
JSON_PARSE_WHITELIST = {"cors_origins"}

# Explicit backend ID for Spark host override (no heuristic matching)
SPARK_BACKEND_ID = "spark-ollama"


def load_config(config_path: str = "router.yaml") -> RouterConfig:
    """
    Load router configuration with precedence: Env > YAML > Default.
    
    Environment variables follow pattern: ROUTER_<SECTION>_<KEY>
    Example: ROUTER_RUNTIME_PORT=8001 overrides runtime.port from YAML
    
    JSON parsing only for whitelisted keys (cors_origins).
    All other env vars are treated as literal strings.
    
    Args:
        config_path: Path to router.yaml (default: 'router.yaml' in current dir)
    
    Returns:
        Validated RouterConfig instance
    
    Raises:
        FileNotFoundError: If config_path doesn't exist
        ValueError: If configuration is invalid
        yaml.YAMLError: If YAML syntax is invalid
    """
    # Load YAML file
    config_file = Path(config_path)
    if not config_file.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    
    with open(config_file, 'r') as f:
        try:
            config_dict = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"Invalid YAML syntax in {config_path}: {e}")
    
    if not isinstance(config_dict, dict):
        raise ValueError(f"Config file must contain a YAML object, got {type(config_dict)}")
    
    # Apply environment variable overrides
    config_dict = _apply_env_overrides(config_dict)
    
    # Apply Spark host override from central Config Layer
    config_dict = _apply_spark_host_override(config_dict)
    
    # Validate and return with Pydantic
    try:
        return RouterConfig(**config_dict)
    except Exception as e:
        raise ValueError(f"Invalid configuration: {e}")


def _apply_env_overrides(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Apply environment variable overrides to config dict.
    
    Scans for ROUTER_* environment variables and applies them with precedence.
    JSON parsing only for keys in JSON_PARSE_WHITELIST.
    
    Environment variable format: ROUTER_<SECTION>_<KEY>
    Examples:
    - ROUTER_RUNTIME_PORT=9999 → runtime.port = 9999
    - ROUTER_RUNTIME_CORS_ORIGINS='["http://example.com"]' → runtime.cors_origins = ["http://example.com"]
    
    Args:
        config_dict: Base configuration from YAML
    
    Returns:
        Configuration dict with environment overrides applied
    """
    # Scan environment for ROUTER_* variables
    for env_key, env_value in os.environ.items():
        if not env_key.startswith("ROUTER_"):
            continue
        
        # Parse env key: ROUTER_SECTION_KEY → section.key
        parts = env_key[7:].lower().split("_", 1)  # Remove "ROUTER_" prefix
        
        if len(parts) != 2:
            continue  # Invalid format, skip
        
        section, key = parts
        
        # Ensure section exists in config
        if section not in config_dict:
            config_dict[section] = {}
        
        # Determine if we should JSON parse this key
        if key in JSON_PARSE_WHITELIST:
            # JSON parse for whitelisted keys
            try:
                parsed_value = json.loads(env_value)
                config_dict[section][key] = parsed_value
            except json.JSONDecodeError:
                # If JSON parsing fails, treat as literal string (will likely fail validation)
                config_dict[section][key] = env_value
        else:
            # For non-whitelisted keys, try to infer type
            # Try int first, then float, then bool, then string
            try:
                # Try integer
                config_dict[section][key] = int(env_value)
            except ValueError:
                try:
                    # Try float
                    config_dict[section][key] = float(env_value)
                except ValueError:
                    # Try boolean
                    if env_value.lower() in ("true", "false"):
                        config_dict[section][key] = env_value.lower() == "true"
                    else:
                        # Default to string
                        config_dict[section][key] = env_value
    
    return config_dict


def _replace_url_host(url: str, new_host: str) -> str:
    """
    Replace host in URL, preserving scheme, port, and path.
    
    Args:
        url: Original URL (e.g., 'http://127.0.0.1:11434')
        new_host: New hostname or IP (e.g., '192.168.50.197')
    
    Returns:
        URL with replaced host (e.g., 'http://192.168.50.197:11434')
    """
    parsed = urlsplit(url)
    new_netloc = f"{new_host}:{parsed.port}" if parsed.port else new_host
    return urlunsplit(parsed._replace(netloc=new_netloc))


def _apply_spark_host_override(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Override Spark backend base_url host via GEPETTO_SPARK_HOST.
    
    Part of the ENV Bridge (Phase 2.10.5, Triangle Review Decision #17).
    The central Config Layer (runtime.local.json) is the Single Source of Truth
    for machine-specific values. start.ps1 extracts the Spark host and exports
    it as GEPETTO_SPARK_HOST. This function applies it to the Router config.
    
    Only affects the backend with id == SPARK_BACKEND_ID (explicit match,
    no heuristic). Preserves scheme, port, and path from YAML.
    
    If GEPETTO_SPARK_HOST is not set, config_dict is returned unchanged
    (safe default / degraded mode).
    
    Args:
        config_dict: Configuration dict after YAML load + ENV overrides
    
    Returns:
        Configuration dict with Spark backend URL updated (or unchanged)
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
