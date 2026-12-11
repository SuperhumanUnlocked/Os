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
(the Caddyfile reads `{$OS_ORGANISM_*}` at process start), which is why its
`depends_on` is empty. Its *evidence* is the Workbench root it serves, with
no backend prerequisite; Access keeps its own `/health` proof.

`bootstrap_required` is campaign-local. It is deliberately NOT the Frame's
per-Operating-Mode criticality and must not be read as such.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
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


class PaneGroup(StrEnum):
    """The Windows Terminal tab a service's pane opens in.

    Declaration order is tab order: START opens one tab per group that has a
    member to start, in this order, and leaves the window on the first. Inside
    a tab the panes follow inventory order, at equal widths. The pane spawn
    reads only this value and never a service name.
    """

    CORE = "core"
    EDGE = "edge"


@dataclass(frozen=True, slots=True)
class LifecycleFact:
    """Lifecycle facts consumed by MainHost lifecycle authority (BL-145).

    Owner-signature evidence stays on `LaunchSpec` — duplicating it here would
    be a second identity. Stop timing is not declared until a measured
    service-specific variation exists.

    `stop_command` is the service's own orderly-stop command as an argv
    template (placeholders like `launch`), run in place of the generic
    CTRL_BREAK step; the bounded same-incarnation force stays the fallback.
    Empty means the generic stop path.

    `isolated` marks a member whose STOP never holds the others: foreign or
    unverifiable evidence on its port leaves it untouched instead of refusing
    the whole STOP/RESTART, and a failure to stop it degrades the result
    instead of failing it. Only an optional service may be isolated.
    """

    resource_kind: LifecycleResourceKind = LifecycleResourceKind.TCP_LISTENER
    stop_command: tuple[str, ...] = ()
    isolated: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.resource_kind, LifecycleResourceKind):
            raise ValueError("lifecycle.resource_kind must be a LifecycleResourceKind")
        if not isinstance(self.stop_command, tuple):
            raise ValueError("lifecycle.stop_command must be a tuple")
        if any(not item or not isinstance(item, str) for item in self.stop_command):
            raise ValueError("lifecycle.stop_command items must be non-empty strings")
        if not isinstance(self.isolated, bool):
            raise ValueError("lifecycle.isolated must be a bool")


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

    `start_check` is the isolation marker: a no-start command,
    as an argv template whose first item is a PowerShell script. The campaign
    runs it in the PowerShell 7 host before spawning. A non-zero exit skips
    the service as BLOCKED, naming the check's last output line, without a
    pane and without an evidence wait. A failed start of a service that
    declares it also names its last output line. Empty means neither happens:
    the service starts exactly as before.
    """

    kind: LaunchKind
    target: str
    args: tuple[str, ...] = ()
    owner_signature: str = ""
    start_check: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.kind, LaunchKind):
            raise ValueError("launch.kind must be a LaunchKind")
        if not self.target or not isinstance(self.target, str):
            raise ValueError("launch.target must be a non-empty string")
        if not isinstance(self.args, tuple):
            raise ValueError("launch.args must be a tuple")
        if not self.owner_signature:
            raise ValueError("launch.owner_signature must be declared (L2)")
        if not isinstance(self.start_check, tuple) or any(
            not item or not isinstance(item, str) for item in self.start_check
        ):
            raise ValueError("launch.start_check must be a tuple of non-empty strings")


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
    # ENV keys pointed at `<logs_dir>\<identity>` on this service's own child
    # process only (BL-162 AP-3): where a service keeps runtime data of its
    # own, so it lands under the state root and never inside a sealed release
    # or the operator profile. Never exported to the bootstrap's environment.
    child_state_env: tuple[str, ...] = ()
    # The pane's tab (`PaneGroup`); see the enum for the layout rule.
    pane_group: PaneGroup = PaneGroup.CORE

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
        if self.lifecycle.isolated and self.bootstrap_required:
            raise ValueError("service.lifecycle.isolated requires bootstrap_required=False")
        if not isinstance(self.pane_group, PaneGroup):
            raise ValueError("service.pane_group must be a PaneGroup")
        for name, value in (
            ("env_requirements", self.env_requirements),
            ("depends_on", self.depends_on),
            ("child_state_env", self.child_state_env),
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
# The managed set (D6): the five launcher-started Workbench services plus the
# optional Epoptis Observer, six in all.
#
# Order is declared, not computed -- P5 requires config -> ENV export before
# Caddy starts. Tunnel and MCP stdio adapters are OUT of managed scope (P7).
# ---------------------------------------------------------------------------

# The `{$OS_ORGANISM_*}` keys the Caddyfile itself dereferences. Declared here as
# data because L3 forbids inventing ENV semantics: the required set is the
# Caddyfile's own requirement, and the values come from loader output alone.
_CADDY_ENV: tuple[str, ...] = (
    "OS_ORGANISM_ACCESS_HOST",
    "OS_ORGANISM_ACCESS_PORT",
    "OS_ORGANISM_CADDY_HOST",
    "OS_ORGANISM_CADDY_PORT",
    "OS_ORGANISM_M2_HOST",
    "OS_ORGANISM_M2_PORT",
    "OS_ORGANISM_ROUTER_HOST",
    "OS_ORGANISM_ROUTER_PORT",
    "OS_ORGANISM_UI_ROOT",
)

_ROUTER_ENV: tuple[str, ...] = ()


# Where the Workbench UI answers, as a placeholder template resolved against
# loader output like every other declared address. It lives here rather than in
# the operator entry because "the UI is served through the proxy" is a fact
# about this system, and the entry is not allowed to know a service name (Cap-B).
WORKBENCH_UI: str = "http://{services.caddy.host}:{services.caddy.port}/"


# ---------------------------------------------------------------------------
# Derived resolution keys.
#
# The Epoptis Observer has no key in os_organism/config and gets none: its port is
# a fixed offset from the Os (Caddy) port, the pairing contract the Observer
# itself enforces in reverse (port - 820 is its paired Os origin). The lane
# command that starts and stops it lives in this code tree. Its machine file
# follows the optional `paths.machine_config_dir`. All three are derived
# here, once, under `_`-prefixed keys loader output can never carry.
# ---------------------------------------------------------------------------

# The resolution-context key carrying the bootstrap's own `Installation`
# (BL-205 E-18). Not a placeholder: ownership decisions read it.
INSTALLATION_KEY: str = "_installation"
EPOPTIS_KEY: str = "_epoptis"
EPOPTIS_PORT_OFFSET: int = 820
# The lane command, relative to the bundle root (`<code root>\os_organism`, the
# loader's `_bundle_root`). It verifies the build receipt and selects the
# instance by port, so MainHost never builds, never locates the binary and
# never reads the machine file. A missing script is a start-time failure of
# this optional service, never a preflight failure. A string join, not
# pathlib: this module stays free of OS access (test_plan purity guard).
EPOPTIS_LANE_COMMAND: str = r"Epoptis\dependency_reporting\Invoke-Observer.ps1"
# The Observer's machine file inside the optional `paths.machine_config_dir`
# (BL-203). The lane command has no default machine file (F203-02): an empty
# third argument is "not given", which it refuses for every verb used here.
EPOPTIS_MACHINE_FILE: str = "observer.local.json"
# BL-205 E-19: a lane's Observer binary lives in machine-local state
# (`<machine root>\epoptis-observer\<lane key>\bin`), outside the lane root, so
# installation membership cannot be read from its path. It is proven instead
# by the build receipt the Observer contract writes beside every placed
# binary: `lane_root` must be this lane, `binary_sha256` the running file.
# Read only, never located or computed: the binary is the observed process's
# own executable (`ports.judge_owner`). Keyed by owner signature.
LANE_RECEIPTS: Mapping[str, str] = MappingProxyType(
    {"epoptis-observer.exe": "epoptis-observer.receipt.json"}
)


# BL-205 E-21: an owned process runs one of these images, relative to a
# materialized release (`<ProdRoot>\releases\<tag>`) or to a lane root, in
# either package layout (D-24). A module signature (`-m ...`) runs the tree's
# own venv interpreter; an image signature its binary at its tree place. The
# real executable path decides, never the command line.
VENV_INTERPRETER = r".venv\Scripts\python.exe"
KNOWN_IMAGES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "caddy.exe": tuple(rf"{package}\EC\caddy\runtime\caddy.exe" for package in ("os_organism", "Gepetto")),
    "epoptis-observer.exe": tuple(
        rf"{package}\Epoptis\observer\bin\epoptis-observer.exe" for package in ("os_organism", "Gepetto")
    ),
})


def with_derived_keys(context: Mapping[str, Any]) -> dict[str, Any]:
    """``context`` plus the derived `_epoptis` keys. Pure; reads nothing.

    The single place those keys are built: preflight resolves the facts
    against its result, and lifecycle operations must use it too, because the
    sixth fact's port does not resolve against bare `config.as_context()`.
    `port` and `lane_command` are omitted only when their source is missing
    (`services.caddy.port`, `_bundle_root`), which loader output always
    carries. `machine_file` is always present: the Observer's machine file
    under a set `paths.machine_config_dir`, else "" (unset). The lane command
    refuses "" (it has no default, F203-02): with the key unset the start
    check refuses, so the optional Observer is skipped, and its stop command
    refuses as well.
    """
    resolved = dict(context)
    derived: dict[str, Any] = {}
    caddy_port = _lookup(context, "services.caddy.port")
    if isinstance(caddy_port, int) and not isinstance(caddy_port, bool):
        derived["port"] = caddy_port + EPOPTIS_PORT_OFFSET
    bundle_root = context.get("_bundle_root")
    if isinstance(bundle_root, str) and bundle_root:
        derived["lane_command"] = bundle_root.rstrip("\\/") + "\\" + EPOPTIS_LANE_COMMAND
    machine_config_dir = _lookup(context, "paths.machine_config_dir")
    derived["machine_file"] = (
        machine_config_dir.rstrip("\\/") + "\\" + EPOPTIS_MACHINE_FILE
        if isinstance(machine_config_dir, str) and machine_config_dir
        else ""
    )
    resolved[EPOPTIS_KEY] = derived
    return resolved


SERVICE_FACTS: tuple[ServiceFact, ...] = (
    ServiceFact(
        identity="access",
        display_name="Access Service",
        pane_group=PaneGroup.EDGE,
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="os_organism.EC.file_service.adapters.http_adapter",
            owner_signature="-m os_organism.EC.file_service.adapters.http_adapter",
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
        pane_group=PaneGroup.CORE,
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="uvicorn",
            args=(
                "os_organism.EC.router.service:app",
                "--host",
                "{services.router.host}",
                "--port",
                "{services.router.port}",
            ),
            owner_signature="-m uvicorn os_organism.EC.router.service:app",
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
        pane_group=PaneGroup.CORE,
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="os_organism.EC.workerbee.http_adapter",
            owner_signature="-m os_organism.EC.workerbee.http_adapter",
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
        pane_group=PaneGroup.CORE,
        launch=LaunchSpec(
            kind=LaunchKind.PYTHON_MODULE,
            target="os_organism.M2.service",
            owner_signature="-m os_organism.M2.service",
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
        pane_group=PaneGroup.EDGE,
        launch=LaunchSpec(
            kind=LaunchKind.EXECUTABLE,
            target="{paths.caddy_bin}",
            args=("run", "--config", "{paths.caddyfile}"),
            owner_signature="caddy.exe",
        ),
        cwd=CwdAnchor.LAUNCH_TARGET_DIR,
        port="services.caddy.port",
        # Direct URL of the Workbench root. Caddy has no admin endpoint (P6);
        # proving `/` is served is this service's own startup evidence, not a
        # proxied Access health check. Access remains independently required.
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.URL,
            target=WORKBENCH_UI,
        ),
        bootstrap_required=True,
        env_requirements=_CADDY_ENV,
        # Empty on purpose: Caddy's *start* needs only the prior ENV export
        # (P5), which preflight guarantees.
        depends_on=(),
        # Caddy keeps autosave.json, instance.uuid and its storage under
        # `$XDG_CONFIG_HOME\caddy` / `$XDG_DATA_HOME\caddy` (default: the
        # operator's %AppData%). Both point at `<logs_dir>\caddy`.
        child_state_env=("XDG_CONFIG_HOME", "XDG_DATA_HOME"),
    ),
    # The sixth, optional service. Its failure never blocks the
    # five above (bootstrap_required=False -> DEGRADED_USABLE). Started through
    # the lane command, which runs `epoptis-observer.exe run` in the foreground
    # of this pane; the instance is the machine-file entry with this port. The
    # owner is the Observer binary itself, found through its listener (D1).
    # `target` is a PowerShell script: the pane's pwsh runs it with `&`, and
    # whoever runs `stop_command` must hand it to the same PowerShell 7 host.
    ServiceFact(
        identity="epoptis",
        display_name="Epoptis Observer",
        pane_group=PaneGroup.EDGE,
        launch=LaunchSpec(
            kind=LaunchKind.EXECUTABLE,
            target="{_epoptis.lane_command}",
            # Positional port and machine file: the pane script quotes every
            # argument, and a quoted '-Port' would reach PowerShell as a
            # value. The machine file is "" unless `paths.machine_config_dir`
            # is set; the lane command refuses "" (no default machine file).
            args=("start", "{_epoptis.port}", "{_epoptis.machine_file}"),
            owner_signature="epoptis-observer.exe",
            # No machine file, no instance entry, an instance of another code
            # tree, no binary, a refused receipt: known before start, so the
            # campaign skips the pane instead of timing out.
            start_check=(
                "{_epoptis.lane_command}", "check", "{_epoptis.port}", "{_epoptis.machine_file}",
            ),
        ),
        cwd=CwdAnchor.REPO_ROOT,
        port="_epoptis.port",
        startup_evidence=StartupEvidence(
            kind=EvidenceKind.URL,
            target="http://127.0.0.1:{_epoptis.port}/health",
        ),
        bootstrap_required=False,
        lifecycle=LifecycleFact(
            stop_command=(
                "{_epoptis.lane_command}", "stop", "{_epoptis.port}", "{_epoptis.machine_file}",
            ),
            isolated=True,
        ),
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
