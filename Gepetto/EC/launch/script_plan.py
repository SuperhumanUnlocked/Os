# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Script Plan"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.ScriptPlan"
# FilePath: "Gepetto/EC/launch/script_plan.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   ScriptPlan: the second public EC capability interface — everything a start script needs as
#   neutral data, including the container surface a rendered argv cannot carry and the manifest
#   payload as opaque bytes. No record, hash or identifier of any organ. stdlib-only leaf.
# DocID: "ec-launch-script-plan-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.Plan"]
# DependsOn: []
# ---

"""Same status as RenderPlan: not persisted, not externally versioned, but public — a supplier
and a projector agree here or nowhere. The manifest payload is bytes on purpose: whoever owns
its schema owns it alone, and a projector that could read a key would be a second owner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields

from . import plan as pl


class ScriptPlanError(ValueError):
    pass


NETWORK_MODE_BRIDGE = "bridge"
NETWORK_MODE_HOST = "host"
NETWORK_MODES = (NETWORK_MODE_BRIDGE, NETWORK_MODE_HOST)
IPC_MODES = ("host",)
GPU_REQUESTS = ("all",)
ULIMIT_NAMES = ("memlock", "stack")
ULIMIT_UNLIMITED = -1
MOUNT_MODES = ("ro", "rw")

PORT_MIN = 1
PORT_MAX = 65535

HOME_PREFIX = "~"

# Public: the projector validates the same name rather than quoting it, and one grammar in two
# places would let the interface accept a name the projector could not emit.
CONTAINER_NAME_RE = re.compile(r"\A[a-z][a-z0-9_]*\Z")
_IMAGE_REF_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/@+-]*\Z")
_POSIX_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9._+-]+\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ScriptPlanError(message)


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_port(value: object, label: str) -> int:
    _require(
        isinstance(value, int) and not isinstance(value, bool) and PORT_MIN <= value <= PORT_MAX,
        f"{label} must be an int in {PORT_MIN}..{PORT_MAX}, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_posix_path(value: object, label: str, *, home_allowed: bool = False) -> str:
    """POSIX and canonical. A path the shell would have to resolve is not one place."""
    text = _require_text(value, label)
    _require("\\" not in text, f"{label} must use POSIX separators, got {text!r}")
    _require(not any(char.isspace() for char in text), f"{label} must not contain whitespace: {text!r}")
    body = text[len(HOME_PREFIX):] if home_allowed and text.startswith(HOME_PREFIX) else text
    _require(body.startswith("/"), f"{label} must be an absolute POSIX path, got {text!r}")
    for segment in body.split("/")[1:]:
        _require(segment not in (".", ".."), f"{label} must not contain a '.' or '..' segment: {text!r}")
        _require(bool(segment), f"{label} must not contain an empty path segment: {text!r}")
        _require(
            bool(_POSIX_SEGMENT_RE.fullmatch(segment)),
            f"{label} segment {segment!r} contains disallowed characters",
        )
    return text


@dataclass(frozen=True)
class Ulimit:
    name: str
    soft: int
    hard: int

    def __post_init__(self) -> None:
        _require_choice(self.name, ULIMIT_NAMES, "ulimit name")
        for half, value in (("soft", self.soft), ("hard", self.hard)):
            _require(
                isinstance(value, int)
                and not isinstance(value, bool)
                and (value == ULIMIT_UNLIMITED or value > 0),
                f"ulimit {self.name}.{half} must be a positive int or {ULIMIT_UNLIMITED} for "
                f"unlimited, got {value!r}",
            )


@dataclass(frozen=True)
class PublishEntry:
    host_port: int
    container_port: int

    def __post_init__(self) -> None:
        _require_port(self.host_port, "publish host_port")
        _require_port(self.container_port, "publish container_port")


@dataclass(frozen=True)
class Mount:
    source: str
    target: str
    mode: str

    def __post_init__(self) -> None:
        _require_posix_path(self.source, "mount source")
        _require_posix_path(self.target, "mount target")
        _require_choice(self.mode, MOUNT_MODES, "mount mode")


@dataclass(frozen=True)
class ScriptPlan:
    container_name: str
    image_pin: str
    argv: tuple
    entrypoint_len: int
    manifest_path: str
    manifest_payload: bytes
    network_mode: str = NETWORK_MODE_HOST
    ipc_mode: str = "host"
    gpu_request: str = "all"
    ulimits: tuple = ()
    publish: tuple = ()
    mounts: tuple = ()
    environment: tuple = ()
    secret_names: tuple = ()
    secrets_source_path: str | None = None

    def __post_init__(self) -> None:
        _require(
            isinstance(self.container_name, str)
            and bool(CONTAINER_NAME_RE.fullmatch(self.container_name)),
            f"container_name must be a lowercase identifier matching "
            f"{CONTAINER_NAME_RE.pattern}, got {self.container_name!r}",
        )
        # The reference is opaque: whether it pins by digest or by tag is the supplier's
        # statement, and re-deriving one from the other here would invent a second truth.
        _require(
            isinstance(self.image_pin, str) and bool(_IMAGE_REF_RE.fullmatch(self.image_pin)),
            f"image_pin must be a bare image reference, got {self.image_pin!r}",
        )
        _require(
            isinstance(self.argv, tuple) and bool(self.argv),
            f"argv must be a non-empty tuple, got {self.argv!r}",
        )
        for index, argument in enumerate(self.argv):
            _require_text(argument, f"argv[{index}]")
        _require(
            isinstance(self.entrypoint_len, int)
            and not isinstance(self.entrypoint_len, bool)
            and 0 < self.entrypoint_len <= len(self.argv),
            f"entrypoint_len {self.entrypoint_len!r} does not split the {len(self.argv)} "
            f"argument(s) argv carries",
        )
        _require_posix_path(self.manifest_path, "manifest_path")
        _require(
            isinstance(self.manifest_payload, bytes) and bool(self.manifest_payload),
            f"manifest_payload must be non-empty bytes, got {type(self.manifest_payload).__name__}",
        )
        _require_choice(self.network_mode, NETWORK_MODES, "network_mode")
        _require_choice(self.ipc_mode, IPC_MODES, "ipc_mode")
        _require_choice(self.gpu_request, GPU_REQUESTS, "gpu_request")
        _require_members(self.ulimits, Ulimit, "ulimits")
        _require_members(self.publish, PublishEntry, "publish")
        _require_members(self.mounts, Mount, "mounts")
        _require_members(self.environment, pl.EnvironmentEntry, "environment")
        _require_unique(self.ulimits, "name", "ulimits")
        _require_unique(self.mounts, "target", "mounts")
        _require_unique(self.environment, "name", "environment")
        _require(
            isinstance(self.secret_names, tuple),
            f"secret_names must be a tuple, got {type(self.secret_names).__name__}",
        )
        for index, name in enumerate(self.secret_names):
            _require(
                isinstance(name, str) and bool(pl.ENVIRONMENT_NAME_RE.fullmatch(name)),
                f"secret_names[{index}] is not a variable name: {name!r}",
            )
        duplicated = sorted({n for n in self.secret_names if self.secret_names.count(n) > 1})
        _require(not duplicated, f"secret_names repeats: {', '.join(duplicated)}")
        stated = {entry.name for entry in self.environment}
        collisions = sorted(stated & set(self.secret_names))
        _require(
            not collisions,
            f"a secret and an ordinary variable both set: {', '.join(collisions)}",
        )
        # A secret can only be materialized from somewhere; naming one without a source would
        # emit a guard the script itself has made impossible to satisfy.
        _require(
            not self.secret_names or self.secrets_source_path is not None,
            f"secret_names states {len(self.secret_names)} name(s) but no secrets_source_path",
        )
        if self.secrets_source_path is not None:
            _require_posix_path(self.secrets_source_path, "secrets_source_path", home_allowed=True)
        _require(
            (self.network_mode == NETWORK_MODE_BRIDGE) or not self.publish,
            f"publish is stated only under network_mode {NETWORK_MODE_BRIDGE!r}, but "
            f"network_mode is {self.network_mode!r}",
        )


def _require_members(value: object, kind: type, label: str) -> None:
    _require(isinstance(value, tuple), f"{label} must be a tuple, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require(
            isinstance(entry, kind),
            f"{label}[{index}] must be a {kind.__name__}, got {type(entry).__name__}",
        )


def _require_unique(entries: tuple, attribute: str, label: str) -> None:
    seen = [getattr(entry, attribute) for entry in entries]
    duplicated = sorted({name for name in seen if seen.count(name) > 1})
    _require(not duplicated, f"{label} repeats {attribute}: {', '.join(duplicated)}")


# The axis vocabulary a projector must classify. Derived from the dataclass, so a new plan
# field cannot enter without forcing a classification decision.
SCRIPT_PLAN_AXES = tuple(field.name for field in fields(ScriptPlan))

SCRIPT_PLAN_MEMBER_TYPES = (Mount, PublishEntry, ScriptPlan, Ulimit)


def field_names() -> tuple:
    """Every field name of every plan member, for the organ-leak guard."""
    found = []
    for kind in SCRIPT_PLAN_MEMBER_TYPES:
        found.extend(field.name for field in fields(kind))
    return tuple(sorted(set(found)))
