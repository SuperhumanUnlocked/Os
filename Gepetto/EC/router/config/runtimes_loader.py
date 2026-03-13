"""
---
Header_Standard: "V1.4"
Title: "Runtimes Configuration Loader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Config.RuntimesLoader"
FilePath: "Gepetto/services/router/config/runtimes_loader.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Configuration loader for runtimes.yaml with path expansion (%USERPROFILE%, ~)
  and fallback to router.yaml (deprecated). Validates against Pydantic schema.
DocID: "runtimes-loader-2925-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Config.RuntimesSchema"
DependsOn:
  - "pip:pydantic@2.5.0"
  - "pip:pyyaml@6.0.1"
---

Purpose: Load and validate runtimes.yaml for Phase 2.9.2.1 Multi-Runtime Support
"""

import os
import logging
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

import yaml
from pydantic import ValidationError

from .runtimes_schema import RuntimesConfig

logger = logging.getLogger(__name__)


class ConfigurationError(Exception):
    """Raised when configuration loading or validation fails."""
    pass


def expand_path(path: str) -> str:
    """
    Expand Windows and Unix path variables.
    
    Supports:
    - %USERPROFILE% (Windows)
    - %HOME% (Windows alternative)
    - ~ (Unix style)
    
    Args:
        path: Path string potentially containing variables
    
    Returns:
        Expanded absolute path
    """
    # Windows-style environment variables
    if "%USERPROFILE%" in path:
        userprofile = os.environ.get("USERPROFILE", "")
        path = path.replace("%USERPROFILE%", userprofile)
    if "%HOME%" in path:
        home = os.environ.get("HOME", os.environ.get("USERPROFILE", ""))
        path = path.replace("%HOME%", home)
    
    # Unix-style tilde expansion
    path = os.path.expanduser(path)
    
    # Normalize path separators and resolve
    return str(Path(path).resolve())


def _expand_paths_in_config(config_dict: dict) -> dict:
    """
    Recursively expand path variables in SSH config section.
    
    Only expands known path fields to avoid unintended modifications.
    """
    if "spark" in config_dict and "ssh" in config_dict["spark"]:
        ssh = config_dict["spark"]["ssh"]
        if "key_path" in ssh and ssh["key_path"]:
            ssh["key_path"] = expand_path(ssh["key_path"])
        if "known_hosts_path" in ssh and ssh["known_hosts_path"]:
            ssh["known_hosts_path"] = expand_path(ssh["known_hosts_path"])
    return config_dict


def load_runtimes(config_path: Optional[str] = None) -> RuntimesConfig:
    """
    Load runtimes configuration with path expansion and fallback.
    
    Loading precedence:
    1. Explicit config_path if provided
    2. runtimes.yaml in config directory
    3. FALLBACK: router.yaml (deprecated, logs warning)
    
    Args:
        config_path: Optional explicit path to config file
    
    Returns:
        Validated RuntimesConfig instance
    
    Raises:
        ConfigurationError: If no config found or validation fails
    """
    config_dir = Path(__file__).parent
    
    # Determine which config file to load
    if config_path:
        config_file = Path(config_path)
        if not config_file.exists():
            raise ConfigurationError(f"Config file not found: {config_path}")
    else:
        # Try runtimes.yaml first
        runtimes_path = config_dir / "runtimes.yaml"
        router_path = config_dir / "router.yaml"
        
        if runtimes_path.exists():
            config_file = runtimes_path
            logger.info(f"Loading config from {config_file}")
        elif router_path.exists():
            config_file = router_path
            logger.warning(
                f"runtimes.yaml not found, falling back to router.yaml (deprecated). "
                f"Please migrate to runtimes.yaml format."
            )
        else:
            raise ConfigurationError(
                f"No configuration file found. Expected: {runtimes_path} or {router_path}"
            )
    
    # Load YAML
    try:
        with open(config_file, "r", encoding="utf-8") as f:
            config_dict = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigurationError(f"Invalid YAML syntax in {config_file}: {e}")
    
    if not isinstance(config_dict, dict):
        raise ConfigurationError(
            f"Config file must contain a YAML object, got {type(config_dict).__name__}"
        )
    
    # Expand paths
    config_dict = _expand_paths_in_config(config_dict)
    
    # Apply Spark host override from central Config Layer
    config_dict = _apply_spark_host_override(config_dict)
    
    # Validate with Pydantic
    try:
        return RuntimesConfig(**config_dict)
    except ValidationError as e:
        # Format validation errors nicely
        errors = []
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            msg = err["msg"]
            errors.append(f"  - {loc}: {msg}")
        
        error_list = "\n".join(errors)
        raise ConfigurationError(
            f"Configuration validation failed for {config_file}:\n{error_list}"
        )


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


def _apply_spark_host_override(config_dict: dict) -> dict:
    """
    Override Spark-related hosts via GEPETTO_SPARK_HOST.
    
    Part of the ENV Bridge (Phase 2.10.5, Triangle Review Decision #17).
    The central Config Layer (runtime.local.json) is the Single Source of Truth
    for machine-specific values. start.ps1 exports GEPETTO_SPARK_HOST.
    
    Affects:
    1. spark.host (direct field replacement)
    2. runtimes.ollama.endpoint (URL host replacement)
    3. runtimes.ollama.health_url (URL host replacement)
    4. All Heavy profile endpoint + health_url (URL host replacement)
    
    Preserves scheme, port, and path in all URLs.
    If GEPETTO_SPARK_HOST is not set, config_dict is returned unchanged.
    """
    spark_host = os.environ.get("GEPETTO_SPARK_HOST")
    if not spark_host:
        return config_dict

    # 1. Direct field: spark.host
    if "spark" in config_dict:
        config_dict["spark"]["host"] = spark_host

    # 2. Ollama endpoints
    runtimes = config_dict.get("runtimes", {})
    ollama = runtimes.get("ollama", {})
    if "endpoint" in ollama:
        ollama["endpoint"] = _replace_url_host(ollama["endpoint"], spark_host)
    if "health_url" in ollama:
        ollama["health_url"] = _replace_url_host(ollama["health_url"], spark_host)

    # 3. Heavy profile endpoints
    heavy = runtimes.get("heavy", {})
    for profile in heavy.get("profiles", []):
        if "endpoint" in profile:
            profile["endpoint"] = _replace_url_host(profile["endpoint"], spark_host)
        if "health_url" in profile:
            profile["health_url"] = _replace_url_host(profile["health_url"], spark_host)

    return config_dict


# ============================================================================
# Module-level singleton for convenience
# ============================================================================

_cached_config: Optional[RuntimesConfig] = None


def get_runtimes_config(reload: bool = False) -> RuntimesConfig:
    """
    Get runtimes configuration (singleton pattern).
    
    Args:
        reload: Force reload from disk
    
    Returns:
        Cached RuntimesConfig instance
    """
    global _cached_config
    if _cached_config is None or reload:
        _cached_config = load_runtimes()
    return _cached_config


# ============================================================================
# CLI Entry Point (for testing)
# ============================================================================

if __name__ == "__main__":
    import sys
    
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    
    try:
        config = load_runtimes()
        print(f"✓ Config loaded successfully")
        print(f"  Version: {config.version}")
        print(f"  Spark Host: {config.spark.host}")
        print(f"  SSH Key: {config.spark.ssh.key_path}")
        print(f"  Known Hosts: {config.spark.ssh.known_hosts_path}")
        print(f"  Scripts Dir: {config.spark.scripts_dir}")
        print(f"  Ollama Endpoint: {config.runtimes.ollama.endpoint}")
        print(f"  Ollama Models: {len(config.runtimes.ollama.models)}")
        print(f"  Heavy Profiles: {len(config.runtimes.heavy.profiles)}")
        
        # List profiles
        for p in config.runtimes.heavy.profiles:
            print(f"    - {p.id} ({p.runtime}): {p.display}")
        
        sys.exit(0)
    except ConfigurationError as e:
        print(f"✗ Configuration Error:\n{e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"✗ Unexpected Error: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
