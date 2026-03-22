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
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   M2 HTTP service. Port 8200. Unified execution entry point (AD-3.2).
#   Thin structural router: /execute routes to S5 (worker) or S2 (chat).
#   Also serves worker discovery (/api/worker/models) and health.
#   M2 is sole entry point for worker execution — S5 not Caddy-exposed.
#   Coexists with existing library usage by S1 (file_service imports M2).
#   AP-3: Registry-backed /api/profiles.
#   AP-5: Dynamic LLM endpoint from Registry → S5 /run payload.
# DocID: "m2-service-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Clients.S2ProfilesClient"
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
M2 HTTP Service (WP 3.3, AD-3.2, AD-3.5)

Port 8200 | Unified Execution Entry Point

Endpoints:
  POST /execute           — Route to S5 (worker) or S2 (chat)
  GET  /api/profiles      — Unified profile view (WP 3.3ax)
  GET  /api/worker/models — Worker discovery (capabilities + status)
  GET  /health            — Health check

Design:
  - M2 and S5 are separate HTTP services (AD-3.5)
  - M2 passes governance bundle inline to S5 (AD-3.6)
  - M2 MUST NOT: parse tasks, inspect tool history, preflight, loop state,
    import EC.workerbee (AD-3.8)
  - M2 starts without S5 and reports degraded capability (AD-3.9)
  - M2 /execute = 3 lookups + 1 forward (thin router)
  - AP-5: Resolves dynamic LLM endpoint from Registry, passes to S5

Start:
  python -m Gepetto.M2.service

Coexistence:
  M2 gains this HTTP surface IN ADDITION TO the existing library interface.
  S1 (file_service) continues to import PolicyEngine as Python library.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from typing import Any

import uvicorn
import yaml
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .clients.s2_profiles_client import S2ProfilesClient
from .flow.execution_router import (
    check_s5_available,
    decide_route,
    forward_to_s5,
    forward_to_s2,
    resolve_model_id_to_profile_key,
)
from .policy.governance_bundle import assemble_governance_bundle, has_worker_capability

# AP-3: Registry import (AD-3.8 amended — shared infra OK)
try:
    from Gepetto.EC.registry.store import RegistryStore
    _REGISTRY_AVAILABLE = True
except ImportError:
    _REGISTRY_AVAILABLE = False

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


def load_worker_models(policies_dir: Path | None = None) -> dict[str, dict]:
    """Load worker_models.yaml — governance profiles with capabilities."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_models.yaml"
    if not path.exists():
        logger.warning("worker_models.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("worker_models", {})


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


def _load_service_urls() -> tuple[str, str]:
    """Load S5 and S2 URLs from runtime.json if available."""
    s5_url = DEFAULT_S5_URL
    s2_url = DEFAULT_S2_URL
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
    except Exception as e:
        logger.warning("Could not load runtime.json, using defaults: %s", e)
    return s5_url, s2_url


# ============================================================================
# AP-5: Dynamic LLM Endpoint Resolution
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
    Resolve the LLM endpoint for the currently running Heavy instance.

    Uses Exclusive Slot Invariant: at most one running Heavy per device.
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
# Pydantic Models (API contract)
# ============================================================================


class ExecuteRequest(BaseModel):
    """M2 /execute input — WP 3.3ax revised contract."""
    message: str
    model_id: str = ""              # Canonical: "nvidia/Qwen3-8B-FP4" or "qwen2.5:32b"
    model_profile: str = ""         # DEPRECATED: MK internal key. Transition aid only.
    correlation_id: str = ""


# ============================================================================
# FastAPI App
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load MK policies + service URLs at startup."""
    logger.info("M2 Service starting...")

    # Load MK policies (M2 reads, MK owns)
    app.state.worker_models = load_worker_models()
    app.state.worker_policy = load_worker_policy()
    app.state.worker_instructions = load_worker_instructions()
    logger.info(
        "Loaded %d worker models: %s",
        len(app.state.worker_models),
        sorted(app.state.worker_models.keys()),
    )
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
    s5_url, s2_url = _load_service_urls()
    app.state.s5_base_url = s5_url
    app.state.s2_base_url = s2_url
    app.state.s2_client = S2ProfilesClient(s2_url)
    logger.info("S5 URL: %s", s5_url)
    logger.info("S2 URL: %s", s2_url)

    # AP-3: Registry DB (primary source for /api/profiles)
    app.state.registry_store = None
    if _REGISTRY_AVAILABLE:
        try:
            from Gepetto.EC.registry.bootstrap import check_registry
            from Gepetto.EC.registry.store import _DEFAULT_DB_PATH
            if _DEFAULT_DB_PATH.exists():
                app.state.registry_store = RegistryStore()
                n = app.state.registry_store.count_instances()
                logger.info("Registry DB loaded: %d instances", n)
            else:
                logger.warning(
                    "Registry DB not found — falling back to S2 profiles. "
                    "Run migration: python -m Gepetto.EC.registry.migrate ..."
                )
        except Exception as e:
            logger.warning("Registry DB init failed, falling back to S2: %s", e)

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
    """Health check. Reports worker model count and S5 availability."""
    model_count = len(getattr(app.state, "worker_models", {}))
    return {
        "status": "healthy",
        "worker_models_loaded": model_count,
    }


@app.post("/execute")
async def execute(req: ExecuteRequest):
    """
    Unified execution entry point (AD-3.2, WP 3.3ax).

    Thin structural router: resolve model_id → 3 lookups + 1 forward.
    Worker unavailable = explicit error, no silent S2 fallback (AD-3.7).

    model_id is the canonical public identifier (WP 3.3ax D-5).
    model_profile is deprecated and accepted only as transition aid.

    AP-5: Resolves dynamic LLM endpoint from Registry for S5 worker tasks.
    """
    import uuid as _uuid
    correlation_id = req.correlation_id or f"corr-{_uuid.uuid4().hex[:12]}"

    # --- Resolve model identity ---
    profile_key: str | None = None

    if req.model_id:
        # Canonical path: model_id → MK profile_key
        profile_key = resolve_model_id_to_profile_key(
            req.model_id, app.state.worker_models
        )
        if profile_key is None:
            # model_id not in MK → no worker authorization → route to S2 chat
            # This is deterministic routing, NOT a silent fallback (§3.9)
            logger.info(
                "POST /execute — model_id=%s not in MK, routing to S2 chat (corr=%s)",
                req.model_id, correlation_id,
            )
            result = forward_to_s2(
                s2_base_url=app.state.s2_base_url,
                message=req.message,
                model_profile=req.model_id,
                correlation_id=correlation_id,
            )
            return JSONResponse(content=result)
    elif req.model_profile:
        # DEPRECATED transition path: direct MK key
        logger.warning(
            "POST /execute — model_profile is DEPRECATED, use model_id instead "
            "(profile=%s, corr=%s)",
            req.model_profile, correlation_id,
        )
        profile_key = req.model_profile
    else:
        return JSONResponse(
            status_code=400,
            content={
                "error": "missing_model_identity",
                "reason": "Either model_id or model_profile must be provided.",
                "correlation_id": correlation_id,
            },
        )

    logger.info(
        "POST /execute — model_id=%s profile_key=%s corr=%s msg=%s",
        req.model_id or "(none)", profile_key, correlation_id, req.message[:80],
    )

    # --- Route via MK profile_key (existing logic) ---
    decision = decide_route(
        profile_key=profile_key,
        worker_models=app.state.worker_models,
        worker_policy=app.state.worker_policy,
        s5_base_url=app.state.s5_base_url,
    )

    if decision.target == "s5":
        # AP-5: Resolve dynamic LLM endpoint from Registry
        llm_endpoint = _resolve_llm_endpoint(
            getattr(app.state, "registry_store", None)
        )
        if llm_endpoint:
            logger.info("Dynamic LLM endpoint: %s (corr=%s)", llm_endpoint, correlation_id)

        result = forward_to_s5(
            s5_base_url=app.state.s5_base_url,
            task=req.message,
            profile_key=profile_key,
            correlation_id=correlation_id,
            bundle=decision.bundle,
            worker_instructions=getattr(app.state, "worker_instructions", None),
            llm_endpoint=llm_endpoint,
        )
        return JSONResponse(content=result)

    elif decision.target == "s2":
        result = forward_to_s2(
            s2_base_url=app.state.s2_base_url,
            message=req.message,
            model_profile=profile_key,
            correlation_id=correlation_id,
        )
        return JSONResponse(content=result)

    else:
        logger.warning("Execution routing failed: %s", decision.reason)
        return JSONResponse(
            status_code=503 if "unavailable" in decision.reason else 400,
            content={
                "error": "execution_routing_failed",
                "reason": decision.reason,
                "correlation_id": correlation_id,
            },
        )


@app.get("/api/worker/models")
async def worker_models():
    """
    Worker Discovery API (WP 3.1 §3.9).

    Returns capabilities, status, and readiness for each model.
    worker_ready = capabilities includes 'worker' AND S5 is reachable.
    Computed per request, not cached.
    """
    models = getattr(app.state, "worker_models", {})
    s5_url = getattr(app.state, "s5_base_url", DEFAULT_S5_URL)

    # Check S5 once for all models (not per-model)
    s5_online = check_s5_available(s5_url)

    result = []
    for key, model in models.items():
        caps = model.get("capabilities", [])
        is_worker = "worker" in caps
        result.append({
            "profile_key": key,
            "display_name": model.get("display_name", key),
            "runtime": model.get("runtime", "unknown"),
            "device": "spark",  # Phase 3: single device. Phase 3.x: multi-device.
            "capabilities": caps,
            "status": model.get("status", "unknown"),
            "runtime_status": "online" if (is_worker and s5_online) or (not is_worker) else "unknown",
            "worker_ready": is_worker and s5_online,
        })

    return result


# ============================================================================
# GET /api/profiles — Unified profile view (WP 3.3ax)
# ============================================================================


def _build_profiles_from_registry(
    store: "RegistryStore",
    worker_models: dict[str, dict],
    s5_base_url: str,
) -> list[dict]:
    """
    Build profiles from Registry DB + MK governance overlay.

    AP-3: Replaces S2 HTTP polling. Keys on runtime_profile_id
    (1:N safe — Qwen3-32B shows as vllm + trt separate entries).

    MK governance overlay joins on model_id and applies to ALL
    matching instances of that model.

    Three profile states:
      - Full stack (Registry + MK): worker badge + lifecycle + execute
      - Registry only (no MK): chat-only, lifecycle available
      - MK only (model_id not in Registry): visible as not_deployed
    """
    profiles: dict[str, dict] = {}

    # --- Step 1: All instances from Registry (keyed by runtime_profile_id) ---
    s5_online = check_s5_available(s5_base_url)

    for inst in store.list_instances_with_models():
        profiles[inst.runtime_profile_id] = {
            "model_id": inst.model_id,
            "display_name": inst.display_name,
            "runtime": inst.runtime,
            "device": inst.device,
            "runtime_profile_id": inst.runtime_profile_id,
            "runtime_status": inst.runtime_status,
            "max_seq_len": inst.max_seq_len,
            "capabilities": ["chat"],
            "governance_status": None,
            "context_limit": inst.max_seq_len,
            "max_tokens": None,
            "worker_ready": False,
        }

    # --- Step 2: MK governance overlay (joins on model_id) ---
    # Build model_id → list of profile keys for efficient lookup
    model_id_to_pids: dict[str, list[str]] = {}
    for pid, p in profiles.items():
        mid = p["model_id"]
        model_id_to_pids.setdefault(mid, []).append(pid)

    for _mk_key, mk in worker_models.items():
        mid = mk.get("model_id", "")
        if not mid:
            continue

        caps = mk.get("capabilities", ["chat"])
        is_worker = "worker" in caps

        if mid in model_id_to_pids:
            # Apply MK overlay to ALL instances of this model
            for pid in model_id_to_pids[mid]:
                profiles[pid]["display_name"] = mk.get(
                    "display_name", profiles[pid]["display_name"]
                )
                profiles[pid]["capabilities"] = caps
                profiles[pid]["governance_status"] = mk.get("status", "unknown")
                profiles[pid]["context_limit"] = mk.get("context_limit")
                profiles[pid]["max_tokens"] = mk.get("max_tokens")
                profiles[pid]["worker_ready"] = is_worker and s5_online
        else:
            # MK model not in Registry (not yet deployed)
            profiles[f"mk-{mid}"] = {
                "model_id": mid,
                "display_name": mk.get("display_name", mid),
                "runtime": mk.get("runtime", "unknown"),
                "device": "spark",
                "runtime_profile_id": None,
                "runtime_status": "not_deployed",
                "max_seq_len": None,
                "capabilities": caps,
                "governance_status": mk.get("status", "unknown"),
                "context_limit": mk.get("context_limit"),
                "max_tokens": mk.get("max_tokens"),
                "worker_ready": False,
            }

    return sorted(profiles.values(), key=lambda p: p["model_id"])


def _build_profiles(
    s2_client: S2ProfilesClient,
    worker_models: dict[str, dict],
    s5_base_url: str,
) -> list[dict]:
    """
    Merge S2 runtime facts with MK governance overlay.

    Stateless per-request aggregation (no caching). Temporary stepping
    stone — will be replaced by Epoptis registry reads in WP 3.4.

    Three profile states (§3.11):
      - Full stack (S2 + MK): worker badge + lifecycle + execute
      - S2 only (no MK): chat-only, lifecycle available, no worker badge
      - MK only (not deployed): visible as not_deployed, no lifecycle
    """
    profiles: dict[str, dict] = {}

    # --- Step 1: S2 Heavy profiles (infrastructure truth) ---
    heavy_status = s2_client.get_heavy_status()
    active_pid = heavy_status.active_profile_id if heavy_status else None
    active_state = heavy_status.state if heavy_status else "UNKNOWN"

    for p in s2_client.get_heavy_profiles():
        # Determine runtime_status from slot state + active profile
        if active_pid == p.id:
            runtime_status = "running" if active_state == "READY" else active_state.lower()
        else:
            runtime_status = "idle"

        profiles[p.model_name] = {
            "model_id": p.model_name,
            "display_name": p.display,
            "runtime": p.runtime,
            "device": "spark",
            "runtime_profile_id": p.id,
            "runtime_status": runtime_status,
            "max_seq_len": p.max_seq_len,
            "capabilities": ["chat"],
            "governance_status": None,
            "context_limit": p.max_seq_len,
            "max_tokens": None,
            "worker_ready": False,
        }

    # --- Step 1b: S2 Ollama models ---
    for m in s2_client.get_ollama_models():
        profiles[m.id] = {
            "model_id": m.id,
            "display_name": m.display,
            "runtime": "ollama",
            "device": "spark",
            "runtime_profile_id": None,
            "runtime_status": "running",
            "max_seq_len": None,
            "capabilities": ["chat"],
            "governance_status": None,
            "context_limit": None,
            "max_tokens": None,
            "worker_ready": False,
        }

    # --- Step 2: MK governance overlay ---
    s5_online = check_s5_available(s5_base_url)

    for _mk_key, mk in worker_models.items():
        mid = mk.get("model_id", "")
        if not mid:
            continue

        caps = mk.get("capabilities", ["chat"])
        is_worker = "worker" in caps

        if mid in profiles:
            # MK overlay on existing S2 profile (display_name: MK wins §3.10)
            profiles[mid]["display_name"] = mk.get("display_name", profiles[mid]["display_name"])
            profiles[mid]["capabilities"] = caps
            profiles[mid]["governance_status"] = mk.get("status", "unknown")
            profiles[mid]["context_limit"] = mk.get("context_limit")
            profiles[mid]["max_tokens"] = mk.get("max_tokens")
            profiles[mid]["worker_ready"] = is_worker and s5_online
        else:
            # MK model without S2 profile (e.g. Nemotron — not yet deployed)
            profiles[mid] = {
                "model_id": mid,
                "display_name": mk.get("display_name", mid),
                "runtime": mk.get("runtime", "unknown"),
                "device": "spark",
                "runtime_profile_id": None,
                "runtime_status": "not_deployed",
                "max_seq_len": None,
                "capabilities": caps,
                "governance_status": mk.get("status", "unknown"),
                "context_limit": mk.get("context_limit"),
                "max_tokens": mk.get("max_tokens"),
                "worker_ready": False,
            }

    return sorted(profiles.values(), key=lambda p: p["model_id"])


@app.get("/api/profiles")
async def get_profiles():
    """
    Unified profile view (WP 3.3ax, AP-3: Registry-backed).

    Primary: reads from Registry DB (1:N safe, all runtimes per model).
    Fallback: S2 HTTP polling (temporary, removed in AP-7).
    MK governance overlay applied in both paths.
    """
    models = getattr(app.state, "worker_models", {})
    s5_url = getattr(app.state, "s5_base_url", DEFAULT_S5_URL)

    # AP-3: Registry path (primary)
    store = getattr(app.state, "registry_store", None)
    if store is not None:
        result = _build_profiles_from_registry(
            store=store,
            worker_models=models,
            s5_base_url=s5_url,
        )
        return result

    # Fallback: S2 HTTP (temporary scaffolding, removed in AP-7)
    s2_client: S2ProfilesClient = getattr(app.state, "s2_client", None)
    if s2_client is None:
        return JSONResponse(
            status_code=503,
            content={"error": "Neither Registry DB nor S2 client available"},
        )

    logger.warning("Using S2 fallback for /api/profiles (Registry DB not available)")
    result = _build_profiles(
        s2_client=s2_client,
        worker_models=models,
        s5_base_url=s5_url,
    )
    return result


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
