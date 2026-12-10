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

import ntpath
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class Installation:
    """The installation whose services a bootstrap owns (BL-205 E-18).

    `kind` is `release` or `lane`. `anchor` is the directory every owned
    process image must resolve inside: `<ProdRoot>\\releases` for a release
    (so a release owns what another release of the same ProdRoot started), the
    lane root for a lane. `code_root` is the bootstrap's own tree. All three
    are resolved paths (junctions followed); `probes.own_installation` builds
    it, the decision core only compares.
    """

    kind: str
    anchor: str
    code_root: str

    def __post_init__(self) -> None:
        if self.kind not in ("release", "lane"):
            raise ValueError("installation.kind must be 'release' or 'lane'")
        if not self.anchor or not self.code_root:
            raise ValueError("installation.anchor and code_root must be set")


@dataclass(frozen=True, slots=True)
class ImageFacts:
    """What one process runs, resolved by the observer (junctions followed).

    `executable` is the image the OS reports, `argv0` the first command-line
    token when it is an absolute path; "" when unreadable or not absolute.
    """

    executable: str = ""
    argv0: str = ""


def argv0(command_line: str) -> str:
    """The first token of a Windows command line, if it is an absolute path."""
    text = command_line.strip()
    if text.startswith('"'):
        token = text[1:].partition('"')[0]
    else:
        token = text.split(maxsplit=1)[0] if text else ""
    drive, _ = ntpath.splitdrive(token)
    return token if drive and ntpath.isabs(token) else ""


@dataclass(frozen=True, slots=True)
class ReceiptFacts:
    """The build receipt beside an observed binary (BL-205 E-19), as read.

    `problem` is "" only when the receipt was readable, valid and its
    `binary_sha256` equals the sha256 of the observed process's own
    executable; `lane_root` is the receipt's lane root, resolved.
    """

    lane_root: str = ""
    problem: str = ""


@dataclass(frozen=True, slots=True)
class ProcessObservation:
    """One observed process, with the ancestry needed for tree-aware matching.

    `ancestor_command_lines` runs parent-first. It exists because the uv
    trampoline splits every `.venv` python launch into two processes and the
    socket owner is the lower one (F4); matching only the direct PID would
    classify a correctly-owned port as foreign.

    `owner_unknown` is the reason the process table could not be read (empty
    when it was). Such a process has no command line and no ancestry: its
    owner is unknown -- never "foreign" and never "ours" (F191-12).

    `image` and `parent_image` are the resolved images of the process and its
    direct parent; `receipt` is the build receipt beside the process's binary
    where one decides membership (a lane's Observer). Ownership needs them
    (BL-205 E-18/E-19, `ports.judge_owner`): the process carrying the service's
    signature must be the port holder or its direct parent, and its image must
    resolve inside this installation. The first entry of
    `ancestor_command_lines` is therefore always the direct parent's line, even
    when that line is empty. An observation built without image facts (a
    synthetic one) is judged on the argv0 text of its command lines.
    """

    pid: int
    command_line: str
    ancestor_command_lines: tuple[str, ...] = ()
    owner_unknown: str = ""
    image: ImageFacts | None = None
    parent_image: ImageFacts | None = None
    receipt: ReceiptFacts | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.pid, int) or isinstance(self.pid, bool) or self.pid < 0:
            raise ValueError("process.pid must be a non-negative int")
        if not isinstance(self.command_line, str):
            raise ValueError("process.command_line must be a string")
        if not isinstance(self.ancestor_command_lines, tuple):
            raise ValueError("process.ancestor_command_lines must be a tuple")
        if not isinstance(self.owner_unknown, str):
            raise ValueError("process.owner_unknown must be a string")
        if self.owner_unknown and (
            self.command_line or self.ancestor_command_lines
            or self.image or self.parent_image or self.receipt
        ):
            raise ValueError("a process whose owner is unknown carries no command lines")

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

    `unobserved` is the reason the TCP table could not be read (empty when it
    was). A port observed that way has no listeners and no TIME_WAIT because
    nobody looked, not because there are none: every consumer reads it as
    "not observed", never as free (F191-12).
    """

    port: int
    listeners: tuple[ProcessObservation, ...] = ()
    time_wait: int = 0
    unobserved: str = ""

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
        if not isinstance(self.unobserved, str):
            raise ValueError("port observation.unobserved must be a string")
        if self.unobserved and (self.listeners or self.time_wait):
            raise ValueError("an unobserved port carries no listeners and no TIME_WAIT")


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
    """Consumed output of `os_organism.persistence preflight --dry-run` (F3).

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
    # The installation this bootstrap owns services of (BL-205 E-18); None
    # when it could not be determined, which makes every listener UNKNOWN.
    installation: Installation | None = None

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
