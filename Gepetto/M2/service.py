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
#   AP-3: Registry-backed /api/profiles (fail-fast if DB missing).
#   AP-5: Dynamic LLM endpoint from Registry → S5 /run payload.
#   AP-7: YAML/S2 fallback removed. Registry DB is mandatory.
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
)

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


def load_worker_governance(policies_dir: Path | None = None) -> dict[str, dict]:
    """Load worker_governance.yaml — governance overlay keyed by model_id (WP 3.4x)."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_governance.yaml"
    if not path.exists():
        logger.warning("worker_governance.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("worker_governance", {})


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
# Per-request Registry access (WAL cross-process fix)
# ============================================================================


def _get_fresh_store() -> "RegistryStore | None":
    """Create a fresh RegistryStore for cross-process reads.

    In WAL mode, a long-lived SQLite connection pins a stale read snapshot.
    S2 writes runtime_status changes that M2 must see on each request.
    Per-request instantiation guarantees a fresh WAL snapshot every time.

    Returns None if Registry module is unavailable or DB cannot be opened.
    Caller MUST call store.close() when done (use try/finally).
    """
    if not _REGISTRY_AVAILABLE:
        return None
    try:
        return RegistryStore()
    except Exception as e:
        logger.warning("Failed to open Registry DB (non-fatal): %s", e)
        return None


# ============================================================================
# Pydantic Models (API contract)
# ============================================================================


class ExecuteRequest(BaseModel):
    """M2 /execute input — WP 3.4x."""
    message: str
    model_id: str = ""              # Canonical: "nvidia/Qwen3-8B-FP4" or "qwen2.5:32b"
    correlation_id: str = ""
    max_tokens: int | None = None   # UI override for worker max_tokens, None = governance default


# ============================================================================
# FastAPI App
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load MK policies + service URLs at startup."""
    logger.info("M2 Service starting...")

    # Load MK policies (M2 reads, MK owns)
    app.state.worker_governance = load_worker_governance()
    app.state.worker_policy = load_worker_policy()
    app.state.worker_instructions = load_worker_instructions()
    logger.info(
        "Loaded %d worker governance entries: %s",
        len(app.state.worker_governance),
        sorted(app.state.worker_governance.keys()),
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

    # AP-7: Registry DB is mandatory (fail-fast, no S2 fallback)
    if not _REGISTRY_AVAILABLE:
        logger.error(
            "FATAL: EC.registry module not available. "
            "Cannot start M2 without Registry DB."
        )
        raise RuntimeError("EC.registry module not available")

    from Gepetto.EC.registry.store import _DEFAULT_DB_PATH
    if not _DEFAULT_DB_PATH.exists():
        logger.error(
            "FATAL: Registry DB not found at %s. "
            "Run: python -m Gepetto.EC.registry.migrate "
            "--runtimes Gepetto/EC/router/config/runtimes.yaml.legacy "
            "--specs D:\\Lab\\Spark\\agent\\specs\\",
            _DEFAULT_DB_PATH,
        )
        raise RuntimeError(f"Registry DB not found: {_DEFAULT_DB_PATH}")

    # Validate DB is openable + D-9 governance check (then close — no long-lived singleton)
    try:
        startup_store = RegistryStore()
        n = startup_store.count_instances()
        logger.info("Registry DB validated: %d instances", n)

        # WP 3.4x D-9: Validate governance entries against S0 Registry
        if app.state.worker_governance:
            known_models = {m.model_id for m in startup_store.list_models()}
            for gov_model_id in app.state.worker_governance:
                if gov_model_id not in known_models:
                    logger.warning(
                        "MK governance entry '%s' has no matching S0 model "
                        "(stale config or model not yet deployed)",
                        gov_model_id,
                    )

        startup_store.close()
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
    """Health check. Reports worker model count and S5 availability."""
    gov_count = len(getattr(app.state, "worker_governance", {}))
    return {
        "status": "healthy",
        "worker_governance_loaded": gov_count,
    }


@app.post("/execute")
async def execute(req: ExecuteRequest):
    """
    Unified execution entry point (AD-3.2, WP 3.4x).

    S0-based routing: S0 capabilities.tools + MK governance → S5 or S2.
    Worker unavailable = explicit error, no silent S2 fallback (AD-3.7).
    No running instance = error (D-4).

    AP-5: Resolves dynamic LLM endpoint from Registry for S5 worker tasks.
    """
    import uuid as _uuid
    correlation_id = req.correlation_id or f"corr-{_uuid.uuid4().hex[:12]}"

    # --- Step 1: Get running Heavy from S0 (fresh connection per request) ---
    store = _get_fresh_store()
    if store is None:
        return JSONResponse(status_code=503, content={
            "error": "registry_unavailable",
            "reason": "Registry DB not available",
            "correlation_id": correlation_id,
        })

    try:
        running = store.get_running_heavy_instance("spark")

        # --- Step 2: Validate model_id matches running instance ---
        if req.model_id and running and running.model_id != req.model_id:
            return JSONResponse(status_code=409, content={
                "error": "model_mismatch",
                "reason": f"Requested '{req.model_id}' but '{running.model_id}' is running",
                "correlation_id": correlation_id,
            })

        logger.info(
            "POST /execute — running=%s corr=%s msg=%s",
            running.model_id if running else "(none)", correlation_id, req.message[:80],
        )

        # --- Step 3: S0-based routing decision ---
        decision = decide_route(
            s0_instance=running,
            worker_governance=app.state.worker_governance,
            worker_policy=app.state.worker_policy,
            s5_base_url=app.state.s5_base_url,
        )

        # --- Step 4: Prepare forwarding data (still need store for LLM endpoint) ---
        llm_endpoint = None
        if decision.target == "s5":
            # Step 5b: UI max_tokens override (capped at context_limit)
            if req.max_tokens and decision.bundle:
                gov_context = decision.bundle["profile"].get("context_limit", 32768)
                decision.bundle["profile"]["max_tokens"] = min(req.max_tokens, gov_context)
            llm_endpoint = _resolve_llm_endpoint(store)
            if llm_endpoint:
                logger.info("Dynamic LLM endpoint: %s (corr=%s)", llm_endpoint, correlation_id)
    finally:
        store.close()

    # --- Step 5: Forward (store closed, only HTTP calls from here) ---
    if decision.target == "s5":
        result = forward_to_s5(
            s5_base_url=app.state.s5_base_url,
            task=req.message,
            profile_key=running.model_id,  # D-6: value is model_id, field name kept for S5 compat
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
            model_profile=running.model_id if running else req.model_id,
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
async def worker_models_endpoint():
    """
    Worker Discovery API (WP 3.4x).

    Returns governance entries with S5 readiness.
    worker_ready = model_id in governance AND S5 is reachable.
    """
    governance = getattr(app.state, "worker_governance", {})
    s5_url = getattr(app.state, "s5_base_url", DEFAULT_S5_URL)
    s5_online = check_s5_available(s5_url)

    result = []
    for model_id, gov in governance.items():
        result.append({
            "model_id": model_id,
            "status": gov.get("status", "unknown"),
            "max_tokens": gov.get("max_tokens", 4096),
            "temperature": gov.get("temperature", 0),
            "context_limit": gov.get("context_limit"),
            "worker_ready": s5_online,
        })

    return result


# ============================================================================
# GET /api/profiles — Unified profile view (WP 3.3ax)
# ============================================================================


def _build_profiles_from_registry(
    store: "RegistryStore",
    worker_governance: dict[str, dict],
    s5_base_url: str,
) -> list[dict]:
    """
    Build profiles from Registry DB + MK governance overlay (WP 3.4x).

    AP-3: Keys on runtime_profile_id.
    MK governance overlay joins on model_id.
    Capabilities derived from S0 capabilities_dict["tools"].

    Three profile states:
      - Full stack (Registry + MK): worker badge + lifecycle + execute
      - Registry only (no MK): chat-only, lifecycle available
      - MK only (model_id not in Registry): visible as not_deployed
    """
    profiles: dict[str, dict] = {}

    # --- Step 1: All instances from Registry (keyed by runtime_profile_id) ---
    s5_online = check_s5_available(s5_base_url)

    for inst in store.list_instances_with_models():
        # Derive capabilities from S0
        caps = inst.capabilities_dict
        has_tools = caps.get("tools", False) is True
        semantic_caps = ["chat", "worker"] if has_tools else ["chat"]

        profiles[inst.runtime_profile_id] = {
            "model_id": inst.model_id,
            "display_name": inst.display_name,
            "runtime": inst.runtime,
            "device": inst.device,
            "runtime_profile_id": inst.runtime_profile_id,
            "runtime_status": inst.runtime_status,
            "max_seq_len": inst.max_seq_len,
            "capabilities": semantic_caps,
            "governance_status": None,
            "context_limit": inst.max_seq_len,
            "max_tokens": None,
            "worker_ready": False,
        }

    # --- Step 2: MK governance overlay (joins on model_id) ---
    model_id_to_pids: dict[str, list[str]] = {}
    for pid, p in profiles.items():
        mid = p["model_id"]
        model_id_to_pids.setdefault(mid, []).append(pid)

    for model_id, gov in worker_governance.items():
        if model_id in model_id_to_pids:
            for pid in model_id_to_pids[model_id]:
                profiles[pid]["governance_status"] = gov.get("status", "unknown")
                profiles[pid]["context_limit"] = gov.get("context_limit")
                profiles[pid]["max_tokens"] = gov.get("max_tokens")
                # worker_ready: has tools capability (from S0) + S5 online + governed
                has_tools = "worker" in profiles[pid]["capabilities"]
                profiles[pid]["worker_ready"] = has_tools and s5_online
        else:
            # MK model not in Registry (not yet deployed)
            profiles[f"mk-{model_id}"] = {
                "model_id": model_id,
                "display_name": model_id,
                "runtime": "unknown",
                "device": "spark",
                "runtime_profile_id": None,
                "runtime_status": "not_deployed",
                "max_seq_len": None,
                "capabilities": ["chat", "worker"],
                "governance_status": gov.get("status", "unknown"),
                "context_limit": gov.get("context_limit"),
                "max_tokens": gov.get("max_tokens"),
                "worker_ready": False,
            }

    return sorted(profiles.values(), key=lambda p: p["model_id"])




@app.get("/api/profiles")
async def get_profiles():
    """
    Unified profile view (WP 3.3ax, AP-3/AP-7: Registry-backed, no fallback).

    Registry DB is mandatory (AP-7). MK governance overlay applied.
    """
    governance = getattr(app.state, "worker_governance", {})
    s5_url = getattr(app.state, "s5_base_url", DEFAULT_S5_URL)

    store = _get_fresh_store()
    if store is None:
        return JSONResponse(
            status_code=503,
            content={"error": "Registry DB not available"},
        )

    try:
        result = _build_profiles_from_registry(
            store=store,
            worker_governance=governance,
            s5_base_url=s5_url,
        )
    finally:
        store.close()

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
