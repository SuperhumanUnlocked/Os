"""Domain-scoped typed projections for the static MainHost configuration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
)

from .errors import RuntimeEndpointProjectionError

Port = Annotated[StrictInt, Field(ge=1, le=65535)]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
NonEmptyString = Annotated[StrictStr, Field(min_length=1)]


class _DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RuntimePaths(_DomainModel):
    logs_dir: Path
    data_dir: Path
    caddy_bin: Path
    caddyfile: Path
    ui_root: Path


class ServiceEndpoint(_DomainModel):
    host: NonEmptyString
    port: Port

    @property
    def http_url(self) -> str:
        return f"http://{self.host}:{self.port}"


CONTROL_SURFACE_HOST = "127.0.0.1"


def _require_control_surface_host(value: str, service: str, env_var: str) -> str:
    """BL-160: the Router control surface is unauthenticated; exact literal only."""
    if value == CONTROL_SURFACE_HOST:
        return value
    raise ValueError(
        f"services.{service}.host={value!r} rejected: the Router control surface "
        f"is unauthenticated and must stay local; {service} must bind "
        f"{CONTROL_SURFACE_HOST!r}. Fix runtime.local.json "
        f"(services.{service}.host) or {env_var}."
    )


class RouterEndpoint(ServiceEndpoint):
    @field_validator("host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        return _require_control_surface_host(value, "router", "GEPETTO_ROUTER_HOST")


class CaddyEndpoint(ServiceEndpoint):
    @field_validator("host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        return _require_control_surface_host(value, "caddy", "GEPETTO_CADDY_HOST")


class MainHostServices(_DomainModel):
    access: ServiceEndpoint
    router: RouterEndpoint
    m2: ServiceEndpoint
    workerbee: ServiceEndpoint
    caddy: CaddyEndpoint


class MainHostConfig(_DomainModel):
    paths: RuntimePaths
    services: MainHostServices


class RuntimeHealthDefaults(_DomainModel):
    backoff_sec: tuple[Annotated[StrictInt, Field(ge=0)], ...]
    timeout_sec: PositiveInt


class RuntimeTarget(str, Enum):
    DEFAULT = "runtime.default"


class RuntimeCapability(str, Enum):
    AGENT_CONTROL = "agent.control"
    OLLAMA_INFERENCE = "ollama.inference"
    HEAVY_INFERENCE = "heavy.inference"


class NetworkContext(str, Enum):
    MAINHOST = "mainhost"


class RoutableEndpointProjection(_DomainModel):
    target: RuntimeTarget
    capability: RuntimeCapability
    network_context: NetworkContext
    endpoint: NonEmptyString


class RuntimeTargetConfig(_DomainModel):
    """Current supplier input plus device-neutral MainHost projection logic."""

    endpoint: NonEmptyString
    health_defaults: RuntimeHealthDefaults

    @field_validator("endpoint")
    @classmethod
    def _valid_endpoint(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("must be a valid HTTP endpoint") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("must be an absolute HTTP endpoint")
        return value

    @property
    def agent(self) -> RoutableEndpointProjection:
        return self.project(RuntimeCapability.AGENT_CONTROL, self.endpoint)

    def project(
        self,
        capability: RuntimeCapability,
        authority_endpoint: str,
    ) -> RoutableEndpointProjection:
        """Project only the supplier address; retain authority port/path facts."""
        try:
            source = urlsplit(self.endpoint)
            authority = urlsplit(authority_endpoint)
            source_host = source.hostname
            authority_host = authority.hostname
            authority_port = authority.port
        except (TypeError, ValueError) as exc:
            raise RuntimeEndpointProjectionError(
                capability.value, "endpoint is not a valid URL"
            ) from exc
        if (
            not source_host
            or not authority_host
            or authority.scheme not in {"http", "https"}
        ):
            raise RuntimeEndpointProjectionError(
                capability.value, "endpoint must be an absolute HTTP URL"
            )
        projected_host = f"[{source_host}]" if ":" in source_host else source_host
        netloc = (
            f"{projected_host}:{authority_port}"
            if authority_port is not None
            else projected_host
        )
        endpoint = urlunsplit(authority._replace(netloc=netloc))
        return RoutableEndpointProjection(
            target=RuntimeTarget.DEFAULT,
            capability=capability,
            network_context=NetworkContext.MAINHOST,
            endpoint=endpoint,
        )


class OllamaConfig(_DomainModel):
    endpoint: NonEmptyString
    health_url: NonEmptyString


class UiConfig(_DomainModel):
    open_browser: StrictBool


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Typed aggregate of independently validated static domains.

    The aggregate is a transport convenience, not a monolithic validation
    model: each member is hydrated and reported under its own domain name.
    """

    mainhost: MainHostConfig
    runtime_target: RuntimeTargetConfig
    ollama: OllamaConfig
    ui: UiConfig
    bundle_root: Path
    fingerprint: str

    @property
    def paths(self) -> RuntimePaths:
        return self.mainhost.paths

    @property
    def services(self) -> MainHostServices:
        return self.mainhost.services

    def as_context(self) -> dict[str, Any]:
        """Typed projection rendered for Bootstrap placeholder transport."""
        return {
            "paths": self.paths.model_dump(mode="json"),
            "services": self.services.model_dump(mode="json"),
            "spark": self.runtime_target.model_dump(mode="json"),
            "ollama": self.ollama.model_dump(mode="json"),
            "ui": self.ui.model_dump(mode="json"),
            "_bundle_root": str(self.bundle_root),
        }
