"""GET /api/clients/{slot_id}/status: per-client read-only runtime view for the
runtime-launch UI; no trust, workspace or governance fields are read here.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, HTTPException

from ..dtos.ui import ClientRuntimeStatusDTO
from ..dtos.ui.factory import client_runtime_status_from_sources

if TYPE_CHECKING:
    from os_organism.EC.registry.store import RegistryStore
    from os_organism.MK.governance.store import MKStore

logger = logging.getLogger(__name__)


# Router instance — wired into FastAPI in service.py.
router = APIRouter(prefix="/api", tags=["clients"])


# Module-level DI references (set via dependency injection at startup).
_registry_store: Optional["RegistryStore"] = None
_mk_store: Optional["MKStore"] = None


def set_registry_store(store: Optional["RegistryStore"]) -> None:
    global _registry_store
    _registry_store = store
    if store is None:
        logger.info("RegistryStore cleared from Clients API")
    else:
        logger.info("RegistryStore injected into Clients API")


def set_mk_store(store: Optional["MKStore"]) -> None:
    """MKStore is read-only for ``display_name`` only; trust / workspace /
    governance flags are NOT consulted from S2 (those live on S1/M²/MK).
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
