"""
---
Header_Standard: "V1.4"
Title: "Router API Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.EC.Router.API"
FilePath: "Gepetto/EC/router/api/__init__.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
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
from .heavy import router as heavy_router, set_runtime_manager
from .ollama import router as ollama_router, set_config as set_ollama_config
from .profiles import router as profiles_router, set_registry_store as set_profiles_registry_store
from .clients import (
    router as clients_router,
    set_registry_store as set_clients_registry_store,
    set_mk_store as set_clients_mk_store,
)

__all__ = [
    "router",
    # Heavy API
    "heavy_router",
    "set_runtime_manager",
    # Ollama API
    "ollama_router",
    "set_ollama_config",
    # Profiles API
    "profiles_router",
    "set_profiles_registry_store",
    # Clients API
    "clients_router",
    "set_clients_registry_store",
    "set_clients_mk_store",
]
