"""
Health polling and warmup — stateless functions for RuntimeManager.
"""

import asyncio
import logging
from typing import Callable, Literal, Optional

import httpx2

from . import _cold
from ._observation import PresenceState, observe_runtime

logger = logging.getLogger(__name__)


# The complete verdict domain of `health_poll`, declared once and shared by every
# hop that carries it. This module is the producer, so it owns the domain.
#
# `Literal`, not `Enum` (TRB round C): the values stay ordinary `str` objects, so
# every existing `== "READY"` comparison keeps working byte-identically. A plain
# `Enum` would make those comparisons silently False -- which is BL-143's failure
# mode, reintroduced by the repair meant to prevent it.
HealthVerdict = Literal["READY", "TIMEOUT", "CANCELLED", "CONTAINER_EXITED"]


async def is_container_running(
    agent_url: str,
    container_name: str,
    timeout: float = 10.0,
) -> bool | None:
    """
    Alive-Guard: is the workload still there while its health poll fails?

    Returns:
        True  — ALIVE (coldstart, keep waiting)
        False — ABSENT, proven gone (abort immediately)
        None  — INDETERMINATE (keep polling)

    Reads the typed observation rather than the Agent's boolean
    /running probe, because that probe answers `running: false` when its own
    inspect times out — an observation failure that would abort a healthy
    coldstart as CONTAINER_EXITED. observe_runtime turns every failure
    (transport, timeout, HTTP, malformed body) into INDETERMINATE, never ABSENT.

    Not a reconciliation observer: it drops the incarnation identity, so a
    workload recreated between two polls reads as one uninterrupted run.
    Reconcilers use _observation.observe_runtime directly.
    """
    observation = await observe_runtime(agent_url, container_name, timeout=timeout)
    if observation.presence is PresenceState.ALIVE:
        return True
    if observation.presence is PresenceState.ABSENT:
        return False
    logger.debug(
        "Alive-Guard: presence indeterminate for %s: %s",
        container_name, observation.physical_evidence.diagnostic,
    )
    return None


async def _discover(client, profile, deadline):
    models = f"{profile.endpoint}/v1/models"
    for url in dict.fromkeys((profile.health_url or models, models)):
        try:
            async with asyncio.timeout(min(5, _cold.remaining(deadline))):
                response = await client.get(url)
        except (TimeoutError, httpx2.TimeoutException, httpx2.NetworkError, httpx2.RemoteProtocolError):
            return False
        if response.status_code in (408, 429, 500, 502, 503, 504):
            return False
        if response.status_code != 200:
            raise _cold.Failure("Model endpoint refused discovery")
        if url == models:
            try:
                items = response.json()["data"]
                if isinstance(items, list) and any(item["id"] == profile.model_name for item in items):
                    continue
            except (ValueError, KeyError, TypeError):
                pass
            raise _cold.Failure("Served model mismatch")
    return True


async def health_poll(
    health_url: str,
    container_name: str,
    agent_url: str,
    backoff: list[int],
    timeout: int,
    cancel_fn: Callable[[], bool],
    progress_fn: Optional[Callable[[int, int, int], None]] = None,
    cold=None,
    attached=None,
) -> tuple[HealthVerdict, int, int]:
    """
    Poll health endpoint with backoff intervals.

    Checks cancel_fn() between attempts.
    Alive-Guard: checks container liveness after each failed HTTP poll.

    Returns:
        Tuple of (result, attempted, max_attempts) where result is one of:
        "READY" — health check passed
        "TIMEOUT" — all checks exhausted
        "CANCELLED" — cancel_fn returned True
        "CONTAINER_EXITED" — container died during startup
    """
    if cold:
        profile, verify, deadline = cold
        attempt = 0
        async with httpx2.AsyncClient(timeout=5, trust_env=False) as client:
            while not cancel_fn():
                if not await verify():
                    return "CONTAINER_EXITED", attempt, 0
                attempt += 1
                if progress_fn:
                    progress_fn(attempt, 0, int(_cold.remaining(deadline)))
                if await _discover(client, profile, deadline):
                    return "READY", attempt, 0
                if not await verify():
                    return "CONTAINER_EXITED", attempt, 0
                await _cold.backoff(backoff, attempt - 1, deadline)
        return "CANCELLED", attempt, 0
    max_attempts = len(backoff)
    attempted = 0
    last_error = None

    start_time = asyncio.get_event_loop().time()

    for i, wait_sec in enumerate(backoff):
        if cancel_fn():
            logger.info("Health poll cancelled")
            return "CANCELLED", i, max_attempts

        attempted = i + 1

        elapsed = asyncio.get_event_loop().time() - start_time
        remaining = max(0, int(timeout - elapsed))

        if progress_fn:
            progress_fn(attempted, max_attempts, remaining)

        if elapsed >= timeout:
            logger.warning("Health check hard timeout after %.0fs", elapsed)
            return "TIMEOUT", attempted, max_attempts

        await asyncio.sleep(wait_sec)

        logger.info(
            "[Health] Attempt %d/%d URL=%s timeout=5s",
            i + 1, len(backoff), health_url,
        )
        try:
            async with httpx2.AsyncClient(timeout=5.0, trust_env=False) as client:
                if attached is None:
                    response = await client.get(health_url)
                    healthy = response.status_code == 200
                    last_error = f"HTTP {response.status_code}"
                else:
                    healthy = await _discover(client, attached, start_time + timeout)
                    last_error = "model discovery unavailable"
                if healthy:
                    logger.info("Health check passed after %d attempts", i + 1)
                    return "READY", attempted, max_attempts
        except _cold.Failure:
            raise
        except httpx2.TimeoutException:
            last_error = "timeout"
            logger.info("Health check %d: timeout", i + 1)
        except httpx2.ConnectError as e:
            last_error = f"ConnectError: {e}"
            logger.info("Health check %d: ConnectError: %s", i + 1, e)
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            logger.warning("[Health] Attempt %d failed: %s", i + 1, last_error)

        alive = await is_container_running(agent_url, container_name)
        if alive is False:
            logger.warning(
                "Alive-Guard: container %s exited during startup",
                container_name,
            )
            return "CONTAINER_EXITED", attempted, max_attempts
        # alive is True → coldstart, keep waiting
        # alive is None → Agent2 failed, keep waiting (conservative)

    logger.warning(
        "Health check failed after %d attempts. Last error: %s",
        len(backoff), last_error,
    )
    return "TIMEOUT", attempted, max_attempts


async def warmup(
    endpoint: str,
    model_name: str,
    prompt: str,
    max_tokens: int,
    timeout_sec: int,
    cold=False,
) -> bool:
    """
    Send warmup request to verify model is truly ready.

    Uses OpenAI-compatible chat endpoint.
    """
    try:
        async with httpx2.AsyncClient(timeout=timeout_sec, **({"trust_env": False} if cold else {})) as client:
            response = await client.post(
                f"{endpoint}/v1/chat/completions",
                json={
                    "model": model_name,
                    "messages": [
                        {"role": "user", "content": prompt}
                    ],
                    "max_tokens": max_tokens,
                    "temperature": 0.0,
                },
            )

            if response.status_code == 200:
                data = response.json()
                if cold and data.get("model", model_name) != model_name:
                    raise _cold.Failure("Warmup response model mismatch")
                if data.get("choices") and len(data["choices"]) > 0:
                    choice = data["choices"][0]
                    msg = choice.get("message", {})
                    # Warmup is a vital sign, not a quality check.
                    # Reasoning models may return reasoning_content: ""
                    # (empty string, NOT None) — that's still a live model.
                    # Use 'is not None' instead of truthy check because
                    # "" is falsy in Python but means "model responded".
                    has_content = msg.get("content") is not None
                    has_reasoning = (
                        msg.get("reasoning_content") is not None
                        or msg.get("reasoning") is not None
                    )
                    if has_content or has_reasoning:
                        logger.info(
                            "Warmup successful (content=%s, reasoning_content=%s, reasoning=%s)",
                            type(msg.get("content")).__name__,
                            type(msg.get("reasoning_content")).__name__,
                            type(msg.get("reasoning")).__name__,
                        )
                        return True
                    logger.debug("Warmup response keys: %s", list(msg.keys()))
                    logger.debug(
                        "Warmup message values: content=%r, reasoning_content=%r, reasoning=%r",
                        msg.get("content"), msg.get("reasoning_content"), msg.get("reasoning"),
                    )

            logger.warning("Warmup failed: HTTP %d", response.status_code)
            return False

    except _cold.Failure:
        raise
    except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout) as exc:
        if cold:
            raise _cold.NotSent from exc
        return False
    except httpx2.TimeoutException:
        logger.warning("Warmup timed out")
        return False
    except Exception as e:
        logger.warning("Warmup exception: %s: %s", type(e).__name__, e)
        return False
