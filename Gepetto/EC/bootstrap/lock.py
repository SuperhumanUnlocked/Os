# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Campaign Lock"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Lock"
# FilePath: "Gepetto/EC/bootstrap/lock.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Campaign lock (L1): one campaign execution per scope. Acquired at apply
#   start, released on every terminal outcome, stale-detected after a crash.
#   A live foreign holder is a CONFLICT that leaves the first campaign alone.
# DocID: "ec-bootstrap-lock-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Campaign lock (L1, normative).

Scope is **one campaign execution**, not the running services. That distinction
is the whole design: the lock says "a bootstrap is currently deciding and
spawning", never "these services are mine". After release the next start
classifies reality from ports and evidence (`ALREADY_RUNNING | WAIT_PORT |
START | CONFLICT`) and never consults a dead lock -- which is why releasing on
*every* terminal outcome matters more than holding it correctly.

Stale detection is by liveness of the recorded PID, injected rather than
imported, so the crash path is testable without killing processes. PID reuse is
the known weakness of every pidfile; it is narrowed here by also recording the
process start time where the platform offers one, and by the fact that a false
"live" reading costs a refused campaign (safe) rather than two concurrent ones.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

LOCK_FILENAME = "bootstrap-campaign.lock"


@dataclass(frozen=True, slots=True)
class LockHolder:
    """Who claims the campaign scope right now."""

    pid: int
    run_id: str
    started_at: str
    host: str = ""
    interpreter: str = ""
    # Process-instance marker (A3/L1): pid alone is reused by the OS, so a
    # long-dead campaign's lock would otherwise look live forever.
    start_marker: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "pid": self.pid,
            "run_id": self.run_id,
            "started_at": self.started_at,
            "host": self.host,
            "interpreter": self.interpreter,
            "start_marker": self.start_marker,
        }

    @classmethod
    def from_dict(cls, value: object) -> "LockHolder | None":
        """Tolerant by design: an unreadable lock is treated as stale, not fatal.

        A corrupt lockfile must not be able to wedge every future campaign --
        the cost of getting this wrong in the strict direction is a system that
        can never start again without manual file surgery.
        """
        if not isinstance(value, dict):
            return None
        try:
            return cls(
                pid=int(value["pid"]),
                run_id=str(value["run_id"]),
                started_at=str(value.get("started_at", "")),
                host=str(value.get("host", "")),
                interpreter=str(value.get("interpreter", "")),
                start_marker=str(value.get("start_marker", "")),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class LockOutcome:
    """The result of one acquire attempt, always reportable."""

    acquired: bool
    path: str
    detail: str
    holder: LockHolder | None = None
    cleared_stale: LockHolder | None = None


_WINDOWS = sys.platform == "win32"

# Win32 constants, named rather than inlined so the calls below read as the
# documented API they are.
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_ERROR_INVALID_PARAMETER = 87
_MAX_PID = 0xFFFFFFFF


class _FILETIME(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    @property
    def value(self) -> int:
        return (self.high << 32) | self.low


def _kernel32():
    """Bind the handful of kernel32 entry points this module uses.

    Signatures are declared explicitly: `OpenProcess` returns a HANDLE, and
    without `restype = c_void_p` ctypes truncates it to a 32-bit int on a
    64-bit build, which turns a valid handle into a bogus one.
    """
    lib = ctypes.WinDLL("kernel32", use_last_error=True)
    lib.OpenProcess.restype = ctypes.c_void_p
    lib.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    lib.GetExitCodeProcess.restype = ctypes.c_int
    lib.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
    lib.GetProcessTimes.restype = ctypes.c_int
    lib.GetProcessTimes.argtypes = (ctypes.c_void_p,) + (ctypes.POINTER(_FILETIME),) * 4
    lib.CloseHandle.restype = ctypes.c_int
    lib.CloseHandle.argtypes = (ctypes.c_void_p,)
    return lib


def _windows_process_is_live(pid: int) -> bool:
    """Existence probe that only ever *queries*.

    `os.kill(pid, 0)` must never be used here. On Windows CPython maps signal 0
    to `CTRL_C_EVENT` and calls `GenerateConsoleCtrlEvent`, which delivers a
    Ctrl+C to the whole console process group -- it does not ask whether a
    process exists, it interrupts the caller's own toolchain. Verified the hard
    way: the earlier `os.kill` form killed the session that ran its test.
    """
    lib = _kernel32()
    handle = lib.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not handle:
        error = ctypes.get_last_error()
        # Access denied means the process exists but belongs to someone else.
        # Treating that as dead would let a second campaign start beside a live
        # one, so it counts as live -- the same posture as POSIX EPERM.
        return error == _ERROR_ACCESS_DENIED
    try:
        code = ctypes.c_uint32()
        if not lib.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        # STILL_ACTIVE (259) is the documented "has not exited" marker. A
        # process that genuinely exits WITH code 259 reads as live until its
        # handle is released; the cost of that rare mistake is one refused
        # campaign, never two concurrent ones.
        return code.value == _STILL_ACTIVE
    finally:
        lib.CloseHandle(handle)


def process_is_live(pid: int) -> bool:
    """Whether ``pid`` currently exists. The default staleness oracle.

    Platform-split on purpose: the POSIX signal-0 probe is genuinely inert
    there, and genuinely destructive on Windows (see `_windows_process_is_live`).
    """
    if pid <= 0:
        return False
    if _WINDOWS:
        if pid > _MAX_PID:
            # Out of range for a DWORD; cannot name a live process. Reached
            # from a corrupt lockfile, which must degrade to "stale".
            return False
        try:
            return _windows_process_is_live(pid)
        except OSError:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        # A pid too large for the platform's C int cannot name a live process.
        # Degrades to "stale" rather than raising: an exception here would
        # wedge every future campaign.
        return False
    return True


def process_start_marker(pid: int) -> str:
    """A stable per-instance marker for ``pid``, or ``""`` if unavailable.

    Pid alone cannot identify a process across time -- the OS reuses pids, and
    a reused one would make a long-dead campaign's lock look live forever (L1
    honesty). The process creation time distinguishes instances, so a lock whose
    marker no longer matches is recognised as stale even though its pid exists.

    Best-effort by design: an empty marker means "cannot tell", and the caller
    falls back to the pid check rather than refusing.
    """
    if pid <= 0 or not _WINDOWS or pid > _MAX_PID:
        return ""
    try:
        lib = _kernel32()
        handle = lib.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if not handle:
            return ""
        try:
            created, exited, kernel, user = (_FILETIME() for _ in range(4))
            ok = lib.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            )
            return str(created.value) if ok else ""
        finally:
            lib.CloseHandle(handle)
    except OSError:
        return ""


def holder_is_live(holder: "LockHolder", is_live: Callable[[int], bool]) -> bool:
    """Whether a recorded holder still names a running campaign (L1).

    Two conditions, not one: the pid must exist **and**, when both sides carry a
    start marker, the markers must agree. A mismatch means the pid was reused by
    an unrelated process, so the lock is stale no matter how alive that pid is.
    """
    if not is_live(holder.pid):
        return False
    if not holder.start_marker:
        return True  # written by a build that could not measure one
    current = process_start_marker(holder.pid)
    if not current:
        return True  # cannot measure now; the pid check is all we have
    return current == holder.start_marker


class CampaignLock:
    """Exclusive claim on one campaign execution.

    Not a context manager on purpose: `apply` must release on *every* terminal
    outcome including the ones it reports rather than raises, and a `with` block
    would quietly suggest that only exceptions matter.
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
    ) -> None:
        self.path = Path(path)
        self._pid = os.getpid() if pid is None else pid
        self._is_live = is_live
        self._now = now or (lambda: datetime.now(UTC).isoformat(timespec="seconds"))
        self._host = host
        self._interpreter = interpreter
        self._held: LockHolder | None = None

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

    def acquire(self, run_id: str) -> LockOutcome:
        """Claim the campaign scope, clearing a stale claim if one is found."""
        holder = LockHolder(
            pid=self._pid,
            run_id=run_id,
            started_at=self._now(),
            host=self._host,
            interpreter=self._interpreter,
            start_marker=process_start_marker(self._pid),
        )
        cleared: LockHolder | None = None

        for attempt in (1, 2):
            created, obstruction = self._write_exclusive(holder)
            if obstruction:
                # The lock file is not what stopped us, so none of the
                # contention handling below applies: there is no holder to
                # read, nothing to clear, and a retry would fail identically.
                # Name the real error and the path -- an operator cannot act on
                # "could not be read or cleared" for a file that never existed.
                return LockOutcome(
                    False,
                    str(self.path),
                    f"campaign lock could not be created at {self.path} — {obstruction}",
                )
            if created:
                self._held = holder
                detail = f"campaign lock acquired by pid {self._pid}"
                if cleared is not None:
                    detail += (
                        f"; cleared stale lock of pid {cleared.pid} "
                        f"(run {cleared.run_id}, not live)"
                    )
                return LockOutcome(True, str(self.path), detail, holder, cleared)

            existing = self.read_holder()
            if existing is None:
                # Unreadable or vanished between the failed create and the read.
                # Treated as stale: see LockHolder.from_dict.
                if attempt == 1 and self._clear():
                    continue
                return LockOutcome(
                    False,
                    str(self.path),
                    "campaign lock exists but could not be read or cleared",
                )

            if holder_is_live(existing, self._is_live):
                return LockOutcome(
                    False,
                    str(self.path),
                    (
                        f"another bootstrap campaign is live: pid {existing.pid} "
                        f"(run {existing.run_id}, started {existing.started_at}); "
                        "this invocation changes nothing"
                    ),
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
                holder=existing,
            )

        # Unreachable: the loop returns on every path.
        return LockOutcome(False, str(self.path), "campaign lock not acquired")

    def release(self) -> bool:
        """Drop our claim. Idempotent; never removes a foreign holder's lock."""
        if self._held is None:
            return False
        current = self.read_holder()
        if current is not None and current.run_id != self._held.run_id:
            # Someone else's lock now sits at our path (we were declared stale
            # and superseded). Removing it would strand a live campaign.
            self._held = None
            return False
        removed = self._clear()
        self._held = None
        return removed

    def _write_exclusive(self, holder: LockHolder) -> tuple[bool, str]:
        """Create the lockfile or fail. O_EXCL is what makes acquire atomic.

        Returns ``(created, obstruction)``. `obstruction` is empty when the
        existing lock file is what stopped us -- the ordinary contended case
        the retry loop above knows how to resolve. Any other `OSError` means
        the lock could not be created *at all*: no permission, an unwritable or
        unreachable directory, a bad path. Those must not be folded into the
        contended case; doing so produced a report telling the operator a lock
        existed when the directory itself was never writable.
        """
        # Deliberately separate from the create below. `mkdir` raises
        # FileExistsError too -- when something that is not a directory sits on
        # the parent path -- and folding the two together would put that back
        # into the "a lock file is already there" branch, which is the exact
        # misreading this repair exists to remove. Only O_EXCL may claim that.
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
