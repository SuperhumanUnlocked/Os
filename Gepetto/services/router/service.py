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
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  FastAPI application for Router service. Initializes configuration,
  registers routes, configures CORS. Entry point for uvicorn.
DocID: "bcdef1234567890a1b2c3d4e5f67890ab"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Config"
  - "Gepetto.Services.Router.API"
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
---

Purpose: Platform-independent LLM router service
Run: python -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000
Dependencies: FastAPI, uvicorn, pydantic, pyyaml, httpx
Environment: Optional ROUTER_* env vars override router.yaml config
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .api import router
from .config import load_config


# ============================================================================
# Application Initialization
# ============================================================================

def create_app() -> FastAPI:
    """
    Create and configure FastAPI application.
    
    Returns:
        Configured FastAPI app instance
    """
    # TODO: Load configuration
    # TODO: Create FastAPI app with metadata
    # TODO: Configure CORS from config.runtime.cors_origins
    # TODO: Include API router
    # TODO: Add startup/shutdown events for health probe
    
    app = FastAPI(
        title="Gepetto Router Service",
        description="Platform-independent LLM routing service",
        version="1.0.0-dev",
    )
    
    # Placeholder CORS (will be config-driven)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:8100"],  # TODO: From config
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # Include API routes
    app.include_router(router)
    
    @app.get("/")
    async def root():
        """Root endpoint for basic health check."""
        return {"status": "ok", "service": "gepetto-router", "version": "1.0.0-dev"}
    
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
    
    # TODO: Load config for host/port
    uvicorn.run(
        "Gepetto.services.router.service:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
        log_level="info",
    )
