# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Mutation Guard"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Guard"
# FilePath: "Gepetto/EC/mainhost_lifecycle/guard.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The single MainHost lifecycle mutation guard. Promoted from the bootstrap
#   campaign lock; contention path remains <logs_dir>/bootstrap-campaign.lock.
#   Stale PID and PID-reuse reclaim; live match is BUSY; malformed/unverifiable
#   holder is UNKNOWN_LOCK_OWNER and is never reclaimed.
# DocID: "ec-mainhost-lifecycle-guard-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:psutil"]
# ---

"""Single MainHost lifecycle mutation guard.

Scope is **one mutating lifecycle operation**, not the running services. STATUS
does not acquire this guard. During the BL-145 cutover the contention path is
exactly `<logs_dir>/bootstrap-campaign.lock` so existing START and new lifecycle
mutations cannot bypass each other.

Staleness is fail-closed and has no TTL:

    holder PID absent                         → proven stale → reclaim
    live PID + creation-marker mismatch       → proven PID reuse → reclaim
    live PID + matching creation marker       → BUSY, no mutation
    holder/marker cannot be parsed or current
    identity cannot be established            → UNKNOWN_LOCK_OWNER, no reclaim

A boolean live/dead probe cannot represent the third state, so classification
returns `HolderVerdict`, never a guessed boolean. Reclaim is the caller's signal
to re-observe the full requested scope before any mutation; this module does not
observe services.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import psutil

LOCK_FILENAME = "bootstrap-campaign.lock"

# "Cannot answer" is not "answered no", but for a staleness oracle both have to
# end somewhere. psutil takes a pid as a C long, so on Windows anything above
# 2**31-1 raises instead of returning False, and a process can vanish between
# two calls. Named once because both probes below degrade the same way.
_UNANSWERABLE = (psutil.Error, OverflowError, ValueError, OSError)


class HolderVerdict(StrEnum):
    """Classification of a recorded holder. UNKNOWN is not LIVE and not STALE."""

    LIVE = "LIVE"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class GuardReason(StrEnum):
    """Why acquire returned. RECLAIMED is a successful acquire after a stale clear."""

    ACQUIRED = "ACQUIRED"
    RECLAIMED = "RECLAIMED"
    BUSY = "BUSY"
    UNKNOWN_LOCK_OWNER = "UNKNOWN_LOCK_OWNER"
    CREATE_FAILED = "CREATE_FAILED"
    CLEAR_FAILED = "CLEAR_FAILED"


@dataclass(frozen=True, slots=True)
class LockHolder:
    """Who claims the lifecycle mutation scope right now.

    `run_id` is the operation identity (legacy field name kept so a live START
    campaign written before this promotion remains readable). `verb` and `scope`
    are required on newly written claims; missing values on a readable holder
    default to START / empty scope so an in-flight old START still classifies
    as BUSY rather than UNKNOWN.
    """

    pid: int
    run_id: str
    started_at: str
    host: str = ""
    interpreter: str = ""
    start_marker: str = ""
    verb: str = "START"
    scope: tuple[str, ...] = ()

    @property
    def operation_id(self) -> str:
        return self.run_id

    def to_dict(self) -> dict[str, object]:
        return {
            "pid": self.pid,
            "run_id": self.run_id,
            "started_at": self.started_at,
            "host": self.host,
            "interpreter": self.interpreter,
            "start_marker": self.start_marker,
            "verb": self.verb,
            "scope": list(self.scope),
        }

    @classmethod
    def from_dict(cls, value: object) -> "LockHolder | None":
        """Parse a holder or return None. None means malformed, not stale.

        Acquire is what refuses to reclaim an unverifiable holder. Returning
        None here is the malformed signal; treating it as stale at this layer
        would hide UNKNOWN_LOCK_OWNER.
        """
        if not isinstance(value, dict):
            return None
        try:
            scope_raw = value.get("scope", ())
            if isinstance(scope_raw, list):
                scope = tuple(str(item) for item in scope_raw)
            elif isinstance(scope_raw, tuple):
                scope = tuple(str(item) for item in scope_raw)
            else:
                return None
            verb = str(value.get("verb", "START") or "START")
            return cls(
                pid=int(value["pid"]),
                run_id=str(value["run_id"]),
                started_at=str(value.get("started_at", "")),
                host=str(value.get("host", "")),
                interpreter=str(value.get("interpreter", "")),
                start_marker=str(value.get("start_marker", "")),
                verb=verb,
                scope=scope,
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class LockOutcome:
    """The result of one acquire attempt, always reportable."""

    acquired: bool
    path: str
    detail: str
    reason: GuardReason
    holder: LockHolder | None = None
    cleared_stale: LockHolder | None = None

    @property
    def reclaimed(self) -> bool:
        return self.reason is GuardReason.RECLAIMED


def _is_windows() -> bool:
    """Read the platform at call time, never at import.

    A module-level constant would freeze the branch when the module is first
    imported, and the whole correctness claim here is that the two branches
    differ. Evaluating per call is what lets either one be exercised from the
    other platform.
    """
    return sys.platform == "win32"


def process_is_live(pid: int) -> bool:
    """Whether ``pid`` currently exists. The default staleness oracle.

    Platform-split on purpose. `os.kill(pid, 0)` is genuinely inert on POSIX
    and genuinely destructive on Windows: CPython maps signal 0 to
    `CTRL_C_EVENT` and calls `GenerateConsoleCtrlEvent`, which delivers a
    Ctrl+C to the whole console process group — it does not ask whether a
    process exists, it interrupts the caller's own toolchain.

    `psutil.pid_exists` only ever queries, and reports a process this user may
    not open as existing — the same posture as POSIX EPERM. Reading a foreign
    holder as dead would start a second mutation beside it.
    """
    if pid <= 0:
        # Guarded before the platform split so both branches agree. Windows
        # answers True for pid 0 (the System Idle Process), but no lifecycle
        # operation is ever held by it, so a lockfile naming it is corrupt,
        # not live.
        return False
    if _is_windows():
        try:
            return psutil.pid_exists(pid)
        except _UNANSWERABLE:
            # A pid psutil cannot even represent cannot name a live process.
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        return False
    return True


def process_start_marker(pid: int) -> str:
    """A stable per-instance marker for ``pid``, or ``""`` if unavailable.

    Pid alone cannot identify a process across time — the OS reuses pids. The
    process creation time distinguishes instances. An empty marker means
    "cannot tell"; the classifier then returns UNKNOWN rather than guessing
    live or stale.
    """
    if pid <= 0 or not _is_windows():
        return ""
    try:
        return str(psutil.Process(pid).create_time())
    except _UNANSWERABLE:
        return ""


def classify_holder(
    holder: LockHolder,
    is_live: Callable[[int], bool],
    read_marker: Callable[[int], str] | None = None,
) -> HolderVerdict:
    """Classify a recorded holder. UNKNOWN is fail-closed: no reclaim."""
    if not is_live(holder.pid):
        return HolderVerdict.STALE
    if not holder.start_marker:
        return HolderVerdict.UNKNOWN
    current = (read_marker or process_start_marker)(holder.pid)
    if not current:
        return HolderVerdict.UNKNOWN
    if current != holder.start_marker:
        return HolderVerdict.STALE
    return HolderVerdict.LIVE


def holder_is_live(
    holder: LockHolder,
    is_live: Callable[[int], bool],
    read_marker: Callable[[int], str] | None = None,
) -> bool:
    """True only for a verified live matching holder.

    Unverifiable is not live. Callers that need to reclaim must use
    `classify_holder` so UNKNOWN cannot be treated as stale.
    """
    return classify_holder(holder, is_live, read_marker) is HolderVerdict.LIVE


class LifecycleGuard:
    """Exclusive claim on one mutating MainHost lifecycle operation.

    Not a context manager on purpose: START must release on *every* terminal
    outcome including the ones it reports rather than raises, and a `with`
    block would quietly suggest that only exceptions matter.
    """

    def __init__(
        self,
        path: Path | str,
        *,
        pid: int | None = None,
        is_live: Callable[[int], bool] = process_is_live,
        now: Callable[[], str] | None = None,
        host: str = "",
        interpreter: str = "",
        start_marker: str | None = None,
        read_marker: Callable[[int], str] | None = None,
    ) -> None:
        self.path = Path(path)
        self._pid = os.getpid() if pid is None else pid
        self._is_live = is_live
        self._now = now or (lambda: datetime.now(UTC).isoformat(timespec="seconds"))
        self._host = host
        self._interpreter = interpreter
        self._start_marker = start_marker
        self._read_marker = read_marker
        self._held: LockHolder | None = None

    def _marker_now(self, pid: int) -> str:
        if self._read_marker is not None:
            return self._read_marker(pid)
        return process_start_marker(pid)

    def _claimed_marker(self) -> str:
        if self._start_marker is not None:
            return self._start_marker
        return self._marker_now(self._pid)

    @property
    def held(self) -> LockHolder | None:
        return self._held

    def read_holder(self) -> LockHolder | None:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            return LockHolder.from_dict(json.loads(raw))
        except ValueError:
            return None

    def acquire(
        self,
        operation_id: str,
        *,
        verb: str = "START",
        scope: Sequence[str] = (),
    ) -> LockOutcome:
        """Claim the mutation scope, reclaiming only a proven-stale holder."""
        holder = LockHolder(
            pid=self._pid,
            run_id=operation_id,
            started_at=self._now(),
            host=self._host,
            interpreter=self._interpreter,
            start_marker=self._claimed_marker(),
            verb=str(verb or "START"),
            scope=tuple(scope),
        )
        cleared: LockHolder | None = None

        for attempt in (1, 2):
            created, obstruction = self._write_exclusive(holder)
            if obstruction:
                return LockOutcome(
                    False,
                    str(self.path),
                    f"campaign lock could not be created at {self.path} — {obstruction}",
                    GuardReason.CREATE_FAILED,
                )
            if created:
                self._held = holder
                reason = (
                    GuardReason.RECLAIMED if cleared is not None else GuardReason.ACQUIRED
                )
                detail = f"campaign lock acquired by pid {self._pid}"
                if cleared is not None:
                    detail += (
                        f"; cleared stale lock of pid {cleared.pid} "
                        f"(run {cleared.run_id}, not live)"
                    )
                return LockOutcome(True, str(self.path), detail, reason, holder, cleared)

            try:
                raw = self.path.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            except OSError:
                return LockOutcome(
                    False,
                    str(self.path),
                    (
                        f"UNKNOWN_LOCK_OWNER: lifecycle lock at {self.path} "
                        "exists but could not be read; refusing rather than reclaiming"
                    ),
                    GuardReason.UNKNOWN_LOCK_OWNER,
                )

            try:
                payload = json.loads(raw)
            except ValueError:
                return LockOutcome(
                    False,
                    str(self.path),
                    (
                        f"UNKNOWN_LOCK_OWNER: lifecycle lock at {self.path} "
                        "is malformed; refusing rather than reclaiming"
                    ),
                    GuardReason.UNKNOWN_LOCK_OWNER,
                )

            existing = LockHolder.from_dict(payload)
            if existing is None:
                return LockOutcome(
                    False,
                    str(self.path),
                    (
                        f"UNKNOWN_LOCK_OWNER: lifecycle lock at {self.path} "
                        "is unverifiable; refusing rather than reclaiming"
                    ),
                    GuardReason.UNKNOWN_LOCK_OWNER,
                )

            verdict = classify_holder(existing, self._is_live, self._marker_now)
            if verdict is HolderVerdict.LIVE:
                return LockOutcome(
                    False,
                    str(self.path),
                    (
                        f"another MainHost lifecycle operation is live: "
                        f"pid {existing.pid} (run {existing.run_id}, "
                        f"verb {existing.verb}, started {existing.started_at}); "
                        "this invocation changes nothing"
                    ),
                    GuardReason.BUSY,
                    holder=existing,
                )
            if verdict is HolderVerdict.UNKNOWN:
                return LockOutcome(
                    False,
                    str(self.path),
                    (
                        f"UNKNOWN_LOCK_OWNER: holder pid {existing.pid} "
                        f"(run {existing.run_id}) at {self.path} cannot be verified; "
                        "this invocation changes nothing"
                    ),
                    GuardReason.UNKNOWN_LOCK_OWNER,
                    holder=existing,
                )

            if attempt == 1 and self._clear():
                cleared = existing
                continue
            return LockOutcome(
                False,
                str(self.path),
                (
                    f"stale campaign lock of pid {existing.pid} could not be "
                    "removed; refusing rather than starting beside it"
                ),
                GuardReason.CLEAR_FAILED,
                holder=existing,
            )

        return LockOutcome(
            False, str(self.path), "campaign lock not acquired", GuardReason.CREATE_FAILED
        )

    def release(self) -> bool:
        """Drop our claim. Idempotent; never removes a foreign holder's lock."""
        if self._held is None:
            return False
        current = self.read_holder()
        if current is not None and current.run_id != self._held.run_id:
            self._held = None
            return False
        removed = self._clear()
        self._held = None
        return removed

    def _write_exclusive(self, holder: LockHolder) -> tuple[bool, str]:
        """Create the lockfile or fail. O_EXCL is what makes acquire atomic.

        Returns ``(created, obstruction)``. `obstruction` is empty when the
        existing lock file is what stopped us — the ordinary contended case
        the retry loop above knows how to resolve. Any other `OSError` means
        the lock could not be created *at all*.
        """
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return False, f"{type(error).__name__}: {error}"
        try:
            handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False, ""
        except OSError as error:
            return False, f"{type(error).__name__}: {error}"
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(holder.to_dict(), stream, indent=2, sort_keys=True)
                stream.write("\n")
        except OSError as error:
            self._clear()
            return False, f"{type(error).__name__}: {error}"
        return True, ""

    def _clear(self) -> bool:
        try:
            self.path.unlink()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return True


# Cutover alias: existing START still constructs CampaignLock.
CampaignLock = LifecycleGuard
