# ---
# Header_Standard: "V1.4"
# Title: "M2 HTTP Service"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.M2.Service"
# FilePath: "Gepetto/M2/service.py"
# Layer: "Orchestration"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   M2 HTTP service. Port 8200. Unified execution entry point (AD-3.2).
#   Thin structural router: /execute routes to S5 (worker) or S2 (chat).
#   Also serves worker discovery (/api/worker/models) and health.
#   M2 is sole entry point for worker execution — S5 not Caddy-exposed.
#   Coexists with existing library usage by S1 (file_service imports M2).
#   Worker-governance fields are read directly from RuntimeInstance columns.
#   Ollama profiles served live from Agent (Ollama is never a worker target,
#   so no DB-side Ollama rows in /api/profiles output).
# DocID: "m2-service-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ExecutionRouter"
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
#   - "Gepetto.EC.Registry.Store"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:uvicorn@0.24.0"
#   - "pip:pyyaml@6.0.1"
#   - "pip:httpx@0.27.0"
# ---

"""
M2 HTTP Service (AD-3.2, AD-3.5)

Port 8200 | Unified Execution Entry Point

Endpoints:
  POST /execute           — Route to S5 (worker) or S2 (chat)
  GET  /api/profiles      — Unified profile view
  GET  /api/worker/models — Worker discovery (capabilities + status)
  GET  /health            — Health check

Design:
  - M2 and S5 are separate HTTP services (AD-3.5)
  - M2 passes governance bundle inline to S5 (AD-3.6)
  - M2 MUST NOT: parse tasks, inspect tool history, preflight, loop state,
    import EC.workerbee (AD-3.8)
  - M2 starts without S5 and reports degraded capability (AD-3.9)
  - M2 /execute = 3 lookups + 1 forward (thin router)
  - Dynamic LLM endpoint resolved from Registry per-request, passed to S5

Start:
  python -m Gepetto.M2.service

Coexistence:
  M2 also exposes a Python library surface: S1 (file_service) imports
  ConfirmationHub, SessionManager, and session stores directly.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from typing import Any

import httpx
import uvicorn
import yaml
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .flow.execution_router import (
    check_s5_available,
    decide_route,
    forward_to_s5,
    forward_to_s2,
    forward_to_s2_ollama,
    normalize_s2_response,
)

# Registry import (AD-3.8 amended — shared infra OK). The registry module
# is part of the same Python package deployment as M²; a missing module
# would break imports elsewhere first, so the optional-import pattern
# from earlier drafts has been removed.
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.M2.dtos.ui import (
    ExecuteChatResultDTO,
    ExecuteErrorDTO,
    ExecuteResponse,
    ExecuteWorkerResultDTO,
    UnifiedProfileDTO,
    WorkerModelDTO,
)
from Gepetto.M2.dtos.ui.execute import transport_error_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ============================================================================
# Configuration
# ============================================================================

DEFAULT_PORT = 8200
DEFAULT_HOST = "127.0.0.1"
DEFAULT_S5_URL = "http://127.0.0.1:8300"
DEFAULT_S2_URL = "http://127.0.0.1:8000"

MK_POLICIES_DIR = Path(__file__).parent.parent / "MK" / "policies"


# ============================================================================
# MK Policy Loaders (M2 reads, MK owns)
# ============================================================================


def load_worker_policy(policies_dir: Path | None = None) -> dict:
    """Load worker_policy.yaml — safety limits, stagnation thresholds, tool permissions."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_policy.yaml"
    if not path.exists():
        logger.warning("worker_policy.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("worker_policy", {})


def load_worker_instructions(policies_dir: Path | None = None) -> dict:
    """Load worker_instructions.yaml — approved worker instruction bundle (AD-3.10)."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_instructions.yaml"
    if not path.exists():
        logger.warning("worker_instructions.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("worker_instructions", {})


def _load_service_urls() -> tuple[str, str, str | None]:
    """Load S5, S2, and Agent URLs from runtime.json if available.

    Returns:
        (s5_url, s2_url, agent_url) — agent_url is spark.endpoint or None.
    """
    s5_url = DEFAULT_S5_URL
    s2_url = DEFAULT_S2_URL
    agent_url = None
    try:
        config_path = Path(__file__).parent.parent / "config" / "runtime.json"
        if config_path.exists():
            with open(config_path, encoding="utf-8") as f:
                cfg = json.load(f)
            services = cfg.get("services", {})
            wb = services.get("workerbee", {})
            if wb:
                s5_url = f"http://{wb['host']}:{wb['port']}"
            router = services.get("router", {})
            if router:
                s2_url = f"http://{router['host']}:{router['port']}"
            spark_ep = cfg.get("spark", {}).get("endpoint")
            if spark_ep:
                agent_url = spark_ep.rstrip("/")
    except Exception as e:
        logger.warning("Could not load runtime.json, using defaults: %s", e)
    return s5_url, s2_url, agent_url


# ============================================================================
# Dynamic LLM Endpoint Resolution
# ============================================================================


def _get_spark_host() -> str | None:
    """Get Spark host from ENV or runtime.json.

    Priority: GEPETTO_SPARK_HOST env > runtime.json spark.endpoint > None.
    Consistent with Phase 2.10 Portability Contract (§5.6 ENV Bridge).
    """
    # 1. ENV override (set by Start_Gepetto_Workbench.ps1)
    env_host = os.environ.get("GEPETTO_SPARK_HOST")
    if env_host:
        return env_host
    # 2. runtime.json fallback
    try:
        config_path = Path(__file__).parent.parent / "config" / "runtime.json"
        if config_path.exists():
            with open(config_path, encoding="utf-8") as f:
                cfg = json.load(f)
            spark_ep = cfg.get("spark", {}).get("endpoint", "")
            if spark_ep and "//" in spark_ep:
                return spark_ep.split("//")[1].split(":")[0]
    except Exception:
        pass
    return None


def _resolve_llm_endpoint(store: "RegistryStore | None") -> str | None:
    """
    Resolve the LLM endpoint for a RUNNING Heavy on Spark.

    The registry permits multiple RUNNING Heavies per device. If several
    Heavies are RUNNING on `spark`, `get_running_heavy_instance` returns
    the deterministic first by `runtime_profile_id`. M² is interim
    single-Heavy routing — per-client routing is a future architectural step.

    Returns the endpoint with /v1 suffix (OpenAI-compat), or None.

    Host substitution (Phase 2.10 Portability): Registry stores Spark-local
    endpoints (127.0.0.1). Consumers on Windows need the Spark network IP.
    The host is replaced via GEPETTO_SPARK_HOST or runtime.json spark.endpoint,
    consistent with S2 runtimes_loader and S5 http_adapter.

    Fire-and-forget semantics: if Registry is unavailable or no running
    Heavy found, returns None → S5 falls back to its runtime.json default.
    """
    if store is None:
        return None
    try:
        running = store.get_running_heavy_instance("spark")
        if running and running.endpoint:
            ep = running.endpoint.rstrip("/")
            # Host substitution: replace 127.0.0.1 with actual Spark host
            spark_host = _get_spark_host()
            if spark_host:
                parsed = urlsplit(ep)
                new_netloc = (
                    f"{spark_host}:{parsed.port}" if parsed.port else spark_host
                )
                ep = urlunsplit(parsed._replace(netloc=new_netloc))
            return f"{ep}/v1"
        return None
    except Exception as e:
        logger.warning("LLM endpoint resolution failed (non-fatal): %s", e)
        return None


# ============================================================================
# Per-request Registry access (WAL cross-process fix)
# ============================================================================


def _get_fresh_store() -> "RegistryStore | None":
    """Create a fresh RegistryStore for cross-process reads.

    In WAL mode, a long-lived SQLite connection pins a stale read snapshot.
    S2 writes runtime_status changes that M2 must see on each request.
    Per-request instantiation guarantees a fresh WAL snapshot every time.

    Returns None if the DB cannot be opened. Caller should use as context
    manager: with _get_fresh_store() as store:
    """
    try:
        return RegistryStore()
    except Exception as e:
        logger.warning("Failed to open Registry DB (non-fatal): %s", e)
        return None


# ============================================================================
# Pydantic Models (API contract)
# ============================================================================


class ExecuteRequest(BaseModel):
    """M2 /execute input — Phase 3.1.

    `runtime` is mandatory: UI knows the active runtime via lastStatus and is
    the single source of truth (Ollama is served live by Agent; the rest from
    RuntimeInstance).
    M² routes on `runtime` first; only Heavy runtimes hit the DB.
    """
    message: str
    runtime: str                    # "ollama" | "vllm" | "trt" | "tensorrt" | "sglang"
    model_id: str = ""              # Canonical: "nvidia/Qwen3-8B-NVFP4" or "qwen2.5:32b"
    correlation_id: str = ""
    max_tokens: int | None = None   # UI override for worker max_tokens, None = governance default
    messages: list[dict] | None = None  # Conversation history for S2 chat (NOT forwarded to S5)


# ============================================================================
# FastAPI App
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load MK policies + service URLs at startup."""
    logger.info("M2 Service starting...")

    # Load MK policies (M2 reads, MK owns)
    # worker-governance fields are columns on runtime_instances, read at request time.
    app.state.worker_policy = load_worker_policy()
    app.state.worker_instructions = load_worker_instructions()
    if app.state.worker_instructions:
        ver = app.state.worker_instructions.get("version", "unknown")
        prompt_len = len(app.state.worker_instructions.get("system_prompt", ""))
        overview_len = len(app.state.worker_instructions.get("codebase_overview", ""))
        logger.info(
            "Worker instructions v%s loaded (prompt=%d chars, overview=%d chars)",
            ver, prompt_len, overview_len,
        )
    else:
        logger.warning("No worker instructions loaded — S5 will use defaults")

    # Service URLs
    s5_url, s2_url, agent_url = _load_service_urls()
    app.state.s5_base_url = s5_url
    app.state.s2_base_url = s2_url
    # Agent2 URL for Ollama sync on /api/profiles (IC-5)
    app.state.agent_url = agent_url
    logger.info("S5 URL: %s", s5_url)
    logger.info("S2 URL: %s", s2_url)
    logger.info("Agent URL: %s", agent_url or "(not configured)")

    # Registry DB existence is preflight-checked by Start_Gepetto_Workbench.ps1
    # via `python -m Gepetto.persistence status`. M² does not
    # duplicate the check — RegistryStore() below will fail with a clear
    # exception if the DB is missing at runtime.
    # Validate DB is openable + log worker-eligible inventory
    try:
        with RegistryStore() as startup_store:
            instances = startup_store.list_instances()
            n = len(instances)
            worker_ids = sorted(
                i.model_id for i in instances if i.worker_capable and i.runtime != "ollama"
            )
            logger.info("Registry DB validated: %d instances", n)
            logger.info(
                "Worker-eligible models (%d): %s", len(worker_ids), worker_ids
            )
    except Exception as e:
        logger.error("FATAL: Registry DB init failed: %s", e)
        raise RuntimeError(f"Registry DB init failed: {e}") from e

    logger.info("M2 Service ready on port %d", DEFAULT_PORT)
    yield
    logger.info("M2 Service shutting down...")


app = FastAPI(
    title="Gepetto M2 Service",
    version="0.1.0",
    lifespan=lifespan,
)


# ============================================================================
# Endpoints
# ============================================================================


@app.get("/health")
async def health():
    """Health check. Reports worker-eligible model count from RuntimeInstance columns."""
    try:
        with RegistryStore() as s:
            worker_count = sum(
                1 for i in s.list_instances()
                if i.worker_capable and i.runtime != "ollama"
            )
    except Exception:
        worker_count = 0
    return {
        "status": "healthy",
        "worker_eligible_count": worker_count,
    }


@app.post(
    "/execute",
    response_model=ExecuteResponse,
    responses={
        400: {"model": ExecuteErrorDTO},
        404: {"model": ExecuteErrorDTO},
        502: {"model": ExecuteErrorDTO},
        503: {"model": ExecuteErrorDTO},
        504: {"model": ExecuteErrorDTO},
    },
)
async def execute(req: ExecuteRequest):
    """
    Unified execution entry point (AD-3.2, Phase 3.1).

    Routing on req.runtime first:
      - "ollama" → pass-through to S2 Ollama, no DB lookup, no governance bundle
        (Ollama is never a worker target; UI is single source of truth)
      - other (vllm/trt/sglang) → DB lookup via list_instances_for_model,
        decide_route on RuntimeInstance columns, S5 worker or S2 chat

    Response normalization via normalize_s2_response() (IC-13).
    Resolves dynamic LLM endpoint from Registry for S5 worker tasks.
    """
    import uuid as _uuid
    correlation_id = req.correlation_id or f"corr-{_uuid.uuid4().hex[:12]}"

    # --- Ollama: pass-through, no DB, no governance ---
    if req.runtime == "ollama":
        if not req.model_id:
            return JSONResponse(
                status_code=400,
                content=ExecuteErrorDTO(
                    error="missing_model_id",
                    reason="Ollama execution requires model_id",
                    correlation_id=correlation_id,
                ).model_dump(),
            )
        logger.info(
            "POST /execute (ollama pass-through) — model=%s corr=%s msg=%s",
            req.model_id, correlation_id, req.message[:80],
        )
        result = await forward_to_s2_ollama(
            s2_base_url=app.state.s2_base_url,
            message=req.message,
            model_id=req.model_id,
            correlation_id=correlation_id,
            max_tokens=req.max_tokens,
            messages=req.messages,
        )
        normalized = normalize_s2_response(result, "ollama", correlation_id)
        if "error_category" in normalized:
            err = ExecuteErrorDTO.from_transport(normalized, correlation_id)
            return JSONResponse(
                status_code=transport_error_status(normalized.get("error_category")),
                content=err.model_dump(),
            )
        return ExecuteChatResultDTO.from_normalized(normalized)

    # --- Heavy (vllm/trt/sglang): DB lookup + governance ---
    # --- Step 1: Registry access (fresh connection per request) ---
    store = _get_fresh_store()
    if store is None:
        return JSONResponse(
            status_code=503,
            content=ExecuteErrorDTO(
                error="registry_unavailable",
                reason="Registry DB not available",
                correlation_id=correlation_id,
            ).model_dump(),
        )

    with store:
        # --- Step 2: Instance lookup ---
        # UI always passes model_id; routing on req.runtime+model_id pair.
        if not req.model_id:
            return JSONResponse(
                status_code=400,
                content=ExecuteErrorDTO(
                    error="missing_model_id",
                    reason=f"runtime '{req.runtime}' execution requires model_id",
                    correlation_id=correlation_id,
                ).model_dump(),
            )

        # Sort: running first, then by runtime priority (vllm > trt > sglang),
        # then alphabetically by runtime_profile_id. Ollama excluded above.
        _runtime_priority = {"vllm": 0, "trt": 1, "tensorrt": 1, "sglang": 2}
        instances = sorted(
            store.list_instances_for_model(req.model_id),
            key=lambda i: (
                0 if i.runtime_status == "running" else 1,
                _runtime_priority.get(i.runtime, 99),
                i.runtime_profile_id,
            ),
        )
        if not instances:
            return JSONResponse(
                status_code=404,
                content=ExecuteErrorDTO(
                    error="model_not_found",
                    reason=f"No instance found for model_id '{req.model_id}'",
                    correlation_id=correlation_id,
                ).model_dump(),
            )
        instance = instances[0]

        logger.info(
            "POST /execute — model=%s runtime=%s corr=%s msg=%s",
            instance.model_id, instance.runtime, correlation_id, req.message[:80],
        )

        # --- Step 3: S0-based routing decision ---
        # BL-030: async S5 check before sync routing decision
        s5_online = await check_s5_available(app.state.s5_base_url)
        decision = decide_route(
            s0_instance=instance,
            worker_policy=app.state.worker_policy,
            s5_online=s5_online,
        )

        # --- Step 4: Prepare S5 data if needed (still need store for LLM endpoint) ---
        llm_endpoint = None
        if decision.target == "s5":
            # UI max_tokens override (capped at context_limit)
            if req.max_tokens and decision.bundle:
                gov_context = decision.bundle["profile"].get("context_limit", 32768)
                decision.bundle["profile"]["max_tokens"] = min(req.max_tokens, gov_context)
            llm_endpoint = _resolve_llm_endpoint(store)
            if llm_endpoint:
                logger.info("Dynamic LLM endpoint: %s (corr=%s)", llm_endpoint, correlation_id)

    # --- Step 5: Forward (store closed, only HTTP calls from here) ---
    if decision.target == "s5":
        result = forward_to_s5(
            s5_base_url=app.state.s5_base_url,
            task=req.message,
            model_id=instance.model_id,
            correlation_id=correlation_id,
            bundle=decision.bundle,
            worker_instructions=getattr(app.state, "worker_instructions", None),
            llm_endpoint=llm_endpoint,
        )
        # Transport errors are marked by `error_category` (set only by the
        # forward_* helpers). A WorkerResult ALWAYS carries its own `error`
        # field (None on success, a diagnostic string on safety-abort), so
        # testing for the "error" key would misroute every worker result to 5xx.
        if "error_category" in result:
            err = ExecuteErrorDTO.from_transport(result, correlation_id)
            return JSONResponse(
                status_code=transport_error_status(result.get("error_category")),
                content=err.model_dump(),
            )
        return ExecuteWorkerResultDTO.from_payload(result, correlation_id)

    elif decision.target == "s2":
        # Heavy chat (vllm/trt/sglang). Ollama is handled in the early
        # pass-through branch above and never reaches this point.
        result = await forward_to_s2(
            s2_base_url=app.state.s2_base_url,
            message=req.message,
            correlation_id=correlation_id,
            max_tokens=req.max_tokens,
            messages=req.messages,
        )
        normalized = normalize_s2_response(result, instance.runtime, correlation_id)
        if "error_category" in normalized:
            err = ExecuteErrorDTO.from_transport(normalized, correlation_id)
            return JSONResponse(
                status_code=transport_error_status(normalized.get("error_category")),
                content=err.model_dump(),
            )
        return ExecuteChatResultDTO.from_normalized(normalized)

    else:
        logger.warning("Execution routing failed: %s", decision.reason)
        return JSONResponse(
            status_code=503 if "unavailable" in decision.reason else 400,
            content=ExecuteErrorDTO(
                error="execution_routing_failed",
                reason=decision.reason,
                correlation_id=correlation_id,
            ).model_dump(),
        )


@app.get("/api/worker/models", response_model=list[WorkerModelDTO])
async def worker_models_endpoint() -> list[WorkerModelDTO]:
    """
    Worker Discovery API (Phase 3.1).

    Worker-eligible RuntimeInstances with their governance fields.
    worker_ready = worker_capable AND S5 reachable.
    Ollama is excluded (never a worker target).
    Returns WorkerModelDTO instances.
    """
    s5_url = getattr(app.state, "s5_base_url", DEFAULT_S5_URL)
    s5_online = await check_s5_available(s5_url)

    result: list[WorkerModelDTO] = []
    try:
        with RegistryStore() as s:
            for inst in s.list_instances():
                if not inst.worker_capable or inst.runtime == "ollama":
                    continue
                result.append(WorkerModelDTO(
                    model_id=inst.model_id,
                    status=inst.worker_status or "unknown",
                    max_tokens=inst.default_max_tokens or 4096,
                    temperature=inst.default_temperature if inst.default_temperature is not None else 0.0,
                    context_limit=inst.worker_context_limit,
                    worker_ready=s5_online,
                ))
    except Exception as e:
        logger.warning("worker_models endpoint: registry read failed: %s", e)

    return result


# ============================================================================
# GET /api/profiles — Unified profile view (Phase 3.1)
# ============================================================================


def _build_profiles_from_registry(
    store: "RegistryStore",
    s5_online: bool,
) -> list[UnifiedProfileDTO]:
    """
    Build profile DTOs from RuntimeInstance rows (Phase 3.1).

    Reads worker-governance fields directly from RuntimeInstance columns.
    Ollama rows are filtered out here—Ollama profiles are appended live by
    the caller via Agent shortcut.

    Returns UnifiedProfileDTO instances. The DTO field set
    is the contract surface for /api/profiles consumers.
    """
    result: list[UnifiedProfileDTO] = []

    for inst in store.list_instances():
        # Ollama is served live from Agent, not from DB.
        if inst.runtime == "ollama":
            continue

        # Semantic capabilities derived from worker_capable
        semantic_caps = ["chat", "worker"] if inst.worker_capable else ["chat"]

        result.append(UnifiedProfileDTO(
            model_id=inst.model_id,
            display_name=inst.model_display_name or inst.model_id,
            runtime=inst.runtime,
            device=inst.device,
            runtime_profile_id=inst.runtime_profile_id,
            runtime_status=inst.runtime_status,
            max_seq_len=inst.max_seq_len,
            capabilities=semantic_caps,
            governance_status=inst.worker_status,
            context_limit=inst.worker_context_limit or inst.context_ui_max,
            max_tokens=inst.default_max_tokens,
            worker_ready=bool(inst.worker_capable) and s5_online,
        ))

    return sorted(result, key=lambda p: p.model_id)


def _build_ollama_profiles(model_names: list[str]) -> list[UnifiedProfileDTO]:
    """
    Build Ollama profile DTOs from a live model list.

    Ollama is special: discovery happens live via Agent (`/runtime/ollama/models`),
    no DB persistence, no worker eligibility (Ollama is never a worker target).
    Returns UnifiedProfileDTO instances.
    """
    result: list[UnifiedProfileDTO] = []
    for name in model_names:
        result.append(UnifiedProfileDTO(
            model_id=name,
            display_name=name,
            runtime="ollama",
            device="spark",
            runtime_profile_id=None,
            runtime_status="available",
            max_seq_len=None,
            capabilities=["chat"],
            governance_status=None,
            context_limit=None,
            max_tokens=None,
            worker_ready=False,
        ))
    return result


@app.get("/api/profiles", response_model=list[UnifiedProfileDTO])
async def get_profiles() -> list[UnifiedProfileDTO]:
    """
    Unified profile view (Phase 3.1).

    DB-backed (vllm/trt/sglang) merged with live Ollama list from Agent.
    Registry DB is mandatory.
    Returns UnifiedProfileDTO instances.
    """
    s5_url = getattr(app.state, "s5_base_url", DEFAULT_S5_URL)

    store = _get_fresh_store()
    if store is None:
        return JSONResponse(
            status_code=503,
            content={"error": "Registry DB not available"},
        )

    with store:
        s5_online = await check_s5_available(s5_url)
        db_profiles = _build_profiles_from_registry(store=store, s5_online=s5_online)

    # Live Ollama discovery: non-blocking, best-effort.
    ollama_profiles: list[UnifiedProfileDTO] = []
    agent_url = getattr(app.state, "agent_url", None)
    if agent_url:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{agent_url}/runtime/ollama/models")
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("reachable"):
                        model_ids = [m["name"] for m in data.get("models", [])]
                        ollama_profiles = _build_ollama_profiles(model_ids)
                        logger.debug("Ollama live: %d models", len(model_ids))
                    else:
                        logger.debug("Ollama live: daemon unreachable")
        except Exception as e:
            logger.debug("Ollama live skipped (best-effort): %s", e)

    return db_profiles + ollama_profiles


# ============================================================================
# Main
# ============================================================================

if __name__ == "__main__":
    uvicorn.run(
        "Gepetto.M2.service:app",
        host=DEFAULT_HOST,
        port=DEFAULT_PORT,
        log_level="info",
    )
