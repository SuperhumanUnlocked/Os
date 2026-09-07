# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Service Facts"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Facts"
# FilePath: "Gepetto/EC/bootstrap/facts.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Service start knowledge as data (D3): identity, launch spec, cwd anchor,
#   ENV requirements, port, startup evidence, bootstrap_required, depends_on,
#   and the BL-145 lifecycle resource fact consumed by MainHost lifecycle.
#   Config-dependent values are declarative {dotted.path} placeholders resolved
#   generically, so no consumer ever branches on a service name.
# DocID: "ec-bootstrap-facts-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Service facts (D3) — the minimal Cap-B slice.

The whole point of this module is that every other module in the package can
be written without knowing that "Caddy" or "Router" exist. Anything that would
otherwise become an `if service.id == ...` branch is expressed here as data:

  * config-dependent strings carry `{dotted.path}` placeholders resolved by
    `resolve_placeholders` against loader output plus derived launch anchors;
  * `owner_signature` is declared per service rather than computed from the
    launch spec, because the signature that identifies a *running* process is
    not mechanically derivable from the argv used to start it (S2 starts via
    `-m uvicorn` but must be identified by the app it serves, not by uvicorn;
    Caddy is identified by `caddy.exe`, not the worktree-absolute launch path);
  * `evidence_requires` records that proxied evidence is only meaningful once
    the proxied-to services are themselves evaluable — a data relation, not an
    orchestration rule.

`depends_on` records semantic start dependencies only. It is not an ordering
algorithm and there is no graph scheduler in Stage 1: the declared order plus
P5 is the order. Caddy's *start* depends on nothing but the prior ENV export
(the Caddyfile reads `{$GEPETTO_*}` at process start), which is why its
`depends_on` is empty while its *evidence* requires S1 and S2.

`bootstrap_required` is campaign-local. It is deliberately NOT the Frame's
per-Operating-Mode criticality and must not be read as such.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

# A placeholder is a dotted config path in braces: `{services.access.port}`.
# Deliberately narrow: no expressions, no defaults, no nesting. A placeholder
# that cannot be resolved is an error, never an empty string -- silent
# substitution is exactly how the legacy launcher produced misleading failures.
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)\}")


class LaunchKind(StrEnum):
    """How a managed service is started."""

    PYTHON_MODULE = "python_module"
    EXECUTABLE = "executable"


class EvidenceKind(StrEnum):
    """How a managed service proves it has started.

    `PROXIED_URL` exists because Caddy has no health endpoint of its own by
    design (`admin off`, P6): its startup evidence is a request that travels
    *through* it to a backend, which is why that evidence carries
    `evidence_requires`.
    """

    URL = "url"
    PROXIED_URL = "proxied_url"
    PORT_LISTEN = "port_listen"


class CwdAnchor(StrEnum):
    """Working directory for the spawned process, as a named anchor.

    Anchors rather than paths: the concrete directory is a launch fact the
    resolution context supplies, so facts stay machine-independent.
    """

    REPO_ROOT = "repo_root"
    LAUNCH_TARGET_DIR = "launch_target_dir"


class LifecycleResourceKind(StrEnum):
    """Declared lifecycle resource for one managed service.

    Stage-4 MainHost services are TCP listeners. The concrete port remains the
    existing `ServiceFact.port` placeholder; this kind is the lifecycle fact
    so a consumer never infers the resource type from the service name.
    """

    TCP_LISTENER = "tcp_listener"


@dataclass(frozen=True, slots=True)
class LifecycleFact:
    """Lifecycle facts consumed by MainHost lifecycle authority (BL-145).

    Owner-signature evidence stays on `LaunchSpec` — duplicating it here would
    be a second identity. Stop timing is not declared until a measured
    service-specific variation exists.
    """

    resource_kind: LifecycleResourceKind = LifecycleResourceKind.TCP_LISTENER

    def __post_init__(self) -> None:
        if not isinstance(self.resource_kind, LifecycleResourceKind):
            raise ValueError("lifecycle.resource_kind must be a LifecycleResourceKind")


@dataclass(frozen=True, slots=True)
class StartupEvidence:
    """Declared proof-of-start for one service.

    `evidence_requires` names services that must themselves be evaluable before
    this evidence means anything. Empty for direct evidence.
    """

    kind: EvidenceKind
    target: str
    evidence_requires: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.kind, EvidenceKind):
            raise ValueError("startup_evidence.kind must be an EvidenceKind")
        if not self.target or not isinstance(self.target, str):
            raise ValueError("startup_evidence.target must be a non-empty string")
        if not isinstance(self.evidence_requires, tuple):
            raise ValueError("startup_evidence.evidence_requires must be a tuple")
        if len(self.evidence_requires) != len(set(self.evidence_requires)):
            raise ValueError("startup_evidence.evidence_requires contains duplicates")
        if self.kind is not EvidenceKind.PROXIED_URL and self.evidence_requires:
            raise ValueError("only proxied evidence may declare evidence_requires")


@dataclass(frozen=True, slots=True)
class LaunchSpec:
    """What to execute, and how a already-running instance is recognised.

    `owner_signature` is the L2 expected-execution identity: the substring that
    must appear in the command line of the process owning the port (or in one
    of its ancestors, per the trampoline model F4). It is declared, not derived
    -- see the module docstring.
    """

    kind: LaunchKind
    target: str
    args: tuple[str, ...] = ()
    owner_signature: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.kind, LaunchKind):
            raise ValueError("launch.kind must be a LaunchKind")
        if not self.target or not isinstance(self.target, str):
            raise ValueError("launch.target must be a non-empty string")
        if not isinstance(self.args, tuple):
            raise ValueError("launch.args must be a tuple")
        if not self.owner_signature:
            raise ValueError("launch.owner_signature must be declared (L2)")


@dataclass(frozen=True, slots=True)
class ServiceFact:
    """One managed service, entirely as data (D3)."""

    identity: str
    launch: LaunchSpec
    cwd: CwdAnchor
    port: str
    startup_evidence: StartupEvidence
    bootstrap_required: bool
    env_requirements: tuple[str, ...] = ()
    depends_on: tuple[str, ...] = ()
    display_name: str = ""
    lifecycle: LifecycleFact = field(default_factory=LifecycleFact)

    def __post_init__(self) -> None:
        if not self.identity or not isinstance(self.identity, str):
            raise ValueError("service.identity must be a non-empty string")
        if not isinstance(self.cwd, CwdAnchor):
            raise ValueError("service.cwd must be a CwdAnchor")
        if not self.port or not isinstance(self.port, str):
            raise ValueError("service.port must be a non-empty placeholder path")
        if not isinstance(self.bootstrap_required, bool):
            raise ValueError("service.bootstrap_required must be a bool")
        if not isinstance(self.lifecycle, LifecycleFact):
            raise ValueError("service.lifecycle must be a LifecycleFact")
        for name, value in (
            ("env_requirements", self.env_requirements),
            ("depends_on", self.depends_on),
        ):
            if not isinstance(value, tuple):
                raise ValueError(f"service.{name} must be a tuple")
            if len(value) != len(set(value)):
                raise ValueError(f"service.{name} contains duplicates")
        if self.identity in self.depends_on:
            raise ValueError("service.depends_on must not contain the service itself")
        if self.identity in self.startup_evidence.evidence_requires:
            raise ValueError("evidence_requires must not contain the service itself")


def resolve_placeholders(template: str, context: Mapping[str, Any]) -> str:
    """Substitute every `{dotted.path}` in ``template`` from ``context``.

    Raises `KeyError` on an unresolvable path: a start fact that cannot be
    resolved is a preflight failure, never a silently empty argument.
    """

    def _replace(match: re.Match[str]) -> str:
        value = _lookup(context, match.group(1))
        if value is None:
            raise KeyError(match.group(1))
        return str(value)

    return _PLACEHOLDER.sub(_replace, template)


def placeholder_paths(template: str) -> tuple[str, ...]:
    """Every dotted path referenced by ``template``, in order of appearance."""
    return tuple(match.group(1) for match in _PLACEHOLDER.finditer(template))


def _lookup(context: Mapping[str, Any], dotted: str) -> Any:
    current: Any = context
    for key in dotted.split("."):
        if not isinstance(current, Mapping) or key not in current:
            return None
        current = current[key]
    return current


def fact_for(identity: str, facts: tuple[ServiceFact, ...] | None = None) -> ServiceFact:
    """Look up one service fact by identity."""
    for item in facts if facts is not None else SERVICE_FACTS:
        if item.identity == identity:
            return item
    raise KeyError(f"unknown service identity {identity!r}")


def managed_identities(facts: tuple[ServiceFact, ...] | None = None) -> tuple[str, ...]:
    """Declared managed-set identities, in SERVICE_FACTS order.

    This is the sole inventory MainHost lifecycle may own. Heavy, Ollama and
    Device Agent are not members and must not be projected in.
    """
    return tuple(item.identity for item in (facts if facts is not None else SERVICE_FACTS))


# ---------------------------------------------------------------------------
# The managed set (D6): the five launcher-started services.
#
# Order is declared, not computed -- P5 requires config -> ENV export before
# Caddy starts, and Caddy's proxied evidence is only meaningful after the
# backends answer. Tunnel and MCP stdio adapters are OUT of managed scope (P7).
# ---------------------------------------------------------------------------

# The `{$GEPETTO_*}` keys the Caddyfile itself dereferences. Declared here as
# data because L3 forbids inventing ENV semantics: the required set is the
# Caddyfile's own requirement, and the values come from loader output alone.
_CADDY_ENV: tuple[str, ...] = (
    "GEPETTO_ACCESS_HOST",
    "GEPETTO_ACCESS_PORT",
    "GEPETTO_CADDY_HOST",
    "GEPETTO_CADDY_PORT",
    "GEPETTO_M2_HOST",
    "GEPETTO_M2_PORT",
    "GEPETTO_ROUTER_HOST",
    "GEPETTO_ROUTER_PORT",
    "GEPETTO_UI_ROOT",
)

_ROUTER_ENV: tuple[str, ...] = ()


# Where the Workbench UI answers, as a placeholder template resolved against
# loader output like every other declared address. It lives here rather than in
# the operator entry because "the UI is served through the proxy" is a fact
# about this system, and the entry is not allowed to know a service name (Cap-B).
WORKBENCH_UI: str = "http://{services.caddy.host}:{services.caddy.port}/"


SERVICE_FACTS: tuple[ServiceFact, ...] = (
    ServiceFact(
        identity="access",
        display_name="Access Service",
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="Gepetto.EC.file_service.adapters.http_adapter",
            owner_signature="-m Gepetto.EC.file_service.adapters.http_adapter",
        ),
        cwd=CwdAnchor.REPO_ROOT,
        port="services.access.port",
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.URL,
            target="http://{services.access.host}:{services.access.port}/health",
        ),
        bootstrap_required=True,
    ),
    ServiceFact(
        identity="router",
        display_name="Router Service",
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="uvicorn",
            args=(
                "Gepetto.EC.router.service:app",
                "--host",
                "{services.router.host}",
                "--port",
                "{services.router.port}",
            ),
            owner_signature="-m uvicorn Gepetto.EC.router.service:app",
        ),
        cwd=CwdAnchor.REPO_ROOT,
        port="services.router.port",
        # 200 here is process liveness only; the backend verdict lives in the
        # body and is deliberately never blocking. BL-085 records the existing
        # signal and does not upgrade it into a readiness contract (D3 fence).
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.URL,
            target="http://{services.router.host}:{services.router.port}/api/health",
        ),
        bootstrap_required=True,
        env_requirements=_ROUTER_ENV,
    ),
    ServiceFact(
        identity="workerbee",
        display_name="S5 Worker Bee",
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="Gepetto.EC.workerbee.http_adapter",
            owner_signature="-m Gepetto.EC.workerbee.http_adapter",
        ),
        cwd=CwdAnchor.REPO_ROOT,
        port="services.workerbee.port",
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.URL,
            target="http://{services.workerbee.host}:{services.workerbee.port}/health",
        ),
        bootstrap_required=False,
    ),
    ServiceFact(
        identity="m2",
        display_name="M2 Service",
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="Gepetto.M2.service",
            owner_signature="-m Gepetto.M2.service",
        ),
        cwd=CwdAnchor.REPO_ROOT,
        port="services.m2.port",
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.URL,
            target="http://{services.m2.host}:{services.m2.port}/health",
        ),
        bootstrap_required=False,
    ),
    ServiceFact(
        identity="caddy",
        display_name="Caddy Proxy",
        launch=LaunchSpec(
            kind=LaunchKind.EXECUTABLE,
            target="{paths.caddy_bin}",
            args=("run", "--config", "{paths.caddyfile}"),
            owner_signature="caddy.exe",
        ),
        cwd=CwdAnchor.LAUNCH_TARGET_DIR,
        port="services.caddy.port",
        # No own endpoint by design (P6). Evidence travels through the proxy to
        # a backend, so it is only evaluable once that backend is evaluable.
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.PROXIED_URL,
            target="http://{services.caddy.host}:{services.caddy.port}/access/health",
            evidence_requires=("access",),
        ),
        bootstrap_required=True,
        env_requirements=_CADDY_ENV,
        # Empty on purpose: Caddy's *start* needs only the prior ENV export
        # (P5), which preflight guarantees. Its dependency on the backends is
        # an evidence relation, carried by evidence_requires above.
        depends_on=(),
    ),
)


def _validate_slice(facts: tuple[ServiceFact, ...]) -> None:
    """Reject a facts slice that no generic consumer could execute."""
    identities = [item.identity for item in facts]
    if len(identities) != len(set(identities)):
        raise ValueError("SERVICE_FACTS contains duplicate identities")
    known = set(identities)
    for item in facts:
        unknown = (set(item.depends_on) | set(item.startup_evidence.evidence_requires)) - known
        if unknown:
            raise ValueError(
                f"{item.identity} references unknown services {sorted(unknown)}"
            )


_validate_slice(SERVICE_FACTS)
