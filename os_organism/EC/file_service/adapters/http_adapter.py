"""
HTTP adapter for Spark-based LLM filesystem access. Separate process,
shared config, own AccessService instance.

Security layers:
0. Host guard (``LocalHostGuard`` from ``os_organism.EC.contracts.local_host``,
   shared by every service): only the local names 127.0.0.1, localhost and
   [::1] reach the app (BL-194 B0-2: DNS rebinding)
1. IP allowlist (exact match, no CIDR)
2. IP→client-id binding
3. Per-client governance: the M2 capability gate (identity, grants,
   sessions) composed over MKStore via OperationRouter.compose
4. Write confirmation (pending unless the client's write grant is auto)
"""

import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from os_organism.config.loader import load_config
from os_organism.EC.contracts.local_host import TEST_CLIENT_HOST, LocalHostGuard
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.persistence.state_root import release_label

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


def _access_bind() -> tuple[str, int]:
    """Access host/port from the canonical Os config loader.

    runtime.json ``services.access`` is the sole network-topology truth; the
    loader applies runtime.local.json and the OS_ORGANISM_ACCESS_HOST /
    OS_ORGANISM_ACCESS_PORT ENV overrides. Resolved here once so no caller parses a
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
    title="Os Access Service HTTP API",
    version=release_label(),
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
        "service": "Os Access Service",
        # The serving app's own-release label (``state_root.release_label``).
        "version": request.app.version,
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
    ``os_organism.MK.governance.testing.make_test_governance_db``. ``data_dir``:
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
        title="Os Access Service HTTP API",
        version=release_label(),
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
