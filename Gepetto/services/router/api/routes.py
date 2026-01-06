"""
---
Header_Standard: "V1.4"
Title: "Router API Routes"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.APIRoutes"
FilePath: "Gepetto/services/router/api/routes.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  FastAPI routes for Router service. Implements /api/models, /api/health,
  /api/chat endpoints with UI compatibility and error handling.
DocID: "abcdef1234567890a1b2c3d4e5f67890a"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.ConfigSchema"
  - "Gepetto.Services.Router.EngineSelector"
  - "Gepetto.Services.Router.HealthProbe"
  - "Gepetto.Services.Router.OllamaAdapter"
  - "Gepetto.Services.Router.APIModels"
DependsOn:
  - "pip:fastapi@0.104.1"
---
"""

from fastapi import APIRouter, HTTPException, status
from typing import Dict
import httpx
from .models import (
    ChatRequest,
    ChatResponse,
    ModelsResponse,
    HealthResponse,
    ErrorResponse,
    EngineInfo,
)


# Global router instance (will be included in main app)
router = APIRouter(prefix="/api", tags=["router"])


# ============================================================================
# /api/models - Engine List
# ============================================================================

@router.get("/models", response_model=ModelsResponse)
async def get_models():
    """
    Get list of available engines.
    
    UI polls this endpoint to populate engine dropdown.
    Returns all configured engines with availability status.
    
    Returns:
        ModelsResponse with list of EngineInfo
        
    Response Shape (CRITICAL for UI):
        {
          "engines": [
            {"id": "...", "display_name": "...", ...}
          ]
        }
    """
    # Load real config
    from ..service import get_config
    
    config = get_config()
    
    # Convert config engines to EngineInfo
    engines = [
        EngineInfo(
            id=engine.id,
            display_name=engine.display_name,
            primary=False,  # v1 doesn't use primary flag
            available=True,  # Assume available (health check is separate)
            backend=engine.backend,
            model=engine.model,
            role=engine.role,
            tags=engine.tags
        )
        for engine in config.engines
    ]
    
    return ModelsResponse(engines=engines)


# ============================================================================
# /api/health - Service Health
# ============================================================================

@router.get("/health", response_model=HealthResponse)
async def get_health():
    """
    Get service and backend health status.
    
    UI polls this every 30s to check service availability.
    Returns overall status plus per-backend health.
    
    V1 Implementation:
    - Probes all active backends in parallel (asyncio.gather)
    - Returns per-backend health status (True/False)
    - Aggregates overall status (healthy/degraded/unhealthy)
    
    Returns:
        HealthResponse with status and backend health
        
    Response Shape:
        {
          "status": "healthy|degraded|unhealthy",
          "backends": {"backend_id": true/false}
        }
    """
    import asyncio
    
    # Lazy import to avoid circular dependency
    from ..service import get_config, get_health_prober
    
    config = get_config()
    prober = get_health_prober()
    
    # Collect active backends (status == "active" is not in current schema, so probe all for now)
    # TODO: Add status field to BackendConfig in future (v2)
    active_backends = config.backends
    
    if not active_backends:
        return HealthResponse(status="unhealthy", backends={})
    
    # Probe all backends in parallel (don't serialize timeouts)
    probe_tasks = [
        prober.probe_backend(
            backend_id=backend.id,
            base_url=backend.base_url,
            health_endpoint=backend.health_endpoint
        )
        for backend in active_backends
    ]
    
    probe_results = await asyncio.gather(*probe_tasks)
    
    # Build response (simplified True/False for UI)
    backends_health = {
        backend.id: probe.healthy
        for backend, probe in zip(active_backends, probe_results)
    }
    
    # Aggregate status
    healthy_count = sum(1 for h in backends_health.values() if h)
    total_count = len(backends_health)
    
    if healthy_count == total_count:
        overall_status = "healthy"
    elif healthy_count > 0:
        overall_status = "degraded"
    else:
        overall_status = "unhealthy"
    
    return HealthResponse(
        status=overall_status,
        backends=backends_health
    )


# ============================================================================
# /api/chat - Chat Completion (Non-Streaming)
# ============================================================================

@router.post("/chat", response_model=ChatResponse)
async def post_chat(request: ChatRequest):
    """
    Handle chat completion request (non-streaming only in v1).
    
    V1 Behavioral Rules:
    1. If request.engine missing → use default_engine
    2. If request.engine unknown → HTTP 400 with ENGINE_NOT_FOUND
    3. If backend unhealthy → try fallback_engine, else HTTP 503
    4. If request.stream=true → HTTP 400 (not implemented in v1)
    
    Args:
        request: ChatRequest with messages[] and optional engine
    
    Returns:
        ChatResponse with completion
    
    Raises:
        HTTPException 400: Invalid request, engine not found, or model not found
        HTTPException 503: Backend unhealthy with no fallback
        HTTPException 504: Request timeout
    """
    # V1 Constraint: Reject streaming
    if request.stream:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "status": "error",
                "error": "Streaming not supported in v1",
                "code": "INVALID_REQUEST",
                "details": {"stream": "must be false in v1"}
            }
        )
    
    # Lazy imports to avoid circular dependencies
    from ..service import get_config, get_health_prober
    from ..core.engine import EngineSelector, EngineNotFoundError, BackendUnhealthyError
    from ..adapters.ollama import OllamaAdapter
    
    config = get_config()
    health_prober = get_health_prober()
    
    # Create engine selector
    selector = EngineSelector(
        backends={b.id: b for b in config.backends},
        engines={e.id: e for e in config.engines},
        default_engine=config.runtime.default_engine,
        health_prober=health_prober
    )
    
    # Select engine with health-based failover
    try:
        engine_selection = await selector.select_engine(engine_id=request.engine)
    except EngineNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "status": "error",
                "error": str(e),
                "code": "ENGINE_NOT_FOUND",
                "details": {"requested_engine": request.engine}
            }
        )
    except BackendUnhealthyError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "error",
                "error": str(e),
                "code": "BACKEND_UNHEALTHY",
                "details": {}
            }
        )
    
    # Create Ollama adapter for selected backend
    adapter = OllamaAdapter(
        backend_id=engine_selection["backend_id"],
        base_url=engine_selection["backend_url"],
        health_prober=health_prober
    )
    
    # Convert messages to dict format for adapter
    messages_dict = [
        {"role": msg.role, "content": msg.content}
        for msg in request.messages
    ]
    
    # Generate completion
    try:
        result = await adapter.generate(
            messages=messages_dict,
            model=engine_selection["model"],
            temperature=request.temperature or 0.7,
            max_tokens=request.max_tokens
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail={
                "status": "error",
                "error": "Request timeout",
                "code": "TIMEOUT",
                "details": {"backend_id": engine_selection["backend_id"]}
            }
        )
    except httpx.ConnectError:
        # This shouldn't happen (force_unhealthy was called), but handle it
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "error",
                "error": "Backend connection failed",
                "code": "BACKEND_UNHEALTHY",
                "details": {"backend_id": engine_selection["backend_id"]}
            }
        )
    
    # Check if result is error (MODEL_NOT_FOUND)
    if result.get("status") == "error":
        if result["code"] == "MODEL_NOT_FOUND":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result  # Already has proper error format
            )
        else:
            # Other backend errors
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=result
            )
    
    # Success - return formatted response
    return ChatResponse(
        content=result["content"],
        model=result["model"],
        engine=engine_selection["engine_id"],
        tokens=result["tokens"]
    )
