# ---
# Header_Standard: "V1.4"
# Title: "M2 Governance Bundle Assembly"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.GovernanceBundle"
# FilePath: "Gepetto/M2/policy/governance_bundle.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Assembles the governance bundle that M2 passes inline to S5 (AD-3.6).
#   WP 3.4x: Merges S0 Registry identity with MK governance overlay
#   into a single dict for the S5 /run request body.
#   BL-046 Slice 2 Compact Phase 3.1: Worker-governance fields read directly
#   from RuntimeInstance columns; worker_governance.yaml retired.
# DocID: "m2-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn: []
# ---

"""
Governance Bundle Assembly (WP 3.4x, AD-3.6)

M2 assembles the governance bundle at routing time and passes it to S5
in the /run request body. S5 does NOT call back to M2 for governance data.

BL-046 Slice 2 Compact Phase 3.1:
  - Worker-governance fields (worker_status, default_max_tokens,
    default_temperature, worker_context_limit) are read directly from the
    RuntimeInstance columns. worker_governance.yaml retired.
  - S0 RuntimeInstance now carries: model_id, model_display_name, runtime,
    context_ui_max, worker_status, default_max_tokens, default_temperature,
    worker_context_limit, capabilities, ...
  - worker_policy provides: permissions, limits.

The bundle contains:
  - profile: merged S0 identity + worker-governance fields
  - permissions: allowed/denied tools from worker_policy.yaml
  - limits: safety limits from worker_policy.yaml
"""

from __future__ import annotations

from typing import Any

from Gepetto.EC.registry.models import RuntimeInstance

from .worker_policy import evaluate_limits, evaluate_permissions


def assemble_governance_bundle(
    s0_instance: RuntimeInstance,
    worker_policy: dict[str, Any],
    client_id: str = "internal_2",  # BL-046 Slice 1 C-4a: was "spark_llm"
) -> dict[str, Any] | None:
    """
    Assemble a complete governance bundle from RuntimeInstance + worker_policy.

    Args:
        s0_instance: Running model instance from S0 Registry. Carries all
            worker-governance fields directly (Phase 3.1: YAML retired).
        worker_policy: Loaded worker_policy dict (from worker_policy.yaml).
        client_id: Client requesting execution.

    Returns:
        Dict ready for S5 /run request body under "governance_bundle" key.
    """
    permissions = evaluate_permissions(worker_policy, client_id)
    limits = evaluate_limits(worker_policy)

    # context_limit: worker_context_limit is the per-request budget; cap at
    # context_ui_max (the runtime container's actual context window).
    # Both invariants are write-time enforced by Registry Tooling Pydantic
    # (worker_context_limit <= context_ui_max), but the bundle keeps a
    # defensive cap with a sane default fallback.
    container_ctx = s0_instance.context_ui_max or 32768
    worker_budget = s0_instance.worker_context_limit or container_ctx
    effective_context = min(worker_budget, container_ctx)

    # Semantic capabilities for consumers (not raw S0 dict keys)
    caps = s0_instance.capabilities_dict
    semantic_caps = ["chat"]
    if caps.get("tools"):
        semantic_caps.append("worker")

    return {
        "profile": {
            "model_display_name": s0_instance.model_display_name,
            "runtime": s0_instance.runtime,
            "model_id": s0_instance.model_id,
            "capabilities": semantic_caps,
            "context_limit": effective_context,
            "max_tokens": s0_instance.default_max_tokens or 4096,
            "temperature": s0_instance.default_temperature if s0_instance.default_temperature is not None else 0,
            "status": s0_instance.worker_status or "supported",
        },
        "permissions": {
            "allowed_tools": permissions.allowed_tools,
            "denied_tools": permissions.denied_tools,
        },
        "limits": {
            "max_turns": limits.max_turns,
            "max_single_tool_result_chars": limits.max_single_tool_result_chars,
        },
    }
