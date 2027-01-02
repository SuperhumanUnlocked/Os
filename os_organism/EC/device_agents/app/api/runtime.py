# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Runtime API"
# DocType: "Code"
# CodeType: "Service"
# System: "Os"
# Component: "os_organism.EC.DeviceAgents"
# FilePath: "os_organism/EC/device_agents/app/api/runtime.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: >
#   Local runtime executor endpoints: productive Heavy start and stop,
#   container status (docker inspect), typed workload observation
#   (BL-143 RuntimeObservation, with host driver/kernel facts),
#   Ollama lifecycle + discovery.
#   Agent is NOT in the inference path — lifecycle/discovery only.
# DocID: "da-runtime-001"
# Visibility: "Visible"
# Calls:
#   - "os_organism.EC.DeviceAgents.App.Core.Models"
# DependsOn:
#   - "pip:fastapi"
#   - "pip:httpx2"
#   - "system:docker-cli"
#   - "system:systemctl"
# ---
"""
Spark Agent Runtime API — Local runtime executor endpoints.

9 endpoints for OS-native runtime management:
- state: operation support, occupancy, assignment and physical identities
- Heavy start/stop: installed launch and exact incarnation
- container status: Docker container inspection (boolean, compatibility only)
- workload observation: typed physical observation with explicit uncertainty
  and incarnation identity (BL-143 reconciliation observer)
- ollama start/stop/status/models: Ollama service lifecycle + discovery

Agent is NOT in the inference path. These endpoints handle
lifecycle and discovery only.
"""

import asyncio
import hashlib
import json
import logging
import os
import subprocess

import httpx2
from fastapi import APIRouter, HTTPException, Request, Response

from ..core import agent_info, profile_inventory, resolver
from ..core.models import (
    ContainerStatusResponse,
    HeavyResult,
    HeavyStart,
    HeavyStop,
    OllamaActionResponse,
    OllamaModelsResponse,
    OllamaStatusResponse,
    RuntimeObservation,
    RuntimeState,
    TrialGuardEvidence,
    TrialStart,
    TrialStop,
)
from ..platform.linux import (
    _trial_guard,
    container_inspector,
    host_facts,
    service_manager,
)

logger = logging.getLogger("spark-agent.api.runtime")

router = APIRouter(prefix="/runtime", tags=["runtime"])

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")


def _service_ready():
    if profile_inventory.DEVELOPMENT:
        from ..platform.linux import _services

        try:
            _services.check(_services.command, development=True)
        except _services.Uncertain as exc:
            logger.warning("%s", exc)
            return False
    return True


def _observed_state():
    if not _service_ready():
        return RuntimeState(), None
    state = resolver.runtime_state()
    if not state.live_complete or state.occupancy != "PRODUCTIVE" or len(state.live) != 1:
        return state, None
    item = state.live[0]
    if item.namespace != "productive" or not item._live_revision:
        return state, None
    # Report the running label even across a profiles-only flip. Never consult
    # installed Specs or use identity-file values to grant a Device operation.
    try:
        identity = agent_info._identity_fields()
    except (AttributeError, TypeError, ValueError):
        return state, None
    fields = [identity["device_id"], identity["client_id"], item.namespace, item.profile_id,
              item.container_name, item.instance_id, item._live_revision]
    if not all(isinstance(value, str) and value.strip() for value in fields):
        return state, None
    return state, hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


@router.get("/v2/startup", include_in_schema=False)
async def startup(request: Request, response: Response):
    from ..core._startup import snapshot

    response.headers["Cache-Control"] = "no-store"
    try:
        raw, = request.headers.getlist("X-Os-Startup")
        return await snapshot(request.app.state, raw)
    except ValueError:
        raise HTTPException(409, "Startup observation unavailable") from None


@router.get("/v2/state")
async def runtime_state(response: Response) -> RuntimeState:
    """One advisory reading. /info remains the Device and release authority."""
    response.headers["Cache-Control"] = "no-store"
    response.headers['X-Os-Startup'] = '1'
    state, binding = await asyncio.to_thread(_observed_state)
    if binding:
        response.headers["X-Os-Live-Revision"] = binding
    return state


def _invoke(http, body, operation, *args):
    if not profile_inventory.DEVELOPMENT:
        return operation(*args)
    from ..core import _window

    try:
        with _window.service(http.headers.get("X-Os-Window", ""), http.url.path, http.client, body):
            return operation(*args)
    except (OSError, ValueError, TypeError, LookupError):
        raise HTTPException(409, "Window unverified") from None


async def _heavy(request, http=None):
    try:
        mutate = {TrialStop: resolver.stop_trial, TrialStart: resolver.start_trial}.get(
            type(request), resolver.mutate_productive)
        return await asyncio.to_thread(_invoke, http, request.model_dump(), mutate, request)
    except (resolver.HeavyConflict, FileExistsError):
        raise HTTPException(status_code=409, detail="Heavy conflict") from None
    except profile_inventory.HeavyRefusal as exc:
        logger.warning("Heavy refused: %s", exc)
        status = 424 if isinstance(exc, profile_inventory.OccupancyUnresolved) else 409
        raise HTTPException(status_code=status, detail=str(exc)) from None
    except resolver.HeavyUncertain:
        raise HTTPException(status_code=424, detail="Heavy outcome unverified") from None


@router.post("/v2/heavy/start")
async def heavy_start(request: HeavyStart | TrialStart, http: Request = None) -> HeavyResult:
    return await _heavy(request, http)


@router.get("/v2/trial")
async def describe_trial(response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        if not await asyncio.to_thread(_service_ready):
            raise ValueError("service prerequisites unavailable")
        detail, protection = await asyncio.to_thread(resolver.describe_trial, with_protection=True)
        if "_context" in detail:
            response.headers["X-Os-Trial-Context"] = str(detail.pop("_context"))
        response.headers["X-Os-Trial-Protection"] = protection
        return detail
    except Exception:
        raise HTTPException(status_code=424, detail="Trial binding unverified") from None


@router.get("/v2/trial/guard")
async def trial_guard(response: Response) -> TrialGuardEvidence:
    """Independent local diagnostic, also readable during a pending start."""
    response.headers["Cache-Control"] = "no-store"
    try:
        return await asyncio.to_thread(_trial_guard.evidence)
    except Exception:
        raise HTTPException(status_code=424, detail="Trial guard unverified") from None


@router.post("/v2/heavy/stop")
async def heavy_stop(request: HeavyStop | TrialStop, http: Request = None) -> HeavyResult:
    return await _heavy(request, http)


@router.get("/container/{name}/running", response_model=ContainerStatusResponse)
async def container_running(name: str) -> ContainerStatusResponse:
    """
    Check if a Docker container is running via docker inspect.

    COMPATIBILITY ENDPOINT — kept byte-identical although the Router no longer
    calls it, so no other Agent API client breaks. It is NOT a legal BL-143
    reconciliation observer: a bool cannot report uncertainty (a timed-out
    probe and a dead workload both answer False) and carries no incarnation
    identity. Any reconciler uses /runtime/workload/{name}/observation below.
    """
    # IC-4: offloaded to a thread; the docker touchpoint lives behind the seam.
    running = await asyncio.to_thread(_service_ready) and await asyncio.to_thread(
        container_inspector.container_running, name)
    return ContainerStatusResponse(name=name, running=running)


@router.get("/workload/{name}/observation", response_model=RuntimeObservation)
async def observe_workload(name: str) -> RuntimeObservation:
    """
    Typed physical observation of one workload (BL-143 reconciliation observer).

    Reports presence (ALIVE / ABSENT / INDETERMINATE) with an incarnation
    identity whenever ALIVE, an independent readiness axis, and the physical
    evidence behind the verdict. Uncertainty is a first-class answer: the
    observer never converts a failed probe into ABSENT.

    Always HTTP 200 — the adapter is total, and an inability to observe is
    reported inside the contract as INDETERMINATE rather than as an HTTP error,
    so the caller parses one shape instead of two.

    The host facts (driver, kernel) ride along whatever the verdict: they
    describe the host, not the workload. They were read once, at agent start;
    this route reports that reading and never waits for one.
    """
    # IC-4: offloaded to a thread; the docker touchpoint stays behind the seam.
    if await asyncio.to_thread(_service_ready):
        observation = await asyncio.to_thread(container_inspector.observe_container, name)
    else:
        observation = container_inspector.new_observation(
            name, container_inspector.PresenceState.INDETERMINATE, facts={},
            diagnostic="service prerequisites unavailable")
    return observation.model_copy(update={"host_facts": host_facts.current_host_facts()})


# --- Ollama endpoints ---

@router.post("/v2/ollama/start", response_model=OllamaActionResponse)
async def ollama_start(http: Request = None) -> OllamaActionResponse:
    """Start Ollama service via systemctl."""
    try:
        if profile_inventory.DEVELOPMENT:
            result = await asyncio.to_thread(_invoke, http, {}, resolver.start_ollama)
        else:
            result = await asyncio.to_thread(resolver.start_ollama)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        raise HTTPException(status_code=409, detail="Ollama start unverified") from None
    success = result.returncode == 0
    msg = "Ollama started" if success else "Failed to start Ollama"
    return OllamaActionResponse(success=success, message=msg)


@router.post("/ollama/stop", response_model=OllamaActionResponse)
async def ollama_stop(http: Request = None) -> OllamaActionResponse:
    """Stop Ollama service via systemctl."""
    try:
        if profile_inventory.DEVELOPMENT:
            result = await asyncio.to_thread(_invoke, http, {}, resolver.stop_ollama)
        else:
            result = await asyncio.to_thread(resolver.stop_ollama)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HTTPException(status_code=409, detail="Ollama stop unverified") from None
    success = result.returncode == 0
    msg = "Ollama stopped" if success else f"Failed to stop Ollama: {result.stderr.strip()}"
    return OllamaActionResponse(success=success, message=msg)


@router.get("/ollama/status", response_model=OllamaStatusResponse)
async def ollama_status() -> OllamaStatusResponse:
    """Check Ollama service status via systemctl is-active."""
    result = await asyncio.to_thread(service_manager.service_status, "ollama")
    status_text = result.stdout.strip()
    return OllamaStatusResponse(active=(status_text == "active"), status=status_text)


@router.get("/ollama/models", response_model=OllamaModelsResponse)
async def ollama_models() -> OllamaModelsResponse:
    """
    Proxy to Ollama GET /api/tags for model discovery.

    IC-11: Distinguishes unreachable from empty:
    - reachable=true + models=[] → valid (no models installed), HTTP 200
    - reachable=false → HTTP 503
    """
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{OLLAMA_BASE_URL}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = data.get("models", [])
            return OllamaModelsResponse(models=models, reachable=True)
    except Exception as e:
        logger.warning(f"Ollama unreachable: {e}")
        raise HTTPException(
            status_code=503,
            detail=OllamaModelsResponse(models=[], reachable=False).model_dump(),
        ) from e
