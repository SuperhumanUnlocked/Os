"""
M2 HTTP Service — thin structural router (port 8200).

Invariants:
  - M2 MUST NOT parse tasks, inspect tool history, preflight, loop state, or
    import EC.workerbee (AD-3.8); it routes and validates only.
  - /execute = 3 lookups + 1 forward; dynamic LLM endpoint resolved from
    Registry per-request and passed to S5.
  - M2 starts without S5 and reports degraded capability (AD-3.9).
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections.abc import Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Sequence, TypeVar

import httpx2
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from os_organism.config.errors import RuntimeConfigError
from os_organism.config.loader import load_config
from os_organism.config.models import (
    RuntimeCapability,
    RuntimeConfig,
    RuntimeTargetConfig,
    ServiceEndpoint,
)
from os_organism.config.yaml_strict import strict_safe_load

# Registry import (AD-3.8 amended — shared infra OK). Same package deployment
# as M²; a missing module breaks imports elsewhere first, so no optional-import.
from os_organism.EC.contracts.local_host import LocalHostGuard
from os_organism.EC.registry.store import (
    OPEN_REFUSALS,
    RUNNING_STATUS,
    ProductiveRegistryRefused,
    RegistryStore,
)
from os_organism.M2 import caller_gate
from os_organism.M2.correlation_contract import (
    CORRELATION_INVALID,
    CORRELATION_MISMATCH,
    CORRELATION_REQUIRED,
    CorrelationFormat,
)
from os_organism.M2.correlation_contract import (
    validate as validate_correlation,
)
from os_organism.M2.dtos.ui import (
    ExecuteChatResultDTO,
    ExecuteErrorDTO,
    ExecuteResponse,
    ExecuteResultStatusDTO,
    ExecuteWorkerResultDTO,
    UnifiedProfileDTO,
    WorkerModelDTO,
)
from os_organism.M2.dtos.ui.execute import transport_error_status
from os_organism.M2.flow.operation_router import catalog_descriptors
from os_organism.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from os_organism.M2.identity.stores._sqlite_conn import access_connection
from os_organism.M2.policy.capability_gate import CapabilityProjection
from os_organism.persistence.state_root import release_label

from .flow.execution_router import (
    check_s5_available,
    decide_route,
    forward_to_s2,
    forward_to_s2_ollama,
    forward_to_s5,
    normalize_s2_response,
)
from .policy.governance_bundle import (
    WORKER_CHANNEL,
    WORKER_CLIENT_ID,
    resolve_context_limit,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ============================================================================
# Configuration
# ============================================================================


MK_POLICIES_DIR = Path(__file__).parent.parent / "MK" / "policies"


# ============================================================================
# MK Policy Loaders (M2 reads, MK owns)
# ============================================================================


def load_worker_policy(policies_dir: Path | None = None) -> dict:
    """Load worker_policy.yaml — safety limits, stagnation thresholds, loop policy."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_policy.yaml"
    if not path.exists():
        logger.warning("worker_policy.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = strict_safe_load(f)
    return raw.get("worker_policy", {})


# The catalog side of the Worker projection: fixed for the process (the
# catalog is code); the grant side is read per task.
_CATALOG_DESCRIPTORS = catalog_descriptors()


def _descriptors(manifest: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return _CATALOG_DESCRIPTORS if manifest is None else catalog_descriptors(manifest)


def worker_channel_tools(manifest: Mapping[str, Any] | None = None) -> list[str]:
    """Every tool the catalog declares for the Worker channel, in catalog
    order: the maximal Worker projection a client's grants can reach.
    ``manifest`` defaults to the production catalog."""
    return [
        cap_id for cap_id, desc in _descriptors(manifest).items()
        if WORKER_CHANNEL in desc.channels
    ]


def _resolve_worker_tools(
    manifest: Mapping[str, Any] | None = None,
    *,
    action_kinds: Mapping[str, Mapping[str, str]] | None = None,
) -> list[str]:
    """The Worker client's tool projection for THIS task (BL-165 AP-4, AC2b):
    its grants read from MK now, through the service's uncached store -- so a
    revoked grant leaves the next task's tools without a restart. Decides no
    call; S1's gate still decides every tool call (`cluster_not_granted`).
    ``manifest`` / ``action_kinds`` default to the production catalog and its
    derived kind map (a test copy passes both)."""
    projection = CapabilityProjection(
        caller_gate.governance_store(), _descriptors(manifest), action_kinds=action_kinds,
    )
    return [
        desc.capability_id
        for desc in projection.resolve_capabilities(WORKER_CLIENT_ID, WORKER_CHANNEL)
    ]


def load_worker_instructions(policies_dir: Path | None = None) -> dict:
    """Load worker_instructions.yaml — approved worker instruction bundle."""
    path = (policies_dir or MK_POLICIES_DIR) / "worker_instructions.yaml"
    if not path.exists():
        logger.warning("worker_instructions.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = strict_safe_load(f)
    return raw.get("worker_instructions", {})


def _resolved_config() -> RuntimeConfig:
    """Hydrate the canonical typed runtime contract or fail startup/use."""
    return load_config()


def _service_url(service: ServiceEndpoint) -> str:
    return service.http_url


def _listen_port(config: RuntimeConfig | None = None) -> int:
    """M²'s own listen port from ``services.m2.port``."""
    return (config or _resolved_config()).services.m2.port


def _load_service_urls(config: RuntimeConfig | None = None) -> tuple[str, str, str]:
    """Resolve WorkerBee, Router, and neutral Agent-control endpoints."""
    cfg = config or _resolved_config()
    agent_url = cfg.runtime_target.agent.endpoint.rstrip("/")
    return (
        _service_url(cfg.services.workerbee),
        _service_url(cfg.services.router),
        agent_url,
    )


# ============================================================================
# Dynamic LLM Endpoint Resolution
# ============================================================================

def _resolve_llm_endpoint(
    store: "RegistryStore | None",
    runtime_target: RuntimeTargetConfig | None = None,
) -> str | None:
    """
    Resolve the LLM endpoint (with /v1 suffix, OpenAI-compat) for a RUNNING Heavy on Spark.

    Multiple RUNNING Heavies are permitted; get_running_heavy_instance returns the
    deterministic first by runtime_profile_id (M² is interim single-Heavy routing).
    Address projection uses the typed runtime-target network context while
    preserving Registry-owned port and path.
    Fire-and-forget: Registry unavailable or no running Heavy → None (S5 uses its default).
    """
    if store is None:
        return None
    try:
        running = store.get_running_heavy_instance("spark")
        if running and running.endpoint:
            ep = running.endpoint.rstrip("/")
            ep = (runtime_target or _resolved_config().runtime_target).project(
                RuntimeCapability.HEAVY_INFERENCE, ep
            ).endpoint
            return f"{ep}/v1"
        return None
    except RuntimeConfigError:
        raise
    except Exception as e:
        logger.warning("LLM endpoint resolution failed (non-fatal): %s", e)
        return None


# ============================================================================
# Per-request Registry access (WAL cross-process fix)
# ============================================================================


# `/health`'s `registry_error` for a failure that is not a `RegistryStore`
# refusal (e.g. a locked or damaged DB): the refusals carry their own code.
REGISTRY_UNAVAILABLE = "REGISTRY_UNAVAILABLE"


def _get_fresh_store() -> "RegistryStore | None":
    """Create a fresh RegistryStore for cross-process reads.

    In WAL mode a long-lived SQLite connection pins a stale read snapshot; S2
    writes runtime_status changes M2 must see, so per-request instantiation
    guarantees a fresh WAL snapshot. Returns None if the DB cannot be opened;
    the warning names why -- a `RegistryOpenRefused` message leads with its
    code (``REGISTRY_MISSING`` / ``NOT_PRODUCTION_ROOT``).
    """
    try:
        return RegistryStore()
    except _PRODUCTIVE_REFUSALS:
        raise
    except Exception as e:
        logger.warning("Failed to open Registry DB (non-fatal): %s", e)
        return None


# ============================================================================
# Runtime-instance selection (BL-077 AP-2)
# One model_id can map to several runtime_instances rows. This block owns the
# choice of which row /execute routes on — and therefore which row the
# governance bundle is built from, for chat and worker alike.
# ============================================================================

# Canonical runtime status: imported, no longer re-declared here. A lowercase
# literal at a comparison site silently compares false against every stored row
# instead of raising, which is exactly how the running-first criterion died
# unnoticed — so the value is named once, by the module that owns the set.

# Second selection criterion. Lower wins; unknown runtimes sort last.
_RUNTIME_PRIORITY = {"vllm": 0, "trt": 1, "tensorrt": 1, "sglang": 2}


def is_running(instance) -> bool:
    """Canonical liveness check for a runtime instance.

    The one place M2 decides what "running" means. Callers that need to know
    whether the selected row is actually serving — the BL-077 context guard
    above all — ask here rather than re-deriving the comparison.
    """
    return getattr(instance, "runtime_status", None) == RUNNING_STATUS


def _selection_key(instance) -> tuple[int, int, str]:
    """RUNNING first, then runtime priority, then runtime_profile_id."""
    return (
        0 if is_running(instance) else 1,
        _RUNTIME_PRIORITY.get(instance.runtime, 99),
        instance.runtime_profile_id,
    )


_Instance = TypeVar("_Instance")


def select_instance(instances: Sequence[_Instance]) -> _Instance | None:
    """Pick the routing instance for a model. Returns None only for an empty sequence.

    `Sequence`, not `Iterable`: the caller guards emptiness with `if not
    instances` and reports `len(instances)`, neither of which is meaningful for
    a one-shot iterator -- a generator would pass that guard and then select
    from nothing.

    Deterministic by construction: the third criterion is a unique primary key,
    so the same input always yields the same choice regardless of input order.

    Selection never refuses. When nothing is RUNNING — an ordinary state during
    startup and model switching, since OFF and LOADING are the only alternatives
    — the best-available row is returned and the caller distinguishes it with
    is_running(). Refusing here would reject on a shared path used by chat as
    well as the worker, and it would misjudge always-on runtimes: the registry
    itself does not treat their runtime_status as a liveness signal
    (store.get_running_heavy_instance excludes ALWAYS_ON_RUNTIMES from its
    RUNNING query, and the endpoint invariant exempts them). Whether a
    non-running row's ceiling may be used is a question for the consumer that
    reads the ceiling, not for the row's selection.
    """
    return min(instances, key=_selection_key, default=None)


# ============================================================================
# Execution result capture — reload-survivable rehydrate.
# Every store touch is fail-open: capture must NEVER block, delay, or
# alter the /execute response. Physical DB = access.db (shared with S1 via WAL).
# ============================================================================

# access.db is the access DbSpec on the state root, read through
# caller_gate.access_db_path() at call time (never at import). Persistence
# bootstrap owns its WAL mode + migration 005 (the execution_results table).

# Render subset persisted for rehydrate: identity + answer/content + model
# + error + the completion-contract fields the UI renders beside them
# (budget_cut_summary, partial_content, partial_tail_kind on the worker path;
# context_trimmed, messages_dropped on the chat path) -- and nothing else.
# Diagnostics, think_blocks, and tokens are NEVER stored.
#
# The tuple is only half of the contract: this filter reads TOP-LEVEL keys of
# the DTO's model_dump(), so naming a field that nests inside `diagnostics` is
# a silent no-op. A key added here must also be top-level on the DTO its path
# builds -- worker: ExecuteWorkerResultDTO, chat (both heavy and Ollama):
# ExecuteChatResultDTO. Keys absent from a given DTO are simply skipped, which
# is why the two lanes can share one tuple without contaminating each other.
_CAPTURE_KEYS = (
    "kind", "correlation_id", "termination",
    "final_answer", "content", "model_id", "model", "error",
    "budget_cut_summary", "partial_content", "partial_tail_kind",
    "context_trimmed", "messages_dropped",
)


# Productive-authority refusals across every store M2 reads; never swallowed,
# never cached, always the 503 contract (`caller_gate.refusal_payload`).
_PRODUCTIVE_REFUSALS = (*caller_gate.PRODUCTIVE_REFUSALS, ProductiveRegistryRefused)

# Cache: has a probe proved the execution_results table (migration 005)? Only
# a positive answer is kept: a refusal or a not-yet-provisioned dev DB is
# re-probed on the next request, so it can never pin "not ready" for the life
# of the process.
_RESULT_CAPTURE_READY: "bool | None" = None


def _get_result_store() -> "SQLiteResultStore | None":
    """Fresh result store over access.db, or None when capture is not provisioned.

    None only on a dev root: the DB file is absent, or it cannot be read as a
    current access store (capture then cleanly no-ops). On a productive state
    root an absent store is ``STORE_MISSING`` and every refusal -- admission,
    schema -- propagates. The capture tests patch this function to a tmp store,
    bypassing the check.
    """
    global _RESULT_CAPTURE_READY
    access_db = caller_gate.access_db_path()
    productive = caller_gate.admit_access_db()
    if not access_db.exists() and not productive:
        return None
    if _RESULT_CAPTURE_READY is None:
        try:
            # The guarded open: admission, no-create, schema check first.
            with access_connection(access_db, timeout=5.0) as conn:
                ready = conn.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type='table' AND name='execution_results'"
                ).fetchone() is not None
        except _PRODUCTIVE_REFUSALS:
            raise
        except sqlite3.Error:
            if productive:
                raise
            return None
        if not ready:
            return None
        _RESULT_CAPTURE_READY = True
    return SQLiteResultStore(access_db)


def _capture_payload(dto) -> str:
    """Render-subset JSON for a worker/chat/error DTO — diagnostics/tokens dropped."""
    data = dto.model_dump() if hasattr(dto, "model_dump") else dict(dto)
    subset = {k: data[k] for k in _CAPTURE_KEYS if k in data}
    return json.dumps(subset, ensure_ascii=False)


def _safe_arm_pending(store, client_slot: str, correlation_id: str) -> None:
    """Receipt hook: arm the pending row + opportunistic TTL sweep. Fail-open."""
    if store is None:
        return
    try:
        store.upsert_pending(client_slot, correlation_id)
        store.expire_overdue()
    except _PRODUCTIVE_REFUSALS:
        # Capture is best-effort only for ordinary failures; a store this
        # process may not use is the request's answer, not a skipped row.
        raise
    except Exception:
        logger.error(
            "execution-result arm-pending failed (non-fatal) slot=%s corr=%s",
            client_slot, correlation_id, exc_info=True,
        )


def _safe_capture(store, client_slot: str, correlation_id: str, dto, kind) -> None:
    """Completion hook: capture the render subset. Fail-open — never propagates."""
    if store is None:
        return
    try:
        store.complete(client_slot, correlation_id, _capture_payload(dto), kind=kind)
    except _PRODUCTIVE_REFUSALS:
        # Same split as arm-pending: a productive refusal is never logged away.
        raise
    except Exception:
        logger.error(
            "execution-result capture failed (non-fatal) slot=%s corr=%s kind=%s",
            client_slot, correlation_id, kind, exc_info=True,
        )


def _correlation_reject(code: str, reason: str, correlation_id: str) -> JSONResponse:
    """Typed 400 for a correlation-contract breach; echoes the id when present."""
    err = ExecuteErrorDTO(error=code, reason=reason, correlation_id=correlation_id)
    headers = {"X-Correlation-Id": correlation_id} if correlation_id else None
    return JSONResponse(status_code=400, content=err.model_dump(), headers=headers)


def _run_caller_gate(client_slot: str, request, correlation_id: str):
    """Fail-closed caller gate on the UI rails. Returns a typed 403 JSONResponse
    on any non-RESOLVED outcome, else None. Fires FIRST (before correlation
    validation and before any result-store access) so gate rejects stay loud
    and ordered (D10)."""
    try:
        caller_gate.resolve(client_slot, request)
        return None
    except caller_gate.GateError as ge:
        err = ExecuteErrorDTO(error=ge.code, reason=ge.reason, correlation_id=correlation_id or "")
        return JSONResponse(status_code=ge.status_code, content=err.model_dump())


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
    client_slot: str = ""           # UI ChatPanel slot; client-asserted result-store key
    max_tokens: int | None = None   # UI override for worker max_tokens, None = governance default
    messages: list[dict] | None = None  # Conversation history for S2 chat (NOT forwarded to S5)


# ============================================================================
# FastAPI App
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("M2 Service starting...")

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

    runtime_config = _resolved_config()
    app.state.runtime_config = runtime_config
    s5_url, s2_url, agent_url = _load_service_urls(runtime_config)
    app.state.s5_base_url = s5_url
    app.state.s2_base_url = s2_url
    # Agent URL for live Ollama sync on /api/profiles
    app.state.agent_url = agent_url
    logger.info("S5 URL: %s", s5_url)
    logger.info("S2 URL: %s", s2_url)
    logger.info("Agent URL: %s", agent_url or "(not configured)")

    # The campaign spawns M² only after `persistence preflight` passed, but
    # M² can be started on its own and the Registry can change afterwards, so
    # this open is the check that counts. RegistryStore() refuses before any
    # SQLite open -- REGISTRY_MISSING for an absent DB (never created empty),
    # NOT_PRODUCTION_ROOT for a marked productive state root opened by
    # non-production code -- and the code leads the message, so the FATAL line
    # below names it.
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

    logger.info("M2 Service ready on port %d", _listen_port(runtime_config))
    yield
    logger.info("M2 Service shutting down...")


app = FastAPI(
    title="Os M2 Service",
    version=release_label(),
    lifespan=lifespan,
)
# The outermost layer: a foreign Host is refused (421) before any route runs
# (BL-194 B0-2). M2 adds no other middleware; one added later must come
# before this line, or the guard is no longer outermost.
app.add_middleware(LocalHostGuard)


async def _productive_refusal(_request: Request, error: Exception) -> JSONResponse:
    """The one HTTP answer to a productive-authority refusal on any M2 route:
    503 (the service cannot serve from that store), never a policy 403."""
    logger.error("productive-authority refusal: %s", error)
    return JSONResponse(status_code=503, content=caller_gate.refusal_payload(error))


for _refusal in _PRODUCTIVE_REFUSALS:
    app.add_exception_handler(_refusal, _productive_refusal)


# ============================================================================
# Endpoints
# ============================================================================


@app.get("/health")
async def health():
    """Health check: the Registry M² routes from, and its worker-eligible count.

    A reachable Registry answers 200 ``healthy`` with its count; zero eligible
    workers is a valid state, not a fault. A Registry that cannot be read is
    not healthy: 503 ``unhealthy``, count ``null``, and ``registry_error``
    carrying the refusal's own code -- `RegistryStore`'s (``REGISTRY_MISSING`` /
    ``NOT_PRODUCTION_ROOT``) or a store-generation refusal's
    (``GENERATION_FROZEN`` / ``GENERATION_INCOMPLETE`` / ``FOREIGN_GENERATION``,
    raised unchanged by the open guard) -- or ``REGISTRY_UNAVAILABLE`` for any
    other failure.
    The boot campaign's startup evidence and the smoke test read 200 as
    ready, so the 503 is what keeps them truthful; paths stay in the log, not
    in this unauthenticated body.
    """
    try:
        with RegistryStore() as s:
            worker_count = sum(
                1 for i in s.list_instances()
                if i.worker_capable and i.runtime != "ollama"
            )
    except Exception as e:
        code = (
            e.code if isinstance(e, OPEN_REFUSALS)
            else REGISTRY_UNAVAILABLE
        )
        logger.warning("/health: Registry unreachable (%s): %s", code, e)
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "worker_eligible_count": None,
                "registry_error": code,
            },
        )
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
async def execute(
    req: ExecuteRequest, request: Request = None, response: Response = None
):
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
    correlation_id = req.correlation_id  # single generation point is the UI — no mint here
    client_slot = req.client_slot  # client-asserted result-store key

    # Caller gate FIRST (D10): fail-closed 403 before correlation validation and
    # before any store access.
    gate_reject = _run_caller_gate(client_slot, request, correlation_id)
    if gate_reject is not None:
        return gate_reject

    # Hard-reject correlation contract (D6): validate BEFORE arming the pending
    # row, so a rejected request leaves no store row behind. No mint, no repair.
    if not correlation_id:
        return _correlation_reject(
            CORRELATION_REQUIRED, "correlation_id is required", correlation_id
        )
    if validate_correlation(correlation_id) is not CorrelationFormat.CANONICAL:
        return _correlation_reject(
            CORRELATION_INVALID,
            "correlation_id must be a canonical lowercase UUIDv4",
            correlation_id,
        )
    # Defense (post-AP-2 the UI sends no such header): a stray inbound
    # X-Correlation-Id must equal the body — no winner, no normalization.
    if request is not None:
        stray = request.headers.get("x-correlation-id")
        if stray is not None and stray != correlation_id:
            return _correlation_reject(
                CORRELATION_MISMATCH,
                "X-Correlation-Id header does not match body correlation_id",
                correlation_id,
            )
    # Response mirror: echo the id. The injected Response is absent on direct
    # (unit) calls, present under the ASGI server / TestClient.
    if response is not None:
        response.headers["X-Correlation-Id"] = correlation_id

    # Receipt hook: arm the pending row + opportunistic TTL sweep (fail-open).
    result_store = _get_result_store()
    _safe_arm_pending(result_store, client_slot, correlation_id)

    # All capture hooks are fail-open (never block/alter the response). The outer
    # try mirrors an unhandled exception into a captured error result, then
    # re-raises so the response contract stays byte-identical.
    try:
        # --- Ollama: pass-through, no DB, no governance ---
        if req.runtime == "ollama":
            if not req.model_id:
                err = ExecuteErrorDTO(
                    error="missing_model_id",
                    reason="Ollama execution requires model_id",
                    correlation_id=correlation_id,
                )
                _safe_capture(result_store, client_slot, correlation_id, err, "chat")
                return JSONResponse(status_code=400, content=err.model_dump())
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
                _safe_capture(result_store, client_slot, correlation_id, err, "chat")
                return JSONResponse(
                    status_code=transport_error_status(normalized.get("error_category")),
                    content=err.model_dump(),
                )
            dto = ExecuteChatResultDTO.from_normalized(normalized)
            _safe_capture(result_store, client_slot, correlation_id, dto, "chat")
            return dto

        # --- Heavy (vllm/trt/sglang): DB lookup + governance ---
        # Registry access: fresh connection per request (WAL snapshot)
        store = _get_fresh_store()
        if store is None:
            err = ExecuteErrorDTO(
                error="registry_unavailable",
                reason="Registry DB not available",
                correlation_id=correlation_id,
            )
            _safe_capture(result_store, client_slot, correlation_id, err, None)
            return JSONResponse(status_code=503, content=err.model_dump())

        with store:
            # UI always passes model_id; routing on req.runtime+model_id pair.
            if not req.model_id:
                err = ExecuteErrorDTO(
                    error="missing_model_id",
                    reason=f"runtime '{req.runtime}' execution requires model_id",
                    correlation_id=correlation_id,
                )
                _safe_capture(result_store, client_slot, correlation_id, err, None)
                return JSONResponse(status_code=400, content=err.model_dump())

            instances = store.list_instances_for_model(req.model_id)
            if not instances:
                err = ExecuteErrorDTO(
                    error="model_not_found",
                    reason=f"No instance found for model_id '{req.model_id}'",
                    correlation_id=correlation_id,
                )
                _safe_capture(result_store, client_slot, correlation_id, err, None)
                return JSONResponse(status_code=404, content=err.model_dump())

            # RUNNING first, then runtime priority, then runtime_profile_id.
            instance = select_instance(instances)
            if instance is None:
                # Unreachable: `instances` is non-empty (the 404 above returned
                # otherwise) and select_instance returns None only for an empty
                # sequence. Stated rather than assumed, so the invariant is
                # enforced in production instead of asserted away -- and so the
                # non-None proof is carried by code rather than by a comment.
                # The outer handler captures this as `internal_error` and
                # re-raises it unchanged.
                raise RuntimeError(
                    f"select_instance returned None for {len(instances)} "
                    f"candidate(s) of model_id '{req.model_id}'"
                )
            if not is_running(instance):
                # Ordinary during startup and model switching, but it means the
                # governance bundle below — context_limit included — describes a
                # configuration that is not currently serving this request.
                logger.warning(
                    "POST /execute — no RUNNING instance for model=%s; routing on "
                    "%s (status=%s, %d candidate(s)) corr=%s",
                    req.model_id, instance.runtime_profile_id,
                    instance.runtime_status, len(instances), correlation_id,
                )

            logger.info(
                "POST /execute — model=%s runtime=%s status=%s corr=%s",
                instance.model_id, instance.runtime, instance.runtime_status,
                correlation_id,
            )

            s5_online = await check_s5_available(app.state.s5_base_url)
            decision = decide_route(
                s0_instance=instance,
                worker_policy=app.state.worker_policy,
                s5_online=s5_online,
                worker_tools=_resolve_worker_tools,
            )

            # Prepare S5 data (store still needed to resolve LLM endpoint)
            llm_endpoint = None
            if decision.target == "s5":
                # UI max_tokens override, capped at context_limit. No fallback
                # ceiling (BL-077 AP-4a): a row that states no context_limit
                # gives nothing to cap against, and inventing one here was the
                # last fabricated ceiling in the chain. With no bound available
                # the override is not applied at all — the profile's own
                # max_tokens stands, and S5 rejects the bundle at its
                # fail-closed boundary anyway (AP-3).
                if req.max_tokens and decision.bundle:
                    gov_context = decision.bundle["profile"].get("context_limit")
                    if gov_context:
                        decision.bundle["profile"]["max_tokens"] = min(
                            req.max_tokens, gov_context
                        )
                    else:
                        logger.warning(
                            "max_tokens override dropped: profile states no "
                            "context_limit to cap against (corr=%s)",
                            correlation_id,
                        )
                llm_endpoint = _resolve_llm_endpoint(store)
                if llm_endpoint:
                    logger.info("Dynamic LLM endpoint: %s (corr=%s)", llm_endpoint, correlation_id)

        # --- Step 5: Forward (store closed, only HTTP calls from here) ---
        if decision.target == "s5":
            # forward_to_s5 blocks (sync httpx2 up to S5_RUN_TIMEOUT); off-thread it so
            # a worker run never freezes the M2 event loop for other requests.
            result = await asyncio.to_thread(
                forward_to_s5,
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
                _safe_capture(result_store, client_slot, correlation_id, err, "worker")
                return JSONResponse(
                    status_code=transport_error_status(result.get("error_category")),
                    content=err.model_dump(),
                )
            dto = ExecuteWorkerResultDTO.from_payload(result, correlation_id)
            _safe_capture(result_store, client_slot, correlation_id, dto, "worker")
            return dto

        elif decision.target == "s2":
            # Heavy chat (vllm/trt/sglang). Ollama is handled in the early
            # pass-through branch above and never reaches this point.
            options = {}
            sizes = [len(str(turn.get("content", ""))) for turn in req.messages or []]
            if max(len(req.message), max(sizes, default=0)) > 32768 or sum(sizes) > 100000:
                if (not is_running(instance) or instance.runtime != "vllm"
                        or (instance.context_ui_max or 0) < 262144
                        or (request and len(await request.body()) > 4 << 20)
                        or (req.messages and req.messages[-1].get("content") != req.message)):
                    err = ExecuteErrorDTO(error="s2_error", reason="Long Heavy request refused",
                                          correlation_id=correlation_id)
                    _safe_capture(result_store, client_slot, correlation_id, err, "chat")
                    return JSONResponse(status_code=413, content=err.model_dump())
                options["long_profile"] = instance.runtime_profile_id
            result = await forward_to_s2(
                **options,
                s2_base_url=app.state.s2_base_url,
                message=req.message,
                correlation_id=correlation_id,
                max_tokens=req.max_tokens,
                messages=req.messages,
            )
            normalized = normalize_s2_response(result, instance.runtime, correlation_id)
            if "error_category" in normalized:
                err = ExecuteErrorDTO.from_transport(normalized, correlation_id)
                _safe_capture(result_store, client_slot, correlation_id, err, "chat")
                return JSONResponse(
                    status_code=transport_error_status(normalized.get("error_category")),
                    content=err.model_dump(),
                )
            dto = ExecuteChatResultDTO.from_normalized(normalized)
            _safe_capture(result_store, client_slot, correlation_id, dto, "chat")
            return dto

        else:
            logger.warning(
                "Execution routing failed: %s (corr=%s)", decision.reason, correlation_id,
            )
            err = ExecuteErrorDTO(
                error="execution_routing_failed",
                reason=decision.reason,
                correlation_id=correlation_id,
            )
            _safe_capture(result_store, client_slot, correlation_id, err, None)
            return JSONResponse(
                status_code=503 if "unavailable" in decision.reason else 400,
                content=err.model_dump(),
            )

    except _PRODUCTIVE_REFUSALS:
        # Not captured: the result store is the thing that refused.
        raise
    except Exception as exc:
        # Unhandled path: capture an error result so a reload still resolves,
        # then re-raise unchanged (response contract preserved).
        err = ExecuteErrorDTO(
            error="internal_error", reason=str(exc), correlation_id=correlation_id,
        )
        _safe_capture(result_store, client_slot, correlation_id, err, None)
        raise


@app.get(
    "/ui/execute/result/{correlation_id}",
    response_model=ExecuteResultStatusDTO,
    responses={400: {"model": ExecuteErrorDTO}},
)
async def execute_result_status(
    correlation_id: str, client_slot: str = "", request: Request = None,
    response: Response = None,
):
    """Rehydrate a captured /execute result by (client_slot, correlation_id).

    WHY client-asserted: client_slot is taken verbatim from the query param, not
    server-resolved. The M2 UI rail is Workbench-only via Caddy and externals are
    fenced at S1/MCP (never reach M2 REST), so server-side slot resolution =
    identity territory, deferred.

    Mapping (anti-IDOR): a foreign-slot assertion and an absent row are BOTH
    'unknown' — byte-identical, indistinguishable by design. is_expired wins over
    the stored status; a completed row carries its render subset in `result`.
    """
    # Caller gate FIRST (D10): fail-closed 403 before correlation validation and
    # before any store access.
    gate_reject = _run_caller_gate(client_slot, request, correlation_id)
    if gate_reject is not None:
        return gate_reject

    fmt = validate_correlation(correlation_id)
    if fmt is CorrelationFormat.INVALID:
        return _correlation_reject(
            CORRELATION_INVALID,
            "correlation_id must be a canonical lowercase UUIDv4",
            correlation_id,
        )
    if response is not None:
        response.headers["X-Correlation-Id"] = correlation_id

    store = _get_result_store()
    row = None
    if store is not None:
        try:
            row = store.get(client_slot, correlation_id)
        except _PRODUCTIVE_REFUSALS:
            # "unknown" would tell the UI the result never existed.
            raise
        except Exception:
            logger.error(
                "execution-result lookup failed (non-fatal) slot=%s corr=%s",
                client_slot, correlation_id, exc_info=True,
            )
            row = None

    if row is None:
        return ExecuteResultStatusDTO(status="unknown", result=None)
    # created_at is echoed whenever a row exists (needed while pending so
    # the UI can render true elapsed; harmless on completed/expired).
    if row.is_expired:
        return ExecuteResultStatusDTO(status="expired", result=None, created_at=row.created_at)
    if row.status == "completed":
        result = None
        if row.payload_json:
            try:
                result = json.loads(row.payload_json)
            except Exception:
                result = None
        return ExecuteResultStatusDTO(
            status="completed", result=result, created_at=row.created_at,
        )
    return ExecuteResultStatusDTO(status="pending", result=None, created_at=row.created_at)


@app.get("/api/worker/models", response_model=list[WorkerModelDTO])
async def worker_models_endpoint() -> list[WorkerModelDTO]:
    """
    Worker Discovery API (Phase 3.1).

    Worker-eligible RuntimeInstances with their governance fields.
    worker_ready = worker_capable AND S5 reachable.
    Ollama is excluded (never a worker target).
    Returns WorkerModelDTO instances.
    """
    s5_url = app.state.s5_base_url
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
    except _PRODUCTIVE_REFUSALS:
        # An empty list would read as "no workers", not "registry refused".
        raise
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
    Build UnifiedProfileDTOs from RuntimeInstance rows.

    Reads worker-governance fields directly from RuntimeInstance columns. Ollama
    rows are filtered out here (appended live by the caller via Agent). The DTO
    field set is the contract surface for /api/profiles consumers.
    """
    result: list[UnifiedProfileDTO] = []

    for inst in store.list_instances():
        # Ollama is served live from Agent, not from DB.
        if inst.runtime == "ollama":
            continue

        semantic_caps = ["chat", "worker"] if inst.worker_capable else ["chat"]

        result.append(UnifiedProfileDTO(
            model_id=inst.model_id,
            display_name=inst.model_display_name or inst.model_id,
            runtime=inst.runtime,
            device=inst.device,
            runtime_profile_id=inst.runtime_profile_id,
            runtime_status=inst.runtime_status,
            # DTO field name is wire vocabulary and stays; the value comes from
            # context_ui_max since BL-050 AP-2 R4. The legacy max_seq_len column
            # is retained for backup round-trip only and has no writer tied to
            # launch evidence.
            max_seq_len=inst.context_ui_max,
            capabilities=semantic_caps,
            governance_status=inst.worker_status,
            # One ceiling rule, one owner: resolve_context_limit is the canonical
            # read of the two Registry columns (min() when both are present).
            # A second local spelling here would report a ceiling above the true
            # one whenever worker_context_limit exceeds context_ui_max.
            context_limit=resolve_context_limit(inst),
            max_tokens=inst.default_max_tokens,
            worker_ready=bool(inst.worker_capable) and s5_online,
        ))

    return sorted(result, key=lambda p: p.model_id)


def _build_ollama_profiles(model_names: list[str]) -> list[UnifiedProfileDTO]:
    """
    Build UnifiedProfileDTOs from a live Ollama model list.

    Ollama discovery is live via Agent (`/runtime/ollama/models`): no DB
    persistence, no worker eligibility (Ollama is never a worker target).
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
    s5_url = app.state.s5_base_url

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
            async with httpx2.AsyncClient(timeout=3.0) as client:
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
    _cfg = _resolved_config()
    uvicorn.run(
        "os_organism.M2.service:app",
        host=_cfg.services.m2.host,
        port=_listen_port(_cfg),
        log_level="info",
    )
