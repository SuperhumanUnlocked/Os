# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Runtime API"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.App.API.Runtime"
# FilePath: "Gepetto/EC/device_agents/app/api/runtime.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: >
#   Local runtime executor endpoints: exec-script (profile scripts),
#   container status (docker inspect), Ollama lifecycle + discovery.
#   Agent is NOT in the inference path — lifecycle/discovery only.
# DocID: "da-runtime-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents.App.Core.Models"
# DependsOn:
#   - "pip:fastapi"
#   - "pip:httpx"
#   - "system:docker-cli"
#   - "system:systemctl"
# ---
"""
Spark Agent Runtime API — Local runtime executor endpoints.

6 endpoints for OS-native runtime management:
- exec-script: Run profile scripts locally
- container status: Docker container inspection
- ollama start/stop/status/models: Ollama service lifecycle + discovery

Agent is NOT in the inference path. These endpoints handle
lifecycle and discovery only.
"""

import asyncio
import json
import os
import subprocess
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
import logging

from ..core.models import (
    ExecScriptRequest,
    ExecScriptResponse,
    ContainerStatusResponse,
    OllamaActionResponse,
    OllamaStatusResponse,
    OllamaModelsResponse,
)

logger = logging.getLogger("spark-agent.api.runtime")

router = APIRouter(prefix="/runtime", tags=["runtime"])

# IC-8: SCRIPTS_DIR from ENV, not hardcoded
SCRIPTS_DIR = os.getenv("GEPETTO_SCRIPTS_DIR", "/opt/gepetto/profiles")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")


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
        raise HTTPException(status_code=400, detail="Script path escapes base directory")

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

    logger.info(f"exec-script: {request.script} {request.argv}")

    # IC-4: subprocess in asyncio.to_thread, shell=False, args as array
    result = await asyncio.to_thread(
        subprocess.run,
        [str(script_path)] + request.argv,
        capture_output=True,
        text=True,
        timeout=120,
    )

    return ExecScriptResponse(
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
    )


@router.get("/container/{name}/running", response_model=ContainerStatusResponse)
async def container_running(name: str) -> ContainerStatusResponse:
    """
    Check if a Docker container is running via docker inspect.
    """
    # IC-4: subprocess in asyncio.to_thread, shell=False
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["docker", "inspect", "--format", "{{.State.Running}}", name],
            capture_output=True,
            text=True,
            timeout=10,
        )
        running = result.returncode == 0 and result.stdout.strip().lower() == "true"
    except subprocess.TimeoutExpired:
        running = False

    return ContainerStatusResponse(name=name, running=running)


# --- Ollama endpoints ---

@router.post("/ollama/start", response_model=OllamaActionResponse)
async def ollama_start() -> OllamaActionResponse:
    """Start Ollama service via systemctl."""
    # IC-9: sudo required for start
    result = await asyncio.to_thread(
        subprocess.run,
        ["sudo", "systemctl", "start", "ollama"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    success = result.returncode == 0
    msg = "Ollama started" if success else f"Failed to start Ollama: {result.stderr.strip()}"
    return OllamaActionResponse(success=success, message=msg)


@router.post("/ollama/stop", response_model=OllamaActionResponse)
async def ollama_stop() -> OllamaActionResponse:
    """Stop Ollama service via systemctl."""
    # IC-9: sudo required for stop
    result = await asyncio.to_thread(
        subprocess.run,
        ["sudo", "systemctl", "stop", "ollama"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    success = result.returncode == 0
    msg = "Ollama stopped" if success else f"Failed to stop Ollama: {result.stderr.strip()}"
    return OllamaActionResponse(success=success, message=msg)


@router.get("/ollama/status", response_model=OllamaStatusResponse)
async def ollama_status() -> OllamaStatusResponse:
    """Check Ollama service status via systemctl is-active."""
    # IC-9: no sudo for is-active
    result = await asyncio.to_thread(
        subprocess.run,
        ["systemctl", "is-active", "ollama"],
        capture_output=True,
        text=True,
        timeout=10,
    )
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
        async with httpx.AsyncClient(timeout=5.0) as client:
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
        )
