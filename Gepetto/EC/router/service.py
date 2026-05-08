"""
---
Header_Standard: "V1.4"
Title: "Router FastAPI Service"
DocType: "Code"
CodeType: "Service"
System: "Gepetto"
Component: "Gepetto.Services.Router"
FilePath: "Gepetto/services/router/service.py"
Layer: "Presentation"
C4_Level: "Container"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  FastAPI application for Router service. Initializes configuration,
  registers routes, configures CORS. Entry point for uvicorn.
  AP-4/AP-7: Registry-first profile loading (fail-fast, no YAML fallback).
  Status write-back to Registry DB via RuntimeManager.
  WP 3.4.1: SSH eliminated. RuntimeManager uses Agent2 HTTP (AD-3.18).
DocID: "bcdef1234567890a1b2c3d4e5f67890ab"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Config"
  - "Gepetto.Services.Router.API"
  - "Gepetto.Services.Router.Core.RuntimeManager"
  - "Gepetto.EC.Registry.Store"
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
---

Run: python -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000
Dependencies: FastAPI, uvicorn, pydantic, pyyaml, httpx
Environment: Optional ROUTER_* env vars override router.yaml config
"""

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path

# Configure logging for all Gepetto modules (runs on import)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
    datefmt="%H:%M:%S"
)

from .api import (
    router,
    heavy_router,
    ollama_router,
    profiles_router,
    clients_router,
    set_runtime_manager,
    set_ollama_config,
    set_profiles_registry_store,
    set_clients_registry_store,
    set_clients_mk_store,
)
from .config import load_config, RuntimesConfig
from .config.runtimes_loader import load_from_registry
from .core.health import HealthProber
from .core.runtime_manager import RuntimeManager

logger = logging.getLogger(__name__)


# ============================================================================
# Global State (loaded once at startup)
# ============================================================================

_config = None                              # Legacy router.yaml config
_runtimes_config: Optional[RuntimesConfig] = None  # Registry-backed runtimes config (AP-7)
_health_prober = None
_runtime_manager: Optional[RuntimeManager] = None
_registry_store = None                      # AP-4: RegistryStore (lifecycle managed)


def get_config():
    """Get loaded configuration (singleton pattern)."""
    global _config
    if _config is None:
        config_path = Path(__file__).parent / "config" / "router.yaml"
        _config = load_config(str(config_path))
    return _config


def get_runtimes_config() -> RuntimesConfig:
    """Get runtimes configuration (singleton pattern).

    AP-7: Must be set by lifespan() from Registry DB.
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
    """Get health prober instance (singleton pattern)."""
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


# ============================================================================
# Lifespan (Startup/Shutdown)
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan handler.

    Startup:
    - AP-7: Registry DB mandatory (fail-fast if missing)
    - Initialize RuntimeManager with Agent2 URL + RegistryStore (AD-3.18)
    - Inject dependencies into API modules

    Shutdown:
    - Stop any running Heavy profile
    - Close Registry store connection
    - Cleanup resources
    """
    global _runtime_manager, _runtimes_config, _registry_store

    # === STARTUP ===
    logger.info("Router service starting...")

    # AP-4: Registry-first profile loading
    registry_store = None
    runtimes_config = None

    # Registry DB existence is preflight-checked by Start_Gepetto_Workbench.ps1
    # via `python -m Gepetto.persistence status` (BL-046 Slice 0). Router does
    # not duplicate the check — if the DB is missing at runtime, RegistryStore()
    # below will fail with a clear exception.
    from Gepetto.EC.registry.store import RegistryStore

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

    # Store in module globals
    _runtimes_config = runtimes_config
    _registry_store = registry_store

    # BL-051 AP-7 7-δ: lifecycle single-writer surface for S2.
    # Concept §2.5: status transitions go through RuntimeLifecycleStore.
    # No fallback path on RegistryStore.update_status() in RuntimeManager.
    from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
    lifecycle_store = RuntimeLifecycleStore(registry_store)

    # Create RuntimeManager with Agent2 HTTP (AD-3.18, SSH eliminated)
    agent_url = runtimes_config.spark.get_agent_url()
    _runtime_manager = RuntimeManager(
        runtimes_config, agent_url,
        registry_store=registry_store,
        lifecycle_store=lifecycle_store,
    )

    # AP-12a: Store agent_url on app.state for Ollama lifecycle endpoints
    app.state.agent_url = agent_url

    # Inject into API modules
    set_runtime_manager(_runtime_manager)
    set_ollama_config(runtimes_config)
    set_profiles_registry_store(registry_store)

    # BL-051 AP-7 7-γ: clients endpoint reads RegistryStore (active
    # profiles) + MKStore (display_name only). MKStore is constructed
    # repo-relative, identical layout to S1's resolution path.
    from Gepetto.MK.governance.store import MKStore
    mk_db_path = (
        Path(__file__).resolve().parents[2]
        / "MK" / "governance" / "data" / "governance.db"
    )
    mk_store = MKStore(mk_db_path)
    set_clients_registry_store(registry_store)
    set_clients_mk_store(mk_store)

    # BL-051 AP-7 7-ε: bootstrap stale-state cleanup (Concept §2.5).
    # Demotes runtime_instances rows that claim LOADING/RUNNING but have no
    # live container on the Spark-Agent. Best-effort — a dead agent yields
    # all-probe-failed and leaves rows untouched, never blocking startup
    # beyond the per-probe timeout budget.
    from .bootstrap import cleanup_stale_runtime_state
    try:
        cleanup_counters = await cleanup_stale_runtime_state(
            registry_store, lifecycle_store, agent_url,
        )
        logger.info(
            "Bootstrap stale-state cleanup: %s", cleanup_counters,
        )
    except Exception as e:
        # Defensive: cleanup is best-effort by contract, but if it ever
        # raises (it shouldn't), bootstrap must continue.
        logger.warning(
            "Bootstrap stale-state cleanup raised unexpectedly: %s", e,
        )

    logger.info("Router service ready (agent_url=%s)", agent_url)

    yield

    # === SHUTDOWN ===
    logger.info("Router service shutting down...")

    # Stop any running Heavy profile
    if _runtime_manager is not None:
        try:
            await _runtime_manager.stop(cancel=True)
            logger.info("Heavy profile stopped")
        except Exception as e:
            logger.warning(f"Error stopping Heavy profile: {e}")

    # Close Registry store connection
    if _registry_store is not None:
        try:
            _registry_store.close()
            logger.info("Registry store closed")
        except Exception as e:
            logger.warning(f"Error closing Registry store: {e}")

    logger.info("Router service stopped")


# ============================================================================
# Application Initialization
# ============================================================================

def create_app() -> FastAPI:
    """
    Create and configure FastAPI application.

    Returns:
        Configured FastAPI app instance
    """
    # Load legacy configuration
    config = get_config()

    # Create FastAPI app with lifespan
    app = FastAPI(
        title="Gepetto Router Service",
        description="Platform-independent LLM routing service with Heavy Slot support",
        version="2.9.2.1-dev",
        lifespan=lifespan,
    )

    # Configure CORS from config
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.runtime.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include API routes
    app.include_router(router)          # Legacy /api/* routes
    app.include_router(heavy_router)    # /api/heavy/* routes
    app.include_router(ollama_router)   # /api/ollama/* routes
    app.include_router(profiles_router) # /api/profiles (BL-051 AP-7 7-β)
    app.include_router(clients_router)  # /api/clients/{slot_id}/status (BL-051 AP-7 7-γ)

    @app.get("/")
    async def root():
        """Root endpoint for basic health check."""
        runtimes = get_runtimes_config()
        manager = get_runtime_manager()
        heavy_status = manager.get_status() if manager else {"state": "UNINITIALIZED"}

        return {
            "status": "ok",
            "service": "gepetto-router",
            "version": "2.9.2.1-dev",
            "config": {
                "backends": len(config.backends),
                "engines": len(config.engines),
                "default_engine": config.runtime.default_engine,
            },
            "runtimes": {
                "ollama_models": len(runtimes.runtimes.ollama.models),
                "heavy_profiles": len(runtimes.runtimes.heavy.profiles),
                "heavy_state": heavy_status["state"],
            },
            "source": "registry" if _registry_store is not None else "yaml",
        }

    return app


# ============================================================================
# Application Instance
# ============================================================================

app = create_app()


# ============================================================================
# CLI Entry Point (for direct execution)
# ============================================================================

if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s]: %(message)s",
        datefmt="%H:%M:%S"
    )

    config = get_config()
    uvicorn.run(
        "Gepetto.EC.router.service:app",
        host=config.runtime.host,
        port=config.runtime.port,
        reload=True,
        log_level=config.runtime.log_level,
    )
