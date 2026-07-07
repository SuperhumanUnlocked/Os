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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Evaluates worker permissions from MK policy. Determines allowed/denied
#   tools and safety limits for a given client. M2 reads MK-owned policy,
#   never writes it.
# DocID: "m2-workerpolicy-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""MK owns the policy files, M2 reads only (Prohibition #1).
Default client is "internal_2" (Spark slot in MK governance)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WorkerPermissions:
    allowed_tools: list[str]
    denied_tools: list[str]


@dataclass(frozen=True)
class WorkerLimits:
    max_turns: int
    max_single_tool_result_chars: int
    max_write_ops_per_task: int = 10


def evaluate_permissions(
    worker_policy: dict[str, Any],
    client_id: str = "internal_2",
) -> WorkerPermissions:
    tool_perms = worker_policy.get("tool_permissions", {})
    client_perms = tool_perms.get(client_id, {})

    return WorkerPermissions(
        allowed_tools=client_perms.get("allowed_tools", []),
        denied_tools=client_perms.get("denied_tools", []),
    )


def evaluate_limits(worker_policy: dict[str, Any]) -> WorkerLimits:
    safety = worker_policy.get("safety_limits", {})
    bounds = worker_policy.get("execution_bounds", {})
    return WorkerLimits(
        max_turns=safety.get("max_turns", 15),
        max_single_tool_result_chars=safety.get("max_single_tool_result_chars", 12000),
        max_write_ops_per_task=bounds.get("max_write_ops_per_task", 10),
    )


def evaluate_loop_policy(worker_policy: dict[str, Any]) -> dict[str, Any]:
    """Governed loop-control policy for the bundle. Three sections:
    reason_map (overrides/extends S5 base tool_decode._REASON_MAP),
    failure_class_actions (opaque passthrough), turn_degeneration (tracker
    thresholds). MK owns values, M2 reads; defaults match the worker contract
    so an absent section never breaks transport."""
    lp = worker_policy.get("loop_policy", {})
    td = lp.get("turn_degeneration", {})
    return {
        "reason_map": dict(lp.get("reason_map") or {}),
        "failure_class_actions": dict(lp.get("failure_class_actions") or {}),
        "turn_degeneration": {
            "max_identical_signature": td.get("max_identical_signature", 3),
            "max_empty_turns": td.get("max_empty_turns", 2),
        },
    }
