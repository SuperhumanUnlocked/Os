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
#   (from worker_governance.yaml) and permissions/limits (from
#   worker_policy.yaml) into a single dict for the S5 /run request body.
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

WP 3.4x change:
  - S0 provides: model_id, display_name, runtime, max_seq_len
  - MK provides: max_tokens, temperature, context_limit, status
  - worker_policy provides: permissions, limits

The bundle contains:
  - profile: merged S0 identity + MK governance
  - permissions: allowed/denied tools from worker_policy.yaml
  - limits: safety limits from worker_policy.yaml
"""

from __future__ import annotations

from typing import Any

from Gepetto.EC.registry.models import InstanceWithModel

from .worker_policy import evaluate_limits, evaluate_permissions


def assemble_governance_bundle(
    s0_instance: InstanceWithModel,
    gov_entry: dict[str, Any],
    worker_policy: dict[str, Any],
    client_id: str = "internal_2",  # BL-046 Slice 1 C-4a: was "spark_llm"
) -> dict[str, Any] | None:
    """
    Assemble a complete governance bundle from S0 identity + MK governance overlay.

    Args:
        s0_instance: Running model instance from S0 Registry.
        gov_entry: Governance entry from worker_governance.yaml (keyed by model_id).
        worker_policy: Loaded worker_policy dict (from worker_policy.yaml).
        client_id: Client requesting execution.

    Returns:
        Dict ready for S5 /run request body under "governance_bundle" key.
    """
    permissions = evaluate_permissions(worker_policy, client_id)
    limits = evaluate_limits(worker_policy)

    # context_limit: MK governance wins, but capped at S0 max_seq_len
    s0_max_seq = s0_instance.max_seq_len or 32768
    mk_context = gov_entry.get("context_limit", s0_max_seq)
    effective_context = min(mk_context, s0_max_seq) if mk_context else s0_max_seq

    # Semantic capabilities for consumers (not raw S0 dict keys)
    caps = s0_instance.capabilities_dict
    semantic_caps = ["chat"]
    if caps.get("tools"):
        semantic_caps.append("worker")

    return {
        "profile": {
            "display_name": s0_instance.display_name,
            "runtime": s0_instance.runtime,
            "model_id": s0_instance.model_id,
            "capabilities": semantic_caps,
            "context_limit": effective_context,
            "max_tokens": gov_entry.get("max_tokens", 4096),
            "temperature": gov_entry.get("temperature", 0),
            "status": gov_entry.get("status", "supported"),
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
