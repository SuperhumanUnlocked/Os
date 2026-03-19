# ---
# Header_Standard: "V1.4"
# Title: "S5 Stagnation Detection"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Stagnation"
# FilePath: "Gepetto/EC/workerbee/stagnation.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Stagnation detection for the S5 worker loop. Three checks:
#   identical tool calls (3x), consecutive errors (3x), empty turns (2x).
#   Thresholds are configurable via governance limits. S5 executes
#   detection, MK owns thresholds (WP 3.1 §3.3).
# DocID: "wb-stagnation-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Stagnation Detection (WP 3.1 §3.3)

Three independent checks, evaluated after each turn:
  1. Identical tool call — same name + same args N times in a row
  2. Consecutive tool errors — N tool errors in a row
  3. Empty turns — N turns with no tool calls and no final answer

All thresholds are caller-configurable (defaults from contract).
Returns a StagnationResult with reason if triggered, None if clear.
"""

from __future__ import annotations

import json
from dataclasses import dataclass


# ============================================================================
# Stagnation Result
# ============================================================================


@dataclass(frozen=True)
class StagnationResult:
    """Describes why stagnation was detected."""
    reason: str       # "identical_calls" | "consecutive_errors" | "empty_turns"
    detail: str       # Human-readable diagnostic


# ============================================================================
# Stagnation Tracker
# ============================================================================


class StagnationTracker:
    """
    Tracks tool call history and detects stagnation patterns.

    Usage:
        tracker = StagnationTracker(max_identical=3, max_errors=3, max_empty=2)
        # After each turn:
        tracker.record_tool_call(name, args, was_error)
        # or:
        tracker.record_empty_turn()
        # Then:
        result = tracker.check()
        if result is not None:
            # stagnation detected — abort
    """

    def __init__(
        self,
        max_identical_calls: int = 3,
        max_consecutive_errors: int = 3,
        max_empty_turns: int = 2,
    ):
        self._max_identical = max_identical_calls
        self._max_errors = max_consecutive_errors
        self._max_empty = max_empty_turns

        # Rolling state
        self._recent_calls: list[str] = []      # serialized name+args
        self._consecutive_errors: int = 0
        self._consecutive_empty: int = 0

    def record_tool_call(self, name: str, args: dict | None, was_error: bool) -> None:
        """Record a single tool call (possibly one of several in a turn)."""
        # Reset empty counter — this turn has tool calls
        self._consecutive_empty = 0

        # Track identical calls
        signature = self._serialize_call(name, args)
        self._recent_calls.append(signature)
        # Keep only the last N entries needed for detection
        if len(self._recent_calls) > self._max_identical:
            self._recent_calls = self._recent_calls[-self._max_identical:]

        # Track consecutive errors
        if was_error:
            self._consecutive_errors += 1
        else:
            self._consecutive_errors = 0

    def record_empty_turn(self) -> None:
        """Record a turn with no tool calls and no final answer."""
        self._consecutive_empty += 1

    def check(self) -> StagnationResult | None:
        """
        Check all stagnation conditions.
        Returns StagnationResult if triggered, None if clear.
        """
        # Check 1: Identical tool calls
        if (
            len(self._recent_calls) >= self._max_identical
            and len(set(self._recent_calls[-self._max_identical:])) == 1
        ):
            return StagnationResult(
                reason="identical_calls",
                detail=(
                    f"{self._max_identical}x identical: "
                    f"{self._recent_calls[-1]}"
                ),
            )

        # Check 2: Consecutive errors
        if self._consecutive_errors >= self._max_errors:
            return StagnationResult(
                reason="consecutive_errors",
                detail=f"{self._consecutive_errors} consecutive tool errors",
            )

        # Check 3: Empty turns
        if self._consecutive_empty >= self._max_empty:
            return StagnationResult(
                reason="empty_turns",
                detail=f"{self._consecutive_empty} empty turns (no tool calls, no answer)",
            )

        return None

    def reset(self) -> None:
        """Reset all tracking state."""
        self._recent_calls.clear()
        self._consecutive_errors = 0
        self._consecutive_empty = 0

    @staticmethod
    def _serialize_call(name: str, args: dict | None) -> str:
        """Deterministic string representation of a tool call."""
        args_str = json.dumps(args, sort_keys=True, ensure_ascii=False) if args else "{}"
        return f"{name}({args_str})"
