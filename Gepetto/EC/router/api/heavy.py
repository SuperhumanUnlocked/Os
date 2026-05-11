"""
---
Header_Standard: "V1.4"
Title: "Heavy Slot API Endpoints"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.API.Heavy"
FilePath: "Gepetto/services/router/api/heavy.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  FastAPI routes for Heavy Slot runtime control. Provides endpoints for
  profile listing, status, load/stop operations, and chat proxy.
DocID: "api-heavy-2925-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Core.RuntimeManager"
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:httpx@0.25.0"
---

"""

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
import httpx

from ..config.runtimes_schema import (
    HeavyChatRequest,
    HeavyChatResponse,
    HeavyLoadRequest,
    HeavyState,
)
from ..dtos.ui import (
    HeavyLoadResponse,
    HeavyProfileResponse,
    HeavyProfilesResponse,
    HeavyStopResponse,
    RuntimeStatusUiDTO,
)
from ..core.runtime_manager import RuntimeManager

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
    """
    Truncate message history to fit within context window.
    
    Algorithm:
    1. System message (role="system") is ALWAYS kept
    2. Last message (current user input) is ALWAYS kept
    3. Remaining messages are added from newest to oldest until budget exhausted
    4. Dropped messages are counted for UI warning
    
    Args:
        messages: Full chat history
        max_seq_len: Effective context window size in tokens
        max_tokens: Completion reserve (tokens reserved for generation)
    
    Returns:
        (truncated_messages, dropped_count)
    """
    if not messages:
        return messages, 0
    
    budget = max_seq_len - max_tokens - _TRUNCATION_SAFETY_MARGIN
    if budget <= 0:
        # Degenerate case: just keep last message
        return [messages[-1]], max(0, len(messages) - 1)
    
    # Separate system message, last message, and middle messages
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
    
    # Calculate mandatory token costs
    used = 0
    for msg in system_msgs:
        used += _estimate_tokens(msg.get("content"))
    if last_msg:
        used += _estimate_tokens(last_msg.get("content"))
    
    # If mandatory messages already exceed budget, return them anyway
    # (the LLM will likely error, but at least we tried)
    if used >= budget:
        result = system_msgs + ([last_msg] if last_msg else [])
        return result, len(middle_msgs)
    
    # Fill from newest to oldest
    remaining_budget = budget - used
    kept_middle = []
    
    for msg in reversed(middle_msgs):
        cost = _estimate_tokens(msg.get("content"))
        if cost <= remaining_budget:
            kept_middle.append(msg)
            remaining_budget -= cost
        else:
            break  # Stop at first message that doesn't fit
    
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

# Router instance - will be configured with RuntimeManager via set_runtime_manager()
router = APIRouter(prefix="/api/heavy", tags=["heavy"])

# RuntimeManager reference (set via dependency injection at startup)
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
    """
    List all available Heavy profiles.
    
    Returns list of profiles with id, runtime, display name, and capabilities.
    """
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

    BL-051 AP-7 7-γ: response model switched from legacy
    ``HeavyStatusResponse`` to the published ``RuntimeStatusUiDTO``
    mediator. Field set is identical (pinned by mirror test in
    ``test_dtos_ui.py``); the swap is a pure type change.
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
    
    # Validate and check availability
    try:
        can_load = manager.try_begin_load(request.profile_id)
    except ValueError as e:
        # Profile not found
        raise HTTPException(status_code=400, detail=str(e))
    
    if not can_load:
        # Operation in progress
        raise HTTPException(
            status_code=409,
            detail="Another operation in progress"
        )
    
    # Create and register background task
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
    Stop current Heavy profile.
    
    If load is in progress, cancels it first.
    Always returns 200 (idempotent).
    """
    manager = _get_manager()
    
    result = await manager.stop(cancel=True)
    
    logger.info(f"Stop completed: was_running={result['was_running']}, was_cancelled={result['was_cancelled']}")
    
    return HeavyStopResponse(**result)


# =============================================================================
# POST /api/heavy/resolve-preview
# =============================================================================

# BL-05Y AP-3a: no response_model — multi-shape agent pass-through.
# The shape of /resolve-preview depends on agent state (ok / agent_down /
# agent_error) with three distinct response variants. A typed contract for
# this endpoint is deferred to BL-064 (multi-shape response DTOs).
@router.post("/resolve-preview")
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
    
    # Normalize response for UI
    if result.ok:
        # Agent responded - return payload directly
        return result.payload
    elif result.agent_down:
        # Agent unreachable - return normalized degraded response
        return {
            "validated": False,
            "agent_down": True,
            "errors": [{"code": "AGENT_DOWN", "message": result.error}],
            "warnings": [],
            "effective_launch": None
        }
    else:
        # Agent error (404, 500, etc.)
        return {
            "validated": False,
            "agent_down": False,
            "errors": [{"code": "AGENT_ERROR", "message": result.error}],
            "warnings": [],
            "effective_launch": None
        }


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
    
    # Check if ready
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
    
    # Context truncation
    effective_max_seq = manager.get_effective_max_seq_len() or profile.max_seq_len
    logger.debug(f"Truncation budget: effective_max_seq={effective_max_seq}, max_tokens={request.max_tokens}")
    truncated_messages, dropped_count = _truncate_messages(
        messages=request.messages,
        max_seq_len=effective_max_seq,
        max_tokens=request.max_tokens,
    )
    
    # Proxy to upstream
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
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
        
        # Extract response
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
    
    except httpx.TimeoutException:
        logger.warning("Upstream timeout")
        raise HTTPException(status_code=504, detail="Upstream timeout")
    
    except httpx.ConnectError as e:
        logger.warning(f"Upstream connection error: {e}")
        raise HTTPException(status_code=502, detail="Upstream connection failed")
    
    except HTTPException:
        raise
    
    except Exception as e:
        logger.exception("Unexpected error in chat")
        raise HTTPException(status_code=502, detail=f"Upstream error: {type(e).__name__}")
