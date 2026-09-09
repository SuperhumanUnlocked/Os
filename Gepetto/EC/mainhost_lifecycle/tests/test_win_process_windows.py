# ---
# Header_Standard: "V1.4"
# Title: "MainHost Windows Process Control Real-Tree Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.WinProcessWindows"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/test_win_process_windows.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Real disposable process trees on ephemeral ports: Uvicorn lifespan
#   CTRL_BREAK, Caddy admin-off graceful stop, same-incarnation force
#   fallback, launcher-vs-leaf identity, resource reuse, pane retirement,
#   WT exclusion and ordinary-token execution. Never Workbench ports.
# DocID: "ec-mainhost-lifecycle-test-win-process-windows-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.WinProcess"]
# DependsOn: ["pip:pytest", "pip:psutil"]
# ---

from __future__ import annotations

import ctypes
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil
import pytest

from Gepetto.EC.mainhost_lifecycle import win_process
from Gepetto.EC.mainhost_lifecycle.win_process import (
    DiscoveryVerdict,
    ProcessIncarnation,
    StopKind,
    TerminateStatus,
    discover_leaf,
    prove_resource_reusable,
    send_ctrl_break,
    stop_leaf,
    terminate_if_same,
)

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="measured Windows leaf control"
)

WORKBENCH_PORTS = frozenset({8000, 8080, 8100, 8200, 8300, 11434})
CREATE_NEW_CONSOLE = 0x00000010
STARTF_USESHOWWINDOW = 0x00000001
SW_HIDE = 0

_UVICORN_APP = """
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI

MARKER = Path(__file__).with_name("lifespan.txt")

@asynccontextmanager
async def lifespan(app: FastAPI):
    MARKER.write_text("started", encoding="utf-8")
    yield
    MARKER.write_text("shutdown", encoding="utf-8")

app = FastAPI(lifespan=lifespan)

@app.get("/health")
def health():
    return {"ok": True}
"""

_HOLD_PORT = r"""
import signal, socket, sys, time, ctypes
from ctypes import wintypes
signal.signal(signal.SIGBREAK, signal.SIG_IGN)
k = ctypes.WinDLL("kernel32", use_last_error=True)
Handler = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
def _ignore(_event):
    return True
cb = Handler(_ignore)
k.SetConsoleCtrlHandler(cb, True)
port = int(sys.argv[1])
s = socket.socket()
s.bind(("127.0.0.1", port))
s.listen(1)
print("holding", port, flush=True)
while True:
    time.sleep(30)
"""

_CADDYFILE = """
{{
    admin off
}}
:{port} {{
    bind 127.0.0.1
    respond "ok" 200
}}
"""


def _ordinary_token() -> bool:
    return not bool(ctypes.windll.shell32.IsUserAnAdmin())


def _ephemeral_port() -> int:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    finally:
        probe.close()
    assert port not in WORKBENCH_PORTS
    return port


def _pwsh() -> str:
    path = shutil.which("pwsh")
    if path is None:
        pytest.skip("pwsh is required for disposable pane trees")
    return path


def _kill_tree(pid: int) -> None:
    try:
        proc = psutil.Process(pid)
    except psutil.Error:
        return
    try:
        children = proc.children(recursive=True)
    except psutil.Error:
        children = []
    for child in children:
        try:
            child.kill()
        except psutil.Error:
            pass
    try:
        proc.kill()
    except psutil.Error:
        pass
    gone, alive = psutil.wait_procs([proc, *children], timeout=3)
    for item in alive:
        try:
            item.kill()
        except psutil.Error:
            pass


def _hidden_console(argv: list[str], cwd: Path) -> subprocess.Popen:
    info = subprocess.STARTUPINFO()
    info.dwFlags |= STARTF_USESHOWWINDOW
    info.wShowWindow = SW_HIDE
    return subprocess.Popen(  # noqa: S603
        argv,
        cwd=str(cwd),
        startupinfo=info,
        creationflags=CREATE_NEW_CONSOLE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _console_pids(pid: int) -> set[int]:
    # Inspect from a disposable helper; never attach the pytest runner itself.
    probe = subprocess.run(
        [sys.executable, "-c", """
import ctypes, os, sys
from ctypes import wintypes
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.FreeConsole()
if not k.AttachConsole(int(sys.argv[1])):
    raise ctypes.WinError(ctypes.get_last_error())
try:
    members = (wintypes.DWORD * 256)()
    count = k.GetConsoleProcessList(members, len(members))
    if not 0 < count <= len(members):
        raise RuntimeError(f"incomplete console membership: {count}")
    print(" ".join(str(pid) for pid in members[:count] if pid != os.getpid()))
finally:
    k.FreeConsole()
""", str(pid)],
        creationflags=subprocess.CREATE_NO_WINDOW,
        capture_output=True,
        text=True,
        timeout=5.0,
        check=True,
    )
    return {int(value) for value in probe.stdout.split()}


def _write_pane_script(path: Path, command: str) -> None:
    path.write_text(
        "\n".join(
            (
                "$ErrorActionPreference = 'Stop'",
                command,
                "while ($true) { Start-Sleep -Seconds 3600 }",
            )
        )
        + "\n",
        encoding="utf-8",
    )


def _wait_http(url: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                if response.status == 200:
                    return
                last = f"status {response.status}"
        except (urllib.error.URLError, OSError, ValueError) as error:
            last = f"{type(error).__name__}: {error}"
        time.sleep(0.1)
    raise AssertionError(f"{url} did not become ready: {last}")


def _wait_discovery(port: int, signature: str, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = discover_leaf(port, signature)
        if last.verdict is DiscoveryVerdict.EXPECTED:
            return last
        time.sleep(0.1)
    detail = last.detail if last is not None else "no observation"
    raise AssertionError(f"expected leaf on :{port} not found: {detail}")


def _wait_absent(pid: int, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not psutil.pid_exists(pid):
            return True
        time.sleep(0.05)
    return not psutil.pid_exists(pid)


@pytest.fixture
def pane_root(tmp_path: Path):
    root = tmp_path / "tree"
    root.mkdir()
    return root


@WINDOWS_ONLY
class TestOrdinaryToken:
    def test_real_control_runs_without_elevation(self):
        assert _ordinary_token()


@WINDOWS_ONLY
class TestLauncherVersusLeaf:
    def test_listener_is_the_inner_python_not_the_venv_launcher(self, pane_root: Path):
        port = _ephemeral_port()
        holder = pane_root / "hold.py"
        holder.write_text(_HOLD_PORT, encoding="utf-8")
        # No pane tail: we only need the python launcher/leaf split.
        proc = _hidden_console(
            [sys.executable, str(holder), str(port)],
            pane_root,
        )
        try:
            discovery = _wait_discovery(port, str(holder))
            assert discovery.leaf is not None
            leaf_exe = Path(discovery.leaf.executable)
            launcher_exe = Path(sys.executable)
            assert discovery.leaf.pid != proc.pid or leaf_exe.resolve() != launcher_exe.resolve()
            if discovery.launcher is not None:
                assert Path(discovery.launcher.executable).name.casefold() == "python.exe"
                assert Path(discovery.leaf.executable) != Path(discovery.launcher.executable)
            assert "uvicorn" not in discovery.leaf.command_line.casefold()
            assert str(port) not in WORKBENCH_PORTS | {8000}
        finally:
            _kill_tree(proc.pid)


@WINDOWS_ONLY
class TestUvicornGraceful:
    def test_ctrl_break_runs_lifespan_and_releases_the_port(self, pane_root: Path, monkeypatch):
        assert _ordinary_token()
        port = _ephemeral_port()
        (pane_root / "app.py").write_text(_UVICORN_APP, encoding="utf-8")
        marker = pane_root / "lifespan.txt"
        script = pane_root / "pane.ps1"
        python = sys.executable
        _write_pane_script(
            script,
            f"& '{python}' -m uvicorn app:app --host 127.0.0.1 --port {port} --log-level warning",
        )
        signature = "-m uvicorn app:app"
        proc = _hidden_console(
            [_pwsh(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            pane_root,
        )
        try:
            _wait_http(f"http://127.0.0.1:{port}/health")
            assert marker.read_text(encoding="utf-8") == "started"
            discovery = _wait_discovery(port, signature)
            assert discovery.leaf is not None
            assert discovery.pane is not None
            assert discovery.pane.image == "pwsh.exe"
            assert discovery.pane.pid == proc.pid
            # Ancestry may include WT. CTRL_BREAK broadcasts to console members,
            # so prove the NEW_CONSOLE contains only our disposable process tree.
            owned = {proc.pid, *(child.pid for child in psutil.Process(proc.pid).children(recursive=True))}
            console = _console_pids(discovery.leaf.pid)
            assert {proc.pid, discovery.leaf.pid} <= console <= owned
            assert os.getpid() not in console
            terminals = [
                psutil.Process(item.pid)
                for item in discovery.ancestry
                if item.image in {"windowsterminal.exe", "wt.exe"}
            ]
            terminal_ids = {item.pid for item in terminals}
            assert console.isdisjoint(terminal_ids)
            targets = []
            real_break = win_process.send_ctrl_break
            real_terminate = win_process._terminate_pid

            def send_break(leaf):
                targets.append(leaf.pid)
                assert leaf.pid == discovery.leaf.pid
                assert leaf.pid not in terminal_ids
                return real_break(leaf)

            def terminate(pid):
                targets.append(pid)
                assert pid in {discovery.leaf.pid, proc.pid}
                assert pid not in terminal_ids
                return real_terminate(pid)

            monkeypatch.setattr(win_process, "send_ctrl_break", send_break)
            monkeypatch.setattr(win_process, "_terminate_pid", terminate)
            result = stop_leaf(
                port,
                signature,
                graceful_timeout=12.0,
                force_timeout=3.0,
            )
            assert result.ok, result.reason
            assert result.kind is StopKind.GRACEFUL
            assert marker.read_text(encoding="utf-8") == "shutdown"
            assert result.resource is not None and result.resource.reusable
            proof = prove_resource_reusable(port)
            assert proof.reusable
            assert result.pane_retired or result.pane_residue
            if result.pane is not None and result.pane_retired:
                assert _wait_absent(result.pane.pid, timeout=3.0)
            assert targets and targets[0] == discovery.leaf.pid
            assert terminal_ids.isdisjoint(targets)
            assert all(item.is_running() for item in terminals)
        finally:
            _kill_tree(proc.pid)


@WINDOWS_ONLY
class TestForcedFallback:
    def test_same_incarnation_is_force_killed_after_graceful_timeout(self, pane_root: Path):
        assert _ordinary_token()
        port = _ephemeral_port()
        holder = pane_root / "hold.py"
        holder.write_text(_HOLD_PORT, encoding="utf-8")
        script = pane_root / "pane.ps1"
        python = sys.executable
        _write_pane_script(script, f"& '{python}' '{holder}' {port}")
        signature = str(holder)
        proc = _hidden_console(
            [_pwsh(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            pane_root,
        )
        try:
            discovery = _wait_discovery(port, signature)
            assert discovery.leaf is not None
            captured = discovery.leaf
            result = stop_leaf(
                port,
                signature,
                graceful_timeout=0.4,
                force_timeout=3.0,
            )
            assert result.ok, result.reason
            assert result.kind is StopKind.FORCED
            assert result.force_result is not None
            assert result.force_result.status is TerminateStatus.TERMINATED
            assert result.leaf is not None
            assert result.leaf.pid == captured.pid
            assert result.leaf.create_time == captured.create_time
            assert _wait_absent(captured.pid)
            assert prove_resource_reusable(port).reusable
        finally:
            _kill_tree(proc.pid)


@WINDOWS_ONLY
class TestCaddyGraceful:
    def test_admin_off_caddy_exits_on_ctrl_break(self, pane_root: Path):
        caddy = shutil.which("caddy")
        if caddy is None:
            pytest.skip("caddy.exe is not on PATH")
        assert _ordinary_token()
        port = _ephemeral_port()
        config = pane_root / "Caddyfile"
        config.write_text(_CADDYFILE.format(port=port), encoding="utf-8")
        script = pane_root / "pane.ps1"
        _write_pane_script(
            script,
            f"& '{caddy}' run --config '{config}' --adapter caddyfile",
        )
        signature = Path(caddy).name
        proc = _hidden_console(
            [_pwsh(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            pane_root,
        )
        try:
            _wait_http(f"http://127.0.0.1:{port}/")
            discovery = _wait_discovery(port, signature)
            assert discovery.leaf is not None
            assert discovery.leaf.image == "caddy.exe"
            result = stop_leaf(port, signature, graceful_timeout=12.0, force_timeout=3.0)
            assert result.ok, result.reason
            assert result.kind is StopKind.GRACEFUL
            assert prove_resource_reusable(port).reusable
        finally:
            _kill_tree(proc.pid)


@WINDOWS_ONLY
class TestSafeRefusal:
    def test_system_pid_is_not_force_killed(self):
        captured = ProcessIncarnation(
            pid=4,
            create_time="0.0",
            executable=r"C:\Windows\System32\ntoskrnl.exe",
            command_line="System",
            name="System",
            identity_complete=True,
        )
        result = terminate_if_same(captured)
        assert result.status is TerminateStatus.REFUSED
        assert psutil.pid_exists(4)

    def test_replaced_leaf_is_not_forced(self, pane_root: Path):
        port = _ephemeral_port()
        holder = pane_root / "hold.py"
        holder.write_text(_HOLD_PORT, encoding="utf-8")
        first = _hidden_console([sys.executable, str(holder), str(port)], pane_root)
        try:
            discovery = _wait_discovery(port, str(holder))
            captured = discovery.leaf
            assert captured is not None
            _kill_tree(first.pid)
            assert _wait_absent(captured.pid)
            time.sleep(0.2)
            second_port = port
            # Re-bind the same port with a new tree; the captured pid must not be forced.
            second = _hidden_console([sys.executable, str(holder), str(second_port)], pane_root)
            try:
                replacement = _wait_discovery(second_port, str(holder))
                assert replacement.leaf is not None
                assert replacement.leaf.pid != captured.pid or replacement.leaf.create_time != captured.create_time
                forced = terminate_if_same(captured, owner_signature=str(holder))
                assert forced.status in {TerminateStatus.ALREADY_ABSENT, TerminateStatus.REFUSED}
                assert psutil.pid_exists(replacement.leaf.pid)
                assert discover_leaf(second_port, str(holder)).verdict is DiscoveryVerdict.EXPECTED
            finally:
                _kill_tree(second.pid)
        finally:
            _kill_tree(first.pid)

    def test_ctrl_break_helper_does_not_kill_the_controller(self, pane_root: Path):
        port = _ephemeral_port()
        holder = pane_root / "hold.py"
        holder.write_text(_HOLD_PORT, encoding="utf-8")
        proc = _hidden_console([sys.executable, str(holder), str(port)], pane_root)
        try:
            discovery = _wait_discovery(port, str(holder))
            assert discovery.leaf is not None
            controller_pid = os.getpid()
            sent = send_ctrl_break(discovery.leaf)
            assert sent.status.value in {"SENT", "FAILED"}
            assert psutil.pid_exists(controller_pid)
            assert psutil.pid_exists(proc.pid)
        finally:
            _kill_tree(proc.pid)


@WINDOWS_ONLY
class TestPaneAndWt:
    def test_leaf_stop_does_not_target_windows_terminal(self, pane_root: Path):
        port = _ephemeral_port()
        holder = pane_root / "hold.py"
        holder.write_text(_HOLD_PORT, encoding="utf-8")
        script = pane_root / "pane.ps1"
        python = sys.executable
        _write_pane_script(script, f"& '{python}' '{holder}' {port}")
        signature = str(holder)
        proc = _hidden_console(
            [_pwsh(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            pane_root,
        )
        try:
            discovery = _wait_discovery(port, signature)
            assert discovery.pane is not None
            assert discovery.pane.image == "pwsh.exe"
            wt_before = {
                item.pid
                for item in psutil.process_iter(("pid", "name"))
                if (item.info.get("name") or "").casefold() in {"windowsterminal.exe", "wt.exe"}
            }
            result = stop_leaf(
                port,
                signature,
                graceful_timeout=0.4,
                force_timeout=3.0,
            )
            assert result.ok, result.reason
            wt_after = {
                item.pid
                for item in psutil.process_iter(("pid", "name"))
                if (item.info.get("name") or "").casefold() in {"windowsterminal.exe", "wt.exe"}
            }
            assert wt_before <= wt_after or wt_before == wt_after
            for pid in wt_before:
                assert psutil.pid_exists(pid)
            if result.pane_retired:
                assert result.pane is not None
                assert _wait_absent(result.pane.pid, timeout=3.0)
            else:
                assert result.pane_residue
        finally:
            _kill_tree(proc.pid)
