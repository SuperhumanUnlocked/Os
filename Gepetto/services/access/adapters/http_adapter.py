# ---
# Header_Standard: "V1.4"
# Title: "Access Service HTTP Adapter"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpAdapter"
# FilePath: "Gepetto/services/access/adapters/http_adapter.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   HTTP adapter for Spark-based LLM access to filesystem.
#   IP allowlist + client-ID binding, all writes pending.
# Version: "1.0.0"
# DocID: "c3d4e5f6a78901234567890abcdef456"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access"
#   - "Gepetto.Services.Access.ConfirmationHub"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:uvicorn@0.24.0"
#   - "pip:pyyaml@6.0.1"
# ---

"""
HTTP Adapter for Access Service

Provides HTTP API for Spark-based LLM access to the filesystem.
Runs as separate process with shared config and separate service instance.

Security Layers:
1. IP Allowlist (exact match)
2. IP→Client-ID Binding
3. Zone-based Policy Enforcement
4. Write Confirmation (ALWAYS pending)

Key Design Decisions (from ChatGPT Review):
- Config via app.state + startup event (not global)
- IP allowlist: exact match only (no CIDR in v1)
- IP→client_id binding enforced
- Adapter logic inline (like MCP), no imaginary handlers
- request_id + client_ip in all audit entries
- Header-first identity (X-Access-Client-Id primary, body fallback)
"""

from fastapi import FastAPI, Request, Depends
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
import uvicorn
import uuid
from pathlib import Path
from typing import Optional
from pydantic import BaseModel

# Import with flexible package/script handling (same as MCP adapter)
try:
    from ..access_service import AccessService
    from ..file_ops import FileOperations, ClientLimits, PathValidationError
    from ..policy_engine import PolicyEngine
    from ..confirmation_hub import ConfirmationHub
    from ..audit_logger import AuditLogger
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from access_service import AccessService
    from file_ops import FileOperations, ClientLimits, PathValidationError
    from policy_engine import PolicyEngine
    from confirmation_hub import ConfirmationHub
    from audit_logger import AuditLogger

# Import dependency injection helpers
try:
    from .http_deps import get_access_service, get_config, get_confirmation_hub, get_audit_logger
    from .http_common import (
        extract_client_id, 
        validate_client_id_for_ip, 
        decision_to_http,
        normalize_path,
        extract_and_validate_ops_client,
        check_ops_visibility,
        check_ops_authorization
    )
    from .http_endpoints_fileops import router as fileops_router
    from .http_endpoints_ops_pending import router as ops_pending_router
except ImportError:
    # If running as script, deps must be in same directory
    from http_deps import get_access_service, get_config, get_confirmation_hub, get_audit_logger
    from http_common import (
        extract_client_id, 
        validate_client_id_for_ip, 
        decision_to_http,
        normalize_path,
        extract_and_validate_ops_client,
        check_ops_visibility,
        check_ops_authorization
    )
    from http_endpoints_fileops import router as fileops_router
    from http_endpoints_ops_pending import router as ops_pending_router


# ============================================
# Lifespan (Config via app.state)
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize service on startup, cleanup on shutdown."""
    # Startup
    config_path = Path(__file__).parent.parent / "config"
    app.state.access_service = AccessService(config_path)
    # Use raw service_config dict, not the Config object!
    app.state.config = app.state.access_service.service_config
    
    host = app.state.config["http"]["host"]
    port = app.state.config["http"]["port"]
    allowed_ips = app.state.config["http"]["allowed_ips"]
    
    print(f"Access Service HTTP Adapter starting...")
    print(f"  Listening: {host}:{port}")
    print(f"  Allowed IPs: {allowed_ips}")
    print(f"  Workspace: {app.state.config['workspace']['root']}")
    
    # Register Ops routes conditionally (Phase 2.6 - WP-C1)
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

# FileOps router (/fs/*)
app.include_router(fileops_router)

# Ops Pending router (/ops/pending/*)
app.include_router(ops_pending_router)

# ============================================
# UI Static Files Mount (Phase 2.6 - WP-C)
# ============================================

# Resolve UI directory robustly (ChatGPT-approved pattern)
# From: Gepetto/services/access/adapters/http_adapter.py
# To:   Gepetto/System/ui
ui_dir = Path(__file__).resolve()
repo_root = ui_dir.parents[3]  # adapters/ -> access/ -> services/ -> Gepetto/
ui_path = repo_root / "System" / "ui"

# Fail loud if UI path doesn't exist (ChatGPT: no silent failures!)
if not ui_path.exists():
    raise RuntimeError(
        f"UI path not found: {ui_path}\n"
        f"Expected structure: Gepetto/System/ui\n"
        f"Resolved from: {ui_dir}"
    )

print(f"  UI mount: {ui_path}")
app.mount("/ui", StaticFiles(directory=str(ui_path), html=True), name="ui")

# Root redirect (convenience - optional but nice)
@app.get("/")
async def root_redirect():
    """Redirect root to UI (convenience)."""
    return RedirectResponse(url="/ui/")


# ============================================
# Middleware
# ============================================

@app.middleware("http")
async def ip_allowlist_middleware(request: Request, call_next):
    """
    Layer 1: Block requests from non-whitelisted IPs.
    Uses exact string matching (no CIDR in v1).
    
    NOTE: IP allowlist uses request.client.host (direct LAN, no proxy).
    If proxy/forwarding needed later: implement X-Forwarded-For logic.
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
    """Health check with config sanity info (using Depends)."""
    return {
        "status": "healthy",
        "service": "Gepetto Access Service",
        "version": "1.0.0",
        "http_enabled": config["http"]["enabled"],
        "ip_allowlist_count": len(config["http"]["allowed_ips"]),
        "workspace_configured": bool(config["workspace"]["root"])
    }


@app.get("/config/workspace")
async def get_workspace(request: Request):
    """
    Return current workspace root.
    NOTE: Does NOT expose allowed_roots (security).
    """
    config = request.app.state.config
    return {
        "status": "success",
        "workspace_root": config["workspace"]["root"]
        # allowed_roots intentionally NOT exposed
    }


# ============================================
# Ops Routes Registration (Phase 2.6)
# ============================================

def _register_ops_routes(app_instance: FastAPI):
    """
    Register Ops routes conditionally (only if enabled).
    
    If ops.enabled is false, routes are NOT mounted (clean 404).
    Note: /ops/pending/* is now handled by ops_pending_router (included above).
    """
    config = app_instance.state.config
    ops_enabled = config.get('http', {}).get('ops', {}).get('enabled', False)
    
    if not ops_enabled:
        print("  Ops endpoints: DISABLED (routes not mounted)")
        return
    
    print("  Ops endpoints: ENABLED")
    
    # Mount workspace endpoints (WP-2.7.2)
    app_instance.add_api_route("/ops/workspace/current", ops_get_workspace_current, methods=["GET"])
    app_instance.add_api_route("/ops/workspace/set", ops_set_workspace_root, methods=["POST"])
    
    # Mount sessions endpoints (WP-2.7.2)
    app_instance.add_api_route("/ops/sessions/list", ops_get_sessions_list, methods=["GET"])
    app_instance.add_api_route("/ops/sessions/revoke", ops_revoke_session, methods=["POST"])
    
    # Mount audit endpoint (stub)
    app_instance.add_api_route("/ops/audit", ops_get_audit, methods=["GET"])


# ============================================
# Workspace Ops Endpoints (WP-2.7.2)
# ============================================

async def ops_get_workspace_current(request: Request):
    """
    Get current workspace root.
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Read-only operation
    
    Returns:
        200: {"workspace_root": "D:\\ai"}
        400: Missing client_id
        403: IP not allowed or client_id binding failed
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_get_workspace",
            path="/ops/workspace/current",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Get current workspace root
    svc = request.app.state.access_service
    workspace_root = str(svc.workspace_root)
    
    # Audit
    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_workspace",
        path="/ops/workspace/current",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id
    )
    
    return JSONResponse({
        "status": "success",
        "workspace_root": workspace_root
    })


class SetWorkspaceRequest(BaseModel):
    """Request body for /ops/workspace/set"""
    workspace_root: str


async def ops_set_workspace_root(req: SetWorkspaceRequest, request: Request):
    """
    Set new workspace root (hot reload with session revocation).
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Authorization check (approve_client_ids)
    - Destructive operation (revokes all sessions!)
    
    Body:
        {"workspace_root": "D:\\ai\\Gepetto"}
    
    Returns:
        200: {"status": "ok", "workspace_root": "...", "sessions_revoked": 2}
        400: Invalid path or missing client_id
        403: Not authorized
        500: Operation failed
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can change workspace)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to change workspace root"},
            status_code=403
        )
    
    # Apply workspace root change
    svc = request.app.state.access_service
    
    try:
        result = svc.apply_workspace_root_change(req.workspace_root)
        
        # Audit: success
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="success",
            client_ip=client_ip,
            correlation_id=correlation_id,
            new_root=result['new_root'],
            sessions_revoked=result['sessions_revoked']
        )
        
        return JSONResponse(result)
    
    except ValueError as e:
        # Validation error (path invalid)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="validation_error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            error=str(e)
        )
        return JSONResponse(
            {"status": "error", "error": "ValidationError", "message": str(e)},
            status_code=400
        )
    
    except Exception as e:
        # Operation failed
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_set_workspace",
            path="/ops/workspace/set",
            result="error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            error=str(e)
        )
        return JSONResponse(
            {"status": "error", "error": type(e).__name__, "message": str(e)},
            status_code=500
        )


# ============================================
# Sessions Ops Endpoints (WP-2.7.2)
# ============================================

async def ops_get_sessions_list(request: Request):
    """
    List all active sessions.
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Read-only operation
    
    Returns:
        200: {"sessions": [{...}, {...}]}
        400: Missing client_id
        403: IP not allowed or client_id binding failed
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_get_sessions",
            path="/ops/sessions/list",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Get active sessions
    svc = request.app.state.access_service
    sessions = svc.session_manager.list_active_sessions()
    
    # Audit
    audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_sessions",
        path="/ops/sessions/list",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        count=len(sessions)
    )
    
    return JSONResponse({
        "status": "success",
        "sessions": sessions
    })


class RevokeSessionRequest(BaseModel):
    """Request body for /ops/sessions/revoke"""
    client_id: str


async def ops_revoke_session(req: RevokeSessionRequest, request: Request):
    """
    Revoke session for a client (idempotent).
    
    Security:
    - Requires valid client_id (header)
    - IP binding validated
    - Authorization check (approve_client_ids)
    - Idempotent (returns false if session doesn't exist)
    
    Body:
        {"client_id": "claude_desktop"}
    
    Returns:
        200: {"status": "ok", "revoked": true/false}
        400: Missing client_id
        403: Not authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id (the one performing the action)
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_revoke_session",
            path="/ops/sessions/revoke",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can revoke sessions)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if calling_client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_revoke_session",
            path="/ops/sessions/revoke",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to revoke sessions"},
            status_code=403
        )
    
    # Revoke session (idempotent)
    svc = request.app.state.access_service
    revoked = svc.session_manager.terminate_session(req.client_id)
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_revoke_session",
        path="/ops/sessions/revoke",
        result="success" if revoked else "not_found",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=req.client_id,
        revoked=revoked
    )
    
    return JSONResponse({
        "status": "ok",
        "revoked": revoked
    })


# ============================================
# Session Request Ops Endpoints (WP-2.7.3)
# ============================================

@app.get("/ops/sessions/requests")
async def ops_list_session_requests(request: Request):
    """
    List pending session requests.
    
    Requires:
    - Client must be in visible_client_ids
    
    Returns:
        200: {"status": "success", "count": N, "requests": [...]}
        403: Not authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate client_id
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_list_session_requests",
            path="/ops/sessions/requests",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Get pending requests
    svc = request.app.state.access_service
    requests = svc.session_request_store.list_pending()
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_list_session_requests",
        path="/ops/sessions/requests",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        count=len(requests)
    )
    
    return JSONResponse({
        "status": "success",
        "count": len(requests),
        "requests": [r.to_dict() for r in requests]
    })


@app.post("/ops/sessions/requests/approve")
async def ops_approve_session_request(req: dict, request: Request):
    """
    Approve session request → create active session.
    
    Requires:
    - Client must be in approve_client_ids
    
    Body:
        {"target_client_id": "claude_desktop"}
    
    Returns:
        200: {"status": "ok", "approved": true, "session": {...}}
        400: Missing target_client_id or invalid request
        403: Not authorized
        404: Request not found
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate calling client
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_approve_session_request",
            path="/ops/sessions/requests/approve",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can approve)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if calling_client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_approve_session_request",
            path="/ops/sessions/requests/approve",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to approve session requests"},
            status_code=403
        )
    
    # Extract target_client_id from body
    if isinstance(req, dict):
        target_client_id = req.get('target_client_id')
    else:
        target_client_id = None
    
    if not target_client_id:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    
    # Approve request (removes from store)
    svc = request.app.state.access_service
    session_req = svc.session_request_store.approve(target_client_id)
    
    if not session_req:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_approve_session_request",
            path="/ops/sessions/requests/approve",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
            target_client_id=target_client_id
        )
        return JSONResponse(
            {"status": "error", "error": "NotFound",
             "message": f"Session request not found for client: {target_client_id}"},
            status_code=404
        )
    
    # Create ACTIVE session (WP-2.7: with root_revision)
    current_revision = svc.session_store.get_current_root_revision()
    session_id = svc.session_manager.create_session(target_client_id, current_revision)
    session = svc.session_manager.store.get(target_client_id)
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_approve_session_request",
        path="/ops/sessions/requests/approve",
        result="success",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=target_client_id,
        session_id=session_id
    )
    
    return JSONResponse({
        "status": "ok",
        "approved": True,
        "client_id": target_client_id,
        "session": session.to_dict() if session else None
    })


@app.post("/ops/sessions/requests/deny")
async def ops_deny_session_request(req: dict, request: Request):
    """
    Deny session request → cleanup without creating session.
    
    Requires:
    - Client must be in approve_client_ids
    
    Body:
        {"target_client_id": "claude_desktop"}
    
    Returns:
        200: {"status": "ok", "denied": true}
        400: Missing target_client_id
        403: Not authorized
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Extract & validate calling client
    calling_client_id, error_resp = extract_and_validate_ops_client(request)
    if error_resp:
        audit_logger.log_with_context(
            client_id=calling_client_id or "unknown",
            action="ops_deny_session_request",
            path="/ops/sessions/requests/deny",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return error_resp
    
    # Authorization check (only approve_client_ids can deny)
    config = request.app.state.config
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    if calling_client_id not in approve_client_ids:
        audit_logger.log_with_context(
            client_id=calling_client_id,
            action="ops_deny_session_request",
            path="/ops/sessions/requests/deny",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id
        )
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to deny session requests"},
            status_code=403
        )
    
    # Extract target_client_id from body
    if isinstance(req, dict):
        target_client_id = req.get('target_client_id')
    else:
        target_client_id = None
    
    if not target_client_id:
        return JSONResponse(
            {"status": "error", "error": "BadRequest",
             "message": "Missing 'target_client_id' in request body"},
            status_code=400
        )
    
    # Deny request (removes from store)
    svc = request.app.state.access_service
    denied = svc.session_request_store.deny(target_client_id)
    
    # Audit
    audit_logger.log_with_context(
        client_id=calling_client_id,
        action="ops_deny_session_request",
        path="/ops/sessions/requests/deny",
        result="success" if denied else "not_found",
        client_ip=client_ip,
        correlation_id=correlation_id,
        target_client_id=target_client_id,
        denied=denied
    )
    
    return JSONResponse({
        "status": "ok",
        "denied": denied
    })


# ============================================
# Audit Ops Endpoint (Stub)
# ============================================

async def ops_get_audit(
    request: Request,
    limit: int = 50,
    client_id: Optional[str] = None,
    action: Optional[str] = None,
    correlation_id: Optional[str] = None,
    since: Optional[str] = None
):
    """[STUB] Get audit log entries with filters."""
    return JSONResponse(
        {"status": "not_implemented", "message": "Ops endpoint stub (Commit 1)"},
        status_code=501
    )


# ============================================
# Factory for Testing
# ============================================

def create_app(config_dir: Path = None) -> FastAPI:
    """
    Factory for creating testable app instances.
    
    Use this in tests to inject a custom config directory.
    Production uses the global `app` instance with default config.
    
    Args:
        config_dir: Optional config directory path. If None, uses default.
    
    Returns:
        FastAPI app instance ready for TestClient
    
    Example:
        from adapters.http_adapter import create_app
        app = create_app(test_config_dir)
        client = TestClient(app)
    
    Note:
        State is set SYNCHRONOUSLY (not in lifespan) to ensure
        middleware can access app.state immediately. This is the
        recommended pattern for testable FastAPI apps.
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
    new_app.state.access_service = AccessService(actual_config_path)
    new_app.state.config = new_app.state.access_service.service_config
    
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
    
    # Register endpoints (reuse existing handler functions)
    new_app.get("/health")(health)
    new_app.get("/config/workspace")(get_workspace)
    new_app.post("/fs/list")(fs_list)
    new_app.post("/fs/read_preview")(fs_read_preview)
    new_app.post("/fs/read_tail")(fs_read_tail)
    new_app.post("/fs/read_range")(fs_read_range)
    new_app.post("/fs/write")(fs_write)
    new_app.post("/fs/append")(fs_append)
    
    # Register Ops routes conditionally (Phase 2.6 - WP-C1)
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
