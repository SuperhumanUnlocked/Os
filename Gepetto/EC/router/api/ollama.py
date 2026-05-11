"""
---
Header_Standard: "V1.4"
Title: "Ollama API Endpoints"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.API.Ollama"
FilePath: "Gepetto/services/router/api/ollama.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  FastAPI routes for Ollama runtime. Provides endpoints for
  model listing and chat. Regression for existing UI functionality.
DocID: "api-ollama-2925-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:httpx@0.25.0"
---

"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
import httpx

from ..config.runtimes_schema import RuntimesConfig
from ..dtos.ui import (
    OllamaDaemonStartResponse,
    OllamaDaemonStatusResponse,
    OllamaDaemonStopResponse,
    OllamaModelResponse,
    OllamaModelsResponse,
)

logger = logging.getLogger(__name__)

# Router instance
router = APIRouter(prefix="/api/ollama", tags=["ollama"])

# Config reference (set via dependency injection at startup)
_config: Optional[RuntimesConfig] = None


def set_config(config: RuntimesConfig) -> None:
    """
    Inject RuntimesConfig instance.
    
    Called from service.py during startup.
    """
    global _config
    _config = config
    logger.info("Config injected into Ollama API")


def _get_config() -> RuntimesConfig:
    """Get config or raise 503 if not initialized."""
    if _config is None:
        raise HTTPException(
            status_code=503,
            detail="Ollama config not initialized"
        )
    return _config


# =============================================================================
# Request/Response Models
# =============================================================================

class OllamaChatRequest(BaseModel):
    """Request for POST /api/ollama/chat."""
    model: str = Field(..., description="Model ID to use")
    messages: list[dict] = Field(..., description="Chat messages")
    temperature: float = Field(default=0.7, description="Sampling temperature")
    max_tokens: int = Field(default=2048, description="Max tokens (ignored by Ollama, for compatibility)")


class OllamaChatResponse(BaseModel):
    """Response for POST /api/ollama/chat."""
    content: str
    model: str
    tokens: dict


# =============================================================================
# GET /api/ollama/models
# =============================================================================

@router.get("/models", response_model=OllamaModelsResponse)
async def get_models(request: Request):
    """
    List installed Ollama models via Agent2.

    AP-11: Proxies to Agent2 /runtime/ollama/models which queries Ollama /api/tags.
    Returns installed models with id (tag) and display name.
    """
    agent_url = _get_agent_url(request)
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{agent_url}/runtime/ollama/models")
            resp.raise_for_status()
        data = resp.json()
        raw_models = data.get("models", [])
        models = [
            OllamaModelResponse(
                id=m.get("name", m.get("model", "unknown")),
                display=m.get("name", m.get("model", "unknown"))
            )
            for m in raw_models
        ]
        return OllamaModelsResponse(models=models)
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail="Agent2 error")
    except Exception as e:
        logger.warning(f"Failed to fetch Ollama models from Agent2: {e}")
        raise HTTPException(status_code=503, detail="Agent2 unreachable")


# =============================================================================
# POST /api/ollama/chat
# =============================================================================

@router.post("/chat", response_model=OllamaChatResponse)
async def chat(request: OllamaChatRequest):
    """
    Chat with Ollama.
    
    Proxies to Ollama's /api/chat endpoint.
    
    Errors:
    - 502: Ollama not reachable or error
    - 504: Ollama timeout
    """
    config = _get_config()
    endpoint = config.runtimes.ollama.endpoint
    
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{endpoint}/api/chat",
                json={
                    "model": request.model,
                    "messages": request.messages,
                    "options": {
                        "temperature": request.temperature,
                        "num_predict": request.max_tokens,  # AP-9: max_tokens → num_predict (Triangle Review override)
                    },
                    "stream": False
                }
            )
        
        if response.status_code != 200:
            logger.warning(f"Ollama returned {response.status_code}: {response.text[:200]}")
            raise HTTPException(
                status_code=502,
                detail=f"Ollama error: HTTP {response.status_code}"
            )
        
        data = response.json()
        
        # Extract response
        content = data.get("message", {}).get("content", "")
        
        return OllamaChatResponse(
            content=content,
            model=request.model,
            tokens={
                "prompt": data.get("prompt_eval_count", 0),
                "completion": data.get("eval_count", 0),
                "total": data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
            }
        )
    
    except httpx.TimeoutException:
        logger.warning("Ollama timeout")
        raise HTTPException(status_code=504, detail="Ollama timeout")
    
    except httpx.ConnectError as e:
        logger.warning(f"Ollama connection error: {e}")
        raise HTTPException(status_code=502, detail="Ollama not reachable")
    
    except HTTPException:
        raise
    
    except Exception as e:
        logger.exception("Unexpected error in Ollama chat")
        raise HTTPException(status_code=502, detail=f"Ollama error: {type(e).__name__}")


# =============================================================================
# Ollama Lifecycle — AP-12a
# Thin proxies to Agent2 /runtime/ollama/* endpoints.
# Agent URL from app.state (set in service.py lifespan).
# S0 is NOT updated here (Ollama stays "registered"). See AP-12b.
# =============================================================================


def _get_agent_url(request: Request) -> str:
    """Get Agent2 URL from app.state or raise 503."""
    url = getattr(request.app.state, "agent_url", None)
    if not url:
        raise HTTPException(
            status_code=503,
            detail="Agent URL not configured — cannot manage Ollama lifecycle",
        )
    return url


@router.post("/start", response_model=OllamaDaemonStartResponse)
async def start_ollama(request: Request):
    """Start Ollama daemon via Agent2 (systemctl start ollama).

    AP-12a: Thin proxy, no S0 status change.
    """
    agent_url = _get_agent_url(request)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{agent_url}/runtime/ollama/start")
            resp.raise_for_status()
        logger.info("Ollama daemon started via Agent2")
        return OllamaDaemonStartResponse(status="started")
    except httpx.HTTPStatusError as e:
        logger.warning("Agent2 Ollama start failed: %s", e.response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Agent2 returned {e.response.status_code}",
        )
    except httpx.ConnectError:
        logger.warning("Agent2 unreachable for Ollama start")
        raise HTTPException(status_code=503, detail="Agent2 unreachable")
    except httpx.TimeoutException:
        logger.warning("Agent2 timeout for Ollama start")
        raise HTTPException(status_code=504, detail="Agent2 timeout")


@router.post("/stop", response_model=OllamaDaemonStopResponse)
async def stop_ollama(request: Request):
    """Stop Ollama daemon via Agent2 (systemctl stop ollama).

    AP-12a: Thin proxy, no S0 status change.
    """
    agent_url = _get_agent_url(request)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{agent_url}/runtime/ollama/stop")
            resp.raise_for_status()
        logger.info("Ollama daemon stopped via Agent2")
        return OllamaDaemonStopResponse(status="stopped")
    except httpx.HTTPStatusError as e:
        logger.warning("Agent2 Ollama stop failed: %s", e.response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Agent2 returned {e.response.status_code}",
        )
    except httpx.ConnectError:
        logger.warning("Agent2 unreachable for Ollama stop")
        raise HTTPException(status_code=503, detail="Agent2 unreachable")
    except httpx.TimeoutException:
        logger.warning("Agent2 timeout for Ollama stop")
        raise HTTPException(status_code=504, detail="Agent2 timeout")


@router.get("/status", response_model=OllamaDaemonStatusResponse)
async def ollama_status(request: Request):
    """Ollama daemon status via Agent2."""
    agent_url = _get_agent_url(request)
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{agent_url}/runtime/ollama/status")
            resp.raise_for_status()
        payload = resp.json()
        try:
            return OllamaDaemonStatusResponse.model_validate(
                {"active": payload["active"]}
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            logger.warning(
                "Agent2 ollama status response failed shape validation",
                exc_info=True,
            )
            raise HTTPException(
                status_code=502,
                detail={
                    "error": "invalid_agent_status_response",
                    "message": "Agent2 status response did not contain required boolean field 'active'.",
                },
            )
    except httpx.HTTPStatusError as e:
        logger.warning("Agent2 Ollama status failed: %s", e.response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Agent2 returned {e.response.status_code}",
        )
    except httpx.ConnectError:
        logger.warning("Agent2 unreachable for Ollama status")
        raise HTTPException(status_code=503, detail="Agent2 unreachable")
    except httpx.TimeoutException:
        logger.warning("Agent2 timeout for Ollama status")
        raise HTTPException(status_code=504, detail="Agent2 timeout")

