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
  Configuration loader for runtimes. Primary path: Registry DB + runtime.json
  (AP-4). Fallback: runtimes.yaml with path expansion and Pydantic validation.
  YAML fallback is temporary scaffolding, removed in AP-7.
DocID: "runtimes-loader-2925-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Config.RuntimesSchema"
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.Config.Loader"
DependsOn:
  - "pip:pydantic@2.5.0"
  - "pip:pyyaml@6.0.1"
---

Purpose: Load runtimes config from Registry DB (primary) or runtimes.yaml (fallback).
"""

import json
import os
import logging
from pathlib import Path
from typing import Optional, TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

import yaml
from pydantic import ValidationError

from .runtimes_schema import (
    RuntimesConfig,
    RuntimesContainerConfig,
    SparkConfig,
    SSHConfig,
    OllamaConfig,
    OllamaModelConfig,
    HeavyConfig,
    HealthConfig,
    ProfileConfig,
    WarmupConfig,
    CapabilitiesConfig,
)

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


class ConfigurationError(Exception):
    """Raised when configuration loading or validation fails."""
    pass


# ============================================================================
# Path Expansion (shared by YAML and Registry paths)
# ============================================================================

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


# ============================================================================
# PRIMARY: Load from Registry DB + runtime.json (AP-4)
# ============================================================================

def load_from_registry(
    store: "RegistryStore",
    runtime_config: dict | None = None,
) -> RuntimesConfig:
    """
    Build RuntimesConfig from Registry DB + runtime.json infrastructure config.

    This is the primary loading path after AP-4. The YAML fallback
    (load_runtimes) is temporary scaffolding removed in AP-7.

    Config Priority Rule (Concept §3.13):
      1. Instance field in Registry DB       (highest — profile data)
      2. Runtime-specific global default     (runtime.json — infra config)
      3. System default in code              (lowest)

    Args:
        store: Open RegistryStore instance.
        runtime_config: Pre-loaded runtime.json dict (for testing).
                        If None, loads via Gepetto.config.loader.

    Returns:
        Validated RuntimesConfig with profiles from Registry.

    Raises:
        ConfigurationError: If runtime.json cannot be loaded or is invalid.
    """
    # Load runtime.json for infrastructure config
    if runtime_config is None:
        try:
            from Gepetto.config.loader import load_config as load_gepetto_config
            runtime_config = load_gepetto_config()
        except Exception as e:
            raise ConfigurationError(f"Cannot load runtime.json: {e}")

    spark_section = runtime_config.get("spark", {})
    ollama_section = runtime_config.get("ollama", {})

    # GEPETTO_SPARK_HOST override (same mechanism as YAML path)
    env_spark_host = os.environ.get("GEPETTO_SPARK_HOST")

    # --- SparkConfig from runtime.json ---
    spark_config = _build_spark_config(spark_section, env_spark_host)

    # --- OllamaConfig from runtime.json + Registry ---
    all_instances = store.list_instances_with_models()
    ollama_config = _build_ollama_config(ollama_section, all_instances, env_spark_host)

    # --- HeavyConfig from runtime.json + Registry ---
    heavy_config = _build_heavy_config(spark_section, all_instances, env_spark_host)

    logger.info(
        "Built RuntimesConfig from Registry: %d Heavy profiles, %d Ollama models",
        len(heavy_config.profiles),
        len(ollama_config.models),
    )

    return RuntimesConfig(
        spark=spark_config,
        runtimes=RuntimesContainerConfig(
            ollama=ollama_config,
            heavy=heavy_config,
        ),
    )


def _build_spark_config(spark_section: dict, env_spark_host: str | None) -> SparkConfig:
    """Build SparkConfig from runtime.json spark section."""
    ssh_dict = dict(spark_section.get("ssh", {}))

    # Expand paths (same as YAML path)
    if ssh_dict.get("key_path"):
        ssh_dict["key_path"] = expand_path(ssh_dict["key_path"])
    if ssh_dict.get("known_hosts_path"):
        ssh_dict["known_hosts_path"] = expand_path(ssh_dict["known_hosts_path"])

    host = spark_section.get("host", "127.0.0.1")
    if env_spark_host:
        host = env_spark_host

    return SparkConfig(
        host=host,
        ssh=SSHConfig(**ssh_dict),
        scripts_dir=spark_section.get("scripts_dir", "/opt/gepetto/profiles"),
        agent_port=spark_section.get("agent_port", 8000),
    )


def _build_ollama_config(
    ollama_section: dict,
    all_instances: list,
    env_spark_host: str | None,
) -> OllamaConfig:
    """Build OllamaConfig: endpoint from runtime.json, models from Registry."""
    endpoint = ollama_section.get("endpoint", "http://127.0.0.1:11434")
    health_url = ollama_section.get("health_url", f"{endpoint}/api/tags")

    if env_spark_host:
        endpoint = _replace_url_host(endpoint, env_spark_host)
        health_url = _replace_url_host(health_url, env_spark_host)

    models = [
        OllamaModelConfig(id=inst.model_id, display=inst.display_name)
        for inst in all_instances
        if inst.runtime == "ollama"
    ]

    return OllamaConfig(
        endpoint=endpoint,
        health_url=health_url,
        models=models,
    )


def _build_heavy_config(
    spark_section: dict,
    all_instances: list,
    env_spark_host: str | None,
) -> HeavyConfig:
    """Build HeavyConfig: health_defaults from runtime.json, profiles from Registry."""
    # Health defaults
    health_dict = spark_section.get("health_defaults", {})
    try:
        health_config = HealthConfig(**health_dict) if health_dict else HealthConfig()
    except ValidationError:
        logger.warning("Invalid health_defaults in runtime.json, using defaults")
        health_config = HealthConfig()

    # Heavy profiles from Registry (everything that isn't Ollama)
    heavy_instances = [inst for inst in all_instances if inst.runtime != "ollama"]

    profiles = []
    for inst in heavy_instances:
        profile = _instance_to_profile(inst, env_spark_host)
        if profile is not None:
            profiles.append(profile)

    return HeavyConfig(
        health_defaults=health_config,
        profiles=profiles,
    )


def _instance_to_profile(inst, env_spark_host: str | None) -> ProfileConfig | None:
    """Convert a Registry InstanceWithModel to a ProfileConfig.

    Returns None if the instance cannot be converted (e.g., unsupported runtime).
    """
    endpoint = inst.endpoint or ""
    health_url = inst.health_url or ""

    if env_spark_host and endpoint:
        endpoint = _replace_url_host(endpoint, env_spark_host)
    if env_spark_host and health_url:
        health_url = _replace_url_host(health_url, env_spark_host)

    # Parse capabilities JSON → CapabilitiesConfig
    caps = CapabilitiesConfig()
    try:
        raw = json.loads(inst.capabilities) if inst.capabilities else {}
        # Only pass fields that CapabilitiesConfig knows
        known = {k: v for k, v in raw.items() if k in CapabilitiesConfig.model_fields}
        if known:
            caps = CapabilitiesConfig(**known)
    except (json.JSONDecodeError, TypeError, ValidationError):
        pass

    try:
        return ProfileConfig(
            id=inst.runtime_profile_id,
            runtime=inst.runtime,
            display=inst.display_name,
            model_name=inst.model_id,
            endpoint=endpoint,
            health_url=health_url,
            container_name=inst.container_name or "",
            start_script=inst.start_script or "",
            stop_script=inst.stop_script or "",
            max_seq_len=inst.max_seq_len or 8192,
            warmup=WarmupConfig(
                prompt=inst.warmup_prompt or "Hi",
                max_tokens=inst.warmup_max_tokens or 8,
                timeout_sec=inst.warmup_timeout_sec or 30,
            ),
            capabilities=caps,
        )
    except ValidationError as e:
        # e.g., unsupported runtime type (sglang future)
        logger.warning(
            "Skipping instance %s: Pydantic validation failed: %s",
            inst.runtime_profile_id, e,
        )
        return None


# ============================================================================
# FALLBACK: Load from runtimes.yaml (temporary, removed in AP-7)
# ============================================================================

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
    Load runtimes configuration from YAML (fallback path).

    After AP-4 this is only used when Registry DB is missing.
    Removed in AP-7.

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


def set_runtimes_config(config: RuntimesConfig) -> None:
    """
    Set the cached RuntimesConfig (AP-4: used by service.py after Registry load).

    Allows service.py to inject the Registry-built config into the singleton
    so that other code (e.g., root endpoint) calling get_runtimes_config()
    gets the correct config regardless of source.
    """
    global _cached_config
    _cached_config = config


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
