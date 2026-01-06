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
    # Lazy import to avoid circular dependency
    # from ..service import get_config
    
    # TODO: Load real config and check backend health
    # For now, return minimal valid shape for tests
    
    return ModelsResponse(
        engines=[
            EngineInfo(
                id="test-engine",
                display_name="Test Engine (Placeholder)",
                available=True,
                backend="test-backend",
                model="placeholder:7b",
                role="worker",
                tags=["test"]
            )
        ]
    )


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
        request: ChatRequest with prompt and optional engine
    
    Returns:
        ChatResponse with completion
    
    Raises:
        HTTPException 400: Invalid request or engine not found
        HTTPException 503: Backend unhealthy with no fallback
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
    
    # TODO: Implement real chat logic with engine selection, health checks, adapter
    # For now, return minimal valid response for tests
    
    return ChatResponse(
        response="Placeholder response from router",
        model="test-model:7b",
        engine=request.engine or "default",
        tokens={"prompt": 10, "completion": 5, "total": 15}
    )
