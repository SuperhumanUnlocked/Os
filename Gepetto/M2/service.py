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
# DocID: "m2-service-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ExecutionRouter"
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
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
  GET  /api/worker/models — Worker discovery (capabilities + status)
  GET  /health            — Health check

Design:
  - M2 and S5 are separate HTTP services (AD-3.5)
  - M2 passes governance bundle inline to S5 (AD-3.6)
  - M2 MUST NOT: parse tasks, inspect tool history, preflight, loop state,
    import EC.workerbee (AD-3.8)
  - M2 starts without S5 and reports degraded capability (AD-3.9)
  - M2 /execute = 3 lookups + 1 forward (thin router)

Start:
  python -m Gepetto.M2.service

Coexistence:
  M2 gains this HTTP surface IN ADDITION TO the existing library interface.
  S1 (file_service) continues to import PolicyEngine as Python library.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
import yaml
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .flow.execution_router import check_s5_available, decide_route, forward_to_s5, forward_to_s2
from .policy.governance_bundle import assemble_governance_bundle, has_worker_capability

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
# Pydantic Models (API contract)
# ============================================================================


class ExecuteRequest(BaseModel):
    """M2 /execute input — Phase 3 minimal test contract."""
    message: str
    model_profile: str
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
    logger.info("S5 URL: %s", s5_url)
    logger.info("S2 URL: %s", s2_url)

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
    Unified execution entry point (AD-3.2).

    Thin structural router: 3 lookups + 1 forward.
    Worker unavailable = explicit error, no silent S2 fallback (AD-3.7).
    """
    import uuid as _uuid
    correlation_id = req.correlation_id or f"corr-{_uuid.uuid4().hex[:12]}"

    logger.info(
        "POST /execute — profile=%s corr=%s msg=%s",
        req.model_profile, correlation_id, req.message[:80],
    )

    decision = decide_route(
        profile_key=req.model_profile,
        worker_models=app.state.worker_models,
        worker_policy=app.state.worker_policy,
        s5_base_url=app.state.s5_base_url,
    )

    if decision.target == "s5":
        result = forward_to_s5(
            s5_base_url=app.state.s5_base_url,
            task=req.message,
            profile_key=req.model_profile,
            correlation_id=correlation_id,
            bundle=decision.bundle,
            worker_instructions=getattr(app.state, "worker_instructions", None),
        )
        return JSONResponse(content=result)

    elif decision.target == "s2":
        result = forward_to_s2(
            s2_base_url=app.state.s2_base_url,
            message=req.message,
            model_profile=req.model_profile,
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
# Main
# ============================================================================

if __name__ == "__main__":
    uvicorn.run(
        "Gepetto.M2.service:app",
        host=DEFAULT_HOST,
        port=DEFAULT_PORT,
        log_level="info",
    )
