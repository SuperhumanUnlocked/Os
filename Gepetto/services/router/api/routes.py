"""
---
Header_Standard: "V1.4"
Title: "Router API Routes"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.APIRoutes"
FilePath: "Gepetto/services/router/api/routes.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  FastAPI routes for Router service. Implements /api/models, /api/health,
  /api/chat endpoints with UI compatibility and error handling.
DocID: "abcdef1234567890a1b2c3d4e5f67890a"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.ConfigSchema"
  - "Gepetto.Services.Router.EngineSelector"
  - "Gepetto.Services.Router.HealthProbe"
  - "Gepetto.Services.Router.OllamaAdapter"
  - "Gepetto.Services.Router.APIModels"
DependsOn:
  - "pip:fastapi@0.104.1"
---
"""

from fastapi import APIRouter, HTTPException, status
from typing import Dict
from .models import (
    ChatRequest,
    ChatResponse,
    ModelsResponse,
    HealthResponse,
    ErrorResponse,
    EngineInfo,
)


# Global router instance (will be included in main app)
router = APIRouter(prefix="/api", tags=["router"])


# ============================================================================
# /api/models - Engine List
# ============================================================================

@router.get("/models", response_model=ModelsResponse)
async def get_models():
    """
    Get list of available engines.
    
    UI polls this endpoint to populate engine dropdown.
    Returns all configured engines with availability status.
    
    Returns:
        ModelsResponse with list of EngineInfo
    """
    # TODO: Load config
    # TODO: Build EngineInfo list from config.engines
    # TODO: Check backend health for availability status
    # TODO: Return ModelsResponse
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Endpoint not yet implemented"
    )


# ============================================================================
# /api/health - Service Health
# ============================================================================

@router.get("/health", response_model=HealthResponse)
async def get_health():
    """
    Get service and backend health status.
    
    UI polls this every 30s to check service availability.
    Returns overall status plus per-backend health.
    
    Returns:
        HealthResponse with status and backend health
    """
    # TODO: Check all backend health
    # TODO: Return "healthy" if any backend is up, "unhealthy" if all down
    # TODO: Include per-backend status in response
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Endpoint not yet implemented"
    )


# ============================================================================
# /api/chat - Chat Completion (Non-Streaming)
# ============================================================================

@router.post("/chat", response_model=ChatResponse)
async def post_chat(request: ChatRequest):
    """
    Handle chat completion request (non-streaming only in v1).
    
    V1 Behavioral Rules:
    1. If request.engine missing → use default_engine
    2. If request.engine unknown → HTTP 400 with ENGINE_NOT_FOUND
    3. If backend unhealthy → try fallback_engine, else HTTP 503
    4. If request.stream=true → HTTP 400 (not implemented in v1)
    
    Args:
        request: ChatRequest with prompt and optional engine
    
    Returns:
        ChatResponse with completion
    
    Raises:
        HTTPException 400: Invalid request or engine not found
        HTTPException 503: Backend unhealthy with no fallback
    """
    # TODO: Validate request.stream=false (reject streaming in v1)
    # TODO: Select engine via EngineSelector
    # TODO: Check backend health
    # TODO: Call adapter (OllamaAdapter for Ollama backends)
    # TODO: Return ChatResponse
    # TODO: Handle errors → HTTPException with ErrorResponse
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Endpoint not yet implemented"
    )
