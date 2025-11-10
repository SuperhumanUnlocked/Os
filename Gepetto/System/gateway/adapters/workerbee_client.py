"""
---
Header_Standard: "V1.4"
Title: "Worker Bee Client Adapter"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Adapters.WorkerBee"
FilePath: "Gepetto/System/gateway/adapters/workerbee_client.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "HMAC-authenticated client for Worker Bee /v1/llm/generate endpoint."
DocID: "gw-adapter-workerbee-001"
Visibility: "Visible"
Calls:
  - "Gepetto.WorkerBee.Core"
DependsOn:
  - "pip:httpx@0.25.0"
---
"""

"""
Purpose: Send authenticated requests to Worker Bee with HMAC signature
Run: Called by api/server.py for /v1/local/query routing
Dependencies: httpx, json, hmac, hashlib, base64, uuid, datetime
Error handling: Raises httpx.HTTPStatusError on non-2xx responses
Note: Sprint-1 stub - full policy enforcement in Sprint-2
"""

import json
import hmac
import hashlib
import base64
import uuid
import datetime
import httpx


def _sign(secret: bytes, body: bytes) -> str:
    """Generate HMAC-SHA256 signature and return as base64."""
    return base64.b64encode(
        hmac.new(secret, body, hashlib.sha256).digest()
    ).decode("ascii")


async def post_generate(
    worker_url: str,
    secret: bytes,
    payload: dict,
    client_id: str = "gateway",
    trust: int = 3,
    request_id: str | None = None
) -> dict:
    """
    Send authenticated request to Worker Bee /v1/llm/generate.
    
    Args:
        worker_url: Base URL of Worker Bee (e.g., http://127.0.0.1:8083)
        secret: HMAC secret for signing
        payload: Request body as dict
        client_id: Client identifier for Worker Bee logs
        trust: Trust level (1-5)
        request_id: Optional request ID for tracing
        
    Returns:
        dict: Worker Bee response JSON
        
    Raises:
        httpx.HTTPStatusError: On non-2xx response
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    
    headers = {
        "X-Client-Id": client_id,
        "X-Trust-Level": str(trust),
        "X-Request-Id": request_id or str(uuid.uuid4()),
        "X-Timestamp": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "X-Nonce": str(uuid.uuid4()),
        "X-Signature": _sign(secret, body),
        "Content-Type": "application/json",
    }
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{worker_url}/v1/llm/generate",
            headers=headers,
            content=body
        )
        response.raise_for_status()
        return response.json()
