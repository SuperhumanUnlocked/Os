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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   S5 Worker Bee HTTP service. Port 8300. Two endpoints:
#   POST /run (execute worker task), GET /health. Internal service,
#   NOT exposed through Caddy — M2 is sole entry point (AD-3.2).
#   Receives governance bundle inline from M2 (AD-3.6).
#   Accepts optional llm_endpoint from M2 (dynamic LLM endpoint).
# DocID: "wb-httpadapter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ExecutionProfiles"
# DependsOn:
#   - "pip:fastapi"
#   - "pip:uvicorn"
# ---

"""
S5 Worker Bee HTTP Adapter

Port 8300 | Internal service (not Caddy-exposed).
  POST /run    — execute a worker task (from M2)
  GET  /health — health check
  Start: python -m Gepetto.EC.workerbee.http_adapter

Synchronous worker execution (Phase 3; async deferred). Listen port and S1/vLLM
base URLs come from the config loader; llm_endpoint from M2 overrides
vllm_base_url per-request.
"""

from __future__ import annotations

import dataclasses
import logging
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from Gepetto.config.loader import load_config

from .execution_profiles import load_execution_profiles
from .result_envelope import (
    BootstrapSlots,
    GovernanceBundle,
    Limits,
    LoopPolicy,
    Permissions,
    ProfileInfo,
    TurnDegeneration,
    WorkerTaskRequest,
)
from .worker_loop import run_worker_task

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


DEFAULT_S1_URL = "http://127.0.0.1:8100"
DEFAULT_VLLM_URL = "http://127.0.0.1:8001/v1"
DEFAULT_PORT = 8300
DEFAULT_HOST = "127.0.0.1"
VLLM_PORT = 8001


def _resolved_config() -> dict:
    """Merged runtime config (runtime.json -> runtime.local.json -> ENV).

    The single config surface for this service; an unreadable bundle yields {}
    so every caller falls back to its module default rather than failing start.
    """
    try:
        return load_config()
    except Exception as e:
        logger.warning("Could not load runtime config, using defaults: %s", e)
        return {}


def _listen_port() -> int:
    """S5's own listen port from ``services.workerbee.port``."""
    port = (_resolved_config().get("services", {}).get("workerbee") or {}).get("port")
    return int(port) if port else DEFAULT_PORT


def _load_urls_from_config() -> tuple[str, str]:
    cfg = _resolved_config()
    s1_url = DEFAULT_S1_URL
    vllm_url = DEFAULT_VLLM_URL
    access = cfg.get("services", {}).get("access") or {}
    if access.get("host") and access.get("port"):
        s1_url = f"http://{access['host']}:{access['port']}"
    # Spark endpoint is the agent; vLLM sits on its own port on the same host.
    spark_host = (urlsplit(cfg.get("spark", {}).get("endpoint") or "").hostname or "")
    if spark_host:
        vllm_url = f"http://{spark_host}:{VLLM_PORT}/v1"
    return s1_url, vllm_url


class ProfileInfoModel(BaseModel):
    model_display_name: str
    runtime: str
    model_id: str
    capabilities: list[str]
    # No default, deliberately: a bundle whose row stated no ceiling is rejected
    # here, before run_worker_task, rather than running against an invented one.
    context_limit: int
    max_tokens: int
    temperature: float
    # --- BL-077 AP-3: additive diagnostics, defaulted so existing callers that
    # omit them stay valid. Unknown is None, never a fabricated stand-in. Each
    # one also needs an explicit line in _to_domain: this model declaring a
    # field is not enough to make it reach the loop (extras are dropped
    # silently here, and _to_domain assigns field by field).
    runtime_profile_id: str | None = None
    runtime_context_ceiling: int | None = None
    runtime_running: bool | None = None


class PermissionsModel(BaseModel):
    allowed_tools: list[str]


class LimitsModel(BaseModel):
    max_turns: int = 15
    max_single_tool_result_chars: int = 12000
    max_write_ops_per_task: int = 10


class TurnDegenerationModel(BaseModel):
    max_identical_signature: int = 3
    max_empty_turns: int = 2


class LoopPolicyModel(BaseModel):
    reason_map: dict[str, str] = Field(default_factory=dict)
    failure_class_actions: dict[str, Any] = Field(default_factory=dict)
    turn_degeneration: TurnDegenerationModel = Field(default_factory=TurnDegenerationModel)


class GovernanceBundleModel(BaseModel):
    profile: ProfileInfoModel
    permissions: PermissionsModel
    limits: LimitsModel
    loop_policy: LoopPolicyModel = Field(default_factory=LoopPolicyModel)


class BootstrapModel(BaseModel):
    # `tool_descriptions` was removed in BL-123 AP-3 (D10-h): it was accepted at
    # this boundary and never read -- the tools array is projected from the
    # catalog in tool_schema, never from the bootstrap. M2 never populated it.
    system_prompt: str = "You are a Gepetto Worker Bee."
    pre_task_context: str | None = None


class RunRequest(BaseModel):
    task: str
    model_id: str
    correlation_id: str = ""
    governance_bundle: GovernanceBundleModel
    bootstrap: BootstrapModel = Field(default_factory=BootstrapModel)
    llm_endpoint: str | None = Field(
        default=None,
        description="Dynamic LLM endpoint from Registry via M2. "
                    "Overrides startup default. Format: http://host:port/v1",
    )
    debug_think_blocks: bool = Field(
        default=False,
        description="Return think-block CONTENT in the result, not just the "
                    "count/char metadata. Off by default: M2 does not set it, "
                    "so the normal path is unchanged. Reachable by an operator "
                    "calling this internal service directly for diagnosis.",
    )


def _to_domain(req: RunRequest) -> WorkerTaskRequest:
    bundle = GovernanceBundle(
        profile=ProfileInfo(
            model_display_name=req.governance_bundle.profile.model_display_name,
            runtime=req.governance_bundle.profile.runtime,
            model_id=req.governance_bundle.profile.model_id,
            capabilities=list(req.governance_bundle.profile.capabilities),
            context_limit=req.governance_bundle.profile.context_limit,
            max_tokens=req.governance_bundle.profile.max_tokens,
            temperature=req.governance_bundle.profile.temperature,
            runtime_profile_id=req.governance_bundle.profile.runtime_profile_id,
            runtime_context_ceiling=req.governance_bundle.profile.runtime_context_ceiling,
            runtime_running=req.governance_bundle.profile.runtime_running,
        ),
        permissions=Permissions(
            allowed_tools=list(req.governance_bundle.permissions.allowed_tools),
        ),
        limits=Limits(
            max_turns=req.governance_bundle.limits.max_turns,
            max_single_tool_result_chars=req.governance_bundle.limits.max_single_tool_result_chars,
            max_write_ops_per_task=req.governance_bundle.limits.max_write_ops_per_task,
        ),
        loop_policy=LoopPolicy(
            reason_map=dict(req.governance_bundle.loop_policy.reason_map),
            failure_class_actions=dict(req.governance_bundle.loop_policy.failure_class_actions),
            turn_degeneration=TurnDegeneration(
                max_identical_signature=req.governance_bundle.loop_policy.turn_degeneration.max_identical_signature,
                max_empty_turns=req.governance_bundle.loop_policy.turn_degeneration.max_empty_turns,
            ),
        ),
    )
    bootstrap = BootstrapSlots(
        system_prompt=req.bootstrap.system_prompt,
        pre_task_context=req.bootstrap.pre_task_context,
    )
    return WorkerTaskRequest(
        task=req.task,
        model_id=req.model_id,
        correlation_id=req.correlation_id,
        governance_bundle=bundle,
        bootstrap=bootstrap,
    )


def _result_to_dict(result) -> dict[str, Any]:
    return dataclasses.asdict(result)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("S5 Worker Bee starting...")
    try:
        app.state.execution_profiles = load_execution_profiles()
        logger.info(
            "Loaded %d execution profiles: %s",
            len(app.state.execution_profiles),
            sorted(app.state.execution_profiles.keys()),
        )
    except Exception as e:
        logger.error("Failed to load execution profiles: %s", e)
        app.state.execution_profiles = {}

    s1_url, vllm_url = _load_urls_from_config()
    app.state.s1_base_url = s1_url
    app.state.vllm_base_url = vllm_url
    logger.info("S1 URL: %s", s1_url)
    logger.info("vLLM URL: %s (default, overridable per-request via llm_endpoint)", vllm_url)
    logger.info("S5 Worker Bee ready on port %d", _listen_port())

    yield

    logger.info("S5 Worker Bee shutting down...")


app = FastAPI(
    title="Gepetto S5 Worker Bee",
    version="0.1.0",
    lifespan=lifespan,
)


# Machine code for the one rejection a caller must be able to act on: the
# governance bundle carried no context ceiling, because the registry row stated
# none. Distinct from a malformed request — the caller's data is incomplete,
# not wrong.
ERROR_MISSING_CONTEXT_LIMIT = "missing_context_limit"
ERROR_INVALID_REQUEST = "invalid_request"


@app.exception_handler(RequestValidationError)
async def _request_validation_handler(request, exc: RequestValidationError):
    """Render request-model rejections in S5's own error envelope.

    FastAPI's default 422 body is `{"detail": [ ... ]}`, a different shape from
    the `{"error", "detail"}` envelope every other S5 failure uses, and it
    carries no machine code. Since BL-077 AP-3 a bundle can legitimately arrive
    without `context_limit` (the row stated no ceiling), and that case has to be
    tellable apart from an ordinary malformed request — replacing an invented
    ceiling with an unattributable 422 would not be an improvement. Status stays
    422; only the body shape and the code change.
    """
    errors = exc.errors()
    code = ERROR_INVALID_REQUEST
    for err in errors:
        loc = tuple(err.get("loc") or ())
        # `missing` only: a context_limit of the wrong type is a malformed
        # request, not an absent ceiling.
        if err.get("type") == "missing" and loc and loc[-1] == "context_limit":
            code = ERROR_MISSING_CONTEXT_LIMIT
            break
    detail = "; ".join(
        f"{'.'.join(str(p) for p in (err.get('loc') or ()))}: {err.get('msg')}"
        for err in errors
    ) or "request validation failed"
    logger.warning("Request rejected (%s): %s", code, detail[:500])
    return JSONResponse(
        status_code=422,
        content={"error": code, "detail": detail[:500]},
    )


@app.get("/health")
async def health():
    profile_count = len(getattr(app.state, "execution_profiles", {}))
    return {"status": "healthy", "profiles_loaded": profile_count}


@app.post("/run")
async def run_task(req: RunRequest):
    """Execute a worker task: governance bundle inline (AD-3.6); llm_endpoint
    overrides startup vLLM URL."""
    effective_vllm_url = req.llm_endpoint or app.state.vllm_base_url
    if req.llm_endpoint:
        logger.info(
            "POST /run — using dynamic LLM endpoint: %s (corr=%s)",
            req.llm_endpoint, req.correlation_id,
        )

    logger.info(
        "POST /run — task=%s profile=%s corr=%s vllm=%s",
        req.task[:80], req.model_id, req.correlation_id, effective_vllm_url,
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
            execution_profiles=app.state.execution_profiles,
            debug_think_blocks=req.debug_think_blocks,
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


if __name__ == "__main__":
    _cfg = _resolved_config()
    uvicorn.run(
        "Gepetto.EC.workerbee.http_adapter:app",
        host=(_cfg.get("services", {}).get("workerbee") or {}).get("host") or DEFAULT_HOST,
        port=_listen_port(),
        log_level="info",
    )
