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
except ImportError:
    # If running as script, deps must be in same directory
    from http_deps import get_access_service, get_config, get_confirmation_hub, get_audit_logger


# ============================================
# Decision Mapper (Central HTTP Response Logic)
# ============================================

def decision_to_http(decision: 'AccessDecision') -> tuple[int, dict]:
    """
    Convert AccessDecision to HTTP response.
    
    Central mapper - single source of truth for HTTP responses.
    Ensures type safety and consistent status code mapping.
    
    Args:
        decision: AccessDecision dataclass from check_access()
    
    Returns:
        tuple: (status_code, response_dict)
    
    ChatGPT Corrections:
    - meta encapsulated (not blind update)
    - session_required → 401 (not 403)
    - expires_at string-safe
    """
    # Base response (safe fields only)
    response = {
        "status": decision.status,
        "client_id": decision.client_id,
        "action": decision.action,
        "path": decision.path
    }
    
    # Add optional fields if present
    if decision.reason:
        response["reason"] = decision.reason
    
    if decision.request_id:
        response["request_id"] = decision.request_id
    
    # Ensure expires_at is string (ISO format)
    if decision.expires_at:
        if isinstance(decision.expires_at, str):
            response["expires_at"] = decision.expires_at
        else:
            # Convert datetime to ISO string
            response["expires_at"] = decision.expires_at.isoformat()
    
    # Encapsulate meta (don't leak internals)
    if decision.meta:
        response["meta"] = decision.meta
    
    # Map status to HTTP code (ChatGPT-corrected)
    status_code_map = {
        "allow": 200,
        "denied": 403,
        "session_required": 401,  # ← Changed from 403 (proper auth semantics)
        "pending_confirmation": 202,
        "error": 500
    }
    
    status_code = status_code_map.get(decision.status, 500)
    
    return status_code, response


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
# Helper: Extract and validate client_id
# ============================================

def extract_client_id(request: Request, body_client_id: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """
    Extract client_id with Header-first, Body-fallback logic.
    
    Priority:
    1. X-Access-Client-Id header (primary)
    2. body.client_id (fallback)
    
    If both present and different: 403 (identity mismatch)
    
    Returns: (client_id, error_response)
    - If valid: (client_id, None)
    - If error: (None, error_dict)
    """
    # Header-first with fallback (tolerant to both header names)
    # Priority: X-Access-Client-Id (canonical) or X-Client-Id (legacy/UI)
    header_client_id = (
        request.headers.get("X-Access-Client-Id")
        or request.headers.get("X-Client-Id")
    )
    
    # Both present but different = mismatch
    if header_client_id and body_client_id and header_client_id != body_client_id:
        return None, {
            "status": "denied",
            "reason": f"Identity mismatch: header='{header_client_id}', body='{body_client_id}'"
        }
    
    # Use header if present, else body
    client_id = header_client_id or body_client_id
    
    if not client_id:
        return None, {
            "status": "error",
            "error": "MissingClientId",
            "message": "client_id required in X-Access-Client-Id header or request body"
        }
    
    return client_id, None


def validate_client_id_for_ip(request: Request, client_id: str) -> Optional[dict]:
    """
    Layer 2: Validate client_id is allowed for this IP.
    Returns error response dict if invalid, None if valid.
    """
    config = request.app.state.config
    client_ip = request.state.client_ip
    
    ip_binding = config["http"].get("ip_client_binding", {})
    allowed_clients = ip_binding.get(client_ip, [])
    
    if client_id not in allowed_clients:
        return {
            "status": "denied",
            "reason": f"client_id '{client_id}' not allowed for IP {client_ip}"
        }
    
    return None  # Valid


# ============================================
# Models
# ============================================

class ListRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str

class ReadRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str
    lines: int = 80

class ReadRangeRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str
    start: int
    end: int

class WriteRequest(BaseModel):
    client_id: Optional[str] = None  # Optional, header primary
    path: str
    content: str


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
# Endpoints: Read Operations
# ============================================

@app.post("/fs/list")
async def fs_list(req: ListRequest, request: Request):
    """List directory contents."""
    # Extract client_id (header primary, body fallback)
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id is allowed for this IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    # Get client limits
    limits = svc.get_client_limits(client_id)
    
    # Execute list
    try:
        result = svc.file_ops.list_directory(req.path, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="list",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", "path": req.path, **result}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "error": "PathValidationError",
            "message": str(e)
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@app.post("/fs/read_preview")
async def fs_read_preview(req: ReadRequest, request: Request):
    """Read first N lines of a file."""
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    # Get client limits
    limits = svc.get_client_limits(client_id)
    
    # Execute read
    try:
        result = svc.file_ops.read_preview(req.path, req.lines, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="read_preview",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            lines_returned=result.lines_returned
        )
        return {"status": "success", **result.to_dict()}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "error": "PathValidationError",
            "message": str(e)
        })
    except FileNotFoundError:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "error": "FileNotFoundError",
            "message": f"File not found: {req.path}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@app.post("/fs/read_tail")
async def fs_read_tail(req: ReadRequest, request: Request):
    """Read last N lines of a file."""
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    limits = svc.get_client_limits(client_id)
    
    try:
        result = svc.file_ops.read_tail(req.path, req.lines, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="read_tail",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", **result.to_dict()}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "PathValidationError", "message": str(e)
        })
    except FileNotFoundError:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "FileNotFoundError", "message": f"File not found: {req.path}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })


@app.post("/fs/read_range")
async def fs_read_range(req: ReadRangeRequest, request: Request):
    """Read specific line range from a file."""
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "read", req.path)
    if decision.status != "allow":
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    limits = svc.get_client_limits(client_id)
    
    try:
        result = svc.file_ops.read_range(req.path, req.start, req.end, limits)
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="read_range",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", **result.to_dict()}
    except PathValidationError as e:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "PathValidationError", "message": str(e)
        })
    except FileNotFoundError:
        return JSONResponse(status_code=400, content={
            "status": "error", "error": "FileNotFoundError", "message": f"File not found: {req.path}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error", "error": type(e).__name__, "message": str(e)
        })


# ============================================
# Endpoints: Write Operations (ALWAYS PENDING)
# ============================================

@app.post("/fs/write")
async def fs_write(req: WriteRequest, request: Request):
    """
    Write file - ALWAYS creates pending request.
    Never executes directly, even for local_remote.
    """
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check access via central gatekeeper (may deny outright for protected zones)
    decision = svc.check_access(client_id, "write", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="write",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    # Create pending request (always, even if policy says "allow")
    try:
        request_id = svc.confirmation_hub.create_request(
            client_id=client_id,
            action="write",
            path=req.path,
            content=req.content
        )
        
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="write",
            path=req.path,
            result="pending",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            request_id=request_id
        )
        
        return JSONResponse(status_code=202, content={
            "status": "pending_confirmation",
            "request_id": request_id,
            "message": f"Write requires confirmation. Use: python access_admin.py approve {request_id}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


@app.post("/fs/append")
async def fs_append(req: WriteRequest, request: Request):
    """
    Append to file - ALWAYS creates pending request.
    Never executes directly, even for local_remote.
    """
    # Extract client_id
    client_id, error = extract_client_id(request, req.client_id)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check access via central gatekeeper
    decision = svc.check_access(client_id, "append", req.path)
    if decision.status == "denied":
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="append",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=decision.reason or "policy denied"
        )
        status_code, response = decision_to_http(decision)
        return JSONResponse(status_code=status_code, content=response)
    
    try:
        request_id = svc.confirmation_hub.create_request(
            client_id=client_id,
            action="append",
            path=req.path,
            content=req.content
        )
        
        svc.audit_logger.log_with_context(
            client_id=client_id,
            action="append",
            path=req.path,
            result="pending",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            request_id=request_id
        )
        
        return JSONResponse(status_code=202, content={
            "status": "pending_confirmation",
            "request_id": request_id,
            "message": f"Append requires confirmation. Use: python access_admin.py approve {request_id}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


# ============================================
# Ops Helpers (Phase 2.6 - WP-C1)
# ============================================

def _normalize_path(path: str) -> str:
    """
    Segment-based canonical path normalization for Ops responses.
    
    Rules:
    - Must be relative (no leading /)
    - No absolute paths
    - No drive letters (C:, D:, etc.)
    - No '..' segments (path traversal)
    - Forward slashes only (PurePosixPath)
    
    Raises:
        ValueError: If path violates any rule
    """
    from pathlib import PurePosixPath
    
    # Check for drive letters (Windows absolute)
    if len(path) >= 2 and path[1] == ':':
        raise ValueError(f"Drive letters not allowed: {path}")
    
    # Check for absolute path
    if path.startswith('/') or path.startswith('\\'):
        raise ValueError(f"Absolute paths not allowed: {path}")
    
    # Normalize with PurePosixPath (segment-based)
    try:
        normalized = PurePosixPath(path)
    except Exception as e:
        raise ValueError(f"Invalid path: {path} ({e})")
    
    # Check for '..' in segments (traversal)
    if '..' in normalized.parts:
        raise ValueError(f"Path traversal not allowed: {path}")
    
    # Return as string (forward slashes only)
    return str(normalized)


def _check_approve_permission(
    approving_client_id: str,
    requesting_client_id: str,
    config: dict
) -> tuple[bool, Optional[str]]:
    """
    Two-phase approval gate (Governance Invariant: Actor ≠ Actor).
    
    Args:
        approving_client_id: Client attempting to approve
        requesting_client_id: Client who created the request
        config: Service configuration
    
    Returns:
        (allowed, reason_if_denied)
    """
    ops_config = config.get('http', {}).get('ops', {})
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    # Check 1: Is approver authorized?
    if approving_client_id not in approve_client_ids:
        return False, f"Client {approving_client_id} not in approve_client_ids"
    
    # Check 2: Actor ≠ Actor (Governance Invariant)
    if approving_client_id == requesting_client_id:
        return False, "Cannot approve own request (Actor ≠ Actor)"
    
    return True, None


def _register_ops_routes(app_instance: FastAPI):
    """
    Register Ops routes conditionally (only if enabled).
    
    If ops.enabled is false, routes are NOT mounted (clean 404).
    """
    config = app_instance.state.config
    ops_enabled = config.get('http', {}).get('ops', {}).get('enabled', False)
    
    if not ops_enabled:
        print("  Ops endpoints: DISABLED (routes not mounted)")
        return
    
    print("  Ops endpoints: ENABLED")
    
    # Mount pending endpoints
    app_instance.add_api_route("/ops/pending", ops_get_pending_list, methods=["GET"])
    app_instance.add_api_route("/ops/pending/{request_id}", ops_get_pending_detail, methods=["GET"])
    app_instance.add_api_route("/ops/pending/{request_id}/approve", ops_approve_request, methods=["POST"])
    app_instance.add_api_route("/ops/pending/{request_id}/reject", ops_reject_request, methods=["POST"])
    
    # Mount workspace endpoints (WP-2.7.2)
    app_instance.add_api_route("/ops/workspace/current", ops_get_workspace_current, methods=["GET"])
    app_instance.add_api_route("/ops/workspace/set", ops_set_workspace_root, methods=["POST"])
    
    # Mount sessions endpoints (WP-2.7.2)
    app_instance.add_api_route("/ops/sessions/list", ops_get_sessions_list, methods=["GET"])
    app_instance.add_api_route("/ops/sessions/revoke", ops_revoke_session, methods=["POST"])
    
    # Mount audit endpoint (stub)
    app_instance.add_api_route("/ops/audit", ops_get_audit, methods=["GET"])


# ============================================
# Ops Endpoints (Stubs for Commit 1)
# ============================================

async def ops_get_pending_list(request: Request, limit: int = 50):
    """
    List pending requests (server-side filtered by visible_client_ids).
    
    Returns metadata only (NO payload content).
    Filters by ops.visible_client_ids to prevent info leakage.
    
    Args:
        limit: Max number of results (default 50, max 100)
    
    Returns:
        200: List of pending requests (may be empty)
        403: IP not allowed or client_id binding failed
    """
    # Extract and validate client_id (uses existing helpers)
    # Note: For Ops endpoints, client_id is typically in header
    client_id, error = extract_client_id(request, body_client_id=None)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # RELOAD from JSONL (MCP may have created new requests!)
    hub.reload()
    
    # Server-side filtering by visible_client_ids
    ops_config = config.get('http', {}).get('ops', {})
    visible_client_ids = ops_config.get('visible_client_ids', [])
    
    # Get all pending requests from hub
    all_requests = hub.get_pending_requests()
    
    # Filter by visibility (only show requests from visible clients)
    filtered_requests = [
        req for req in all_requests
        if req.get('client_id') in visible_client_ids
    ]
    
    # Sort by created_at (newest first) and apply limit
    # Limit to max 100 for safety
    limit = min(limit, 100)
    sorted_requests = sorted(
        filtered_requests,
        key=lambda r: r.get('created_at', ''),
        reverse=True
    )[:limit]
    
    # Normalize paths in responses (defense in depth)
    for req in sorted_requests:
        try:
            req['path'] = _normalize_path(req['path'])
        except ValueError:
            # If normalization fails, leave as-is (shouldn't happen)
            pass
    
    # Log access (audit trail)
    request.app.state.access_service.audit_logger.log_with_context(
        client_id=client_id,
        action="ops_list_pending",
        path="/ops/pending",
        result="success",
        client_ip=request.state.client_ip,
        correlation_id=request.state.request_id,
        count=len(sorted_requests)
    )
    
    return JSONResponse({
        "status": "success",
        "count": len(sorted_requests),
        "pending_requests": sorted_requests
    })


async def ops_get_pending_detail(request: Request, request_id: str):
    """
    Get single pending request details (metadata only, NO payload).
    
    Security: Returns 404 if request not visible (visible_client_ids).
    This prevents info leakage about existence of requests.
    
    Args:
        request_id: Pending request ID
    
    Returns:
        200: Request metadata (no payload content)
        404: Request not found or not visible (no leak)
        403: IP not allowed or client_id binding failed
    """
    # Extract and validate client_id
    client_id, error = extract_client_id(request, body_client_id=None)
    if error:
        status_code = 403 if error["status"] == "denied" else 400
        return JSONResponse(status_code=status_code, content=error)
    
    # Validate client_id for IP
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # Get request from hub (metadata only)
    pending = hub.get_request(request_id)
    
    if not pending:
        # Not found → 404 (don't reveal existence)
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Visibility check (server-side filtering)
    ops_config = config.get('http', {}).get('ops', {})
    visible_client_ids = ops_config.get('visible_client_ids', [])
    
    requesting_client_id = pending.get('client_id')
    if requesting_client_id not in visible_client_ids:
        # Not visible → 404 (no leak, treat as "not found")
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Normalize path (defense in depth)
    try:
        pending['path'] = _normalize_path(pending['path'])
    except ValueError:
        # If normalization fails, leave as-is (shouldn't happen)
        pass
    
    # Log access (audit trail)
    request.app.state.access_service.audit_logger.log_with_context(
        client_id=client_id,
        action="ops_get_pending",
        path=f"/ops/pending/{request_id}",
        result="success",
        client_ip=request.state.client_ip,
        correlation_id=request.state.request_id,
        request_id=request_id
    )
    
    return JSONResponse({
        "status": "success",
        "request": pending
    })


# ============================================
# Helper Functions for Ops Endpoints
# ============================================

def _extract_and_validate_ops_client(request: Request) -> tuple[Optional[str], Optional[JSONResponse]]:
    """
    Extract client_id for Ops endpoints (Header-only, NO body).
    Validates IP binding.
    
    Args:
        request: FastAPI request
    
    Returns:
        tuple: (client_id, error_response)
        - If valid: (client_id, None)
        - If error: (None, JSONResponse)
    
    ChatGPT Correction: Ops endpoints use NO body client_id (security).
    """
    # Extract from header only (no body fallback for Ops)
    # Tolerant to both X-Access-Client-Id (canonical) and X-Client-Id (legacy/UI)
    client_id = (
        request.headers.get("X-Access-Client-Id")
        or request.headers.get("X-Client-Id")
    )
    
    if not client_id:
        return None, JSONResponse(
            {"status": "error", "error": "MissingClientId",
             "message": "X-Access-Client-Id header required"},
            status_code=400
        )
    
    # Validate IP binding
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(error, status_code=403)
    
    return client_id, None


def _check_ops_visibility(
    pending_request: dict,
    ops_config: dict
) -> Optional[JSONResponse]:
    """
    Check if requesting client is visible (server-side filtering).
    
    Args:
        pending_request: Request metadata from ConfirmationHub
        ops_config: ops section from service.yaml
    
    Returns:
        None if visible, JSONResponse(404) if not visible (no leak)
    
    Security: 404 hides request existence (info protection).
    """
    requesting_client_id = pending_request.get('client_id')
    visible_client_ids = ops_config.get('visible_client_ids', [])
    
    if requesting_client_id not in visible_client_ids:
        # Not visible → 404 (no leak, treat as "not found")
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    return None  # Visible


def _check_ops_authorization(
    approving_client_id: str,
    requesting_client_id: str,
    ops_config: dict
) -> Optional[JSONResponse]:
    """
    Check if approving client is authorized (approve_client_ids).
    Enforces Actor≠Actor governance invariant.
    
    Args:
        approving_client_id: Client performing approve/reject
        requesting_client_id: Client who created the request
        ops_config: ops section from service.yaml
    
    Returns:
        None if authorized, JSONResponse(403) if not authorized
    
    Governance Invariant: Requesting client ≠ Approving client
    """
    approve_client_ids = ops_config.get('approve_client_ids', [])
    
    # Check: in approve list?
    if approving_client_id not in approve_client_ids:
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Client not authorized to approve requests"},
            status_code=403
        )
    
    # Check: Actor≠Actor (EXPLICIT governance invariant)
    if approving_client_id == requesting_client_id:
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Cannot approve own request (Actor≠Actor invariant)"},
            status_code=403
        )
    
    return None  # Authorized


# ============================================
# Ops Action Endpoints
# ============================================

async def ops_approve_request(request: Request, request_id: str):
    """
    Approve and execute pending request.
    
    Security Layers (correct order - ChatGPT-reviewed):
    1. IP Allowlist (middleware)
    2. Extract & validate client_id (IP binding)
    3. Request existence check
    4. Visibility check (404 no leak)
    5. Authorization check (403)
    6. Actor≠Actor check (403)
    7. Execute
    
    Returns:
        200: Request approved and executed
        400: Missing client_id
        403: Not authorized or Actor≠Actor
        404: Request not found or not visible (no leak)
        500: Execution error
    
    Audit: Logs ALL outcomes (404, 403, success, error).
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Layer 2: Extract & validate client_id (Header-only)
    client_id, error_resp = _extract_and_validate_ops_client(request)
    if error_resp:
        # Audit: validation error
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # RELOAD before approve (stale data protection!)
    hub.reload()
    
    # Layer 3: Get request from hub
    pending = hub.get_request(request_id)
    
    if not pending:
        # Not found (or already resolved) → 404
        # ChatGPT: Already-resolved = 404 (no leak)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Layer 4: Visibility check (server-side filtering)
    ops_config = config.get('http', {}).get('ops', {})
    error_resp = _check_ops_visibility(pending, ops_config)
    if error_resp:
        # Not visible → 404 (no leak)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="not_visible",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 5+6: Authorization + Actor≠Actor
    requesting_client_id = pending.get('client_id')
    error_resp = _check_ops_authorization(
        approving_client_id=client_id,
        requesting_client_id=requesting_client_id,
        ops_config=ops_config
    )
    if error_resp:
        # Not authorized or Actor≠Actor → 403
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 7: Execute
    try:
        # Approve and execute via hub
        hub.approve_request(request_id)
        
        # Audit: success
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="executed",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        
        return JSONResponse({
            "status": "executed",
            "request_id": request_id,
            "correlation_id": correlation_id,
            "message": "Request approved and executed"
        })
    
    except Exception as e:
        # Execution error
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_approve",
            path=f"/ops/pending/{request_id}/approve",
            result="error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "ExecutionFailed",
             "message": str(e)},
            status_code=500
        )


async def ops_reject_request(request: Request, request_id: str):
    """
    Reject and cleanup pending request.
    
    Security Layers (identical to approve):
    1. IP Allowlist (middleware)
    2. Extract & validate client_id (IP binding)
    3. Request existence check
    4. Visibility check (404 no leak)
    5. Authorization check (403)
    6. Actor≠Actor check (403)
    7. Reject
    
    Returns:
        200: Request rejected and removed
        400: Missing client_id
        403: Not authorized or Actor≠Actor
        404: Request not found or not visible (no leak)
        500: Cleanup error
    
    Audit: Logs ALL outcomes (404, 403, success, error).
    """
    audit_logger = request.app.state.access_service.audit_logger
    client_ip = request.state.client_ip
    correlation_id = request.state.request_id
    
    # Layer 2: Extract & validate client_id (Header-only)
    client_id, error_resp = _extract_and_validate_ops_client(request)
    if error_resp:
        # Audit: validation error
        audit_logger.log_with_context(
            client_id=client_id or "unknown",
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="denied",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Get config and hub
    config = request.app.state.config
    hub = request.app.state.access_service.confirmation_hub
    
    # RELOAD before reject (stale data protection!)
    hub.reload()
    
    # Layer 3: Get request from hub
    pending = hub.get_request(request_id)
    
    if not pending:
        # Not found (or already resolved) → 404
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="not_found",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "NotFound", "message": "Request not found"},
            status_code=404
        )
    
    # Layer 4: Visibility check (server-side filtering)
    ops_config = config.get('http', {}).get('ops', {})
    error_resp = _check_ops_visibility(pending, ops_config)
    if error_resp:
        # Not visible → 404 (no leak)
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="not_visible",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 5+6: Authorization + Actor≠Actor
    requesting_client_id = pending.get('client_id')
    error_resp = _check_ops_authorization(
        approving_client_id=client_id,
        requesting_client_id=requesting_client_id,
        ops_config=ops_config
    )
    if error_resp:
        # Not authorized or Actor≠Actor → 403
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="forbidden",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return error_resp
    
    # Layer 7: Reject
    try:
        # Reject and cleanup via hub
        hub.reject_request(request_id)
        
        # Audit: success
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="rejected",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        
        return JSONResponse({
            "status": "rejected",
            "request_id": request_id,
            "correlation_id": correlation_id,
            "message": "Request rejected and removed"
        })
    
    except Exception as e:
        # Cleanup error
        audit_logger.log_with_context(
            client_id=client_id,
            action="ops_reject",
            path=f"/ops/pending/{request_id}/reject",
            result="error",
            client_ip=client_ip,
            correlation_id=correlation_id,
            request_id=request_id
        )
        return JSONResponse(
            {"status": "error", "error": "CleanupFailed",
             "message": str(e)},
            status_code=500
        )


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
    client_id, error_resp = _extract_and_validate_ops_client(request)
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
    client_id, error_resp = _extract_and_validate_ops_client(request)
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
    client_id, error_resp = _extract_and_validate_ops_client(request)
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
    calling_client_id, error_resp = _extract_and_validate_ops_client(request)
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
    calling_client_id, error_resp = _extract_and_validate_ops_client(request)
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
    calling_client_id, error_resp = _extract_and_validate_ops_client(request)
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
    calling_client_id, error_resp = _extract_and_validate_ops_client(request)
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
