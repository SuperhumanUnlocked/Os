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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Factory mapping a Registry RuntimeInstance to a RuntimeProfileDTO
#   (BL-051 AP-7 7-β). The DTO module itself stays purely structural
#   (Pydantic-only, no domain imports); the Instance→DTO mapping lives
#   here so the import graph is one-way: factory → DTO + RuntimeInstance.
#   UI step values are pulled from UI_PARAM_STEPS, not the DB.
#   NULL fallbacks for *_ui_value fields are handled here so /api/profiles
#   stays robust during the AP-2-introduced rollout where pre-fill is
#   still pending.
# Version: "0.1.0"
# DocID: "bl051-ap7-beta-dto-factory-001"
# Visibility: "Visible"
# DependsOn: []
# ---

"""Factory mapping ``RuntimeInstance`` rows to UI DTOs (BL-051 AP-7 7-β).

The mapper is intentionally separated from both the DTO module
(``dtos/ui/runtime.py`` — purely structural) and the config loader
(``config/runtimes_loader.py`` — produces the legacy ``ProfileConfig``).

NULL fallbacks for ``*_ui_value`` columns follow Concept §AP-7 7-β:
  * ``kv_cache_budget_ui_value`` → ``kv_cache_budget_ui_max``
  * ``max_context_ui_value``     → ``context_ui_max``
  * ``worker_context_ui_value``  → ``worker_context_limit``
  * ``kv_cache_dtype_ui_value``  → first entry of ``kv_cache_dtype_allowed``

If a fallback source is itself NULL/empty/invalid the mapper returns
``None`` for that profile. The endpoint layer (``api/profiles.py``)
treats ``None`` as "skip with warning" so a single broken row does not
500 the whole list.
"""

from __future__ import annotations

import logging
from typing import Iterable, Optional

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.MK.governance.models import Client

from .runtime import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    RuntimeProfileDTO,
)
from ...ui_param_schema import UI_PARAM_STEPS

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Active-profile statuses (BL-051 §2.5)
# ---------------------------------------------------------------------------

#: Per-profile lifecycle states that count as "active" for the
#: per-client status DTO. ``OFF`` is intentionally omitted: the UI
#: only renders profiles that are loading, running, or in error.
ACTIVE_RUNTIME_STATUSES: frozenset[str] = frozenset({"LOADING", "RUNNING", "ERROR"})


# ---------------------------------------------------------------------------
# Public mapper
# ---------------------------------------------------------------------------

def runtime_instance_to_profile_dto(
    inst: RuntimeInstance,
) -> Optional[RuntimeProfileDTO]:
    """Map a ``RuntimeInstance`` to a ``RuntimeProfileDTO``.

    Parameters
    ----------
    inst:
        Registry row snapshot.

    Returns
    -------
    RuntimeProfileDTO | None
        ``None`` when the instance cannot be projected onto the UI
        contract — typically because ``kv_cache_dtype_ui_value`` is
        unset and ``kv_cache_dtype_allowed`` is empty/invalid. The
        endpoint layer is expected to skip such rows with a warning.
    """
    # --- KV-cache dtype: required, may need fallback to first-allowed ---
    # kv_cache_dtype_allowed_list raises JSONDecodeError (ValueError subclass)
    # on parse-fail; the property is strict by design (models.py). Catch here
    # so a single broken row does not 500 the /api/profiles list.
    try:
        allowed = inst.kv_cache_dtype_allowed_list
    except (ValueError, TypeError):
        logger.warning(
            "Profile %s has invalid kv_cache_dtype_allowed JSON; "
            "skipping from /api/profiles.",
            inst.runtime_profile_id,
        )
        return None
    dtype_ui_value = inst.kv_cache_dtype_ui_value
    if dtype_ui_value is None:
        if not allowed:
            logger.warning(
                "Profile %s has no kv_cache_dtype_ui_value and an empty "
                "kv_cache_dtype_allowed list; skipping from /api/profiles.",
                inst.runtime_profile_id,
            )
            return None
        dtype_ui_value = allowed[0]
        logger.debug(
            "Profile %s: kv_cache_dtype_ui_value defaulted to first allowed (%r).",
            inst.runtime_profile_id, dtype_ui_value,
        )

    # --- KV-cache budget (float fraction) ---
    kv_budget_max = inst.kv_cache_budget_ui_max
    kv_budget_min = inst.kv_cache_budget_ui_min
    kv_budget_value = inst.kv_cache_budget_ui_value
    if kv_budget_value is None:
        kv_budget_value = kv_budget_max  # may still be None — caught below

    # --- Max context (int tokens) ---
    max_ctx_max = inst.context_ui_max
    max_ctx_min = inst.max_context_ui_min
    max_ctx_value = inst.max_context_ui_value
    if max_ctx_value is None:
        max_ctx_value = max_ctx_max

    # --- Worker context (int tokens, single upper bound) ---
    worker_ctx_limit = inst.worker_context_limit
    worker_ctx_value = inst.worker_context_ui_value
    if worker_ctx_value is None:
        worker_ctx_value = worker_ctx_limit

    # --- Bounds-required guard ---
    # The DTO contract requires non-NULL min/max/limit. If any of those
    # is missing the row is not safely renderable; skip it.
    missing = [
        name for name, val in (
            ("kv_cache_budget_ui_min", kv_budget_min),
            ("kv_cache_budget_ui_max", kv_budget_max),
            ("kv_cache_budget_ui_value", kv_budget_value),
            ("context_ui_max", max_ctx_max),
            ("max_context_ui_min", max_ctx_min),
            ("max_context_ui_value", max_ctx_value),
            ("worker_context_limit", worker_ctx_limit),
            ("worker_context_ui_value", worker_ctx_value),
        ) if val is None
    ]
    if missing:
        logger.warning(
            "Profile %s missing required bounds %s; skipping from /api/profiles.",
            inst.runtime_profile_id, missing,
        )
        return None

    # --- runtime_status_since: DTO requires non-None str ---
    # Migration 007 made the column nullable; supply empty string so the
    # contract holds for not-yet-touched rows.
    status_since = inst.runtime_status_since or ""

    return RuntimeProfileDTO(
        profile_id=inst.runtime_profile_id,
        client_id=inst.client_id,

        runtime=inst.runtime,
        model_id=inst.model_id,
        model_display_name=inst.model_display_name,

        kv_cache_budget_ui_value=kv_budget_value,
        kv_cache_budget_min=kv_budget_min,
        kv_cache_budget_max=kv_budget_max,
        kv_cache_budget_step=UI_PARAM_STEPS["kv_cache_budget"],

        kv_cache_dtype_ui_value=dtype_ui_value,
        kv_cache_dtype_allowed=allowed,

        max_context_ui_value=max_ctx_value,
        max_context_min=max_ctx_min,
        max_context_max=max_ctx_max,
        max_context_step=UI_PARAM_STEPS["max_context"],

        worker_context_ui_value=worker_ctx_value,
        worker_context_limit=worker_ctx_limit,
        worker_context_step=UI_PARAM_STEPS["worker_context"],

        worker_capable=inst.worker_capable,

        runtime_status=inst.runtime_status,
        runtime_status_since=status_since,
    )


# ---------------------------------------------------------------------------
# Per-client status mapper (BL-051 AP-7 7-γ)
# ---------------------------------------------------------------------------

def client_runtime_status_from_sources(
    slot_id: str,
    instances: Iterable[RuntimeInstance],
    client: Optional[Client],
) -> ClientRuntimeStatusDTO:
    """Compose a ``ClientRuntimeStatusDTO`` for one slot.

    Parameters
    ----------
    slot_id:
        The client slot the endpoint was called with. Echoed into
        ``ClientRuntimeStatusDTO.client_id`` regardless of whether MK
        knows the slot — the endpoint layer decides what to do with an
        unknown slot (404 vs. empty payload).
    instances:
        ``RuntimeInstance`` rows from the Registry. The mapper filters
        to ``client_id == slot_id`` and ``runtime_status ∈ LOADING /
        RUNNING / ERROR`` itself; passing the full list (or any
        superset) is supported.
    client:
        Optional MK ``Client`` row. Only ``display_name`` is read — no
        trust / workspace / governance fields are consulted (BL-051
        AP-7 7-γ, S2→MK is read-only metadata).

    Returns
    -------
    ClientRuntimeStatusDTO
        ``active_profiles`` is sorted by ``runtime_profile_id`` for
        deterministic output. ``OFF`` profiles are not included.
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
