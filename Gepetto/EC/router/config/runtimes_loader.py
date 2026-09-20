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
  Fallback path retired. Spark transport: Agent2 HTTP (no SSH). Owns the one
  Heavy projection pass: a row that cannot be projected is refused on its own
  and recorded, an unreadable Registry still propagates.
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
from dataclasses import dataclass
from enum import Enum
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


class ProfileProjectionErrorCode(str, Enum):
    """Closed code set for a contained per-row projection failure.

    One member, because there is exactly one contained failure: a row whose
    values the Router refuses to project. It is an enum and not a free string
    so that a later consumer branches on a value this module owns rather than
    on log prose — AP-3B/AP-4 read this record, they do not read the message.
    Widening the set is a deliberate edit here, never an accident at a raise
    site.
    """

    PROJECTION_INVALID = "REGISTRY_PROFILE_PROJECTION_ERROR"


class RegistryProfileProjectionError(ConfigurationError):
    """Named sanitized failure for a Registry row that cannot be projected.

    The identifying facts are attributes as well as message text. They were
    formatted into the string and then thrown away, which forced every reader
    to parse prose back into structure; the containment step below needs them
    as data.
    """

    error_code = ProfileProjectionErrorCode.PROJECTION_INVALID

    def __init__(self, profile_id: str, field: str) -> None:
        super().__init__(
            f"{self.error_code.value}[{profile_id}.{field}]: "
            "invalid Registry profile value"
        )
        self.profile_id = profile_id
        self.field = field


@dataclass(frozen=True)
class ProfileProjectionIssue:
    """One row's contained projection failure, as structure rather than prose.

    Frozen because it is a fact about one completed pass, not a mutable
    accumulator: a repaired row does not get its issue edited, it simply has
    no issue in the next pass.
    """

    runtime_profile_id: str
    error_code: ProfileProjectionErrorCode
    field: str


@dataclass(frozen=True)
class HeavyProjection:
    """The complete result of ONE Heavy projection pass.

    Both halves come from the same pass and are only meaningful together:
    `profiles` is what the Router can serve, `issues` is what it refused and
    why. Tuples because a pass is finished when it is returned — a caller that
    wants a newer answer runs another pass, it does not append to this one.
    """

    profiles: tuple[ProfileConfig, ...]
    issues: tuple[ProfileProjectionIssue, ...]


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

    heavy_projection = project_heavy_profiles(all_instances, runtime_target)
    heavy_config = _build_heavy_config(heavy_projection, runtime_target)

    logger.info(
        "Built RuntimesConfig from Registry: %d Heavy profiles, %d Ollama "
        "models, %d unprojectable rows",
        len(heavy_config.profiles),
        len(ollama_config.models),
        len(heavy_projection.issues),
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


def project_heavy_profiles(
    all_instances: list,
    runtime_target: RuntimeTargetConfig,
) -> HeavyProjection:
    """Project the Heavy subset of Registry rows, one row at a time.

    THE Heavy projection pass. Both producers of Heavy profiles — the boot
    loader below and `RuntimeManager._get_live_profiles` — call this and
    nothing else, so boot and the live read cannot answer differently about
    the same database. They used to hold two copies of the same loop, and only
    one of them was ever going to be fixed.

    Containment is per row and by TYPE, not by breadth. A
    `RegistryProfileProjectionError` says one row's values are unusable, which
    is a fact about that row: it is recorded and the pass continues. Every
    other exception propagates untouched — an unreadable database, a bug in
    the projection, an error this module has never seen — because none of
    those are statements about a single row, and swallowing them here is how a
    Router comes up serving silence and calls it success.

    The returned issue list is the result of THIS pass. It is not a log and it
    is never appended to: a row repaired between two passes simply does not
    appear in the second one.
    """
    profiles: list[ProfileConfig] = []
    issues: list[ProfileProjectionIssue] = []

    for inst in all_instances:
        # Heavy is everything that is not Ollama — the same boundary both
        # callers drew for themselves before this step existed.
        if inst.runtime == "ollama":
            continue
        try:
            profiles.append(_instance_to_profile(inst, runtime_target))
        except RegistryProfileProjectionError as error:
            logger.warning(
                "Registry profile %r is not projectable (%s, field %r); it is "
                "omitted from this pass and no other profile is affected",
                error.profile_id,
                error.error_code.value,
                error.field,
            )
            issues.append(
                ProfileProjectionIssue(
                    runtime_profile_id=error.profile_id,
                    error_code=error.error_code,
                    field=error.field,
                )
            )

    return HeavyProjection(profiles=tuple(profiles), issues=tuple(issues))


def _build_heavy_config(
    projection: HeavyProjection,
    runtime_target: RuntimeTargetConfig,
) -> HeavyConfig:
    """Assemble HeavyConfig: health_defaults from runtime.json, profiles from
    the pass that already decided which rows are servable."""
    health_config = HealthConfig(
        backoff_sec=list(runtime_target.health_defaults.backoff_sec),
        timeout_sec=runtime_target.health_defaults.timeout_sec,
    )

    return HeavyConfig(
        health_defaults=health_config,
        profiles=list(projection.profiles),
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
