"""
---
Header_Standard: "V1.4"
Title: "S2 Profiles API — /api/profiles"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.API.Profiles"
FilePath: "Gepetto/EC/router/api/profiles.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  GET /api/profiles — list of RuntimeProfileDTO for the runtime-launch UI.
  Distinct from /api/heavy/profiles, which keeps the HeavyProfileResponse
  contract for its existing consumers.
DocID: "api-profiles-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.EC.Router.Dtos.Ui.Factory"
DependsOn:
  - "pip:fastapi"
---

"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, List, Optional

from fastapi import APIRouter, HTTPException

from ..dtos.ui import RuntimeProfileDTO
from ..dtos.ui.factory import runtime_instance_to_profile_dto

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api", tags=["profiles"])


_registry_store: Optional["RegistryStore"] = None


def set_registry_store(store: Optional["RegistryStore"]) -> None:
    """Inject (or reset) the RegistryStore for this router module.

    Called from service.py during startup. Tests pass ``None`` to reset
    the module-level reference between cases.
    """
    global _registry_store
    _registry_store = store
    if store is None:
        logger.info("RegistryStore cleared from Profiles API")
    else:
        logger.info("RegistryStore injected into Profiles API")


def _get_store() -> "RegistryStore":
    """Return the injected RegistryStore or raise 503."""
    if _registry_store is None:
        raise HTTPException(
            status_code=503,
            detail="RegistryStore not initialized",
        )
    return _registry_store


# =============================================================================
# GET /api/profiles
# =============================================================================

@router.get("/profiles", response_model=List[RuntimeProfileDTO])
async def get_profiles() -> List[RuntimeProfileDTO]:
    """List runtime-launch profiles as RuntimeProfileDTO.

    Ollama is excluded: it runs as an always-on Agent service whose model list
    comes from the Agent, and it carries no KV-cache or context surface, so it
    has no RuntimeProfileDTO projection. What remains is what the panel can
    actually start and stop.
    """
    store = _get_store()
    instances = store.list_instances()

    result: List[RuntimeProfileDTO] = []
    for inst in instances:
        if inst.runtime == "ollama":
            continue
        result.append(runtime_instance_to_profile_dto(inst))

    return result
