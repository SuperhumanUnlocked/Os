"""
---
Header_Standard: "V1.4"
Title: "Spark-Agent Main Application"
DocType: "Code"
CodeType: "Service"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/main.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  FastAPI entry point for Spark Agent. Mounts /resolve and /report-failure
  routers, provides /health endpoint with spec inventory.
DocID: "agent-main-2964-001"
Visibility: "Visible"
Calls:
  - "os_organism.Spark.Agent.API.Resolve"
  - "os_organism.Spark.Agent.API.Failure"
  - "os_organism.Spark.Agent.Core.SpecLoader"
DependsOn:
  - "pip:fastapi"
  - "pip:uvicorn"
Phase: "2.9.6.4"
---
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api.failure import router as failure_router
from .api.profiles import router as profiles_router
from .api.resolve import router as resolve_router
from .api.runtime import router as runtime_router
from .core.agent_info import gather_info
from .core.capability_store import CapabilityStore
from .core.models import HealthResponse, InfoResponse
from .core.profile_inventory import _DEV_ROOT, DEVELOPMENT
from .core.spec_loader import get_specs_path, list_available_specs
from .loop_guard import assert_loop_safe
from .platform.linux import host_facts

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("spark-agent")

# App metadata. Version is the single agent truth (app.__version__), so /health
# and /info agree — no Spark-era internal API version lingering here.
APP_VERSION = __version__
APP_TITLE = "Os Device Agent"
APP_DESCRIPTION = "C3 Spec Resolver + Capability Reality Layer (C3-3b)"

# Lifespan
@asynccontextmanager
async def lifespan(app):
    """Startup and shutdown events."""
    if DEVELOPMENT:
        root = _DEV_ROOT
        paths = (
            (os.getenv("HOME"), root / "home"),
            (os.getenv("TMPDIR"), root / "tmp"),
            (os.getenv("OS_ORGANISM_IDENTITY_FILE"), root / "device-agent/config/identity.json"),
            (os.getenv("OS_ORGANISM_SPECS_DIR"), root / "profiles/current/specs"),
            (os.getenv("OS_ORGANISM_SCRIPTS_DIR"), root / "profiles/current/scripts"),
        )
        if (root.resolve(strict=True) != root or Path.cwd() != (root / "device-agent/current").resolve(strict=True)
                or any(value != str(path) or not path.resolve(strict=True).is_relative_to(root)
                       for value, path in paths)):
            raise RuntimeError("Development layout mismatch")
        assert_loop_safe(asyncio.get_running_loop())
        if any(path.resolve(strict=True) != path for path in (root / "home", root / "tmp",
                                                              root / "device-agent/config")):
            raise RuntimeError("Development layout mismatch")
        if list_available_specs():
            from .api.runtime import describe_trial, startup, trial_guard

            app.state.mixed = True
            if not any(route.path == "/runtime/v2/trial" for route in app.routes):
                app.get("/runtime/v2/trial")(describe_trial)
                app.get("/runtime/v2/trial/guard")(trial_guard)
                app.get("/runtime/v2/startup", include_in_schema=False)(startup)
        try:
            yield
        finally:
            from .core._startup import close
            await close(app.state)
        return
    specs = list_available_specs()
    logger.info(f"Spark-Agent v{APP_VERSION} starting")
    logger.info(f"Specs directory: {get_specs_path()}")
    logger.info(f"Available specs: {specs}")
    assert_loop_safe(asyncio.get_running_loop())
    # Before any request can read the store: a false HARD entry blocks a
    # working profile at its next /resolve.
    purged = CapabilityStore().purge_false_attention_entries()
    logger.info("Capability store: %d false attention-backend entries purged", purged)
    # Driver and kernel change only with a reboot: read once, off the request
    # path, so the workload observation never waits for nvidia-smi.
    host_facts.start_reading()
    try:
        yield
    finally:
        from .core._startup import close
        await close(app.state)
    logger.info("Spark-Agent shutting down")


app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    description=APP_DESCRIPTION,
    lifespan=lifespan,
)

# CORS - allow Windows Router to call us
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Tighten in production if needed
    allow_methods=["*"],
    allow_headers=["*"],
)

# Keep every mutation path absent, including legacy script and service routes.
if DEVELOPMENT:
    @app.get("/runtime/v2/state")
    async def development_state(response: Response):
        from .core.resolver import runtime_state

        response.headers["Cache-Control"] = "no-store"
        state = await asyncio.to_thread(runtime_state)
        mixed = getattr(app.state, "mixed", False)
        if mixed:
            response.headers["X-Os-Startup"] = "1"
        state.operations = {k: ops if mixed and k in ("trial", "workload") else []
                            for k, ops in state.operations.items()}
        return state
else:
    app.include_router(resolve_router)
    app.include_router(failure_router)
    app.include_router(runtime_router)
    app.include_router(profiles_router)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """
    Agent health check.
    
    Returns:
    - status: "healthy" if agent is running
    - version: Agent version
    - specs_path: Directory where specs are loaded from
    - specs_count: Number of available spec files
    """
    specs = list_available_specs()
    return HealthResponse(
        status="healthy",
        version=APP_VERSION,
        specs_path=get_specs_path(),
        specs_count=len(specs)
    )


@app.get("/info", response_model=InfoResponse)
async def info() -> InfoResponse:
    """
    Deployment inventory from three sources (release-manifest, profile-manifest,
    identity file). Every field is nullable; missing/malformed sources yield
    nulls, never a 500. Distinct from /health, which stays liveness-only.
    """
    return gather_info()

