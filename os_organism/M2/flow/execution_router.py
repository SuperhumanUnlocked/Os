"""
Execution Router (AD-3.2, AD-3.8)

S0-based routing:
  D-1: Route on RuntimeInstance.worker_capable + worker_status
  D-2: Ollama runtime → always S2 chat (never a worker target)
  D-3: worker_capable=False → S2 chat
  D-4: worker_capable=True + worker_status='paused' → S2 chat
  D-5: worker_capable=True + S5 unavailable → error
  D-6: worker_capable=True + S5 online → S5 worker (assemble bundle)
  D-7: No running instance → error

Worker-governance fields (worker_status, default_max_tokens,
default_temperature, worker_context_limit) are read directly from the
RuntimeInstance columns.

Dynamic llm_endpoint is passed from Registry to S5 /run payload.

MUST NOT (AD-3.8):
  - Parse or rewrite task content
  - Inspect tool-call history
  - Perform preflight logic owned by S5
  - Apply semantic task classification
  - Manage worker loop state
  - Import any Python module from EC.workerbee
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx2

from os_organism.EC.registry.models import RuntimeInstance

from ..caller_gate import PRODUCTIVE_REFUSALS
from ..correlation_contract import (
    CorrelationContractError,
    CorrelationFormat,
)
from ..correlation_contract import (
    validate as validate_correlation,
)
from ..policy.governance_bundle import assemble_governance_bundle

logger = logging.getLogger(__name__)

S5_HEALTH_TIMEOUT = 5    # seconds
S5_RUN_TIMEOUT = 900     # seconds — safety net only, S5 self-terminates via max_turns/stagnation/context_limit
S2_FORWARD_TIMEOUT = 180  # seconds — must exceed S2 upstream timeout (120s)


# ============================================================================
# Routing Result
# ============================================================================


@dataclass(frozen=True)
class RoutingDecision:
    target: str           # "s5" | "s2" | "error"
    reason: str
    bundle: dict | None   # Governance bundle (only for S5)


# ============================================================================
# S5 Health Check (lightweight, not preflight)
# ============================================================================


async def check_s5_available(s5_base_url: str) -> bool:
    """Quick health check on S5. Returns True if reachable and healthy."""
    try:
        async with httpx2.AsyncClient(timeout=S5_HEALTH_TIMEOUT) as client:
            resp = await client.get(f"{s5_base_url}/health")
            return resp.status_code == 200
    except Exception:
        return False


# ============================================================================
# Routing Decision — S0-based
# ============================================================================


def decide_route(
    s0_instance: RuntimeInstance | None,
    worker_policy: dict,
    s5_online: bool,
    worker_tools: Callable[[], Sequence[str]],
) -> RoutingDecision:
    """
    S0-based routing (decision tree D-1..D-7 in module docstring).

    Worker-governance fields read directly from RuntimeInstance columns.
    ``worker_tools`` resolves the Worker client's tool projection from its
    grants; it is called once, only when the route is S5, so every task sees
    the grants as they are then (BL-165 AP-4, AC2b) and a chat route reads no
    governance. A projection that cannot be read fails the bundle closed,
    except a productive-authority refusal (`caller_gate.PRODUCTIVE_REFUSALS`):
    that is not a routing outcome, so it propagates unchanged to M2's 503
    handler and nothing is forwarded.
    """
    if s0_instance is None:
        return RoutingDecision(
            target="error",
            reason="no Heavy instance running on device",
            bundle=None,
        )

    if s0_instance.runtime == "ollama":
        return RoutingDecision(
            target="s2",
            reason=f"model '{s0_instance.model_id}' is Ollama → chat path (never a worker target)",
            bundle=None,
        )

    if not s0_instance.worker_capable:
        return RoutingDecision(
            target="s2",
            reason=f"model '{s0_instance.model_id}' has worker_capable=False → chat path",
            bundle=None,
        )

    if s0_instance.worker_status == "paused":
        return RoutingDecision(
            target="s2",
            reason=f"model '{s0_instance.model_id}' worker_status is 'paused' → chat path",
            bundle=None,
        )

    if not s5_online:
        return RoutingDecision(
            target="error",
            reason="worker_unavailable: S5 service not reachable",
            bundle=None,
        )

    try:
        tools = worker_tools()
    except PRODUCTIVE_REFUSALS:
        raise
    except Exception:
        logger.exception("Worker capability projection unavailable")
        bundle = None
    else:
        bundle = assemble_governance_bundle(
            s0_instance=s0_instance,
            worker_policy=worker_policy,
            worker_tools=tools,
        )
    if bundle is None:
        return RoutingDecision(
            target="error",
            reason=f"failed to assemble governance bundle for '{s0_instance.model_id}'",
            bundle=None,
        )

    return RoutingDecision(
        target="s5",
        reason="worker-authorized model, S5 available",
        bundle=bundle,
    )


# ============================================================================
# Forward to S5
# ============================================================================


def forward_to_s5(
    s5_base_url: str,
    task: str,
    model_id: str,
    correlation_id: str,
    bundle: dict,
    worker_instructions: dict | None = None,
    llm_endpoint: str | None = None,
) -> dict[str, Any]:
    """
    Forward task to S5 /run with governance bundle inline (AD-3.6)
    and bootstrap from worker instructions (AD-3.10).

    Bootstrap is a separate top-level key — not part of governance_bundle.
    governance_bundle = what's allowed. bootstrap = how to orient.

    llm_endpoint is passed from Registry via M². S5 uses it instead
    of its hardcoded vLLM URL. If None, S5 falls back to runtime.json default.

    Returns the S5 response dict (WorkerResult) or an error dict. Error dicts
    carry an explicit `error_category` (timeout | unreachable | upstream_error)
    set at the point the failure is caught; M2's handler maps it to the HTTP
    status, so the status is never reconstructed by parsing the error string.
    """
    payload: dict[str, Any] = {
        "task": task,
        "model_id": model_id,
        "correlation_id": correlation_id,
        "governance_bundle": bundle,
    }

    if worker_instructions:
        payload["bootstrap"] = {
            "system_prompt": worker_instructions.get("system_prompt"),
            "pre_task_context": worker_instructions.get("codebase_overview"),
        }

    if llm_endpoint:
        payload["llm_endpoint"] = llm_endpoint

    try:
        resp = httpx2.post(
            f"{s5_base_url}/run",
            json=payload,
            timeout=S5_RUN_TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                "error": "s5_error",
                "error_category": "upstream_error",
                "detail": f"S5 returned HTTP {resp.status_code}: {resp.text[:500]}",
            }
    except httpx2.TimeoutException:
        return {
            "error": "s5_timeout",
            "error_category": "timeout",
            "detail": f"S5 /run timed out after {S5_RUN_TIMEOUT}s",
        }
    except Exception as e:
        return {
            "error": "s5_unreachable",
            "error_category": "unreachable",
            "detail": str(e)[:500],
        }


# ============================================================================
# Response Normalization (IC-13)
# ============================================================================


def normalize_s2_response(
    raw: dict[str, Any],
    runtime: str,
    correlation_id: str,
) -> dict[str, Any]:
    """Normalize S2 response to unified M² schema (IC-13).

    Built from verified S2 response shapes:
      Heavy:  {content, model, tokens, context_trimmed?, messages_dropped?}
      Ollama: {content, model, tokens}

    Returns unified schema for UI consumption.
    Error responses (containing 'error' key) are passed through, stamped with the
    dispatched correlation (the original stays authoritative — no silent repair).
    """
    # Internal boundary (D4/D6): the dispatched correlation must be present and
    # canonical. A breach is visible, never repaired — it propagates to the
    # execute() exception wrapper and lands in the result row as an error.
    if validate_correlation(correlation_id) is not CorrelationFormat.CANONICAL:
        raise CorrelationContractError(
            f"dispatched correlation_id is not canonical: {correlation_id!r}"
        )

    # A downstream response echoing a different correlation is an internal
    # contract failure: log under the original, never let it overwrite.
    downstream = raw.get("correlation_id")
    if downstream is not None and downstream != correlation_id:
        logger.error(
            "downstream correlation mismatch: dispatched=%s response=%s",
            correlation_id, downstream,
        )

    if "error" in raw:
        raw["correlation_id"] = correlation_id
        return raw

    normalized = {
        "content": raw.get("content", ""),
        "model": raw.get("model", ""),
        "runtime": runtime,
        "tokens": raw.get("tokens", {}),
        "correlation_id": correlation_id,
    }
    if "context_trimmed" in raw:
        normalized["context_trimmed"] = raw["context_trimmed"]
    if "messages_dropped" in raw:
        normalized["messages_dropped"] = raw["messages_dropped"]

    return normalized


# ============================================================================
# Forward to S2 (chat)
# ============================================================================


async def forward_to_s2(
    s2_base_url: str,
    message: str,
    correlation_id: str,
    max_tokens: int | None = None,
    messages: list[dict] | None = None,
    long_profile: str | None = None,
) -> dict[str, Any]:
    """
    Forward message to S2 Router for Heavy chat.

    Async via httpx2.AsyncClient (IC-12). The `messages` parameter carries
    optional conversation history. Payload must match HeavyChatRequest
    (messages: list[dict], not message: str).

    No `temperature` is sent: S2 then applies the active profile's qualified
    `default_temperature` (E-2). A value sent here would win over it.
    `max_tokens` follows the same rule (BL-157 AP-4-pre): sent only when the
    request stated one; omitted, S2 applies the profile's `default_max_tokens`
    and only then its own fallback.
    """
    chat_messages = messages if messages else [{"role": "user", "content": message}]
    payload: dict[str, Any] = {"messages": chat_messages}
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    deadline = 1860 if long_profile else S2_FORWARD_TIMEOUT
    try:
        options = dict(json=payload)
        if long_profile:
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
            if len(raw) > 4 << 20:
                return dict(error="s2_error", error_category="upstream_error", detail="Chat exceeds 4 MiB")
            options = dict(content=raw, headers={"Content-Type": "application/json", "X-Os-Profile": long_profile,
                                                 "X-Correlation-Id": correlation_id})
        timeout = httpx2.Timeout(deadline, connect=S2_FORWARD_TIMEOUT) if long_profile else deadline
        async with asyncio.timeout(deadline if long_profile else None):
            async with httpx2.AsyncClient(timeout=timeout) as client:
                resp = await client.post(f"{s2_base_url}/api/heavy/chat", **options)
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                # Capture retains the code alone. Keep the S2 timeout visible
                # while preserving the gateway status for an upstream non-200.
                "error": "s2_timeout" if resp.status_code == 504 else "s2_error",
                "error_category": "upstream_error",
                "detail": f"S2 returned HTTP {resp.status_code}",
            }
    except (TimeoutError, httpx2.TimeoutException):
        return {
            "error": "s2_timeout",
            "error_category": "timeout",
            "detail": f"S2 /api/heavy/chat timed out after {deadline}s",
        }
    except Exception:
        return {
            "error": "s2_unreachable",
            "error_category": "unreachable",
            "detail": "Chat service unreachable",
        }


# ============================================================================
# Forward to S2 Ollama (chat)
# ============================================================================


async def forward_to_s2_ollama(
    s2_base_url: str,
    message: str,
    model_id: str,
    correlation_id: str,
    max_tokens: int | None = None,
    messages: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Forward message to S2 Router for Ollama chat.

    Endpoint: /api/ollama/chat (OllamaChatRequest schema).
    Unlike Heavy, Ollama requires explicit model selection per request.
    Async via httpx2.AsyncClient (IC-12). The `messages` parameter
    carries optional conversation history.
    """
    chat_messages = messages if messages else [{"role": "user", "content": message}]
    payload = {
        "model": model_id,
        "messages": chat_messages,
        "temperature": 0.7,
        "max_tokens": max_tokens or 2048,
    }

    try:
        async with httpx2.AsyncClient(timeout=S2_FORWARD_TIMEOUT) as client:
            resp = await client.post(
                f"{s2_base_url}/api/ollama/chat",
                json=payload,
            )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                # Capture retains the code alone. Keep the S2 timeout visible
                # while preserving the gateway status for an upstream non-200.
                "error": "s2_ollama_timeout" if resp.status_code == 504 else "s2_ollama_error",
                "error_category": "upstream_error",
                "detail": f"S2 Ollama returned HTTP {resp.status_code}",
            }
    except httpx2.TimeoutException:
        return {
            "error": "s2_ollama_timeout",
            "error_category": "timeout",
            "detail": f"S2 Ollama /api/ollama/chat timed out after {S2_FORWARD_TIMEOUT}s",
        }
    except Exception:
        return {
            "error": "s2_ollama_unreachable",
            "error_category": "unreachable",
            "detail": "Chat service unreachable",
        }
