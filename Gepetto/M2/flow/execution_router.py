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
#   Thin structural router for M2 /execute (AD-3.2, AD-3.8).
#   Three lookups + one forward: profile capabilities, S5 health,
#   governance bundle → forward to S5 or S2. No task parsing,
#   no tool inspection, no preflight, no loop state, no S5 imports.
#   AP-5: Passes dynamic llm_endpoint from Registry to S5.
# DocID: "m2-execrouter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.GovernanceBundle"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
Execution Router (WP 3.3 Step 12, AD-3.2, AD-3.8)

M2 /execute = 3 lookups + 1 forward:
  1. Active profile → capabilities field
  2. S5 health → online/offline
  3. Assemble governance bundle
  → Forward to S5 /run (worker) or S2 (chat). Done.

AP-5: Passes dynamic llm_endpoint from Registry to S5 /run payload.
S5 uses it instead of hardcoded port 8001.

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
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from ..policy.governance_bundle import assemble_governance_bundle, has_worker_capability

logger = logging.getLogger(__name__)

S5_HEALTH_TIMEOUT = 5  # seconds
S5_RUN_TIMEOUT = 180   # seconds — worker tasks are long-lived
S2_FORWARD_TIMEOUT = 30  # seconds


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


def check_s5_available(s5_base_url: str) -> bool:
    """Quick health check on S5. Returns True if reachable and healthy."""
    try:
        resp = httpx.get(f"{s5_base_url}/health", timeout=S5_HEALTH_TIMEOUT)
        return resp.status_code == 200
    except Exception:
        return False


# ============================================================================
# Model ID Resolution (WP 3.3ax)
# ============================================================================


def resolve_model_id_to_profile_key(
    model_id: str,
    worker_models: dict[str, dict],
) -> str | None:
    """
    Resolve canonical model_id to MK internal profile_key.

    Scans worker_models for a matching model_id field.
    Returns the MK profile key (e.g. 'qwen3_8b_fp4') or None.
    """
    for key, model in worker_models.items():
        if model.get("model_id") == model_id:
            return key
    return None


# ============================================================================
# Routing Decision (3 lookups)
# ============================================================================


def decide_route(
    profile_key: str,
    worker_models: dict[str, dict],
    worker_policy: dict,
    s5_base_url: str,
) -> RoutingDecision:
    """
    Determine execution path: S5 (worker) or S2 (chat).

    Lookup 1: Does profile exist and have worker capability?
    Lookup 2: Is S5 available?
    Lookup 3: Can we assemble a governance bundle?

    Returns RoutingDecision with target and reason.
    """
    # Lookup 1: Profile capabilities
    if profile_key not in worker_models:
        return RoutingDecision(
            target="error",
            reason=f"profile '{profile_key}' not found in worker_models",
            bundle=None,
        )

    if not has_worker_capability(profile_key, worker_models):
        return RoutingDecision(
            target="s2",
            reason=f"profile '{profile_key}' is chat-only (no worker capability)",
            bundle=None,
        )

    # Lookup 2: S5 health
    if not check_s5_available(s5_base_url):
        # AD-3.7: Worker unavailable = explicit error. No silent S2 fallback.
        return RoutingDecision(
            target="error",
            reason="worker_unavailable: S5 service not reachable",
            bundle=None,
        )

    # Lookup 3: Governance bundle
    bundle = assemble_governance_bundle(
        profile_key, worker_models, worker_policy
    )
    if bundle is None:
        return RoutingDecision(
            target="error",
            reason=f"failed to assemble governance bundle for '{profile_key}'",
            bundle=None,
        )

    return RoutingDecision(
        target="s5",
        reason=f"worker-capable profile, S5 available",
        bundle=bundle,
    )


# ============================================================================
# Forward to S5
# ============================================================================


def forward_to_s5(
    s5_base_url: str,
    task: str,
    profile_key: str,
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

    AP-5: llm_endpoint passed from Registry via M². S5 uses it instead
    of its hardcoded vLLM URL. If None, S5 falls back to runtime.json default.

    Returns the S5 response dict (WorkerResult) or an error dict.
    """
    payload: dict[str, Any] = {
        "task": task,
        "model_profile": profile_key,
        "correlation_id": correlation_id,
        "governance_bundle": bundle,
    }

    # AD-3.10: Bootstrap from MK worker_instructions, separate from governance
    if worker_instructions:
        payload["bootstrap"] = {
            "system_prompt": worker_instructions.get("system_prompt"),
            "pre_task_context": worker_instructions.get("codebase_overview"),
        }

    # AP-5: Dynamic LLM endpoint from Registry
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
# Forward to S2 (chat)
# ============================================================================


def forward_to_s2(
    s2_base_url: str,
    message: str,
    model_profile: str,
    correlation_id: str,
) -> dict[str, Any]:
    """
    Forward message to S2 Router for plain chat.

    Phase 3: minimal forward. Future phases add conversation context.

    BUGFIX 2026-03-22: Payload must match HeavyChatRequest schema
    (messages: list[dict], not message: str). Original code sent
    {"message": str, "model": str} which caused 422 on S2.
    """
    payload = {
        "messages": [{"role": "user", "content": message}],
        "temperature": 0.7,
        "max_tokens": 2048,
    }

    try:
        resp = httpx.post(
            f"{s2_base_url}/api/heavy/chat",
            json=payload,
            timeout=S2_FORWARD_TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                "error": "s2_error",
                "detail": f"S2 returned HTTP {resp.status_code}: {resp.text[:500]}",
            }
    except Exception as e:
        return {
            "error": "s2_unreachable",
            "detail": str(e)[:500],
        }
