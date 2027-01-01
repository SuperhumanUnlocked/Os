"""FastAPI routes for the Ollama runtime: model listing and chat."""

import logging
from typing import Optional

import httpx2
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from os_organism.EC.registry.ollama_desired_state_store import (
    OLLAMA_RUNTIME_ID,
    OllamaDesiredStateStore,
)

from ..config.runtimes_schema import RuntimesConfig
from ..core.runtime_manager import OperationInProgress
from ..dtos.ui import (
    DesiredStateWarning,
    OllamaDaemonStartResponse,
    OllamaDaemonStatusResponse,
    OllamaDaemonStopResponse,
    OllamaModelResponse,
    OllamaModelsResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ollama", tags=["ollama"])

_config: Optional[RuntimesConfig] = None
_desired_state_store: Optional[OllamaDesiredStateStore] = None


def set_config(config: RuntimesConfig) -> None:
    """Inject RuntimesConfig; called from service.py at startup."""
    global _config
    _config = config
    logger.info("Config injected into Ollama API")


def set_ollama_desired_state_store(store: OllamaDesiredStateStore) -> None:
    """Inject the desired-state accessor; called from service.py at startup."""
    global _desired_state_store
    _desired_state_store = store
    logger.info("Desired-state store injected into Ollama API")


def _get_config() -> RuntimesConfig:
    if _config is None:
        raise HTTPException(
            status_code=503,
            detail="Ollama config not initialized"
        )
    return _config


def _get_desired_state_store() -> OllamaDesiredStateStore:
    if _desired_state_store is None:
        raise HTTPException(
            status_code=503,
            detail="Ollama desired-state store not initialized",
        )
    return _desired_state_store


class OllamaChatRequest(BaseModel):
    model: str = Field(..., description="Model ID to use")
    messages: list[dict] = Field(..., description="Chat messages")
    temperature: float = Field(default=0.7, description="Sampling temperature")
    max_tokens: int = Field(default=2048, description="Max tokens (ignored by Ollama, for compatibility)")


class OllamaChatResponse(BaseModel):
    content: str
    model: str
    tokens: dict


@router.get("/models", response_model=OllamaModelsResponse)
async def get_models(request: Request):
    """
    List installed Ollama models via Agent2.

    Proxies to Agent2 /runtime/ollama/models which queries Ollama /api/tags.
    Returns installed models with id (tag) and display name.
    """
    agent_url = _get_agent_url(request)
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{agent_url}/runtime/ollama/models")
            resp.raise_for_status()
        data = resp.json()
        raw_models = data.get("models", [])
        models = [
            OllamaModelResponse(
                id=m.get("name", m.get("model", "unknown")),
                display=m.get("name", m.get("model", "unknown"))
            )
            for m in raw_models
        ]
        return OllamaModelsResponse(models=models)
    except httpx2.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail="Agent2 error") from e
    except Exception as e:
        logger.warning(f"Failed to fetch Ollama models from Agent2: {e}")
        raise HTTPException(status_code=503, detail="Agent2 unreachable") from e


@router.post("/chat", response_model=OllamaChatResponse)
async def chat(request: OllamaChatRequest):
    """
    Chat with Ollama.
    
    Proxies to Ollama's /api/chat endpoint.
    
    Errors:
    - 502: Ollama not reachable or error
    - 504: Ollama timeout
    """
    from ..service import get_runtime_manager

    if getattr(getattr(get_runtime_manager(), "trial", None), "window", None) is not None:
        raise HTTPException(409, "Trial window active")

    config = _get_config()
    endpoint = config.runtimes.ollama.endpoint
    
    try:
        async with httpx2.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{endpoint}/api/chat",
                json={
                    "model": request.model,
                    "messages": request.messages,
                    "options": {
                        "temperature": request.temperature,
                        "num_predict": request.max_tokens,  # max_tokens → num_predict (Ollama API)
                    },
                    "stream": False
                }
            )
        
        if response.status_code != 200:
            logger.warning("Ollama returned HTTP %s", response.status_code)
            raise HTTPException(
                status_code=502,
                detail=f"Ollama error: HTTP {response.status_code}"
            )
        
        data = response.json()
        
        content = data.get("message", {}).get("content", "")
        
        return OllamaChatResponse(
            content=content,
            model=request.model,
            tokens={
                "prompt": data.get("prompt_eval_count", 0),
                "completion": data.get("eval_count", 0),
                "total": data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
            }
        )
    
    except httpx2.TimeoutException:
        logger.warning("Ollama timeout")
        raise HTTPException(status_code=504, detail="Ollama timeout") from None
    
    except httpx2.ConnectError as e:
        logger.warning(f"Ollama connection error: {e}")
        raise HTTPException(status_code=502, detail="Ollama not reachable") from e
    
    except HTTPException:
        raise
    
    except Exception as e:
        logger.exception("Unexpected error in Ollama chat")
        raise HTTPException(status_code=502, detail=f"Ollama error: {type(e).__name__}") from e


# Ollama lifecycle: Agent2 daemon proxy + S2-owned desired-state persistence.


def _get_agent_url(request: Request) -> str:
    url = getattr(request.app.state, "agent_url", None)
    if not url:
        raise HTTPException(
            status_code=503,
            detail="Agent URL not configured — cannot manage Ollama lifecycle",
        )
    return url


def _require_agent_success(resp: httpx2.Response) -> None:
    """Refuse an Agent2 action reply that does not confirm the action.

    Agent2 answers a failed systemctl action with HTTP 200 and
    `success: false`, so a passing status code is not a confirmation.
    """
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=502, detail={"code": "AGENT_MALFORMED_RESPONSE"}
        )
    if body.get("success") is not True:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "AGENT_ACTION_FAILED",
                "message": body.get("message")
                or "Agent reported failure without message",
            },
        )


@router.post("/start", response_model=OllamaDaemonStartResponse)
async def start_ollama(request: Request):
    """Start Ollama daemon via Agent2 (systemctl start ollama).

    Persists desired='running' and proxies the start to Agent2.
    """
    return await _service_action(request, _start_service, starting=True)


async def _service_action(request, action, *, starting=False):
    manager = getattr(request.app.state, "runtime_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Runtime control unavailable")

    async def dispatch():
        reason = await manager.service_refusal(_get_agent_url(request), starting=starting)
        if reason:
            raise HTTPException(status_code=409, detail=reason)
        return await action(request)

    try:
        return await manager.run_service_action(dispatch, starting=starting)
    except OperationInProgress as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _start_service(request):
    # Read-only admission precedes persistence. Persist before Agent start.
    # An unrecordable start must not run silently, or a
    # later probe-gate would read stale 'stopped' and mask the running daemon.
    # A persist success followed by an Agent2 failure is fine: 'running' stands,
    # which at worst yields a benign probe attempt (noise, never masking).
    store = _get_desired_state_store()
    try:
        store.write_desired_state(OLLAMA_RUNTIME_ID, "running")
    except Exception:
        logger.error(
            "Ollama start aborted: desired-state persist failed", exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail={
                "code": "desired_state_persist_failed",
                "message": "Could not persist desired state; start aborted.",
            },
        ) from None

    agent_url = _get_agent_url(request)
    try:
        async with httpx2.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{agent_url}/runtime/v2/ollama/start")
            resp.raise_for_status()
        _require_agent_success(resp)
        logger.info("Ollama daemon started via Agent2")
        return OllamaDaemonStartResponse(status="started")
    except httpx2.HTTPStatusError as e:
        logger.warning("Agent2 Ollama start failed: %s", e.response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Agent2 returned {e.response.status_code}",
        ) from e
    except httpx2.ConnectError:
        logger.warning("Agent2 unreachable for Ollama start")
        raise HTTPException(status_code=503, detail="Agent2 unreachable") from None
    except httpx2.TimeoutException:
        logger.warning("Agent2 timeout for Ollama start")
        raise HTTPException(status_code=504, detail="Agent2 timeout") from None


@router.post("/stop", response_model=OllamaDaemonStopResponse)
async def stop_ollama(request: Request):
    """Stop Ollama daemon via Agent2 (systemctl stop ollama).

    Proxies the stop to Agent2, then persists desired='stopped'.
    """
    return await _service_action(request, _stop_service)


async def _stop_service(request):
    # Masking-proof ordering (STOP): Agent2 must CONFIRM the stop first, THEN
    # persist desired='stopped'. A stop that never happened is never recorded.
    store = _get_desired_state_store()
    agent_url = _get_agent_url(request)
    try:
        async with httpx2.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{agent_url}/runtime/ollama/stop")
            resp.raise_for_status()
        _require_agent_success(resp)
    except httpx2.HTTPStatusError as e:
        logger.warning("Agent2 Ollama stop failed: %s", e.response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Agent2 returned {e.response.status_code}",
        ) from e
    except httpx2.ConnectError:
        logger.warning("Agent2 unreachable for Ollama stop")
        raise HTTPException(status_code=503, detail="Agent2 unreachable") from None
    except httpx2.TimeoutException:
        logger.warning("Agent2 timeout for Ollama stop")
        raise HTTPException(status_code=504, detail="Agent2 timeout") from None

    logger.info("Ollama daemon stopped via Agent2")

    # The daemon IS stopped. If persisting desired='stopped' fails we still
    # return 200 (the stop succeeded) but flag it: desired stays 'running',
    # which at worst yields a benign probe attempt — never masks a real down
    # state. Degrade to noise, never to masking.
    try:
        store.write_desired_state(OLLAMA_RUNTIME_ID, "stopped")
    except Exception:
        logger.error(
            "Ollama stopped but desired-state persist failed; "
            "desired stays 'running'",
            exc_info=True,
        )
        return OllamaDaemonStopResponse(
            status="stopped",
            desired_state_warning=DesiredStateWarning(
                code="desired_state_persist_failed"
            ),
        )

    return OllamaDaemonStopResponse(status="stopped")


@router.get("/status", response_model=OllamaDaemonStatusResponse)
async def ollama_status(request: Request):
    return await read_service_status(_get_agent_url(request))


async def read_service_status(agent_url: str) -> OllamaDaemonStatusResponse:
    try:
        async with httpx2.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{agent_url}/runtime/ollama/status")
            resp.raise_for_status()
        try:
            payload = resp.json()
            # is-active also reports transitions and failures as active=False.
            if payload["active"] is False and payload.get("status") != "inactive":
                raise ValueError("Ollama shutdown not confirmed")
            return OllamaDaemonStatusResponse.model_validate(
                {"active": payload["active"]}
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            logger.warning(
                "Agent2 ollama status response failed shape validation",
                exc_info=True,
            )
            raise HTTPException(
                status_code=502,
                detail={
                    "error": "invalid_agent_status_response",
                    "message": "Agent2 status response did not contain required boolean field 'active'.",
                },
            ) from None
    except httpx2.HTTPStatusError as e:
        logger.warning("Agent2 Ollama status failed: %s", e.response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Agent2 returned {e.response.status_code}",
        ) from e
    except httpx2.ConnectError:
        logger.warning("Agent2 unreachable for Ollama status")
        raise HTTPException(status_code=503, detail="Agent2 unreachable") from None
    except httpx2.TimeoutException:
        logger.warning("Agent2 timeout for Ollama status")
        raise HTTPException(status_code=504, detail="Agent2 timeout") from None

