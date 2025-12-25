# ACCESS-4 Implementation Concept

**Version:** 1.2.0  
**Date:** 2025-12-13  
**Status:** ✅ Reviewed by ChatGPT – Ready for Implementation

---

## 1. Executive Summary

ACCESS-4 fügt einen HTTP-Adapter zum Access Service hinzu, der Spark-LLMs (via Netzwerk) den Zugriff auf das Filesystem ermöglicht – mit denselben Governance-Regeln wie MCP.

**Kernprinzipien:**
- **Separater Prozess** (Option A) – `http_adapter.py` läuft eigenständig
- **Shared Config, Separate Instances** – Beide Prozesse lesen dieselbe Config, schreiben in dieselbe JSONL-Dateien, haben aber eigene `AccessService`-Instanzen
- **Writes = IMMER pending** – Auch für `local_remote` Clients
- **Keine Admin-Endpoints über HTTP** – CLI bleibt der Admin-Kanal
- **IP→Client-ID Binding** – Keine "honor system" Auth
- **Header-First Identity** – `X-Access-Client-Id` Header primary, Body fallback

---

## 2. Network Configuration

### 2.1 IP-Adressen (verifiziert)

| Gerät | IP | Rolle |
|-------|-----|-------|
| Windows (Host) | `192.168.50.5` | Access Service läuft hier |
| Spark | `192.168.50.197` | HTTP-Client (Spark-LLMs) |
| Router | `192.168.50.1` | Gateway |

### 2.2 service.yaml Update (mit IP→Client Binding)

```yaml
http:
  enabled: true
  host: "0.0.0.0"
  port: 8100
  
  # IP Allowlist (v1: exact IPs only, no CIDR)
  # IMPORTANT: Exact string match only!
  allowed_ips:
    - "127.0.0.1"       # Localhost (Tests)
    - "192.168.50.197"  # Spark
  
  # IP→Client-ID Binding (SECURITY CRITICAL)
  # Maps IP addresses to allowed client_ids
  # Request with client_id not in this mapping → denied
  ip_client_binding:
    "127.0.0.1":
      - "spark_llm"        # For local testing
      - "gepetto_router"
    "192.168.50.197":
      - "spark_llm"
      - "gepetto_router"
```

**Security Note:** Client kann sich nur als IDs ausgeben, die seiner IP zugeordnet sind. `access_admin` ist NICHT über HTTP erreichbar – nur CLI.

---

## 3. Architecture

### 3.1 Component Diagram

```
SPARK (192.168.50.197)              WINDOWS (192.168.50.5)
┌─────────────────────┐             ┌─────────────────────────────────┐
│  Ollama LLMs        │             │  Access Service                 │
│  (via Router)       │             │                                 │
└─────────┬───────────┘             │  ┌─────────────┐                │
          │                         │  │ MCP Adapter │ ← Claude/GPT   │
          │ HTTP :8100              │  │ (stdio)     │   (localhost)  │
          │                         │  └──────┬──────┘                │
          ▼                         │         │                       │
┌─────────────────────┐             │  ┌──────▼──────┐                │
│  HTTP Request       │─────────────┼─►│ HTTP Adapter│                │
│  POST /fs/read      │             │  │ (0.0.0.0)   │                │
└─────────────────────┘             │  └──────┬──────┘                │
                                    │         │                       │
                                    │  ┌──────▼──────────────────┐    │
                                    │  │ AccessService (shared)  │    │
                                    │  │ - PolicyEngine          │    │
                                    │  │ - ConfirmationHub       │    │
                                    │  │ - WriteExecutor         │    │
                                    │  │ - FileOperations        │    │
                                    │  │ - AuditLogger           │    │
                                    │  └─────────────────────────┘    │
                                    └─────────────────────────────────┘
```

### 3.2 Request Flow (Read)

```
1. Spark sends: POST /fs/read_preview {client_id: "spark_llm", path, lines}
2. IP-Middleware: 
   a) Check 192.168.50.197 in allowed_ips ✓
   b) Check "spark_llm" in ip_client_binding["192.168.50.197"] ✓
3. PolicyEngine.evaluate("spark_llm", "read", path)
   - local_remote → no session required
   - Zone policy check
4. IF allowed: FileOperations.read_preview(path, lines, limits)
5. Return: {status: "success", content: "...", truncated: false}
6. AuditLogger.log(client_id, action, path, result, client_ip, request_id)
```

### 3.3 Request Flow (Write)

```
1. Spark sends: POST /fs/write {client_id: "spark_llm", path, content}
2. IP-Middleware: Check IP + client_id binding ✓
3. PolicyEngine.evaluate("spark_llm", "write", path)
4. IF zone denies: Return 403 {status: "denied", reason: "..."}
5. IF zone allows/requires_confirmation:
   - ConfirmationHub.create_request(...)
   - Return 202 {status: "pending_confirmation", request_id: "req_xxx"}
6. Human approves via: python access_admin.py approve req_xxx
7. WriteExecutor executes the write
```

---

## 4. Security Design

### 4.1 IP Allowlist (Layer 1)

- **Exact IP matching only** (v1 – no CIDR support)
- Unknown IP → 403 immediately
- Checked BEFORE any request processing

### 4.2 IP→Client-ID Binding (Layer 2)

- Client must provide `client_id` in request body
- `client_id` must be in `ip_client_binding[client_ip]`
- Mismatch → 403 with "client_id not allowed for this IP"
- **`access_admin` is NOT in any HTTP binding** – admin only via CLI

### 4.3 Zone Policies (Layer 3)

- Same as MCP: PolicyEngine evaluates (client_type, action, path)
- Deny → 403
- Allow/Require → proceed

### 4.4 Write Confirmation (Layer 4)

- ALL writes → pending (no exceptions for local_remote)
- Approval only via CLI (`access_admin.py`)

---

## 5. HTTP Status Code Contract (FROZEN)

| Response Status | HTTP Code | JSON `status` field |
|-----------------|-----------|---------------------|
| Success | 200 | `"success"` |
| Pending confirmation | 202 | `"pending_confirmation"` |
| Access denied (IP, client_id, zone) | 403 | `"denied"` |
| Client error (bad path, validation) | 400 | `"error"` |
| Server error | 500 | `"error"` |

**Rule:** JSON body `status` field is the canonical contract for LLM callers. HTTP status codes are for HTTP-level routing.

---

## 6. HTTP Adapter Design

### 6.1 File Structure

```
Gepetto/services/access/
├── adapters/
│   ├── mcp_adapter.py      # Existing (ACCESS-2/3)
│   ├── http_adapter.py     # NEW (ACCESS-4)
│   └── __init__.py
```

### 6.2 Core Structure (with ChatGPT fixes)

```python
"""
HTTP Adapter for Access Service

Key Design Decisions (from ChatGPT Review):
1. Config via app.state + startup event (not global)
2. IP allowlist: exact match only (no CIDR in v1)
3. IP→client_id binding enforced
4. Adapter logic inline (like MCP), no imaginary handlers
5. request_id + client_ip in all audit entries
6. Import pattern: package first, fallback for script execution
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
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


# ============================================
# Lifespan (Config via app.state)
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize service on startup, cleanup on shutdown."""
    # Startup
    config_path = Path(__file__).parent.parent / "config"
    app.state.access_service = AccessService(config_path)
    app.state.config = app.state.access_service.config
    
    host = app.state.config["http"]["host"]
    port = app.state.config["http"]["port"]
    allowed_ips = app.state.config["http"]["allowed_ips"]
    
    print(f"Access Service HTTP Adapter starting...")
    print(f"  Listening: {host}:{port}")
    print(f"  Allowed IPs: {allowed_ips}")
    print(f"  Workspace: {app.state.config['workspace']['root']}")
    
    yield
    
    # Shutdown
    print("HTTP Adapter shutting down...")


app = FastAPI(
    title="Gepetto Access Service HTTP API",
    version="1.0.0",
    lifespan=lifespan
)


# ============================================
# Middleware
# ============================================

@app.middleware("http")
async def ip_allowlist_middleware(request: Request, call_next):
    """
    Layer 1: Block requests from non-whitelisted IPs.
    Uses exact string matching (no CIDR in v1).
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
    header_client_id = request.headers.get("X-Access-Client-Id")
    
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
    client_id: str
    path: str

class ReadRequest(BaseModel):
    client_id: str
    path: str
    lines: int = 80

class ReadRangeRequest(BaseModel):
    client_id: str
    path: str
    start: int
    end: int

class WriteRequest(BaseModel):
    client_id: str
    path: str
    content: str


# ============================================
# Endpoints: Health & Config
# ============================================

@app.get("/health")
async def health(request: Request):
    """Health check with config sanity info."""
    config = request.app.state.config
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
    
    # Check policy
    access_result = svc.check_access(req.client_id, "read", req.path)
    if access_result.get("status") not in ["allow", "success"]:
        return JSONResponse(status_code=403, content=access_result)
    
    # Execute list
    try:
        result = svc.file_ops.list_directory(req.path)
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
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
    error = validate_client_id(request, req.client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check policy
    access_result = svc.check_access(req.client_id, "read", req.path)
    if access_result.get("status") not in ["allow", "success"]:
        return JSONResponse(status_code=403, content=access_result)
    
    # Get client limits
    limits = svc.get_client_limits(req.client_id)
    
    # Execute read
    try:
        result = svc.file_ops.read_preview(req.path, req.lines, limits)
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="read_preview",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            lines_returned=result.get("lines_returned", 0)
        )
        return {"status": "success", **result}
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
    error = validate_client_id(request, req.client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    access_result = svc.check_access(req.client_id, "read", req.path)
    if access_result.get("status") not in ["allow", "success"]:
        return JSONResponse(status_code=403, content=access_result)
    
    limits = svc.get_client_limits(req.client_id)
    
    try:
        result = svc.file_ops.read_tail(req.path, req.lines, limits)
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="read_tail",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", **result}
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
    error = validate_client_id(request, req.client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    access_result = svc.check_access(req.client_id, "read", req.path)
    if access_result.get("status") not in ["allow", "success"]:
        return JSONResponse(status_code=403, content=access_result)
    
    limits = svc.get_client_limits(req.client_id)
    
    try:
        result = svc.file_ops.read_range(req.path, req.start, req.end, limits)
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="read_range",
            path=req.path,
            result="success",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return {"status": "success", **result}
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
    error = validate_client_id(request, req.client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    # Check policy (may deny outright for protected zones)
    access_result = svc.check_access(req.client_id, "write", req.path)
    if access_result.get("status") == "denied":
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="write",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            reason=access_result.get("reason", "policy denied")
        )
        return JSONResponse(status_code=403, content=access_result)
    
    # Create pending request (always, even if policy says "allow")
    try:
        pending_result = svc.confirmation_hub.create_request(
            client_id=req.client_id,
            action="write",
            path=req.path,
            content=req.content
        )
        
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="write",
            path=req.path,
            result="pending",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            request_id=pending_result.get("request_id")
        )
        
        return JSONResponse(status_code=202, content={
            "status": "pending_confirmation",
            **pending_result,
            "message": f"Write requires confirmation. Use: python access_admin.py approve {pending_result.get('request_id')}"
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
    error = validate_client_id(request, req.client_id)
    if error:
        return JSONResponse(status_code=403, content=error)
    
    svc = request.app.state.access_service
    
    access_result = svc.check_access(req.client_id, "append", req.path)
    if access_result.get("status") == "denied":
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="append",
            path=req.path,
            result="denied",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id
        )
        return JSONResponse(status_code=403, content=access_result)
    
    try:
        pending_result = svc.confirmation_hub.create_request(
            client_id=req.client_id,
            action="append",
            path=req.path,
            content=req.content
        )
        
        svc.audit_logger.log_with_context(
            client_id=req.client_id,
            action="append",
            path=req.path,
            result="pending",
            client_ip=request.state.client_ip,
            correlation_id=request.state.request_id,
            request_id=pending_result.get("request_id")
        )
        
        return JSONResponse(status_code=202, content={
            "status": "pending_confirmation",
            **pending_result,
            "message": f"Append requires confirmation. Use: python access_admin.py approve {pending_result.get('request_id')}"
        })
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "status": "error",
            "error": type(e).__name__,
            "message": str(e)
        })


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
    
    # Run with uvicorn
    uvicorn.run(
        "http_adapter:app",
        host=host,
        port=port,
        reload=False,
        log_level="info"
    )


if __name__ == "__main__":
    main()
```

---

## 7. API Contract

### 7.1 Client Identity (Header-First)

**Priority:**
1. `X-Access-Client-Id` header (primary)
2. `client_id` in JSON body (fallback)

**Rules:**
- If both present and **different** → 403 "Identity mismatch"
- If both present and **same** → OK (use that value)
- If only header → OK (use header)
- If only body → OK (use body)
- If neither → 400 "MissingClientId"

**Recommended usage:**
```bash
# Header-only (cleanest)
curl -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "workspace/Status.md", "lines": 20}'

# Body-only (also works)
curl -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -d '{"client_id": "spark_llm", "path": "workspace/Status.md", "lines": 20}'
```

### 7.2 Request Format

All POST endpoints accept JSON body:

```json
{
  "client_id": "spark_llm",  // Optional if X-Access-Client-Id header present
  "path": "workspace/Status.md",
  "lines": 50
}
```

### 7.2 Response Format

**Success (Read):**
```json
{
  "status": "success",
  "path": "workspace/Status.md",
  "content": "# Gepetto OS...",
  "lines_returned": 50,
  "total_lines": 156,
  "truncated": true
}
```

**Pending (Write):** HTTP 202
```json
{
  "status": "pending_confirmation",
  "request_id": "req_abc123",
  "path": "workspace/test.md",
  "action": "write",
  "expires_at": "2025-12-13T15:00:00Z",
  "message": "Write requires confirmation. Use: python access_admin.py approve req_abc123"
}
```

**Denied:** HTTP 403
```json
{
  "status": "denied",
  "reason": "client_id 'access_admin' not allowed for IP 192.168.50.197"
}
```

**Client Error:** HTTP 400
```json
{
  "status": "error",
  "error": "PathValidationError",
  "message": "Path traversal detected"
}
```

---

## 8. Required Changes to Existing Code

### 8.1 service.yaml

Add `ip_client_binding` section (see Section 2.2).

### 8.2 audit_logger.py

Add method for HTTP context:

```python
def log_with_context(self, client_id: str, action: str, path: str, result: str,
                     client_ip: str = None, correlation_id: str = None, **kwargs):
    """Log with HTTP-specific context (IP, request_id)."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "client_id": client_id,
        "action": action,
        "path": path,
        "result": result,
    }
    if client_ip:
        entry["client_ip"] = client_ip
    if correlation_id:
        entry["correlation_id"] = correlation_id
    entry.update(kwargs)
    
    self._write_entry(entry)
```

### 8.3 AccessService

Verify these methods exist (they should from ACCESS-1/2/3):
- `check_access(client_id, action, path)`
- `get_client_limits(client_id)`
- `file_ops.list_directory(path)`
- `file_ops.read_preview(path, lines, limits)`
- `file_ops.read_tail(path, lines, limits)`
- `file_ops.read_range(path, start, end, limits)`
- `confirmation_hub.create_request(...)`

---

## 9. Test Plan

### 9.1 Unit Tests (`tests/test_http_adapter.py`)

```python
# Test 1: Blocked IP returns 403
def test_blocked_ip_returns_403()

# Test 2: Allowed IP passes
def test_allowed_ip_passes()

# Test 3: Wrong client_id for IP returns 403
def test_wrong_client_id_for_ip_returns_403()

# Test 4: Header/Body client_id mismatch returns 403
def test_client_id_mismatch_returns_403()

# Test 5: Header-only client_id works
def test_header_only_client_id_works()

# Test 6: Read returns content (no session needed)
def test_read_preview_returns_content()

# Test 7: Write returns 202 pending (not executed)
def test_write_returns_pending_not_executed()

# Test 8: Denied zone returns 403
def test_denied_zone_returns_403()

# Test 9: Path traversal returns 400
def test_path_traversal_returns_400()

# Test 10: Health endpoint works without IP check
def test_health_always_allowed()
```

### 9.2 Integration Test

```python
def test_write_approve_execute_cycle():
    """
    1. POST /fs/write → 202 pending
    2. ConfirmationHub.approve(request_id)
    3. Verify file created
    """
```

---

## 10. Smoke Test (von Spark)

### 10.1 Start HTTP Adapter (Windows)

**Option A: Direct (simple)**
```powershell
cd D:\ai\Gepetto\services\access
python adapters/http_adapter.py
```

**Option B: Module form (safer imports)**
```powershell
cd D:\ai
python -m Gepetto.services.access.adapters.http_adapter
```

**Option C: Startup Script (recommended for production)**

Create `start_http_adapter.ps1`:
```powershell
# start_http_adapter.ps1
# Ensures correct working directory and consistent startup

$ErrorActionPreference = "Stop"

# Change to service directory
Set-Location "D:\ai\Gepetto\services\access"

Write-Host "Starting Access Service HTTP Adapter..." -ForegroundColor Cyan
Write-Host "Working Directory: $(Get-Location)" -ForegroundColor Gray

# Start adapter
python adapters/http_adapter.py
```

Usage:
```powershell
.\start_http_adapter.ps1
```

### 10.2 Test-Sequenz (Spark)

```bash
# 1. Health (always allowed)
curl -s http://192.168.50.5:8100/health | jq .

# 2. Read Preview
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -d '{"client_id": "spark_llm", "path": "workspace/Status.md", "lines": 20}' | jq .

# 3. Write (should return 202 pending)
curl -s -X POST http://192.168.50.5:8100/fs/write \
  -H "Content-Type: application/json" \
  -d '{"client_id": "spark_llm", "path": "workspace/http_test.md", "content": "# Test"}' | jq .

# 4. Wrong client_id (should return 403)
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -d '{"client_id": "access_admin", "path": "workspace/Status.md", "lines": 10}' | jq .
```

### 10.3 Approve (Windows)

```powershell
python access_admin.py list
python access_admin.py approve req_xxx
type workspace\http_test.md
del workspace\http_test.md
```

---

## 11. Definition of Done

### 11.1 Code

- [ ] `adapters/http_adapter.py` with V1.4 header
- [ ] `config/service.yaml` updated (http section + ip_client_binding)
- [ ] `audit_logger.py` updated (log_with_context method)
- [ ] `tests/test_http_adapter.py` (10 tests)

### 11.2 Functional

- [ ] IP allowlist blocks unknown IPs (403)
- [ ] IP→client_id binding enforced (403 on mismatch)
- [ ] Health endpoint works without IP check
- [ ] Read endpoints work for spark_llm
- [ ] Write endpoints return 202 pending (never execute directly)
- [ ] Denied zones return 403
- [ ] Path traversal blocked (400)
- [ ] Audit log contains client_ip + correlation_id

### 11.3 Integration

- [ ] Smoke test from Spark passes
- [ ] Write-approve-execute cycle works

---

## 12. Estimated Effort

| Step | Task | Time |
|------|------|------|
| 4.1 | service.yaml + ip_client_binding | 15min |
| 4.2 | http_adapter.py skeleton + lifespan | 30min |
| 4.3 | IP + client_id middleware | 30min |
| 4.4 | Read endpoints (4) | 45min |
| 4.5 | Write endpoints (2) | 30min |
| 4.6 | Health + config endpoint | 15min |
| 4.7 | audit_logger.py update | 15min |
| 4.8 | Unit tests (8) | 45min |
| 4.9 | Integration test | 30min |
| 4.10 | Smoke test from Spark | 30min |
| 4.11 | Documentation | 15min |

**Total:** ~5 Stunden (2 Sessions)

---

## 13. ChatGPT Review Summary

**Version 1.2.0 incorporates all fixes from ChatGPT review:**

1. ✅ Config via `app.state` + lifespan (not global)
2. ✅ IP allowlist: exact match only, explicitly documented
3. ✅ IP→client_id binding added
4. ✅ `/config/workspace` limited (no allowed_roots exposure)
5. ✅ HTTP status codes frozen (200/202/400/403/500)
6. ✅ Import pattern matches ACCESS-1/2
7. ✅ Logic in adapter (no imaginary handlers)
8. ✅ request_id + client_ip in audit entries
9. ✅ Header-first identity (`X-Access-Client-Id` primary, body fallback)
10. ✅ Identity mismatch handling (header ≠ body → 403)
11. ✅ "Shared Config, Separate Instances" correctly documented
12. ✅ Startup script options documented

**Security guarantees:**
- `access_admin` cannot be claimed over HTTP
- All writes pending, no exceptions
- IP binding prevents identity spoofing
- Identity mismatch = immediate rejection

---

**Maintainer:** Claude  
**Reviewed by:** ChatGPT  
**Version:** 1.2.0  
**Last Updated:** 2025-12-13
