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

import logging
from typing import TYPE_CHECKING

from pydantic import ValidationError

from Gepetto.config.models import (
    OllamaConfig as StaticOllamaConfig,
)
from Gepetto.config.models import (
    RuntimeCapability,
    RuntimeConfig,
    RuntimeTargetConfig,
)
from Gepetto.EC.registry.models import RegistrySemanticError, RuntimeInstance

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


class RegistryProfileProjectionError(ConfigurationError):
    """Named sanitized failure for a Registry row that cannot be projected."""

    def __init__(self, profile_id: str, field: str) -> None:
        super().__init__(
            f"REGISTRY_PROFILE_PROJECTION_ERROR[{profile_id}.{field}]: "
            "invalid Registry profile value"
        )


def load_from_registry(
    store: "RegistryStore",
    runtime_config: RuntimeConfig | None = None,
) -> RuntimesConfig:
    """
    Build RuntimesConfig from Registry DB + runtime.json (YAML fallback retired).

    Registry owns profile semantics. Static runtime config supplies only
    MainHost connectivity and health timing outside the profile row.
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

    profiles = [
        _instance_to_profile(inst, runtime_target)
        for inst in heavy_instances
    ]

    return HeavyConfig(
        health_defaults=health_config,
        profiles=profiles,
    )


def _instance_to_profile(
    inst: RuntimeInstance,
    runtime_target: RuntimeTargetConfig,
) -> ProfileConfig:
    """Validate and project one authoritative Registry profile row."""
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

    # Context ceiling source: context_ui_max, the Assessment-Center-written
    # bound, since BL-050 AP-2. The legacy source max_seq_len is retained as
    # a column for backup round-trip but is no longer read here — it had no
    # writer tied to the launch evidence, so two columns claimed to be the
    # context ceiling and only one of them was maintained.
    #
    # ProfileConfig.max_seq_len keeps its name deliberately: it is the
    # Router's own vocabulary for the projected ceiling, consumed by the
    # truncation budget and by runtime_manager's resolved-context check.
    # Renaming the projection field would be a Router API change, which
    # this is not.
    max_seq_len = inst.context_ui_max
    if (
        isinstance(max_seq_len, bool)
        or not isinstance(max_seq_len, int)
        or max_seq_len < 1
    ):
        raise RegistryProfileProjectionError(
            inst.runtime_profile_id, "context_ui_max"
        )

    try:
        raw = inst.capabilities_dict
        known = {
            key: flag
            for key, flag in raw.items()
            if key in CapabilitiesConfig.model_fields
        }
        caps = CapabilitiesConfig(**known)
    except (RegistrySemanticError, ValidationError):
        raise RegistryProfileProjectionError(
            inst.runtime_profile_id, "capabilities"
        ) from None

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
            max_seq_len=max_seq_len,
            warmup=WarmupConfig(
                prompt=inst.warmup_prompt,
                max_tokens=inst.warmup_max_tokens,
                timeout_sec=inst.warmup_timeout_sec,
            ),
            capabilities=caps,
        )
    except ValidationError as error:
        location = error.errors(include_url=False, include_context=False)[0].get(
            "loc", ("profile",)
        )
        field = ".".join(str(part) for part in location) or "profile"
        raise RegistryProfileProjectionError(
            inst.runtime_profile_id, field
        ) from None
