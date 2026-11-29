"""
HTTP adapter for Spark-based LLM filesystem access. Separate process,
shared config, own AccessService instance.

Security layers:
0. Host guard (``LocalHostGuard``): only the local names 127.0.0.1,
   localhost and [::1] reach the app (BL-194 B0-2b: DNS rebinding)
1. IP allowlist (exact match, no CIDR)
2. IP→client-id binding
3. Per-client governance: the M2 capability gate (identity, grants,
   sessions) composed over MKStore via OperationRouter.compose
4. Write confirmation (pending unless the client's write grant is auto)
"""

import json
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from Gepetto.config.loader import load_config
from Gepetto.M2.flow.operation_router import OperationRouter

from ..access_service import AccessService
from ..identity_resolver import ip_allowlisted
from ..observer_control_executor import ACTION_KINDS as OBSERVER_ACTION_KINDS
from ..observer_control_executor import ObserverControlExecutor
from .http_common import extract_and_validate_worker_self

# Note: check_actor_non_identity is imported directly by the M2/flow
# router that needs it; http_adapter does not call it.
from .http_endpoints_fileops import router as fileops_router
from .http_endpoints_ops_clients import router as ops_clients_router
from .http_endpoints_ops_observer import router as ops_observer_router
from .http_endpoints_ops_pending import router as ops_pending_router
from .http_endpoints_ops_sessions import router as ops_sessions_router

# ---------------------------------------------------------------------------
# Host guard (BL-194 B0-2b)
# ---------------------------------------------------------------------------

#: The only host names the Access app answers, compared case-insensitively
#: with the host part of ``Host`` (any port). Closed: no wildcard, no
#: suffix or substring match, nothing configurable widens it.
ALLOWED_HOST_NAMES: tuple[str, ...] = ("127.0.0.1", "localhost", "[::1]")

#: FastAPI TestClient's Host. Admitted only by the in-process test factory
#: ``create_app`` (which is never served on a socket), never by ``app``.
TEST_CLIENT_HOST = "testserver"

# One host: a bracketed IPv6 literal or a name without ':' / brackets, then an
# optional port of 1..5 digits. Anything else (an empty port, two colons, a
# bare IPv6) is malformed.
_HOST_HEADER = re.compile(r"(?P<name>\[[^\[\]]*\]|[^:\[\]]+)(?::(?P<port>[0-9]{1,5}))?")
_SHOWN_HOST_MAX = 255


def host_name(raw: str) -> str | None:
    """The lower-cased host part of one ``Host`` value, or ``None`` when the
    value is malformed (empty, bad port, unbracketed IPv6)."""
    match = _HOST_HEADER.fullmatch(raw)
    if match is None:
        return None
    port = match.group("port")
    if port is not None and not 0 < int(port) <= 65535:
        return None
    return match.group("name").lower()


class LocalHostGuard:
    """Outermost ASGI layer of the Access app: an HTTP request whose ``Host``
    is not exactly one of ``allowed`` (host part, case-insensitive, any port)
    is refused before any other layer runs -- a web page that rebinds its own
    name to 127.0.0.1 never reaches the identity check. A missing, repeated
    or malformed ``Host`` -> 400; a foreign name -> 421 (Misdirected Request).
    The body names the received host and ``ALLOWED_HOST_NAMES``.

    The names are fixed. ``test_host`` is the in-process test seam only
    (``create_app`` passes ``TEST_CLIENT_HOST``): admitted, never listed."""

    def __init__(self, app: Any, *, test_host: str | None = None) -> None:
        self.app = app
        self._names = frozenset(
            name.lower() for name in (*ALLOWED_HOST_NAMES, *((test_host,) if test_host else ())))

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        values = [v.decode("latin-1") for k, v in scope.get("headers", ()) if k == b"host"]
        raw = values[0] if len(values) == 1 else None
        name = host_name(raw) if raw is not None else None
        if name is not None and name in self._names:
            await self.app(scope, receive, send)
            return
        await self._refuse(send, raw, status=400 if name is None else 421)

    async def _refuse(self, send: Any, raw: str | None, *, status: int) -> None:
        body = json.dumps({
            "status": "denied",
            "reason": "host_not_allowed" if status == 421 else "host_invalid",
            "host": raw[:_SHOWN_HOST_MAX] if raw is not None else None,
            "allowed_hosts": list(ALLOWED_HOST_NAMES),
        }).encode("utf-8")
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]})
        await send({"type": "http.response.body", "body": body})


def _access_bind() -> tuple[str, int]:
    """Access host/port from the canonical Gepetto config loader.

    runtime.json ``services.access`` is the sole network-topology truth; the
    loader applies runtime.local.json and the GEPETTO_ACCESS_HOST /
    GEPETTO_ACCESS_PORT ENV overrides. Resolved here once so no caller parses a
    second copy or restates a literal.
    """
    access = load_config().services.access
    return access.host, access.port


@asynccontextmanager
async def lifespan(app: FastAPI):
    config_path = Path(__file__).parent.parent / "config"
    app.state.access_service = AccessService(
        config_path,
        run_startup_maintenance=True,
    )
    # One OperationRouter per adapter process, sharing the AccessService's
    # file_ops + confirmation_hub. The HTTP lifecycle is static: the router
    # is built once and never rebuilt (no runtime config reload).
    _svc = app.state.access_service
    # BL-165 AP-3: the AccessService holds the populated executor registry;
    # OperationRouter.compose builds the capability gate over its stores and
    # binds it to the Hub (one AC7 diagnostic).
    app.state.executor_registry = _svc.executor_registry
    app.state.operation_router = compose_http_router(_svc)
    
    host, port = _access_bind()
    print("Access Service HTTP Adapter starting...")
    print(f"  Listening: {host}:{port}")
    print("  IP allowlist: governance.db client_bindings (BL-062 AP-4)")
    
    _register_ops_routes()
    
    yield

    print("HTTP Adapter shutting down...")


app = FastAPI(
    title="Gepetto Access Service HTTP API",
    version="1.0.0",
    lifespan=lifespan
)

app.include_router(fileops_router)
app.include_router(ops_pending_router)
app.include_router(ops_sessions_router)
app.include_router(ops_clients_router)
app.include_router(ops_observer_router)


@app.middleware("http")
async def ip_allowlist_middleware(request: Request, call_next):
    """Layer 1: coarse IP pre-filter from client_bindings; Layer 2
    (resolve_identity) then checks the claimed client_id precisely. No cache.
    Uses request.client.host (direct LAN); add X-Forwarded-For if a proxy is added.
    """
    if request.url.path == "/health":
        return await call_next(request)

    # `request.client` is `Address | None` -- a peer Starlette could not resolve
    # denies here rather than reaching `ip_allowlisted`, whose `client_ip` is
    # `str`. Fail-closed: an unidentifiable peer cannot be on the allowlist.
    client_ip = getattr(request.client, "host", None)
    if client_ip is None:
        return JSONResponse(
            status_code=403,
            content={"status": "denied", "reason": "client address unavailable"}
        )
    mk_store = request.app.state.access_service.mk_store

    if not ip_allowlisted(mk_store, client_ip):
        return JSONResponse(
            status_code=403,
            content={
                "status": "denied",
                "reason": f"IP {client_ip} not in allowlist"
            }
        )

    request.state.client_ip = client_ip
    return await call_next(request)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Add request ID for audit correlation."""
    request.state.request_id = f"http_{uuid.uuid4().hex[:8]}"
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


# Added last, so it is the outermost layer: nothing runs for a foreign Host.
app.add_middleware(LocalHostGuard)


def _worker_self_workspace_root(request: Request) -> str | None:
    """The CALLER'S OWN governance workspace root, or None if it cannot claim one.

    /health stays unauthenticated and its anonymous body is unchanged — this
    key appears only for a caller that authenticates as itself through the
    worker-self gate (header -> IP binding -> worker_authorized), the same gate
    /ops/sessions/self/poll uses. 'self' is structural: the root is read for the
    *authenticated* client_id, never for a wire-supplied target, so there is
    nothing to spoof and no roster is exposed.

    Fail-soft by design: a denial returns None rather than a non-200. /health is
    a liveness probe first, and a bad or absent client header must not make S1
    look unhealthy to M2 or to the workbench.

    Consumer: S5 preflight (``preflight.check_s1_health``) lifts this to inject
    the workspace-root line at task start. MK governance stays the single
    source — the value is read per request, never cached or mirrored.
    """
    if not (
        request.headers.get("X-Access-Client-Id")
        or request.headers.get("X-Client-Id")
    ):
        return None

    # The IP-allowlist middleware skips /health, so the peer host that
    # validate_client_id_for_ip reads is set here exactly as the middleware sets
    # it. Only the coarse pre-filter is skipped; Layer 2 (resolve_identity)
    # still runs and is the strictly stronger check.
    peer = getattr(request.client, "host", None)
    if peer is None:
        return None
    request.state.client_ip = peer

    client_id, error_resp = extract_and_validate_worker_self(request)
    if error_resp is not None:
        return None

    client = request.app.state.operation_router.identity(client_id)
    return getattr(client, "workspace_root", None)


@app.get("/health")
async def health(request: Request):
    # Allowlist is governance.db client_bindings (the durable SoT).
    mk_store = request.app.state.access_service.mk_store
    ip_allowlist_count = sum(
        1 for b in mk_store.list_all_active_bindings()
        if b.binding_kind == "ip_allowlist"
    )
    payload = {
        "status": "healthy",
        "service": "Gepetto Access Service",
        "version": "1.0.0",
        # Constant by construction: this handler only answers when the HTTP
        # adapter is serving. Previously read from service.yaml http.enabled,
        # whose only production value was true. Payload contract unchanged.
        "http_enabled": True,
        "ip_allowlist_count": ip_allowlist_count,
    }
    # Present ONLY for an authenticated worker-self caller; absent otherwise,
    # so the anonymous health body is byte-identical to before.
    workspace_root = _worker_self_workspace_root(request)
    if workspace_root is not None:
        payload["workspace_root"] = workspace_root
    return payload



def _register_ops_routes():
    """Emit the startup log line for Ops endpoints.

    Ops routes are mounted unconditionally at app construction, which is what
    production has always done -- the retired service.yaml http.ops.enabled flag
    only ever gated this log line and the create_app test path. Authorization is
    unaffected: it is enforced per-request from governance.db.
    """
    print("  Ops endpoints: ENABLED")


def compose_http_router(
    svc: AccessService, observer_executor: ObserverControlExecutor | None = None
) -> OperationRouter:
    """The HTTP composition: the file actions plus
    the ``observer_control`` cluster. Its executor (bound to this instance's
    Caddy port from the typed config) and its kinds exist only here -- the MCP
    composition gets neither, so no MCP or worker path can route the actions.
    ``observer_executor`` is a test seam; production passes none."""
    if observer_executor is None:
        observer_executor = ObserverControlExecutor(load_config().services.caddy.port)
    svc.executor_registry.register(observer_executor)
    return OperationRouter.compose(svc, channel="http", extra_action_kinds=OBSERVER_ACTION_KINDS)


def create_app(
    config_dir: Path | None = None,
    mk_db_path: Path | None = None,
    *,
    data_dir: Path | None = None,
    observer_executor: ObserverControlExecutor | None = None,
) -> FastAPI:
    """Factory for testable app instances — injects a custom config dir.

    Production uses the global ``app``; tests use this. ``mk_db_path``: if
    None, AccessService resolves the governance DbSpec default; tests pass an
    ephemeral governance.db from
    ``Gepetto.MK.governance.testing.make_test_governance_db``. ``data_dir``:
    the access data directory (access.db + pending_payloads); if None,
    AccessService resolves the access DbSpec's directory on the state root --
    a test with a tmp ``config_dir`` must pass it too.

    State is set synchronously (not in lifespan) so middleware can access
    app.state immediately.
    """
    if config_dir:
        actual_config_path = Path(config_dir)
    else:
        actual_config_path = Path(__file__).parent.parent / "config"
    
    # Create app WITHOUT lifespan (state set synchronously below)
    new_app = FastAPI(
        title="Gepetto Access Service HTTP API",
        version="1.0.0"
    )
    
    # Set state SYNCHRONOUSLY - critical for middleware access!
    new_app.state.access_service = AccessService(
        actual_config_path,
        mk_db_path=mk_db_path,
        data_dir=data_dir,
        run_startup_maintenance=True,
    )
    # OperationRouter built synchronously alongside the
    # service (same static-lifecycle rationale as the lifespan path).
    _svc = new_app.state.access_service
    new_app.state.executor_registry = _svc.executor_registry
    new_app.state.operation_router = compose_http_router(_svc, observer_executor)
    
    # Same middleware as global app (Layer 1 allowlist from governance.db, no cache).
    @new_app.middleware("http")
    async def _ip_allowlist(request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        client_ip = getattr(request.client, "host", None)
        if client_ip is None:
            return JSONResponse(
                status_code=403,
                content={"status": "denied", "reason": "client address unavailable"}
            )
        mk_store = request.app.state.access_service.mk_store
        if not ip_allowlisted(mk_store, client_ip):
            return JSONResponse(
                status_code=403,
                content={"status": "denied", "reason": f"IP {client_ip} not in allowlist"}
            )
        request.state.client_ip = client_ip
        return await call_next(request)
    
    @new_app.middleware("http")
    async def _request_id(request: Request, call_next):
        request.state.request_id = f"http_{uuid.uuid4().hex[:8]}"
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response
    
    # The production guard plus the TestClient's own host: this factory is
    # the in-process test path and is never served on a socket.
    new_app.add_middleware(LocalHostGuard, test_host=TEST_CLIENT_HOST)

    new_app.get("/health")(health)
    new_app.include_router(fileops_router)

    # Same unconditional mount as the production ``app`` above.
    new_app.include_router(ops_pending_router)
    new_app.include_router(ops_sessions_router)
    new_app.include_router(ops_clients_router)
    new_app.include_router(ops_observer_router)
    _register_ops_routes()
    
    return new_app


def main():
    host, port = _access_bind()

    uvicorn.run(
        app,
        host=host,
        port=port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
