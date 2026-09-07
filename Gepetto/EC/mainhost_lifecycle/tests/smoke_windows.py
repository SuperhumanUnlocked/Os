# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Windows Smoke"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.SmokeWindows"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/smoke_windows.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Ordinary-token Windows E2E through gepetto.cmd: five-service
#   start/status/restart/stop convergence, WT survival, port reuse, and
#   Router restart while a RUNNING Heavy incarnation is preserved.
# DocID: "ec-mainhost-lifecycle-smoke-windows-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:psutil"]
# ---

"""Real Windows lifecycle smoke. Not collected by pytest (not test_*.py)."""

from __future__ import annotations

import json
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

REPO = Path(__file__).resolve().parents[4]
WRAPPER = REPO / "Gepetto" / "bin" / "gepetto.cmd"
PRIMARY_VENV = Path(r"D:\Gepetto_Os\.venv")
PORTS = (8100, 8000, 8300, 8200, 8080)
ROUTER_STATUS = "http://127.0.0.1:8000/api/heavy/status"
ROUTER_PROFILES = "http://127.0.0.1:8000/api/heavy/profiles"
ROUTER_LOAD = "http://127.0.0.1:8000/api/heavy/load"
ROUTER_STOP = "http://127.0.0.1:8000/api/heavy/stop"
ROUTER_HEALTH = "http://127.0.0.1:8000/api/health"
EVIDENCE = Path(r"D:\Temp\bl145-ap4b-smoke.json")
_WT = frozenset({"windowsterminal.exe", "wt.exe"})


class SmokeError(RuntimeError):
    pass


def _json(url: str, method: str = "GET", body: dict | None = None, timeout: float = 10.0):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if body is not None else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return error.code, payload


def _wait_json(url: str, predicate, *, timeout: float, interval: float = 2.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            status, payload = _json(url)
            last = (status, payload)
            if status == 200 and predicate(payload):
                return payload
        except (urllib.error.URLError, TimeoutError, OSError):
            last = None
        time.sleep(interval)
    raise SmokeError(f"timed out waiting on {url}: {last!r}")


def wt_pids() -> set[int]:
    found: set[int] = set()
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").casefold()
        if name in _WT:
            found.add(proc.pid)
    return found


def port_reusable(port: int) -> bool:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", port))
        probe.listen(1)
        return True
    except OSError:
        return False
    finally:
        probe.close()


def ensure_caddy_binary() -> str | None:
    """NonPrimary worktrees do not carry the gitignored Caddy runtime binary."""
    dst = REPO / "Gepetto" / "EC" / "caddy" / "runtime" / "caddy.exe"
    if dst.is_file():
        return None
    src = Path(r"D:\Gepetto_Os\Gepetto\EC\caddy\runtime\caddy.exe")
    if not src.is_file():
        raise SmokeError(f"caddy.exe missing at {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return str(dst)


def wrapper_python_usable() -> bool:
    """True only when gepetto.cmd's AC6(a) file check would pass.

    NonPrimary lanes own no .venv. A directory junction makes cmd `if exist
    python.exe\\` false-positive as a directory, so the wrapper cannot be
    used via a junction. Then we run the wrapper's exact child instead.
    """
    python = REPO / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        return False
    probe = subprocess.run(
        ["cmd", "/c", f'if exist "{python}\\" (exit 1) else (exit 0)'],
        check=False,
    )
    return probe.returncode == 0


def gepetto(*args: str, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    if not WRAPPER.is_file():
        raise SmokeError(f"missing wrapper {WRAPPER}")
    if wrapper_python_usable():
        return subprocess.run(
            ["cmd", "/c", str(WRAPPER), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(REPO),
            check=False,
        )
    python = PRIMARY_VENV / "Scripts" / "python.exe"
    if not python.is_file():
        raise SmokeError(f"no interpreter at {python}")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    env["GEPETTO_ROOT"] = str(REPO / "Gepetto")
    env.pop("GEPETTO_REPO", None)
    return subprocess.run(
        [str(python), "-m", "Gepetto.EC.bootstrap", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(REPO),
        env=env,
        check=False,
    )


def require(step: str, result: subprocess.CompletedProcess[str], code: int) -> dict:
    record = {
        "step": step,
        "argv": result.args,
        "returncode": result.returncode,
        "stdout_tail": "\n".join(result.stdout.splitlines()[-40:]),
        "stderr_tail": "\n".join(result.stderr.splitlines()[-20:]),
    }
    if result.returncode != code:
        raise SmokeError(
            f"{step} expected exit {code}, got {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    if "window-close" in result.stdout or "No lifecycle authority exists" in result.stdout:
        raise SmokeError(f"{step} still claims vacuum/window-close")
    return record


def _heavy_running(payload: dict) -> bool:
    state = str(payload.get("state") or "").upper()
    instance = payload.get("instance_id")
    return state in {"RUNNING", "READY"} and bool(instance)


def establish_heavy() -> tuple[str | None, bool, str]:
    """Return (instance_id, started_here, note). Uses only Router Heavy API."""
    payload = _wait_json(
        ROUTER_STATUS,
        lambda body: True,
        timeout=60,
    )
    if _heavy_running(payload):
        return str(payload["instance_id"]), False, "already RUNNING"
    if not payload.get("can_start"):
        return None, False, f"Heavy cannot start: {payload}"
    status, profiles = _json(ROUTER_PROFILES)
    items = (profiles or {}).get("profiles") or []
    if not items:
        return None, False, f"no Heavy profiles ({status}): {profiles}"
    profile_id = items[0]["id"]
    status, body = _json(ROUTER_LOAD, "POST", {"profile_id": profile_id})
    if status not in (200, 202):
        return None, False, f"Heavy load refused {status}: {body}"
    ready = _wait_json(ROUTER_STATUS, _heavy_running, timeout=600)
    return str(ready["instance_id"]), True, f"loaded {profile_id}"


def restore_heavy(started_here: bool) -> None:
    if not started_here:
        return
    _json(ROUTER_STOP, "POST", {})


def main() -> int:
    evidence: dict = {"steps": [], "heavy": {}, "ports": {}, "wt": {}}
    heavy_started = False
    try:
        evidence["entry"] = (
            "gepetto.cmd" if wrapper_python_usable() else "wrapper-child"
        )
        evidence["wrapper"] = str(WRAPPER)
        evidence["caddy_copied"] = ensure_caddy_binary()
        evidence["steps"].append(require("clean-stop", gepetto("stop"), 0))
        evidence["wt"]["before_start"] = sorted(wt_pids())
        evidence["steps"].append(require("start-1", gepetto("start"), 0))
        live_wt = wt_pids()
        evidence["wt"]["after_start"] = sorted(live_wt)
        if not live_wt:
            raise SmokeError("no Windows Terminal process after start")
        evidence["steps"].append(require("status-1", gepetto("status"), 0))

        instance, heavy_started, heavy_note = establish_heavy()
        evidence["heavy"]["note"] = heavy_note
        evidence["heavy"]["before"] = instance
        if instance:
            evidence["steps"].append(
                require("restart-router", gepetto("restart", "--service", "router"), 0)
            )
            _wait_json(ROUTER_HEALTH, lambda body: True, timeout=60)
            after = _wait_json(
                ROUTER_STATUS,
                lambda body: body.get("instance_id") == instance and _heavy_running(body),
                timeout=120,
            )
            evidence["heavy"]["after_router_restart"] = after.get("instance_id")
            evidence["heavy"]["state"] = after.get("state")
            evidence["heavy"]["control_state"] = after.get("control_state")
            if after.get("instance_id") != instance:
                raise SmokeError(
                    f"Heavy incarnation changed {instance} -> {after.get('instance_id')}"
                )
            restore_heavy(heavy_started)
            heavy_started = False
        else:
            evidence["heavy"]["skipped"] = True

        evidence["steps"].append(require("restart-all", gepetto("restart"), 0))
        evidence["steps"].append(require("status-2", gepetto("status"), 0))
        evidence["wt"]["before_stop"] = sorted(wt_pids())
        evidence["steps"].append(require("stop-1", gepetto("stop"), 0))
        after_stop_wt = wt_pids()
        evidence["wt"]["after_stop"] = sorted(after_stop_wt)
        killed = set(evidence["wt"]["before_stop"]) - after_stop_wt
        if killed:
            raise SmokeError(f"Windows Terminal pids killed by STOP: {sorted(killed)}")
        evidence["steps"].append(require("status-stopped", gepetto("status"), 0))
        evidence["steps"].append(require("start-2", gepetto("start"), 0))
        evidence["steps"].append(require("stop-2", gepetto("stop"), 0))
        evidence["ports"] = {str(port): port_reusable(port) for port in PORTS}
        if not all(evidence["ports"].values()):
            raise SmokeError(f"declared ports not reusable: {evidence['ports']}")
        evidence["ok"] = True
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(f"SMOKE PASS {EVIDENCE}")
        return 0
    except Exception as error:
        evidence["ok"] = False
        evidence["error"] = f"{type(error).__name__}: {error}"
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(f"SMOKE FAIL {error}", file=sys.stderr)
        print(f"evidence: {EVIDENCE}", file=sys.stderr)
        return 1
    finally:
        if heavy_started:
            try:
                restore_heavy(True)
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
