# ---
# Header_Standard: "V1.4"
# Title: "S5 Turn-Degeneration Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.TurnDegeneration"
# FilePath: "Gepetto/EC/workerbee/tests/test_turn_degeneration.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Unit tests for the turn-degeneration tracker (AP-5, replaces the retired
#   StagnationTracker). Covers success-keyed identical-signature detection,
#   the rule that errors neither feed nor clear that window (they belong to
#   loop_control), empty-turn detection, threshold customization, and reset.
# DocID: "wb-test-turndegen-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.TurnDegeneration"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""Tests for the turn-degeneration tracker (AP-5)."""

from Gepetto.EC.workerbee.turn_degeneration import TurnDegenerationTracker


# ============================================================================
# Identical successful signature
# ============================================================================


class TestIdenticalSignature:

    def test_three_identical_successes_trigger(self):
        t = TurnDegenerationTracker(max_identical_signature=3)
        for _ in range(3):
            t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        result = t.check()
        assert result is not None
        assert result.reason == "identical_signature"
        assert "identical" in result.detail

    def test_two_identical_no_trigger(self):
        t = TurnDegenerationTracker(max_identical_signature=3)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        assert t.check() is None

    def test_different_args_no_trigger(self):
        t = TurnDegenerationTracker(max_identical_signature=3)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "EC/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "MK/"}, is_success=True)
        assert t.check() is None

    def test_different_tools_no_trigger(self):
        t = TurnDegenerationTracker(max_identical_signature=3)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_tree", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_read_preview", {"path": "M2/"}, is_success=True)
        assert t.check() is None

    def test_interrupted_sequence_no_trigger(self):
        """Two identical, one different, then same again — the last 3 are not
        all identical, so no trigger."""
        t = TurnDegenerationTracker(max_identical_signature=3)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "EC/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        assert t.check() is None

    def test_arg_order_irrelevant(self):
        """JSON sort_keys ensures {a:1, b:2} == {b:2, a:1}."""
        t = TurnDegenerationTracker(max_identical_signature=2)
        t.record_tool_call("access_search_content", {"query": "x", "path": "M2/"}, is_success=True)
        t.record_tool_call("access_search_content", {"path": "M2/", "query": "x"}, is_success=True)
        result = t.check()
        assert result is not None
        assert result.reason == "identical_signature"

    def test_none_args_treated_as_empty(self):
        t = TurnDegenerationTracker(max_identical_signature=2)
        t.record_tool_call("access_tree", None, is_success=True)
        t.record_tool_call("access_tree", None, is_success=True)
        assert t.check() is not None


# ============================================================================
# Errors belong to loop_control, not here
# ============================================================================


class TestErrorsNotCounted:

    def test_identical_errors_never_trigger(self):
        """Repeated *failed* calls do not feed the identical-signature window —
        loop_control owns error repetition (clean partition)."""
        t = TurnDegenerationTracker(max_identical_signature=3)
        for _ in range(5):
            t.record_tool_call("access_list", {"path": "M2/"}, is_success=False)
        assert t.check() is None

    def test_error_between_successes_does_not_clear_window(self):
        """An interleaved error neither extends nor resets the success window;
        three identical successes still trigger despite an error between them."""
        t = TurnDegenerationTracker(max_identical_signature=3)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=False)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        result = t.check()
        assert result is not None
        assert result.reason == "identical_signature"


# ============================================================================
# Empty turns
# ============================================================================


class TestEmptyTurns:

    def test_two_empty_triggers(self):
        t = TurnDegenerationTracker(max_empty_turns=2)
        t.record_empty_turn()
        t.record_empty_turn()
        result = t.check()
        assert result is not None
        assert result.reason == "empty_turns"

    def test_one_empty_no_trigger(self):
        t = TurnDegenerationTracker(max_empty_turns=2)
        t.record_empty_turn()
        assert t.check() is None

    def test_tool_call_resets_empty(self):
        t = TurnDegenerationTracker(max_empty_turns=2)
        t.record_empty_turn()
        t.record_tool_call("access_list", {"path": "."}, is_success=True)
        t.record_empty_turn()
        assert t.check() is None

    def test_failed_tool_call_also_resets_empty(self):
        t = TurnDegenerationTracker(max_empty_turns=2)
        t.record_empty_turn()
        t.record_tool_call("access_list", {"path": "."}, is_success=False)
        t.record_empty_turn()
        assert t.check() is None


# ============================================================================
# Normal flow + thresholds + reset
# ============================================================================


class TestNormalFlowAndConfig:

    def test_healthy_sequence_no_trigger(self):
        """tree → list → read_preview → read_multi → answer."""
        t = TurnDegenerationTracker()
        t.record_tool_call("access_tree", {"path": "."}, is_success=True)
        t.record_tool_call("access_list", {"path": "M2/"}, is_success=True)
        t.record_tool_call("access_read_preview", {"path": "M2/x.py"}, is_success=True)
        t.record_tool_call("access_read_multi", {"paths": ["a", "b"]}, is_success=True)
        assert t.check() is None

    def test_custom_identical_threshold(self):
        t = TurnDegenerationTracker(max_identical_signature=5)
        for _ in range(4):
            t.record_tool_call("access_list", {"path": "."}, is_success=True)
        assert t.check() is None
        t.record_tool_call("access_list", {"path": "."}, is_success=True)
        assert t.check() is not None

    def test_custom_empty_threshold(self):
        t = TurnDegenerationTracker(max_empty_turns=1)
        t.record_empty_turn()
        assert t.check() is not None

    def test_reset_clears_all(self):
        t = TurnDegenerationTracker(max_identical_signature=3, max_empty_turns=2)
        t.record_tool_call("access_list", {"path": "."}, is_success=True)
        t.record_tool_call("access_list", {"path": "."}, is_success=True)
        t.record_empty_turn()
        t.reset()
        assert t.check() is None
        # After reset, a fresh streak must start from zero.
        t.record_tool_call("access_list", {"path": "."}, is_success=True)
        assert t.check() is None
