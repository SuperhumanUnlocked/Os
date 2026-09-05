"""
---
Header_Standard: "V1.4"
Title: "Heavy Slot API Endpoints"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.API.Heavy"
FilePath: "Gepetto/EC/router/api/heavy.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  FastAPI routes for Heavy Slot runtime control. Provides endpoints for
  profile listing, status, load/stop operations, and chat proxy.
DocID: "api-heavy-2925-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.Core.RuntimeManager"
DependsOn:
  - "pip:fastapi"
  - "pip:httpx2"
---

"""

import asyncio
import logging
from typing import List, Optional

import httpx2
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..config.runtimes_schema import (
    HeavyChatRequest,
    HeavyChatResponse,
    HeavyLoadRequest,
)
from ..core.runtime_manager import RuntimeManager
from ..dtos.ui import (
    HeavyLoadResponse,
    HeavyProfileResponse,
    HeavyProfilesResponse,
    HeavyResolvePreviewResponse,
    HeavyStopResponse,
    RuntimeStatusUiDTO,
)

logger = logging.getLogger(__name__)


# =============================================================================
# Context Truncation
# =============================================================================

# Safety margin in tokens — reserved for framing overhead, special tokens, etc.
_TRUNCATION_SAFETY_MARGIN = 256


def _estimate_tokens(content) -> int:
    """
    Conservative token estimate: ~4 chars per token.
    
    Handles None, empty strings, non-string content (tool messages, dicts).
    """
    return len(str(content or "")) // 4


def _truncate_messages(
    messages: list[dict],
    max_seq_len: int,
    max_tokens: int,
) -> tuple[list[dict], int]:
    """Truncate history to fit context. Always keeps system + last message;
    fills middle newest->oldest until budget (max_seq_len - max_tokens - margin)
    exhausts. Returns (truncated_messages, dropped_count)."""
    if not messages:
        return messages, 0
    
    budget = max_seq_len - max_tokens - _TRUNCATION_SAFETY_MARGIN
    if budget <= 0:
        return [messages[-1]], max(0, len(messages) - 1)
    
    system_msgs = []
    middle_msgs = []
    last_msg = messages[-1] if messages else None
    
    for i, msg in enumerate(messages):
        if i == len(messages) - 1:
            continue  # last message handled separately
        if msg.get("role") == "system":
            system_msgs.append(msg)
        else:
            middle_msgs.append(msg)
    
    used = 0
    for msg in system_msgs:
        used += _estimate_tokens(msg.get("content"))
    if last_msg:
        used += _estimate_tokens(last_msg.get("content"))
    
    # over budget: return mandatory anyway (LLM may error)
    if used >= budget:
        result = system_msgs + ([last_msg] if last_msg else [])
        return result, len(middle_msgs)
    
    remaining_budget = budget - used
    kept_middle = []
    
    for msg in reversed(middle_msgs):
        cost = _estimate_tokens(msg.get("content"))
        if cost <= remaining_budget:
            kept_middle.append(msg)
            remaining_budget -= cost
        else:
            break
    
    # Reverse to restore chronological order
    kept_middle.reverse()
    
    dropped = len(middle_msgs) - len(kept_middle)
    result = system_msgs + kept_middle + ([last_msg] if last_msg else [])
    
    if dropped > 0:
        logger.info(
            f"Context truncation: {len(messages)} → {len(result)} messages "
            f"({dropped} dropped, budget={budget} tokens)"
        )
    
    return result, dropped

router = APIRouter(prefix="/api/heavy", tags=["heavy"])

_runtime_manager: Optional[RuntimeManager] = None


def set_runtime_manager(manager: Optional[RuntimeManager]) -> None:
    """
    Inject (or reset) the RuntimeManager instance.

    Called from service.py during startup. Tests pass ``None`` to
    reset the module-level reference between cases.
    """
    global _runtime_manager
    _runtime_manager = manager
    if manager is None:
        logger.info("RuntimeManager cleared from Heavy API")
    else:
        logger.info("RuntimeManager injected into Heavy API")


def _get_manager() -> RuntimeManager:
    """Get RuntimeManager or raise 503 if not initialized."""
    if _runtime_manager is None:
        raise HTTPException(
            status_code=503,
            detail="RuntimeManager not initialized"
        )
    return _runtime_manager


# =============================================================================
# GET /api/heavy/profiles
# =============================================================================

@router.get("/profiles", response_model=HeavyProfilesResponse)
async def get_profiles():
    manager = _get_manager()
    
    profiles = []
    for p in manager.get_profiles():
        profiles.append(HeavyProfileResponse(
            id=p.id,
            runtime=p.runtime,
            display=p.display,
            model_name=p.model_name,
            max_seq_len=p.max_seq_len,
            capabilities={
                "openai_chat": p.capabilities.openai_chat,
                "openai_models": p.capabilities.openai_models,
                "tools": p.capabilities.tools,
                "json_mode": p.capabilities.json_mode
            }
        ))
    
    return HeavyProfilesResponse(profiles=profiles)


# =============================================================================
# GET /api/heavy/status
# =============================================================================

@router.get("/status", response_model=RuntimeStatusUiDTO)
async def get_status():
    """
    Get current Heavy Slot status.

    Returns state, active profile, timing, and health check progress.

    Response model is the published ``RuntimeStatusUiDTO`` mediator;
    the field set is identical to the legacy ``HeavyStatusResponse``
    (pinned by mirror test in ``test_dtos_ui.py``).
    """
    manager = _get_manager()
    status = manager.get_status()

    return RuntimeStatusUiDTO(**status)


# =============================================================================
# POST /api/heavy/load
# =============================================================================

@router.post("/load", status_code=202, response_model=HeavyLoadResponse)
async def load_profile(request: HeavyLoadRequest):
    """
    Load a Heavy profile.
    
    Returns 202 Accepted immediately. Poll /status for progress.
    
    Errors:
    - 400: Profile not found
    - 409: Another operation in progress
    """
    manager = _get_manager()
    
    # Start preconditions first, so a refusal carries its own reason instead of
    # a generic "in progress". BL-143 AP-2B: an unresolved scope may not be
    # started into, because the start script destroys any container of that
    # name before it runs a new one.
    try:
        refusal = manager.start_refusal(request.profile_id)
    except ValueError as e:
        # Profile not found
        raise HTTPException(status_code=400, detail=str(e)) from e

    if refusal is not None:
        logger.info("Load refused: %s", refusal)
        raise HTTPException(status_code=409, detail=refusal)

    if not manager.try_begin_load(request.profile_id):
        raise HTTPException(
            status_code=409,
            detail="Another operation in progress"
        )
    
    task = asyncio.create_task(
        manager.load_profile(
            profile_id=request.profile_id,
            overrides=request.overrides
        )
    )
    manager.set_active_task(task)
    
    logger.info(f"Load initiated for profile: {request.profile_id}")
    
    return HeavyLoadResponse(
        ok=True,
        message=f"Loading profile {request.profile_id}..."
    )


# =============================================================================
# POST /api/heavy/stop
# =============================================================================

@router.post("/stop", response_model=HeavyStopResponse)
async def stop_profile():
    """
    Stop the canonical Heavy target.

    If a load is in progress, cancels it first.

    Errors:
    - 409: no canonical stop target could be resolved, so nothing was
      attempted. The detail names why. This replaces the former silent
      200/ok:true, which reported success for a request that did nothing.
    """
    manager = _get_manager()

    result = await manager.stop(cancel=True)

    if not result["ok"]:
        logger.info("Stop refused: %s", result["reason"])
        raise HTTPException(status_code=409, detail=result["reason"])

    logger.info(
        "Stop completed: was_running=%s, was_cancelled=%s, reason=%s",
        result["was_running"], result["was_cancelled"], result["reason"],
    )

    # Field-by-field: `reason` is manager-side diagnostic detail and is not part
    # of the published response contract (AP-3 owns any DTO change).
    return HeavyStopResponse(
        ok=result["ok"],
        was_running=result["was_running"],
        was_cancelled=result["was_cancelled"],
    )


# =============================================================================
# POST /api/heavy/refresh
# =============================================================================

class HeavyRefreshResponse(BaseModel):
    """Response model for POST /api/heavy/refresh.

    Defined next to its endpoint, per the DTO package contract: `dtos/ui/` is
    reserved for the published UI contract, and request/response models bound
    to FastAPI endpoints live here. This is NOT the heavy status DTO — surfacing
    control facts on that contract is AP-3's decision.
    """

    control_state: str = Field(..., description="CONTROLLED | UNRESOLVED")
    readiness: str = Field(..., description="READY | NOT_READY | INDETERMINATE")
    attached_profile_id: Optional[str] = Field(
        None, description="Profile currently attached, if any"
    )
    instance_id: Optional[str] = Field(
        None, description="Incarnation identity of the attached runtime, if any"
    )
    diagnostics: List[str] = Field(
        default_factory=list,
        description="One line per observed row, plus the control diagnostic",
    )


@router.post("/refresh", response_model=HeavyRefreshResponse)
async def refresh_runtime_state():
    """
    Re-reconcile the Heavy scope: observe, settle control, evaluate readiness.

    Operator-triggered only — there is no background loop and no watchdog.

    Errors:
    - 409: another operation is in progress; nothing was observed or changed.
    """
    manager = _get_manager()

    outcome = await manager.refresh()

    if not outcome.ok:
        logger.info("Refresh refused: %s", outcome.reason)
        raise HTTPException(status_code=409, detail=outcome.reason)

    logger.info(
        "Refresh completed: control_state=%s readiness=%s attached=%s",
        outcome.control_state, outcome.readiness, outcome.attached_profile_id,
    )

    # Field-by-field: `ok` and `reason` are transport concerns already expressed
    # by the status code, and must not leak into the response contract.
    return HeavyRefreshResponse(
        control_state=outcome.control_state,
        readiness=outcome.readiness,
        attached_profile_id=outcome.attached_profile_id,
        instance_id=outcome.instance_id,
        diagnostics=list(outcome.diagnostics),
    )


# =============================================================================
# POST /api/heavy/resolve-preview
# =============================================================================

@router.post("/resolve-preview", response_model=HeavyResolvePreviewResponse)
async def resolve_preview(request: HeavyLoadRequest):
    """
    Preview parameter resolution without starting.
    
    Calls Spark-Agent /resolve and returns the result directly.
    No side effects - use this for UI preview updates.
    
    Response structure (from Agent):
    - validated: bool - true if parameters are valid
    - errors: list - validation errors if any
    - warnings: list - clamping warnings (e.g., CLAMPED)
    - effective_launch: preview + exec blocks
    
    If Agent is unreachable:
    - validated: false
    - agent_down: true
    - error: connection error message
    
    UI should show "degraded" state when agent_down=true.
    """
    manager = _get_manager()
    
    result = await manager.resolve_via_agent(
        profile_id=request.profile_id,
        overrides=request.overrides
    )
    
    if result.ok:
        return HeavyResolvePreviewResponse.from_agent_payload(result.payload or {})
    elif result.agent_down:
        return HeavyResolvePreviewResponse.degraded(
            status="agent_down", code="AGENT_DOWN", message=result.error,
        )
    else:
        return HeavyResolvePreviewResponse.degraded(
            status="agent_error", code="AGENT_ERROR", message=result.error,
        )


# =============================================================================
# POST /api/heavy/chat
# =============================================================================

@router.post("/chat", response_model=HeavyChatResponse)
async def chat(request: HeavyChatRequest):
    """
    Chat with Heavy runtime.
    
    Errors:
    - 503: Heavy runtime not ready (not in READY state)
    - 502: Upstream error (non-200 response)
    - 504: Upstream timeout
    """
    manager = _get_manager()
    
    profile = manager.get_active_profile()
    
    if not profile:
        status = manager.get_status()
        raise HTTPException(
            status_code=503,
            detail={
                "error": "Heavy runtime not ready",
                "state": status["state"],
                "activity": status["activity"]
            }
        )
    
    effective_max_seq = manager.get_effective_max_seq_len() or profile.max_seq_len
    logger.debug(f"Truncation budget: effective_max_seq={effective_max_seq}, max_tokens={request.max_tokens}")
    truncated_messages, dropped_count = _truncate_messages(
        messages=request.messages,
        max_seq_len=effective_max_seq,
        max_tokens=request.max_tokens,
    )
    
    try:
        async with httpx2.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{profile.endpoint}/v1/chat/completions",
                json={
                    "model": profile.model_name,
                    "messages": truncated_messages,
                    "temperature": request.temperature,
                    "max_tokens": request.max_tokens
                }
            )
        
        if response.status_code != 200:
            logger.warning(f"Upstream returned {response.status_code}: {response.text[:200]}")
            raise HTTPException(
                status_code=502,
                detail=f"Upstream error: HTTP {response.status_code}"
            )
        
        data = response.json()
        
        if not data.get("choices") or len(data["choices"]) == 0:
            raise HTTPException(
                status_code=502,
                detail="Upstream returned empty choices"
            )
        
        choice = data["choices"][0]
        content = choice.get("message", {}).get("content", "")
        
        return HeavyChatResponse(
            content=content,
            model=data.get("model", profile.id),
            tokens={
                "prompt": data.get("usage", {}).get("prompt_tokens", 0),
                "completion": data.get("usage", {}).get("completion_tokens", 0),
                "total": data.get("usage", {}).get("total_tokens", 0)
            },
            context_trimmed=dropped_count > 0,
            messages_dropped=dropped_count,
        )
    
    except httpx2.TimeoutException:
        logger.warning("Upstream timeout")
        raise HTTPException(status_code=504, detail="Upstream timeout") from None
    
    except httpx2.ConnectError as e:
        logger.warning(f"Upstream connection error: {e}")
        raise HTTPException(status_code=502, detail="Upstream connection failed") from e
    
    except HTTPException:
        raise
    
    except Exception as e:
        logger.exception("Unexpected error in chat")
        raise HTTPException(status_code=502, detail=f"Upstream error: {type(e).__name__}") from e
