# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Transition Capture"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Capture"
# FilePath: "Gepetto/EC/bootstrap/capture.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Per-transition diagnostics (AC5): service, argv identity, classified cause,
#   exit code when observable, and the captured launch-phase output. Retention
#   is current/last transition only, so each campaign truncates what it writes.
# DocID: "ec-bootstrap-capture-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Transition capture — why a start failed, after the window is gone.

The legacy launcher captured nothing: service output existed only in a console
that the teardown then closed, so a bind refusal surfaced fifteen seconds later
as a health timeout with no trace of the real error. Every field here exists to
close one half of that.

Retention is deliberately **current/last transition only**. This is lifecycle
diagnostics, not history: long-term telemetry belongs to Epoptis or another
explicit owner, and a bootstrap that silently grew a log archive would be
claiming an ownership it does not have. Each campaign therefore truncates the
per-service log it is about to write.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

CAPTURE_DIRNAME = "bootstrap"
CAMPAIGN_FILENAME = "campaign.json"

# How much of a service's launch-phase output the report quotes inline. The full
# file is always named; this is the part an operator reads without opening it.
TAIL_LINES = 12


@dataclass(frozen=True, slots=True)
class PhaseMark:
    """When one campaign phase began.

    `elapsed` is seconds since the campaign started, so two runs can be
    compared by subtracting marks without parsing `at`. Marks record starts,
    not durations: a phase's duration is the next mark's `elapsed` minus its
    own, and the last one's is the campaign total. That keeps a crashed or
    truncated campaign's timeline readable instead of leaving a phase with no
    duration at all.
    """

    name: str
    at: str
    elapsed: float

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "at": self.at, "elapsed": round(self.elapsed, 3)}


@dataclass
class Progress:
    """Phase announcements and their timing, for one campaign.

    Lives outside `Runtime` because the two slowest phases -- loading config and
    preflight, the latter running the persistence dry-run as a subprocess --
    happen before a `Runtime` can be built at all, and a timeline missing them
    would be a timeline of the fast part.

    Callable, so call sites read as `runtime.progress("…")` rather than as
    bookkeeping. Silent unless given an `announce`.
    """

    announce: Callable[[str], None] | None = None
    clock: Callable[[], float] = time.monotonic
    timestamp: Callable[[], str] = lambda: datetime.now(UTC).isoformat(timespec="milliseconds")
    marks: list[PhaseMark] = field(default_factory=list)
    _started_at: float | None = None

    def __call__(self, message: str) -> None:
        now = self.clock()
        if self._started_at is None:
            self._started_at = now
        self.marks.append(
            PhaseMark(name=message, at=self.timestamp(), elapsed=now - self._started_at)
        )
        if self.announce is not None:
            self.announce(message)


@dataclass(frozen=True, slots=True)
class TransitionRecord:
    """One service's transition, as diagnosed.

    `exit_code is None` is a real answer, not a gap: the pane seam cannot
    observe a service's code because `wt.exe` returns before the service does.
    """

    identity: str
    display_name: str
    outcome: str
    detail: str
    argv: tuple[str, ...] = ()
    cause: str = ""
    exit_code: int | None = None
    port: int | None = None
    log_path: str = ""
    output_tail: tuple[str, ...] = ()

    @property
    def argv_identity(self) -> str:
        return " ".join(self.argv)

    def to_dict(self) -> dict[str, object]:
        return {
            "identity": self.identity,
            "display_name": self.display_name,
            "outcome": self.outcome,
            "detail": self.detail,
            "argv": list(self.argv),
            "cause": self.cause,
            "exit_code": self.exit_code,
            "port": self.port,
            "log_path": self.log_path,
            "output_tail": list(self.output_tail),
        }


@dataclass
class CaptureStore:
    """Where transition evidence lands, and the only thing that writes there."""

    root: Path
    _opened: set[str] = field(default_factory=set)

    def __init__(self, logs_dir: Path | str) -> None:
        self.root = Path(logs_dir) / CAPTURE_DIRNAME
        self._opened = set()

    def log_path(self, identity: str) -> Path:
        return self.root / f"{identity}.log"

    def campaign_path(self) -> Path:
        return self.root / CAMPAIGN_FILENAME

    def begin(self, identity: str) -> Path:
        """Truncate and return this service's log for the current transition.

        Truncation IS the retention policy (current/last only). Doing it at
        spawn rather than at read time means a campaign that dies mid-flight
        still leaves exactly one transition behind, not two interleaved.
        """
        path = self.log_path(identity)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        self._opened.add(identity)
        return path

    def tail(self, identity: str, lines: int = TAIL_LINES) -> tuple[str, ...]:
        """Last ``lines`` non-empty lines of a service's captured output."""
        path = self.log_path(identity)
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ()
        kept = [line.rstrip() for line in content.splitlines() if line.strip()]
        return tuple(kept[-lines:])

    def note(self, identity: str, message: str) -> None:
        """Append a bootstrap-authored line to a service's transition log.

        Bootstrap-authored lines are prefixed so they are never mistaken for
        the service's own output when read back.
        """
        path = self.log_path(identity)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(f"[bootstrap] {message}\n")
        except OSError:
            # Diagnostics must never be able to fail a campaign.
            pass

    def write_campaign(self, payload: dict[str, object]) -> Path | None:
        path = self.campaign_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        except OSError:
            return None
        return path
