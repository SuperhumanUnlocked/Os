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

import json
import logging
import uuid
from typing import Any, List, Optional, TYPE_CHECKING

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict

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


# =============================================================================
# PUT /api/profiles/{profile_id}  —  BL-051 AP-7 7-δ (Concept §AP-7 Punkt B)
# =============================================================================
#
# Patch-style UI-value update for a single runtime profile.
#
# Body contract (Concept §AP-7 + decision 2026-05-04):
#   * Field absent in body  →  not changed (no-op for that field).
#   * Field present, value=null  →  400 "Field '<name>' must not be null".
#   * Field present, value set    →  validate (range / dtype-allowed / cap),
#                                    diff against current row, write only on diff.
#   * Empty body                  →  400 "No updatable fields provided".
#   * Unknown fields              →  422 (Pydantic extra="forbid").
#
# Querschnittsregeln (Concept §2.4):
#   * Idempotent: identischer Body → 200, kein DB-Write (Diff-vor-Write).
#   * Correlation-ID: X-Correlation-Id Header gelesen; bei Fehlen uuid4
#                     generiert; in Logging und Response-Header propagiert.
#
# Step-Alignment ist in 7-δ advisory only — enforced werden ausschließlich
# Range (min/max), DType-allowed-list und Worker-Cap (Concept §AP-4 §2.3
# v0.8.4-Patch).
# =============================================================================


class UpdateProfileBody(BaseModel):
    """Patch body for PUT /api/profiles/{profile_id}.

    Optional-subset by design: a missing key means "do not change".
    Use ``model_fields_set`` (Pydantic v2) at the handler layer to
    distinguish "absent" from "explicitly null".
    """

    model_config = ConfigDict(extra="forbid")

    kv_cache_budget_ui_value: Optional[float] = None
    kv_cache_dtype_ui_value: Optional[str] = None
    max_context_ui_value: Optional[int] = None
    worker_context_ui_value: Optional[int] = None


def _ensure_correlation_id(value: Optional[str]) -> str:
    """Return the supplied X-Correlation-Id or a freshly generated uuid4.

    Empty / whitespace-only headers are treated as absent.
    """
    if value is None or not value.strip():
        return str(uuid.uuid4())
    return value


def _corr_headers(correlation_id: str) -> dict[str, str]:
    """Header dict for HTTPException(headers=...) so error responses
    also echo the correlation id (FastAPI builds a fresh Response on
    HTTPException and ignores the injected ``response.headers``).
    """
    return {"X-Correlation-Id": correlation_id}


def _validate_range(
    field_name: str,
    value: Any,
    minimum: Optional[Any],
    maximum: Optional[Any],
    correlation_id: str,
) -> None:
    """Reject values outside [minimum, maximum]. NULL bound → not enforced.

    Step-alignment is intentionally NOT enforced here (advisory in 7-δ).
    """
    if minimum is not None and value < minimum:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": (
                    f"{field_name}={value} below minimum {minimum}"
                ),
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )
    if maximum is not None and value > maximum:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": (
                    f"{field_name}={value} above maximum {maximum}"
                ),
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )


def _validate_dtype_allowed(
    value: str,
    allowed_json: str,
    correlation_id: str,
) -> None:
    """Reject dtype values not in kv_cache_dtype_allowed."""
    try:
        allowed = json.loads(allowed_json) if allowed_json else []
    except (ValueError, TypeError):
        allowed = []
    if value not in allowed:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": (
                    f"kv_cache_dtype_ui_value '{value}' not in allowed "
                    f"list {allowed}"
                ),
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )


@router.put("/profiles/{profile_id}", response_model=RuntimeProfileDTO)
async def update_profile(
    profile_id: str,
    body: UpdateProfileBody,
    response: Response,
    x_correlation_id: Optional[str] = Header(default=None),
) -> RuntimeProfileDTO:
    """Patch UI values for one runtime profile.

    See module-level contract block above.
    """
    correlation_id = _ensure_correlation_id(x_correlation_id)
    response.headers["X-Correlation-Id"] = correlation_id

    store = _get_store()

    # 1. model_fields_set distinguishes "absent" from "explicit null".
    fields_sent = body.model_fields_set
    if not fields_sent:
        logger.info(
            "PUT /api/profiles/%s rejected: empty body [corr=%s]",
            profile_id, correlation_id,
        )
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": "No updatable fields provided",
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )

    # 2. Reject explicit null on any sent field.
    for name in fields_sent:
        if getattr(body, name) is None:
            logger.info(
                "PUT /api/profiles/%s rejected: field '%s' is null [corr=%s]",
                profile_id, name, correlation_id,
            )
            raise HTTPException(
                status_code=400,
                detail={
                    "status": "error",
                    "error": f"Field '{name}' must not be null",
                    "correlation_id": correlation_id,
                },
                headers=_corr_headers(correlation_id),
            )

    # 3. Load current instance for bounds + diff (404 if unknown).
    inst = store.get_instance(profile_id)
    if inst is None:
        logger.info(
            "PUT /api/profiles/%s rejected: not found [corr=%s]",
            profile_id, correlation_id,
        )
        raise HTTPException(
            status_code=404,
            detail={
                "status": "error",
                "error": f"Profile '{profile_id}' not found",
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )

    # 4. Per-field validation (range / allowed-list / cap).
    if "kv_cache_budget_ui_value" in fields_sent:
        _validate_range(
            "kv_cache_budget_ui_value",
            body.kv_cache_budget_ui_value,
            inst.kv_cache_budget_ui_min,
            inst.kv_cache_budget_ui_max,
            correlation_id,
        )
    if "max_context_ui_value" in fields_sent:
        _validate_range(
            "max_context_ui_value",
            body.max_context_ui_value,
            inst.max_context_ui_min,
            inst.context_ui_max,
            correlation_id,
        )
    if "worker_context_ui_value" in fields_sent:
        # Worker-context has only an upper cap (worker_context_limit).
        # Lower bound is implicit zero.
        _validate_range(
            "worker_context_ui_value",
            body.worker_context_ui_value,
            0,
            inst.worker_context_limit,
            correlation_id,
        )
    if "kv_cache_dtype_ui_value" in fields_sent:
        _validate_dtype_allowed(
            body.kv_cache_dtype_ui_value,
            inst.kv_cache_dtype_allowed,
            correlation_id,
        )

    # 5. Diff-vor-Write — only fields whose value actually differs.
    diff: dict[str, Any] = {}
    for name in fields_sent:
        new_val = getattr(body, name)
        cur_val = getattr(inst, name, None)
        if new_val != cur_val:
            diff[name] = new_val

    if diff:
        try:
            store.update_runtime_ui_values(profile_id, **diff)
        except ValueError as e:
            # Defense in depth — store-layer validators (DType-allowed,
            # worker-context-cap) should have been satisfied by the handler
            # validators above. If they fire here, it's a contract bug.
            logger.warning(
                "PUT /api/profiles/%s store rejected diff %s: %s [corr=%s]",
                profile_id, sorted(diff.keys()), e, correlation_id,
            )
            raise HTTPException(
                status_code=400,
                detail={
                    "status": "error",
                    "error": str(e),
                    "correlation_id": correlation_id,
                },
                headers=_corr_headers(correlation_id),
            )
        logger.info(
            "PUT /api/profiles/%s wrote %d field(s): %s [corr=%s]",
            profile_id, len(diff), sorted(diff.keys()), correlation_id,
        )
    else:
        logger.info(
            "PUT /api/profiles/%s no-op (idempotent, %d field(s) match) [corr=%s]",
            profile_id, len(fields_sent), correlation_id,
        )

    # 6. Re-read and return updated DTO. Skip-with-None should not happen
    # for an instance we just successfully validated/wrote, but guard
    # defensively: if the projection fails post-write, surface as 500.
    refreshed = store.get_instance(profile_id)
    if refreshed is None:
        # Vanished between write and read — should never happen in single-
        # writer mode but matches the 404 contract.
        raise HTTPException(
            status_code=404,
            detail={
                "status": "error",
                "error": f"Profile '{profile_id}' disappeared mid-update",
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )
    dto = runtime_instance_to_profile_dto(refreshed)
    if dto is None:
        logger.error(
            "PUT /api/profiles/%s succeeded but DTO projection failed [corr=%s]",
            profile_id, correlation_id,
        )
        raise HTTPException(
            status_code=500,
            detail={
                "status": "error",
                "error": "Profile updated but DTO projection failed",
                "correlation_id": correlation_id,
            },
            headers=_corr_headers(correlation_id),
        )
    return dto
