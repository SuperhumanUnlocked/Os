"""MK owns the policy files, M2 reads only (Prohibition #1).

The Worker's tools are not read here: they are the client's capability
projection from MK grants (``capability_gate.CapabilityProjection``,
BL-165 AP-4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WorkerLimits:
    max_turns: int
    max_single_tool_result_chars: int


def evaluate_limits(worker_policy: dict[str, Any]) -> WorkerLimits:
    safety = worker_policy.get("safety_limits", {})
    return WorkerLimits(
        max_turns=safety.get("max_turns", 15),
        max_single_tool_result_chars=safety.get("max_single_tool_result_chars", 12000),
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
