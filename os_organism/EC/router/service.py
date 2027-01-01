"""
FastAPI application for the Router service: loads configuration Registry-first
(fail-fast, no YAML fallback), registers routes and configures CORS.

Run standalone: python -m os_organism.EC.router.service
Dependencies: FastAPI, uvicorn, pydantic, pyyaml, httpx2
Configuration: Router-owned YAML plus typed MainHost topology projection
"""

import logging
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Logging configured at import time, before the package imports below, so a
# record or root handler from their import chain cannot pre-empt it.
# ruff: noqa: E402
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
    datefmt="%H:%M:%S"
)
# The HTTP clients log every request at INFO, which buries the Router's own
# lines; their warnings and errors stay visible. The Router's client is
# httpx2, which logs under its own name, not "httpx".
for _client_logger in ("httpx", "httpx2"):
    logging.getLogger(_client_logger).setLevel(logging.WARNING)

from os_organism.EC.contracts.local_host import LocalHostGuard

from .api import (
    clients_router,
    heavy_router,
    ollama_router,
    profiles_router,
    router,
    set_clients_mk_store,
    set_clients_registry_store,
    set_ollama_config,
    set_ollama_desired_state_store,
    set_profiles_registry_store,
    set_profiles_runtime_manager,
    set_runtime_manager,
)
from .api.ollama import read_service_status
from .api.routes import release_label
from .config import RuntimesConfig, load_config
from .config.runtimes_loader import load_from_registry
from .config.runtimes_schema import ControlState
from .core.health import HealthProber
from .core.runtime_manager import RuntimeManager

logger = logging.getLogger(__name__)


_config = None                              # Legacy router.yaml config
_runtimes_config: Optional[RuntimesConfig] = None  # Registry-backed runtimes config
_health_prober = None
_runtime_manager: Optional[RuntimeManager] = None
_registry_store = None                      # RegistryStore (lifecycle managed)
_ollama_desired_state_store = None          # S2-owned desired-state accessor


def get_config():
    global _config
    if _config is None:
        config_path = Path(__file__).parent / "config" / "router.yaml"
        _config = load_config(str(config_path))
    return _config


def get_runtimes_config() -> RuntimesConfig:
    """Get runtimes configuration (singleton pattern).

    Must be set by lifespan() from Registry DB.
    If not set, it means lifespan didn't run (programming error).
    """
    global _runtimes_config
    if _runtimes_config is None:
        raise RuntimeError(
            "Runtimes config not initialized. "
            "lifespan() must set _runtimes_config from Registry DB."
        )
    return _runtimes_config


def get_health_prober() -> HealthProber:
    global _health_prober
    if _health_prober is None:
        config = get_config()
        _health_prober = HealthProber(
            cache_ttl_s=config.health.cache_ttl_s,
            http_timeout_s=config.health.http_timeout_s,
            retry_backoff_s=config.health.retry_backoff_s
        )
    return _health_prober


def get_runtime_manager() -> Optional[RuntimeManager]:
    """Get RuntimeManager instance (may be None before startup)."""
    return _runtime_manager


def get_ollama_desired_state_store():
    """Get the Ollama desired-state accessor (may be None before startup).

    Set by lifespan(). /api/health reads it to gate lifecycle-managed probes.
    """
    return _ollama_desired_state_store


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler.

    Startup: Registry DB mandatory (fail-fast), init RuntimeManager
    (Agent2 HTTP + RegistryStore), inject deps into API modules.
    Shutdown: release Router-local runtime work without stopping Heavy;
    close Registry store.
    """
    global _runtime_manager, _runtimes_config, _registry_store
    global _ollama_desired_state_store

    logger.info("Router service starting...")

    registry_store = None
    runtimes_config = None

    # The bootstrap campaign spawns the Router only after its persistence
    # preflight passed (`persistence preflight`, not `status`), but the Router
    # can be started on its own and the Registry can change afterwards, so this
    # open is the check that counts. RegistryStore() refuses
    # before any SQLite open -- REGISTRY_MISSING for an absent DB (never created
    # empty), NOT_PRODUCTION_ROOT for a marked productive state root opened by
    # non-production code -- and the code leads the message the FATAL line and
    # the raised RuntimeError carry.
    from os_organism.EC.registry.store import RegistryStore

    try:
        registry_store = RegistryStore()
        runtimes_config = load_from_registry(registry_store)
        logger.info(
            "Loaded runtimes from Registry DB: %d Heavy profiles, %d Ollama models",
            len(runtimes_config.runtimes.heavy.profiles),
            len(runtimes_config.runtimes.ollama.models),
        )
    except Exception as e:
        logger.error("FATAL: Registry load failed: %s", e)
        if registry_store is not None:
            try:
                registry_store.close()
            except Exception:
                pass
        raise RuntimeError(f"Registry load failed: {e}") from e

    _runtimes_config = runtimes_config
    _registry_store = registry_store

    # Lifecycle single-writer surface for S2.
    # Status transitions go through RuntimeLifecycleStore.
    # No fallback path on RegistryStore.update_status() in RuntimeManager.
    from os_organism.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
    lifecycle_store = RuntimeLifecycleStore(registry_store)

    # RuntimeManager over Agent2 HTTP (SSH eliminated)
    session = getattr(app.state, "development", None)
    agent_url = runtimes_config.runtime_target.agent.endpoint
    if session is not None:
        window, slot, instance, recover = session
        window.check()
        if agent_url != window.endpoint:
            raise RuntimeError("Development binding mismatch")
        agent_url = window.url
    _runtime_manager = RuntimeManager(
        runtimes_config, agent_url,
        registry_store=registry_store,
        lifecycle_store=lifecycle_store,
        read_ollama=read_service_status,
    )

    # Store agent_url on app.state for Ollama lifecycle endpoints
    app.state.agent_url = agent_url
    app.state.runtime_manager = _runtime_manager

    from .api.profiles import trial_projection
    from .core._trial import TrialControl

    _runtime_manager.trial = TrialControl(_runtime_manager, trial_projection,
                                          **({"window": window} if session is not None else {}))

    set_runtime_manager(_runtime_manager)
    # The Profiles API needs the manager too: POST /api/profiles/deploy holds
    # the SAME single operation slot Heavy start and stop use, so the two
    # cannot run at once.
    set_profiles_runtime_manager(_runtime_manager)
    set_ollama_config(runtimes_config)

    # S2 is the sole writer of Ollama desired-state. Shares the
    # RegistryStore connection (single connection per process).
    from os_organism.EC.registry.ollama_desired_state_store import (
        OllamaDesiredStateStore,
    )
    _ollama_desired_state_store = OllamaDesiredStateStore(registry_store)
    set_ollama_desired_state_store(_ollama_desired_state_store)

    set_profiles_registry_store(registry_store)

    # Clients endpoint reads RegistryStore (active profiles) + MKStore
    # (display_name only). MKStore opens the governance DbSpec path on the
    # state root, the same derivation S1 resolves.
    from os_organism.MK.governance.store import MKStore
    from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY
    mk_store = MKStore(DEFAULT_DB_REGISTRY["governance"].db_path)
    set_clients_registry_store(registry_store)
    set_clients_mk_store(mk_store)

    channel = window.runtime(slot, instance=instance, recover=recover) if session is not None else nullcontext()
    try:
        async with channel:
            if session is not None:
                await _runtime_manager.reconnect([])
            else:
                # Bootstrap runtime state reconciliation. Converges every Heavy row whose
                # runtime is VERIFIED absent to OFF. Best-effort — an unreachable agent
                # yields all-indeterminate and leaves every row untouched, never blocking
                # startup beyond one observation timeout. The observer is bound here (the
                # only place that knows the agent address); the reconciler stays
                # device-neutral. A single verified-live runtime is then re-acquired by
                # manager.reconcile_control below; readiness is NOT established here.
                from functools import partial

                from .bootstrap import reconcile_runtime_state_at_startup
                from .core._observation import observe_runtime
                try:
                    reconcile_results = await reconcile_runtime_state_at_startup(
                        registry_store, lifecycle_store, partial(observe_runtime, agent_url),
                    )
                    # Settle scope-global control from those results: attach exactly one
                    # verified-live runtime, or record why the scope stayed unresolved.
                    control_state = await _runtime_manager.reconnect(reconcile_results)
                    # Readiness is a separate axis and never gates the attach above. It is
                    # asked only of a runtime we already know we control, and it is bounded
                    # so a slow or dead endpoint costs startup seconds, not minutes.
                    if (
                        control_state is ControlState.CONTROLLED
                        and _runtime_manager.get_attached_profile_id() is not None
                    ):
                        await _runtime_manager.evaluate_readiness()
                except Exception as e:
                    # Best-effort: reconciliation must never block bootstrap. The manager
                    # then stays RECONCILING — it never claims CONTROLLED on a pass that
                    # did not finish.
                    logger.warning(
                        "Bootstrap runtime state reconciliation raised unexpectedly: %s", e,
                    )

            logger.info("Router service ready (agent_url=%s)", agent_url)
            try:
                yield
            finally:
                logger.info("Router service shutting down...")
                if _runtime_manager is not None:
                    try:
                        await _runtime_manager.release_host_work()
                        logger.info("Router-local runtime work released")
                    except Exception as e:
                        if session is not None:
                            raise
                        logger.warning("Error releasing Router-local runtime work: %s", e)
    finally:
        if _registry_store is not None:
            try:
                _registry_store.close()
                logger.info("Registry store closed")
            except Exception as e:
                logger.warning("Error closing Registry store: %s", e)
        logger.info("Router service stopped")


def create_app() -> FastAPI:
    config = get_config()

    app = FastAPI(
        title="Os Router Service",
        description="Platform-independent LLM routing service with Heavy Slot support",
        version=release_label(),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.runtime.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Added after CORS, so it is the outermost layer: a foreign Host is
    # refused (421) before CORS or any route runs (BL-194 B0-2).
    app.add_middleware(LocalHostGuard)

    app.include_router(router)          # Legacy /api/* routes
    app.include_router(heavy_router)    # /api/heavy/* routes
    app.include_router(ollama_router)   # /api/ollama/* routes
    app.include_router(profiles_router) # /api/profiles
    app.include_router(clients_router)  # /api/clients/{slot_id}/status

    @app.get("/")
    async def root():
        runtimes = get_runtimes_config()
        manager = get_runtime_manager()
        heavy_status = manager.get_status() if manager else {"state": "UNINITIALIZED"}

        return {
            "status": "ok",
            "service": "os-router",
            "version": app.version,
            "config": {
                "backends": len(config.backends),
                "engines": len(config.engines),
            },
            "runtimes": {
                "ollama_models": len(runtimes.runtimes.ollama.models),
                "heavy_profiles": len(runtimes.runtimes.heavy.profiles),
                "heavy_state": heavy_status["state"],
            },
            "source": "registry" if _registry_store is not None else "yaml",
        }

    return app


app = create_app()


def run_window(attempt, slot, *, instance=None, recover=False):
    """PL entry for the parked lane Router. Never derive an attempt from ambient configuration."""
    import uvicorn

    from os_organism.EC.device_agents.deploy._window_trial import Window, check_host

    window = Window(attempt)
    check_host()
    if slot["state"] != "ASSIGNED":
        raise ValueError("An assigned Trial is required")
    config = get_config()
    if config.runtime.host != "127.0.0.1" or config.runtime.port != 28000:
        raise ValueError("Lane 2 Router required")
    app.state.development = window, slot, instance, recover
    try:
        uvicorn.run(app, host=config.runtime.host, port=config.runtime.port, log_level=config.runtime.log_level)
    finally:
        del app.state.development


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
        datefmt="%H:%M:%S"
    )

    config = get_config()
    uvicorn.run(
        "os_organism.EC.router.service:app",
        host=config.runtime.host,
        port=config.runtime.port,
        reload=True,
        log_level=config.runtime.log_level,
    )
