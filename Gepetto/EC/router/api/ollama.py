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

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import httpx

from ..config.runtimes_schema import RuntimesConfig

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

class OllamaModelResponse(BaseModel):
    """Single model in models list."""
    id: str
    display: str


class OllamaModelsResponse(BaseModel):
    """Response for GET /api/ollama/models."""
    models: list[OllamaModelResponse]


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
async def get_models():
    """
    List curated Ollama models.
    
    Returns the curated model list from runtimes.yaml.
    (Hybrid mode with discovered models is 2.9.2.3)
    """
    config = _get_config()
    
    models = [
        OllamaModelResponse(id=m.id, display=m.display)
        for m in config.runtimes.ollama.models
    ]
    
    return OllamaModelsResponse(models=models)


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
