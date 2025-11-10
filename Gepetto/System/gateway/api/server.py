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
Summary: "FastAPI server with HMAC auth, routing to Worker Bee and CORDIS."
DocID: "gw-api-server-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Gateway.Config"
  - "Gepetto.Gateway.Auth.HMAC"
  - "Gepetto.Gateway.Auth.Replay"
  - "Gepetto.Gateway.Auth.Allowlist"
  - "Gepetto.Gateway.Observability.Health"
  - "Gepetto.Gateway.Adapters.WorkerBee"
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
---
"""

"""
Purpose: FastAPI gateway with HMAC authentication and request routing
Run: uvicorn Gepetto.System.gateway.api.server:app --host 127.0.0.1 --port 8082
Dependencies: FastAPI, uvicorn, all gateway modules
Error handling: Returns 401/403/408/500/503 with standardized error codes
"""

import json
import datetime
import logging
from fastapi import FastAPI, Request, HTTPException
from ..config import load_env, load_policy
from ..auth.hmac import verify_signature
from ..auth.replay import NonceCache
from ..auth.allowlist import is_allowed, verify_api_key
from ..observability.health import health as health_probe
from ..adapters.workerbee_client import post_generate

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
        logger.warning(f"Unknown client rejected: {client_id}")
        raise HTTPException(status_code=403, detail="FORBIDDEN")
    
    if not verify_api_key(client_id, api_key, policy):
        logger.warning(f"Invalid API key for client: {client_id}")
        raise HTTPException(status_code=403, detail="FORBIDDEN")
    
    # Validate timestamp (±60 seconds)
    try:
        request_time = datetime.datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        raise HTTPException(status_code=401, detail="STALE_REQUEST")
    
    drift = abs((datetime.datetime.utcnow() - request_time).total_seconds())
    if drift > 60:
        logger.warning(f"Timestamp drift {drift}s exceeds limit for {client_id}")
        raise HTTPException(status_code=401, detail="STALE_REQUEST")
    
    # Check for replay attack
    if not nonce_cache.check_and_add(nonce):
        logger.warning(f"Replay detected for client {client_id}: nonce {nonce}")
        raise HTTPException(status_code=401, detail="REPLAY_DETECTED")
    
    # Verify HMAC signature
    if not verify_signature(env["SECRET"], body_bytes, signature):
        logger.warning(f"Invalid signature for client {client_id}")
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
    Route authenticated request to Worker Bee.
    
    Request body: {task_id, prompt, model, params}
    Response: {task_id, result, mode, duration_ms, worker}
    
    Raises:
        HTTPException: 401/403 for auth failures, 500 for internal errors
    """
    body = await req.body()
    _require_auth(req, body)
    
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="INVALID_JSON")
    
    trust_level = int(req.headers.get("X-Trust-Level", "3"))
    request_id = req.headers.get("X-Request-Id")
    
    try:
        result = await post_generate(
            env["WORKER_URL"],
            env["SECRET"],
            payload,
            client_id="gateway",
            trust=trust_level,
            request_id=request_id
        )
        return result
    except Exception as e:
        logger.error(f"Worker Bee request failed: {e}")
        raise HTTPException(status_code=503, detail="WORKERBEE_UNAVAILABLE")


@app.get("/")
async def root():
    """Root endpoint with basic info."""
    return {
        "service": "Gepetto Gateway",
        "version": "0.1.0",
        "endpoints": ["/health", "/v1/local/query"]
    }
