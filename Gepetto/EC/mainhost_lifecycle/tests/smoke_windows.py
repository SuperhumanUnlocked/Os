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

# Product Heavy load health_poll: spark.health_defaults.timeout_sec and
# len(backoff_sec) in runtime.json. The harness wait must exceed that window
# plus bounded warmup/overhead; it must not shorten the product contract.
PRODUCT_HEAVY_HEALTH_TIMEOUT_SEC = 900
PRODUCT_HEAVY_HEALTH_ATTEMPTS = 60
BOUNDED_WARMUP_SEC = 120
HARNESS_START_OVERHEAD_SEC = 60
HEAVY_START_BUDGET_SEC = (
    PRODUCT_HEAVY_HEALTH_TIMEOUT_SEC + BOUNDED_WARMUP_SEC + HARNESS_START_OVERHEAD_SEC
)
PREFERRED_HEAVY_PROFILES = ("vllm-qwen32b-fp4", "trt-qwen30b-moe-fp4")
_LOAD_ACCEPTED = frozenset({200, 202})
_STOP_ACCEPTED = frozenset({200, 202})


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


def _ac11_reacquired(instance: str, payload: dict) -> bool:
    control = str(payload.get("control_state") or "").upper()
    return (
        payload.get("instance_id") == instance
        and _heavy_running(payload)
        and control == "CONTROLLED"
    )


def select_representative_profile(items: list) -> str | None:
    """Qualified AC11 representative. Never profiles[0]."""
    present = {
        str(item.get("id") or "")
        for item in items
        if isinstance(item, dict)
    }
    for profile_id in PREFERRED_HEAVY_PROFILES:
        if profile_id in present:
            return profile_id
    return None


def stop_heavy(*, timeout: float = 60.0) -> tuple[int, dict]:
    return _json(ROUTER_STOP, "POST", {}, timeout=timeout)


def _cleanup_initiated_load() -> str | None:
    """Return None when Router stop accepted; otherwise a failure description."""
    try:
        status, body = stop_heavy()
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    if status not in _STOP_ACCEPTED:
        return f"HTTP {status}: {body}"
    return None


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
    profile_id = select_representative_profile(items)
    if profile_id is None:
        raise SmokeError(
            "NO_QUALIFIED_PROFILE: neither "
            f"{PREFERRED_HEAVY_PROFILES[0]} nor {PREFERRED_HEAVY_PROFILES[1]} "
            f"present in Router Heavy profiles ({status}): {profiles}"
        )
    status, body = _json(ROUTER_LOAD, "POST", {"profile_id": profile_id})
    if status not in _LOAD_ACCEPTED:
        return None, False, f"Heavy load refused {status}: {body}"
    try:
        ready = _wait_json(
            ROUTER_STATUS,
            _heavy_running,
            timeout=HEAVY_START_BUDGET_SEC,
        )
        return str(ready["instance_id"]), True, f"loaded {profile_id}"
    except Exception as error:
        cleanup = _cleanup_initiated_load()
        detail = (
            f"Heavy establishment failed after accepted load of {profile_id}: {error}"
        )
        if cleanup is not None:
            detail = f"{detail}; CLEANUP_FAILED: {cleanup}"
        raise SmokeError(detail) from error


def restore_heavy(started_here: bool) -> None:
    if not started_here:
        return
    stop_heavy()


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

        evidence["heavy"]["start_budget_sec"] = HEAVY_START_BUDGET_SEC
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
                lambda body: _ac11_reacquired(instance, body),
                timeout=120,
            )
            evidence["heavy"]["after_router_restart"] = after.get("instance_id")
            evidence["heavy"]["state"] = after.get("state")
            evidence["heavy"]["control_state"] = after.get("control_state")
            if after.get("instance_id") != instance:
                raise SmokeError(
                    f"Heavy incarnation changed {instance} -> {after.get('instance_id')}"
                )
            if str(after.get("state") or "").upper() not in {"RUNNING", "READY"}:
                raise SmokeError(f"Heavy state {after.get('state')!r} is not RUNNING|READY")
            if str(after.get("control_state") or "").upper() != "CONTROLLED":
                raise SmokeError(
                    f"Heavy control_state {after.get('control_state')!r} is not CONTROLLED"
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
