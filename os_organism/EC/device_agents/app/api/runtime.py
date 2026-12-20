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
#   Local runtime executor endpoints: exec-script (profile scripts),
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

7 endpoints for OS-native runtime management:
- exec-script: Run profile scripts locally
- container status: Docker container inspection (boolean, compatibility only)
- workload observation: typed physical observation with explicit uncertainty
  and incarnation identity (BL-143 reconciliation observer)
- ollama start/stop/status/models: Ollama service lifecycle + discovery

Agent is NOT in the inference path. These endpoints handle
lifecycle and discovery only.
"""

import asyncio
import logging
import os
import subprocess
from pathlib import Path

import httpx2
from fastapi import APIRouter, HTTPException

from ..core import profile_inventory, resolver
from ..core.models import (
    ContainerStatusResponse,
    ExecScriptRequest,
    ExecScriptResponse,
    OllamaActionResponse,
    OllamaModelsResponse,
    OllamaStatusResponse,
    RuntimeObservation,
)
from ..platform.linux import container_inspector, host_facts, service_manager

logger = logging.getLogger("spark-agent.api.runtime")

router = APIRouter(prefix="/runtime", tags=["runtime"])

# IC-8: SCRIPTS_DIR from ENV, not hardcoded
SCRIPTS_DIR = os.getenv("OS_ORGANISM_SCRIPTS_DIR", "/opt/os_organism/profiles")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

EXEC_SCRIPT_TIMEOUT_SEC = 120

# Transport seam. Production always admits the installed command first.
SCRIPT_RUNNER = resolver.execute_installed


def _captured_text(output) -> str:
    """Output carried by a TimeoutExpired: bytes even under text=True, or None."""
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output


def _validate_script_name(script: str) -> Path:
    """
    Validate script name contains no path separators (IC-10).
    Returns resolved path within SCRIPTS_DIR.
    Raises HTTPException 400 on violation.
    """
    if "/" in script or "\\" in script:
        raise HTTPException(status_code=400, detail="Script name must not contain path separators")

    base = Path(SCRIPTS_DIR).resolve()
    resolved = (base / script).resolve()

    # IC-10: Validate via relative_to — catches symlink escapes too
    try:
        resolved.relative_to(base)
    except ValueError:
        raise HTTPException(status_code=400, detail="Script path escapes base directory") from None

    return resolved


# --- Heavy runtime endpoints (replacing SSH) ---

@router.post("/exec-script", response_model=ExecScriptResponse)
async def exec_script(request: ExecScriptRequest) -> ExecScriptResponse:
    """
    Execute a profile script locally.
    Replaces SSH-based script execution from S2.
    """
    script_path = _validate_script_name(request.script)

    if not script_path.exists():
        raise HTTPException(status_code=404, detail=f"Script not found: {request.script}")

    if script_path.name != request.script:
        raise HTTPException(status_code=400, detail="Script alias refused")

    # IC-4: subprocess in asyncio.to_thread, shell=False, args as array
    try:
        result = await asyncio.to_thread(
            SCRIPT_RUNNER,
            [str(script_path)] + request.argv,
            capture_output=True,
            text=True,
            timeout=EXEC_SCRIPT_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired as e:
        logger.warning("exec-script: %s killed after %ss", request.script, EXEC_SCRIPT_TIMEOUT_SEC)
        return ExecScriptResponse(
            returncode=-1,
            stdout=_captured_text(e.stdout),
            stderr=_captured_text(e.stderr),
            timed_out=True,
        )
    except (PermissionError, ValueError, FileExistsError, FileNotFoundError) as exc:
        if type(exc) is profile_inventory.HeavyRefusal:
            detail = str(exc)
        elif isinstance(exc, FileExistsError):
            detail = "Device busy"
        else:
            detail = "Productive binding refused"
        logger.warning("exec-script refused: %s", detail)
        raise HTTPException(status_code=409, detail=detail) from None

    return ExecScriptResponse(
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
    )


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
    running = await asyncio.to_thread(container_inspector.container_running, name)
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
    observation = await asyncio.to_thread(container_inspector.observe_container, name)
    return observation.model_copy(update={"host_facts": host_facts.current_host_facts()})


# --- Ollama endpoints ---

@router.post("/v2/ollama/start", response_model=OllamaActionResponse)
async def ollama_start() -> OllamaActionResponse:
    """Start Ollama service via systemctl."""
    try:
        result = await asyncio.to_thread(resolver.start_ollama)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        raise HTTPException(status_code=409, detail="Ollama start unverified") from None
    success = result.returncode == 0
    msg = "Ollama started" if success else "Failed to start Ollama"
    return OllamaActionResponse(success=success, message=msg)


@router.post("/ollama/stop", response_model=OllamaActionResponse)
async def ollama_stop() -> OllamaActionResponse:
    """Stop Ollama service via systemctl."""
    result = await asyncio.to_thread(service_manager.stop_service, "ollama")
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
