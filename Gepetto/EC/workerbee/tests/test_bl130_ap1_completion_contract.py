# ---
# Header_Standard: "V1.4"
# Title: "S5 BL-130 AP-1 Completion Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl130Ap1CompletionContract"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl130_ap1_completion_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for the BL-130 AP-1 completion contract: the nine-shape partial-tail
#   classification battery (prose, open think, closed pair then prose, mixed,
#   cut inside the closing tag, mid-tag cut, multiple closed pairs, a
#   newline-spanning block, and no content), the budget-cut comparator with
#   both tie-breaks and its turn count, absence of the summary when no turn was
#   reduced, and the Case 3 wiring that reports the fragment while leaving
#   final_answer None.
# DocID: "s5-test-bl130-ap1-completion-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
# DependsOn:
#   - "pip:pytest"
# ---

"""The fragment and the cut are reported, never promoted (BL-130 AP-1)."""

import ast
import inspect
import textwrap
from unittest.mock import patch

import pytest

from Gepetto.EC.workerbee import result_envelope
from Gepetto.EC.workerbee.result_envelope import (
    classify_partial_tail,
    summarize_budget_cut,
)
from Gepetto.EC.workerbee.worker_loop import run_worker_task

from .test_worker_loop import _llm_stop_response, _preflight_pass, _request


def _reduced(requested, effective, branch="reduced"):
    return {"branch": branch, "requested_max_tokens": requested,
            "effective_max_tokens": effective}


def _length_response(content):
    return {
        "choices": [{"message": {"content": content, "tool_calls": []},
                     "finish_reason": "length"}],
        "usage": {}, "_wall_clock_ms": 300,
    }


# ============================================================================
# The nine shapes — classification describes the CUT LOCATION, not the payload
# ============================================================================

@pytest.mark.parametrize("label,content,kind,fragment", [
    # 1. Nothing but prose: the cut is in prose, the fragment is the text.
    ("pure prose", "the answer is 4", "prose", "the answer is 4"),
    # 2. Cut inside an open block: unterminated reasoning, returned RAW.
    ("open think", "<think>weighing the op", "reasoning", "<think>weighing the op"),
    # 3. Closed pair then prose: the pair is stripped, the cut is in prose.
    ("closed then prose", "<think>done</think>the answer is",
     "prose", "the answer is"),
    # 4. MIXED — a closed pair, prose, then a second block left open. The naive
    #    "does it contain <think>" test passes on shape 3 too; only removing the
    #    closed pair first separates them.
    ("mixed", "<think>a</think>partial answer<think>second thought",
     "reasoning", "<think>a</think>partial answer<think>second thought"),
    # 5. Cut inside the CLOSING tag: the pair never closes, so it is open.
    ("cut in closing tag", "<think>reasoning</thi",
     "reasoning", "<think>reasoning</thi"),
    # 6. Cut inside the OPENING tag: there is no "<think>" left to find, so this
    #    is classified prose and the broken tag stays in the fragment. The
    #    benign direction on purpose — a few stray characters surface as prose,
    #    whereas the opposite error would file a real answer under "reasoning"
    #    and hide it from the reader entirely.
    ("mid-tag cut", "the answer is 4 <thi", "prose", "the answer is 4 <thi"),
    # 7. TWO closed pairs then prose. extract_think_block matches the first pair
    #    only; reusing it here would leave the second "<think>" behind and call
    #    this reasoning. Every closed pair must go.
    ("two closed pairs", "<think>a</think>mid<think>b</think>end",
     "prose", "midend"),
    # 8. A block spanning newlines is still closed (DOTALL).
    ("multiline block", "<think>line one\nline two</think>after", "prose", "after"),
    # 9. No content at all: no fragment, so nothing is described.
    ("no content", "", None, None),
])
def test_partial_tail_shapes(label, content, kind, fragment):
    assert classify_partial_tail(content) == (fragment, kind)


# ============================================================================
# Budget-cut comparator
# ============================================================================

class TestBudgetCutSummary:

    def test_absent_when_no_turn_was_reduced(self):
        events = [_reduced(1000, 1000, branch="full"),
                  _reduced(1000, None, branch="infeasible")]
        assert summarize_budget_cut(events) is None
        assert summarize_budget_cut([]) is None
        assert summarize_budget_cut(None) is None

    def test_selection_is_by_relative_not_absolute_reduction(self):
        # 400 off 4000 is the bigger absolute cut; 400 off 500 is the deeper one.
        events = [_reduced(4000, 3600), _reduced(500, 100)]
        assert summarize_budget_cut(events) == {
            "requested_max_tokens": 500, "effective_max_tokens": 100,
            "affected_turn_count": 2,
        }

    def test_equal_relative_reduction_breaks_to_the_larger_absolute(self):
        # Both are exactly half; the 2000-token loss is the one that hurt.
        events = [_reduced(1000, 500), _reduced(4000, 2000)]
        assert summarize_budget_cut(events)["requested_max_tokens"] == 4000

    def test_a_full_tie_reports_the_tied_cut_once(self):
        events = [_reduced(1000, 500), _reduced(1000, 500)]
        summary = summarize_budget_cut(events)
        assert (summary["requested_max_tokens"],
                summary["effective_max_tokens"]) == (1000, 500)
        assert summary["affected_turn_count"] == 2

    def test_a_full_tie_resolves_to_the_first_occurrence(self):
        """Structural, because under this schema it cannot be behavioural.

        Equal relative AND equal absolute reduction forces equal requested and
        equal effective, so two fully tied turns are value-identical and the
        summary's three keys cannot tell first from last. The tie-break is a
        determinism rule with no observable output, so it is pinned where it
        actually lives: the ranking key negates the index, which makes max()
        resolve a tie to the EARLIEST turn. Flipping it to `index` passes every
        behavioural test in this class and would still be a contract change.
        """
        tree = ast.parse(textwrap.dedent(
            inspect.getsource(result_envelope.summarize_budget_cut)
        ))
        code = ast.unparse(tree)           # docstrings kept, comments gone
        assert "max(enumerate(rankable)" in code
        assert "-index)" in code and "absolute, index)" not in code

    def test_affected_turn_count_counts_only_reduced_turns(self):
        events = [_reduced(1000, 1000, branch="full"), _reduced(1000, 400),
                  _reduced(800, 700), _reduced(0, 0, branch="infeasible")]
        assert summarize_budget_cut(events)["affected_turn_count"] == 2


# ============================================================================
# Case 3 wiring — the fragment is reported, the invariant is untouched
# ============================================================================

class TestFinishLengthReportsItsFragment:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_length_carries_the_partial_and_still_has_no_final_answer(
        self, mock_llm, mock_preflight,
    ):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _length_response("<think>hmm</think>the answer is")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "finish_length"
        assert result.final_answer is None          # the invariant, unmoved
        assert result.error                          # status stays error
        assert result.partial_content == "the answer is"
        assert result.partial_tail_kind == "prose"

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_a_stop_turn_carries_no_partial(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.final_answer == "done"
        assert result.partial_content is None
        assert result.partial_tail_kind is None
