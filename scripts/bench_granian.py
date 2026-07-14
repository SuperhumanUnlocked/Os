# ---
# Header_Standard: "V1.4"
# Title: "Server-Agnostic Bench Harness (uvicorn | granian)"
# DocType: "Code"
# CodeType: "Tool"
# System: "Gepetto"
# Component: "Scripts.BenchGranian"
# FilePath: "scripts/bench_granian.py"
# Layer: "Tooling"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Measurement instrument for the BL-114 server A/B: launches ONE ASGI app under
#   a chosen server (uvicorn|granian) with forced-constant config, drives a route
#   suite (fileservice|instrument) at c1/4/8/16, records p50/p95/err/CPU/RSS.
#   Server and --loop are the only intended variables.
# Version: "1.1.0"
# Visibility: "Visible"
# ---
"""Server-agnostic latency/throughput bench for BL-114.

The server binary is the only intended variable: loop, workers, interface and
log-level are held constant across uvicorn and granian. Not a product path — it
is an instrument, so `--server` is independent of the prod launcher. This file
does not decide anything (no verdict logic) and does not freeze a baseline.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

try:
    import psutil  # dev-group dep; absent -> CPU/RSS reported as null (documented)
    _HAVE_PSUTIL = True
except ImportError:  # pragma: no cover - environment probe
    psutil = None
    _HAVE_PSUTIL = False

DEFAULT_APP = "Gepetto.EC.file_service.adapters.http_adapter:app"
INSTRUMENT_APP = "scripts._bench_app:app"


def _repo_root() -> Path:
    # scripts/ sits directly under the package root (parent of Gepetto/).
    root = Path(__file__).resolve().parent.parent
    if not (root / "Gepetto").is_dir():
        raise SystemExit(f"package root not found (no Gepetto/ under {root})")
    return root


def _routes(suite: str, client_id: str) -> list[dict]:
    # instrument = server-neutral control app (scripts/_bench_app.py):
    #   health -> readiness; sleep -> 50ms await (loop/concurrency regime);
    #   big    -> ~256KB (serialization regime).
    if suite == "instrument":
        return [
            {"name": "health", "path": "/health", "headers": {}},
            {"name": "sleep", "path": "/sleep", "headers": {}},
            {"name": "big", "path": "/big", "headers": {}},
        ]
    # fileservice = real S1 app (IST-verified AP-3a):
    #   health -> light governance.db read; small_json -> openapi serialization;
    #   sqlite -> access.db `sessions` read, governance-gated (needs an
    #             ip-allowlisted + governance_authorized client header).
    ops_hdr = {"X-Access-Client-Id": client_id}
    return [
        {"name": "health", "path": "/health", "headers": {}},
        {"name": "small_json", "path": "/openapi.json", "headers": {}},
        {"name": "sqlite", "path": "/ops/sessions/list", "headers": ops_hdr},
    ]


# --------------------------------------------------------------------------- #
# Server launch (forced-constant; only the binary differs)
# --------------------------------------------------------------------------- #

def _server_argv(server: str, app: str, host: str, port: int, loop: str) -> list[str]:
    if server == "uvicorn":
        return [sys.executable, "-m", "uvicorn", app,
                "--host", host, "--port", str(port),
                "--workers", "1", "--loop", loop, "--log-level", "warning"]
    if server == "granian":
        exe = _granian_exe()
        head = exe if exe else [sys.executable, "-m", "granian"]
        return head + ["--interface", "asgi", "--http", "1",
                       "--workers", "1", "--loop", loop, "--log-level", "warning",
                       "--host", host, "--port", str(port), app]
    raise SystemExit(f"unknown server: {server}")


def _granian_exe() -> list[str] | None:
    # Prefer the console script next to the active interpreter (mirrors how
    # AP-2 resolved it under `uv run`); fall back to `-m granian` at call site.
    here = Path(sys.executable).parent
    for name in ("granian.exe", "granian"):
        cand = here / name
        if cand.exists():
            return [str(cand)]
    found = shutil.which("granian")
    return [found] if found else None


def _launch(server: str, app: str, host: str, port: int, loop: str, root: Path):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    argv = _server_argv(server, app, host, port, loop)
    proc = subprocess.Popen(argv, env=env, cwd=str(root),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc, argv


def _wait_ready(host: str, port: int, timeout: float) -> bool:
    url = f"http://{host}:{port}/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=1.0)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


def _tree_kill(proc: subprocess.Popen) -> None:
    # Granian spawns its worker via a Rust supervisor (multiprocessing); killing
    # the launcher PID alone leaves the worker holding the port + an mmapped
    # .pyd (AP-2). Kill the whole tree.
    pid = proc.pid
    if _HAVE_PSUTIL:
        try:
            parent = psutil.Process(pid)
            procs = parent.children(recursive=True) + [parent]
        except psutil.NoSuchProcess:
            procs = []
        for p in procs:
            try:
                p.terminate()
            except psutil.NoSuchProcess:
                pass
        gone, alive = psutil.wait_procs(procs, timeout=3)
        for p in alive:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
    else:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            proc.kill()
    try:
        proc.wait(timeout=3)
    except Exception:
        pass


def _wait_port_free(host: str, port: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                pass  # still bound
        except OSError:
            return True  # refused/unreachable -> free
        time.sleep(0.15)
    return False


# --------------------------------------------------------------------------- #
# Process-tree CPU/RSS sampler
# --------------------------------------------------------------------------- #

class _TreeSampler:
    """Samples CPU% and RSS across the server's process tree while a cell runs.
    mean CPU over the window (first tick per proc is discarded as priming);
    RSS = max observed (parent + worker). No-op without psutil.
    """

    def __init__(self, pid: int, interval: float = 0.1):
        self._pid = pid
        self._interval = interval
        self._cpu: list[float] = []
        self._rss: list[int] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._procs: dict[int, "psutil.Process"] = {}

    def _tree(self):
        try:
            root = psutil.Process(self._pid)
        except psutil.NoSuchProcess:
            return []
        try:
            live = root.children(recursive=True) + [root]
        except psutil.NoSuchProcess:
            live = []
        seen = {}
        for p in live:
            self._procs.setdefault(p.pid, p)
            seen[p.pid] = self._procs[p.pid]
        return list(seen.values())

    def _loop(self):
        primed = False
        while not self._stop.is_set():
            cpu_sum, rss_sum = 0.0, 0
            for p in self._tree():
                try:
                    cpu_sum += p.cpu_percent(None)
                    rss_sum += p.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            if primed:  # first tick per proc returns 0.0 -> discard the round
                self._cpu.append(cpu_sum)
                self._rss.append(rss_sum)
            primed = True
            self._stop.wait(self._interval)

    def start(self):
        if not _HAVE_PSUTIL:
            return
        self._stop.clear()
        self._cpu.clear()
        self._rss.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> tuple[float | None, float | None]:
        if not _HAVE_PSUTIL:
            return None, None
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        cpu = round(statistics.mean(self._cpu), 1) if self._cpu else 0.0
        rss_mb = round(max(self._rss) / (1024 * 1024), 1) if self._rss else 0.0
        return cpu, rss_mb


# --------------------------------------------------------------------------- #
# Driver
# --------------------------------------------------------------------------- #

async def _drive(base: str, route: dict, n: int, concurrency: int, timeout: float):
    sem = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    errors = 0

    async with httpx.AsyncClient(timeout=timeout) as client:
        async def one():
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                try:
                    r = await client.get(base + route["path"], headers=route["headers"])
                    ok = r.status_code < 400
                except Exception:
                    ok = False
                dt = (time.perf_counter() - t0) * 1000.0
            latencies.append(dt)
            if not ok:
                errors += 1

        await asyncio.gather(*[one() for _ in range(n)])
    return latencies, errors


def _percentile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = max(0, min(len(s) - 1, int(round((pct / 100.0) * len(s) + 0.5)) - 1))
    return round(s[k], 2)


async def _warmup(base: str, route: dict, count: int, concurrency: int, timeout: float):
    if count > 0:
        await _drive(base, route, count, concurrency, timeout)


def _run_cell(base: str, route: dict, concurrency: int, requests: int,
              runs: int, warmup: int, timeout: float, pid: int) -> dict:
    p50s, p95s, errs, cpus, rsss = [], [], [], [], []
    asyncio.run(_warmup(base, route, warmup, concurrency, timeout))
    for _ in range(runs):
        sampler = _TreeSampler(pid)
        sampler.start()
        latencies, errors = asyncio.run(
            _drive(base, route, requests, concurrency, timeout))
        cpu, rss = sampler.stop()
        p50s.append(_percentile(latencies, 50))
        p95s.append(_percentile(latencies, 95))
        errs.append(errors / requests if requests else 0.0)
        if cpu is not None:
            cpus.append(cpu)
        if rss is not None:
            rsss.append(rss)
    return {
        "server_route_conc": (route["name"], concurrency),
        "requests": requests,
        "runs": runs,
        "p50_ms": round(statistics.median(p50s), 2),
        "p95_ms": round(statistics.median(p95s), 2),
        "err_rate": round(statistics.median(errs), 4),
        "cpu_pct": round(statistics.median(cpus), 1) if cpus else None,
        "rss_mb": round(statistics.median(rsss), 1) if rsss else None,
    }


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #

def run_bench(args) -> dict:
    root = _repo_root()
    routes = _routes(args.suite, args.client_id)
    concurrencies = [int(c) for c in args.concurrencies.split(",") if c.strip()]
    base = f"http://{args.host}:{args.port}"
    cells: list[dict] = []

    for route in routes:
        for conc in concurrencies:
            proc, argv = _launch(args.server, args.app, args.host,
                                  args.port, args.loop, root)
            try:
                if not _wait_ready(args.host, args.port, args.ready_timeout):
                    _tree_kill(proc)
                    raise SystemExit(
                        f"server not ready for {route['name']}@c{conc}: {' '.join(argv)}")
                # /sleep must sustain C concurrent waiters across the window; a
                # fixed small count would finish before C are ever in-flight
                # through the 50ms wait, so scale requests with concurrency.
                req = max(args.requests, conc * 20) if route["path"] == "/sleep" else args.requests
                cell = _run_cell(base, route, conc, req, args.runs,
                                 args.warmup, args.timeout, proc.pid)
            finally:
                _tree_kill(proc)
            free = _wait_port_free(args.host, args.port)
            cell["port_free_after"] = free
            cells.append(cell)
            (r_name, c) = cell["server_route_conc"]
            print(f"  [{args.server}] {r_name:<10} c{c}: "
                  f"p50={cell['p50_ms']:.2f}ms p95={cell['p95_ms']:.2f}ms "
                  f"err={cell['err_rate']:.3f} "
                  f"cpu={cell['cpu_pct']} rss={cell['rss_mb']} "
                  f"port_free={'yes' if free else 'NO'}")
            if not free:
                raise SystemExit(
                    f"port {args.port} still bound after {route['name']}@c{conc} "
                    f"teardown — aborting (leaked worker).")
    return {
        "server": args.server, "app": args.app, "loop": args.loop,
        "suite": args.suite, "host": args.host, "port": args.port,
        "requests_per_cell": args.requests, "runs_per_cell": args.runs,
        "psutil": _HAVE_PSUTIL, "cells": cells,
    }


def _print_table(result: dict) -> None:
    print()
    print(f"{'server':<9} {'route':<11} {'conc':>4} {'p50_ms':>8} "
          f"{'p95_ms':>8} {'err':>6} {'cpu%':>7} {'rss_mb':>7} {'port':>5}")
    print("-" * 74)
    for c in result["cells"]:
        name, conc = c["server_route_conc"]
        cpu = "n/a" if c["cpu_pct"] is None else f"{c['cpu_pct']:.1f}"
        rss = "n/a" if c["rss_mb"] is None else f"{c['rss_mb']:.1f}"
        print(f"{result['server']:<9} {name:<11} {conc:>4} {c['p50_ms']:>8.2f} "
              f"{c['p95_ms']:>8.2f} {c['err_rate']:>6.3f} {cpu:>7} {rss:>7} "
              f"{('yes' if c['port_free_after'] else 'NO'):>5}")
    if not result["psutil"]:
        print("\nNOTE: psutil absent — CPU/RSS reported as n/a (add to dev group for AP-5).")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="BL-114 server-agnostic bench harness")
    ap.add_argument("--server", choices=["uvicorn", "granian"], required=True)
    ap.add_argument("--app", default=DEFAULT_APP)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--loop", default="asyncio")
    ap.add_argument("--suite", choices=["fileservice", "instrument"],
                    default="fileservice", help="route set to drive")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--concurrencies", default="1,4,8,16")
    ap.add_argument("--requests", type=int, default=200, help="requests per cell")
    ap.add_argument("--warmup", type=int, default=20, help="discarded warm-up requests")
    ap.add_argument("--timeout", type=float, default=10.0, help="per-request timeout (s)")
    ap.add_argument("--ready-timeout", type=float, default=30.0)
    ap.add_argument("--client-id", default="internal_0",
                    help="X-Access-Client-Id for the governance-gated sqlite route")
    ap.add_argument("--out", default=None, help="write JSON result to this path")
    args = ap.parse_args(argv)

    # instrument suite targets the control app unless the operator overrode --app.
    if args.suite == "instrument" and args.app == DEFAULT_APP:
        args.app = INSTRUMENT_APP

    print(f"[bench] server={args.server} app={args.app} loop={args.loop} "
          f"suite={args.suite} runs={args.runs} req/cell={args.requests} "
          f"psutil={_HAVE_PSUTIL}")
    result = run_bench(args)
    _print_table(result)
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\n[bench] wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
