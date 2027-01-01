"""FastAPI routes for Heavy Slot runtime control: profile listing, status,
load/stop and chat proxy.
"""

import asyncio
import json
import logging
import re
from typing import Optional

import httpx2
from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute

from ..config.runtimes_schema import (
    ControlState,
    HeavyChatRequest,
    HeavyChatResponse,
    HeavyLoadRequest,
)
from ..core import _long_chat
from ..core._trial import Instance, Message, Selection, TrialControl
from ..core.deploy_state import (
    deploy_refusal_payload,
    deploy_refusal_text,
)
from ..core.runtime_manager import OperationInProgress, RuntimeManager
from ..dtos.ui import (
    HeavyLoadResponse,
    HeavyProfileResponse,
    HeavyProfilesResponse,
    HeavyRefreshResponse,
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

# resolve-preview degraded code for the Agent's "no Spec for this profile"
# answer (F157-06). Distinct from AGENT_ERROR, which stays every other Agent
# HTTP error.
AGENT_SPEC_NOT_FOUND = "AGENT_SPEC_NOT_FOUND"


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

class _ChatRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()
        if self.endpoint.__name__ not in {"chat", "trial_chat"}:
            return handle

        async def bounded(request: Request):
            chunks = bytearray()
            async for chunk in request.stream():
                if len(chunks) + len(chunk) > _long_chat.LIMIT:
                    raise HTTPException(413, "Chat exceeds 4 MiB")
                chunks.extend(chunk)
            request._body = bytes(chunks)
            return await handle(request)

        return bounded


router = APIRouter(route_class=_ChatRoute, prefix="/api/heavy", tags=["heavy"])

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
            worker_capable=p.worker_capable,
        ))
    
    return HeavyProfilesResponse(profiles=profiles)


# =============================================================================
# GET /api/heavy/status
# =============================================================================

def _trial():
    control = _get_manager().trial
    if control is None:
        raise HTTPException(503, "Trial control unavailable")
    return control


@router.get("/trial", include_in_schema=False)
async def trial_status():
    from fastapi.responses import JSONResponse

    try:
        from fastapi.encoders import jsonable_encoder

        return JSONResponse(jsonable_encoder(await _trial().status()), headers={"Cache-Control": "no-store"})
    except Exception:
        raise HTTPException(503, "Trial evidence unavailable") from None


@router.post("/trial/start", status_code=202, include_in_schema=False)
async def trial_start(selection: Selection):
    try:
        return _trial().begin(selection)
    except ValueError:
        raise HTTPException(409, "Trial start unavailable") from None


@router.post("/trial/cancel/{operation}", include_in_schema=False)
async def trial_cancel(operation: str):
    trial = _trial()
    if trial.pending != operation:
        raise HTTPException(409, "Trial operation changed")
    trial.cancelled = True
    trial.cancel_signal.set()
    return {"pending": operation}


async def _exclusive_trial(action):
    try:
        return await _get_manager()._run_exclusive("Trial", action)
    except (ValueError, OperationInProgress):
        raise HTTPException(409, "Trial binding or availability changed. Refresh required.") from None
    except Exception:
        raise HTTPException(424, "Trial outcome unknown. Refresh required.") from None


@router.post("/trial/stop", include_in_schema=False)
async def trial_stop(instance: Instance):
    manager = _get_manager()
    trial = _trial()
    try:
        interrupted = await _long_chat.interrupt(manager, instance.chat_target())
    except (ValueError, TimeoutError):
        raise HTTPException(409, "Trial stop handoff unverified") from None
    if manager is not _get_manager() or trial is not manager.trial:
        raise HTTPException(409, "Trial control changed")
    return await _exclusive_trial(lambda: trial.stop(instance, interrupted=interrupted))


@router.post("/trial/chat", include_in_schema=False)
async def trial_chat(message: Message):
    if _long_chat.extended([m.model_dump() for m in message.messages]):
        detail = _trial().verified or {}
        if (detail.get("runtime") != "vllm" or detail.get("_protection") != "d10"
                or detail.get("_context", 0) < 262144):
            raise HTTPException(422, "Long Trial unavailable")
    return await _exclusive_trial(lambda: _trial().chat(message))


@router.get("/status", response_model=RuntimeStatusUiDTO)
async def get_status():
    """
    Get current Heavy Slot status.

    Returns the lifecycle axis (state, active profile, timing, health check
    progress) and, since BL-143 AP-3, the control axis: control_state,
    readiness, instance_id and the three ``can_*`` command flags.

    Response model is the published ``RuntimeStatusUiDTO`` mediator; the field
    set is pinned by the mirror test in ``test_dtos_ui.py``. The handler stays
    a pure projection — ``get_status()`` is the single producer, and no control
    fact is computed here.
    """
    manager = _get_manager()
    status = manager.get_status()

    return RuntimeStatusUiDTO(**status)


# =============================================================================
# POST /api/heavy/load
# =============================================================================

def _control_state_value(state) -> str:
    """Render a control state whether it arrives as the enum or as its value.

    `get_control_state()` answers the enum on RuntimeManager; the module-DI
    seam admits stand-ins that mirror `get_status()`, where the same fact is
    already a string. Normalising here keeps the refusal message identical
    either way instead of printing `ControlState.UNRESOLVED` for one of them.
    """
    return getattr(state, "value", state)


def _start_block_detail(manager) -> str:
    """Name the fact behind `can_start() is False`, for the 409 body.

    `can_start()` is a bare predicate: the UI renders it, but an API refusal
    has to say WHY, or the caller is no better off than with the silent 202
    this check replaces. Read in the same clause order `can_start()` itself
    uses — control state, then attachment, then an operation in flight — so
    the message and the verdict can never disagree about which fact blocks.

    Total by construction: a message builder must never be the thing that
    turns a refusal into a 500.
    """
    control_state = _control_state_value(manager.get_control_state())
    if control_state != ControlState.CONTROLLED.value:
        return (
            f"Scope is {control_state}, not CONTROLLED - "
            "refresh before starting a runtime"
        )

    attached = manager.get_attached_profile_id()
    if attached is not None:
        return (
            f"{attached} is already attached - stop it, or refresh, before "
            "starting another runtime"
        )

    if manager.is_operation_in_progress():
        return "Another operation in progress"

    return "Start is not available right now"


def _deploy_refusal_detail(profile_id: str, verdict) -> dict:
    """The 409 body for a deploy refusal.

    A dict rather than a string, so the reason is READABLE WITHOUT PARSING
    TEXT — the shape `/api/heavy/chat` already uses for its 503. The three
    older refusals on this endpoint keep their plain-string details verbatim:
    a caller written against them must not have to change because a new
    refusal was added beside them.

    `message` is the same sentence the task result carries, and the typed
    fields are the same `deploy_refusal_payload` the task result carries, so
    the two paths are indistinguishable to a client that reads either.
    """
    return {
        "error": "deploy_state_refused",
        "profile_id": profile_id,
        "message": deploy_refusal_text(profile_id, verdict),
        **deploy_refusal_payload(verdict),
    }


@router.post("/load", status_code=202, response_model=HeavyLoadResponse)
async def load_profile(request: HeavyLoadRequest):
    """
    Load a Heavy profile.

    Returns 202 Accepted immediately. Poll /status for progress.

    Errors:
    - 400: Profile not found
    - 409: the start was refused. The detail names the blocking fact.
    """
    manager = _get_manager()

    if isinstance(getattr(manager, "trial", None), TrialControl) and manager.trial.window is not None:
        raise HTTPException(409, "Trial window active")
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

    # Enforce the truth this same API publishes: when `/status` says
    # can_start:false, `/load` refuses here instead of answering 202 and
    # letting the task refuse in a log line nobody reads (an attached READY
    # runtime would otherwise get 202 Accepted with the container untouched).
    # `start_refusal` above does not cover attachment. Consulted BEFORE
    # try_begin_load so a refusal schedules nothing and changes no state.
    if not manager.can_start():
        detail = _start_block_detail(manager)
        logger.info("Load refused (can_start is false): %s", detail)
        raise HTTPException(status_code=409, detail=detail)

    # Deploy pre-flight. Placed with the other refusals and
    # BEFORE try_begin_load, so a refusal schedules nothing and changes no
    # state — the same discipline the can_start check above follows.
    #
    # This does NOT replace the gate inside the task, and the task's gate does
    # not make this redundant. Without this one, `/load` would answer 202 and
    # the task would decline "in a log line nobody reads" (WO-7d M1, the
    # failure this endpoint already carries a comment about). Without the
    # one in the task, the state could change in the moment between them —
    # the device is shared and a deploy can land mid-request.
    try:
        verdict = await manager.deploy_refusal(request.profile_id)
    except LookupError as e:
        # The row vanished between start_refusal and here: still the 400 an
        # unknown profile has always produced.
        raise HTTPException(status_code=400, detail=str(e)) from e

    if verdict is not None:
        detail = _deploy_refusal_detail(request.profile_id, verdict)
        logger.info("Load refused (deploy state): %s", detail["message"])
        raise HTTPException(status_code=409, detail=detail)

    refusal = await manager.device_start_refusal(request.profile_id)
    if refusal or not manager.can_start():
        raise HTTPException(status_code=409, detail=refusal or _start_block_detail(manager))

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

    if isinstance(getattr(manager, "_chat", None), _long_chat.Episode):
        identity = manager.get_instance_id()
        profile = manager.get_active_profile()
        try:
            if not profile or not identity:
                raise ValueError
            await _long_chat.interrupt(manager, ("heavy", profile.id, identity))
            if identity != manager.get_instance_id() or profile != manager.get_active_profile():
                raise ValueError
        except (ValueError, TimeoutError):
            raise HTTPException(409, "Heavy stop handoff unverified") from None
    result = await manager.stop(cancel=True)

    if not result["ok"]:
        logger.info("Stop refused: %s", result["reason"])
        raise HTTPException(status_code=409, detail=result["reason"])

    logger.info(
        "Stop completed: was_running=%s, was_cancelled=%s, reason=%s",
        result["was_running"], result["was_cancelled"], result["reason"],
    )

    # Field-by-field, and `reason` now among them: AP-3 published it on the
    # response contract, because an ok-but-unverified stop is precisely the
    # outcome an operator must be told about rather than left to infer.
    return HeavyStopResponse(
        ok=result["ok"],
        was_running=result["was_running"],
        was_cancelled=result["was_cancelled"],
        reason=result["reason"],
    )


# =============================================================================
# POST /api/heavy/refresh
# =============================================================================

# `HeavyRefreshResponse` now lives in `dtos/ui/runtime.py`: the
# control facts it carries became UI contract when `/status` began publishing
# the same axis, and the published UI contract has one home.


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

    Degraded error codes (`errors[0].code`):
    - AGENT_DOWN: the Agent could not be reached
    - AGENT_SPEC_NOT_FOUND: the Agent answered that the device holds no Spec
      for this profile (F157-06)
    - AGENT_ERROR: any other Agent HTTP error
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
    elif result.spec_missing:
        # F157-06: the Agent answered, and its answer is "no Spec here" --
        # a deploy-state fact, not an Agent fault. Same `agent_error` status
        # (the UI renders the message, not the code), its own code.
        return HeavyResolvePreviewResponse.degraded(
            status="agent_error", code=AGENT_SPEC_NOT_FOUND, message=result.error,
        )
    else:
        return HeavyResolvePreviewResponse.degraded(
            status="agent_error", code="AGENT_ERROR", message=result.error,
        )


# =============================================================================
# POST /api/heavy/chat
# =============================================================================

async def _extended(manager, profile, request, context, output, expected, correlation):
    from os_organism.EC.registry.launch_schema import profile_revision

    identity = manager.get_instance_id()
    if (not identity or profile.runtime != "vllm" or context < 262144 or not 1 <= output <= 16384
            or not 1 <= len(request.messages) <= 50 or expected and expected != profile.id
            or any(set(m) != {"role", "content"} or m["role"] not in ("user", "assistant", "system")
                   or not isinstance(m["content"], str) for m in request.messages)):
        raise ValueError
    revision = profile_revision(manager._read_row(profile.id))
    reference = dict(profile_revision=revision)
    verify, _ = manager._readiness_checks(profile, reference, True)
    payload = dict(model=profile.model_name, messages=request.messages, max_tokens=output,
                   temperature=request.effective_temperature(profile.default_temperature))
    body = _long_chat.encode(payload)

    async def post(client, path, raw, timeout, cap):
        if not await verify() or manager.get_active_profile() != profile or manager._host_exiting:
            raise ValueError
        async with asyncio.timeout(timeout):
            async with client.stream("POST", profile.endpoint + path, content=raw,
                                     headers={"Content-Type": "application/json"}) as response:
                response.raise_for_status()
                result = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(result) + len(chunk) > cap:
                        raise ValueError
                    result.extend(chunk)
        return json.loads(result)

    with _long_chat.track(manager, ("heavy", profile.id, identity)) as episode:
        episode.evidence.update(generation=revision)
        if correlation and re.fullmatch("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", correlation):
            episode.evidence.update(request=correlation)
        async with httpx2.AsyncClient(timeout=httpx2.Timeout(_long_chat.INFERENCE, connect=120),
                                      trust_env=False) as client:
            count = await post(client, "/tokenize", _long_chat.encode(_long_chat.tokenizer(payload)),
                               45, _long_chat.LIMIT)
            episode.budget(count, context, output)
            data = await post(client, "/v1/chat/completions", body, _long_chat.INFERENCE, 1048576)
        if not await verify() or manager.get_active_profile() != profile or manager._host_exiting:
            raise ValueError
        content = episode.complete(data, profile.model_name)
        return HeavyChatResponse(content=content, model=profile.model_name,
                                 tokens=dict(zip(("prompt", "completion", "total"), episode.evidence["usage"], strict=True)),
                                 context_trimmed=False, messages_dropped=0)


@router.post("/chat", response_model=HeavyChatResponse)
async def chat(request: HeavyChatRequest, http: Request = None):
    """
    Chat with Heavy runtime.
    
    Errors:
    - 503: Heavy runtime not ready (not in READY state)
    - 502: Upstream error (non-200 response)
    - 504: Upstream timeout
    """
    manager = _get_manager()
    if isinstance(getattr(manager, "trial", None), TrialControl) and manager.trial.window is not None:
        raise HTTPException(409, "Trial window active")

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
    # Sent value > profile `default_max_tokens` > fallback, resolved once: the
    # context-fit budget below and the runtime call use the same number.
    max_tokens = request.effective_max_tokens(profile.default_max_tokens)
    logger.debug(f"Truncation budget: effective_max_seq={effective_max_seq}, max_tokens={max_tokens}")
    if _long_chat.extended(request.messages):
        expected = http.headers.get("X-Os-Profile") if http else None
        try:
            return await manager._run_exclusive("Heavy chat", lambda: _extended(
                manager, profile, request, effective_max_seq, max_tokens, expected,
                http.headers.get("X-Correlation-Id") if http else None))
        except (TimeoutError, httpx2.TimeoutException):
            raise HTTPException(504, "Heavy chat timeout") from None
        except Exception:
            raise HTTPException(409, "Long Heavy chat unverified") from None
    truncated_messages, dropped_count = _truncate_messages(
        messages=request.messages,
        max_seq_len=effective_max_seq,
        max_tokens=max_tokens,
    )
    
    try:
        async with httpx2.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{profile.endpoint}/v1/chat/completions",
                json={
                    "model": profile.model_name,
                    "messages": truncated_messages,
                    "temperature": request.effective_temperature(
                        profile.default_temperature
                    ),
                    "max_tokens": max_tokens
                }
            )
        
        if response.status_code != 200:
            logger.warning("Upstream returned HTTP %s", response.status_code)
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
        # `or ""`, not a `.get` default: the key is PRESENT and null whenever a
        # reasoning-parser profile hits max_tokens inside its reasoning block,
        # so the default never fires and `HeavyChatResponse.content: str` used
        # to reject its own payload -- a 502 for an upstream that answered 200.
        # Observed live on both qwen3 profiles.
        content = choice.get("message", {}).get("content") or ""
        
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
