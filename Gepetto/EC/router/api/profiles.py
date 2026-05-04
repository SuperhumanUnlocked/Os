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
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  GET /api/profiles — list of RuntimeProfileDTO for the runtime-launch UI
  (BL-051 AP-7 7-β, Concept §AP-7 Punkt C). Distinct from the legacy
  /api/heavy/profiles endpoint, which keeps the HeavyProfileResponse
  contract for existing consumers.
  Ollama profiles are excluded: Ollama runs as an always-on agent
  service and carries no KV-cache or context UI surface, so it has no
  meaningful RuntimeProfileDTO projection. The endpoint covers profiles
  the runtime-launch panel can actually start/stop.
DocID: "bl051-ap7-beta-api-profiles-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.EC.Router.Dtos.Ui.Factory"
DependsOn:
  - "pip:fastapi@0.104.1"
---

GET /api/profiles — runtime-launch profile list as RuntimeProfileDTO[].
"""

from __future__ import annotations

import logging
from typing import List, Optional, TYPE_CHECKING

from fastapi import APIRouter, HTTPException

from ..dtos.ui import RuntimeProfileDTO
from ..dtos.ui.factory import runtime_instance_to_profile_dto

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


# Router instance — wired into FastAPI in service.py.
router = APIRouter(prefix="/api", tags=["profiles"])


# RegistryStore reference (set via dependency injection at startup).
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

    Filtering rules:
      * Ollama profiles are excluded — Ollama runs over the always-on
        agent service and carries no KV-cache/context UI surface.
      * Profiles whose RuntimeProfileDTO projection fails (e.g.
        ``kv_cache_dtype_ui_value`` NULL with empty
        ``kv_cache_dtype_allowed``) are skipped with a warning rather
        than 500-ing the entire list.
    """
    store = _get_store()
    instances = store.list_instances()

    result: List[RuntimeProfileDTO] = []
    skipped = 0
    for inst in instances:
        if inst.runtime == "ollama":
            continue
        dto = runtime_instance_to_profile_dto(inst)
        if dto is None:
            skipped += 1
            continue
        result.append(dto)

    if skipped:
        logger.info(
            "GET /api/profiles: returned %d, skipped %d unrenderable profile(s)",
            len(result), skipped,
        )

    return result
