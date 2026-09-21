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
#   Factory mapping a Registry RuntimeInstance (+ its BL-152 DeployVerdict)
#   to a RuntimeProfileDTO. The DTO module imports only the Router's own
#   closed wire vocabularies from core/; no Registry or MK model reaches
#   it. The Instance→DTO mapping lives here so the import graph is one-way:
#   factory → DTO + RuntimeInstance.
# Version: "0.1.0"
# DocID: "dto-factory-001"
# Visibility: "Visible"
# DependsOn: []
# ---

"""Factory mapping ``RuntimeInstance`` rows to UI DTOs.

The mapper is kept out of both the DTO module (``dtos/ui/runtime.py`` — shapes
and the Router's own closed enums, never a Registry or MK model) and the runtime
loader (``config/runtimes_loader.py`` — projects the same rows into
``ProfileConfig`` for the launch path), so the import graph stays one-way.

Launch override and Registry UI-value columns are not projected: Device Agent
resolve owns that contract, and the columns remain read-model facts until a
separately authorized migration.
"""

from __future__ import annotations

from typing import Iterable, Optional

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.MK.governance.models import Client

from ...core.deploy_state import DeployVerdict

from .runtime import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    DeployReasonDTO,
    RuntimeProfileDTO,
)

#: Per-profile lifecycle states that count as "active" for the
#: per-client status DTO. ``OFF`` is intentionally omitted: the UI
#: only renders profiles that are loading, running, or in error.
ACTIVE_RUNTIME_STATUSES: frozenset[str] = frozenset({"LOADING", "RUNNING", "ERROR"})


def deploy_reason_dto(
    verdict: Optional[DeployVerdict],
) -> Optional[DeployReasonDTO]:
    """Project a verdict's reason onto the wire, or `None` for no verdict.

    The verdict spells "no such fact" as `""` because a NamedTuple with two
    optional naming fields is cheaper to read with a fixed shape; the wire
    spells it `null`. Translating here rather than in the DTO keeps
    `runtime.py` free of the internal convention.
    """
    if verdict is None:
        return None
    return DeployReasonDTO(
        code=verdict.reason,
        source_code=verdict.source_code or None,
        field=verdict.field or None,
    )


def runtime_instance_to_profile_dto(
    inst: RuntimeInstance,
    verdict: Optional[DeployVerdict] = None,
) -> RuntimeProfileDTO:
    """Map a Registry row (+ its deploy verdict) to read-only UI facts.

    `verdict` is the row's :class:`DeployVerdict`, already derived by the
    caller — the mapper performs no I/O and asks no device, exactly as it
    performs no Registry read. `None` means the derivation covered no such
    row, and both deploy fields are then `null` together; it never means
    "unknown", which is what `UNVERIFIED` is for.
    """

    # Migration 007 made the column nullable; supply empty string so the
    # contract holds for not-yet-touched rows.
    status_since = inst.runtime_status_since or ""

    return RuntimeProfileDTO(
        profile_id=inst.runtime_profile_id,
        client_id=inst.client_id,

        runtime=inst.runtime,
        model_id=inst.model_id,
        model_display_name=inst.model_display_name,

        # Verbatim, both of them (BL-152 F152-21). No parsing, no splitting an
        # image into name and tag, no falling back from one to the other: the
        # operator is being shown what the Registry row says, and a mapper that
        # tidied it would be showing them something else.
        container_image=inst.container_image,
        runtime_version=inst.runtime_version,

        worker_capable=inst.worker_capable,
        # Passed through as-is, `None` included. The DTO is nullable here since
        # F152-22 and the mapper does not substitute a ceiling the Assessment
        # never ruled — see the field's own note in `runtime.py`.
        kv_cache_budget_ui_max=inst.kv_cache_budget_ui_max,

        runtime_status=inst.runtime_status,
        runtime_status_since=status_since,

        deploy_state=verdict.state if verdict is not None else None,
        deploy_reason=deploy_reason_dto(verdict),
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
