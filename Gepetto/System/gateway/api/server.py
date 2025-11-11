"""
---
Header_Standard: "V1.4"
Title: "Gateway API Server"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.API"
FilePath: "Gepetto/System/gateway/api/server.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "FastAPI server with HMAC auth, policy enforcement, audit trail (Epoptis v0.1)"
DocID: "gw-api-server-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Gateway.Config"
  - "Gepetto.Gateway.Auth.HMAC"
  - "Gepetto.Gateway.Auth.Replay"
  - "Gepetto.Gateway.Auth.Allowlist"
  - "Gepetto.Gateway.Observability.Health"
  - "Gepetto.Gateway.Observability.Audit"
  - "Gepetto.Gateway.Adapters.WorkerBee"
  - "Gepetto.Gateway.Adapters.AuditClient"
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
---

Purpose: FastAPI gateway with HMAC auth, policy enforcement, and audit trail
Run: uvicorn Gepetto.System.gateway.api.server:app --host 127.0.0.1 --port 8082
Dependencies: FastAPI, uvicorn, all gateway modules
Error handling: Returns 401/403/408/500/503 with standardized error codes
Audit: Records every request to CORDIS trust_log or JSONL fallback
"""

import json
import datetime
import logging
from fastapi import FastAPI, Request, HTTPException, Response
from ..config import load_env, load_policy
from ..auth.hmac import verify_signature
from ..auth.replay import NonceCache
from ..auth.allowlist import is_allowed, verify_api_key
from ..observability.health import health as health_probe
from ..observability.metrics import metrics
from ..observability.audit import init_audit_writer, record
from ..adapters.audit_client import AuditMeta
from ..adapters.workerbee_client import query_workerbee, WorkerBeeError
from ..policy import load_policy as load_policy_v21, get_redaction_config
from ..policy.budget import TokenBudget
from ..policy.router import enforce_trust, allowed_model, get_model_allowlist
from ..policy.redaction import load_patterns, redact_payload
from ..policy import load_redaction_patterns
from fastapi.responses import JSONResponse
import time
import uuid

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("gateway.api")

# Load configuration at startup
env = load_env()
policy = load_policy(env["POLICY_PATH"])
nonce_cache = NonceCache()

logger.info(f"Gateway starting on port {env['PORT']}")
logger.info(f"Worker Bee URL: {env['WORKER_URL']}")
logger.info(f"CORDIS URL: {env['CORDIS_URL']}")

app = FastAPI(
    title="Gepetto Gateway",
    version="0.1.0",
    description="Trust-based routing and authentication gateway"
)

# Global state for policy enforcement (Sprint-2)
budget_manager = None
redaction_patterns_compiled = None
policy_v21_cached = None


@app.on_event("startup")
async def startup_event():
    """
    Initialize Sprint-2 policy modules + Sprint-3 audit writer at server startup.
    
    Loads:
    - TokenBudget with two-phase reserve/confirm/rollback
    - Redaction patterns (compiled regex) for field-selective masking
    - AuditWriter (Epoptis v0.1) with HTTP backend + JSONL fallback
    """
    global budget_manager, redaction_patterns_compiled, policy_v21_cached
    
    # Load trust_policy.json v2.1 (once at startup)
    policy_v21_cached = load_policy_v21()
    
    # Initialize budget manager with hourly + daily limits
    budget_manager = TokenBudget(policy_v21_cached)
    
    # Compile redaction patterns once at startup
    patterns_dict = load_redaction_patterns()
    redaction_patterns_compiled = load_patterns(patterns_dict)
    
    # Initialize audit writer (Sprint-3)
    init_audit_writer(env.get("CORDIS_URL", "http://127.0.0.1:8081"))
    
    logger.info("Sprint-2 Policy modules initialized (Budget + Redaction)")
    logger.info("Sprint-3 Audit writer initialized (Epoptis v0.1)")


@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    """
    Add correlation ID to all requests and responses.
    
    Ensures every request has:
    - X-Request-Id (generated if missing)
    - Client ID and trust level in request.state
    - Start time for duration tracking
    """
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    request.state.request_id = request_id
    request.state.client_id = request.headers.get("X-Client-Id", "unknown")
    
    # Parse trust level safely
    try:
        request.state.trust_level = int(request.headers.get("X-Trust-Level", "0"))
    except ValueError:
        logger.warning(f"[{request_id}] Invalid X-Trust-Level header, defaulting to 0")
        request.state.trust_level = 0
    
    request.state.start_time = time.time()
    
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


def _require_auth(req: Request, body_bytes: bytes) -> None:
    """
    Validate request authentication (HMAC, replay, allowlist, timestamp).
    
    Args:
        req: FastAPI Request object
        body_bytes: Raw request body for signature verification
        
    Raises:
        HTTPException: 401 for auth failures, 403 for policy violations
    """
    headers = req.headers
    client_id = headers.get("X-Client-Id", "")
    timestamp = headers.get("X-Timestamp", "")
    nonce = headers.get("X-Nonce", "")
    signature = headers.get("X-Signature", "")
    api_key = headers.get("X-Api-Key")
    
    # Check allowlist
    if not is_allowed(client_id, policy):
        logger.warning(f"[{req.state.request_id}] Unknown client rejected: {client_id}")
        # Audit early deny (auth failure)
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=client_id or "unknown",
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="denied",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="FORBIDDEN"
        ))
        raise HTTPException(status_code=403, detail="FORBIDDEN")
    
    if not verify_api_key(client_id, api_key, policy):
        logger.warning(f"[{req.state.request_id}] Invalid API key for client: {client_id}")
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=client_id or "unknown",
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="denied",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="FORBIDDEN"
        ))
        raise HTTPException(status_code=403, detail="FORBIDDEN")
    
    # Validate timestamp (±60 seconds)
    try:
        request_time = datetime.datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=client_id or "unknown",
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="error",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="STALE_REQUEST"
        ))
        raise HTTPException(status_code=401, detail="STALE_REQUEST")
    
    drift = abs((datetime.datetime.utcnow() - request_time).total_seconds())
    if drift > 60:
        logger.warning(f"[{req.state.request_id}] Timestamp drift {drift}s exceeds limit for {client_id}")
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=client_id or "unknown",
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="error",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="STALE_REQUEST"
        ))
        raise HTTPException(status_code=401, detail="STALE_REQUEST")
    
    # Check for replay attack
    if not nonce_cache.check_and_add(nonce):
        logger.warning(f"[{req.state.request_id}] Replay detected for client {client_id}: nonce {nonce}")
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=client_id or "unknown",
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="error",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="REPLAY_DETECTED"
        ))
        raise HTTPException(status_code=401, detail="REPLAY_DETECTED")
    
    # Verify HMAC signature
    if not verify_signature(env["SECRET"], body_bytes, signature):
        logger.warning(f"[{req.state.request_id}] Invalid signature for client {client_id}")
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=client_id or "unknown",
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="error",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="INVALID_SIGNATURE"
        ))
        raise HTTPException(status_code=401, detail="INVALID_SIGNATURE")


@app.get("/health")
async def get_health():
    """
    Aggregated health check for Gateway and dependencies.
    
    Returns:
        dict: Status of gateway, cordis, and workerbee ("ok" or "down")
    """
    return await health_probe(env["CORDIS_URL"], env["WORKER_URL"])


@app.post("/v1/local/query")
async def local_query(req: Request):
    """
    Route authenticated request to Worker Bee with full policy enforcement + audit.
    
    Sprint-2 Flow:
    1. Authentication (HMAC, replay, allowlist)
    2. Trust level enforcement
    3. Model allowlist check
    4. Budget reserve (two-phase)
    5. Request redaction (field-selective)
    6. WorkerBee call with retry/backoff
    7. Response redaction
    8. Budget confirm/rollback
    9. Rate-limit headers
    10. Audit trail (Sprint-3)
    
    Request body: {task_id, prompt, model, params}
    Response: {task_id, result, mode, duration_ms, worker} + rate-limit headers
    
    Raises:
        HTTPException: 401/403/429/408/503 with standardized error codes
    """
    # Cold-start guard: ensure startup initialised shared state
    if budget_manager is None or redaction_patterns_compiled is None:
        # Audit: service not ready
        record(AuditMeta(
            request_id=getattr(req.state, "request_id", str(uuid.uuid4())),
            client_id=getattr(req.state, "client_id", "unknown"),
            trust_level=getattr(req.state, "trust_level", 0),
            worker="local",
            status="error",
            duration_ms=int((time.time() - getattr(req.state, "start_time", time.time())) * 1000),
            task_id=None,
            error_code="SERVICE_NOT_READY"
        ))
        raise HTTPException(status_code=503, detail="SERVICE_NOT_READY")
    
    body = await req.body()
    _require_auth(req, body)
    
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError:
        # Audit early error (invalid JSON)
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=req.state.client_id or "unknown",
            trust_level=req.state.trust_level,
            worker="local",
            status="error",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="INVALID_JSON"
        ))
        raise HTTPException(status_code=400, detail="INVALID_JSON")
    
    client_id = req.state.client_id
    trust_level = req.state.trust_level
    request_id = req.state.request_id
    model = payload.get("model", "")
    max_tokens = payload.get("params", {}).get("max_tokens", 2048)
    task_id = payload.get("task_id")
    
    # Use cached v2.1 policy (defensive fallback)
    policy_v21 = policy_v21_cached or load_policy_v21()
    
    # STEP 1: Trust enforcement
    ok, error_code = enforce_trust(payload, client_id, trust_level, policy_v21)
    if not ok:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        
        # Audit: Policy denied
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="local",
            status="denied",
            duration_ms=duration_ms,
            task_id=task_id,
            error_code=error_code
        ))
        
        logger.warning(f"[{request_id}] Trust enforcement failed for {client_id}: {error_code}")
        raise HTTPException(status_code=403, detail=error_code)
    
    # STEP 2: Model allowlist check
    if not allowed_model(model, policy_v21, client_id, trust_level):
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        
        # Audit: Model blocked
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="local",
            status="denied",
            duration_ms=duration_ms,
            task_id=task_id,
            error_code="MODEL_BLOCKED"
        ))
        
        allowed_models = get_model_allowlist(policy_v21, client_id, trust_level)
        logger.warning(f"[{request_id}] Model {model} blocked for {client_id} (trust={trust_level})")
        
        return JSONResponse(
            status_code=403,
            content={
                "error": "MODEL_BLOCKED",
                "model": model,
                "allowed_models": allowed_models,
                "trust_level": trust_level
            }
        )
    
    # STEP 3: Budget reserve (two-phase)
    ok, meta = await budget_manager.reserve(client_id, max_tokens)
    if not ok:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        
        # Audit: Rate limit exceeded
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="local",
            status="denied",
            duration_ms=duration_ms,
            task_id=task_id,
            error_code="RATE_LIMIT"
        ))
        
        logger.warning(f"[{request_id}] Budget exceeded for {client_id}: {meta.get('blocked_by')}")
        
        # Extract metadata from budget response
        tokens_info = meta.get("tokens", {})
        window_info = meta.get("window", {})
        blocked_by = meta.get("blocked_by", "unknown")
        
        return JSONResponse(
            status_code=429,
            content={
                "error": "RATE_LIMIT",
                "blocked_by": blocked_by,
                "message": meta.get("message", "Rate limit exceeded"),
                "suggestion": meta.get("suggestion", "Reduce prompt length or wait"),
                "tokens": tokens_info,
                "window": window_info
            },
            headers={
                "X-RateLimit-Limit-Hourly": str(tokens_info.get("hourly_limit", 0)),
                "X-RateLimit-Remaining-Hourly": str(tokens_info.get("hourly_remaining", 0)),
                "X-RateLimit-Limit-Daily": str(tokens_info.get("daily_limit", 0)),
                "X-RateLimit-Remaining-Daily": str(tokens_info.get("daily_remaining", 0)),
                "Retry-After": str(window_info.get("hourly_reset_in_sec", 3600))
            }
        )
    
    reservation_id = meta["reservation_id"]
    
    # STEP 4: Request redaction (field-selective)
    redaction_config = get_redaction_config(policy_v21)
    redacted_payload, _ = redact_payload(
        payload,
        redaction_patterns_compiled,
        redaction_config["fields"],
        redaction_config["soft_cap_bytes"]
    )
    
    # STEP 5: Call WorkerBee with retry/backoff
    try:
        start_time = time.time()
        result = await query_workerbee(
            env["WORKER_URL"],
            env["SECRET"],
            redacted_payload,
            client_id=client_id,
            trust=trust_level,
            request_id=request_id
        )
        worker_duration_ms = int((time.time() - start_time) * 1000)
        
        # Extract actual token usage from WorkerBee response
        tokens_used = result.get("tokens_used", max_tokens)
        
        # STEP 6: Budget confirm
        await budget_manager.confirm(reservation_id, tokens_used)
        
        # STEP 7: Response redaction
        redacted_result, _ = redact_payload(
            result,
            redaction_patterns_compiled,
            redaction_config["fields"],
            redaction_config["soft_cap_bytes"]
        )
        
        # STEP 8: Audit SUCCESS (end-to-end duration)
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="local",
            status="ok",
            duration_ms=duration_ms,
            task_id=task_id,
            error_code=None
        ))
        
        # STEP 9: Rate-limit headers
        usage = budget_manager.get_usage(client_id)
        
        return JSONResponse(
            status_code=200,
            content=redacted_result,
            headers={
                "X-RateLimit-Limit-Hourly": str(usage["hourly_limit"]),
                "X-RateLimit-Remaining-Hourly": str(usage["hourly_remaining"]),
                "X-RateLimit-Limit-Daily": str(usage["daily_limit"]),
                "X-RateLimit-Remaining-Daily": str(usage["daily_remaining"]),
                "X-Gateway-Duration-Ms": str(duration_ms),
                "X-Worker-Duration-Ms": str(worker_duration_ms)
            }
        )
    
    except WorkerBeeError as e:
        # STEP 10: Rollback budget on failure
        await budget_manager.rollback(reservation_id)
        
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        status = "timeout" if e.status_code == 408 else "error"
        
        # Audit: WorkerBee error
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="local",
            status=status,
            duration_ms=duration_ms,
            task_id=task_id,
            error_code=e.detail or "WORKER_ERROR"
        ))
        
        if e.status_code == 408:
            logger.error(f"[{request_id}] WorkerBee timeout for {client_id}: {e}")
            raise HTTPException(status_code=408, detail="WORKER_TIMEOUT")
        elif e.status_code >= 500:
            logger.error(f"[{request_id}] WorkerBee unavailable for {client_id}: {e}")
            raise HTTPException(status_code=503, detail="WORKER_UNAVAILABLE")
        else:
            logger.error(f"[{request_id}] WorkerBee error for {client_id}: {e}")
            raise HTTPException(status_code=500, detail="WORKER_ERROR")
    
    except Exception as e:
        # STEP 11: Rollback on unexpected error
        await budget_manager.rollback(reservation_id)
        
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        
        # Audit: Unexpected error
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="local",
            status="error",
            duration_ms=duration_ms,
            task_id=task_id,
            error_code="INTERNAL_ERROR"
        ))
        
        logger.error(f"[{request_id}] Unexpected error for {client_id}: {e}")
        raise HTTPException(status_code=500, detail="INTERNAL_ERROR")


@app.get("/stats")
async def stats(format: str = "prometheus"):
    """Metrics endpoint with Prometheus and JSON export.
    
    Query params:
        format: 'prometheus' (default) or 'json'
    
    Returns:
        Prometheus text format or JSON structure
    """
    if format == "json":
        return JSONResponse(
            status_code=200,
            content=metrics.export_json(),
            media_type="application/json"
        )
    else:
        # Prometheus text format
        prom_text = metrics.export_prometheus()
        return Response(
            content=prom_text,
            media_type="text/plain; version=0.0.4"
        )


@app.get("/")
async def root():
    """Root endpoint with basic info."""
    return {
        "service": "Gepetto Gateway",
        "version": "0.1.0",
        "endpoints": ["/health", "/stats", "/v1/local/query"]
    }
