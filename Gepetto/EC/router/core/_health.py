# ---
# Header_Standard: "V1.4"
# Title: "Health Polling and Warmup Helpers for RuntimeManager"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Core.Health"
# FilePath: "Gepetto/EC/router/core/_health.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Stateless health polling and warmup functions extracted from RuntimeManager.
#   is_container_running: Agent2 alive-guard check (boolean compatibility probe,
#   not a BL-143 reconciliation observer — see core/_observation.py).
#   health_poll: Backoff-based health endpoint polling with alive-guard.
#   warmup: OpenAI-compatible warmup request to verify model readiness.
# DocID: "health-helpers-001"
# Visibility: "Visible"
# Calls:
#   - "Agent2 HTTP API (/runtime/container/*/running)"
#   - "LLM endpoint (/v1/chat/completions)"
# DependsOn:
#   - "pip:httpx2"
# ---

"""
Health polling and warmup — stateless functions for RuntimeManager.
"""

import asyncio
import logging
from typing import Callable, Literal, Optional

import httpx2

from ._agent_helpers import agent_get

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
    Check via Agent2 HTTP whether a Docker container is still running.

    Used by Alive-Guard to detect early container exits during health polling,
    and by S2 bootstrap stale-cleanup. Conservative: returns None on any error
    (caller keeps polling / leaves state untouched). Bootstrap callers may pass
    a shorter timeout to keep startup snappy.

    Returns:
        True  — container running (coldstart OK, keep waiting)
        False — container exited or removed (crash, abort immediately)
        None  — check failed (Agent2 error, keep polling)

    NOT a BL-143 reconciliation observer. Its three values line up exactly with
    presence (True/False/None <-> ALIVE/ABSENT/INDETERMINATE), but it carries no
    incarnation identity, so it cannot tell a container apart from its
    replacement: a workload that crashed and was restarted between two polls
    reads as one uninterrupted run. Reconcilers use
    _observation.observe_runtime; this stays as-is for the alive-guard below
    and the bootstrap/service callers, whose semantics must not shift.
    """
    try:
        result = await agent_get(
            agent_url,
            f"/runtime/container/{container_name}/running",
            timeout=timeout,
        )
        running = result.get("running")
        if running is True:
            return True
        if running is False:
            return False
        logger.debug("Alive-Guard: unexpected response: %s", result)
        return None
    except httpx2.HTTPError as e:
        logger.debug("Alive-Guard: Agent2 check failed (non-fatal): %s", e)
        return None
    except Exception as e:
        logger.debug("Alive-Guard: unexpected error (non-fatal): %s", e)
        return None


async def health_poll(
    health_url: str,
    container_name: str,
    agent_url: str,
    backoff: list[int],
    timeout: int,
    cancel_fn: Callable[[], bool],
    progress_fn: Optional[Callable[[int, int, int], None]] = None,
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
                response = await client.get(health_url)
                if response.status_code == 200:
                    logger.info("Health check passed after %d attempts", i + 1)
                    return "READY", attempted, max_attempts
                else:
                    last_error = f"HTTP {response.status_code}"
                    logger.info("Health check %d: HTTP %d", i + 1, response.status_code)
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
) -> bool:
    """
    Send warmup request to verify model is truly ready.

    Uses OpenAI-compatible chat endpoint.
    """
    try:
        async with httpx2.AsyncClient(timeout=timeout_sec) as client:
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

    except httpx2.TimeoutException:
        logger.warning("Warmup timed out")
        return False
    except Exception as e:
        logger.warning("Warmup exception: %s: %s", type(e).__name__, e)
        return False
