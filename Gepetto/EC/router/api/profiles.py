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
  Distinct from the legacy /api/heavy/profiles endpoint, which keeps the
  HeavyProfileResponse contract for existing consumers.
  Ollama profiles are excluded: Ollama runs as an always-on agent
  service and carries no KV-cache or context UI surface, so it has no
  meaningful RuntimeProfileDTO projection. The endpoint covers profiles
  the runtime-launch panel can actually start/stop.
DocID: "api-profiles-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.EC.Router.Dtos.Ui.Factory"
DependsOn:
  - "pip:fastapi@0.104.1"
---

"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, List, Optional, TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict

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
# PUT /api/profiles/{profile_id}
# =============================================================================
#
# Patch semantics (optional-subset via model_fields_set):
#   absent = no-op; explicit null = 400; set = validate+diff, write only on change.
#   Idempotent (diff-before-write); X-Request-ID minted server-side per request.
#   Step-alignment advisory; only range / dtype-allowed / worker-cap enforced.
#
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


def _mint_request_id() -> str:
    """Mint a server-side per-request marker (X-Request-ID, S1 http_<8hex> style).

    No inbound header is honored: the value is informationless per-HTTP-request
    provenance for logs/echo only. Execution correlation is a distinct concept
    carried elsewhere; this header name therefore has exactly one meaning.
    """
    return f"http_{uuid.uuid4().hex[:8]}"


def _request_id_headers(request_id: str) -> dict[str, str]:
    """Header dict for HTTPException(headers=...) so error responses also carry
    the X-Request-ID (FastAPI builds a fresh Response on HTTPException and
    ignores the injected ``response.headers``).
    """
    return {"X-Request-ID": request_id}


def _validate_range(
    field_name: str,
    value: Any,
    minimum: Optional[Any],
    maximum: Optional[Any],
    request_id: str,
) -> None:
    """Reject values outside [minimum, maximum]. NULL bound → not enforced.

    Step-alignment is intentionally NOT enforced here (advisory).
    """
    if minimum is not None and value < minimum:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": (
                    f"{field_name}={value} below minimum {minimum}"
                ),
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )
    if maximum is not None and value > maximum:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": (
                    f"{field_name}={value} above maximum {maximum}"
                ),
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )


def _validate_dtype_allowed(
    value: str,
    allowed_json: str,
    request_id: str,
) -> None:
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
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )


@router.put("/profiles/{profile_id}", response_model=RuntimeProfileDTO)
async def update_profile(
    profile_id: str,
    body: UpdateProfileBody,
    response: Response,
) -> RuntimeProfileDTO:
    """Patch UI values for one runtime profile.

    See module-level contract block above.
    """
    request_id = _mint_request_id()
    response.headers["X-Request-ID"] = request_id

    store = _get_store()

    # 1. model_fields_set distinguishes "absent" from "explicit null".
    fields_sent = body.model_fields_set
    if not fields_sent:
        logger.info(
            "PUT /api/profiles/%s rejected: empty body [req=%s]",
            profile_id, request_id,
        )
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error": "No updatable fields provided",
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )

    for name in fields_sent:
        if getattr(body, name) is None:
            logger.info(
                "PUT /api/profiles/%s rejected: field '%s' is null [req=%s]",
                profile_id, name, request_id,
            )
            raise HTTPException(
                status_code=400,
                detail={
                    "status": "error",
                    "error": f"Field '{name}' must not be null",
                    "request_id": request_id,
                },
                headers=_request_id_headers(request_id),
            )

    inst = store.get_instance(profile_id)
    if inst is None:
        logger.info(
            "PUT /api/profiles/%s rejected: not found [req=%s]",
            profile_id, request_id,
        )
        raise HTTPException(
            status_code=404,
            detail={
                "status": "error",
                "error": f"Profile '{profile_id}' not found",
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )

    if "kv_cache_budget_ui_value" in fields_sent:
        _validate_range(
            "kv_cache_budget_ui_value",
            body.kv_cache_budget_ui_value,
            inst.kv_cache_budget_ui_min,
            inst.kv_cache_budget_ui_max,
            request_id,
        )
    if "max_context_ui_value" in fields_sent:
        _validate_range(
            "max_context_ui_value",
            body.max_context_ui_value,
            inst.max_context_ui_min,
            inst.context_ui_max,
            request_id,
        )
    if "worker_context_ui_value" in fields_sent:
        # worker-context: upper cap only, lower bound implicit 0
        _validate_range(
            "worker_context_ui_value",
            body.worker_context_ui_value,
            0,
            inst.worker_context_limit,
            request_id,
        )
    if "kv_cache_dtype_ui_value" in fields_sent:
        _validate_dtype_allowed(
            body.kv_cache_dtype_ui_value,
            inst.kv_cache_dtype_allowed,
            request_id,
        )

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
            # Defense in depth: handler validators should have caught this;
            # store ValueError here = contract bug.
            logger.warning(
                "PUT /api/profiles/%s store rejected diff %s: %s [req=%s]",
                profile_id, sorted(diff.keys()), e, request_id,
            )
            raise HTTPException(
                status_code=400,
                detail={
                    "status": "error",
                    "error": str(e),
                    "request_id": request_id,
                },
                headers=_request_id_headers(request_id),
            )
        logger.info(
            "PUT /api/profiles/%s wrote %d field(s): %s [req=%s]",
            profile_id, len(diff), sorted(diff.keys()), request_id,
        )
    else:
        logger.info(
            "PUT /api/profiles/%s no-op (idempotent, %d field(s) match) [req=%s]",
            profile_id, len(fields_sent), request_id,
        )

    # 6. Re-read + return DTO; projection can't fail post-write but guard -> 500.
    refreshed = store.get_instance(profile_id)
    if refreshed is None:
        # Vanished between write and read — should never happen in single-
        # writer mode but matches the 404 contract.
        raise HTTPException(
            status_code=404,
            detail={
                "status": "error",
                "error": f"Profile '{profile_id}' disappeared mid-update",
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )
    dto = runtime_instance_to_profile_dto(refreshed)
    if dto is None:
        logger.error(
            "PUT /api/profiles/%s succeeded but DTO projection failed [req=%s]",
            profile_id, request_id,
        )
        raise HTTPException(
            status_code=500,
            detail={
                "status": "error",
                "error": "Profile updated but DTO projection failed",
                "request_id": request_id,
            },
            headers=_request_id_headers(request_id),
        )
    return dto
