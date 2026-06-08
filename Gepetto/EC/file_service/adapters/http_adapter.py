# ---
# Header_Standard: "V1.4"
# Title: "Access Service HTTP Adapter"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpAdapter"
# FilePath: "Gepetto/EC/file_service/adapters/http_adapter.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   HTTP adapter for Spark-based LLM access to filesystem.
#   IP allowlist + client-ID binding, all writes pending.
# Version: "1.0.0"
# DocID: "c3d4e5f6a78901234567890abcdef456"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.AccessService"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:uvicorn@0.24.0"
#   - "pip:pyyaml@6.0.1"
# ---

"""
HTTP adapter for Spark-based LLM filesystem access. Separate process,
shared config, own AccessService instance.

Security layers:
1. IP allowlist (exact match, no CIDR)
2. IP→client-id binding
3. Per-client governance via MKStore (workspace_root + auto-approve)
4. Write confirmation (pending unless write_auto_approve)
"""

from fastapi import FastAPI, Request, Depends
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import uvicorn
import uuid
from pathlib import Path

# Same-domain imports: EC/file_service
from ..access_service import AccessService

# Cross-domain import: M2 routing node
from Gepetto.M2.flow.operation_router import OperationRouter

# Local adapter imports
from .http_deps import get_config
# Note: check_actor_non_identity is imported directly by the M2/flow
# router that needs it; http_adapter does not call it.
from .http_endpoints_fileops import router as fileops_router
from .http_endpoints_ops_clients import router as ops_clients_router
from .http_endpoints_ops_pending import router as ops_pending_router
from .http_endpoints_ops_sessions import router as ops_sessions_router


# ============================================
# Lifespan (Config via app.state)
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize service on startup, cleanup on shutdown."""
    # Startup
    config_path = Path(__file__).parent.parent / "config"
    app.state.access_service = AccessService(
        config_path,
        run_startup_maintenance=True,
    )
    # Use raw service_config dict, not the Config object!
    app.state.config = app.state.access_service.service_config

    # One OperationRouter per adapter process, sharing the AccessService's
    # file_ops + confirmation_hub. The HTTP lifecycle is static: the router
    # is built once and never rebuilt (no runtime config reload).
    _svc = app.state.access_service
    app.state.operation_router = OperationRouter(
        access_service=_svc,
        file_ops=_svc.file_ops,
        confirmation_hub=_svc.confirmation_hub,
        write_executor=_svc.write_executor,
    )
    
    host = app.state.config["http"]["host"]
    port = app.state.config["http"]["port"]
    allowed_ips = app.state.config["http"]["allowed_ips"]
    
    print(f"Access Service HTTP Adapter starting...")
    print(f"  Listening: {host}:{port}")
    print(f"  Allowed IPs: {allowed_ips}")
    
    _register_ops_routes(app)
    
    yield
    
    # Shutdown
    print("HTTP Adapter shutting down...")


app = FastAPI(
    title="Gepetto Access Service HTTP API",
    version="1.0.0",
    lifespan=lifespan
)

# ============================================
# Include Routers
# ============================================

# FileOps router (/access_*)
app.include_router(fileops_router)

# Ops Pending router (/ops/pending/*)
app.include_router(ops_pending_router)

# Ops Sessions router (/ops/sessions/*)
app.include_router(ops_sessions_router)

# Ops Clients router (/ops/clients/*)
app.include_router(ops_clients_router)

# ============================================
# Middleware
# ============================================

@app.middleware("http")
async def ip_allowlist_middleware(request: Request, call_next):
    """Layer 1: block non-allowlisted IPs (exact match, no CIDR).

    Uses request.client.host (direct LAN, no proxy); add X-Forwarded-For
    handling if a proxy is introduced.
    """
    # Health endpoint always allowed (for monitoring)
    if request.url.path == "/health":
        return await call_next(request)
    
    client_ip = request.client.host
    config = request.app.state.config
    allowed_ips = config["http"]["allowed_ips"]
    
    if client_ip not in allowed_ips:
        return JSONResponse(
            status_code=403,
            content={
                "status": "denied",
                "reason": f"IP {client_ip} not in allowlist"
            }
        )
    
    # Store client_ip for later use
    request.state.client_ip = client_ip
    return await call_next(request)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Add request ID for audit correlation."""
    request.state.request_id = f"http_{uuid.uuid4().hex[:8]}"
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


# ============================================
# Endpoints: Health & Config
# ============================================

@app.get("/health")
async def health(
    request: Request,
    config: dict = Depends(get_config)
):
    """Health check with config sanity info."""
    return {
        "status": "healthy",
        "service": "Gepetto Access Service",
        "version": "1.0.0",
        "http_enabled": config["http"]["enabled"],
        "ip_allowlist_count": len(config["http"]["allowed_ips"]),
    }



# ============================================
# Ops Routes Registration
# ============================================

def _register_ops_routes(app_instance: FastAPI):
    """Emit the startup ENABLED/DISABLED log line for Ops endpoints."""
    config = app_instance.state.config
    ops_enabled = config.get('http', {}).get('ops', {}).get('enabled', False)
    
    if not ops_enabled:
        print("  Ops endpoints: DISABLED (routes not mounted)")
        return
    
    print("  Ops endpoints: ENABLED")


# ============================================
# Factory for Testing
# ============================================

def create_app(
    config_dir: Path = None,
    mk_db_path: Path = None,
) -> FastAPI:
    """Factory for testable app instances — injects a custom config dir.

    Production uses the global ``app``; tests use this. ``mk_db_path``: if
    None, AccessService resolves the repo-relative default; tests pass an
    ephemeral governance.db from
    ``Gepetto.MK.governance.testing.make_test_governance_db``.

    State is set synchronously (not in lifespan) so middleware can access
    app.state immediately.
    """
    # Determine config path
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
        run_startup_maintenance=True,
    )
    new_app.state.config = new_app.state.access_service.service_config

    # OperationRouter built synchronously alongside the
    # service (same static-lifecycle rationale as the lifespan path).
    _svc = new_app.state.access_service
    new_app.state.operation_router = OperationRouter(
        access_service=_svc,
        file_ops=_svc.file_ops,
        confirmation_hub=_svc.confirmation_hub,
        write_executor=_svc.write_executor,
    )
    
    # Register middleware (same logic as global app)
    @new_app.middleware("http")
    async def _ip_allowlist(request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        client_ip = request.client.host
        config = request.app.state.config
        allowed_ips = config["http"]["allowed_ips"]
        if client_ip not in allowed_ips:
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
    
    # Register endpoints
    new_app.get("/health")(health)
    # Include routers (same as global app)
    new_app.include_router(fileops_router)
    
    # Register Ops routes conditionally
    ops_enabled = new_app.state.config.get('http', {}).get('ops', {}).get('enabled', False)
    if ops_enabled:
        new_app.include_router(ops_pending_router)
        new_app.include_router(ops_sessions_router)
        new_app.include_router(ops_clients_router)
    _register_ops_routes(new_app)
    
    return new_app


# ============================================
# Main
# ============================================

def main():
    """Run HTTP adapter as standalone process."""
    import yaml
    
    # Load config to get host/port
    config_path = Path(__file__).parent.parent / "config" / "service.yaml"
    with open(config_path) as f:
        config = yaml.safe_load(f)
    
    host = config["http"]["host"]
    port = config["http"]["port"]
    
    # Run with uvicorn (direct app object for script execution)
    uvicorn.run(
        app,
        host=host,
        port=port,
        reload=False,
        log_level="info"
    )


if __name__ == "__main__":
    main()
