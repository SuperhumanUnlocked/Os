"""
---
Header_Standard: "V1.4"
Title: "Router API Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Services.Router.API"
FilePath: "Gepetto/services/router/api/__init__.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  FastAPI routes and models for Router service. Implements /api/models,
  /api/health, /api/chat endpoints with UI compatibility.
DocID: "90abcdef1234567890a1b2c3d4e5f6789"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
---
"""

from .routes import router
from .models import ChatRequest, ChatResponse, ModelsResponse, HealthResponse
from .heavy import router as heavy_router, set_runtime_manager
from .ollama import router as ollama_router, set_config as set_ollama_config

__all__ = [
    # Legacy router
    "router",
    "ChatRequest",
    "ChatResponse",
    "ModelsResponse",
    "HealthResponse",
    # Heavy API (2.9.2.1)
    "heavy_router",
    "set_runtime_manager",
    # Ollama API (2.9.2.1)
    "ollama_router",
    "set_ollama_config",
]
