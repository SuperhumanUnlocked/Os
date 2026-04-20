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
#   BL-032 AP-c1a: Sources merged identity + technical config from S0
#   Profile (via InstanceWithProfile), context selection pre-validated by
#   caller, temperature from worker_policy.defaults. worker_governance.yaml
#   is dissolved; its fields live on profiles or worker_policy.
# DocID: "m2-govbundle-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn: []
# ---

"""
Governance Bundle Assembly (WP 3.4x → BL-032 AP-c1a, AD-3.6)

M2 assembles the governance bundle at routing time and passes it inline
to S5 in the /run request body. S5 does NOT call back to M2 for governance
data.

BL-032 AP-c1a change (Concept v1.0.0):
  - Source of identity + technical config: S0 Profile (InstanceWithProfile)
    — replaces the legacy Model + worker_governance.yaml split.
  - Context selection: M² pre-validates `selected_context_limit` against
    `profile.context_allowed` (Concept §3.7 Enum-Model) and passes the
    final value in. This module no longer clamps or chooses.
  - Generation cap: `max_tokens` passed in by caller, resolved from
    request or profile.max_tokens_default in M²/service. Separate
    dimension from context_limit (Concept §3.4 R2).
  - Temperature: sourced from worker_policy.defaults.temperature via
    evaluate_defaults() — the new home after worker_governance dissolution
    (Concept §3.6 Q1).
  - ProfileInfo fields renamed: model_id → model_handle; added model_alias,
    device_id, profile_alias; context_limit → selected_context_limit;
    removed `status` (governance_status was a worker_governance concept).

Bundle contents (unchanged structural split):
  - profile:     merged identity + technical config + selected limits
  - permissions: allowed/denied tools from worker_policy.yaml (per client)
  - limits:      safety limits from worker_policy.yaml
"""

from __future__ import annotations

from typing import Any

from Gepetto.EC.registry.models import InstanceWithProfile

from .worker_policy import evaluate_defaults, evaluate_limits, evaluate_permissions


def assemble_governance_bundle(
    instance: InstanceWithProfile,
    selected_context_limit: int,
    max_tokens: int,
    worker_policy: dict[str, Any],
    client_id: str = "spark_llm",
) -> dict[str, Any]:
    """
    Assemble a complete governance bundle from an S0 instance-with-profile.

    The caller (M²/service `/execute`) is responsible for:
      - Looking up the InstanceWithProfile by profile_alias.
      - Validating the request's context_requested against
        profile.context_allowed (Enum-Model, Concept §3.7) and passing
        the chosen value as `selected_context_limit`.
      - Resolving `max_tokens` from request.max_tokens or
        profile.max_tokens_default.

    This module merges identity, technical config, the pre-selected
    limits, and the MK policy overlay into a dict ready for S5's /run
    request body under the "governance_bundle" key.

    Args:
        instance: Running instance joined with its profile (S0).
        selected_context_limit: Pre-validated context tier, ∈ context_allowed.
        max_tokens: Pre-resolved generation cap.
        worker_policy: Loaded worker_policy dict (from worker_policy.yaml).
        client_id: Client requesting execution (drives permissions).

    Returns:
        Dict ready for S5 /run request body.
    """
    permissions = evaluate_permissions(worker_policy, client_id)
    limits = evaluate_limits(worker_policy)
    defaults = evaluate_defaults(worker_policy)

    # Semantic capabilities for consumers (not raw S0 dict keys).
    # "worker" capability is exposed when the profile declares tool support;
    # the triple-AND worker-eligibility check (worker_capable + client auth +
    # tools + s5_online) happens in execution_router, not here.
    caps = instance.capabilities
    semantic_caps = ["chat"]
    if caps.get("tools"):
        semantic_caps.append("worker")

    # Display-name fallback: profile_alias serves as a stable human-readable
    # identifier when display_name hasn't been authored. UI-side formatting
    # (e.g., "Qwen3 32B (vLLM)") is AP-c2 concern.
    display_name = instance.display_name or instance.profile_alias

    return {
        "profile": {
            "profile_alias": instance.profile_alias,
            "display_name": display_name,
            "runtime": instance.runtime,
            "model_handle": instance.model_handle,
            "model_alias": instance.model_alias,
            "device_id": instance.device_id,
            "capabilities": semantic_caps,
            "selected_context_limit": selected_context_limit,
            "context_allowed": instance.context_allowed,
            "max_tokens": max_tokens,
            "temperature": defaults.temperature,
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
