"""The ``--http`` entry, in process.

* every refusal happens before bind (``serve`` spied) with its named reason;
* the two store modes: candidate root from a dev checkout, canonical DbSpecs
  only for the active production release;
* app shape: the guarded FastMCP app answers initialize / tools/list /
  tools/call over stateless JSON (no ``Mcp-Session-Id``), GET 405, ``/health``
  404, lifespan through the guard;
* logging: stderr only, the JWT verifier raised to ERROR, and no assertion,
  anchor, ``sub``, email, issuer or audience in any captured record.

Helpers here (world, tokens, JSON-RPC) are reused by the real-process module
``test_mcp_http_isolation.py``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fastmcp
import httpx2
import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from joserfc import jwk, jwt

from os_organism.EC.file_service.adapters import mcp_adapter, mcp_http_entry
from os_organism.EC.file_service.adapters.mcp_http_auth import CloudflareMcpGuard
from os_organism.EC.file_service.adapters.mcp_http_config import (
    MCP_HTTP_CONFIG_FILE,
    McpHttpEndpoint,
)
from os_organism.EC.file_service.test_support import (
    prepare_access_data_dir,
    seed_anchor_binding,
)
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.persistence.state_root import PRODUCTIVE_MARKER_NAME

pytestmark = pytest.mark.os_organism_proof("s1.mcp_projection.oracle")

HTTP_CLIENT = "external_3"
STDIO_CLIENT = "external_1"
ANCHOR = "dummy-anchor-bl184-ap3b-http"
STDIO_ANCHOR = "dummy-anchor-bl184-ap3b-stdio"
ISSUER = "https://gepetto-test.cloudflareaccess.com"
AUDIENCE = "aud-bl184-ap3b-0123456789"
EMAIL = "owner@example.invalid"
SUB = "5a1c0d7e-4b19-4f0e-9c3a-ap3b-subject"
KID = "kid-ap3b"
HTTP_GRANTS = {"file_access": {"read": "session", "write": "confirmation"}}
STDIO_GRANTS = {"file_access": {"read": "auto", "write": "auto"}}
ACCEPT = "application/json, text/event-stream"

KEY = jwk.RSAKey.import_key(RSAKeyPair.generate().private_key.get_secret_value())


def jwks() -> dict:
    return {
        "keys": [
            {**KEY.as_dict(private=False), "kid": KID, "use": "sig", "alg": "RS256"}
        ]
    }


@dataclass(frozen=True)
class FromNow:
    """A claim ``seconds`` away from the token's own ``now``. Resolved when the
    token is built -- i.e. when the case executes -- never at collection."""

    seconds: int


def token(**overrides: Any) -> str:
    now = int(time.time())
    overrides = {
        name: now + value.seconds if isinstance(value, FromNow) else value
        for name, value in overrides.items()
    }
    claims = {
        "aud": [AUDIENCE],
        "email": EMAIL,
        "exp": now + 600,
        "iat": now,
        "nbf": now,
        "iss": ISSUER,
        "sub": SUB,
        "type": "app",
        **overrides,
    }
    header = {"alg": "RS256", "kid": KID, "typ": "JWT"}
    return jwt.encode(header, claims, KEY, algorithms=["RS256"])


def secrets(*tokens: str) -> list[str]:
    """Texts that must never reach a log line or stderr."""
    issuer_host = ISSUER.removeprefix("https://")
    return [ANCHOR, STDIO_ANCHOR, SUB, EMAIL, issuer_host, AUDIENCE, *tokens]


def rpc(method: str, params: dict | None = None, ident: int = 1) -> dict:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": ident, "method": method}
    if params is not None:
        body["params"] = params
    return body


INITIALIZE = rpc(
    "initialize",
    {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "grok-like-probe", "version": "0"},
    },
)


def headers(assertion: str | None) -> dict[str, str]:
    out = {"accept": ACCEPT, "content-type": "application/json"}
    if assertion is not None:
        out["cf-access-jwt-assertion"] = assertion
    return out


def tool_payload(response_json: dict) -> dict:
    """The adapter's JSON body inside a tools/call result."""
    result = response_json["result"]
    if result.get("structuredContent"):
        return result["structuredContent"]
    return json.loads(result["content"][0]["text"])


# ---------------------------------------------------------------------------
# World: one state root holding both stores, one instance dir
# ---------------------------------------------------------------------------


@dataclass
class World:
    root: Path
    instance: Path
    port: int

    @property
    def mk(self) -> Path:
        return self.root / "governance" / "governance.db"

    @property
    def access_dir(self) -> Path:
        return self.root / "access"

    @property
    def workspace(self) -> Path:
        return self.root / "workspace"

    def endpoint(self, **overrides: Any) -> dict[str, Any]:
        return {
            "host": "127.0.0.1",
            "port": self.port,
            "access_issuer": ISSUER,
            "access_audience": AUDIENCE,
            "principal_email": EMAIL,
            **overrides,
        }

    def write_config(self, **overrides: Any) -> None:
        (self.instance / MCP_HTTP_CONFIG_FILE).write_text(
            json.dumps(self.endpoint(**overrides)), encoding="utf-8"
        )

    def cfg(self) -> McpHttpEndpoint:
        return McpHttpEndpoint(**self.endpoint())


def build_world(base: Path, port: int = 18943) -> World:
    """Stores in the canonical layout of ``root`` (DbSpec-shaped), external_3
    as the HTTP slot and external_1 as the concurrent stdio client; ``root`` is also
    the instance's state root, so a stdio start on DbSpecs opens the same."""
    root, instance = base / "root", base / "instance"
    workspace = root / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "seed.txt").write_text("seed\n", encoding="utf-8")
    (root / "governance").mkdir()
    db = provision_test_governance_db(
        root / "governance",
        clients=[HTTP_CLIENT, STDIO_CLIENT],
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot=HTTP_CLIENT,
                display_name="Grok",
                workspace_root=str(workspace),
                grants=HTTP_GRANTS,
            ),
            SlotActivation(
                slot=STDIO_CLIENT,
                display_name="Claude",
                workspace_root=str(workspace),
                grants=STDIO_GRANTS,
            ),
        ],
    )
    seed_anchor_binding(db, HTTP_CLIENT, ANCHOR)
    seed_anchor_binding(db, STDIO_CLIENT, STDIO_ANCHOR)
    prepare_access_data_dir(root / "access")
    instance.mkdir()
    state = str(root).replace("\\", "/")
    (instance / "runtime.local.json").write_text(
        json.dumps({"paths": {"data_dir": state}}), encoding="utf-8"
    )
    world = World(root=root, instance=instance, port=port)
    world.write_config()
    return world


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    w = build_world(tmp_path)
    for name in ("OS_ORGANISM_ROOT", "ACCESS_CLIENT_ID", "ACCESS_ADAPTER_ANCHOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(w.instance))
    return w


class _ServeSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, McpHttpEndpoint]] = []

    def __call__(self, app, cfg) -> None:
        self.calls.append((app, cfg))


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> _ServeSpy:
    spy = _ServeSpy()
    monkeypatch.setattr(mcp_http_entry, "serve", spy)
    monkeypatch.setattr(
        mcp_http_entry.logging.config, "dictConfig", lambda config: None
    )
    return spy


def _candidate(world: World) -> list[str]:
    return ["--http", mcp_http_entry.CANDIDATE_FLAG, str(world.root)]


# ---------------------------------------------------------------------------
# Refusals before bind
# ---------------------------------------------------------------------------


def _junction(link: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        pytest.skip("directory junctions are Windows-only")
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def _escape_access(world: World, tmp: Path) -> None:
    outside = tmp / "outside_access"
    prepare_access_data_dir(outside)
    for item in world.access_dir.iterdir():
        item.unlink()
    world.access_dir.rmdir()
    _junction(world.access_dir, outside)


def _marker(directory: Path) -> None:
    (directory / PRODUCTIVE_MARKER_NAME).write_text(
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}),
        encoding="utf-8",
    )


# (id, argv builder, anchor, client_id, setup(world, tmp, monkeypatch), reason)
REFUSALS = [
    ("argv_unknown", lambda w: ["--http", "--bogus"], ANCHOR, None, None, "argv"),
    (
        "argv_flag_without_value",
        lambda w: ["--http", mcp_http_entry.CANDIDATE_FLAG],
        ANCHOR,
        None,
        None,
        "argv",
    ),
    ("client_id_external_2", _candidate, ANCHOR, "external_2", None, "client_id"),
    ("client_id_internal_0", _candidate, ANCHOR, "internal_0", None, "client_id"),
    ("anchor_unset", _candidate, None, None, None, "anchor"),
    ("anchor_empty", _candidate, "", None, None, "anchor"),
    ("anchor_blank", _candidate, "   ", None, None, "anchor"),
    (
        "config_missing",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: (w.instance / MCP_HTTP_CONFIG_FILE).unlink(),
        "config",
    ),
    (
        "config_invalid",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: w.write_config(host="localhost"),
        "config",
    ),
    (
        "policy_issuer_not_https",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: w.write_config(access_issuer="http://team.example"),
        "policy",
    ),
    (
        "fastmcp_debug",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: m.setattr(fastmcp.settings, "debug", True),
        "fastmcp_settings",
    ),
    ("mode_no_flag_in_dev_checkout", lambda w: ["--http"], ANCHOR, None, None, "mode"),
    (
        "mode_flag_in_release_root",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: m.setattr(
            mcp_http_entry, "dev_checkout_refusal", lambda: "a release root"
        ),
        "mode",
    ),
    (
        "candidate_relative",
        lambda w: ["--http", mcp_http_entry.CANDIDATE_FLAG, "relative/root"],
        ANCHOR,
        None,
        None,
        "candidate_root",
    ),
    (
        "candidate_absent",
        lambda w: ["--http", mcp_http_entry.CANDIDATE_FLAG, str(w.root / "absent")],
        ANCHOR,
        None,
        None,
        "candidate_root",
    ),
    (
        "candidate_partial_no_mk",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: w.mk.unlink(),
        "candidate_root",
    ),
    (
        "candidate_partial_no_access",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: (w.access_dir / "access.db").unlink(),
        "candidate_root",
    ),
    (
        "candidate_escapes_via_junction",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: _escape_access(w, t),
        "candidate_root",
    ),
    (
        "candidate_marked_productive",
        _candidate,
        ANCHOR,
        None,
        lambda w, t, m: _marker(w.root),
        "candidate_root",
    ),
    (
        "adapter_anchor_mismatch",
        _candidate,
        "dummy-wrong-anchor",
        None,
        None,
        "adapter",
    ),
]


@pytest.mark.parametrize(
    ("case", "argv", "anchor", "client_id", "setup", "reason"),
    REFUSALS,
    ids=[row[0] for row in REFUSALS],
)
def test_refused_before_bind(
    world: World,
    served: _ServeSpy,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case,
    argv,
    anchor,
    client_id,
    setup,
    reason,
) -> None:
    if setup is not None:
        setup(world, tmp_path, monkeypatch)
    code = mcp_http_entry.main(argv(world), anchor=anchor, client_id=client_id)
    err = capsys.readouterr()
    assert code == mcp_http_entry.REFUSAL_EXIT
    assert served.calls == []
    assert f"FATAL: MCP_HTTP_START_REFUSED[{reason}]: " in err.err
    assert err.out == ""
    for text in (ANCHOR, "dummy-wrong-anchor"):
        assert text not in err.err


def test_productive_instance_refused_in_candidate_mode(
    world: World, served: _ServeSpy, tmp_path: Path, monkeypatch, capsys
) -> None:
    """The configured instance's state root is productive: never a candidate."""
    productive = tmp_path / "productive_state"
    productive.mkdir()
    _marker(productive)
    state = str(productive).replace("\\", "/")
    (world.instance / "runtime.local.json").write_text(
        json.dumps({"paths": {"data_dir": state}}), encoding="utf-8"
    )
    monkeypatch.delitem(mcp_http_entry.resolve_state_root.__globals__["_CACHE"], None)
    code = mcp_http_entry.main(_candidate(world), anchor=ANCHOR, client_id=None)
    assert code == mcp_http_entry.REFUSAL_EXIT
    assert served.calls == []
    assert "MCP_HTTP_START_REFUSED[candidate_root]" in capsys.readouterr().err


@pytest.mark.parametrize("client_id", [None, HTTP_CLIENT])
def test_candidate_mode_serves_the_guard(
    world: World, served: _ServeSpy, client_id: str | None
) -> None:
    code = mcp_http_entry.main(_candidate(world), anchor=ANCHOR, client_id=client_id)
    assert code == 0
    ((app, cfg),) = served.calls
    assert isinstance(app, CloudflareMcpGuard)
    assert cfg == world.cfg()


def test_production_mode_uses_canonical_dbspecs(
    world: World, served: _ServeSpy, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict] = []

    def fake_app(cfg, **kwargs):
        seen.append(kwargs)
        return object()

    monkeypatch.setattr(mcp_http_entry, "is_production_root", lambda: True)
    monkeypatch.setattr(mcp_http_entry, "create_http_mcp_app", fake_app)
    assert mcp_http_entry.main(["--http"], anchor=ANCHOR, client_id=None) == 0
    assert seen == [
        {
            "anchor": ANCHOR,
            "mk_db_path": None,
            "data_dir": None,
            "jwks_http_client": None,
        }
    ]
    assert len(served.calls) == 1


def test_adapter_keeps_startup_maintenance_off(world: World, monkeypatch) -> None:
    seen: list[bool] = []
    real = mcp_adapter.AccessService

    def spy(*args, **kwargs):
        seen.append(kwargs["run_startup_maintenance"])
        return real(*args, **kwargs)

    monkeypatch.setattr(mcp_adapter, "AccessService", spy)
    mcp_http_entry.create_http_mcp_app(
        world.cfg(), anchor=ANCHOR, mk_db_path=world.mk, data_dir=world.access_dir
    )
    assert seen == [False]


def test_serve_passes_every_keyword(world: World, monkeypatch) -> None:
    calls: list[tuple[tuple, dict]] = []
    monkeypatch.setattr(
        mcp_http_entry.uvicorn, "run", lambda *a, **k: calls.append((a, k))
    )
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    sentinel = object()
    mcp_http_entry.serve(sentinel, world.cfg())
    ((args, kwargs),) = calls
    assert args == (sentinel,)
    assert kwargs == {
        "host": "127.0.0.1",
        "port": world.port,
        "workers": 1,
        "reload": False,
        "lifespan": "on",
        "interface": "asgi3",
        "http": "h11",
        "ws": "none",
        "log_config": mcp_http_entry.log_config(),
        "log_level": "info",
        "access_log": True,
        "proxy_headers": False,
        "server_header": False,
        "timeout_graceful_shutdown": mcp_http_entry.GRACEFUL_SHUTDOWN_SECONDS,
    }


def test_log_config_is_stderr_only() -> None:
    config = mcp_http_entry.log_config()
    assert config["disable_existing_loggers"] is False
    handlers = config["handlers"]
    assert handlers == {
        "stderr": {
            "class": "logging.StreamHandler",
            "formatter": "plain",
            "stream": "ext://sys.stderr",
        }
    }
    assert config["loggers"][mcp_http_entry.JWT_VERIFIER_LOGGER] == {"level": "ERROR"}
    raised = {
        name
        for name, spec in config["loggers"].items()
        if spec.get("level") not in (None, "INFO")
    }
    assert raised == {mcp_http_entry.JWT_VERIFIER_LOGGER}
    assert "bootstrap" not in json.dumps(config)


# ---------------------------------------------------------------------------
# App shape over the ASGI wire (lifespan driven through the guard)
# ---------------------------------------------------------------------------


class _Lifespan:
    """Drives the ASGI lifespan protocol through ``app`` (the guard)."""

    def __init__(self, app) -> None:
        self.app = app
        self.sent: list[str] = []
        self._inbox: asyncio.Queue = asyncio.Queue()

    async def __aenter__(self) -> "_Lifespan":
        async def receive():
            return await self._inbox.get()

        async def send(message):
            self.sent.append(message["type"])

        self._task = asyncio.create_task(
            self.app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send)
        )
        await self._inbox.put({"type": "lifespan.startup"})
        for _ in range(200):
            if self.sent:
                break
            await asyncio.sleep(0.01)
        assert self.sent == ["lifespan.startup.complete"]
        return self

    async def __aexit__(self, *exc) -> None:
        await self._inbox.put({"type": "lifespan.shutdown"})
        await asyncio.wait_for(self._task, 10)
        assert self.sent[-1] == "lifespan.shutdown.complete"


def _mock_jwks_client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json=jwks()))
    )


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.name} {record.getMessage()}")


@pytest.fixture
def capture_logs():
    """Everything the HTTP process would emit under ``log_config``: the
    ``os_organism`` and ``uvicorn`` handlers at INFO, FastMCP's own handlers (it
    does not propagate) at its configured level, the JWT verifier raised to
    ERROR, and root -- which has no handler there -- through Python's
    last-resort output, i.e. WARNING and up. Restored afterwards."""
    handler = _Capture()
    last_resort = _Capture()
    last_resort.setLevel(logging.WARNING)
    last_resort.lines = handler.lines
    root = logging.getLogger()
    configured = [logging.getLogger(n) for n in ("os_organism", "uvicorn")]
    fastmcp_logger = logging.getLogger("fastmcp")
    jwt_logger = logging.getLogger(mcp_http_entry.JWT_VERIFIER_LOGGER)
    saved = [(lg, lg.level, lg.propagate) for lg in (*configured, jwt_logger)]
    for lg in configured:
        lg.addHandler(handler)
        lg.setLevel(logging.INFO)
        lg.propagate = False
    fastmcp_logger.addHandler(handler)
    jwt_logger.setLevel(logging.ERROR)
    root.addHandler(last_resort)
    yield handler
    root.removeHandler(last_resort)
    fastmcp_logger.removeHandler(handler)
    for lg in configured:
        lg.removeHandler(handler)
    for lg, level, propagate in saved:
        lg.setLevel(level)
        lg.propagate = propagate


def _exchange(world: World, steps) -> list[httpx2.Response]:
    app = mcp_http_entry.create_http_mcp_app(
        world.cfg(),
        anchor=ANCHOR,
        mk_db_path=world.mk,
        data_dir=world.access_dir,
        jwks_http_client=_mock_jwks_client(),
    )

    async def run() -> list[httpx2.Response]:
        async with _Lifespan(app):
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(
                transport=transport, base_url="http://127.0.0.1"
            ) as client:
                return [await step(client) for step in steps]

    return asyncio.run(run())


def _post(body: dict, assertion: str | None, path: str = "/mcp"):
    async def step(client: httpx2.AsyncClient) -> httpx2.Response:
        return await client.post(path, json=body, headers=headers(assertion))

    return step


def _get(path: str, assertion: str | None):
    async def step(client: httpx2.AsyncClient) -> httpx2.Response:
        return await client.get(path, headers=headers(assertion))

    return step


def test_app_shape_over_the_wire(world: World, monkeypatch, capture_logs) -> None:
    monkeypatch.setattr(mcp_adapter.time, "sleep", lambda seconds: None)
    good = token()
    write = rpc(
        "tools/call",
        {"name": "access_write", "arguments": {"path": "new.txt", "content": "x\n"}},
        ident=3,
    )
    init, listed, called, get, health, anonymous = _exchange(
        world,
        [
            _post(INITIALIZE, good),
            _post(rpc("tools/list", {}, ident=2), good),
            _post(write, good),
            _get("/mcp", good),
            _get("/health", good),
            _post(INITIALIZE, None),
        ],
    )
    assert init.status_code == 200
    assert init.headers["content-type"].startswith("application/json")
    assert "mcp-session-id" not in init.headers
    assert init.json()["result"]["serverInfo"]["name"] == "Gepetto Access Service"

    assert listed.status_code == 200
    names = {t["name"] for t in listed.json()["result"]["tools"]}
    assert names == set(mcp_adapter.channel_tools())
    assert "mcp-session-id" not in listed.headers

    assert called.status_code == 200
    payload = tool_payload(called.json())
    assert payload["status"] == "pending_confirmation"
    assert payload["meta"]["request_id"].startswith("req_")
    assert not (world.workspace / "new.txt").exists()

    assert get.status_code == 405
    assert health.status_code == 404
    assert anonymous.status_code == 401

    joined = "\n".join(capture_logs.lines)
    for text in secrets(good):
        assert text not in joined


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": ["aud-someone-else"]},
        {"iss": "https://other-team.cloudflareaccess.com"},
        {"exp": FromNow(-60)},
        {"email": "intruder@example.invalid"},
    ],
    ids=["wrong_aud", "wrong_iss", "expired", "wrong_email"],
)
def test_rejections_leave_no_identifying_text(
    world: World, capture_logs, bad: dict
) -> None:
    bad_token = token(**bad)
    sent = jwt.decode(bad_token, KEY, algorithms=["RS256"]).claims
    (response,) = _exchange(world, [_post(INITIALIZE, bad_token)])
    assert response.status_code in (401, 403)
    joined = "\n".join(capture_logs.lines)
    assert "MCP HTTP guard refused" in joined
    for text in [*secrets(bad_token), *(str(sent[name]) for name in bad)]:
        assert text not in joined
