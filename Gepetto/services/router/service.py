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
from pathlib import Path


# ============================================================================
# Global Config (loaded once at startup)
# ============================================================================

_config = None


def get_config():
    """Get loaded configuration (singleton pattern)."""
    global _config
    if _config is None:
        # Try to load from service directory
        config_path = Path(__file__).parent / "config" / "router.yaml"
        _config = load_config(str(config_path))
    return _config


# ============================================================================
# Application Initialization
# ============================================================================

def create_app() -> FastAPI:
    """
    Create and configure FastAPI application.
    
    Returns:
        Configured FastAPI app instance
    """
    # Load configuration
    config = get_config()
    
    # Create FastAPI app
    app = FastAPI(
        title="Gepetto Router Service",
        description="Platform-independent LLM routing service",
        version="1.0.0-dev",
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
    app.include_router(router)
    
    @app.get("/")
    async def root():
        """Root endpoint for basic health check."""
        return {
            "status": "ok",
            "service": "gepetto-router",
            "version": "1.0.0-dev",
            "config": {
                "backends": len(config.backends),
                "engines": len(config.engines),
                "default_engine": config.runtime.default_engine,
            }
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
    
    config = get_config()
    uvicorn.run(
        "Gepetto.services.router.service:app",
        host=config.runtime.host,
        port=config.runtime.port,
        reload=True,
        log_level=config.runtime.log_level,
    )
