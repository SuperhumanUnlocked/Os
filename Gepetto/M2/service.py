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
#   BL-032 AP-c1a: profile_alias-based routing (hard break from model_id).
#   Triple-AND worker eligibility (profile + client + tools + S5).
#   Temperature from worker_policy.defaults (worker_governance.yaml dissolved).
#   Context validation via Enum model (context_requested in context_allowed).
#   Coexists with existing library usage by S1 (file_service imports M2).
# DocID: "m2-service-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ExecutionRouter"
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.WorkerPolicy"
#   - "Gepetto.M2.ClientsPolicy"
#   - "Gepetto.EC.Registry.Store"
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:uvicorn@0.24.0"
#   - "pip:pyyaml@6.0.1"
#   - "pip:httpx@0.27.0"
# ---

"""
M2 HTTP Service (WP 3.3, AD-3.2, AD-3.5, BL-032 AP-c1a)

Port 8200 | Unified Execution Entry Point

Endpoints:
  POST /execute        - Route to S5 (worker) or S2 (chat) by profile_alias
  GET  /api/profiles   - Unified profile view (BL-032 AP-c1a Concept v1.0.0 Sec 3.8)
  GET  /health         - Health check

Design (post BL-032 AP-c1a):
  - ExecuteRequest identity key = profile_alias (hard break, no model_id fallback)
  - Worker eligibility = triple-AND (profile.worker_capable + client.worker_authorized
    + profile.capabilities.tools + s5_online) evaluated in execution_router.decide_route
  - Context = Enum model (context_requested in profile.context_allowed; Sec 3.7)
  - max_tokens independent of context (Sec 3.4 R2)
  - Temperature from worker_policy.defaults (Sec 3.6 Q1); worker_governance.yaml
    no longer loaded (Concept v1.0.0 Sec 3)
  - client_id resolved from X-Client-Id header with spark_llm default;
    concrete values survive until BL-045 (Client Identity Abstraction)

Coexistence:
  M2 gains this HTTP surface IN ADDITION TO the existing library interface.
  S1 (file_service) continues to import PolicyEngine as Python library.
"""

from __future__ import annotations

import json
import logging
import os
import uuid as _uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import urlsplit, urlunsplit

import httpx
import uvicorn
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .clients.s2_profiles_client import S2ProfilesClient
from .clients_policy import load_clients, is_worker_authorized  # noqa: F401 (AP-a3)
from .flow.execution_router import (
    check_s5_available,
    decide_route,
    forward_to_s2,
    forward_to_s2_ollama,
    forward_to_s5,
    normalize_s2_response,
)

# AP-3: Registry import (AD-3.8 amended - shared infra OK)
try:
    from Gepetto.EC.registry.models import (  # noqa: F401 (type hints)
        InstanceWithProfile,
        Profile,
    )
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
DEFAULT_MAX_TOKENS = 4096

# BL-032 AP-c1a: header-driven client identity with safe default for the
# single-device UI case. Concrete values (spark_llm, claude_desktop,
# chatgpt_desktop) survive until BL-045 (Client Identity Abstraction)
# migrates them to abstract roles. The header-extraction mechanism
# survives that migration; only the value space changes.
CLIENT_ID_HEADER = "X-Client-Id"
DEFAULT_CLIENT_ID = "spark_llm"

MK_POLICIES_DIR = Path(__file__).parent.parent / "MK" / "policies"


# ============================================================================
# MK Policy Loaders (M2 reads, MK owns)
# ============================================================================


def load_worker_policy(policies_dir: Path | None = None) -> dict:
    """Load worker_policy.yaml - safety limits, tool permissions, defaults."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_policy.yaml"
    if not path.exists():
        logger.warning("worker_policy.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("worker_policy", {})


def load_worker_instructions(policies_dir: Path | None = None) -> dict:
    """Load worker_instructions.yaml - approved worker instruction bundle (AD-3.10)."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_instructions.yaml"
    if not path.exists():
        logger.warning("worker_instructions.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("worker_instructions", {})


# BL-032 AP-a3: clients.yaml loader + worker_authorized gate live in a
# dedicated module (clients_policy.py) so they remain testable without
# pulling in the Router/S5 import chain. Re-exported via the top-level
# import for legacy call sites.


def _load_service_urls() -> tuple[str, str, str | None]:
    """Load S5, S2, and Agent URLs from runtime.json if available.

    Returns:
        (s5_url, s2_url, agent_url) - agent_url is spark.endpoint or None.
    """
    s5_url = DEFAULT_S5_URL
    s2_url = DEFAULT_S2_URL
    agent_url: str | None = None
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
# Dynamic LLM Endpoint Resolution (BL-032 AP-c1a)
# ============================================================================


def _get_spark_host() -> str | None:
    """Get Spark host from ENV or runtime.json.

    Priority: GEPETTO_SPARK_HOST env > runtime.json spark.endpoint > None.
    Consistent with Phase 2.10 Portability Contract (Sec 5.6 ENV Bridge).
    """
    env_host = os.environ.get("GEPETTO_SPARK_HOST")
    if env_host:
        return env_host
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


def _resolve_llm_endpoint(instance: "InstanceWithProfile | None") -> str | None:
    """Resolve the OpenAI-compatible LLM endpoint for a heavy instance.

    BL-032 AP-c1a: accepts the already-looked-up InstanceWithProfile
    directly. Callers (/execute) have it in hand - a second Registry
    query is unnecessary. Removes the legacy device="spark" hard-code.

    Host substitution (Phase 2.10 Portability): Registry stores
    Spark-local endpoints (127.0.0.1). Consumers on Windows need the
    Spark network IP via GEPETTO_SPARK_HOST or runtime.json. Consistent
    with S2 runtimes_loader and S5 http_adapter.

    Returns None if the instance is None or has no endpoint; S5 then
    falls back to its runtime.json default.
    """
    if instance is None or not instance.endpoint:
        return None
    try:
        ep = instance.endpoint.rstrip("/")
        spark_host = _get_spark_host()
        if spark_host:
            parsed = urlsplit(ep)
            new_netloc = (
                f"{spark_host}:{parsed.port}" if parsed.port else spark_host
            )
            ep = urlunsplit(parsed._replace(netloc=new_netloc))
        return f"{ep}/v1"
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
    Caller should use as context manager: `with _get_fresh_store() as store:`
    """
    if not _REGISTRY_AVAILABLE:
        return None
    try:
        return RegistryStore()
    except Exception as e:
        logger.warning("Failed to open Registry DB (non-fatal): %s", e)
        return None


# ============================================================================
# Pydantic Models + Dispatch Contract (BL-032 AP-c1a)
# ============================================================================


class ExecuteRequest(BaseModel):
    """M2 /execute input (BL-032 AP-c1a, Concept v1.0.0 Sec 3.2).

    Hard break from the legacy model_id schema - profile_alias is the sole
    identity key. Missing profile_alias -> 422 from FastAPI (Pydantic-auto).

    context_requested: optional Enum-style override; must be in
    profile.context_allowed (Sec 3.7). None -> max(allowed).

    max_tokens: independent dimension from context (Sec 3.4 R2). None ->
    profile.max_tokens_default -> DEFAULT_MAX_TOKENS.

    messages: optional conversation history for S2 chat (NOT forwarded to S5).
    """
    message: str
    profile_alias: str
    correlation_id: str = ""
    max_tokens: int | None = None
    context_requested: int | None = None
    messages: list[dict] | None = None


class DispatchPlan(TypedDict, total=False):
    """Structured hand-off from the routing phase (inside the store
    context) to the forward phase (after the store closes).

    Fields:
      target:       "s5" | "s2" | "s2_ollama" | "error"
      reason:       Human-readable explanation (populated for "error")
      bundle:       Governance bundle for S5 (only when target == "s5")
      model_handle: HF-style handle for OpenAI `model` field (s2_ollama, s5)
      runtime:      profile.runtime for response normalization (s2, s2_ollama)
      llm_endpoint: Resolved LLM URL for S5 (only when target == "s5")
    """
    target: str
    reason: str
    bundle: dict | None
    model_handle: str
    runtime: str
    llm_endpoint: str | None


def _extract_client_id(request: Request) -> str:
    """Resolve the caller's client_id from the X-Client-Id header.

    BL-032 AP-c1a: header-driven with safe default. Concrete values
    (spark_llm, claude_desktop, chatgpt_desktop) are looked up verbatim
    against clients.yaml in worker_authorized / worker_policy evaluation.

    TODO(BL-045): migrate to abstract roles - the header extraction
    mechanism survives; only the value space changes.
    """
    return request.headers.get(CLIENT_ID_HEADER, DEFAULT_CLIENT_ID)


# ============================================================================
# FastAPI App
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load MK policies + service URLs at startup (BL-032 AP-c1a).

    worker_governance.yaml is no longer loaded - its contents migrated
    to profiles.* and worker_policy.defaults. The D-9 governance-vs-Registry
    cross-check is removed (the models table is gone; the former join key
    model_id is no longer a registry entity).
    """
    logger.info("M2 Service starting...")

    # MK policies (M2 reads, MK owns)
    app.state.worker_policy = load_worker_policy()
    app.state.worker_instructions = load_worker_instructions()
    app.state.clients = load_clients()
    logger.info(
        "Loaded %d client definitions: %s",
        len(app.state.clients),
        sorted(app.state.clients.keys()),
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
        logger.warning("No worker instructions loaded - S5 will use defaults")

    # Service URLs
    s5_url, s2_url, agent_url = _load_service_urls()
    app.state.s5_base_url = s5_url
    app.state.s2_base_url = s2_url
    app.state.s2_client = S2ProfilesClient(s2_url)
    app.state.agent_url = agent_url
    logger.info("S5 URL: %s", s5_url)
    logger.info("S2 URL: %s", s2_url)
    logger.info("Agent URL: %s", agent_url or "(not configured)")

    # Registry DB is mandatory (fail-fast, AP-7)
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

    # Validate DB is openable (no long-lived singleton)
    try:
        with RegistryStore() as startup_store:
            n = startup_store.count_instances()
            logger.info("Registry DB validated: %d instances", n)
    except Exception as e:
        logger.error("FATAL: Registry DB init failed: %s", e)
        raise RuntimeError(f"Registry DB init failed: {e}") from e

    logger.info("M2 Service ready on port %d", DEFAULT_PORT)
    yield
    logger.info("M2 Service shutting down...")


app = FastAPI(
    title="Gepetto M2 Service",
    version="0.2.0",  # BL-032 AP-c1a
    lifespan=lifespan,
)


# ============================================================================
# Endpoints
# ============================================================================


@app.get("/health")
async def health():
    """Health check."""
    return {"status": "healthy"}


@app.post("/execute")
async def execute(req: ExecuteRequest, request: Request):
    """Unified execution entry point (AD-3.2, BL-032 AP-c1a).

    Routing is profile_alias-driven:
      1. Profile lookup (404 on miss).
      2. Validate context_requested in profile.context_allowed (Enum Sec 3.7).
      3. Resolve max_tokens (independent dimension Sec 3.4 R2).
      4. Branch on profile.runtime:
         - ollama   -> fetch Ollama instance (404 if not running) -> s2_ollama
         - vllm/trt -> fetch running Heavy -> alias-match defensive check
                      -> triple-AND decide_route -> s5 | s2 | error
      5. Dispatch outside the store context (HTTP-only phase).

    Concept v1.0.0 Sec 3.1 (triple-AND), Sec 3.2 (request schema),
    Sec 3.7 (Enum context).
    """
    correlation_id = req.correlation_id or f"corr-{_uuid.uuid4().hex[:12]}"
    client_id = _extract_client_id(request)

    store = _get_fresh_store()
    if store is None:
        return JSONResponse(status_code=503, content={
            "error": "registry_unavailable",
            "reason": "Registry DB not available",
            "correlation_id": correlation_id,
        })

    dispatch: DispatchPlan = {}

    with store:
        # ----- 1. Profile lookup -----
        profile = store.get_profile_by_alias(req.profile_alias)
        if profile is None:
            return JSONResponse(status_code=404, content={
                "error": "profile_not_found",
                "profile_alias": req.profile_alias,
                "correlation_id": correlation_id,
            })

        # ----- 2. Context validation (Enum Sec 3.7) -----
        allowed = profile.context_allowed
        if req.context_requested is None:
            selected_context_limit = max(allowed) if allowed else 0
        elif req.context_requested in allowed:
            selected_context_limit = req.context_requested
        else:
            return JSONResponse(status_code=400, content={
                "error": "context_not_allowed",
                "requested": req.context_requested,
                "allowed": allowed,
                "correlation_id": correlation_id,
            })

        # ----- 3. max_tokens resolution (Sec 3.4 R2, independent dimension) -----
        resolved_max_tokens = (
            req.max_tokens
            if req.max_tokens is not None
            else (profile.max_tokens_default or DEFAULT_MAX_TOKENS)
        )

        # ----- 4. Branch on runtime -> build dispatch plan -----
        if profile.runtime == "ollama":
            inst = store.get_instance_with_profile(req.profile_alias)
            if inst is None or inst.runtime_status != "running":
                return JSONResponse(status_code=404, content={
                    "error": "profile_not_running",
                    "profile_alias": req.profile_alias,
                    "correlation_id": correlation_id,
                })
            dispatch = {
                "target": "s2_ollama",
                "model_handle": profile.model_handle,
                "runtime": profile.runtime,
            }
        else:
            # Heavy runtimes (vllm, trt, sglang)
            instance = store.get_running_heavy_instance(profile.device_id)
            if instance is None:
                return JSONResponse(status_code=404, content={
                    "error": "no_heavy_running",
                    "profile_alias": req.profile_alias,
                    "device_id": profile.device_id,
                    "correlation_id": correlation_id,
                })
            # Defensive: UI guarantees alias-match via exclusive-slot lock,
            # but direct-API callers can request a profile whose device
            # currently hosts a different profile.
            if instance.profile_alias != req.profile_alias:
                return JSONResponse(status_code=404, content={
                    "error": "profile_not_running",
                    "requested": req.profile_alias,
                    "currently_running": instance.profile_alias,
                    "correlation_id": correlation_id,
                })

            s5_online = await check_s5_available(app.state.s5_base_url)
            decision = decide_route(
                instance=instance,
                clients_cfg=app.state.clients,
                client_id=client_id,
                worker_policy=app.state.worker_policy,
                s5_online=s5_online,
                selected_context_limit=selected_context_limit,
                max_tokens=resolved_max_tokens,
            )
            dispatch = {
                "target": decision.target,
                "reason": decision.reason,
                "bundle": decision.bundle,
                "model_handle": profile.model_handle,
                "runtime": profile.runtime,
                "llm_endpoint": (
                    _resolve_llm_endpoint(instance)
                    if decision.target == "s5"
                    else None
                ),
            }

        logger.info(
            "POST /execute - alias=%s runtime=%s client=%s target=%s corr=%s",
            profile.profile_alias, profile.runtime, client_id,
            dispatch.get("target"), correlation_id,
        )

    # ========================================================================
    # Store closed. Outbound HTTP only below this line.
    # ========================================================================

    target = dispatch.get("target")

    if target == "s2_ollama":
        result = await forward_to_s2_ollama(
            s2_base_url=app.state.s2_base_url,
            message=req.message,
            model_handle=dispatch["model_handle"],
            correlation_id=correlation_id,
            max_tokens=req.max_tokens,
            messages=req.messages,
        )
        return JSONResponse(
            content=normalize_s2_response(
                result, dispatch["runtime"], correlation_id
            )
        )

    if target == "s5":
        result = forward_to_s5(
            s5_base_url=app.state.s5_base_url,
            task=req.message,
            profile_alias=req.profile_alias,
            model_handle=dispatch["model_handle"],
            correlation_id=correlation_id,
            bundle=dispatch["bundle"],
            worker_instructions=getattr(app.state, "worker_instructions", None),
            llm_endpoint=dispatch.get("llm_endpoint"),
        )
        return JSONResponse(content=result)

    if target == "s2":
        result = await forward_to_s2(
            s2_base_url=app.state.s2_base_url,
            message=req.message,
            correlation_id=correlation_id,
            max_tokens=req.max_tokens,
            messages=req.messages,
        )
        return JSONResponse(
            content=normalize_s2_response(
                result, dispatch["runtime"], correlation_id
            )
        )

    # target == "error"
    reason = dispatch.get("reason", "unknown")
    logger.warning(
        "Execution routing failed: %s (corr=%s)", reason, correlation_id
    )
    status = 503 if "unavailable" in reason else 400
    return JSONResponse(
        status_code=status,
        content={
            "error": "execution_routing_failed",
            "reason": reason,
            "correlation_id": correlation_id,
        },
    )


# ============================================================================
# GET /api/profiles - Unified profile view (BL-032 AP-c1a Concept v1.0.0 Sec 3.8)
# ============================================================================


def _semantic_capabilities(capabilities: dict[str, Any] | None) -> list[str]:
    """Derive semantic capability labels from the S0 capabilities dict.

    Mirrors governance_bundle.py: "chat" is always present; "worker" is
    added when capabilities.tools is True.
    """
    caps = capabilities or {}
    result = ["chat"]
    if caps.get("tools") is True:
        result.append("worker")
    return result


def _build_profiles_response(
    rows: "list[InstanceWithProfile]",
    s5_online: bool,
) -> list[dict]:
    """Build the /api/profiles response payload per Concept v1.0.0 Sec 3.8.

    worker_ready is *derived state* - computed fresh on every call from
    worker_capable, capabilities.tools, and live S5 health (Sec 3.8). It
    reflects **technical readiness**; per-client authorization
    (clients.yaml.worker_authorized) is applied separately at /execute
    time via the triple-AND in execution_router.decide_route. Never
    cached or written back to the DB.
    """
    out = []
    for r in rows:
        caps = r.capabilities
        semantic_caps = _semantic_capabilities(caps)
        worker_ready = bool(
            r.worker_capable is True
            and caps.get("tools") is True
            and s5_online
        )
        out.append({
            "profile_alias": r.profile_alias,
            "device_id": r.device_id,
            "display_name": r.display_name or r.profile_alias,
            "runtime": r.runtime,
            "model_handle": r.model_handle,
            "model_alias": r.model_alias,
            "runtime_status": r.runtime_status,
            "context_allowed": r.context_allowed,
            "capabilities": semantic_caps,
            "worker_capable": bool(r.worker_capable),
            "worker_ready": worker_ready,
        })
    # Stable ordering for UI: device, then alias.
    out.sort(key=lambda p: (p["device_id"], p["profile_alias"]))
    return out


async def _sync_ollama_instances_best_effort(
    store: "RegistryStore",
    agent_url: str | None,
) -> None:
    """Sync Ollama instances via Agent2 (IC-5, IC-11). Best-effort.

    Network errors do not propagate. When the Ollama daemon is unreachable,
    instances are cleared (avoids stale entries).
    """
    if not agent_url:
        return
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{agent_url}/runtime/ollama/models")
            if resp.status_code == 200:
                data = resp.json()
                if data.get("reachable"):
                    model_ids = [m["name"] for m in data.get("models", [])]
                    store.sync_ollama_instances(model_ids)
                    logger.debug("Ollama sync: %d models", len(model_ids))
                else:
                    store.sync_ollama_instances([])
                    logger.debug("Ollama sync: daemon unreachable, cleared")
    except Exception as e:
        logger.debug("Ollama sync skipped (best-effort): %s", e)


@app.get("/api/profiles")
async def get_profiles(device_id: str | None = None):
    """Unified profile view (BL-032 AP-c1a Concept v1.0.0 Sec 3.8).

    Registry DB is mandatory (AP-7). Optional `device_id` query param
    filters to a single device.

    worker_ready is derived state (see _build_profiles_response docstring).
    """
    store = _get_fresh_store()
    if store is None:
        return JSONResponse(
            status_code=503,
            content={"error": "Registry DB not available"},
        )

    with store:
        await _sync_ollama_instances_best_effort(
            store, getattr(app.state, "agent_url", None)
        )

        if device_id:
            rows = store.list_instances_with_profiles_for_device(device_id)
        else:
            rows = store.list_instances_with_profiles()

    s5_online = await check_s5_available(
        getattr(app.state, "s5_base_url", DEFAULT_S5_URL)
    )
    return _build_profiles_response(rows, s5_online)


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
