"""Domain-scoped typed projections for the static MainHost configuration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr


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


class MainHostServices(_DomainModel):
    access: ServiceEndpoint
    router: ServiceEndpoint
    m2: ServiceEndpoint
    workerbee: ServiceEndpoint
    caddy: ServiceEndpoint


class MainHostConfig(_DomainModel):
    paths: RuntimePaths
    services: MainHostServices


class SparkHealthDefaults(_DomainModel):
    backoff_sec: tuple[Annotated[StrictInt, Field(ge=0)], ...]
    timeout_sec: PositiveInt


class SparkConfig(_DomainModel):
    endpoint: NonEmptyString
    timeout_ms: PositiveInt
    host: NonEmptyString
    agent_port: Port
    health_defaults: SparkHealthDefaults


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
    spark: SparkConfig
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
            "spark": self.spark.model_dump(mode="json"),
            "ollama": self.ollama.model_dump(mode="json"),
            "ui": self.ui.model_dump(mode="json"),
            "_bundle_root": str(self.bundle_root),
        }
