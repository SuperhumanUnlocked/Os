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
     row. loop_control cannot catch it: a success clears the failure budgets.
  2. Empty turns — N turns with no tool calls and no final answer.

Error repetition is owned by the loop-control budgets (same_failure_class /
same_call_signature / transient), never here — a clean partition. Thresholds
are caller-configurable from governed policy (turn_degeneration).
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class TurnDegenerationResult:
    reason: str       # "identical_signature" | "empty_turns"
    detail: str       # Human-readable diagnostic


class TurnDegenerationTracker:
    """Tracks turn-level degeneration for the worker loop: identical successful
    signatures and empty turns. Feed record_tool_call / record_empty_turn each
    turn, then check() returns a result if degeneration is detected."""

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
        self._consecutive_empty += 1

    def check(self) -> TurnDegenerationResult | None:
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
        self._recent_success_calls.clear()
        self._consecutive_empty = 0

    @staticmethod
    def _serialize_call(name: str, args: dict | None) -> str:
        args_str = json.dumps(args, sort_keys=True, ensure_ascii=False) if args else "{}"
        return f"{name}({args_str})"
