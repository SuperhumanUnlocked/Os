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
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.responses import JSONResponse
import time
import uuid

from Gepetto.System.gateway.config import load_env, load_policy
from Gepetto.System.gateway.config.hot_reload import start_policy_watcher, stop_policy_watcher, force_reload
from Gepetto.System.gateway.auth.hmac import verify_signature
from Gepetto.System.gateway.observability.health import health_with_policy
from Gepetto.System.gateway.auth.replay import NonceCache
from Gepetto.System.gateway.auth.allowlist import is_allowed, verify_api_key
from Gepetto.System.gateway.observability.health import health as health_probe
from Gepetto.System.gateway.observability.metrics import metrics
from Gepetto.System.gateway.observability.audit import init_audit_writer, record
from Gepetto.System.gateway.adapters.audit_client import AuditMeta
from Gepetto.System.gateway.adapters.workerbee_client import query_workerbee, WorkerBeeError
from Gepetto.System.gateway.policy.helpers import get_active_policy, PolicyNotReadyError
from Gepetto.System.gateway.policy.budget import TokenBudget
from Gepetto.System.gateway.policy.router import enforce_trust, allowed_model, get_model_allowlist
from Gepetto.System.gateway.policy.redaction import load_patterns, redact_payload
from Gepetto.System.gateway.policy.policy_ref import is_ready, get_policy_ref

# Note: policy/helpers provides PolicyNotReadyError and get_active_policy()
# All policy access now goes through PolicyRef (hot-reload ready)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("gateway.api")

# Load configuration (legacy allowlist check - will migrate to PolicyRef)
env = load_env()
policy = load_policy(env["POLICY_PATH"])  # Used only for allowlist during auth
nonce_cache = NonceCache()

logger.info(f"Gateway starting on port {env['PORT']}")
logger.info(f"Worker Bee URL: {env['WORKER_URL']}")
logger.info(f"CORDIS URL: {env['CORDIS_URL']}")

# Global state for policy enforcement (Sprint-2)
# Now managed via PolicyRef hot-reload (Sprint-4)
budget_manager = None
redaction_patterns_compiled = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan manager for hot-reload integration.
    
    Startup sequence:
    1. Start policy watcher (hot-reload)
    2. Force initial policy load (eager)
    3. Initialize budget manager (reads from PolicyRef)
    4. Compile redaction patterns (reads from PolicyRef)
    5. Initialize audit writer
    
    Shutdown:
    - Stop policy watcher cleanly
    """
    global budget_manager, redaction_patterns_compiled
    
    # Step 1: Start watcher
    interval_s = float(os.getenv("POLICY_WATCH_INTERVAL_S", "5"))
    await start_policy_watcher(interval_s=interval_s)
    logger.info(f"Policy watcher started (interval={interval_s}s)")
    
    # Step 2: Force initial load (eager)
    try:
        await force_reload()
        logger.info("Initial policy loaded successfully")
    except Exception as e:
        logger.error(f"Initial policy load failed: {e}")
        raise RuntimeError("Cannot start gateway without valid policy") from e
    
    # Step 3: Initialize budget manager (reads from PolicyRef)
    try:
        budget_manager = TokenBudget()
        logger.info("Budget manager initialized (PolicyRef-backed)")
    except PolicyNotReadyError as e:
        logger.error(f"Budget init failed: {e}")
        raise
    
    # Step 4: Compile redaction patterns (reads from PolicyRef)
    try:
        active_policy = get_active_policy()
        # Pass full redaction config (has .patterns attribute)
        redaction_config_dict = {"patterns": active_policy.redaction.patterns}
        redaction_patterns_compiled = load_patterns(redaction_config_dict)
        logger.info("Redaction patterns compiled (PolicyRef-backed)")
    except PolicyNotReadyError as e:
        logger.error(f"Redaction init failed: {e}")
        raise
    
    # Step 5: Initialize audit writer (Sprint-3)
    init_audit_writer(env.get("CORDIS_URL", "http://127.0.0.1:8081"))
    logger.info("Audit writer initialized (Epoptis v0.1)")
    
    logger.info(
        "gateway_startup_complete",
        extra={"watcher": "active", "interval_s": interval_s}
    )
    
    try:
        yield
    finally:
        # Shutdown: Stop watcher with safety catch
        try:
            await stop_policy_watcher()
            logger.info("Policy watcher stopped")
        except RuntimeError as e:
            logger.warning(f"Watcher shutdown skipped (loop already closed): {e}")
        logger.info("gateway_shutdown_complete")


app = FastAPI(
    title="Gepetto Gateway",
    version="0.1.0",
    description="Trust-based routing and authentication gateway",
    lifespan=lifespan
)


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
        dict: Status of gateway, cordis, workerbee, and policy readiness
    """
    # Base health with fallback
    try:
        base_health = await health_probe(env["CORDIS_URL"], env["WORKER_URL"])
    except Exception as e:
        logger.warning(f"Health probe failed: {e}")
        base_health = {
            "gateway": "ok",
            "cordis": "unreachable",
            "worker": "unreachable"
        }
    
    # Policy status from PolicyRef
    ready = is_ready()
    if ready:
        policy = get_policy_ref().get()
        base_health["policy"] = {
            "ready": True,
            "revision": policy.revision,
            "version": policy.version
        }
    else:
        base_health["policy"] = {"ready": False}
    
    return base_health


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
    
    # STEP 1: Trust enforcement (PolicyRef-backed)
    ok, error_code = enforce_trust(payload, client_id, trust_level)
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
    
    # STEP 2: Model allowlist check (PolicyRef-backed)
    if not allowed_model(model, client_id, trust_level):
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
        
        allowed_models = get_model_allowlist(client_id)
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
    
    # STEP 4: Request redaction (field-selective, PolicyRef-backed)
    # Default redaction fields
    redaction_fields = ["prompt", "response", "result"]
    redaction_soft_cap = 64 * 1024  # 64KB
    
    redacted_payload, _ = redact_payload(
        payload,
        redaction_patterns_compiled,
        redaction_fields,
        redaction_soft_cap
    )
    
    # STEP 5: Call WorkerBee with retry/backoff
    try:
        start_time = time.time()
        result = await query_workerbee(
            payload=redacted_payload,
            secret=env["SECRET"],
            worker_url=env["WORKER_URL"],
            client_id=client_id,
            trust_level=trust_level,
            request_id=request_id
        )
        worker_duration_ms = int((time.time() - start_time) * 1000)
        
        # Extract actual token usage from WorkerBee response
        tokens_used = result.get("tokens_used", max_tokens)
        
        # STEP 6: Budget confirm
        await budget_manager.confirm(reservation_id, tokens_used)
        
        # STEP 7: Response redaction (uses same config as request)
        redacted_result, _ = redact_payload(
            result,
            redaction_patterns_compiled,
            redaction_fields,
            redaction_soft_cap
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
            error_code=e.details.get("error") if e.details else "WORKER_ERROR"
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


@app.post("/v1/external/generate")
async def external_generate(req: Request):
    """
    Route authenticated request to external LLM (OpenAI) with policy enforcement.
    
    Sprint-1 Flow:
    1. Authentication (HMAC, replay, allowlist) - reuse _require_auth
    2. Simple trust level check (trust >= min_trust_level from policy)
    3. Simple model allowlist check
    4. Provider selection (explicit or auto-detect from model prefix)
    5. Call ChatGPT adapter
    6. Minimal audit (worker="external", no metadata_json)
    
    Request body (raw dict): {request_id?, provider?, model, prompt, max_tokens?, temperature?}
    Response: {request_id, mode, provider, model, text, usage, duration_ms}
    
    Raises:
        HTTPException: 400/401/403/408/429/502 with standardized error codes
    """
    # Cold-start guard
    if budget_manager is None or redaction_patterns_compiled is None:
        record(AuditMeta(
            request_id=getattr(req.state, "request_id", str(uuid.uuid4())),
            client_id=getattr(req.state, "client_id", "unknown"),
            trust_level=getattr(req.state, "trust_level", 0),
            worker="external",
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
        record(AuditMeta(
            request_id=req.state.request_id,
            client_id=req.state.client_id or "unknown",
            trust_level=req.state.trust_level,
            worker="external",
            status="error",
            duration_ms=int((time.time() - req.state.start_time) * 1000),
            task_id=None,
            error_code="INVALID_JSON"
        ))
        raise HTTPException(status_code=400, detail="INVALID_JSON")
    
    client_id = req.state.client_id
    trust_level = req.state.trust_level
    request_id = req.state.request_id
    
    # Extract request fields
    request_id_payload = payload.get("request_id") or request_id
    provider = payload.get("provider")
    model = payload.get("model")
    prompt = payload.get("prompt")
    max_tokens = payload.get("max_tokens", 512)
    temperature = payload.get("temperature", 0.7)
    
    # Validate required fields
    if not model or not prompt:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="BAD_INPUT"
        ))
        raise HTTPException(status_code=400, detail="BAD_INPUT: model and prompt required")
    
    # STEP 1: Provider selection
    if provider:
        # Explicit provider
        if provider != "openai":
            duration_ms = int((time.time() - req.state.start_time) * 1000)
            record(AuditMeta(
                request_id=request_id,
                client_id=client_id,
                trust_level=trust_level,
                worker="external",
                status="error",
                duration_ms=duration_ms,
                task_id=None,
                error_code="BAD_INPUT"
            ))
            raise HTTPException(
                status_code=400,
                detail="BAD_INPUT: Only 'openai' provider supported in Sprint-1"
            )
    else:
        # Auto-detect from model prefix
        if model.startswith("gpt-"):
            provider = "openai"
        else:
            duration_ms = int((time.time() - req.state.start_time) * 1000)
            record(AuditMeta(
                request_id=request_id,
                client_id=client_id,
                trust_level=trust_level,
                worker="external",
                status="error",
                duration_ms=duration_ms,
                task_id=None,
                error_code="BAD_INPUT"
            ))
            raise HTTPException(
                status_code=400,
                detail=f"BAD_INPUT: Cannot auto-detect provider for model '{model}'"
            )
    
    # STEP 2: Simple trust check (Sprint-1)
    try:
        policy = get_active_policy()
    except PolicyNotReadyError:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="SERVICE_NOT_READY"
        ))
        raise HTTPException(status_code=503, detail="SERVICE_NOT_READY")
    
    provider_cfg = policy.external_providers.get(provider, {})
    min_trust = provider_cfg.get("min_trust_level", 3)
    
    if trust_level < min_trust:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="denied",
            duration_ms=duration_ms,
            task_id=None,
            error_code="TRUST_LEVEL_TOO_LOW"
        ))
        logger.warning(
            f"[{request_id}] Trust level {trust_level} < {min_trust} for {client_id}"
        )
        raise HTTPException(status_code=403, detail="TRUST_LEVEL_TOO_LOW")
    
    # STEP 3: Simple model check (Sprint-1)
    allowed_models = provider_cfg.get("allowed_models", [])
    if model not in allowed_models:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="denied",
            duration_ms=duration_ms,
            task_id=None,
            error_code="MODEL_BLOCKED"
        ))
        logger.warning(f"[{request_id}] Model {model} blocked for {client_id}")
        return JSONResponse(
            status_code=403,
            content={
                "error": "MODEL_BLOCKED",
                "model": model,
                "allowed_models": allowed_models,
                "trust_level": trust_level
            }
        )
    
    # STEP 4: Call ChatGPT adapter
    from Gepetto.System.gateway.adapters.chatgpt_client import ChatGPTClient
    from Gepetto.System.gateway.adapters.external_base import (
        ExternalAuthError,
        ExternalRateLimitError,
        ExternalBadRequestError,
        ExternalUpstreamError,
        ExternalTimeoutError,
        ExternalUnknownError,
    )
    
    try:
        adapter = ChatGPTClient()
        timeout_s = float(os.getenv("UPSTREAM_TIMEOUT_S", "30"))
        
        start_adapter = time.time()
        response = await adapter.generate(
            prompt=prompt,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout_s=timeout_s
        )
        adapter_duration_ms = int((time.time() - start_adapter) * 1000)
        
        # STEP 5: Audit SUCCESS
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="ok",
            duration_ms=duration_ms,
            task_id=None,
            error_code=None
        ))
        
        return JSONResponse(
            status_code=200,
            content={
                "request_id": request_id_payload,
                "mode": "external",
                "provider": provider,
                "model": response.model,
                "text": response.text,
                "usage": {
                    "prompt_tokens": response.prompt_tokens,
                    "completion_tokens": response.completion_tokens,
                    "total_tokens": response.total_tokens
                },
                "duration_ms": adapter_duration_ms
            }
        )
    
    except ExternalAuthError as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="AUTH_FAILED"
        ))
        logger.error(f"[{request_id}] External auth failed for {client_id}: {e}")
        raise HTTPException(status_code=401, detail="AUTH_FAILED")
    
    except ExternalRateLimitError as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="RATE_LIMIT"
        ))
        logger.error(f"[{request_id}] External rate limit for {client_id}: {e}")
        raise HTTPException(status_code=429, detail="RATE_LIMIT")
    
    except ExternalBadRequestError as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="BAD_INPUT"
        ))
        logger.error(f"[{request_id}] External bad request for {client_id}: {e}")
        raise HTTPException(status_code=400, detail="BAD_INPUT")
    
    except ExternalUpstreamError as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="UPSTREAM_DOWN"
        ))
        logger.error(f"[{request_id}] External upstream error for {client_id}: {e}")
        raise HTTPException(status_code=502, detail="UPSTREAM_DOWN")
    
    except ExternalTimeoutError as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="TIMEOUT"
        ))
        logger.error(f"[{request_id}] External timeout for {client_id}: {e}")
        raise HTTPException(status_code=408, detail="TIMEOUT")
    
    except ExternalUnknownError as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
            error_code="UPSTREAM_DOWN"
        ))
        logger.error(f"[{request_id}] External unknown error for {client_id}: {e}")
        raise HTTPException(status_code=502, detail="UPSTREAM_DOWN")
    
    except Exception as e:
        duration_ms = int((time.time() - req.state.start_time) * 1000)
        record(AuditMeta(
            request_id=request_id,
            client_id=client_id,
            trust_level=trust_level,
            worker="external",
            status="error",
            duration_ms=duration_ms,
            task_id=None,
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


@app.get("/health")
async def get_health():
    """Gateway health endpoint including PolicyRef status."""
    try:
        result = await health_with_policy(
            cordis_url=env.get("CORDIS_URL", "http://127.0.0.1:8081"),
            worker_url=env.get("WORKER_URL", "http://127.0.0.1:8083"),
            mode="full",
        )
        return result
    except Exception as e:
        logger.exception("health_check_failed")
        return JSONResponse(
            status_code=503,
            content={"status": "error", "reason": str(e)},
        )


@app.get("/")
async def root():
    """Root endpoint with basic info."""
    return {
        "service": "Gepetto Gateway",
        "version": "0.1.0",
        "endpoints": ["/health", "/stats", "/v1/local/query", "/v1/external/generate"]
    }
