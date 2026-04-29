# ---
# Header_Standard: "V1.4"
# Title: "M2 Worker Policy Evaluation"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.WorkerPolicy"
# FilePath: "Gepetto/M2/policy/worker_policy.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Evaluates worker permissions from MK policy. Determines allowed/denied
#   tools and safety limits for a given client. M2 reads MK-owned policy,
#   never writes it.
# DocID: "m2-workerpolicy-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Worker Policy Evaluation (WP 3.3 Step 11)

Evaluates tool permissions and safety limits from MK worker_policy.yaml.
M2 reads these policies at startup and evaluates per request.

Design:
  - MK owns the policy files, M2 reads only (Prohibition #1).
  - Returns structured permissions + limits for governance bundle assembly.
  - Default client is "internal_2" (Spark slot in MK governance) for Phase 3.
    BL-046 Slice 1 C-4a: was "spark_llm" (legacy ID), now slot ID per canonical mapping.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WorkerPermissions:
    """Evaluated tool permissions for a client."""
    allowed_tools: list[str]
    denied_tools: list[str]


@dataclass(frozen=True)
class WorkerLimits:
    """Evaluated safety limits."""
    max_turns: int
    max_single_tool_result_chars: int
    max_write_ops_per_task: int = 10


def evaluate_permissions(
    worker_policy: dict[str, Any],
    client_id: str = "internal_2",  # BL-046 Slice 1 C-4a: was "spark_llm"
) -> WorkerPermissions:
    """
    Evaluate tool permissions for a client from MK policy.

    Args:
        worker_policy: Loaded worker_policy dict (from worker_policy.yaml).
        client_id: Client requesting execution.

    Returns:
        WorkerPermissions with allowed/denied tool lists.
    """
    tool_perms = worker_policy.get("tool_permissions", {})
    client_perms = tool_perms.get(client_id, {})

    return WorkerPermissions(
        allowed_tools=client_perms.get("allowed_tools", []),
        denied_tools=client_perms.get("denied_tools", []),
    )


def evaluate_limits(worker_policy: dict[str, Any]) -> WorkerLimits:
    """
    Evaluate safety limits from MK policy.

    Args:
        worker_policy: Loaded worker_policy dict.

    Returns:
        WorkerLimits with max_turns and max_single_tool_result_chars.
    """
    safety = worker_policy.get("safety_limits", {})
    bounds = worker_policy.get("execution_bounds", {})
    return WorkerLimits(
        max_turns=safety.get("max_turns", 15),
        max_single_tool_result_chars=safety.get("max_single_tool_result_chars", 12000),
        max_write_ops_per_task=bounds.get("max_write_ops_per_task", 10),
    )
