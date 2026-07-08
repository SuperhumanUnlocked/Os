"""
---
Header_Standard: "V1.4"
Title: "Router API Routes"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.APIRoutes"
FilePath: "Gepetto/EC/router/api/routes.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  FastAPI routes for Router service. Implements /api/models, /api/health,
  /api/chat endpoints with UI compatibility and error handling.
DocID: "abcdef1234567890a1b2c3d4e5f67890a"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.ConfigSchema"
  - "Gepetto.EC.Router.EngineSelector"
  - "Gepetto.EC.Router.HealthProbe"
  - "Gepetto.EC.Router.OllamaAdapter"
  - "Gepetto.EC.Router.APIModels"
DependsOn:
  - "pip:fastapi@0.104.1"
---
"""

from fastapi import APIRouter, HTTPException, status
from typing import Dict
import httpx
from ..dtos.ui import EngineInfo, ModelsResponse
from .models import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    ErrorResponse,
)


router = APIRouter(prefix="/api", tags=["router"])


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
    from ..service import get_config
    
    config = get_config()
    
    engines = [
        EngineInfo(
            id=engine.id,
            display_name=engine.display_name,
            primary=engine.primary,
            available=engine.enabled,
            backend=engine.backend,
            model=engine.model,
            role=engine.role,
            tags=engine.tags
        )
        for engine in config.engines
    ]
    
    return ModelsResponse(engines=engines)


@router.get("/health", response_model=HealthResponse)
async def get_health():
    """
    Get service and backend health status.
    
    Returns CACHED results immediately (< 100ms).
    Triggers background refresh if cache stale.
    Never blocks on network I/O.
    
    UI polls this every 30s to check service availability.
    Returns overall status plus per-backend health.
    
    Status Values:
    - "starting": Cold start, backends not yet probed (healthy=None)
    - "healthy": All required backends up
    - "degraded": Some backends up, some down
    - "unhealthy": All required backends down
    - "stopped": All required backends deliberately stopped (BL-102, benign)

    Returns:
        HealthResponse with status and backend health

    Response Shape:
        {
          "status": "starting|healthy|degraded|unhealthy|stopped",
          "backends": {"backend_id": true/false/null/"stopped"}
        }
    """
    import asyncio
    
    # Lazy import to avoid circular dependency
    from ..service import (
        get_config,
        get_health_prober,
        get_ollama_desired_state_store,
    )

    config = get_config()
    prober = get_health_prober()
    desired_store = get_ollama_desired_state_store()

    active_backends = config.backends

    if not active_backends:
        return HealthResponse(status="unhealthy", backends={})

    # Get cached results IMMEDIATELY (no network I/O)
    backends_health = {}
    refresh_tasks = []

    for backend in active_backends:
        cached_probe = prober.get_cached_health(backend.id)
        # Benign "stopped" is distinct from the True/False/None probe tri-state.
        backends_health[backend.id] = (
            "stopped" if cached_probe.stopped else cached_probe.healthy
        )

        # Resolve desired-state for lifecycle-managed backends. The accessor
        # collapses absent-row / read-error to "running", so only a successful
        # read of "stopped" gates the probe (fail-loud invariant); unmanaged
        # backends pass desired_state=None (behaviour unchanged).
        desired_state = None
        if (
            backend.lifecycle == "managed"
            and backend.runtime_id
            and desired_store is not None
        ):
            desired_state = desired_store.read_desired_state(backend.runtime_id)

        if prober.is_cache_stale(backend.id):
            refresh_tasks.append(
                prober.refresh_backend_health(
                    backend_id=backend.id,
                    base_url=backend.base_url,
                    health_endpoint=backend.health_endpoint,
                    required=backend.required,  # for log level
                    desired_state=desired_state,
                )
            )

    # fire-and-forget
    if refresh_tasks:
        # each is a coroutine
        for task in refresh_tasks:
            asyncio.create_task(task)

    # Aggregate status (only required backends count for unhealthy)
    required_backends = [b for b in active_backends if b.required]
    optional_backends = [b for b in active_backends if not b.required]

    required_healthy = sum(1 for b in required_backends if backends_health[b.id] is True)
    required_unhealthy = sum(1 for b in required_backends if backends_health[b.id] is False)
    required_unknown = sum(1 for b in required_backends if backends_health[b.id] is None)
    required_stopped = sum(1 for b in required_backends if backends_health[b.id] == "stopped")

    optional_healthy = sum(1 for b in optional_backends if backends_health[b.id] is True)
    optional_unhealthy = sum(1 for b in optional_backends if backends_health[b.id] is False)
    optional_unknown = sum(1 for b in optional_backends if backends_health[b.id] is None)

    total_required = len(required_backends)
    total_optional = len(optional_backends)

    # status derives from required-backend health; optional only downgrades to
    # degraded. "stopped" is benign (downgrade-neutral): it folds in with
    # healthy so a stopped required backend never yields unhealthy/degraded, and
    # surfaces as the aggregate "stopped" only when EVERY required backend is
    # stopped (nothing else unhealthy/unknown).
    required_ok = required_healthy + required_stopped

    if total_required == 0:
        overall_status = "degraded"
    elif required_stopped == total_required:
        overall_status = "stopped"
    elif required_unknown == total_required:
        overall_status = "starting"
    elif required_ok == total_required:
        if optional_unhealthy > 0 or optional_unknown > 0:
            overall_status = "degraded"
        else:
            overall_status = "healthy"
    elif required_ok > 0:
        overall_status = "degraded"
    else:
        overall_status = "unhealthy"

    return HealthResponse(
        status=overall_status,
        backends=backends_health
    )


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
    
    selector = EngineSelector(
        backends={b.id: b for b in config.backends},
        engines={e.id: e for e in config.engines},
        default_engine=config.runtime.default_engine,
        health_prober=health_prober
    )
    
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
    
    adapter = OllamaAdapter(
        backend_id=engine_selection["backend_id"],
        base_url=engine_selection["backend_url"],
        health_prober=health_prober
    )
    
    messages_dict = [
        {"role": msg.role, "content": msg.content}
        for msg in request.messages
    ]
    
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
    
    if result.get("status") == "error":
        if result["code"] == "MODEL_NOT_FOUND":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=result
            )
    
    return ChatResponse(
        content=result["content"],
        model=result["model"],
        engine=engine_selection["engine_id"],
        tokens=result["tokens"]
    )
