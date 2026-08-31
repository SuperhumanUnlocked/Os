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
  - "pip:pydantic"
---
"""

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

from Gepetto.config.models import (
    OllamaConfig as StaticOllamaConfig,
    RuntimeCapability,
    RuntimeConfig,
    RuntimeTargetConfig,
)

from .runtimes_schema import (
    CapabilitiesConfig,
    HealthConfig,
    HeavyConfig,
    OllamaConfig,
    OllamaModelConfig,
    ProfileConfig,
    RuntimesConfig,
    RuntimesContainerConfig,
    WarmupConfig,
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


def load_from_registry(
    store: "RegistryStore",
    runtime_config: RuntimeConfig | None = None,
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
            raise ConfigurationError(f"Cannot load runtime.json: {e}") from e

    if not isinstance(runtime_config, RuntimeConfig):
        raise ConfigurationError("typed RuntimeConfig is required")
    runtime_target = runtime_config.runtime_target

    all_instances = store.list_instances()
    ollama_config = _build_ollama_config(
        runtime_config.ollama, all_instances, runtime_target
    )

    heavy_config = _build_heavy_config(
        all_instances, runtime_target
    )

    logger.info(
        "Built RuntimesConfig from Registry: %d Heavy profiles, %d Ollama models",
        len(heavy_config.profiles),
        len(ollama_config.models),
    )

    return RuntimesConfig(
        runtime_target=runtime_target,
        runtimes=RuntimesContainerConfig(
            ollama=ollama_config,
            heavy=heavy_config,
        ),
    )


def _build_ollama_config(
    static_ollama: StaticOllamaConfig,
    all_instances: list,
    runtime_target: RuntimeTargetConfig,
) -> OllamaConfig:
    """Build OllamaConfig: endpoint from runtime.json, models from Registry."""
    endpoint = runtime_target.project(
        RuntimeCapability.OLLAMA_INFERENCE, static_ollama.endpoint
    ).endpoint
    health_url = runtime_target.project(
        RuntimeCapability.OLLAMA_INFERENCE, static_ollama.health_url
    ).endpoint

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
    all_instances: list,
    runtime_target: RuntimeTargetConfig,
) -> HeavyConfig:
    """Build HeavyConfig: health_defaults from runtime.json, profiles from Registry."""
    health_config = HealthConfig(
        backoff_sec=list(runtime_target.health_defaults.backoff_sec),
        timeout_sec=runtime_target.health_defaults.timeout_sec,
    )

    # Heavy profiles from Registry (everything that isn't Ollama)
    heavy_instances = [inst for inst in all_instances if inst.runtime != "ollama"]

    profiles = []
    for inst in heavy_instances:
        profile = _instance_to_profile(inst, runtime_target)
        if profile is not None:
            profiles.append(profile)

    return HeavyConfig(
        health_defaults=health_config,
        profiles=profiles,
    )


def _instance_to_profile(
    inst,
    runtime_target: RuntimeTargetConfig,
) -> ProfileConfig | None:
    """Convert a Registry RuntimeInstance to a ProfileConfig.

    Returns None if the instance cannot be converted (e.g., unsupported runtime).
    """
    endpoint = inst.endpoint or ""
    health_url = inst.health_url or ""

    if endpoint:
        endpoint = runtime_target.project(
            RuntimeCapability.HEAVY_INFERENCE, endpoint
        ).endpoint
    if health_url:
        health_url = runtime_target.project(
            RuntimeCapability.HEAVY_INFERENCE, health_url
        ).endpoint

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
