"""Router routes for engines, cached health and independent own-code identity."""

from fastapi import APIRouter, Response

from os_organism.persistence.state_root import own_release, release_label

# ``release_label`` is re-exported for ``service.py`` (OpenAPI ``info.version``
# and the root body), so the Router keeps its one persistence edge (this module).
__all__ = ["router", "release_label"]

from ..dtos.ui import EngineInfo, ModelsResponse
from .models import HealthResponse, OsReleaseResponse

router = APIRouter(prefix="/api", tags=["router"])


def assessment_snapshot():
    """Resolve both instance paths on demand through the Router persistence edge."""
    from os_organism.EC.bootstrap.spawn import instance_window_name
    from os_organism.persistence.state_root import logs_dir, store_dir

    return store_dir("assessment") / "trial-candidates.v1.json", instance_window_name(logs_dir())


@router.get("/release", response_model=OsReleaseResponse)
def get_os_release(response: Response) -> OsReleaseResponse:
    """Project the executing code, never configured state or production admission.

    Read on each request; callers decide when to refresh. Filesystem/manifest
    failures are unknown, while programming defects remain visible as failures.
    """
    response.headers["Cache-Control"] = "no-store"
    own = own_release()
    return OsReleaseResponse(kind=own.kind, tag=own.tag, rehearsal=own.rehearsal)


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
    - "stopped": All required backends deliberately stopped (benign)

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
        get_runtime_manager,
    )

    config = get_config()
    if getattr(getattr(get_runtime_manager(), "trial", None), "window", None) is not None:
        return HealthResponse(status="starting", backends={backend.id: None for backend in config.backends})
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
    required_unknown = sum(1 for b in required_backends if backends_health[b.id] is None)
    required_stopped = sum(1 for b in required_backends if backends_health[b.id] == "stopped")

    optional_unhealthy = sum(1 for b in optional_backends if backends_health[b.id] is False)
    optional_unknown = sum(1 for b in optional_backends if backends_health[b.id] is None)

    total_required = len(required_backends)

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
