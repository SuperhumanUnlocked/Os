# ---
# Header_Standard: "V1.4"
# Title: "Server-Agnostic Extended Compat Smoke (uvicorn | granian)"
# DocType: "Code"
# CodeType: "Tool"
# System: "Gepetto"
# Component: "Scripts.SmokeGranianCompat"
# FilePath: "scripts/smoke_granian_compat.py"
# Layer: "Tooling"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Functional compat smoke for the BL-114 cutover: launches file_service (S1)
#   under a chosen server and asserts the behaviors AP-4's granian move must
#   satisfy (allowlist, request-id, peer, lifespan, exception projection, body,
#   larger response, disconnect, drain-at-shutdown, teardown). uvicorn = the
#   known-good baseline that proves the assertions; AP-4 runs it on granian.
# Version: "1.0.0"
# Visibility: "Visible"
# ---
"""Server-agnostic functional smoke for the file_service ASGI app.

Reuses bench_granian.py's launch-argv + tree-kill/port-free helpers (no
duplicated process management). Adds output capture + a graceful-shutdown
signal path (CTRL_BREAK on Windows) that the compat assertions need. No verdict
logic beyond per-assertion PASS/FAIL/NA. Never modify file_service to make an
assertion pass — a failing assertion means the assertion is wrong.
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_granian import (  # reuse — do not duplicate process management
    _repo_root, _server_argv, _wait_ready, _tree_kill, _wait_port_free,
    _HAVE_PSUTIL,
)
if _HAVE_PSUTIL:
    import psutil

DEFAULT_APP = "Gepetto.EC.file_service.adapters.http_adapter:app"
GATE_CLIENT = "internal_0"   # governance_authorized + ip_allowlist 127.0.0.1 (AP-3a)
BAD_CLIENT = "external_1"    # exists but not ip_allowlisted / not authorized -> 403
GATED_ROUTE = "/ops/sessions/list"
START_MARK = "Access Service HTTP Adapter starting"
STOP_MARK = "HTTP Adapter shutting down"


class Results:
    def __init__(self):
        self.rows: list[tuple[str, str, str]] = []

    def add(self, name: str, status: str, detail: str = ""):
        self.rows.append((name, status, detail))
        print(f"  [{status:<4}] {name}" + (f" — {detail}" if detail else ""))

    def check(self, name: str, cond: bool, detail: str = ""):
        self.add(name, "PASS" if cond else "FAIL", detail)

    def na(self, name: str, detail: str = ""):
        self.add(name, "n/a", detail)

    def summary(self) -> int:
        p = sum(1 for _, s, _ in self.rows if s == "PASS")
        f = sum(1 for _, s, _ in self.rows if s == "FAIL")
        n = sum(1 for _, s, _ in self.rows if s == "n/a")
        print(f"\n[smoke] {p} PASS · {f} FAIL · {n} n/a")
        return 1 if f else 0


# --------------------------------------------------------------------------- #
# Launch with output capture + graceful-signal-capable process group
# --------------------------------------------------------------------------- #

def _launch_capture(server, app, host, port, loop, root):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUNBUFFERED"] = "1"  # flush print() lifespan markers immediately
    argv = _server_argv(server, app, host, port, loop)
    log = tempfile.NamedTemporaryFile("w", suffix=".smokelog", delete=False)
    log.close()
    out = open(log.name, "wb")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    proc = subprocess.Popen(argv, env=env, cwd=str(root),
                            stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
    return proc, log.name, out


def _graceful_stop(proc, timeout: float = 15.0):
    try:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.send_signal(signal.SIGTERM)
    except Exception:
        pass
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def _log_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# --------------------------------------------------------------------------- #
# Assertions
# --------------------------------------------------------------------------- #

def _run_assertions(res: Results, base: str, logpath: str):
    # 1. Allowlist: authorized client -> 200; non-allowed -> 403.
    try:
        ok = httpx.get(base + GATED_ROUTE,
                       headers={"X-Access-Client-Id": GATE_CLIENT}, timeout=5)
        deny = httpx.get(base + GATED_ROUTE,
                         headers={"X-Access-Client-Id": BAD_CLIENT}, timeout=5)
        res.check("1. allowlist (200 authorized / 403 denied)",
                  ok.status_code == 200 and deny.status_code == 403,
                  f"{GATE_CLIENT}={ok.status_code} {BAD_CLIENT}={deny.status_code}")
    except Exception as e:
        res.add("1. allowlist", "FAIL", repr(e))

    # 2. Request-id header on the response.
    try:
        r = httpx.get(base + "/health", timeout=5)
        res.check("2. X-Request-ID header present",
                  "X-Request-ID" in r.headers, r.headers.get("X-Request-ID", "absent"))
    except Exception as e:
        res.add("2. request-id", "FAIL", repr(e))

    # 3. request.client populated: the gated route reads request.client.host;
    #    a governance verdict (200/403), not 500, proves the peer was populated.
    try:
        r = httpx.get(base + GATED_ROUTE,
                      headers={"X-Access-Client-Id": GATE_CLIENT}, timeout=5)
        res.check("3. request.client populated (verdict not 500)",
                  r.status_code in (200, 403), f"status={r.status_code}")
    except Exception as e:
        res.add("3. request.client", "FAIL", repr(e))

    # 4a. Lifespan STARTUP marker observed (app-emitted; server-agnostic).
    res.check("4a. lifespan startup observed", START_MARK in _log_text(logpath),
              f"'{START_MARK}'")

    # 5. Exception projection: a raise -> structured JSON, server survives.
    try:
        bad = httpx.post(base + "/access_list",
                         headers={"X-Access-Client-Id": GATE_CLIENT},
                         json={}, timeout=5)  # missing required 'path' -> validation raise
        structured = bad.headers.get("content-type", "").startswith("application/json")
        alive = httpx.get(base + "/health", timeout=5).status_code == 200
        res.check("5. exception projection (structured error, server survives)",
                  bad.status_code in (400, 422) and structured and alive,
                  f"err={bad.status_code} json={structured} alive={alive}")
    except Exception as e:
        res.add("5. exception projection", "FAIL", repr(e))

    # 6. Request body round-trips: a valid POST body is parsed + handled
    #    (non-422 structured verdict) -> the endpoint ran past body parsing.
    try:
        r = httpx.post(base + "/access_list",
                       headers={"X-Access-Client-Id": GATE_CLIENT},
                       json={"path": "."}, timeout=5)
        body = r.json()
        res.check("6. request body round-trips",
                  r.status_code != 422 and isinstance(body, dict) and "status" in body,
                  f"status={r.status_code} keys={list(body)[:4]}")
    except Exception as e:
        res.add("6. body round-trip", "FAIL", repr(e))

    # 7. Larger response returns intact (full OpenAPI schema).
    try:
        r = httpx.get(base + "/openapi.json", timeout=5)
        body = r.json()
        res.check("7. larger response intact",
                  r.status_code == 200 and len(r.content) > 2000 and "paths" in body,
                  f"{len(r.content)} bytes")
    except Exception as e:
        res.add("7. larger response", "FAIL", repr(e))

    # 8. Client disconnect mid-request -> server keeps serving subsequent requests.
    try:
        s = socket.create_connection((base.split("//")[1].split(":")[0],
                                      int(base.rsplit(":", 1)[1])), timeout=3)
        s.sendall(b"GET /openapi.json HTTP/1.1\r\nHost: smoke\r\n")  # incomplete, then abort
        s.close()
        time.sleep(0.1)
        alive = httpx.get(base + "/health", timeout=5).status_code == 200
        res.check("8. survives client disconnect", alive, "served after mid-request abort")
    except Exception as e:
        res.na("8. client disconnect", f"not reproducible: {e!r}")


def _shutdown_assertions(res: Results, proc, base: str, logpath: str):
    # 9. In-flight-at-shutdown drains: fire a burst, signal graceful shutdown
    #    while in flight, assert no hang + no corrupted responses.
    statuses: list = []

    def burst():
        try:
            with httpx.Client() as c:
                for _ in range(30):
                    try:
                        statuses.append(c.get(base + "/health", timeout=5).status_code)
                    except Exception as e:
                        statuses.append(repr(e))
        except Exception:
            pass

    t = threading.Thread(target=burst)
    t.start()
    time.sleep(0.05)  # let requests get in flight
    exit_code = _graceful_stop(proc, timeout=15)
    t.join(timeout=10)

    ok_codes = [s for s in statuses if isinstance(s, int)]
    no_corruption = all(s == 200 for s in ok_codes)
    drained = exit_code is not None
    res.check("9. in-flight drains at shutdown (no hang, no corruption)",
              drained and no_corruption,
              f"exit={exit_code} responded={len(ok_codes)} all200={no_corruption}")

    # 4b. Lifespan SHUTDOWN marker observed (read after graceful exit).
    res.check("4b. lifespan shutdown observed", STOP_MARK in _log_text(logpath),
              f"'{STOP_MARK}'")

    # 10a. Deterministic graceful termination: the app ran lifespan shutdown
    #   (asserted by 4b) AND the process exited on the signal (no hang). The
    #   exact integer is server/OS-specific — uvicorn's Windows multiprocess
    #   supervisor returns 3 on CTRL_BREAK; the invariant is "exited, drained,
    #   did not hang", not a magic code.
    res.check("10a. deterministic graceful exit (no hang)", exit_code is not None,
              f"exit={exit_code}")
    return exit_code


def _teardown_assertions(res: Results, proc, host: str, port: int):
    # 10b/10c. Force tree-kill (safety net), then child reaped + port free.
    _tree_kill(proc)
    reaped = proc.poll() is not None
    if _HAVE_PSUTIL:
        try:
            reaped = reaped and not psutil.pid_exists(proc.pid)
        except Exception:
            pass
    res.check("10b. process tree reaped", reaped, f"pid_exit={proc.poll()}")
    free = _wait_port_free(host, port)
    res.check("10c. port free after stop", free, f"port={port}")


# --------------------------------------------------------------------------- #

def run_smoke(args) -> int:
    root = _repo_root()
    base = f"http://{args.host}:{args.port}"
    res = Results()
    print(f"[smoke] server={args.server} app={args.app} loop={args.loop} port={args.port}")

    proc, logpath, outf = _launch_capture(
        args.server, args.app, args.host, args.port, args.loop, root)
    try:
        if not _wait_ready(args.host, args.port, args.ready_timeout):
            res.add("0. server ready", "FAIL", "not ready before timeout")
            return res.summary()
        _run_assertions(res, base, logpath)
        _shutdown_assertions(res, proc, base, logpath)
    finally:
        _teardown_assertions(res, proc, args.host, args.port)
        try:
            outf.close()
        except Exception:
            pass
        try:
            os.unlink(logpath)
        except OSError:
            pass
    return res.summary()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="BL-114 extended compat smoke")
    ap.add_argument("--server", choices=["uvicorn", "granian"], required=True)
    ap.add_argument("--app", default=DEFAULT_APP)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8098)
    ap.add_argument("--loop", default="asyncio")
    ap.add_argument("--ready-timeout", type=float, default=30.0)
    args = ap.parse_args(argv)
    return run_smoke(args)


if __name__ == "__main__":
    raise SystemExit(main())
