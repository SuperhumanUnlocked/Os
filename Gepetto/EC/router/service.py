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
  AP-4: Registry-first profile loading with YAML fallback.
  Status write-back to Registry DB via RuntimeManager.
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

from .api import router, heavy_router, ollama_router, set_runtime_manager, set_ollama_config
from .config import load_config, load_runtimes, RuntimesConfig
from .config.runtimes_loader import load_from_registry, set_runtimes_config
from .core.health import HealthProber
from .core.ssh_runner import create_ssh_runner_from_config
from .core.runtime_manager import RuntimeManager

logger = logging.getLogger(__name__)


# ============================================================================
# Global State (loaded once at startup)
# ============================================================================

_config = None                              # Legacy router.yaml config
_runtimes_config: Optional[RuntimesConfig] = None  # New runtimes.yaml config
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
    """Get runtimes configuration (singleton pattern)."""
    global _runtimes_config
    if _runtimes_config is None:
        _runtimes_config = load_runtimes()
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
    - AP-4: Try Registry DB first, YAML fallback if DB missing
    - Initialize RuntimeManager with SSHRunner + optional RegistryStore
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

    try:
        from Gepetto.EC.registry.store import RegistryStore, _DEFAULT_DB_PATH

        if _DEFAULT_DB_PATH.exists():
            registry_store = RegistryStore()
            runtimes_config = load_from_registry(registry_store)
            logger.info(
                "Loaded runtimes from Registry DB: %d Heavy profiles, %d Ollama models",
                len(runtimes_config.runtimes.heavy.profiles),
                len(runtimes_config.runtimes.ollama.models),
            )
        else:
            logger.warning(
                "Registry DB not found at %s — falling back to runtimes.yaml. "
                "Run migration: python -m Gepetto.EC.registry.migrate ...",
                _DEFAULT_DB_PATH,
            )
    except ImportError:
        logger.warning("EC.registry not available — falling back to runtimes.yaml")
    except Exception as e:
        logger.warning("Registry load failed, falling back to runtimes.yaml: %s", e)
        # Clean up failed store
        if registry_store is not None:
            try:
                registry_store.close()
            except Exception:
                pass
            registry_store = None

    # YAML fallback (temporary scaffolding, removed in AP-7)
    if runtimes_config is None:
        runtimes_config = load_runtimes()
        logger.info(
            "Loaded runtimes from YAML (fallback): %d Heavy profiles",
            len(runtimes_config.runtimes.heavy.profiles),
        )

    # Store in module globals + singleton cache
    _runtimes_config = runtimes_config
    _registry_store = registry_store
    set_runtimes_config(runtimes_config)

    # Create SSHRunner and RuntimeManager (with optional Registry for status writes)
    ssh = create_ssh_runner_from_config(runtimes_config)
    _runtime_manager = RuntimeManager(runtimes_config, ssh, registry_store=registry_store)

    # Inject into API modules
    set_runtime_manager(_runtime_manager)
    set_ollama_config(runtimes_config)

    logger.info("Router service ready")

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
