"""Isolated, integration-owned configuration for the MCP HTTP origin.

The endpoint lives in its own machine-local file, ``mcp_http.local.json``,
beside ``runtime.local.json`` in the instance directory that
``os_organism.config.loader.resolve_instance_dir`` already resolves. Nothing in the
shared runtime contract (``MainHostServices``, ``MainHostConfig``,
``load_config()``) knows this file exists, so a missing or broken file can only
refuse the HTTP start -- never another service.

The loader is strict: the file must exist, be UTF-8 JSON holding one object,
validate against the frozen ``McpHttpEndpoint`` model, and claim a port no
managed service is configured on. Every failure is one
``McpHttpConfigError`` carrying a stable reason code. There are no ENV
overrides of the values.

``McpHttpConfigError`` deliberately does not derive from
``RuntimeConfigError``: a refusal here is not a shared-configuration failure
and must not be handled as one.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)

from os_organism.config.loader import (
    RuntimeConfigError,
    load_config,
    resolve_instance_dir,
)

if TYPE_CHECKING:
    from os_organism.config.models import RuntimeConfig

MCP_HTTP_CONFIG_FILE = "mcp_http.local.json"

_Port = Annotated[StrictInt, Field(ge=1, le=65535)]
_Text = Annotated[StrictStr, Field(min_length=1)]


class McpHttpConfigReason(str, Enum):
    """Stable reason codes for a refused MCP HTTP start."""

    RUNTIME_CONFIG = "runtime_config"
    MISSING = "missing"
    UNREADABLE = "unreadable"
    INVALID_JSON = "invalid_json"
    NOT_OBJECT = "not_object"
    INVALID_FIELDS = "invalid_fields"
    PORT_COLLISION = "port_collision"


class McpHttpConfigError(Exception):
    """The one named startup refusal of the MCP HTTP origin."""

    def __init__(
        self,
        reason: McpHttpConfigReason,
        detail: str,
        *,
        path: Path | None = None,
        fields: tuple[str, ...] = (),
    ) -> None:
        self.reason = reason
        self.detail = detail
        self.path = path
        self.fields = fields
        location = f" at {path}" if path is not None else ""
        super().__init__(f"MCP_HTTP_CONFIG_REFUSED[{reason.value}]{location}: {detail}")


class McpHttpEndpoint(BaseModel):
    """Where the MCP HTTP origin binds and whom Cloudflare Access admits.

    Issuer format is not validated here; ``CloudflarePolicy`` owns it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    host: Literal["127.0.0.1"]
    port: _Port
    access_issuer: _Text
    access_audience: _Text
    principal_email: _Text

    @field_validator("access_issuer", "access_audience", "principal_email")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


def _managed_ports(runtime: RuntimeConfig) -> dict[int, str]:
    services = runtime.services
    return {
        endpoint.port: name
        for name, endpoint in (
            ("access", services.access),
            ("router", services.router),
            ("m2", services.m2),
            ("workerbee", services.workerbee),
            ("caddy", services.caddy),
        )
    }


def _read_object(path: Path) -> dict[str, object]:
    if not path.exists():
        raise McpHttpConfigError(
            McpHttpConfigReason.MISSING, "file is missing", path=path
        )
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise McpHttpConfigError(
            McpHttpConfigReason.UNREADABLE, "file is not UTF-8", path=path
        ) from None
    except OSError as exc:
        raise McpHttpConfigError(
            McpHttpConfigReason.UNREADABLE,
            f"{type(exc).__name__}: file is unreadable",
            path=path,
        ) from None
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise McpHttpConfigError(
            McpHttpConfigReason.INVALID_JSON,
            f"invalid JSON at line {exc.lineno}, column {exc.colno}",
            path=path,
        ) from None
    if not isinstance(value, dict):
        raise McpHttpConfigError(
            McpHttpConfigReason.NOT_OBJECT,
            "top-level value must be a JSON object",
            path=path,
        )
    return value


def load_mcp_http_config(
    *,
    runtime: RuntimeConfig | None = None,
    instance_dir: Path | None = None,
) -> McpHttpEndpoint:
    """Load ``mcp_http.local.json`` or refuse the HTTP start.

    ``runtime`` defaults to ``load_config()``. ``instance_dir`` defaults to
    ``resolve_instance_dir(runtime.bundle_root)``, the directory that holds
    ``runtime.local.json``. Tests inject both.
    """
    try:
        if runtime is None:
            runtime = load_config()
        if instance_dir is None:
            instance_dir = resolve_instance_dir(runtime.bundle_root)
    except RuntimeConfigError as exc:
        raise McpHttpConfigError(
            McpHttpConfigReason.RUNTIME_CONFIG, type(exc).__name__
        ) from exc
    path = Path(instance_dir) / MCP_HTTP_CONFIG_FILE
    raw = _read_object(path)
    try:
        endpoint = McpHttpEndpoint.model_validate(raw)
    except ValidationError as exc:
        issues = exc.errors(
            include_url=False, include_context=False, include_input=False
        )
        fields = tuple(".".join(str(part) for part in item["loc"]) for item in issues)
        detail = "; ".join(
            f"{field or '<root>'} ({item['type']})"
            for field, item in zip(fields, issues, strict=True)
        )
        raise McpHttpConfigError(
            McpHttpConfigReason.INVALID_FIELDS, detail, path=path, fields=fields
        ) from None
    service = _managed_ports(runtime).get(endpoint.port)
    if service is not None:
        raise McpHttpConfigError(
            McpHttpConfigReason.PORT_COLLISION,
            f"port {endpoint.port} is configured for managed service {service!r}",
            path=path,
            fields=("port",),
        )
    return endpoint
