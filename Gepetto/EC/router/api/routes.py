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
  FastAPI routes for Router service. Implements /api/models and /api/health
  with UI compatibility.
DocID: "abcdef1234567890a1b2c3d4e5f67890a"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.ConfigSchema"
  - "Gepetto.EC.Router.HealthProbe"
  - "Gepetto.EC.Router.APIModels"
DependsOn:
  - "pip:fastapi@0.104.1"
---
"""

from fastapi import APIRouter
from ..dtos.ui import EngineInfo, ModelsResponse
from .models import HealthResponse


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
