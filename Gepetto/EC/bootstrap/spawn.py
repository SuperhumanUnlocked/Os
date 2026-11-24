"""Pane spawn (P2 preserved, AC5 satisfied).

The pane is the operator's diagnosis surface. MainHost lifecycle stop is
`gepetto stop`, not window-close. Services still start in visible Windows
Terminal panes. What changes against the legacy launcher is everything around that:

  * **No shell in the middle.** The legacy path built one `cmd /c wt.exe ... ;
    split-pane ...` *string*, which is where the quoting fragility of the
    genesis defect lived. Here `wt.exe` is invoked with an argv list and no
    shell, so no quoting layer can reinterpret a path.
  * **An explicit engine.** The pane shell is a resolved absolute PowerShell 7,
    never the literal `"powershell.exe"` that silently meant 5.1 regardless of
    who launched the tool.
  * **Output survives the pane.** Each pane script tees into a per-service
    transition log, so a failure is explainable after the window is gone --
    the AC5 file-capture minimum. The pane still shows everything live, so the
    tee is an addition to P2, never a replacement for it.
  * **The bootstrap never blocks.** Panes hold themselves open after the
    service exits (that is the P2 lifetime model); the bootstrap process itself
    contains no interactive read anywhere.

Exit codes: `wt.exe` is a launcher and returns as soon as the panes exist, so
the WT seam cannot observe a service's exit code and reports `None`. That is
stated rather than papered over -- AC5 asks for an exit code *when the process
has terminated and the code is observable*, and here it is not. The direct seam
(`DirectSpawner`) does observe one and exists for exactly that contrast.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# For helper processes that produce data, never a surface: netstat, the CIM
# query, the persistence dry-run. A console child inherits its parent's console
# when there is one and ALLOCATES ITS OWN WINDOW when there is not -- and a
# double-clicked shortcut has no console, so the observe phase flashed windows
# at the operator on exactly the path the whole D1 wrapper exists to serve.
# `capture_output` does not prevent it: the pipes are where the bytes go, the
# window is where the console is.
#
# This is for helpers ONLY. The pane spawn must NOT carry it -- the window is
# the product there (P2), not a side effect. Zero off Windows, where the flag
# does not exist and nothing allocates a console.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Window identity (F162-29): `gepetto-` + 12 hex of sha256(normalised instance
# root). 48 bits keep two instance roots on one host apart; the prefix makes a
# Gepetto window recognisable among the operator's own.
WINDOW_PREFIX = "gepetto-"
WINDOW_DIGEST_CHARS = 12
# `wt -w` targets that are positions, not names: an integer window id (0 = the
# most recently used window), `new` and `last`. Any of them lets a second
# instance land beside the first, so none is accepted.
_WT_POSITIONAL_TARGETS = frozenset({"new", "last"})

# Written into every pane script. The pane holds itself open after the service
# exits so a crash stays readable on screen -- the legacy `Read-Host` behaviour,
# kept deliberately. It lives HERE, in the child, and never in the bootstrap
# process, which must stay non-interactive.
# The pane's own line in its transition log, written before the service starts
# (BL-192 AP-8). It proves the pane ran its script, so a missing pane and a
# silent service can be told apart. It is never the service's output.
PANE_MARKER = "[pane]"

_PANE_TAIL = """
Write-Host ''
Write-Host '[!] Service process exited. This pane stays open for diagnosis.' -ForegroundColor Yellow
while ($true) { Start-Sleep -Seconds 3600 }
"""


@dataclass(frozen=True, slots=True)
class ServiceLaunch:
    """Everything needed to start one service, already resolved."""

    identity: str
    display_name: str
    argv: tuple[str, ...]
    cwd: str
    env: dict[str, str] = field(default_factory=dict)
    log_path: str = ""
    port: int | None = None
    # The tab this pane opens in, and that tab's place in the window (lower
    # first). Empty means the one unnamed tab, as before groups existed.
    pane_group: str = ""
    pane_rank: int = 0

    def __post_init__(self) -> None:
        if not self.argv:
            raise ValueError("service launch requires a non-empty argv")


@dataclass(frozen=True, slots=True)
class SpawnResult:
    """What a spawn attempt can honestly report.

    `exit_code` is the *service's* code and is `None` whenever the seam cannot
    observe one -- which is always true of the pane seam by construction.
    """

    identity: str
    started: bool
    detail: str
    exit_code: int | None = None
    pid: int | None = None


class Spawner(Protocol):
    """The injection seam. One method, so a test double is three lines."""

    def spawn(self, launches: Sequence[ServiceLaunch]) -> tuple[SpawnResult, ...]:
        ...


def quote_ps(value: str) -> str:
    """Single-quote a value for PowerShell, doubling embedded quotes."""
    return "'" + value.replace("'", "''") + "'"


def instance_window_name(instance_root: Path | str) -> str:
    """The Windows Terminal window name owned by one instance (F162-29).

    `wt -w <name>` reuses the window of that name and creates it otherwise, so
    the name IS the isolation: one per instance root (the instance's logs
    root), never per release -- a switch-back keeps its window, and production
    and a rehearsal, whose logs roots differ, can never share one. Normalised
    the way Windows compares paths (absolute, case-folded, `\\` separators) so
    two spellings of one root name one window.
    """
    normalized = os.path.normcase(os.path.abspath(os.fspath(instance_root)))
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"{WINDOW_PREFIX}{digest[:WINDOW_DIGEST_CHARS]}"


def pane_title(launch: ServiceLaunch, label: str = "") -> str:
    """`<LABEL> [<group>] <Service> :<port>` -- whose pane, in which tab, at a glance.

    Two instances with identical service titles are what made the F162-29 tab
    unattributable. A tab shows its active pane's title, so the group in every
    pane title is what names the tab. Parts that are unknown are left out,
    never invented.
    """
    group = f"[{launch.pane_group}]" if launch.pane_group else ""
    title = " ".join(
        part for part in (label, group, launch.display_name or launch.identity) if part
    )
    if launch.port is not None:
        title += f" :{launch.port}"
    return title


def pane_script(launch: ServiceLaunch, *, label: str = "") -> str:
    """The PowerShell a single pane runs.

    Tees rather than redirects: `Tee-Object` keeps the pane's live display (P2)
    while writing the same bytes to the transition log (AC5). A plain
    redirection would satisfy AC5 and silently destroy P2.
    """
    exe, *args = launch.argv
    title = pane_title(launch, label)
    lines = [
        f"$Host.UI.RawUI.WindowTitle = {quote_ps(title)}",
        "$ErrorActionPreference = 'Continue'",
    ]
    for key, value in sorted(launch.env.items()):
        lines.append(f"$env:{key} = {quote_ps(value)}")
    lines.append(f"Set-Location -LiteralPath {quote_ps(launch.cwd)}")
    lines.append(f"Write-Host {quote_ps('=' * 60)} -ForegroundColor Cyan")
    lines.append(f"Write-Host {quote_ps(title)} -ForegroundColor Cyan")
    lines.append(f"Write-Host {quote_ps(' '.join(launch.argv))} -ForegroundColor DarkGray")
    lines.append(f"Write-Host {quote_ps('=' * 60)} -ForegroundColor Cyan")

    if launch.log_path:
        # The marker goes in before the service runs, through a stream that
        # shares the file: the campaign appends its own notes concurrently.
        # A failure to write it is shown and never stops the service.
        marker = f"{PANE_MARKER} running {launch.identity} in pwsh "
        lines.append(
            "try { "
            f"$paneLog = [IO.File]::Open({quote_ps(launch.log_path)}, 'Append', 'Write', 'ReadWrite'); "
            f"try {{ $paneBytes = [Text.UTF8Encoding]::new($false).GetBytes({quote_ps(marker)} + $PID + [Environment]::NewLine); "
            "$paneLog.Write($paneBytes, 0, $paneBytes.Length) } finally { $paneLog.Dispose() } "
            "} catch { "
            f"Write-Host ({quote_ps(PANE_MARKER + ' marker not written: ')} + $_.Exception.Message) -ForegroundColor Yellow "
            "}"
        )

    invocation = f"& {quote_ps(exe)}"
    if args:
        invocation += " " + " ".join(quote_ps(arg) for arg in args)
    if launch.log_path:
        # *>&1 merges every stream so a traceback on stderr reaches the file
        # too; the legacy path let exactly that class of message die with the
        # window and surface later as a misleading health timeout.
        invocation += f" *>&1 | Tee-Object -FilePath {quote_ps(launch.log_path)} -Append"
    lines.append(invocation)
    lines.append(f"Write-Host {quote_ps('[exit] ')}$LASTEXITCODE -ForegroundColor Yellow")
    return "\n".join(lines) + _PANE_TAIL


def write_pane_scripts(
    launches: Sequence[ServiceLaunch], directory: Path | str, *, label: str = ""
) -> tuple[Path, ...]:
    """Materialise one pane script per service under ``directory``."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for launch in launches:
        path = target / f"pane-{launch.identity}.ps1"
        path.write_text(pane_script(launch, label=label), encoding="utf-8")
        written.append(path)
    return tuple(written)


def pane_tabs(
    launches: Sequence[ServiceLaunch],
) -> tuple[tuple[int, ...], ...]:
    """Launch indices per tab: grouped by `pane_group`, tabs by `pane_rank`.

    Inside a tab the launches keep their given order. A group without a
    launch gets no tab.
    """
    groups: dict[str, list[int]] = {}
    rank: dict[str, int] = {}
    for index, launch in enumerate(launches):
        groups.setdefault(launch.pane_group, []).append(index)
        rank.setdefault(launch.pane_group, launch.pane_rank)
    order = sorted(groups, key=lambda name: (rank[name], groups[name][0]))
    return tuple(tuple(groups[name]) for name in order)


def split_fraction(index: int, count: int) -> str:
    """`-s` for split ``index`` (1-based) of ``count`` equal panes.

    The new pane takes ``(count - index) / (count - index + 1)`` of the pane it
    splits, so every pane ends at ``1/count``. Halving instead starves the
    newest pane, and Windows Terminal drops a split it cannot fit while still
    exiting 0 (WO-8-F: the sixth of six halving splits in a 120-column window).
    """
    if not 1 <= index < count:
        raise ValueError(f"split {index} of {count} panes does not exist")
    return f"{(count - index) / (count - index + 1):.4f}"


def windows_terminal_argv(
    scripts: Sequence[Path],
    launches: Sequence[ServiceLaunch],
    *,
    shell: str,
    window: str,
    terminal: str = "wt.exe",
    label: str = "",
) -> tuple[str, ...]:
    """One `wt.exe` argv list: a tab per pane group, equal-width splits inside.

    An argv LIST, not a command string, and no `cmd /c` anywhere: Windows
    Terminal receives the `;` separators as their own arguments and every path
    travels as one argument regardless of what it contains.

    `window` is required and must be a name (`instance_window_name`): WT's
    positional targets -- the most recently used window, a new one, the last
    one -- are exactly how two instances ended up in one window (F162-29).

    With more than one tab the call ends with `focus-tab --previous` per extra
    tab, so the window shows the first group's tab. A tab index would not do:
    the instance window may already hold the operator's own tabs. Measured
    (WO-8-G) for two tabs, in a new window and in one with an existing tab.
    """
    if len(scripts) != len(launches):
        raise ValueError("each launch needs exactly one pane script")
    if not scripts:
        raise ValueError("pane spawn requires at least one service")
    if not window or window.strip().lower() in _WT_POSITIONAL_TARGETS or window.lstrip("-").isdigit():
        raise ValueError(f"pane spawn requires a named window, not {window!r}")

    argv: list[str] = [terminal, "-w", window]
    tabs = pane_tabs(launches)
    for tab_number, members in enumerate(tabs):
        for position, index in enumerate(members):
            launch = launches[index]
            title = pane_title(launch, label)
            if position == 0:
                if tab_number:
                    argv.append(";")
                argv += ["new-tab", "--title", title]
            else:
                argv += [
                    ";", "split-pane", "-V",
                    "-s", split_fraction(position, len(members)),
                    "--title", title,
                ]
            argv += [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scripts[index])]
    for _ in range(len(tabs) - 1):
        argv += [";", "focus-tab", "--previous"]
    return tuple(argv)


# `wt.exe` on PATH is not Windows Terminal. It is a zero-byte App Execution
# Alias -- a reparse point that Windows resolves by *activating the packaged
# app*, the `Microsoft.WindowsTerminal_8wekyb3d8bbwe!App` route. That activation
# is context-sensitive: it works from an ordinary console and, from an
# Explorer-launched parent, can demand elevation instead. The legacy launcher
# never met this because its `cmd /c` hop resolved the alias on the way past;
# removing that hop to kill the quoting defect exposed it.
#
# So resolve the alias ourselves and launch the real executable. The reparse
# buffer names it outright, which matters because `C:\Program Files\WindowsApps`
# is not listable by a normal user -- globbing for the package cannot work, and
# asking `Get-AppxPackage` would cost a PowerShell subprocess per campaign.
_APPEXECLINK_TAG = 0x8000001B
_FSCTL_GET_REPARSE_POINT = 0x000900A8
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_OPEN_EXISTING = 3
# INVALID_HANDLE_VALUE, pointer-sized: with a HANDLE restype the returned
# value is unsigned, so a bare -1 would never compare equal.
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_REPARSE_BUFFER_BYTES = 16 * 1024
# APPEXECLINK payload: a DWORD version, then NUL-separated UTF-16 strings --
# package family name, package-relative app id, target path, alias name.
_APPEXECLINK_TARGET_INDEX = 2


def appexeclink_target(path: Path | str) -> str | None:
    """The real executable behind an App Execution Alias, or None.

    None for every "not applicable" case -- not Windows, not a reparse point,
    not an APPEXECLINK, unreadable, malformed, or naming a target that is not
    there. Callers fall back to the alias, so a failure here costs nothing that
    was not already the status quo.
    """
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # restype MUST be set. ctypes defaults a foreign function's return to
        # `c_int`, which silently truncates a 64-bit HANDLE to 32 bits; the
        # comparison against INVALID_HANDLE_VALUE still works by sign extension,
        # so the bug hides until the truncated value is handed back to
        # DeviceIoControl or CloseHandle and addresses the wrong object.
        kernel32.CreateFileW.restype = wintypes.HANDLE
        handle = kernel32.CreateFileW(
            str(path), 0, 0, None, _OPEN_EXISTING,
            _FILE_FLAG_OPEN_REPARSE_POINT | _FILE_FLAG_BACKUP_SEMANTICS, None,
        )
        if not handle or handle == _INVALID_HANDLE:
            return None
        try:
            buffer = ctypes.create_string_buffer(_REPARSE_BUFFER_BYTES)
            returned = wintypes.DWORD()
            ok = kernel32.DeviceIoControl(
                handle, _FSCTL_GET_REPARSE_POINT, None, 0,
                buffer, _REPARSE_BUFFER_BYTES, ctypes.byref(returned), None,
            )
        finally:
            kernel32.CloseHandle(handle)
        if not ok:
            return None

        data = buffer.raw[: returned.value]
        if len(data) < 8 or int.from_bytes(data[0:4], "little") != _APPEXECLINK_TAG:
            return None
        payload = data[8 : 8 + int.from_bytes(data[4:6], "little")]
        fields = [
            item
            for item in payload[4:].decode("utf-16-le", errors="replace").split("\x00")
            if item
        ]
        if len(fields) <= _APPEXECLINK_TARGET_INDEX:
            return None
        target = fields[_APPEXECLINK_TARGET_INDEX]
        return target if target and Path(target).is_file() else None
    except Exception:  # noqa: BLE001 - resolution is best-effort by contract
        return None


def resolve_terminal(explicit: str | None = None) -> str:
    """Absolute Windows Terminal path, preferring the packaged executable.

    Falls back to the alias when it cannot do better, so a machine whose layout
    this does not understand behaves as it did before rather than failing to
    start. `resolve_shell` deliberately does the opposite and raises: a missing
    terminal is a degraded start, a wrong PowerShell edition is the genesis
    defect, so only one of the two may guess.

    This changes *which file* is executed and nothing else: the caller still
    passes an argv list to `CreateProcess` with no shell, so the quoting class
    the argv list exists to prevent cannot come back through here.
    """
    if explicit:
        return explicit
    alias = shutil.which("wt.exe")
    if not alias:
        return "wt.exe"
    return appexeclink_target(alias) or alias


def resolve_shell(explicit: str | None = None) -> str:
    """Absolute PowerShell 7 path for the panes.

    Resolved once, absolutely, and never `"powershell.exe"`: the literal name is
    what made the legacy launcher run every service under 5.1 no matter which
    edition invoked it (the genesis defect). PowerShell 7 is the canonical
    automation shell for this repository.
    """
    if explicit:
        return explicit
    found = shutil.which("pwsh") or shutil.which("pwsh.exe")
    if not found:
        raise FileNotFoundError(
            "PowerShell 7 (pwsh) not found; the pane model requires it and there "
            "is deliberately no fallback to Windows PowerShell"
        )
    # `pwsh` on PATH is usually the App Execution Alias, and which PATH we see
    # depends on who launched us: a console parent finds the real executable,
    # an Explorer-launched parent finds the alias. Handing the alias to a pane
    # makes the pane activate a packaged app, which is refused in that context --
    # measured, from a real Explorer parent: identical wt.exe dispatch, rc=0
    # either way, pane runs with the resolved path and never runs with the alias.
    # That was the double-click failure; the terminal dispatch was never at fault.
    return appexeclink_target(found) or found


class WindowsTerminalSpawner:
    """Productive seam: all services into panes of the instance's own WT window.

    `instance_root` names the window (`instance_window_name`); it defaults to
    `script_dir`, which already lives under the instance's logs root. The
    label is a string or a zero-argument callable, resolved only when there is
    something to spawn, so a campaign that starts nothing pays nothing for it.
    """

    def __init__(
        self,
        script_dir: Path | str,
        *,
        instance_root: Path | str | None = None,
        instance_label: str | Callable[[], str] = "",
        shell: str | None = None,
        terminal: str | None = None,
        runner=subprocess.run,
    ) -> None:
        self.script_dir = Path(script_dir)
        self.window_name = instance_window_name(
            self.script_dir if instance_root is None else instance_root
        )
        self._label = instance_label
        self._shell = shell
        self._terminal = terminal
        self._runner = runner

    def spawn(self, launches: Sequence[ServiceLaunch]) -> tuple[SpawnResult, ...]:
        if not launches:
            return ()
        try:
            shell = resolve_shell(self._shell)
        except FileNotFoundError as exc:
            return tuple(
                SpawnResult(launch.identity, False, str(exc)) for launch in launches
            )

        label = self._label() if callable(self._label) else self._label
        scripts = write_pane_scripts(launches, self.script_dir, label=label)
        argv = windows_terminal_argv(
            scripts,
            launches,
            shell=shell,
            window=self.window_name,
            terminal=resolve_terminal(self._terminal),
            label=label,
        )
        try:
            completed = self._runner(argv, capture_output=True, text=True, check=False)
        except OSError as exc:
            detail = f"{type(exc).__name__}: {exc}"
            return tuple(
                SpawnResult(launch.identity, False, f"pane spawn failed: {detail}")
                for launch in launches
            )

        code = getattr(completed, "returncode", 0)
        if code != 0:
            stderr = (getattr(completed, "stderr", "") or "").strip()
            return tuple(
                SpawnResult(
                    launch.identity,
                    False,
                    f"wt.exe exited {code}" + (f": {stderr}" if stderr else ""),
                )
                for launch in launches
            )
        # Panes exist; wt.exe has already returned. The services' own exit codes
        # are not observable from here -- see the module docstring.
        return tuple(
            SpawnResult(
                launch.identity,
                True,
                f"pane started; output tees to {launch.log_path or '<no log>'}",
            )
            for launch in launches
        )


class DirectSpawner:
    """Detached direct spawn, no terminal. Not the productive path.

    Exists so the campaign can be exercised end to end where a pane window is
    not available, and because it is the one seam that CAN observe a service
    exit code -- which is what makes the pane seam's honest `None` legible.
    """

    def __init__(self, *, runner=subprocess.Popen, settle: float = 0.0) -> None:
        self._runner = runner
        self._settle = settle

    def spawn(self, launches: Sequence[ServiceLaunch]) -> tuple[SpawnResult, ...]:
        results: list[SpawnResult] = []
        for launch in launches:
            try:
                handle = self._runner(
                    list(launch.argv),
                    cwd=launch.cwd or None,
                    env=_merged_env(launch.env),
                    stdout=_log_stream(launch.log_path),
                    stderr=subprocess.STDOUT,
                )
            except OSError as exc:
                results.append(
                    SpawnResult(launch.identity, False, f"{type(exc).__name__}: {exc}")
                )
                continue
            results.append(
                SpawnResult(
                    launch.identity,
                    True,
                    f"process started (pid {getattr(handle, 'pid', None)})",
                    exit_code=handle.poll() if hasattr(handle, "poll") else None,
                    pid=getattr(handle, "pid", None),
                )
            )
        return tuple(results)


def _merged_env(env: dict[str, str]) -> dict[str, str] | None:
    if not env:
        return None
    import os

    return {**os.environ, **env}


def _log_stream(log_path: str):
    if not log_path:
        return subprocess.DEVNULL
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    return open(log_path, "ab")  # noqa: SIM115 - handed to the child, closed with it
