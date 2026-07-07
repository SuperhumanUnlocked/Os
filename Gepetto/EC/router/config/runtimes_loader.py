"""
---
Header_Standard: "V1.4"
Title: "Runtimes Configuration Loader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.Config.RuntimesLoader"
FilePath: "Gepetto/EC/router/config/runtimes_loader.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Configuration loader for runtimes. Primary path: Registry DB + runtime.json.
  Fallback path retired. Spark transport: Agent2 HTTP (no SSH).
DocID: "runtimes-loader-2925-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.Config.RuntimesSchema"
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.Config.Loader"
DependsOn:
  - "pip:pydantic@2.5.0"
---
"""

import json
import os
import logging
from pathlib import Path
from typing import Optional, TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from pydantic import ValidationError

from .runtimes_schema import (
    RuntimesConfig,
    RuntimesContainerConfig,
    SparkConfig,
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
    pass


def expand_path(path: str) -> str:
    """
    Expand path variables to an absolute path.
    Supports %USERPROFILE% and %HOME% (Windows) and ~ (Unix).
    """
    if "%USERPROFILE%" in path:
        userprofile = os.environ.get("USERPROFILE", "")
        path = path.replace("%USERPROFILE%", userprofile)
    if "%HOME%" in path:
        home = os.environ.get("HOME", os.environ.get("USERPROFILE", ""))
        path = path.replace("%HOME%", home)

    path = os.path.expanduser(path)

    return str(Path(path).resolve())


def _replace_url_host(url: str, new_host: str) -> str:
    """Replace host in URL, preserving scheme, port, and path."""
    parsed = urlsplit(url)
    new_netloc = f"{new_host}:{parsed.port}" if parsed.port else new_host
    return urlunsplit(parsed._replace(netloc=new_netloc))


def load_from_registry(
    store: "RegistryStore",
    runtime_config: dict | None = None,
) -> RuntimesConfig:
    """
    Build RuntimesConfig from Registry DB + runtime.json (YAML fallback retired).

    Config Priority Rule:
      1. Instance field in Registry DB     (highest — profile data)
      2. Runtime global default            (runtime.json — infra config)
      3. System default in code            (lowest)
    """
    if runtime_config is None:
        try:
            from Gepetto.config.loader import load_config as load_gepetto_config
            runtime_config = load_gepetto_config()
        except Exception as e:
            raise ConfigurationError(f"Cannot load runtime.json: {e}")

    spark_section = runtime_config.get("spark", {})
    ollama_section = runtime_config.get("ollama", {})

    env_spark_host = os.environ.get("GEPETTO_SPARK_HOST")

    spark_config = _build_spark_config(spark_section, env_spark_host)

    all_instances = store.list_instances()
    ollama_config = _build_ollama_config(ollama_section, all_instances, env_spark_host)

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
    """Build SparkConfig from runtime.json spark section (Agent2 HTTP, no SSH)."""
    host = spark_section.get("host", "127.0.0.1")
    if env_spark_host:
        host = env_spark_host

    return SparkConfig(
        host=host,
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
        OllamaModelConfig(id=inst.model_id, display=inst.model_display_name)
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
    """Convert a Registry RuntimeInstance to a ProfileConfig.

    Returns None if the instance cannot be converted (e.g., unsupported runtime).
    """
    endpoint = inst.endpoint or ""
    health_url = inst.health_url or ""

    if env_spark_host and endpoint:
        endpoint = _replace_url_host(endpoint, env_spark_host)
    if env_spark_host and health_url:
        health_url = _replace_url_host(health_url, env_spark_host)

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
            display=inst.model_display_name,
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

