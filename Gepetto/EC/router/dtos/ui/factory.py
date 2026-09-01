# ---
# Header_Standard: "V1.4"
# Title: "S2 UI DTO Factory — RuntimeInstance → RuntimeProfileDTO"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Dtos.Ui.Factory"
# FilePath: "Gepetto/EC/router/dtos/ui/factory.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Factory mapping a Registry RuntimeInstance to a RuntimeProfileDTO.
#   The DTO module itself stays purely structural (Pydantic-only, no
#   domain imports); the Instance→DTO mapping lives here so the import
#   graph is one-way: factory → DTO + RuntimeInstance.
#   Launch override facts are intentionally absent; Device Agent resolve owns
#   that contract.
# Version: "0.1.0"
# DocID: "dto-factory-001"
# Visibility: "Visible"
# DependsOn: []
# ---

"""Factory mapping ``RuntimeInstance`` rows to UI DTOs.

The mapper is intentionally separated from both the DTO module
(``dtos/ui/runtime.py`` — purely structural) and the config loader
(``config/runtimes_loader.py`` — produces the legacy ``ProfileConfig``).

Registry launch/UI-value columns are not projected here. They remain legacy
schema/read-model facts until a separately authorized migration.
"""

from __future__ import annotations

from typing import Iterable, Optional

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.MK.governance.models import Client

from .runtime import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    RuntimeProfileDTO,
)

#: Per-profile lifecycle states that count as "active" for the
#: per-client status DTO. ``OFF`` is intentionally omitted: the UI
#: only renders profiles that are loading, running, or in error.
ACTIVE_RUNTIME_STATUSES: frozenset[str] = frozenset({"LOADING", "RUNNING", "ERROR"})


def runtime_instance_to_profile_dto(
    inst: RuntimeInstance,
) -> RuntimeProfileDTO:
    """Map a Registry row to productive read-only profile/status facts."""

    # Migration 007 made the column nullable; supply empty string so the
    # contract holds for not-yet-touched rows.
    status_since = inst.runtime_status_since or ""

    return RuntimeProfileDTO(
        profile_id=inst.runtime_profile_id,
        client_id=inst.client_id,

        runtime=inst.runtime,
        model_id=inst.model_id,
        model_display_name=inst.model_display_name,

        worker_capable=inst.worker_capable,
        kv_cache_budget_ui_max=inst.kv_cache_budget_ui_max,

        runtime_status=inst.runtime_status,
        runtime_status_since=status_since,
    )


def client_runtime_status_from_sources(
    slot_id: str,
    instances: Iterable[RuntimeInstance],
    client: Optional[Client],
) -> ClientRuntimeStatusDTO:
    """Compose a ``ClientRuntimeStatusDTO`` for one slot.

    ``slot_id`` is echoed into ``client_id`` even if MK does not know the
    slot — the endpoint layer decides 404 vs. empty payload. The mapper
    self-filters ``instances`` to ``client_id == slot_id`` and
    ``runtime_status ∈ LOADING/RUNNING/ERROR`` (passing a superset is fine).
    Only ``client.display_name`` is read — no trust/workspace/governance
    fields (S2→MK is read-only metadata). ``active_profiles`` is sorted by
    ``runtime_profile_id`` for deterministic output; ``OFF`` is excluded.
    """
    matching = [
        inst for inst in instances
        if inst.client_id == slot_id
        and inst.runtime_status in ACTIVE_RUNTIME_STATUSES
    ]
    matching.sort(key=lambda inst: inst.runtime_profile_id)

    active_profiles = [
        ActiveProfileDTO(
            profile_id=inst.runtime_profile_id,
            runtime_status=inst.runtime_status,
            runtime_status_since=inst.runtime_status_since or "",
        )
        for inst in matching
    ]

    display_name = client.display_name if client is not None else None

    return ClientRuntimeStatusDTO(
        client_id=slot_id,
        display_name=display_name,
        active_profiles=active_profiles,
    )
