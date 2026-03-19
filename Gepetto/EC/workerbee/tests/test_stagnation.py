# ---
# Header_Standard: "V1.4"
# Title: "S5 Stagnation Detection Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Stagnation"
# FilePath: "Gepetto/EC/workerbee/tests/test_stagnation.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for stagnation detection: identical calls, consecutive
#   errors, empty turns, normal sequences, configurable thresholds.
# DocID: "wb-test-stagnation-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.Stagnation"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.1 §3.3 — Stagnation Detection

Testing checklist coverage:
  #6   3x identical call → stagnation
  #7   3x consecutive errors → stagnation
  #8   Normal sequence → no stagnation
  + empty turns, mixed sequences, configurable thresholds, reset
"""

import pytest

from Gepetto.EC.workerbee.stagnation import StagnationResult, StagnationTracker


# ============================================================================
# Test #6: Identical tool calls → stagnation
# ============================================================================


class TestIdenticalCalls:
    """3x identical tool call (same name + args) triggers stagnation."""

    def test_three_identical_triggers(self):
        t = StagnationTracker(max_identical_calls=3)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        assert t.check() is None
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        assert t.check() is None
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        result = t.check()
        assert result is not None
        assert result.reason == "identical_calls"
        assert "3x identical" in result.detail

    def test_different_args_no_trigger(self):
        t = StagnationTracker(max_identical_calls=3)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        t.record_tool_call("access_list", {"path": "EC/"}, was_error=False)
        t.record_tool_call("access_list", {"path": "MK/"}, was_error=False)
        assert t.check() is None

    def test_different_tools_no_trigger(self):
        t = StagnationTracker(max_identical_calls=3)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        t.record_tool_call("access_tree", {"path": "M2/"}, was_error=False)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        assert t.check() is None

    def test_interrupted_sequence_no_trigger(self):
        """Two identical, one different, then same again — no trigger."""
        t = StagnationTracker(max_identical_calls=3)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        t.record_tool_call("access_tree", {"path": "."}, was_error=False)
        t.record_tool_call("access_list", {"path": "M2/"}, was_error=False)
        assert t.check() is None

    def test_none_args_treated_as_empty(self):
        t = StagnationTracker(max_identical_calls=3)
        t.record_tool_call("access_tree", None, was_error=False)
        t.record_tool_call("access_tree", None, was_error=False)
        t.record_tool_call("access_tree", None, was_error=False)
        result = t.check()
        assert result is not None
        assert result.reason == "identical_calls"

    def test_arg_order_irrelevant(self):
        """JSON sort_keys ensures {a:1, b:2} == {b:2, a:1}."""
        t = StagnationTracker(max_identical_calls=3)
        t.record_tool_call("access_search_content", {"query": "x", "path": "M2/"}, was_error=False)
        t.record_tool_call("access_search_content", {"path": "M2/", "query": "x"}, was_error=False)
        t.record_tool_call("access_search_content", {"query": "x", "path": "M2/"}, was_error=False)
        result = t.check()
        assert result is not None
        assert result.reason == "identical_calls"


# ============================================================================
# Test #7: Consecutive errors → stagnation
# ============================================================================


class TestConsecutiveErrors:
    """3x consecutive tool errors triggers stagnation."""

    def test_three_errors_triggers(self):
        t = StagnationTracker(max_consecutive_errors=3)
        t.record_tool_call("access_list", {"path": "x"}, was_error=True)
        assert t.check() is None
        t.record_tool_call("access_tree", {"path": "y"}, was_error=True)
        assert t.check() is None
        t.record_tool_call("access_read_preview", {"path": "z"}, was_error=True)
        result = t.check()
        assert result is not None
        assert result.reason == "consecutive_errors"

    def test_success_resets_error_count(self):
        t = StagnationTracker(max_consecutive_errors=3)
        t.record_tool_call("a", {"path": "x"}, was_error=True)
        t.record_tool_call("b", {"path": "y"}, was_error=True)
        t.record_tool_call("c", {"path": "z"}, was_error=False)  # reset
        t.record_tool_call("d", {"path": "w"}, was_error=True)
        assert t.check() is None

    def test_mixed_errors_no_trigger(self):
        t = StagnationTracker(max_consecutive_errors=3)
        t.record_tool_call("a", {}, was_error=True)
        t.record_tool_call("b", {}, was_error=False)
        t.record_tool_call("c", {}, was_error=True)
        t.record_tool_call("d", {}, was_error=False)
        t.record_tool_call("e", {}, was_error=True)
        assert t.check() is None


# ============================================================================
# Empty turns → stagnation
# ============================================================================


class TestEmptyTurns:
    """2x empty turns (no tool calls, no answer) triggers stagnation."""

    def test_two_empty_triggers(self):
        t = StagnationTracker(max_empty_turns=2)
        t.record_empty_turn()
        assert t.check() is None
        t.record_empty_turn()
        result = t.check()
        assert result is not None
        assert result.reason == "empty_turns"

    def test_tool_call_resets_empty(self):
        t = StagnationTracker(max_empty_turns=2)
        t.record_empty_turn()
        t.record_tool_call("access_list", {"path": "."}, was_error=False)
        t.record_empty_turn()
        assert t.check() is None


# ============================================================================
# Test #8: Normal sequence → no stagnation
# ============================================================================


class TestNormalSequence:
    """Realistic tool call sequences do not trigger stagnation."""

    def test_typical_exploration(self):
        """Simulate: tree → list → read_preview → read_multi → answer."""
        t = StagnationTracker()
        t.record_tool_call("access_tree", {"path": "."}, was_error=False)
        assert t.check() is None
        t.record_tool_call("access_list", {"path": "Gepetto/M2/"}, was_error=False)
        assert t.check() is None
        t.record_tool_call("access_read_preview", {"path": "Gepetto/M2/policy/policy_engine.py"}, was_error=False)
        assert t.check() is None
        t.record_tool_call("access_read_multi", {"paths": ["Gepetto/M2/__init__.py", "Gepetto/M2/audit_logger.py"]}, was_error=False)
        assert t.check() is None

    def test_one_error_in_normal_flow(self):
        t = StagnationTracker()
        t.record_tool_call("access_tree", {"path": "."}, was_error=False)
        t.record_tool_call("access_read_preview", {"path": "nonexistent.py"}, was_error=True)
        t.record_tool_call("access_list", {"path": "Gepetto/"}, was_error=False)
        assert t.check() is None


# ============================================================================
# Configurable thresholds
# ============================================================================


class TestConfigurableThresholds:
    """Thresholds come from governance (MK owns, S5 executes)."""

    def test_custom_identical_threshold(self):
        t = StagnationTracker(max_identical_calls=5)
        for _ in range(4):
            t.record_tool_call("access_list", {"path": "."}, was_error=False)
        assert t.check() is None
        t.record_tool_call("access_list", {"path": "."}, was_error=False)
        assert t.check() is not None

    def test_custom_error_threshold(self):
        t = StagnationTracker(max_consecutive_errors=2)
        t.record_tool_call("a", {}, was_error=True)
        t.record_tool_call("b", {}, was_error=True)
        assert t.check() is not None

    def test_custom_empty_threshold(self):
        t = StagnationTracker(max_empty_turns=1)
        t.record_empty_turn()
        assert t.check() is not None


# ============================================================================
# Reset
# ============================================================================


class TestReset:
    """Reset clears all tracking state."""

    def test_reset_clears_all(self):
        t = StagnationTracker(max_identical_calls=3, max_consecutive_errors=3, max_empty_turns=2)
        t.record_tool_call("access_list", {"path": "."}, was_error=True)
        t.record_tool_call("access_list", {"path": "."}, was_error=True)
        t.record_empty_turn()
        t.reset()
        assert t.check() is None
        # Need full count again to trigger
        t.record_tool_call("access_list", {"path": "."}, was_error=False)
        t.record_tool_call("access_list", {"path": "."}, was_error=False)
        assert t.check() is None
