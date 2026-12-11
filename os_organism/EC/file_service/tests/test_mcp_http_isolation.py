"""Failure isolation of the MCP HTTP origin, real processes. Windows only;
temp roots; dummy anchors; loopback.

The HTTP origin runs as a real child (``python -m …mcp_adapter --http`` or a
thin launcher that only swaps the JWKS transport for a local key set -- no
network). The concurrent stdio client is an in-process ``MCPAdapter`` for
``external_1`` on the same stores; it is never restarted.

* a stdio start (child) leaves ``mcp_http_*`` and the JWT verifier out of
  ``sys.modules``, constructs no uvicorn server and binds no socket;
* JWKS unreachable: the HTTP start succeeds, its requests answer 401, stdio
  keeps serving;
* the HTTP child killed mid-pending-call and restarted: stdio keeps reading
  and writing, the in-flight request is reconciled from the store;
* a blocked HTTP call does not delay a concurrent stdio call;
* overlapping HTTP requests serialise boundedly, pending/poll works, a
  client disconnect leaves an observable outcome and a live server;
* a root from ``tools/provision_mcp_http_candidate.py`` starts immediately;
* the child's stderr carries no assertion, anchor, ``sub``, email, issuer or
  audience.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
import pytest

from os_organism.EC.file_service.adapters import mcp_adapter
from os_organism.EC.file_service.adapters.mcp_http_config import MCP_HTTP_CONFIG_FILE
from os_organism.EC.file_service.tests.test_mcp_http_entry import (
    ANCHOR,
    AUDIENCE,
    EMAIL,
    HTTP_CLIENT,
    INITIALIZE,
    ISSUER,
    STDIO_ANCHOR,
    STDIO_CLIENT,
    SUB,
    World,
    build_world,
    headers,
    jwks,
    rpc,
    secrets,
    token,
    tool_payload,
)

REPO = Path(__file__).resolve().parents[4]
PYTHON = REPO / ".venv" / "Scripts" / "python.exe"
PROVISION = REPO / "tools" / "provision_mcp_http_candidate.py"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORKBENCH_PORTS = {8000, 8080, 8100, 8200, 8300, 11434}
READY_SECONDS = 90
FAST_PATH = mcp_adapter.MCPAdapter.FAST_PATH_MAX_SECONDS

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="Windows process proofs"),
    pytest.mark.skipif(not PYTHON.is_file(), reason="needs the local interpreter"),
    pytest.mark.os_organism_proof("s1.mcp_projection.oracle"),
]

# Swaps only the JWKS transport for a local key set (no network); everything
# else is the production entry, argv and anchor read included.
_LAUNCHER = """\
import json, sys
import httpx2
from os_organism.EC.file_service.adapters import mcp_adapter, mcp_http_entry
keys = json.loads(open(sys.argv[1], encoding="utf-8").read())
client = httpx2.AsyncClient(
    transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=keys))
)
sys.exit(mcp_http_entry.main(
    sys.argv[2:],
    anchor=mcp_adapter.process_anchor_from_env(),
    client_id=None,
    jwks_http_client=client,
))
"""

_STDIO_PROBE = """\
import json, sys
import psutil
import uvicorn
constructed = []
def _mark(name, original):
    def init(self, *args, **kwargs):
        constructed.append(name)
        return original(self, *args, **kwargs)
    return init
uvicorn.Server.__init__ = _mark("Server", uvicorn.Server.__init__)
uvicorn.Config.__init__ = _mark("Config", uvicorn.Config.__init__)
from fastmcp import FastMCP
runs = []
FastMCP.run = lambda self, *args, **kwargs: runs.append("stdio")
from os_organism.EC.file_service.adapters import mcp_adapter
mcp_adapter.main([])
listening = [
    c for c in psutil.Process().net_connections(kind="inet")
    if c.status == psutil.CONN_LISTEN
]
print(json.dumps({
    "http_modules": sorted(m for m in sys.modules if ".mcp_http" in m),
    "jwt_verifier": "fastmcp.server.auth.providers.jwt" in sys.modules,
    "uvicorn_imported": "uvicorn" in sys.modules,
    "constructed": constructed,
    "runs": runs,
    "listening": len(listening),
}))
"""


def _free_port() -> int:
    for _ in range(20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in WORKBENCH_PORTS:
            return port
    raise AssertionError("no free loopback port")


def _child_env(world: World, anchor: str = ANCHOR, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("OS_ORGANISM_", "FASTMCP_", "ACCESS_"))
        and k not in {"WEB_CONCURRENCY", "PYTEST_ADDOPTS"}
    }
    env.update(
        OS_ORGANISM_INSTANCE_DIR=str(world.instance),
        ACCESS_ADAPTER_ANCHOR=anchor,
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONIOENCODING="utf-8",
        PYTHONPATH=str(REPO),
    )
    env.update(extra)
    return env


@dataclass
class Origin:
    """One HTTP origin child, owned by handle; killed by handle only."""

    world: World
    cmd: list[str]
    env: dict[str, str]
    log: Path
    proc: subprocess.Popen | None = None
    stderr_texts: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.world.port}/mcp"

    def start(self) -> float:
        started = time.monotonic()
        self._out = open(self.log, "ab")
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=REPO,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=self._out,
            stderr=subprocess.STDOUT,
            creationflags=NO_WINDOW,
        )
        deadline = started + READY_SECONDS
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(
                    f"origin exited {self.proc.returncode}:\n{self.text()}"
                )
            try:
                r = httpx2.post(
                    self.url, json=INITIALIZE, headers=headers(None), timeout=2
                )
                if r.status_code == 401:
                    return time.monotonic() - started
            except httpx2.TransportError:
                pass
            time.sleep(0.2)
        raise AssertionError(f"origin not ready:\n{self.text()}")

    def kill(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()  # TerminateProcess on our own handle
            self.proc.wait(timeout=30)
        if getattr(self, "_out", None) is not None:
            self._out.close()
            self._out = None

    def text(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def call(
        self, body: dict, assertion: str | None, timeout: float = 60
    ) -> httpx2.Response:
        return httpx2.post(
            self.url, json=body, headers=headers(assertion), timeout=timeout
        )


def _world(tmp_path: Path, **config: Any) -> World:
    world = build_world(tmp_path / "w", port=_free_port())
    if config:
        world.write_config(**config)
    return world


def _launcher(tmp_path: Path) -> list[str]:
    script = tmp_path / "launch_origin.py"
    script.write_text(_LAUNCHER, encoding="utf-8")
    keys = tmp_path / "jwks.json"
    keys.write_text(json.dumps(jwks()), encoding="utf-8")
    return [str(PYTHON), "-B", str(script), str(keys)]


@contextmanager
def _origin(
    world: World, tmp_path: Path, *, real_entry: bool = False, anchor: str = ANCHOR
) -> Iterator[Origin]:
    head = (
        [str(PYTHON), "-B", "-m", "os_organism.EC.file_service.adapters.mcp_adapter"]
        if real_entry
        else _launcher(tmp_path)
    )
    cmd = [*head, "--http", "--candidate-state-root", str(world.root)]
    origin = Origin(world, cmd, _child_env(world, anchor), tmp_path / "origin.log")
    try:
        yield origin
    finally:
        origin.kill()


def _stdio(world: World) -> mcp_adapter.MCPAdapter:
    return mcp_adapter.MCPAdapter(
        STDIO_CLIENT,
        mk_db_path=world.mk,
        access_adapter_anchor=STDIO_ANCHOR,
        data_dir=world.access_dir,
    )


_SERIAL = iter(range(1, 10_000))


def _stdio_round_trip(adapter: mcp_adapter.MCPAdapter, world: World) -> float:
    """One read and one write through the stdio adapter; returns seconds."""
    name = f"stdio_{next(_SERIAL)}.txt"
    started = time.monotonic()
    read = adapter.handle_read("seed.txt")
    write = adapter.handle_write(name, "from stdio\n")
    elapsed = time.monotonic() - started
    assert read["status"] == "success", read
    assert write["status"] == "success", write
    assert (world.workspace / name).read_text(encoding="utf-8") == "from stdio\n"
    return elapsed


def _write_call(path: str, ident: int = 10) -> dict:
    return rpc(
        "tools/call",
        {"name": "access_write", "arguments": {"path": path, "content": "from http\n"}},
        ident=ident,
    )


def _active_writes(adapter: mcp_adapter.MCPAdapter) -> list:
    return adapter.confirmation_hub.store.list_active(client_id=HTTP_CLIENT)


class _Timed(threading.Thread):
    def __init__(self, fn) -> None:
        super().__init__(daemon=True)
        self.fn = fn
        self.result: Any = None
        self.error: BaseException | None = None
        self.started_at = self.ended_at = 0.0

    def run(self) -> None:
        self.started_at = time.monotonic()
        try:
            self.result = self.fn()
        except BaseException as exc:  # recorded, asserted by the test
            self.error = exc
        finally:
            self.ended_at = time.monotonic()

    @property
    def elapsed(self) -> float:
        return self.ended_at - self.started_at


def _assert_clean(text: str, *extra: str) -> None:
    for secret in [*secrets(), *extra]:
        assert secret not in text, f"{secret[:12]}… leaked into stderr"


# ---------------------------------------------------------------------------
# (1) stdio start: no HTTP modules, no server, no socket, no HTTP config
# ---------------------------------------------------------------------------


def test_stdio_start_loads_no_http_origin(tmp_path: Path) -> None:
    world = _world(tmp_path)
    (world.instance / MCP_HTTP_CONFIG_FILE).unlink()  # stdio needs none
    env = _child_env(world, STDIO_ANCHOR, ACCESS_CLIENT_ID=STDIO_CLIENT)
    done = subprocess.run(
        [str(PYTHON), "-B", "-c", _STDIO_PROBE],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=NO_WINDOW,
    )
    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout.strip().splitlines()[-1])
    assert seen == {
        "http_modules": [],
        "jwt_verifier": False,
        "uvicorn_imported": True,  # FastMCP's own module-level import
        "constructed": [],
        "runs": ["stdio"],
        "listening": 0,
    }


# ---------------------------------------------------------------------------
# (2) Cloudflare / JWKS unreachable
# ---------------------------------------------------------------------------


def test_jwks_unreachable_fails_only_http_requests(tmp_path: Path) -> None:
    unreachable = "https://127.0.0.1:9"  # closed loopback port, no network
    world = _world(tmp_path, access_issuer=unreachable)
    stdio = _stdio(world)
    with _origin(world, tmp_path, real_entry=True) as origin:
        origin.start()
        assertions = [token(iss=unreachable), token(iss=unreachable, sub="other")]
        statuses = [origin.call(INITIALIZE, a).status_code for a in assertions]
        assert statuses == [401, 401]
        assert _stdio_round_trip(stdio, world) < 2.0
        assert origin.proc.poll() is None
        origin.kill()
        text = origin.text()
    assert "MCP HTTP guard refused (401): assertion not verified" in text
    for secret in (ANCHOR, STDIO_ANCHOR, SUB, EMAIL, AUDIENCE, *assertions):
        assert secret not in text
    assert _stdio_round_trip(stdio, world) < 2.0


# ---------------------------------------------------------------------------
# (3) kill mid-pending call, restart
# ---------------------------------------------------------------------------


def test_kill_mid_pending_call_then_restart(tmp_path: Path) -> None:
    world = _world(tmp_path)
    stdio = _stdio(world)
    good = token()
    with _origin(world, tmp_path) as origin:
        origin.start()
        inflight = _Timed(lambda: origin.call(_write_call("killed.txt"), good))
        inflight.start()
        time.sleep(1.5)
        assert inflight.is_alive(), "the call must still be in its fast path"
        origin.kill()
        inflight.join(30)
        assert isinstance(inflight.error, httpx2.TransportError)

        assert _stdio_round_trip(stdio, world) < 2.0
        (orphan,) = _active_writes(stdio)  # outcome unknown to the client, not lost
        assert not (world.workspace / "killed.txt").exists()

        origin.start()  # same port, same stores
        assert origin.call(INITIALIZE, good).status_code == 200
        polled = origin.call(
            rpc(
                "tools/call",
                {"name": "access_poll", "arguments": {"request_id": orphan.request_id}},
                ident=11,
            ),
            good,
        )
        assert polled.status_code == 200
        assert tool_payload(polled.json())["status"] == "pending_confirmation"
        assert _stdio_round_trip(stdio, world) < 2.0
        origin.kill()
        _assert_clean(origin.text(), good)


# ---------------------------------------------------------------------------
# (4) a blocked HTTP call does not delay stdio
# ---------------------------------------------------------------------------


def test_blocked_http_call_does_not_delay_stdio(
    tmp_path: Path, record_property
) -> None:
    world = _world(tmp_path)
    stdio = _stdio(world)
    good = token()
    with _origin(world, tmp_path) as origin:
        origin.start()
        blocked = _Timed(lambda: origin.call(_write_call("blocked.txt"), good))
        blocked.start()
        time.sleep(1.0)
        assert blocked.is_alive()
        stdio_seconds = _stdio_round_trip(stdio, world)
        assert blocked.is_alive(), "stdio finished while the HTTP call still blocks"
        blocked.join(FAST_PATH + 30)
        assert blocked.error is None
        assert blocked.result.status_code == 200
        record_property("http_blocked_seconds", round(blocked.elapsed, 2))
        record_property("stdio_seconds_during_block", round(stdio_seconds, 3))
        assert blocked.elapsed >= FAST_PATH - 1
        assert stdio_seconds < 1.0
        origin.kill()
        _assert_clean(origin.text(), good)


# ---------------------------------------------------------------------------
# (5) overlap, pending/poll, disconnect -- bounded
# ---------------------------------------------------------------------------


def test_ac7_overlap_poll_disconnect_bounded(tmp_path: Path, record_property) -> None:
    world = _world(tmp_path)
    stdio = _stdio(world)
    good = token()
    bound = FAST_PATH + 5
    with _origin(world, tmp_path) as origin:
        origin.start()
        first = _Timed(lambda: origin.call(_write_call("first.txt"), good))
        second = _Timed(lambda: origin.call(rpc("tools/list", {}, ident=2), good))
        first.start()
        time.sleep(0.5)
        second.start()
        first.join(bound + 30)
        second.join(bound + 30)
        assert first.error is None and second.error is None
        assert first.result.status_code == 200 and second.result.status_code == 200
        # Serialised on the event loop: the list waits for the fast path ...
        assert second.ended_at >= first.ended_at - 0.5
        # ... and stays bounded by it.
        record_property("overlap_first_seconds", round(first.elapsed, 2))
        record_property("overlap_second_seconds", round(second.elapsed, 2))
        assert second.elapsed < bound
        pending = tool_payload(first.result.json())
        assert pending["status"] == "pending_confirmation"
        polled = origin.call(
            rpc(
                "tools/call",
                {
                    "name": "access_poll",
                    "arguments": {"request_id": pending["meta"]["request_id"]},
                },
                ident=3,
            ),
            good,
        )
        assert tool_payload(polled.json())["status"] == "pending_confirmation"

        with pytest.raises(httpx2.TimeoutException):
            origin.call(_write_call("dropped.txt", ident=4), good, timeout=1.0)
        after = _Timed(lambda: origin.call(rpc("tools/list", {}, ident=5), good))
        after.start()
        after.join(bound + 30)
        assert after.error is None and after.result.status_code == 200
        record_property("after_disconnect_seconds", round(after.elapsed, 2))
        assert after.elapsed < bound

        paths = sorted(Path(r.path).name for r in _active_writes(stdio))
        assert paths == ["dropped.txt", "first.txt"]  # observable, never duplicated
        assert origin.proc.poll() is None
        origin.kill()
        _assert_clean(origin.text(), good)


# ---------------------------------------------------------------------------
# (6) a freshly provisioned root starts immediately; stderr stays clean
# ---------------------------------------------------------------------------


def test_fresh_provisioned_root_starts_and_redacts(
    tmp_path: Path, record_property
) -> None:
    anchor = "dummy-fresh-root-anchor-0001"
    root = tmp_path / "fresh"
    done = subprocess.run(
        [str(PYTHON), "-B", str(PROVISION), str(root), "--anchor", anchor],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=NO_WINDOW,
    )
    assert done.returncode == 0, done.stderr
    assert anchor not in done.stdout + done.stderr
    instance = tmp_path / "instance"
    instance.mkdir()
    state = str(root).replace("\\", "/")
    (instance / "runtime.local.json").write_text(
        json.dumps({"paths": {"data_dir": state}}), encoding="utf-8"
    )
    world = World(root=root, instance=instance, port=_free_port())
    world.write_config()
    good = token()
    rejected = [
        token(aud=["aud-someone-else"]),
        token(iss="https://other-team.cloudflareaccess.com"),
        token(email="intruder@example.invalid"),
    ]
    with _origin(world, tmp_path, anchor=anchor) as origin:
        ready_seconds = origin.start()
        assert origin.call(INITIALIZE, good).status_code == 200
        listed = origin.call(rpc("tools/list", {}, ident=2), good)
        assert len(listed.json()["result"]["tools"]) == len(mcp_adapter.channel_tools())
        assert [origin.call(INITIALIZE, t).status_code for t in rejected] == [
            401,
            401,
            403,
        ]
        origin.kill()
        text = origin.text()
    record_property("ready_seconds", round(ready_seconds, 2))
    assert ready_seconds < 30
    # wrong aud / wrong iss fail in the verifier, the wrong email at the gate
    # (the readiness probe adds its own header-count refusals).
    assert text.count("MCP HTTP guard refused (401): assertion not verified") == 2
    assert text.count("MCP HTTP guard refused (403): email") == 1
    _assert_clean(
        text, anchor, good, *rejected, "aud-someone-else", "other-team", "intruder"
    )
    assert not (root / "log").exists()
    assert ISSUER.removeprefix("https://") not in text


def test_provision_refuses_a_real_looking_anchor(tmp_path: Path) -> None:
    done = subprocess.run(
        [
            str(PYTHON),
            "-B",
            str(PROVISION),
            str(tmp_path / "r"),
            "--anchor",
            "prod-anchor-value",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=NO_WINDOW,
    )
    assert done.returncode == 2
    assert "REFUSED: the anchor must be a dummy" in done.stderr
    assert not (tmp_path / "r").exists()
