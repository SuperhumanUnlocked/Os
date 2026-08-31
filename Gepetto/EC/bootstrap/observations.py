# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Observation Boundary"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Observations"
# FilePath: "Gepetto/EC/bootstrap/observations.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The injection boundary between the impure world and the pure decision core.
#   Every fact the classifier and planner need about the machine arrives as one
#   of these frozen values, so plan generation is a total function of its inputs.
# DocID: "ec-bootstrap-observations-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Observation types — the seam that makes the decision core testable.

`plan()` and `run_preflight()` never look at the OS. Everything they know
arrives here, which is what lets the unit suite drive every port class, every
owner/evidence gate and every campaign verdict without a live stack.

The trampoline model (F4) is why `ProcessObservation` carries ancestors: the
process that owns a listening socket is the *grandchild* of the spawn, and its
own command line may or may not carry the declared signature. Owner matching
therefore walks the chain rather than trusting one PID.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class ProcessObservation:
    """One observed process, with the ancestry needed for tree-aware matching.

    `ancestor_command_lines` runs parent-first. It exists because the uv
    trampoline splits every `.venv` python launch into two processes and the
    socket owner is the lower one (F4); matching only the direct PID would
    classify a correctly-owned port as foreign.
    """

    pid: int
    command_line: str
    ancestor_command_lines: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.pid, int) or isinstance(self.pid, bool) or self.pid < 0:
            raise ValueError("process.pid must be a non-negative int")
        if not isinstance(self.command_line, str):
            raise ValueError("process.command_line must be a string")
        if not isinstance(self.ancestor_command_lines, tuple):
            raise ValueError("process.ancestor_command_lines must be a tuple")

    def chain(self) -> tuple[str, ...]:
        """Own command line first, then ancestors parent-upward."""
        return (self.command_line, *self.ancestor_command_lines)


@dataclass(frozen=True, slots=True)
class PortObservation:
    """Observed TCP state of one port.

    `time_wait` counts server-side sockets on this local port that are held in
    TIME_WAIT. It is a separate field rather than a derived one because the
    listen-state query that the legacy launcher used cannot see them at all --
    that blind spot is the evidenced F5 restart race.
    """

    port: int
    listeners: tuple[ProcessObservation, ...] = ()
    time_wait: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.port, int) or isinstance(self.port, bool):
            raise ValueError("port observation.port must be an int")
        if not 0 < self.port < 65536:
            raise ValueError("port observation.port must be a valid TCP port")
        if not isinstance(self.listeners, tuple):
            raise ValueError("port observation.listeners must be a tuple")
        if not isinstance(self.time_wait, int) or isinstance(self.time_wait, bool):
            raise ValueError("port observation.time_wait must be an int")
        if self.time_wait < 0:
            raise ValueError("port observation.time_wait must not be negative")


@dataclass(frozen=True, slots=True)
class PortUsabilityProof:
    """Result of the bounded usability proof for a TIME_WAIT candidate (AC4).

    A TIME_WAIT observation alone proves nothing about bindability, so it only
    ever marks a *candidate*. This value carries the first real measurement.

    Contract on whoever produces it: the proof must not hold the target port at
    spawn time. `probes.prove_port_usable` satisfies that by binding and
    closing immediately without ever accepting a connection.
    """

    port: int
    usable: bool
    attempts: int = 1
    detail: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.usable, bool):
            raise ValueError("proof.usable must be a bool")
        if not isinstance(self.attempts, int) or isinstance(self.attempts, bool):
            raise ValueError("proof.attempts must be an int")
        if self.attempts < 1:
            raise ValueError("proof.attempts must be at least 1")


@dataclass(frozen=True, slots=True)
class EvidenceObservation:
    """Current startup-evidence result for one service.

    `satisfied` records only whether the declared signal answered as declared.
    BL-085 consumes existing service-specific evidence and does not upgrade it
    into a readiness contract (D3 fence) -- notably S2's 200, which is process
    liveness and not a backend verdict.
    """

    service: str
    satisfied: bool
    detail: str = ""

    def __post_init__(self) -> None:
        if not self.service or not isinstance(self.service, str):
            raise ValueError("evidence.service must be a non-empty string")
        if not isinstance(self.satisfied, bool):
            raise ValueError("evidence.satisfied must be a bool")


@dataclass(frozen=True, slots=True)
class PersistenceDryRun:
    """Consumed output of `Gepetto.persistence preflight --dry-run` (F3).

    The dry-run mutates nothing, which is exactly why the bootstrap consumes it
    in the fact phase. The mutating run is an apply-phase step and is never
    invoked from this package.
    """

    exit_code: int
    report: tuple[str, ...] = ()
    executed: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.exit_code, int) or isinstance(self.exit_code, bool):
            raise ValueError("persistence.exit_code must be an int")
        if not isinstance(self.report, tuple):
            raise ValueError("persistence.report must be a tuple")
        if not isinstance(self.executed, bool):
            raise ValueError("persistence.executed must be a bool")

    @property
    def bootable(self) -> bool:
        """True iff every managed DB is (or would be) bootable."""
        return self.executed and self.exit_code == 0


@dataclass(frozen=True, slots=True)
class EnvironmentObservation:
    """Machine facts the preflight verdict is built from (AC6b).

    Deliberately booleans plus identifying strings rather than paths-to-be-
    checked-later: the check happens once, at the impure edge, and the verdict
    is then a pure function of what was found.
    """

    bundle_marker_present: bool
    interpreter_path: str
    interpreter_present: bool
    interpreter_version: str = ""
    caddy_bin_present: bool = False
    caddyfile_present: bool = False
    windows_terminal_present: bool = False
    repo_root: str = ""
    bundle_root: str = ""

    def __post_init__(self) -> None:
        for name in (
            "bundle_marker_present",
            "interpreter_present",
            "caddy_bin_present",
            "caddyfile_present",
            "windows_terminal_present",
        ):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"environment.{name} must be a bool")


@dataclass(frozen=True, slots=True)
class CampaignObservations:
    """Everything `plan()` may know about the current machine state.

    Missing entries are meaningful and are never defaulted into success: a
    service with no port observation cannot be classified, and a service with
    no evidence observation cannot be called convergent.
    """

    ports: Mapping[int, PortObservation] = field(default_factory=dict)
    port_proofs: Mapping[int, PortUsabilityProof] = field(default_factory=dict)
    evidence: Mapping[str, EvidenceObservation] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("ports", "port_proofs", "evidence"):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise ValueError(f"observations.{name} must be a mapping")
            object.__setattr__(self, name, MappingProxyType(dict(value)))

    def port(self, port: int) -> PortObservation | None:
        return self.ports.get(port)

    def proof(self, port: int) -> PortUsabilityProof | None:
        return self.port_proofs.get(port)

    def evidence_for(self, service: str) -> EvidenceObservation | None:
        return self.evidence.get(service)
