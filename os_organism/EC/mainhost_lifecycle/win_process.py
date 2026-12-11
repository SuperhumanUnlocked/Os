"""Measured Windows leaf control for MainHost lifecycle.

This module owns the Windows STOP *mechanism*, not productive STOP/RESTART
verbs. Mutation is leaf-first and identity-checked. The controller process
never calls ``AttachConsole`` or ``GenerateConsoleCtrlEvent`` itself.

Safe mutation identity is ``pid + create_time + executable`` plus expected
owner/resource/process-tree evidence. PID or argv alone is not enough: the
venv launcher and the inner Python leaf can share argv.
"""

from __future__ import annotations

import ntpath
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import psutil

from os_organism.EC.bootstrap.facts import ServiceFact, resolve_placeholders
from os_organism.EC.bootstrap.ports import (
    ImageFacts,
    Installation,
    Membership,
    OwnerLink,
    ReceiptFacts,
    installation_from,
    judge_owner,
)
from os_organism.EC.bootstrap.ports import owner_signature as declared_owner_signature
from os_organism.EC.bootstrap.spawn import resolve_shell

from .guard import process_is_live
from .models import OwnershipState

# Bounded waits. Service-specific variation is not declared until measured.
GRACEFUL_TIMEOUT_SEC = 10.0
FORCE_TIMEOUT_SEC = 3.0
RESOURCE_PROOF_TIMEOUT_SEC = 5.0
HELPER_TIMEOUT_SEC = 5.0
POLL_INTERVAL_SEC = 0.05
PANE_SETTLE_SEC = 0.4
# A declared stop command waits up to 30 s for its own service;
# the bound adds the shell start and the command's own preflight.
STOP_COMMAND_TIMEOUT_SEC = 45.0
# Exit codes of a declared stop command that mean an orderly result:
# 0 = stopped, 4 = nothing was running. Anything else is not orderly.
STOP_COMMAND_ORDERLY = frozenset({0, 4})
STOP_COMMAND_NOT_RUNNING = 4

_UNANSWERABLE = (psutil.Error, OverflowError, ValueError, OSError)
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PROCESS_TERMINATE = 0x0001
# Helper shares the leaf console after AttachConsole, so the break it sends
# can terminate the helper itself. That exit means the event was delivered.
_STATUS_CONTROL_C_EXIT = 0xC000013A

_WT_NAMES = frozenset({"windowsterminal.exe", "wt.exe"})
_PWSH_NAME = "pwsh.exe"
_CONSOLE_HOST_NAMES = frozenset({"conhost.exe"})
_PYTHON_NAMES = frozenset({"python.exe", "pythonw.exe"})

# Disposable helper. Runs only in a child that does not share the operator
# console. It self-ignores CTRL_BREAK, attaches to the verified leaf console,
# sends CTRL_BREAK_EVENT, and exits. CTRL_C_EVENT is deliberately absent.
_CTRL_BREAK_HELPER = r"""
import ctypes, sys, time
from ctypes import wintypes
pid = int(sys.argv[1])
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.FreeConsole.restype = wintypes.BOOL
k.AttachConsole.restype = wintypes.BOOL
k.AttachConsole.argtypes = (wintypes.DWORD,)
k.GenerateConsoleCtrlEvent.restype = wintypes.BOOL
k.GenerateConsoleCtrlEvent.argtypes = (wintypes.DWORD, wintypes.DWORD)
k.SetConsoleCtrlHandler.restype = wintypes.BOOL
CTRL_BREAK_EVENT = 1
k.SetConsoleCtrlHandler(None, True)
Handler = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
def _ignore(_event):
    return True
cb = Handler(_ignore)
k.SetConsoleCtrlHandler(cb, True)
k.FreeConsole()
if not k.AttachConsole(pid):
    sys.exit(k.GetLastError() or 1)
if not k.GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, 0):
    sys.exit(k.GetLastError() or 1)
time.sleep(0.25)
sys.exit(0)
"""


class DiscoveryVerdict(StrEnum):
    """Whether a live leaf may be mutated. ABSENT is not a mutation target."""

    EXPECTED = "EXPECTED"
    FOREIGN = "FOREIGN"
    UNVERIFIED = "UNVERIFIED"
    INDETERMINATE = "INDETERMINATE"
    ABSENT = "ABSENT"


class StopKind(StrEnum):
    """How a stop attempt ended. REFUSED/FAILED are never success."""

    GRACEFUL = "GRACEFUL"
    FORCED = "FORCED"
    ALREADY_ABSENT = "ALREADY_ABSENT"
    REFUSED = "REFUSED"
    FAILED = "FAILED"


class BreakStatus(StrEnum):
    SENT = "SENT"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class TerminateStatus(StrEnum):
    TERMINATED = "TERMINATED"
    ALREADY_ABSENT = "ALREADY_ABSENT"
    REFUSED = "REFUSED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class ProcessIncarnation:
    """One OS process instance. ``create_time`` is the reuse discriminator."""

    pid: int
    create_time: str
    executable: str
    command_line: str
    name: str = ""
    parent_pid: int = 0
    identity_complete: bool = True

    @property
    def image(self) -> str:
        return Path(self.executable or self.name).name.casefold()


@dataclass(frozen=True, slots=True)
class LeafDiscovery:
    """Result of locating the resource-owning leaf for one declared listener."""

    verdict: DiscoveryVerdict
    port: int
    owner_signature: str
    detail: str
    leaf: ProcessIncarnation | None = None
    pane: ProcessIncarnation | None = None
    launcher: ProcessIncarnation | None = None
    ancestry: tuple[ProcessIncarnation, ...] = ()
    listener_pids: tuple[int, ...] = ()

    @property
    def ownership(self) -> OwnershipState:
        if self.verdict is DiscoveryVerdict.EXPECTED:
            return OwnershipState.EXPECTED
        if self.verdict is DiscoveryVerdict.FOREIGN:
            return OwnershipState.FOREIGN
        return OwnershipState.UNVERIFIED


@dataclass(frozen=True, slots=True)
class BreakResult:
    status: BreakStatus
    detail: str
    helper_exit: int | None = None


@dataclass(frozen=True, slots=True)
class TerminateResult:
    status: TerminateStatus
    detail: str
    incarnation: ProcessIncarnation | None = None


@dataclass(frozen=True, slots=True)
class ResourceProof:
    port: int
    reusable: bool
    detail: str
    attempts: int = 1


@dataclass(frozen=True, slots=True)
class StopResult:
    """Outcome of one leaf-stop attempt. ``ok`` requires absence + reuse."""

    ok: bool
    kind: StopKind
    reason: str
    port: int
    discovery: LeafDiscovery | None = None
    leaf: ProcessIncarnation | None = None
    pane: ProcessIncarnation | None = None
    pane_retired: bool = False
    pane_residue: str | None = None
    resource: ResourceProof | None = None
    break_result: BreakResult | None = None
    force_result: TerminateResult | None = None
    facts: dict[str, str] = field(default_factory=dict)
    # Declared stop command only: its exit code (None = it did not answer)
    # and its last output line.
    command_exit: int | None = None
    command_output: str = ""


@dataclass(frozen=True, slots=True)
class StopHooks:
    """Seams. Tests fake the process reads; production leaves those empty.

    ``image_of`` and ``receipt_of`` are the ownership evidence (BL-205 E-18,
    E-19): `MainHostOperations` fills them from `bootstrap.probes`
    (`image_facts`, `membership_receipt`). Left empty, images are judged on
    their unresolved real path in no materialized release (a release owns
    nothing) and no receipt exists (a lane Observer is never owned).
    """

    list_listeners: Callable[[int], tuple[int, ...]] | None = None
    read_snapshot: Callable[[int], ProcessIncarnation | None] | None = None
    children: Callable[[int], tuple[ProcessIncarnation, ...]] | None = None
    send_break: Callable[[ProcessIncarnation], BreakResult] | None = None
    terminate: Callable[[ProcessIncarnation], TerminateResult] | None = None
    prove_reuse: Callable[[int, str], ResourceProof] | None = None
    is_live: Callable[[int], bool] | None = None
    run_command: Callable[[tuple[str, ...], float], tuple[int | None, str]] | None = None
    image_of: Callable[[str], ImageFacts] | None = None
    receipt_of: Callable[[str, Installation], ReceiptFacts | None] | None = None
    sleep: Callable[[float], None] = time.sleep


def _is_windows() -> bool:
    return sys.platform == "win32"


def _normalise(text: str) -> str:
    return text.replace("\\", "/").casefold()


def _image_name(path_or_name: str) -> str:
    return Path(path_or_name).name.casefold()


def _is_windows_terminal(incarnation: ProcessIncarnation) -> bool:
    return incarnation.image in _WT_NAMES


def _is_pwsh(incarnation: ProcessIncarnation) -> bool:
    return incarnation.image == _PWSH_NAME


def _is_console_host(incarnation: ProcessIncarnation) -> bool:
    return incarnation.image in _CONSOLE_HOST_NAMES


def same_incarnation(left: ProcessIncarnation, right: ProcessIncarnation) -> bool:
    """True only when pid, create_time and executable all match."""
    if left.pid != right.pid:
        return False
    if not left.create_time or not right.create_time:
        return False
    if left.create_time != right.create_time:
        return False
    if not left.executable or not right.executable:
        return False
    return _normalise(left.executable) == _normalise(right.executable)


def judge_incarnation(
    incarnation: ProcessIncarnation,
    signature: str,
    ancestry: Sequence[ProcessIncarnation] = (),
    *,
    installation: Installation | None = None,
    hooks: StopHooks | None = None,
) -> tuple[Membership, str]:
    """Is this port holder the installation's service? (BL-205 E-18, E-19)

    The same decision `classify_port` makes for start and status
    (`ports.judge_owner`): the holder and its direct parent only (the venv
    launcher), with the real images and the lane Observer's build receipt that
    ``hooks`` supplies. The parent counts only while the relation is proven
    (its pid is the holder's parent pid and it started no later, E-21). No
    installation proves nothing (UNKNOWN). Either package spelling of a module
    signature matches (D-24).
    """
    hooks = hooks or StopHooks()
    image_of = hooks.image_of or _text_image
    parent = ancestry[0] if ancestry and _is_parent(ancestry[0], incarnation) else None
    holder = OwnerLink(incarnation.command_line, image_of(incarnation.executable))
    parent_link = (
        OwnerLink(parent.command_line, image_of(parent.executable))
        if parent is not None else None
    )
    receipt = (
        hooks.receipt_of(incarnation.executable, installation)
        if hooks.receipt_of is not None and installation is not None else None
    )
    return judge_owner(holder, parent_link, signature, installation, receipt)


def _text_image(executable: str) -> ImageFacts:
    """The real image as reported, unresolved, in no release (no hook)."""
    absolute = bool(executable) and ntpath.isabs(executable) and bool(ntpath.splitdrive(executable)[0])
    return ImageFacts(executable=executable if absolute else "")


def _is_parent(parent: ProcessIncarnation, child: ProcessIncarnation) -> bool:
    """The parent relation, proven (E-21): pid link plus start order."""
    if parent.pid != child.parent_pid or parent.pid <= 0:
        return False
    try:
        return 0 < float(parent.create_time) <= float(child.create_time)
    except ValueError:
        return False


def signature_matches(
    incarnation: ProcessIncarnation,
    signature: str,
    ancestry: Sequence[ProcessIncarnation] = (),
    *,
    installation: Installation | None = None,
    hooks: StopHooks | None = None,
) -> bool:
    """True only when `judge_incarnation` proves ownership (OWNED)."""
    verdict, _ = judge_incarnation(
        incarnation, signature, ancestry, installation=installation, hooks=hooks
    )
    return verdict is Membership.OWNED


def mutation_allowed(discovery: LeafDiscovery) -> bool:
    """Only an EXPECTED, fully identified leaf may be signalled or forced."""
    if discovery.verdict is not DiscoveryVerdict.EXPECTED:
        return False
    leaf = discovery.leaf
    if leaf is None or not leaf.identity_complete:
        return False
    if _is_windows_terminal(leaf) or _is_pwsh(leaf) or _is_console_host(leaf):
        return False
    return True


def _read_live_snapshot(pid: int) -> ProcessIncarnation | None:
    if pid <= 0:
        return None
    try:
        proc = psutil.Process(pid)
        create_time = str(proc.create_time())
    except _UNANSWERABLE:
        return None
    complete = True
    executable = ""
    command_line = ""
    name = ""
    parent_pid = 0
    try:
        name = proc.name() or ""
    except _UNANSWERABLE:
        complete = False
    try:
        executable = proc.exe() or ""
    except psutil.AccessDenied:
        complete = False
    except _UNANSWERABLE:
        complete = False
    try:
        parts = proc.cmdline()
        command_line = subprocess.list2cmdline(parts) if parts else ""
    except psutil.AccessDenied:
        complete = False
    except _UNANSWERABLE:
        complete = False
    try:
        parent_pid = int(proc.ppid() or 0)
    except _UNANSWERABLE:
        parent_pid = 0
    if not executable and not name:
        complete = False
    return ProcessIncarnation(
        pid=pid,
        create_time=create_time,
        executable=executable,
        command_line=command_line,
        name=name,
        parent_pid=parent_pid,
        identity_complete=complete and bool(create_time) and bool(executable),
    )


def _list_listener_pids(port: int) -> tuple[int, ...]:
    try:
        connections = psutil.net_connections(kind="tcp")
    except _UNANSWERABLE:
        raise ObservationFailed(f"TCP table for port {port} could not be read") from None
    pids: list[int] = []
    seen: set[int] = set()
    for conn in connections:
        if conn.status != psutil.CONN_LISTEN or not conn.laddr:
            continue
        if int(conn.laddr.port) != int(port):
            continue
        if not conn.pid:
            continue
        pid = int(conn.pid)
        if pid in seen:
            continue
        seen.add(pid)
        pids.append(pid)
    return tuple(pids)


def _live_children(pid: int) -> tuple[ProcessIncarnation, ...]:
    try:
        proc = psutil.Process(pid)
        kids = proc.children(recursive=False)
    except _UNANSWERABLE:
        return ()
    out: list[ProcessIncarnation] = []
    for child in kids:
        snap = _read_live_snapshot(child.pid)
        if snap is not None:
            out.append(snap)
    return tuple(out)


def _walk_ancestry(
    start: ProcessIncarnation,
    read_snapshot: Callable[[int], ProcessIncarnation | None],
) -> tuple[ProcessIncarnation, ...]:
    chain: list[ProcessIncarnation] = []
    seen: set[int] = {start.pid}
    current = start.parent_pid
    while current and current not in seen:
        seen.add(current)
        snap = read_snapshot(current)
        if snap is None:
            break
        chain.append(snap)
        current = snap.parent_pid
    return tuple(chain)


def _launcher_of(
    leaf: ProcessIncarnation,
    ancestry: Sequence[ProcessIncarnation],
) -> ProcessIncarnation | None:
    """Parent Python whose argv matches the leaf but whose exe differs.

    The venv launcher and inner interpreter share argv; exe path is the split.
    """
    if not ancestry:
        return None
    parent = ancestry[0]
    if _image_name(parent.executable or parent.name) not in _PYTHON_NAMES:
        return None
    if not parent.executable or not leaf.executable:
        return None
    if _normalise(parent.executable) == _normalise(leaf.executable):
        return None
    if leaf.command_line and parent.command_line:
        if _normalise(leaf.command_line) != _normalise(parent.command_line):
            return None
    return parent


def _pane_of(ancestry: Sequence[ProcessIncarnation]) -> ProcessIncarnation | None:
    """Nearest pwsh ancestor. Windows Terminal is never returned as a pane."""
    for item in ancestry:
        if _is_windows_terminal(item):
            return None
        if _is_pwsh(item):
            return item
    return None


def _select_leaf(
    candidates: Sequence[ProcessIncarnation],
    children_of: Callable[[int], tuple[ProcessIncarnation, ...]],
) -> ProcessIncarnation:
    """Prefer the socket owner that is not a Python launcher of another owner."""
    pids = {item.pid for item in candidates}
    for item in candidates:
        kids = children_of(item.pid)
        if any(child.pid in pids and _image_name(child.executable or child.name) in _PYTHON_NAMES for child in kids):
            continue
        return item
    return candidates[0]


class ObservationFailed(RuntimeError):
    """The OS could not be observed. Maps to INDETERMINATE, never ABSENT."""


def discover_leaf(
    port: int,
    owner_signature: str,
    *,
    hooks: StopHooks | None = None,
    installation: Installation | None = None,
) -> LeafDiscovery:
    """Locate the resource-owning leaf for ``port`` + declared owner signature.

    A listener is EXPECTED only when `judge_incarnation` proves it belongs to
    ``installation``; not provable (no installation included) is UNVERIFIED.
    """
    hooks = hooks or StopHooks()
    if not _is_windows():
        return LeafDiscovery(
            DiscoveryVerdict.INDETERMINATE,
            port,
            owner_signature,
            "Windows leaf discovery is not available on this platform",
        )
    if not owner_signature or not isinstance(owner_signature, str):
        return LeafDiscovery(
            DiscoveryVerdict.INDETERMINATE,
            port,
            owner_signature,
            "owner signature is missing; identity cannot be established",
        )
    list_listeners = hooks.list_listeners or _list_listener_pids
    read_snapshot = hooks.read_snapshot or _read_live_snapshot
    children_of = hooks.children or _live_children
    try:
        listener_pids = list_listeners(port)
    except ObservationFailed as error:
        return LeafDiscovery(
            DiscoveryVerdict.INDETERMINATE,
            port,
            owner_signature,
            str(error),
            listener_pids=(),
        )
    except _UNANSWERABLE as error:
        return LeafDiscovery(
            DiscoveryVerdict.INDETERMINATE,
            port,
            owner_signature,
            f"listener observation failed: {type(error).__name__}: {error}",
        )
    if not listener_pids:
        return LeafDiscovery(
            DiscoveryVerdict.ABSENT,
            port,
            owner_signature,
            f"no TCP listener on port {port}",
        )

    snapshots: list[ProcessIncarnation] = []
    unverified = False
    for pid in listener_pids:
        snap = read_snapshot(pid)
        if snap is None:
            unverified = True
            continue
        snapshots.append(snap)
        if not snap.identity_complete:
            unverified = True

    if not snapshots:
        return LeafDiscovery(
            DiscoveryVerdict.UNVERIFIED,
            port,
            owner_signature,
            "listener pid(s) exist but process identity could not be read",
            listener_pids=listener_pids,
        )

    matched: list[tuple[ProcessIncarnation, tuple[ProcessIncarnation, ...]]] = []
    unmatched: list[tuple[ProcessIncarnation, str]] = []
    unproven: list[tuple[ProcessIncarnation, str]] = []
    for snap in snapshots:
        ancestry = _walk_ancestry(snap, read_snapshot)
        verdict, why = judge_incarnation(
            snap, owner_signature, ancestry, installation=installation, hooks=hooks
        )
        if verdict is Membership.OWNED:
            matched.append((snap, ancestry))
        elif verdict is Membership.UNKNOWN:
            unproven.append((snap, why))
        else:
            unmatched.append((snap, why))

    if unproven:
        # BL-205 E-18/E-19: membership not provable is never ours to mutate.
        first, why = unproven[0]
        return LeafDiscovery(
            DiscoveryVerdict.UNVERIFIED,
            port,
            owner_signature,
            (
                f"listener pid {first.pid} ({first.executable or first.name}: "
                f"{first.command_line!r}) is not provably this installation's: {why}"
            ),
            listener_pids=listener_pids,
        )
    if unmatched and not matched:
        first, why = unmatched[0]
        return LeafDiscovery(
            DiscoveryVerdict.FOREIGN,
            port,
            owner_signature,
            (
                f"listener pid {first.pid} ({first.executable or first.name}: "
                f"{first.command_line!r}) does not match expected identity "
                f"{owner_signature!r}: {why}"
            ),
            leaf=first,
            ancestry=_walk_ancestry(first, read_snapshot),
            listener_pids=listener_pids,
        )
    if unmatched and matched:
        return LeafDiscovery(
            DiscoveryVerdict.INDETERMINATE,
            port,
            owner_signature,
            "port has both expected and unmatched listeners; refusing mutation",
            listener_pids=listener_pids,
        )
    if unverified:
        return LeafDiscovery(
            DiscoveryVerdict.UNVERIFIED,
            port,
            owner_signature,
            "a listener matched but identity evidence is incomplete",
            listener_pids=listener_pids,
        )

    leaf = _select_leaf([item[0] for item in matched], children_of)
    ancestry = next(chain for snap, chain in matched if snap.pid == leaf.pid)
    if _is_windows_terminal(leaf):
        return LeafDiscovery(
            DiscoveryVerdict.INDETERMINATE,
            port,
            owner_signature,
            "listener is Windows Terminal; shared session process is never a target",
            leaf=leaf,
            ancestry=ancestry,
            listener_pids=listener_pids,
        )
    if not leaf.identity_complete:
        return LeafDiscovery(
            DiscoveryVerdict.UNVERIFIED,
            port,
            owner_signature,
            "leaf pid was found but exe/create_time evidence is incomplete",
            leaf=leaf,
            ancestry=ancestry,
            listener_pids=listener_pids,
        )
    pane = _pane_of(ancestry)
    launcher = _launcher_of(leaf, ancestry)
    return LeafDiscovery(
        DiscoveryVerdict.EXPECTED,
        port,
        owner_signature,
        (
            f"leaf pid {leaf.pid} exe {leaf.executable} owns port {port} "
            f"and matches {owner_signature!r}"
        ),
        leaf=leaf,
        pane=pane,
        launcher=launcher,
        ancestry=ancestry,
        listener_pids=listener_pids,
    )


def discover_service_leaf(
    fact: ServiceFact,
    context: Mapping[str, Any],
    *,
    hooks: StopHooks | None = None,
) -> LeafDiscovery:
    """Discover from canonical service facts. Port comes from the declared placeholder."""
    resolved_port = int(resolve_placeholders("{" + fact.port + "}", dict(context)))
    signature = declared_owner_signature(fact, dict(context))
    return discover_leaf(
        resolved_port, signature, hooks=hooks, installation=installation_from(context),
    )


def prove_incarnation(
    captured: ProcessIncarnation,
    *,
    owner_signature: str = "",
    ancestry: Sequence[ProcessIncarnation] = (),
    hooks: StopHooks | None = None,
    installation: Installation | None = None,
) -> ProcessIncarnation | None:
    """Re-read the live pid. None means gone, changed, or unverifiable.

    With an owner signature the whole decision is re-made on live facts right
    before the mutation (BL-205 E-18): same pid, start time and executable,
    the same direct parent incarnation (the chain ownership was proven on),
    and ownership again.
    """
    hooks = hooks or StopHooks()
    read_snapshot = hooks.read_snapshot or _read_live_snapshot
    live = read_snapshot(captured.pid)
    if live is None or not live.identity_complete:
        return None
    if not same_incarnation(captured, live):
        return None
    if not owner_signature:
        return live
    if live.parent_pid != captured.parent_pid:
        return None
    chain: tuple[ProcessIncarnation, ...] = ()
    parent = ancestry[0] if ancestry and ancestry[0].pid == captured.parent_pid else None
    if parent is not None:
        live_parent = read_snapshot(parent.pid)
        if live_parent is None or not same_incarnation(parent, live_parent):
            return None
        chain = (live_parent,)
    if not signature_matches(
        live, owner_signature, chain, installation=installation, hooks=hooks
    ):
        return None
    return live


def send_ctrl_break(
    leaf: ProcessIncarnation,
    *,
    timeout: float = HELPER_TIMEOUT_SEC,
) -> BreakResult:
    """Launch a disposable console-isolated helper. Never signals in-process."""
    if not _is_windows():
        return BreakResult(BreakStatus.FAILED, "CTRL_BREAK helper requires Windows")
    if _is_windows_terminal(leaf) or _is_pwsh(leaf):
        return BreakResult(
            BreakStatus.FAILED,
            f"refusing CTRL_BREAK to protected image {leaf.image}",
        )
    flags = _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW
    try:
        completed = subprocess.run(  # noqa: S603 - fixed helper argv, no shell
            [sys.executable, "-c", _CTRL_BREAK_HELPER, str(leaf.pid)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        return BreakResult(BreakStatus.FAILED, "CTRL_BREAK helper timed out")
    except OSError as error:
        return BreakResult(
            BreakStatus.FAILED,
            f"CTRL_BREAK helper could not start: {type(error).__name__}: {error}",
        )
    code = completed.returncode & 0xFFFFFFFF
    if completed.returncode not in (0, None) and code != _STATUS_CONTROL_C_EXIT:
        err = (completed.stderr or completed.stdout or "").strip()
        return BreakResult(
            BreakStatus.FAILED,
            f"CTRL_BREAK helper exited {completed.returncode}" + (f": {err}" if err else ""),
            helper_exit=completed.returncode,
        )
    return BreakResult(
        BreakStatus.SENT,
        f"CTRL_BREAK_EVENT sent to pid {leaf.pid}",
        completed.returncode or 0,
    )


def _kernel32():
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    return kernel32, ctypes, wintypes


def _terminate_pid(pid: int) -> tuple[bool, str]:
    kernel32, ctypes, wintypes = _kernel32()
    handle = kernel32.OpenProcess(_PROCESS_TERMINATE, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        return False, f"OpenProcess(PROCESS_TERMINATE) pid {pid} failed winerror={error}"
    try:
        if not kernel32.TerminateProcess(handle, 1):
            error = ctypes.get_last_error()
            return False, f"TerminateProcess pid {pid} failed winerror={error}"
        return True, f"TerminateProcess issued for pid {pid}"
    finally:
        kernel32.CloseHandle(handle)


def terminate_if_same(
    captured: ProcessIncarnation,
    *,
    owner_signature: str = "",
    ancestry: Sequence[ProcessIncarnation] = (),
    hooks: StopHooks | None = None,
    installation: Installation | None = None,
) -> TerminateResult:
    """Force-kill only after re-proving the same incarnation. Never a new PID."""
    if _is_windows_terminal(captured):
        return TerminateResult(
            TerminateStatus.REFUSED,
            "Windows Terminal is never a lifecycle target",
            captured,
        )
    hooks = hooks or StopHooks()
    is_live = hooks.is_live or process_is_live
    if not is_live(captured.pid):
        return TerminateResult(
            TerminateStatus.ALREADY_ABSENT,
            f"pid {captured.pid} is already gone",
            captured,
        )
    live = prove_incarnation(
        captured,
        owner_signature=owner_signature,
        ancestry=ancestry,
        hooks=hooks,
        installation=installation,
    )
    if live is None:
        return TerminateResult(
            TerminateStatus.REFUSED,
            (
                f"pid {captured.pid} is no longer the captured incarnation "
                "(reuse, identity change, or unverifiable); refusing TerminateProcess"
            ),
            captured,
        )
    if hooks.terminate is not None:
        return hooks.terminate(live)
    if not _is_windows():
        return TerminateResult(TerminateStatus.FAILED, "TerminateProcess requires Windows", live)
    ok, detail = _terminate_pid(live.pid)
    if not ok:
        return TerminateResult(TerminateStatus.FAILED, detail, live)
    return TerminateResult(TerminateStatus.TERMINATED, detail, live)


def prove_resource_reusable(
    port: int,
    host: str = "127.0.0.1",
    *,
    attempts: int = 5,
    timeout: float = 0.2,
) -> ResourceProof:
    """Exclusive bind proof. TIME_WAIT or process exit alone is not success."""
    detail = ""
    for attempt in range(1, max(1, attempts) + 1):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.settimeout(timeout)
            probe.bind((host, port))
            probe.listen(1)
            return ResourceProof(
                port=port,
                reusable=True,
                attempts=attempt,
                detail="exclusive bind succeeded and was released immediately",
            )
        except OSError as error:
            detail = f"{type(error).__name__}: {error}"
        finally:
            probe.close()
    return ResourceProof(
        port=port,
        reusable=False,
        attempts=max(1, attempts),
        detail=detail or "exclusive bind did not succeed",
    )


def _wait_until(
    predicate: Callable[[], bool],
    timeout: float,
    sleep: Callable[[float], None],
) -> bool:
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return predicate()
        sleep(POLL_INTERVAL_SEC)


def _leaf_absent(
    captured: ProcessIncarnation,
    hooks: StopHooks,
) -> bool:
    is_live = hooks.is_live or process_is_live
    if not is_live(captured.pid):
        return True
    live = prove_incarnation(captured, hooks=hooks)
    return live is None


def _service_children(
    pane: ProcessIncarnation,
    hooks: StopHooks,
) -> tuple[ProcessIncarnation, ...]:
    children_of = hooks.children or _live_children
    return tuple(child for child in children_of(pane.pid) if not _is_console_host(child))


def retire_pane(
    pane: ProcessIncarnation,
    *,
    hooks: StopHooks | None = None,
) -> tuple[bool, str]:
    """Terminate the captured pwsh only when it is still itself and childless.

    Failure is diagnostic residue. It does not falsify a proven leaf stop.
    """
    hooks = hooks or StopHooks()
    if _is_windows_terminal(pane):
        return False, "refusing to target Windows Terminal"
    if not _is_pwsh(pane):
        return False, f"captured pane image {pane.image!r} is not pwsh.exe"
    live = prove_incarnation(pane, hooks=hooks)
    if live is None:
        return True, f"pwsh pid {pane.pid} already gone"
    remaining = _service_children(live, hooks)
    if remaining:
        images = ", ".join(f"{item.pid}:{item.image}" for item in remaining)
        return False, f"pwsh pid {pane.pid} still has children [{images}]"
    result = terminate_if_same(live, hooks=hooks)
    if result.status is TerminateStatus.ALREADY_ABSENT:
        return True, result.detail
    if result.status is not TerminateStatus.TERMINATED:
        return False, result.detail
    gone = _wait_until(lambda: prove_incarnation(live, hooks=hooks) is None, FORCE_TIMEOUT_SEC, hooks.sleep)
    if gone:
        return True, result.detail
    return False, f"{result.detail}; pwsh pid {pane.pid} still present after TerminateProcess"


def stop_leaf(
    port: int,
    owner_signature: str,
    *,
    host: str = "127.0.0.1",
    graceful_timeout: float = GRACEFUL_TIMEOUT_SEC,
    force_timeout: float = FORCE_TIMEOUT_SEC,
    resource_timeout: float = RESOURCE_PROOF_TIMEOUT_SEC,
    hooks: StopHooks | None = None,
    installation: Installation | None = None,
) -> StopResult:
    """Graceful CTRL_BREAK, bounded same-incarnation force, reuse, pane retire."""
    hooks = hooks or StopHooks()
    sleep = hooks.sleep
    prove_reuse = hooks.prove_reuse or (
        lambda p, h: prove_resource_reusable(p, h, attempts=3, timeout=0.15)
    )

    discovery = discover_leaf(port, owner_signature, hooks=hooks, installation=installation)
    if discovery.verdict is DiscoveryVerdict.ABSENT:
        resource = _wait_resource(port, host, resource_timeout, prove_reuse, sleep)
        ok = resource.reusable
        return StopResult(
            ok=ok,
            kind=StopKind.ALREADY_ABSENT if ok else StopKind.FAILED,
            reason=(
                "leaf already absent and declared resource is reusable"
                if ok
                else (
                    "leaf already absent but declared resource is not reusable: "
                    + resource.detail
                )
            ),
            port=port,
            discovery=discovery,
            resource=resource,
        )
    if not mutation_allowed(discovery) or discovery.leaf is None:
        return StopResult(
            ok=False,
            kind=StopKind.REFUSED,
            reason=discovery.detail,
            port=port,
            discovery=discovery,
            leaf=discovery.leaf,
            pane=discovery.pane,
        )

    captured = discovery.leaf
    live = prove_incarnation(
        captured,
        owner_signature=owner_signature,
        ancestry=discovery.ancestry,
        hooks=hooks,
        installation=installation,
    )
    if live is None:
        return StopResult(
            ok=False,
            kind=StopKind.REFUSED,
            reason=(
                f"leaf pid {captured.pid} could not be re-proven immediately "
                "before mutation"
            ),
            port=port,
            discovery=discovery,
            leaf=captured,
            pane=discovery.pane,
        )

    send_break = hooks.send_break or send_ctrl_break
    break_result = send_break(live)
    gone = _wait_until(lambda: _leaf_absent(live, hooks), graceful_timeout, sleep)
    force_result: TerminateResult | None = None
    kind = StopKind.GRACEFUL
    if not gone:
        force_result = terminate_if_same(
            live,
            owner_signature=owner_signature,
            ancestry=discovery.ancestry,
            hooks=hooks,
            installation=installation,
        )
        if force_result.status is TerminateStatus.REFUSED:
            return StopResult(
                ok=False,
                kind=StopKind.REFUSED,
                reason=force_result.detail,
                port=port,
                discovery=discovery,
                leaf=live,
                pane=discovery.pane,
                break_result=break_result,
                force_result=force_result,
            )
        if force_result.status is TerminateStatus.FAILED:
            return StopResult(
                ok=False,
                kind=StopKind.FAILED,
                reason=force_result.detail,
                port=port,
                discovery=discovery,
                leaf=live,
                pane=discovery.pane,
                break_result=break_result,
                force_result=force_result,
            )
        gone = _wait_until(lambda: _leaf_absent(live, hooks), force_timeout, sleep)
        kind = StopKind.FORCED
        if not gone:
            return StopResult(
                ok=False,
                kind=StopKind.FAILED,
                reason=(
                    f"leaf pid {live.pid} still present after TerminateProcess"
                ),
                port=port,
                discovery=discovery,
                leaf=live,
                pane=discovery.pane,
                break_result=break_result,
                force_result=force_result,
            )

    resource = _wait_resource(port, host, resource_timeout, prove_reuse, sleep)
    if not resource.reusable:
        return StopResult(
            ok=False,
            kind=StopKind.FAILED,
            reason=(
                "leaf is absent but declared TCP resource is not reusable: "
                + resource.detail
            ),
            port=port,
            discovery=discovery,
            leaf=live,
            pane=discovery.pane,
            resource=resource,
            break_result=break_result,
            force_result=force_result,
        )

    pane_retired = False
    pane_residue = None
    if discovery.pane is not None:
        sleep(PANE_SETTLE_SEC)
        pane_retired, pane_detail = retire_pane(discovery.pane, hooks=hooks)
        if not pane_retired:
            pane_residue = pane_detail

    reason = (
        f"leaf pid {live.pid} stopped ({kind.value.lower()}); "
        f"port {port} exclusive-bind reusable"
    )
    if pane_residue:
        reason += f"; pane residue: {pane_residue}"
    elif pane_retired:
        reason += "; matching childless pwsh retired"
    return StopResult(
        ok=True,
        kind=kind,
        reason=reason,
        port=port,
        discovery=discovery,
        leaf=live,
        pane=discovery.pane,
        pane_retired=pane_retired,
        pane_residue=pane_residue,
        resource=resource,
        break_result=break_result,
        force_result=force_result,
        facts={
            "leaf_pid": str(live.pid),
            "leaf_exe": live.executable,
            "port": str(port),
            "stop_kind": kind.value,
        },
    )


def _code_root() -> Path:
    """The directory holding the `os_organism` package; cwd of a stop command."""
    return Path(__file__).resolve().parents[3]


def run_stop_command(
    argv: tuple[str, ...],
    timeout: float = STOP_COMMAND_TIMEOUT_SEC,
) -> tuple[int | None, str]:
    """Run a declared stop command: ``pwsh -File <argv...>``, captured, windowless.

    The argv starts with a PowerShell script. Answers (exit code, last non-empty
    output line); a shell that cannot be found or run, or a timeout, answers
    ``None`` with its reason, never an exception into STOP.
    """
    try:
        # The start check's lookup: an App Execution Alias becomes its real exe.
        shell = resolve_shell()
    except FileNotFoundError:
        return None, "PowerShell 7 (pwsh) not found; the stop command cannot run"
    command = [
        shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", *argv,
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - declared argv, no shell
            command,
            cwd=_code_root(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=_CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return None, f"no answer within {timeout:g}s"
    except (OSError, subprocess.SubprocessError) as error:
        return None, f"could not run: {type(error).__name__}: {error}"
    lines = [
        line.strip()
        for line in ((completed.stdout or "") + (completed.stderr or "")).splitlines()
        if line.strip()
    ]
    last = lines[-1] if lines else "no output"
    return completed.returncode, last


def _command_text(code: int | None, line: str) -> str:
    head = "stop command gave no exit code" if code is None else f"stop command exited {code}"
    return f"{head}: {line}" if line else head


def stop_with_command(
    port: int,
    owner_signature: str,
    command: tuple[str, ...],
    *,
    host: str = "127.0.0.1",
    command_timeout: float = STOP_COMMAND_TIMEOUT_SEC,
    settle_timeout: float = FORCE_TIMEOUT_SEC,
    force_timeout: float = FORCE_TIMEOUT_SEC,
    resource_timeout: float = RESOURCE_PROOF_TIMEOUT_SEC,
    hooks: StopHooks | None = None,
    installation: Installation | None = None,
) -> StopResult:
    """STOP through the service's own declared stop command.

    The command is the graceful step. ``ok`` needs an orderly exit (0 or 4),
    no listener and a reusable port. With no listener the command runs once
    and nothing is ever forced. With a verified leaf the bounded force stays
    the fallback: only after the identity recheck, and only while that leaf
    is still the port's listener. Foreign or unverifiable evidence is refused
    before the command runs.
    """
    hooks = hooks or StopHooks()
    sleep = hooks.sleep
    run_command = hooks.run_command or run_stop_command
    list_listeners = hooks.list_listeners or _list_listener_pids
    prove_reuse = hooks.prove_reuse or (
        lambda p, h: prove_resource_reusable(p, h, attempts=3, timeout=0.15)
    )

    discovery = discover_leaf(port, owner_signature, hooks=hooks, installation=installation)
    if discovery.verdict is DiscoveryVerdict.ABSENT:
        code, line = run_command(command, command_timeout)
        said = _command_text(code, line)
        resource = _wait_resource(port, host, resource_timeout, prove_reuse, sleep)
        ok = code in STOP_COMMAND_ORDERLY and resource.reusable
        if ok:
            kind = (
                StopKind.ALREADY_ABSENT
                if code == STOP_COMMAND_NOT_RUNNING
                else StopKind.GRACEFUL
            )
            reason = f"no listener on port {port}; {said}; port {port} exclusive-bind reusable"
        else:
            kind = StopKind.FAILED
            reason = f"no listener on port {port}; {said}"
            if not resource.reusable:
                reason += f"; port {port} is not reusable: {resource.detail}"
        return StopResult(
            ok=ok,
            kind=kind,
            reason=reason,
            port=port,
            discovery=discovery,
            resource=resource,
            command_exit=code,
            command_output=line,
        )
    if not mutation_allowed(discovery) or discovery.leaf is None:
        return StopResult(
            ok=False,
            kind=StopKind.REFUSED,
            reason=discovery.detail,
            port=port,
            discovery=discovery,
            leaf=discovery.leaf,
            pane=discovery.pane,
        )

    captured = discovery.leaf
    live = prove_incarnation(
        captured,
        owner_signature=owner_signature,
        ancestry=discovery.ancestry,
        hooks=hooks,
        installation=installation,
    )
    if live is None:
        return StopResult(
            ok=False,
            kind=StopKind.REFUSED,
            reason=(
                f"leaf pid {captured.pid} could not be re-proven immediately "
                "before the stop command"
            ),
            port=port,
            discovery=discovery,
            leaf=captured,
            pane=discovery.pane,
        )

    code, line = run_command(command, command_timeout)
    said = _command_text(code, line)
    orderly = code in STOP_COMMAND_ORDERLY

    def failed(
        kind: StopKind,
        reason: str,
        force: TerminateResult | None = None,
    ) -> StopResult:
        return StopResult(
            ok=False,
            kind=kind,
            reason=reason,
            port=port,
            discovery=discovery,
            leaf=live,
            pane=discovery.pane,
            force_result=force,
            command_exit=code,
            command_output=line,
        )

    gone = _wait_until(lambda: _leaf_absent(live, hooks), settle_timeout, sleep)
    force_result: TerminateResult | None = None
    kind = StopKind.GRACEFUL
    if not gone:
        try:
            still_listening = live.pid in list_listeners(port)
        except (ObservationFailed, *_UNANSWERABLE):
            still_listening = False
        if not still_listening:
            return failed(
                StopKind.FAILED,
                f"{said}; leaf pid {live.pid} is still present but is no longer "
                f"proven the listener on port {port}; not forced",
            )
        force_result = terminate_if_same(
            live,
            owner_signature=owner_signature,
            ancestry=discovery.ancestry,
            hooks=hooks,
            installation=installation,
        )
        if force_result.status is TerminateStatus.REFUSED:
            return failed(StopKind.REFUSED, f"{said}; {force_result.detail}", force_result)
        if force_result.status is TerminateStatus.FAILED:
            return failed(StopKind.FAILED, f"{said}; {force_result.detail}", force_result)
        gone = _wait_until(lambda: _leaf_absent(live, hooks), force_timeout, sleep)
        kind = StopKind.FORCED
        if not gone:
            return failed(
                StopKind.FAILED,
                f"{said}; leaf pid {live.pid} still present after TerminateProcess",
                force_result,
            )

    resource = _wait_resource(port, host, resource_timeout, prove_reuse, sleep)
    if not resource.reusable:
        return failed(
            StopKind.FAILED,
            f"{said}; leaf is absent but declared TCP resource is not reusable: "
            + resource.detail,
            force_result,
        )

    pane_retired = False
    pane_residue = None
    if discovery.pane is not None:
        sleep(PANE_SETTLE_SEC)
        pane_retired, pane_detail = retire_pane(discovery.pane, hooks=hooks)
        if not pane_retired:
            pane_residue = pane_detail

    reason = (
        f"{said}; leaf pid {live.pid} stopped ({kind.value.lower()}); "
        f"port {port} exclusive-bind reusable"
    )
    if pane_residue:
        reason += f"; pane residue: {pane_residue}"
    elif pane_retired:
        reason += "; matching childless pwsh retired"
    # M3: absence counts as STOPPED only after an orderly exit. A leaf that
    # had to be forced after a non-orderly exit is gone, but not stopped.
    return StopResult(
        ok=orderly,
        kind=kind if orderly else StopKind.FAILED,
        reason=reason,
        port=port,
        discovery=discovery,
        leaf=live,
        pane=discovery.pane,
        pane_retired=pane_retired,
        pane_residue=pane_residue,
        resource=resource,
        force_result=force_result,
        facts={
            "leaf_pid": str(live.pid),
            "leaf_exe": live.executable,
            "port": str(port),
            "stop_kind": kind.value,
            "command_exit": "" if code is None else str(code),
        },
        command_exit=code,
        command_output=line,
    )


def _wait_resource(
    port: int,
    host: str,
    timeout: float,
    prove_reuse: Callable[[int, str], ResourceProof],
    sleep: Callable[[float], None],
) -> ResourceProof:
    last = prove_reuse(port, host)
    if last.reusable:
        return last
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        sleep(POLL_INTERVAL_SEC)
        last = prove_reuse(port, host)
        if last.reusable:
            return last
    return last
