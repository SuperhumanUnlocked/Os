"""
---
Header_Standard: "V1.4"
Title: "Worker Bee Client Adapter with Retry"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Gateway.Adapters.WorkerBee"
FilePath: "Gepetto/System/gateway/adapters/workerbee_client.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "HMAC-authenticated client for Worker Bee /v1/llm/generate with retry/backoff and timeout handling."
DocID: "gw-adapter-workerbee-002"
Visibility: "Visible"
Calls: ["Gepetto.WorkerBee.Core"]
DependsOn: ["pip:httpx@0.25.0"]
---
"""

"""Worker Bee client adapter with HMAC authentication and retry logic.

Provides:
- HMAC-SHA256 signature generation
- Retry with exponential backoff
- Configurable timeout
- Detailed error handling

Example:
    secret = os.environ["GATEWAY_HMAC_SECRET"].encode()
    
    try:
        response = await query_workerbee(
            payload={"prompt": "Hello", "model": "qwen2.5:7b-instruct"},
            secret=secret,
            timeout=12.0,
            retries=2
        )
        tokens_used = response["tokens_used"]
    except WorkerBeeError as e:
        # Handle 4xx/5xx errors
        print(f"WorkerBee error: {e.status_code} - {e.message}")
"""

import json
import hmac
import hashlib
import base64
import uuid
import asyncio
from datetime import datetime, timezone
from typing import Dict, Optional
import httpx

__version__ = "2.0.0"

__all__ = ["query_workerbee", "WorkerBeeError"]


class WorkerBeeError(Exception):
    """Exception raised for WorkerBee request failures.
    
    Attributes:
        status_code: HTTP status code (or None for network errors)
        message: Error message
        details: Optional error details from response
    """
    
    def __init__(self, status_code: Optional[int], message: str, details: Optional[Dict] = None):
        self.status_code = status_code
        self.message = message
        self.details = details or {}
        super().__init__(f"WorkerBee error {status_code}: {message}")


def _sign(secret: bytes, body: bytes) -> str:
    """Generate HMAC-SHA256 signature and return as base64.
    
    Args:
        secret: HMAC secret key
        body: Request body bytes
        
    Returns:
        Base64-encoded signature
    """
    return base64.b64encode(
        hmac.new(secret, body, hashlib.sha256).digest()
    ).decode("ascii")


async def query_workerbee(
    payload: Dict,
    secret: bytes,
    worker_url: str = "http://127.0.0.1:8083",
    timeout: float = 12.0,
    retries: int = 2,
    client_id: str = "gateway",
    trust_level: int = 3,
    request_id: Optional[str] = None
) -> Dict:
    """Send authenticated request to Worker Bee with retry logic.
    
    Implements exponential backoff: 0.5s, 1s, 2s between retries.
    Retries on network errors and 5xx responses, not on 4xx.
    
    Args:
        payload: Request body as dict (must contain "prompt" and "model")
        secret: HMAC secret for signing
        worker_url: Base URL of Worker Bee (default: http://127.0.0.1:8083)
        timeout: Request timeout in seconds (default: 12.0)
        retries: Number of retry attempts (default: 2)
        client_id: Client identifier for logs (default: "gateway")
        trust_level: Trust level 1-5 (default: 3)
        request_id: Optional request ID for tracing
        
    Returns:
        Worker Bee response dict containing:
        - "result": Generated text
        - "tokens_used": Actual token count
        - "mode": "local" or "escalated"
        - "duration_ms": Processing time
        
    Raises:
        WorkerBeeError: On request failure or timeout
        
    Example:
        >>> response = await query_workerbee(
        ...     payload={"prompt": "Hello", "model": "qwen2.5:7b-instruct"},
        ...     secret=b"secret123"
        ... )
        >>> response["tokens_used"]
        42
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_id = request_id or str(uuid.uuid4())
    
    headers = {
        "X-Client-Id": client_id,
        "X-Trust-Level": str(trust_level),
        "X-Request-Id": req_id,
        "X-Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "X-Nonce": str(uuid.uuid4()),
        "X-Signature": _sign(secret, body),
        "Content-Type": "application/json",
    }
    
    last_error = None
    backoff_delays = [0.5, 1.0, 2.0]  # Exponential backoff
    
    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    f"{worker_url}/v1/llm/generate",
                    headers=headers,
                    content=body
                )
                
                # 4xx errors = don't retry (client error)
                if 400 <= response.status_code < 500:
                    error_detail = response.json() if response.content else {}
                    raise WorkerBeeError(
                        status_code=response.status_code,
                        message=error_detail.get("error", "Client error"),
                        details=error_detail
                    )
                
                # 5xx errors = retry
                if response.status_code >= 500:
                    last_error = WorkerBeeError(
                        status_code=response.status_code,
                        message=f"Server error (attempt {attempt + 1}/{retries + 1})",
                        details={}
                    )
                    
                    # Retry with backoff if attempts remaining
                    if attempt < retries:
                        await asyncio.sleep(backoff_delays[min(attempt, len(backoff_delays) - 1)])
                        continue
                    else:
                        raise last_error
                
                # 2xx success
                return response.json()
                
        except httpx.TimeoutException as e:
            last_error = WorkerBeeError(
                status_code=408,
                message=f"Request timeout after {timeout}s (attempt {attempt + 1}/{retries + 1})",
                details={"timeout": timeout}
            )
            
            # Retry with backoff if attempts remaining
            if attempt < retries:
                await asyncio.sleep(backoff_delays[min(attempt, len(backoff_delays) - 1)])
                continue
            else:
                raise last_error
                
        except httpx.ConnectError as e:
            last_error = WorkerBeeError(
                status_code=503,
                message=f"Connection failed to {worker_url} (attempt {attempt + 1}/{retries + 1})",
                details={"worker_url": worker_url}
            )
            
            # Retry with backoff if attempts remaining
            if attempt < retries:
                await asyncio.sleep(backoff_delays[min(attempt, len(backoff_delays) - 1)])
                continue
            else:
                raise last_error
                
        except Exception as e:
            # Unexpected errors = don't retry
            raise WorkerBeeError(
                status_code=None,
                message=f"Unexpected error: {type(e).__name__}",
                details={"exception": str(e)}
            )
    
    # Should never reach here, but just in case
    if last_error:
        raise last_error
    raise WorkerBeeError(None, "Unknown error in retry loop", {})


async def post_generate(
    worker_url: str,
    secret: bytes,
    payload: dict,
    client_id: str = "gateway",
    trust: int = 3,
    request_id: str | None = None
) -> dict:
    """Legacy function for backward compatibility with Sprint-1.
    
    Deprecated: Use query_workerbee() instead.
    
    Args:
        worker_url: Base URL of Worker Bee
        secret: HMAC secret
        payload: Request body dict
        client_id: Client identifier
        trust: Trust level
        request_id: Optional request ID
        
    Returns:
        Worker Bee response dict
    """
    return await query_workerbee(
        payload=payload,
        secret=secret,
        worker_url=worker_url,
        client_id=client_id,
        trust_level=trust,
        request_id=request_id
    )
