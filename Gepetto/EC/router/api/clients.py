"""
---
Header_Standard: "V1.4"
Title: "S2 Clients API — /api/clients/{slot_id}/status"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.API.Clients"
FilePath: "Gepetto/EC/router/api/clients.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  GET /api/clients/{slot_id}/status — per-client read-only runtime view
  for the runtime-launch UI (BL-051 AP-7 7-γ, Concept §AP-7 Punkt A).
  Composes ClientRuntimeStatusDTO from RegistryStore (active profiles
  via list_instances + filter) and MKStore (display_name only — no
  trust / workspace / governance fields are read here, those live on
  S1/M²/MK paths).
DocID: "bl051-ap7-gamma-api-clients-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.MK.Governance.Store"
  - "Gepetto.EC.Router.Dtos.Ui.Factory"
DependsOn:
  - "pip:fastapi@0.104.1"
---

GET /api/clients/{slot_id}/status — per-client runtime status DTO.
"""

from __future__ import annotations

import logging
from typing import Optional, TYPE_CHECKING

from fastapi import APIRouter, HTTPException

from ..dtos.ui import ClientRuntimeStatusDTO
from ..dtos.ui.factory import client_runtime_status_from_sources

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore
    from Gepetto.MK.governance.store import MKStore

logger = logging.getLogger(__name__)


# Router instance — wired into FastAPI in service.py.
router = APIRouter(prefix="/api", tags=["clients"])


# Module-level DI references (set via dependency injection at startup).
_registry_store: Optional["RegistryStore"] = None
_mk_store: Optional["MKStore"] = None


def set_registry_store(store: Optional["RegistryStore"]) -> None:
    """Inject (or reset) the RegistryStore for the clients router."""
    global _registry_store
    _registry_store = store
    if store is None:
        logger.info("RegistryStore cleared from Clients API")
    else:
        logger.info("RegistryStore injected into Clients API")


def set_mk_store(store: Optional["MKStore"]) -> None:
    """Inject (or reset) the MKStore for the clients router.

    The MKStore reference is used **read-only** for client metadata
    (``display_name``). Trust / workspace / governance flags are NOT
    consulted from S2 (BL-051 §2.5; those decisions live on S1/M²/MK
    paths).
    """
    global _mk_store
    _mk_store = store
    if store is None:
        logger.info("MKStore cleared from Clients API")
    else:
        logger.info("MKStore injected into Clients API")


def _get_registry_store() -> "RegistryStore":
    if _registry_store is None:
        raise HTTPException(
            status_code=503,
            detail="RegistryStore not initialized",
        )
    return _registry_store


def _get_mk_store() -> "MKStore":
    if _mk_store is None:
        raise HTTPException(
            status_code=503,
            detail="MKStore not initialized",
        )
    return _mk_store


# =============================================================================
# GET /api/clients/{slot_id}/status
# =============================================================================

@router.get(
    "/clients/{slot_id}/status",
    response_model=ClientRuntimeStatusDTO,
)
async def get_client_runtime_status(slot_id: str) -> ClientRuntimeStatusDTO:
    """Return per-client runtime status for the given slot.

    Composition rules:
      * ``client_id`` echoes the path parameter verbatim.
      * ``display_name`` comes from MK ``clients.display_name`` if the
        slot is known; otherwise ``None`` (404 is reserved for hard
        validation failures, not for "slot reserved but unbound").
      * ``active_profiles`` is filtered to ``client_id == slot_id`` and
        ``runtime_status ∈ {LOADING, RUNNING, ERROR}``, sorted by
        ``runtime_profile_id``.
    """
    registry = _get_registry_store()
    mk = _get_mk_store()

    instances = registry.list_instances()
    client = mk.get_client(slot_id)

    return client_runtime_status_from_sources(slot_id, instances, client)
