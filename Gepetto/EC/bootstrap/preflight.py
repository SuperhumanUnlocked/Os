# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Preflight"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Preflight"
# FilePath: "Gepetto/EC/bootstrap/preflight.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Pure preflight verdict (AC6b): bundle marker, config loadable, interpreter,
#   caddy binary + Caddyfile, Windows Terminal, persistence dry-run, and the L3
#   ENV mapping derived solely from loader output plus declared Caddyfile keys.
#   Nothing here spawns and nothing here mutates.
# DocID: "ec-bootstrap-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Config.Loader"
# DependsOn: []
# ---

"""
Preflight (AC6b) — reject everything before any spawn.

Two-layer prerequisite handling: the entry wrapper owns the mechanical check
that this interpreter exists at all (AC6a) -- a Python preflight cannot report
its own missing interpreter. Everything else is here, and it is pure: the
impure edge collects an `EnvironmentObservation`, this module turns it into a
verdict.

**L3 ENV mapping.** The bootstrap may write process ENV for the campaign but
invents no key or value semantics. Every required `GEPETTO_*` key is looked up
in the loader's own `ENV_OVERRIDES` table to find the config path it overrides,
and the value is read from loader output at that path. There is no defaulting
and no precedence rule here: a required key whose config path is absent is not
derivable, and preflight FAILS.

`GEPETTO_SPARK_HOST` is required (declared by the Router fact) and derived like
every other key, from its `ENV_OVERRIDES` path `spark.host`. The fence is about
the *derivation*, not the key: the legacy launcher produced this value by
re-parsing the endpoint URL in PowerShell, a second silent source of ENV
semantics (AC8, BL-139), and that is what stays forbidden. D-8's earlier "no
consumer" finding surveyed loader-mediated consumers only; the Router reads this
key directly from `os.environ` in three places, which that survey did not cover.

**Known hazard, owned by config and NOT resolved here.**
`spark.host` and `spark.endpoint` are two independently editable spellings of
one fact, and nothing keeps them in agreement. A deployment that provisions only
`spark.endpoint` -- which is what `runtime.local.json` does, and what the
`SPARK_ENDPOINT_DEFAULTED` guidance tells operators to do -- leaves `spark.host`
on its committed `127.0.0.1` default. This module then exports that loopback
value faithfully, the Router rewrites every Heavy endpoint and its Agent2 base
onto loopback, and the Agent2 base collides with the Router's own port. The
legacy launcher did not hit this because it derived the value from the endpoint.
Making this module parse the endpoint would reinstate exactly the second
authority the fence forbids, so the repair belongs to the config domain: one
declaration, with the other derived (Coding_Invariants 2.1). Escalated, not
worked around.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from Gepetto.config.env_registry import CONFIG_FINGERPRINT_ENV
from Gepetto.config.loader import ENV_OVERRIDES
from Gepetto.config.models import RuntimeConfig

from .facts import SERVICE_FACTS, ServiceFact, placeholder_paths
from .observations import EnvironmentObservation, PersistenceDryRun


class CheckStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class PreflightCheck:
    """One named prerequisite verdict, always reportable."""

    name: str
    status: CheckStatus
    detail: str

    @property
    def ok(self) -> bool:
        return self.status is CheckStatus.PASSED


@dataclass(frozen=True, slots=True)
class PreflightResult:
    """The complete preflight verdict.

    `env_map` is populated only on a passing run: a partial ENV map is exactly
    the kind of half-truth that would let apply export some keys and discover
    the rest missing mid-campaign.
    """

    checks: tuple[PreflightCheck, ...]
    env_map: Mapping[str, str] = field(default_factory=dict)
    context: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "env_map", MappingProxyType(dict(self.env_map)))
        object.__setattr__(self, "context", MappingProxyType(dict(self.context)))

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def failures(self) -> tuple[PreflightCheck, ...]:
        return tuple(check for check in self.checks if not check.ok)


def caddyfile_env_keys(facts: Sequence[ServiceFact] | None = None) -> tuple[str, ...]:
    """Every `GEPETTO_*` key the managed services declare as required.

    Declared by the facts slice, not scanned out of the Caddyfile: the scan
    would be a second authority for the same requirement, and a Caddyfile that
    silently gained a key would silently gain a preflight requirement.
    """
    source = SERVICE_FACTS if facts is None else facts
    keys: set[str] = set()
    for item in source:
        keys.update(item.env_requirements)
    return tuple(sorted(keys))


def required_env_keys(facts: Sequence[ServiceFact] | None = None) -> tuple[str, ...]:
    """Alias kept explicit: the required ENV set is the declared set (L3)."""
    return caddyfile_env_keys(facts)


def _derive_env(
    config: RuntimeConfig, keys: Iterable[str]
) -> tuple[dict[str, str], list[str]]:
    """Map each required key to its loader value. Returns (mapping, undeliverable).

    Undeliverable covers both halves of L3: a key the loader does not know how
    to override at all, and a key whose config path carries no value.
    """
    mapping: dict[str, str] = {}
    missing: list[str] = []
    context = config.as_context()
    for key in keys:
        override = ENV_OVERRIDES.get(key)
        if override is None:
            missing.append(f"{key} (no ENV_OVERRIDES entry in Gepetto.config.loader)")
            continue
        dotted, _cast = override
        value = _lookup(context, dotted)
        if value is None:
            missing.append(f"{key} (config path {dotted!r} absent from loader output)")
            continue
        mapping[key] = str(value)
    return mapping, missing


def _lookup(config: Mapping[str, Any], dotted: str) -> Any:
    current: Any = config
    for part in dotted.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _fact_placeholders(facts: Sequence[ServiceFact]) -> tuple[str, ...]:
    """Every config path the facts slice dereferences, deduplicated."""
    paths: set[str] = set()
    for item in facts:
        paths.add(item.port)
        paths.update(placeholder_paths(item.launch.target))
        paths.update(placeholder_paths(item.launch.owner_signature))
        for arg in item.launch.args:
            paths.update(placeholder_paths(arg))
        paths.update(placeholder_paths(item.startup_evidence.target))
    return tuple(sorted(paths))


def run_preflight(
    *,
    environment: EnvironmentObservation,
    config: RuntimeConfig | None,
    persistence: PersistenceDryRun,
    config_error: str = "",
    facts: Sequence[ServiceFact] | None = None,
    spark_warning: str | None = None,
) -> PreflightResult:
    """Produce the complete preflight verdict. Pure; never spawns, never exits."""
    slice_ = tuple(SERVICE_FACTS if facts is None else facts)
    checks: list[PreflightCheck] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append(
            PreflightCheck(name, CheckStatus.PASSED if ok else CheckStatus.FAILED, detail)
        )

    record(
        "bundle_marker",
        environment.bundle_marker_present,
        f"config/runtime.json under {environment.bundle_root or '<unknown bundle root>'}",
    )
    record(
        "interpreter",
        environment.interpreter_present,
        f"{environment.interpreter_path or '<unknown>'}"
        + (f" ({environment.interpreter_version})" if environment.interpreter_version else ""),
    )
    record("caddy_binary", environment.caddy_bin_present, "paths.caddy_bin")
    record("caddyfile", environment.caddyfile_present, "paths.caddyfile")
    # Stage fence, not an assumption: the pane entry model requires Windows
    # Terminal, so its absence is a prerequisite failure rather than a silent
    # fall back to a different spawn engine (the legacy launcher's implicit
    # engine choice is the genesis defect this replaces).
    record(
        "windows_terminal",
        environment.windows_terminal_present,
        "wt.exe on PATH (pane entry model, P2)",
    )

    config_ok = config is not None and not config_error
    record(
        "config_loadable",
        config_ok,
        config_error or "loaded via Gepetto.config.loader.load_config()",
    )

    record(
        "persistence_dry_run",
        persistence.bootable,
        _persistence_detail(persistence),
    )

    env_map: dict[str, str] = {}
    context: dict[str, Any] = {}
    if config_ok:
        assert config is not None
        keys = required_env_keys(slice_)
        env_map, missing = _derive_env(config, keys)
        env_map[CONFIG_FINGERPRINT_ENV] = config.fingerprint
        record(
            "env_derivable",
            not missing,
            f"{len(keys) - len(missing)}/{len(keys)} required GEPETTO_* keys derived from typed config"
            + (f"; not derivable: {', '.join(missing)}" if missing else ""),
        )

        context = config.as_context()
        context["_repo_root"] = environment.repo_root
        context["_bundle_root"] = environment.bundle_root or str(config.bundle_root)
        context["_interpreter"] = environment.interpreter_path

        unresolved = [
            path for path in _fact_placeholders(slice_) if _lookup(context, path) is None
        ]
        record(
            "facts_resolvable",
            not unresolved,
            "every service-fact placeholder resolves against loader output"
            if not unresolved
            else f"unresolved config paths: {', '.join(unresolved)}",
        )
    else:
        # Without config there is nothing to derive from; reporting these as
        # separate failures would blame the ENV mapping for a config fault.
        record("env_derivable", False, "skipped: config not loadable")
        record("facts_resolvable", False, "skipped: config not loadable")

    if spark_warning:
        # Degraded, not fatal: the worker LLM path is unreachable but the
        # Workbench starts. Recorded as a passing check carrying the warning so
        # it reaches the final report instead of scrolling past on the console.
        record("spark_provisioning", True, spark_warning)

    result = PreflightResult(tuple(checks), env_map=env_map, context=context)
    if not result.ok:
        # A failed preflight hands back no ENV map and no resolution context:
        # nothing downstream may act on half-derived launch facts.
        return PreflightResult(tuple(checks))
    return result


def _persistence_detail(persistence: PersistenceDryRun) -> str:
    if not persistence.executed:
        return "persistence preflight --dry-run was not executed"
    if persistence.exit_code == 0:
        return "all managed DBs bootable (dry-run, nothing mutated)"
    if persistence.exit_code == 3:
        return (
            "resilience policy fallback active - a live run would refuse (exit 3); "
            + " | ".join(persistence.report[-3:])
        )
    return (
        f"persistence dry-run exit={persistence.exit_code}; "
        + " | ".join(persistence.report[-3:])
    )
