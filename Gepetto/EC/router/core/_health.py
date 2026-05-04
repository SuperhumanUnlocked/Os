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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Stateless health polling and warmup functions extracted from RuntimeManager.
#   is_container_running: Agent2 alive-guard check.
#   health_poll: Backoff-based health endpoint polling with alive-guard.
#   warmup: OpenAI-compatible warmup request to verify model readiness.
# DocID: "health-helpers-001"
# Visibility: "Visible"
# Calls:
#   - "Agent2 HTTP API (/runtime/container/*/running)"
#   - "LLM endpoint (/v1/chat/completions)"
# DependsOn:
#   - "pip:httpx@0.25.0"
# ---

"""
Health polling and warmup — stateless functions for RuntimeManager.

Extracted from runtime_manager.py during RuntimeManager Refactoring WP.
"""

import asyncio
import logging
from typing import Callable, Optional

import httpx

from ._agent_helpers import agent_get

logger = logging.getLogger(__name__)


# ============================================================================
# Container Alive-Guard
# ============================================================================

async def is_container_running(
    agent_url: str,
    container_name: str,
    timeout: float = 10.0,
) -> bool | None:
    """
    Check via Agent2 HTTP whether a Docker container is still running.

    Used by Alive-Guard to detect early container exits during health polling,
    and by S2 bootstrap stale-cleanup (BL-051 AP-7 7-ε, Concept §2.5).
    Conservative: returns None on any error (caller keeps polling / leaves
    state untouched).

    Args:
        agent_url: Agent2 base URL
        container_name: Docker container name
        timeout: HTTP timeout in seconds (default 10s; bootstrap callers
                 may override to a shorter budget to keep startup snappy)

    Returns:
        True  — container running (coldstart OK, keep waiting)
        False — container exited or removed (crash, abort immediately)
        None  — check failed (Agent2 error, keep polling)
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
    except httpx.HTTPError as e:
        logger.debug("Alive-Guard: Agent2 check failed (non-fatal): %s", e)
        return None
    except Exception as e:
        logger.debug("Alive-Guard: unexpected error (non-fatal): %s", e)
        return None


# ============================================================================
# Health Polling
# ============================================================================

async def health_poll(
    health_url: str,
    container_name: str,
    agent_url: str,
    backoff: list[int],
    timeout: int,
    cancel_fn: Callable[[], bool],
    progress_fn: Optional[Callable[[int, int, int], None]] = None,
) -> tuple[str, int, int]:
    """
    Poll health endpoint with backoff intervals.

    Checks cancel_fn() between attempts.
    Alive-Guard: checks container liveness after each failed HTTP poll.

    Args:
        health_url: URL to poll (e.g. "http://spark:8001/v1/models")
        container_name: Docker container name for alive-guard
        agent_url: Agent2 base URL for alive-guard
        backoff: List of wait intervals in seconds
        timeout: Hard timeout in seconds
        cancel_fn: Callable returning True if operation should be cancelled
        progress_fn: Optional callback(attempted, max, remaining_sec) for UI updates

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
        # Check cancel
        if cancel_fn():
            logger.info("Health poll cancelled")
            return "CANCELLED", i, max_attempts

        attempted = i + 1

        # Calculate remaining time
        elapsed = asyncio.get_event_loop().time() - start_time
        remaining = max(0, int(timeout - elapsed))

        # Progress callback
        if progress_fn:
            progress_fn(attempted, max_attempts, remaining)

        # Check hard timeout
        if elapsed >= timeout:
            logger.warning("Health check hard timeout after %.0fs", elapsed)
            return "TIMEOUT", attempted, max_attempts

        # Wait before check
        await asyncio.sleep(wait_sec)

        # Try health check
        logger.info(
            "[Health] Attempt %d/%d URL=%s timeout=5s",
            i + 1, len(backoff), health_url,
        )
        try:
            async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
                response = await client.get(health_url)
                if response.status_code == 200:
                    logger.info("Health check passed after %d attempts", i + 1)
                    return "READY", attempted, max_attempts
                else:
                    last_error = f"HTTP {response.status_code}"
                    logger.info("Health check %d: HTTP %d", i + 1, response.status_code)
        except httpx.TimeoutException:
            last_error = "timeout"
            logger.info("Health check %d: timeout", i + 1)
        except httpx.ConnectError as e:
            last_error = f"ConnectError: {e}"
            logger.info("Health check %d: ConnectError: %s", i + 1, e)
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            logger.warning("[Health] Attempt %d failed: %s", i + 1, last_error)

        # --- Alive-Guard: don't poll a dead container ---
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


# ============================================================================
# Warmup
# ============================================================================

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

    Args:
        endpoint: LLM API base URL (e.g. "http://spark:8001")
        model_name: Model name for API call
        prompt: Warmup prompt text
        max_tokens: Max tokens for warmup response
        timeout_sec: HTTP timeout in seconds

    Returns:
        True if warmup successful, False otherwise
    """
    try:
        async with httpx.AsyncClient(timeout=timeout_sec) as client:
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
                # Verify we got an actual response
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

    except httpx.TimeoutException:
        logger.warning("Warmup timed out")
        return False
    except Exception as e:
        logger.warning("Warmup exception: %s: %s", type(e).__name__, e)
        return False
