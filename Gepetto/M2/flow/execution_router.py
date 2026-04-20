# ---
# Header_Standard: "V1.4"
# Title: "M2 Execution Router"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ExecutionRouter"
# FilePath: "Gepetto/M2/flow/execution_router.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Thin structural router for M2 /execute (AD-3.2, AD-3.8). BL-032
#   AP-c1a: Triple-AND worker eligibility on profile + client + S5.
#   No worker_governance.yaml; temperature + defaults live in worker_policy.
# DocID: "m2-execrouter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
#   - "Gepetto.M2.Policy.ClientsPolicy"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
Execution Router (BL-032 AP-c1a, AD-3.2, AD-3.8)

Worker eligibility = all four AND'd (Concept v1.0.0 §3.1):
  1. profile.worker_capable           — authored technical assessment
  2. client.worker_authorized         — MK gate
  3. profile.capabilities.tools       — S0 capability fact
  4. s5_online                        — runtime check

Decision outcomes:
  - No running Heavy instance      → error (can't chat or work)
  - All four legs True             → S5 Worker with bundle
  - Any leg False (except #4)      → S2 Chat (graceful degradation)
  - Leg #4 False (S5 unavailable)  → error (explicit, AD-3.7)

MUST NOT (AD-3.8):
  - Parse or rewrite task content
  - Inspect tool-call history
  - Perform preflight logic owned by S5
  - Apply semantic task classification
  - Manage worker loop state
  - Import any Python module from EC.workerbee
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from Gepetto.EC.registry.models import InstanceWithProfile

from ..policy.clients_policy import is_worker_authorized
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
    """Result of the routing decision."""
    target: str           # "s5" | "s2" | "error"
    reason: str           # Human-readable explanation
    bundle: dict | None   # Governance bundle (only for S5)


# ============================================================================
# S5 Health Check (lightweight, not preflight)
# ============================================================================


async def check_s5_available(s5_base_url: str) -> bool:
    """Quick health check on S5. Returns True if reachable and healthy."""
    try:
        async with httpx.AsyncClient(timeout=S5_HEALTH_TIMEOUT) as client:
            resp = await client.get(f"{s5_base_url}/health")
            return resp.status_code == 200
    except Exception:
        return False


# ============================================================================
# Routing Decision — Triple-AND on Profile + Client + S5 (BL-032 AP-c1a)
# ============================================================================


def decide_route(
    instance: InstanceWithProfile | None,
    clients_cfg: dict[str, Any],
    client_id: str,
    worker_policy: dict[str, Any],
    s5_online: bool,
    selected_context_limit: int | None = None,
    max_tokens: int | None = None,
) -> RoutingDecision:
    """
    Decide routing for a /execute request.

    Args:
        instance: Running instance joined with profile (None if nothing live).
        clients_cfg: The 'clients' sub-dict of clients.yaml.
        client_id: Requester identity (drives worker_authorized + permissions).
        worker_policy: Loaded worker_policy dict.
        s5_online: Result of a fresh check_s5_available() probe.
        selected_context_limit: Pre-validated context tier (caller ensured
            it ∈ profile.context_allowed). Required only when target=s5.
        max_tokens: Pre-resolved generation cap. Required only when target=s5.

    Returns:
        RoutingDecision with target ∈ {"s5", "s2", "error"}.
    """
    # --- Precondition: a running Heavy instance must exist ---
    if instance is None:
        return RoutingDecision(
            target="error",
            reason="no Heavy instance running on device",
            bundle=None,
        )

    # --- Leg 3: profile.capabilities.tools ---
    caps = instance.capabilities
    tools_capable = caps.get("tools") is True

    if not tools_capable:
        return RoutingDecision(
            target="s2",
            reason=(
                f"profile '{instance.profile_alias}' has capabilities.tools=false "
                "→ chat path"
            ),
            bundle=None,
        )

    # --- Leg 1: profile.worker_capable ---
    if not instance.worker_capable:
        return RoutingDecision(
            target="s2",
            reason=(
                f"profile '{instance.profile_alias}' has worker_capable=false "
                "→ chat path (not authored for worker execution)"
            ),
            bundle=None,
        )

    # --- Leg 2: client.worker_authorized ---
    if not is_worker_authorized(clients_cfg, client_id):
        return RoutingDecision(
            target="s2",
            reason=(
                f"client '{client_id}' is not worker_authorized "
                "→ chat path (MK gate)"
            ),
            bundle=None,
        )

    # --- Leg 4: s5_online (explicit error, not graceful — AD-3.7) ---
    if not s5_online:
        return RoutingDecision(
            target="error",
            reason="worker_unavailable: S5 service not reachable",
            bundle=None,
        )

    # --- All four legs True → assemble bundle for S5 ---
    if selected_context_limit is None or max_tokens is None:
        return RoutingDecision(
            target="error",
            reason=(
                "internal: selected_context_limit and max_tokens are required "
                "for S5 routing but were not supplied by caller"
            ),
            bundle=None,
        )

    bundle = assemble_governance_bundle(
        instance=instance,
        selected_context_limit=selected_context_limit,
        max_tokens=max_tokens,
        worker_policy=worker_policy,
        client_id=client_id,
    )

    return RoutingDecision(
        target="s5",
        reason="worker-eligible: profile + client + tools + s5 all green",
        bundle=bundle,
    )


# ============================================================================
# Forward to S5
# ============================================================================


def forward_to_s5(
    s5_base_url: str,
    task: str,
    profile_alias: str,
    model_handle: str,
    correlation_id: str,
    bundle: dict,
    worker_instructions: dict | None = None,
    llm_endpoint: str | None = None,
) -> dict[str, Any]:
    """
    Forward task to S5 /run with governance bundle inline (AD-3.6)
    and bootstrap from worker instructions (AD-3.10).

    BL-032 AP-c1a: payload carries both profile_alias (S5 primary lookup
    key) and model_handle (HF-style name for the OpenAI `model` field
    on vLLM). The legacy single `model_id` key is gone (Concept §3.3).

    Bootstrap is a separate top-level key — not part of governance_bundle.
    governance_bundle = what's allowed. bootstrap = how to orient.

    llm_endpoint is passed from Registry via M². S5 uses it instead of
    any hardcoded URL. If None, S5 falls back to its runtime.json default.

    Returns the S5 response dict (WorkerResult) or an error dict.
    """
    payload: dict[str, Any] = {
        "task": task,
        "profile_alias": profile_alias,
        "model_handle": model_handle,
        "correlation_id": correlation_id,
        "governance_bundle": bundle,
    }

    # AD-3.10: Bootstrap from MK worker_instructions, separate from governance
    if worker_instructions:
        payload["bootstrap"] = {
            "system_prompt": worker_instructions.get("system_prompt"),
            "pre_task_context": worker_instructions.get("codebase_overview"),
        }

    if llm_endpoint:
        payload["llm_endpoint"] = llm_endpoint

    try:
        resp = httpx.post(
            f"{s5_base_url}/run",
            json=payload,
            timeout=S5_RUN_TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                "error": "s5_error",
                "detail": f"S5 returned HTTP {resp.status_code}: {resp.text[:500]}",
            }
    except httpx.TimeoutException:
        return {
            "error": "s5_timeout",
            "detail": f"S5 /run timed out after {S5_RUN_TIMEOUT}s",
        }
    except Exception as e:
        return {
            "error": "s5_unreachable",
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
    Error responses (containing 'error' key) are passed through unchanged.
    """
    if "error" in raw:
        raw.setdefault("correlation_id", correlation_id)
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
# Forward to S2 (Heavy chat)
# ============================================================================


async def forward_to_s2(
    s2_base_url: str,
    message: str,
    correlation_id: str,
    max_tokens: int | None = None,
    messages: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Forward message to S2 Router for Heavy chat.

    AP-9: async httpx.AsyncClient (IC-12).
    AP-11: messages parameter for conversation history.

    Payload matches HeavyChatRequest schema: messages (list), not message (str).
    """
    chat_messages = messages if messages else [{"role": "user", "content": message}]
    payload = {
        "messages": chat_messages,
        "temperature": 0.7,
        "max_tokens": max_tokens or 2048,
    }

    try:
        async with httpx.AsyncClient(timeout=S2_FORWARD_TIMEOUT) as client:
            resp = await client.post(
                f"{s2_base_url}/api/heavy/chat",
                json=payload,
            )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                "error": "s2_error",
                "detail": f"S2 returned HTTP {resp.status_code}: {resp.text[:500]}",
            }
    except httpx.TimeoutException:
        return {
            "error": "s2_timeout",
            "detail": f"S2 /api/heavy/chat timed out after {S2_FORWARD_TIMEOUT}s",
        }
    except Exception as e:
        return {
            "error": "s2_unreachable",
            "detail": str(e)[:500],
        }


# ============================================================================
# Forward to S2 Ollama (chat)
# ============================================================================


async def forward_to_s2_ollama(
    s2_base_url: str,
    message: str,
    model_handle: str,
    correlation_id: str,
    max_tokens: int | None = None,
    messages: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Forward message to S2 Router for Ollama chat (AP-9).

    BL-032 AP-c1a: parameter renamed model_id → model_handle. Ollama's
    OpenAI-compatible endpoint uses the HF-style handle verbatim; the
    rename is cosmetic here but keeps the naming coherent across forwards.

    Endpoint: /api/ollama/chat (OllamaChatRequest schema).
    """
    chat_messages = messages if messages else [{"role": "user", "content": message}]
    payload = {
        "model": model_handle,
        "messages": chat_messages,
        "temperature": 0.7,
        "max_tokens": max_tokens or 2048,
    }

    try:
        async with httpx.AsyncClient(timeout=S2_FORWARD_TIMEOUT) as client:
            resp = await client.post(
                f"{s2_base_url}/api/ollama/chat",
                json=payload,
            )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                "error": "s2_ollama_error",
                "detail": f"S2 Ollama returned HTTP {resp.status_code}: {resp.text[:500]}",
            }
    except httpx.TimeoutException:
        return {
            "error": "s2_ollama_timeout",
            "detail": f"S2 Ollama /api/ollama/chat timed out after {S2_FORWARD_TIMEOUT}s",
        }
    except Exception as e:
        return {
            "error": "s2_ollama_unreachable",
            "detail": str(e)[:500],
        }
