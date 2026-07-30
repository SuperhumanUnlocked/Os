# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Render Plan"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Plan"
# FilePath: "Gepetto/EC/launch/plan.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   RenderPlan: the public EC capability interface a supplier fills and a runtime strategy
#   renders. Everything a launch command needs, as neutral data — no record, hash or
#   identifier of any organ. stdlib-only leaf; a Gepetto import here fails the import-law test.
# DocID: "10e607bbd36897c81f97634e4e347808c1c253df581004c41490c1aa7a7f23b9"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Not persisted and not externally versioned, but public: a supplier and a strategy agree
here or nowhere. Two suppliers exist on paper — an assessment organ and, later, a registry —
so nothing in this file may name either one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields


class PlanError(ValueError):
    pass


SURFACE_ARGV = "ARGV"
SURFACE_ENVIRONMENT = "ENVIRONMENT"
SURFACES = (SURFACE_ARGV, SURFACE_ENVIRONMENT)

BOOLEAN_OMIT_IF_FALSE = "OMIT_IF_FALSE"
BOOLEAN_PAIRED_FLAGS = "PAIRED_FLAGS"
BOOLEAN_WITH_VALUE = "WITH_VALUE"
BOOLEAN_RENDERS = (BOOLEAN_OMIT_IF_FALSE, BOOLEAN_PAIRED_FLAGS, BOOLEAN_WITH_VALUE)

SHAPE_BOOLEAN = "BOOLEAN"
SHAPE_STRUCTURED = "STRUCTURED"

DESTINATION_ENVIRONMENT = "ENVIRONMENT"
SECRET_DESTINATIONS = (DESTINATION_ENVIRONMENT,)

MODE_DISABLED = "DISABLED"
MODE_BUILTIN = "BUILTIN"
MODE_PLUGIN = "PLUGIN"
PARSER_MODES = (MODE_BUILTIN, MODE_DISABLED, MODE_PLUGIN)

TOOL_CHOICE_ENABLED = "ENABLED"
TOOL_CHOICE_DISABLED = "DISABLED"
TOOL_CHOICES = (TOOL_CHOICE_DISABLED, TOOL_CHOICE_ENABLED)

PORT_MIN = 1
PORT_MAX = 65535

# A supplier that smuggled an organ's identity through would make this interface that
# organ's private type. Checked over every field name of every plan member.
FORBIDDEN_FIELD_MARKERS = (
    "hash",
    "digest",
    "record_id",
    "profile",
    "resolved_launch",
    "startup",
    "evidence",
    "campaign",
    "snapshot",
)

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
_FLAG_TOKEN_RE = re.compile(r"\A--[a-z0-9][a-z0-9._-]*\Z")
_ENVIRONMENT_NAME_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
_KEY_RE = re.compile(r"\A[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\Z")
_HOST_RE = re.compile(r"\A[A-Za-z0-9._+-]+\Z")

# Public because the sibling script interface needs the same grammar, and two copies of a
# variable-name rule would let one interface accept what the other refuses.
ENVIRONMENT_NAME_RE = _ENVIRONMENT_NAME_RE


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PlanError(message)


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


@dataclass(frozen=True)
class ArtifactIdentity:
    """Already parsed by the supplier: this interface never learns an identity grammar."""

    scheme: str
    model_ref: str
    revision: str

    def __post_init__(self) -> None:
        _require_text(self.scheme, "artifact.scheme")
        _require_text(self.model_ref, "artifact.model_ref")
        _require_text(self.revision, "artifact.revision")


@dataclass(frozen=True)
class ParameterEntry:
    """One free runtime parameter plus the render metadata its registry declared.

    `boolean_render` is the EFFECTIVE form: the supplier resolves its own default, so a
    strategy never has to know whose default it would otherwise be applying.
    """

    key: str
    value: object
    surface: str
    value_shape: str
    native_name: str | None = None
    flag_token_override: str | None = None
    boolean_render: str | None = None
    negative_flag_token: str | None = None
    environment_name: str | None = None

    def __post_init__(self) -> None:
        _require(
            bool(_KEY_RE.fullmatch(self.key)),
            f"parameter key must be lowercase <namespace>.<name>, got {self.key!r}",
        )
        _require_choice(self.surface, SURFACES, f"parameter {self.key} surface")
        _require_text(self.value_shape, f"parameter {self.key} value_shape")
        if self.surface == SURFACE_ARGV:
            _require(
                self.native_name is not None or self.flag_token_override is not None,
                f"parameter {self.key} renders onto {SURFACE_ARGV} but names neither a native "
                f"flag nor an override",
            )
            _require(
                self.environment_name is None,
                f"parameter {self.key} renders onto {SURFACE_ARGV} but names a variable",
            )
        else:
            _require(
                self.environment_name is not None,
                f"parameter {self.key} renders onto {SURFACE_ENVIRONMENT} but names no variable",
            )
            _require(
                self.flag_token_override is None,
                f"parameter {self.key} renders onto {SURFACE_ENVIRONMENT} but names a flag",
            )
        if self.flag_token_override is not None:
            _require(
                bool(_FLAG_TOKEN_RE.fullmatch(self.flag_token_override)),
                f"parameter {self.key} flag_token_override must be a '--' flag token, "
                f"got {self.flag_token_override!r}",
            )
        if self.environment_name is not None:
            _require(
                bool(_ENVIRONMENT_NAME_RE.fullmatch(self.environment_name)),
                f"parameter {self.key} environment_name is not a variable name: "
                f"{self.environment_name!r}",
            )
        if self.boolean_render is not None:
            _require_choice(self.boolean_render, BOOLEAN_RENDERS, f"parameter {self.key} boolean_render")
            _require(
                self.value_shape == SHAPE_BOOLEAN and self.surface == SURFACE_ARGV,
                f"parameter {self.key} declares a boolean form but is a {self.value_shape} "
                f"on {self.surface}",
            )
        # Same biconditional the registry enforces, restated because a plan may also be
        # built by a supplier that has no registry at all.
        _require(
            (self.negative_flag_token is not None) == (self.boolean_render == BOOLEAN_PAIRED_FLAGS),
            f"parameter {self.key}: negative_flag_token is set exactly for "
            f"{BOOLEAN_PAIRED_FLAGS}, got {self.negative_flag_token!r} / {self.boolean_render!r}",
        )
        if self.negative_flag_token is not None:
            _require(
                bool(_FLAG_TOKEN_RE.fullmatch(self.negative_flag_token)),
                f"parameter {self.key} negative_flag_token must be a '--' flag token, "
                f"got {self.negative_flag_token!r}",
            )


@dataclass(frozen=True)
class EnvironmentEntry:
    """A literal, already-resolved, non-secret variable."""

    name: str
    value: str

    def __post_init__(self) -> None:
        _require(
            isinstance(self.name, str) and bool(_ENVIRONMENT_NAME_RE.fullmatch(self.name)),
            f"environment entry name is not a variable name: {self.name!r}",
        )
        _require(
            isinstance(self.value, str),
            f"environment entry {self.name} value must be a string, got {type(self.value).__name__}",
        )


@dataclass(frozen=True)
class SecretBinding:
    """Unresolved on purpose. A plan that carried a secret value could not be logged."""

    ref: str
    destination: str
    name: str

    def __post_init__(self) -> None:
        _require_text(self.ref, "secret binding ref")
        _require_choice(self.destination, SECRET_DESTINATIONS, "secret binding destination")
        _require(
            isinstance(self.name, str) and bool(_ENVIRONMENT_NAME_RE.fullmatch(self.name)),
            f"secret binding name is not a variable name: {self.name!r}",
        )


@dataclass(frozen=True)
class ParserAxis:
    axis: str
    mode: str
    parser_id: str | None = None
    plugin_path: str | None = None
    automatic_tool_choice: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.axis, "parser axis name")
        _require_choice(self.mode, PARSER_MODES, f"parser axis {self.axis} mode")
        if self.mode == MODE_DISABLED:
            _require(
                self.parser_id is None,
                f"parser axis {self.axis} is {MODE_DISABLED} but names {self.parser_id!r}",
            )
        else:
            _require_text(self.parser_id, f"parser axis {self.axis} parser_id")
        _require(
            (self.plugin_path is not None) == (self.mode == MODE_PLUGIN),
            f"parser axis {self.axis}: a plugin path is stated exactly for {MODE_PLUGIN}, "
            f"got {self.plugin_path!r} at mode {self.mode}",
        )
        if self.automatic_tool_choice is not None:
            _require_choice(
                self.automatic_tool_choice, TOOL_CHOICES, f"parser axis {self.axis} tool choice"
            )


@dataclass(frozen=True)
class FirstClassEntry:
    """A field the supplier's schema owns outright. `native_name` is whatever its registry
    could name; a role the registry cannot name arrives as None and the strategy decides."""

    role: str
    value: object
    native_name: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.role, "first-class role")


@dataclass(frozen=True)
class ReadinessTarget:
    """Reachability after start, never a bind origin — that is what bind_host/bind_port are."""

    endpoint: str
    path: str

    def __post_init__(self) -> None:
        _require_text(self.endpoint, "readiness endpoint")
        _require_text(self.path, "readiness path")


@dataclass(frozen=True)
class RenderPlan:
    runtime_family: str
    launch_mode: str
    artifact: ArtifactIdentity
    bind_host: str
    bind_port: int
    served_model_name: str | None = None
    parameters: tuple = ()
    environment: tuple = ()
    secret_bindings: tuple = ()
    parser_axes: tuple = ()
    first_class: tuple = ()
    readiness: ReadinessTarget | None = None

    def __post_init__(self) -> None:
        _require(
            isinstance(self.runtime_family, str) and bool(_TOKEN_RE.fullmatch(self.runtime_family)),
            f"runtime_family must be a strict token, got {self.runtime_family!r}",
        )
        _require(
            isinstance(self.launch_mode, str) and bool(_TOKEN_RE.fullmatch(self.launch_mode)),
            f"launch_mode must be a strict token, got {self.launch_mode!r}",
        )
        _require(
            isinstance(self.artifact, ArtifactIdentity),
            f"artifact must be an ArtifactIdentity, got {type(self.artifact).__name__}",
        )
        # The bind origin is required here: absence is a supplier-side refusal, so a plan
        # that reached a strategy without one would have skipped that refusal.
        _require(
            isinstance(self.bind_host, str) and bool(_HOST_RE.fullmatch(self.bind_host)),
            f"bind_host must be a bare host or address, got {self.bind_host!r}",
        )
        _require(
            isinstance(self.bind_port, int)
            and not isinstance(self.bind_port, bool)
            and PORT_MIN <= self.bind_port <= PORT_MAX,
            f"bind_port must be an int in {PORT_MIN}..{PORT_MAX}, got {self.bind_port!r}",
        )
        if self.served_model_name is not None:
            _require_text(self.served_model_name, "served_model_name")
        _require_members(self.parameters, ParameterEntry, "parameters")
        _require_members(self.environment, EnvironmentEntry, "environment")
        _require_members(self.secret_bindings, SecretBinding, "secret_bindings")
        _require_members(self.parser_axes, ParserAxis, "parser_axes")
        _require_members(self.first_class, FirstClassEntry, "first_class")
        _require(
            self.readiness is None or isinstance(self.readiness, ReadinessTarget),
            f"readiness must be a ReadinessTarget or None, got {type(self.readiness).__name__}",
        )
        _require_unique(self.parameters, "key", "parameters")
        _require_unique(self.parser_axes, "axis", "parser_axes")
        _require_unique(self.first_class, "role", "first_class")
        _require_unique(self.environment, "name", "environment")
        _require_unique(self.secret_bindings, "name", "secret_bindings")
        _require_unique(self.secret_bindings, "ref", "secret_bindings")
        bound = {binding.name for binding in self.secret_bindings}
        stated = {entry.name for entry in self.environment} | {
            entry.environment_name
            for entry in self.parameters
            if entry.environment_name is not None
        }
        collisions = sorted(bound & stated)
        _require(
            not collisions,
            f"a secret binding and an ordinary variable both set: {', '.join(collisions)}",
        )
        refs = {binding.ref for binding in self.secret_bindings}
        leaked = sorted(entry.name for entry in self.environment if entry.value in refs)
        _require(not leaked, f"environment entry/entries carry a secret reference: {', '.join(leaked)}")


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


# The axis vocabulary a strategy must classify. Derived from the dataclass, so a new plan
# field cannot enter without forcing a classification decision.
PLAN_AXES = tuple(field.name for field in fields(RenderPlan))

PLAN_MEMBER_TYPES = (
    ArtifactIdentity,
    EnvironmentEntry,
    FirstClassEntry,
    ParameterEntry,
    ParserAxis,
    ReadinessTarget,
    RenderPlan,
    SecretBinding,
)


def field_names() -> tuple:
    """Every field name of every plan member, for the organ-leak guard."""
    found = []
    for kind in PLAN_MEMBER_TYPES:
        found.extend(field.name for field in fields(kind))
    return tuple(sorted(set(found)))
