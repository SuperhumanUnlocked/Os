# ---
# Header_Standard: "V1.4"
# Title: "S5 Worker Bee HTTP Adapter"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.HttpAdapter"
# FilePath: "Gepetto/EC/workerbee/http_adapter.py"
# Layer: "Presentation"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   S5 Worker Bee HTTP service. Port 8300. Two endpoints:
#   POST /run (execute worker task), GET /health. Internal service,
#   NOT exposed through Caddy — M2 is sole entry point (AD-3.2).
#   Receives governance bundle inline from M2 (AD-3.6).
#   AP-5: Accepts optional llm_endpoint from M2 (dynamic LLM endpoint).
#   BL-032 AP-c1b: Profile source of truth is S0 Registry (not YAML).
#   RunRequest uses profile_alias + model_handle (not model_id).
#   Profiles cached at startup from RegistryStore.list_profiles().
# DocID: "wb-httpadapter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.Registry.Store"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:uvicorn@0.24.0"
# ---

"""
S5 Worker Bee HTTP Adapter

Port 8300 | Internal service (not Caddy-exposed)

Endpoints:
  POST /run     — Execute a worker task (from M2 via HTTP)
  GET  /health  — Health check

Start:
  python -m Gepetto.EC.workerbee.http_adapter

Design:
  - FastAPI + asynccontextmanager lifespan (matches S1 pattern)
  - Profiles loaded at startup from S0 Registry (BL-032 AP-c1b)
  - Synchronous worker execution (Phase 3). Async deferred to Phase 3.x.
  - S1 and vLLM base URLs configurable via config/runtime.json
  - AP-5: llm_endpoint from M2 overrides vllm_base_url per-request
  - Profile cache refresh requires S5 restart (Concept §3.5; no /admin/reload MVP)
"""

from __future__ import annotations

import dataclasses
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from Gepetto.EC.registry.store import RegistryStore

from .result_envelope import (
    BootstrapSlots,
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
    WorkerTaskRequest,
)
from .worker_loop import run_worker_task

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ============================================================================
# Configuration defaults
# ============================================================================

DEFAULT_S1_URL = "http://127.0.0.1:8100"
DEFAULT_VLLM_URL = "http://192.168.50.151:8001/v1"
DEFAULT_PORT = 8300
DEFAULT_HOST = "127.0.0.1"


def _load_urls_from_config() -> tuple[str, str]:
    """Load S1 and vLLM URLs from runtime.json if available."""
    s1_url = DEFAULT_S1_URL
    vllm_url = DEFAULT_VLLM_URL
    try:
        config_path = Path(__file__).parent.parent.parent / "config" / "runtime.json"
        if config_path.exists():
            with open(config_path, encoding="utf-8") as f:
                cfg = json.load(f)
            services = cfg.get("services", {})
            access = services.get("access", {})
            if access:
                s1_url = f"http://{access['host']}:{access['port']}"
            spark = cfg.get("spark", {})
            if spark.get("endpoint"):
                # Spark endpoint is the agent, vLLM is on port 8001
                spark_host = spark["endpoint"].split("//")[1].split(":")[0]
                vllm_url = f"http://{spark_host}:8001/v1"
    except Exception as e:
        logger.warning("Could not load runtime.json, using defaults: %s", e)
    return s1_url, vllm_url


# ============================================================================
# Pydantic Models (API contract)
# BL-032 AP-c1b: profile_alias-based schema (Concept §3.3 + §3.4)
# ============================================================================


class ProfileInfoModel(BaseModel):
    profile_alias: str
    display_name: str
    runtime: str
    model_handle: str
    model_alias: str
    device_id: str
    capabilities: list[str]
    selected_context_limit: int
    context_allowed: list[int]
    max_tokens: int
    temperature: float


class PermissionsModel(BaseModel):
    allowed_tools: list[str]
    denied_tools: list[str]


class LimitsModel(BaseModel):
    max_turns: int = 15
    max_single_tool_result_chars: int = 12000
    max_write_ops_per_task: int = 10


class GovernanceBundleModel(BaseModel):
    profile: ProfileInfoModel
    permissions: PermissionsModel
    limits: LimitsModel


class BootstrapModel(BaseModel):
    system_prompt: str = "You are a Gepetto Worker Bee."
    tool_descriptions: str | None = None
    pre_task_context: str | None = None


class RunRequest(BaseModel):
    """
    S5 POST /run input (BL-032 AP-c1b).

    profile_alias + model_handle are mandatory. No legacy model_id fallback
    (Concept §2.4 hard break).
    """
    task: str
    profile_alias: str                # S0 Registry lookup key
    model_handle: str                 # OpenAI /v1 'model' field
    correlation_id: str = ""
    governance_bundle: GovernanceBundleModel
    bootstrap: BootstrapModel = Field(default_factory=BootstrapModel)
    llm_endpoint: str | None = Field(
        default=None,
        description="AP-5: Dynamic LLM endpoint from Registry via M2. "
                    "Overrides startup default. Format: http://host:port/v1",
    )


# ============================================================================
# Conversion: Pydantic → frozen dataclasses
# ============================================================================


def _to_domain(req: RunRequest) -> WorkerTaskRequest:
    """Convert Pydantic RunRequest to frozen domain WorkerTaskRequest."""
    bundle = GovernanceBundle(
        profile=ProfileInfo(
            profile_alias=req.governance_bundle.profile.profile_alias,
            display_name=req.governance_bundle.profile.display_name,
            runtime=req.governance_bundle.profile.runtime,
            model_handle=req.governance_bundle.profile.model_handle,
            model_alias=req.governance_bundle.profile.model_alias,
            device_id=req.governance_bundle.profile.device_id,
            capabilities=list(req.governance_bundle.profile.capabilities),
            selected_context_limit=req.governance_bundle.profile.selected_context_limit,
            context_allowed=list(req.governance_bundle.profile.context_allowed),
            max_tokens=req.governance_bundle.profile.max_tokens,
            temperature=req.governance_bundle.profile.temperature,
        ),
        permissions=Permissions(
            allowed_tools=list(req.governance_bundle.permissions.allowed_tools),
            denied_tools=list(req.governance_bundle.permissions.denied_tools),
        ),
        limits=Limits(
            max_turns=req.governance_bundle.limits.max_turns,
            max_single_tool_result_chars=req.governance_bundle.limits.max_single_tool_result_chars,
            max_write_ops_per_task=req.governance_bundle.limits.max_write_ops_per_task,
        ),
    )
    bootstrap = BootstrapSlots(
        system_prompt=req.bootstrap.system_prompt,
        tool_descriptions=req.bootstrap.tool_descriptions,
        pre_task_context=req.bootstrap.pre_task_context,
    )
    return WorkerTaskRequest(
        task=req.task,
        profile_alias=req.profile_alias,
        model_handle=req.model_handle,
        correlation_id=req.correlation_id,
        governance_bundle=bundle,
        bootstrap=bootstrap,
    )


def _result_to_dict(result) -> dict[str, Any]:
    """Convert frozen WorkerResult to JSON-serializable dict."""
    return dataclasses.asdict(result)


# ============================================================================
# FastAPI App
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Load profiles from S0 Registry + URLs from config at startup.

    BL-032 AP-c1b (Concept §3.5): Startup cache, no /admin/reload MVP.
    Profile changes via `admin update-profile` require S5 restart.
    """
    logger.info("S5 Worker Bee starting...")
    try:
        with RegistryStore() as store:
            all_profiles = store.list_profiles()
        app.state.profiles_by_alias = {p.profile_alias: p for p in all_profiles}
        logger.info(
            "Loaded %d profiles from S0 Registry: %s",
            len(app.state.profiles_by_alias),
            sorted(app.state.profiles_by_alias.keys()),
        )
    except Exception as e:
        logger.error("Failed to load profiles from Registry: %s", e)
        app.state.profiles_by_alias = {}

    s1_url, vllm_url = _load_urls_from_config()
    app.state.s1_base_url = s1_url
    app.state.vllm_base_url = vllm_url
    logger.info("S1 URL: %s", s1_url)
    logger.info("vLLM URL: %s (default, overridable per-request via llm_endpoint)", vllm_url)
    logger.info("S5 Worker Bee ready on port %d", DEFAULT_PORT)

    yield

    logger.info("S5 Worker Bee shutting down...")


app = FastAPI(
    title="Gepetto S5 Worker Bee",
    version="0.2.0",
    lifespan=lifespan,
)


# ============================================================================
# Endpoints
# ============================================================================


@app.get("/health")
async def health():
    """Health check. Returns profile count for monitoring."""
    profile_count = len(getattr(app.state, "profiles_by_alias", {}))
    return {"status": "healthy", "profiles_loaded": profile_count}


@app.post("/run")
async def run_task(req: RunRequest):
    """
    Execute a worker task. Synchronous in Phase 3.

    Receives full governance bundle inline (AD-3.6).
    AP-5: Optional llm_endpoint overrides startup vLLM URL.
    BL-032 AP-c1b: profile_alias is primary identifier; model_handle is
    analytics/OpenAI context. No legacy model_id field.

    Returns WorkerResult as JSON.
    """
    # AP-5: Per-request vLLM URL override
    effective_vllm_url = req.llm_endpoint or app.state.vllm_base_url
    if req.llm_endpoint:
        logger.info(
            "POST /run — using dynamic LLM endpoint: %s (corr=%s)",
            req.llm_endpoint, req.correlation_id,
        )

    logger.info(
        "POST /run — task=%s profile_alias=%s model_handle=%s corr=%s vllm=%s",
        req.task[:80], req.profile_alias, req.model_handle,
        req.correlation_id, effective_vllm_url,
    )

    try:
        domain_request = _to_domain(req)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": "invalid_request", "detail": str(e)[:500]},
        )

    try:
        result = run_worker_task(
            request=domain_request,
            s1_base_url=app.state.s1_base_url,
            vllm_base_url=effective_vllm_url,
            profiles_by_alias=app.state.profiles_by_alias,
        )
    except Exception as e:
        logger.exception("Unexpected error in worker loop")
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "detail": str(e)[:500]},
        )

    result_dict = _result_to_dict(result)
    logger.info(
        "POST /run complete — termination=%s turns=%d tools=%d ms=%d",
        result.termination, result.total_turns,
        result.total_tool_calls, result.total_wall_clock_ms,
    )
    return JSONResponse(content=result_dict)


# ============================================================================
# Main
# ============================================================================

if __name__ == "__main__":
    uvicorn.run(
        "Gepetto.EC.workerbee.http_adapter:app",
        host=DEFAULT_HOST,
        port=DEFAULT_PORT,
        log_level="info",
    )
