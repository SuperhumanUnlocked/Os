# ---
# Header_Standard: "V1.4"
# Title: "S5 Turn-Degeneration Detection"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.TurnDegeneration"
# FilePath: "Gepetto/EC/workerbee/turn_degeneration.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Non-semantic turn-degeneration detection for the S5 worker loop. Two
#   checks: identical *successful* tool calls (the model hanging on the same
#   read) and empty turns (no tool call and no answer). Error repetition is
#   owned by the semantic loop-control budgets (failure_class_actions), not
#   here — zero overlap. Replaces the retired StagnationTracker; the old
#   consecutive_errors check is gone (every error path is now typed and capped
#   by loop_control).
# DocID: "wb-turndegen-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Turn-Degeneration Detection

Two non-semantic checks, evaluated after each turn:
  1. Identical successful signature — same name + args succeeding N times in a
     row. A model that keeps issuing the same working read makes no progress;
     loop_control cannot catch it because a success clears the failure budgets.
  2. Empty turns — N turns with no tool calls and no final answer.

Error repetition is NOT a concern here: it is owned by the loop-control budgets
(same_failure_class / same_call_signature / transient). The partition is clean —
failures go to loop_control, non-failure repetition and empty turns go here.

Thresholds are caller-configurable from governed policy (turn_degeneration).
Returns a TurnDegenerationResult with reason if triggered, None if clear.
"""

from __future__ import annotations

import json
from dataclasses import dataclass


# ============================================================================
# Result
# ============================================================================


@dataclass(frozen=True)
class TurnDegenerationResult:
    """Describes why turn degeneration was detected."""
    reason: str       # "identical_signature" | "empty_turns"
    detail: str       # Human-readable diagnostic


# ============================================================================
# Tracker
# ============================================================================


class TurnDegenerationTracker:
    """
    Tracks turn-level degeneration patterns for the worker loop.

    Usage:
        tracker = TurnDegenerationTracker(max_identical_signature=3, max_empty_turns=2)
        # After each tool call:
        tracker.record_tool_call(name, args, is_success=...)
        # or, on a turn with no tool call and no answer:
        tracker.record_empty_turn()
        # Then:
        result = tracker.check()
        if result is not None:
            # degeneration detected — abort
    """

    def __init__(
        self,
        max_identical_signature: int = 3,
        max_empty_turns: int = 2,
    ):
        self._max_identical = max_identical_signature
        self._max_empty = max_empty_turns

        # Rolling state. Only *successful* signatures feed the identical-call
        # window; errors are owned by loop_control and neither extend nor clear
        # it (an error interleaved between identical successes is not progress).
        self._recent_success_calls: list[str] = []
        self._consecutive_empty: int = 0

    def record_tool_call(self, name: str, args: dict | None, is_success: bool) -> None:
        """Record a single tool call. Any tool call resets the empty-turn
        counter (the turn had activity). Only a success feeds the identical-
        signature window."""
        self._consecutive_empty = 0
        if not is_success:
            return
        signature = self._serialize_call(name, args)
        self._recent_success_calls.append(signature)
        if len(self._recent_success_calls) > self._max_identical:
            self._recent_success_calls = self._recent_success_calls[-self._max_identical:]

    def record_empty_turn(self) -> None:
        """Record a turn with no tool calls and no final answer."""
        self._consecutive_empty += 1

    def check(self) -> TurnDegenerationResult | None:
        """Check both degeneration conditions. Returns a result if triggered,
        None if clear."""
        if (
            len(self._recent_success_calls) >= self._max_identical
            and len(set(self._recent_success_calls[-self._max_identical:])) == 1
        ):
            return TurnDegenerationResult(
                reason="identical_signature",
                detail=(
                    f"{self._max_identical}x identical successful call: "
                    f"{self._recent_success_calls[-1]}"
                ),
            )

        if self._consecutive_empty >= self._max_empty:
            return TurnDegenerationResult(
                reason="empty_turns",
                detail=f"{self._consecutive_empty} empty turns (no tool calls, no answer)",
            )

        return None

    def reset(self) -> None:
        """Reset all tracking state."""
        self._recent_success_calls.clear()
        self._consecutive_empty = 0

    @staticmethod
    def _serialize_call(name: str, args: dict | None) -> str:
        """Deterministic string representation of a tool call."""
        args_str = json.dumps(args, sort_keys=True, ensure_ascii=False) if args else "{}"
        return f"{name}({args_str})"
