"""FastAPI routes and models for the Router service."""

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
