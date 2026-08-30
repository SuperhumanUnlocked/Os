# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Pane Spawn"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Spawn"
# FilePath: "Gepetto/EC/bootstrap/spawn.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Windows Terminal pane spawn built from service facts: one pane script per
#   service that tees its own output to a transition log, and one argv-list
#   wt.exe invocation with no shell in the middle. The spawn seam is injectable
#   so the campaign can be exercised without Windows Terminal.
# DocID: "ec-bootstrap-spawn-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Pane spawn (P2 preserved, AC5 satisfied).

The pane model is the operator's diagnosis surface and window-close is the stop
path, so services keep running in visible Windows Terminal panes that own their
lifetimes. What changes against the legacy launcher is everything around that:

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

import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# Written into every pane script. The pane holds itself open after the service
# exits so a crash stays readable on screen -- the legacy `Read-Host` behaviour,
# kept deliberately. It lives HERE, in the child, and never in the bootstrap
# process, which must stay non-interactive.
_PANE_TAIL = """
Write-Host ''
Write-Host '[!] Service stopped. This pane stays open; close the window to finish.' -ForegroundColor Yellow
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


def pane_script(launch: ServiceLaunch) -> str:
    """The PowerShell a single pane runs.

    Tees rather than redirects: `Tee-Object` keeps the pane's live display (P2)
    while writing the same bytes to the transition log (AC5). A plain
    redirection would satisfy AC5 and silently destroy P2.
    """
    exe, *args = launch.argv
    lines = [
        f"$Host.UI.RawUI.WindowTitle = {quote_ps(launch.display_name or launch.identity)}",
        "$ErrorActionPreference = 'Continue'",
    ]
    for key, value in sorted(launch.env.items()):
        lines.append(f"$env:{key} = {quote_ps(value)}")
    lines.append(f"Set-Location -LiteralPath {quote_ps(launch.cwd)}")
    lines.append(f"Write-Host {quote_ps('=' * 60)} -ForegroundColor Cyan")
    lines.append(
        f"Write-Host {quote_ps(launch.display_name or launch.identity)} -ForegroundColor Cyan"
    )
    lines.append(f"Write-Host {quote_ps(' '.join(launch.argv))} -ForegroundColor DarkGray")
    lines.append(f"Write-Host {quote_ps('=' * 60)} -ForegroundColor Cyan")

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


def write_pane_scripts(launches: Sequence[ServiceLaunch], directory: Path | str) -> tuple[Path, ...]:
    """Materialise one pane script per service under ``directory``."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for launch in launches:
        path = target / f"pane-{launch.identity}.ps1"
        path.write_text(pane_script(launch), encoding="utf-8")
        written.append(path)
    return tuple(written)


def windows_terminal_argv(
    scripts: Sequence[Path],
    launches: Sequence[ServiceLaunch],
    *,
    shell: str,
    terminal: str = "wt.exe",
) -> tuple[str, ...]:
    """One `wt.exe` argv list: a tab, then a split-pane per further service.

    An argv LIST, not a command string, and no `cmd /c` anywhere: Windows
    Terminal receives the `;` separators as their own arguments and every path
    travels as one argument regardless of what it contains.
    """
    if len(scripts) != len(launches):
        raise ValueError("each launch needs exactly one pane script")
    if not scripts:
        raise ValueError("pane spawn requires at least one service")

    argv: list[str] = [terminal, "-w", "0"]
    for index, (script, launch) in enumerate(zip(scripts, launches, strict=True)):
        if index == 0:
            argv += ["new-tab", "--title", launch.display_name or launch.identity]
        else:
            argv += [";", "split-pane", "-V", "--title", launch.display_name or launch.identity]
        argv += [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    return tuple(argv)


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
    return found


class WindowsTerminalSpawner:
    """Productive seam: all services into panes of one Windows Terminal window."""

    def __init__(
        self,
        script_dir: Path | str,
        *,
        shell: str | None = None,
        terminal: str = "wt.exe",
        runner=subprocess.run,
    ) -> None:
        self.script_dir = Path(script_dir)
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

        scripts = write_pane_scripts(launches, self.script_dir)
        argv = windows_terminal_argv(scripts, launches, shell=shell, terminal=self._terminal)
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
