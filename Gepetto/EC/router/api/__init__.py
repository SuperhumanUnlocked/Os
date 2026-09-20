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
  FastAPI routes and models for Router service. Implements /api/models
  and /api/health with UI compatibility.
DocID: "90abcdef1234567890a1b2c3d4e5f6789"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi"
---
"""

from .clients import (
    router as clients_router,
)
from .clients import (
    set_mk_store as set_clients_mk_store,
)
from .clients import (
    set_registry_store as set_clients_registry_store,
)
from .heavy import router as heavy_router
from .heavy import set_runtime_manager
from .ollama import (
    router as ollama_router,
)
from .ollama import (
    set_config as set_ollama_config,
)
from .ollama import (
    set_ollama_desired_state_store,
)
from .profiles import router as profiles_router
from .profiles import set_registry_store as set_profiles_registry_store
from .profiles import set_runtime_manager as set_profiles_runtime_manager
from .routes import router

__all__ = [
    "router",
    "heavy_router",
    "set_runtime_manager",
    "ollama_router",
    "set_ollama_config",
    "set_ollama_desired_state_store",
    "profiles_router",
    "set_profiles_registry_store",
    "set_profiles_runtime_manager",
    "clients_router",
    "set_clients_registry_store",
    "set_clients_mk_store",
]
