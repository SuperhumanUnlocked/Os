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
#   Combines governance profile (from worker_models.yaml) with permissions
#   and limits (from worker_policy.yaml) into a single dict ready for
#   the S5 /run request body.
# DocID: "m2-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn: []
# ---

"""
Governance Bundle Assembly (WP 3.3 Step 11, AD-3.6)

M2 assembles the governance bundle at routing time and passes it to S5
in the /run request body. S5 does NOT call back to M2 for governance data.

The bundle contains:
  - profile: model info from worker_models.yaml
  - permissions: allowed/denied tools from worker_policy.yaml
  - limits: safety limits from worker_policy.yaml

This eliminates circular HTTP dependency between M2 and S5.
"""

from __future__ import annotations

from typing import Any

from .worker_policy import evaluate_limits, evaluate_permissions


def assemble_governance_bundle(
    profile_key: str,
    worker_models: dict[str, dict[str, Any]],
    worker_policy: dict[str, Any],
    client_id: str = "spark_llm",
) -> dict[str, Any] | None:
    """
    Assemble a complete governance bundle for S5.

    Args:
        profile_key: Requested model profile key.
        worker_models: Loaded worker_models dict (from worker_models.yaml).
        worker_policy: Loaded worker_policy dict (from worker_policy.yaml).
        client_id: Client requesting execution.

    Returns:
        Dict ready for S5 /run request body under "governance_bundle" key.
        None if profile_key not found in worker_models.
    """
    model = worker_models.get(profile_key)
    if model is None:
        return None

    permissions = evaluate_permissions(worker_policy, client_id)
    limits = evaluate_limits(worker_policy)

    return {
        "profile": {
            "display_name": model.get("display_name", profile_key),
            "runtime": model.get("runtime", "unknown"),
            "model_id": model.get("model_id", ""),
            "capabilities": model.get("capabilities", []),
            "context_limit": model.get("context_limit", 32768),
            "max_tokens": model.get("max_tokens", 2048),
            "temperature": model.get("temperature", 0),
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


def has_worker_capability(
    profile_key: str,
    worker_models: dict[str, dict[str, Any]],
) -> bool:
    """Check if a profile has 'worker' in its capabilities list."""
    model = worker_models.get(profile_key)
    if model is None:
        return False
    return "worker" in model.get("capabilities", [])
