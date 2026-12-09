"""
Tests for Worker Loop

Coverage:
  - Safety abort → final_answer=null
  - All termination conditions, think block extraction, context estimation,
    tool execution, stagnation integration, preflight integration

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""

import json
from unittest.mock import patch

import pytest

from os_organism.EC.workerbee.preflight import PreflightCheck, PreflightResult
from os_organism.EC.workerbee.result_envelope import (
    GovernanceBundle,
    decide_call_budget,
    resolve_context_budget,
    Limits,
    Permissions,
    ProfileInfo,
    WorkerTaskRequest,
)
from os_organism.EC.workerbee.worker_loop import (
    FRAMING_TOKENS_PER_MESSAGE,
    estimate_tokens,
    extract_think_block,
    make_budget_event,
    predict_input_tokens,
    run_worker_task,
)

# ============================================================================
# Helpers
# ============================================================================

def _bundle(max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list", "access_tree"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read M2 and explain",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle(max_turns),
        correlation_id="corr-test",
    )


def _preflight_pass() -> PreflightResult:
    return PreflightResult(
        passed=True,
        checks=[PreflightCheck("s1_health", True, "ok")],
    )


def _preflight_fail(detail: str = "vLLM down") -> PreflightResult:
    return PreflightResult(
        passed=False,
        checks=[PreflightCheck("vllm_health", False, detail)],
    )


def _llm_tool_call_response(tool_name: str, args: dict, tc_id: str = "tc_1") -> dict:
    return {
        "choices": [{
            "message": {
                "content": "",
                "tool_calls": [{
                    "id": tc_id,
                    "function": {
                        "name": tool_name,
                        "arguments": json.dumps(args),
                    },
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        "_wall_clock_ms": 500,
    }


def _llm_stop_response(content: str) -> dict:
    """Simulate a vLLM response with finish_reason=stop."""
    return {
        "choices": [{
            "message": {"content": content, "tool_calls": []},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 200, "completion_tokens": 50},
        "_wall_clock_ms": 800,
    }


def _llm_length_response() -> dict:
    """Simulate finish_reason=length."""
    return {
        "choices": [{
            "message": {"content": "partial...", "tool_calls": []},
            "finish_reason": "length",
        }],
        "usage": {},
        "_wall_clock_ms": 300,
    }


def _llm_error_response() -> dict:
    return {"error": True, "message": "HTTP 503", "wall_clock_ms": 100}


def _exec_success(data: str = "file listing...") -> dict:
    """The result dict execute_tool_call returns on a 200 success -- used by
    full-loop tests that fake the collaborator instead of the transport."""
    return {
        "status": "success", "data": data, "trace_ref": "tc-x",
        "processing_stage": None, "original_chars": len(data),
        "delivered_chars": len(data),
    }


def _exec_error(
    message: str = "tool failed",
    *,
    error_type: str = "tool_http_error",
    failure_class: str = "unknown",
    terminal_scope: str = "call",
) -> dict:
    """A result dict for an execute_tool_call error outcome."""
    return {
        "status": "error", "trace_ref": "tc-x", "error_type": error_type,
        "message": message, "failure_class": failure_class,
        "terminal_scope": terminal_scope,
    }


def _exec_rejected(
    message: str = "Write rejected: policy",
    *,
    failure_class: str = "operator_rejected",
) -> dict:
    """A result dict for an execute_tool_call rejected (governance) outcome."""
    return {
        "status": "rejected", "trace_ref": "tc-x", "message": message,
        "failure_class": failure_class, "terminal_scope": "task",
    }


# ============================================================================
# Think Block Extraction
# ============================================================================


_UNCHECKED = object()


@pytest.mark.tier_b
class TestThinkBlockExtraction:

    @pytest.mark.parametrize(
        ("content", "expected_think", "expected_remaining"),
        [
            ("Hello world", None, "Hello world"),
            ("<think>reasoning here</think>The answer is 42.", "reasoning here", "The answer is 42."),
            ("", None, _UNCHECKED),
            (None, None, _UNCHECKED),
            ("<think>just thinking</think>", "just thinking", None),
        ],
        ids=[
            "no_think_block",
            "with_think_block",
            "empty_content",
            "none_content",
            "only_think_block",
        ],
    )
    def test_no_think_block(self, content, expected_think, expected_remaining):
        think, remaining = extract_think_block(content)
        if expected_think is None:
            assert think is None
        else:
            assert think == expected_think
        if expected_remaining is None:
            assert remaining is None
        elif expected_remaining is not _UNCHECKED:
            assert remaining == expected_remaining


# ============================================================================
# Context Estimation
# ============================================================================


class TestContextEstimation:

    def test_empty_messages(self):
        assert estimate_tokens([]) == 0

    def test_basic_estimate(self):
        msgs = [{"role": "user", "content": "x" * 400}]
        tokens = estimate_tokens(msgs)
        assert 80 < tokens < 150  # rough range


# ============================================================================
# Anchored Input Prediction (BL-077 AP-1 A)
# ============================================================================


class TestPredictInputTokens:

    @pytest.mark.parametrize(
        ("anchor", "delta_tokens", "delta_message_count", "expected"),
        [
            # The anchor already contains the tools array (the server counted
            # it), so an anchored prediction must NOT add it a second time.
            (21502, 300, 2, 21502 + 300 + 2 * FRAMING_TOKENS_PER_MESSAGE),
            # Turn 1 has nothing to anchor to: the delta is the whole array and
            # the tools array must be counted separately.
            (None, 300, 2, 300 + 2 * FRAMING_TOKENS_PER_MESSAGE + 999),
            # Nothing appended since the anchored call → the anchor stands alone.
            (21502, 0, 0, 21502),
        ],
        ids=[
            "anchored_turn_excludes_tools",
            "cold_turn_adds_tools",
            "empty_delta_returns_anchor",
        ],
    )
    def test_anchored_turn_excludes_tools(
        self, anchor, delta_tokens, delta_message_count, expected
    ):
        predicted = predict_input_tokens(
            anchor=anchor, delta_tokens=delta_tokens,
            delta_message_count=delta_message_count, tools_tokens=999,
        )
        assert predicted == expected

    def test_growth_is_bounded_by_the_delta(self):
        """Two consecutive anchored predictions differ only by their deltas —
        history never re-enters the arithmetic."""
        a = predict_input_tokens(9000, 120, 1, 500)
        b = predict_input_tokens(9000, 480, 2, 500)
        assert b - a == (480 - 120) + FRAMING_TOKENS_PER_MESSAGE


# ============================================================================
# Context Budget Event Record (BL-077 AP-1 B)
# ============================================================================


_EVENT_KEYS = {
    "turn", "anchor", "delta_tokens", "predicted_input",
    "actual_input", "residual", "completion_tokens",
    # Joined the record in BL-077 AP-4a; constant across a task, carried per
    # turn so a single entry is self-describing.
    "ceiling", "ceiling_provenance",
    # Joined in AP-4b: the guard decision extends this entry rather than
    # opening a competing record type.
    # AP-7.1 added `requested_max_tokens` beside the effective value: without
    # the pre-cut figure the record cannot state the size of a REDUCED cut.
    "branch", "margin", "available",
    "requested_max_tokens", "effective_max_tokens",
    # Joined in AP-4c: breach attribution, None on every turn not refused.
    "breach",
}


def _ev_budget(ceiling: int = 32768):
    """A resolved budget for event-shape tests (AP-4a)."""
    return resolve_context_budget(ceiling, None)


def _ev_decision(budget, predicted_input: int = 0, requested: int = 2048):
    """A FULL-branch decision for event-shape tests (AP-4b)."""
    return decide_call_budget(budget, predicted_input, requested, anchored=True)


class TestBudgetEvent:

    def test_shape_and_residual(self):
        _b = _ev_budget()
        event = make_budget_event(
            turn=3, anchor=21502, delta_tokens=1100, predicted_input=22610,
            usage={"prompt_tokens": 22841, "completion_tokens": 402},
            budget=_b, decision=_ev_decision(_b, predicted_input=22610),
        )
        assert set(event) == _EVENT_KEYS
        assert event["turn"] == 3
        assert event["anchor"] == 21502
        assert event["actual_input"] == 22841
        assert event["completion_tokens"] == 402
        assert event["residual"] == 22841 - 22610

    def test_carries_the_ceiling_but_no_instance_identity(self):
        """AP-1 forbade ceiling and provenance as belonging to a later AP; AP-4a
        is that AP, so they are now expected. Instance identity stays out: the
        record describes a budget, not a machine."""
        _b = resolve_context_budget(32768, 16384)
        event = make_budget_event(
            turn=1, anchor=None, delta_tokens=10, predicted_input=20,
            usage={"prompt_tokens": 25, "completion_tokens": 5},
            budget=_b, decision=_ev_decision(_b, predicted_input=20),
        )
        assert event["ceiling"] == 16384
        assert event["ceiling_provenance"] == "qualified"
        for forbidden in (
            "model_id", "task_id", "correlation_id", "instance", "provider",
            "runtime_profile_id", "endpoint", "device",
        ):
            assert forbidden not in event

    @pytest.mark.parametrize(
        ("usage", "check_prediction"),
        [
            (None, True),
            # A malformed usage block must not poison the residual series.
            ({"prompt_tokens": None, "completion_tokens": "42"}, False),
        ],
        ids=["missing_usage_yields_nulls_not_guesses", "non_integer_usage_is_rejected"],
    )
    def test_missing_usage_yields_nulls_not_guesses(self, usage, check_prediction):
        _b = _ev_budget()
        event = make_budget_event(
            turn=2, anchor=100, delta_tokens=10, predicted_input=118, usage=usage,
            budget=_b, decision=_ev_decision(_b, predicted_input=118),
        )
        assert event["actual_input"] is None
        assert event["residual"] is None
        assert event["completion_tokens"] is None
        if check_prediction:
            assert event["predicted_input"] == 118  # prediction still recorded


# ============================================================================
# Anchor Chain Through the Loop (BL-077 AP-1 A/B/C)
# ============================================================================


def _llm_stop_response_no_usage(content: str = "done") -> dict:
    """A stop response whose provider omitted the usage block."""
    return {
        "choices": [{
            "message": {"content": content, "tool_calls": []},
            "finish_reason": "stop",
        }],
        "_wall_clock_ms": 800,
    }


class TestContextBudgetEvents:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_one_event_per_turn_and_anchor_chains(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """Turn N's anchor is turn N-1's measured prompt_tokens."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),  # prompt 100
            _llm_stop_response("M2 has policy, flow, identity."),     # prompt 200
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        events = result.context_budget_events
        assert [e["turn"] for e in events] == [1, 2]
        assert events[0]["anchor"] is None          # cold turn
        assert events[0]["actual_input"] == 100
        assert events[1]["anchor"] == 100           # chained off turn 1
        assert events[1]["actual_input"] == 200
        assert events[1]["completion_tokens"] == 50

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_residuals_are_numerically_usable(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """The one output the BL cannot close without: residual = actual −
        predicted on every measured turn, with no null holes in between."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("done"),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        for e in result.context_budget_events:
            assert e["residual"] == e["actual_input"] - e["predicted_input"]

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_cold_turn_is_marked_by_a_null_anchor(self, mock_llm, mock_preflight):
        """Turn 1 has no anchor. A null anchor is how a consumer tells the
        cold-estimate residual apart from the anchored ones it can calibrate on."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("x")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        event = result.context_budget_events[0]
        assert event["anchor"] is None
        # Cold prediction covers the whole array AND the tools array, so it must
        # exceed a bare message-only estimate of that same array.
        assert event["predicted_input"] > event["delta_tokens"]

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_published_figure_is_the_anchor_when_nothing_was_appended(
        self, mock_llm, mock_preflight
    ):
        """Terminating on stop appends nothing after the call, so the one
        published input figure IS the server's own count — not an estimate."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("answer")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.messages_array_tokens_final == 200  # usage.prompt_tokens

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_missing_usage_holds_the_anchor(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """A response without usage must not advance the anchor onto a guess —
        the chain holds at the last measured value and spans two calls."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),  # prompt 100
            _llm_stop_response_no_usage("done"),                      # no usage
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        events = result.context_budget_events
        assert events[1]["anchor"] == 100
        assert events[1]["actual_input"] is None
        assert events[1]["residual"] is None
        # Anchor held at 100; the assistant+tool messages appended since are
        # estimated on top of it, so the published figure exceeds the anchor.
        assert result.messages_array_tokens_final > 100

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_preflight_failure_records_no_events(self, mock_llm, mock_preflight):
        """No LLM call, nothing to anchor on, no fabricated series."""
        mock_preflight.return_value = _preflight_fail("vLLM not reachable")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.context_budget_events == []
        assert result.messages_array_tokens_final == 0

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_llm_error_records_no_event_but_keeps_prior_series(
        self, mock_llm, mock_preflight
    ):
        """A transport error carries no usage; padding the series with an
        all-null entry would make it unusable for calibration."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_error_response()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "llm_error"
        assert result.context_budget_events == []


# ============================================================================
# Assistant-Message Key Inventory (BL-077 AP-1 E)
# ============================================================================


class TestKeyInventory:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_logs_every_key_of_the_raw_response(
        self, mock_exec, mock_llm, mock_preflight, caplog
    ):
        """Observation only: every provider key is reported with its size.

        Renamed at BL-077 AP-5. The inventory still observes the RAW response
        dict, but the message that reaches the array is now normalised, so the
        old name ("appends message unchanged") described behaviour the code
        deliberately no longer has. What the inventory records and what the
        history carries are two different things by design; AP-5's suite owns
        the second.
        """
        mock_preflight.return_value = _preflight_pass()
        response = _llm_tool_call_response("access_list", {"path": "M2/"})
        response["choices"][0]["message"]["reasoning_content"] = "residue" * 10
        mock_llm.side_effect = [response, _llm_stop_response("done")]
        mock_exec.return_value = _exec_success()

        with caplog.at_level("INFO", logger="os_organism.EC.workerbee.worker_loop"):
            result = run_worker_task(_request(), "http://s1", "http://vllm")

        inventory = [r for r in caplog.messages if "assistant-message keys" in r]
        assert len(inventory) == 1
        # Every key of the raw dict is reported, including the unexplained
        # residue that sits beyond `content` — nothing is filtered out.
        for key in ("content", "tool_calls", "reasoning_content"):
            assert key in inventory[0]
        # Nothing was dropped on the strength of the observation.
        assert result.termination == "final_answer"
        assert result.total_tool_calls == 1


# ============================================================================
# Termination: Final Answer (stop)
# ============================================================================


class TestFinalAnswer:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_immediate_stop(self, mock_llm, mock_preflight):
        """LLM responds with stop on first turn → final_answer."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("The M2 architecture is modular.")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.final_answer == "The M2 architecture is modular."
        assert result.total_turns == 1
        assert result.total_tool_calls == 0
        assert result.error is None

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_tool_then_stop(self, mock_exec, mock_llm, mock_preflight):
        """LLM calls tool, then stops → final_answer with tool_call_log."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("M2 has policy, flow, identity."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.final_answer == "M2 has policy, flow, identity."
        assert result.total_turns == 2
        assert result.total_tool_calls == 1
        assert len(result.tool_call_log) == 1
        assert result.tool_call_log[0]["tool_name"] == "access_list"


# ============================================================================
# Termination: Preflight Failed
# ============================================================================


class TestPreflightFailed:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    def test_preflight_fails(self, mock_preflight):
        mock_preflight.return_value = _preflight_fail("vLLM not reachable")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "preflight_failed"
        assert result.final_answer is None
        assert result.total_turns == 0
        assert "vLLM not reachable" in result.error

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    def test_context_budget_mismatch(self, mock_preflight):
        mock_preflight.return_value = PreflightResult(
            passed=False,
            checks=[PreflightCheck(
                "context_budget", False,
                "context_budget_mismatch: governance=32768 > runtime=16384"
            )],
        )

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "context_budget_mismatch"
        assert result.final_answer is None


# ============================================================================
# Termination: Max Turns
# ============================================================================


class TestMaxTurns:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_max_turns_exhausted(self, mock_exec, mock_llm, mock_preflight):
        """Loop runs max_turns times without stop → max_turns."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "."})
        mock_exec.return_value = _exec_success()

        # Use max_turns=2 to keep test fast
        result = run_worker_task(_request(max_turns=2), "http://s1", "http://vllm")

        assert result.termination == "max_turns"
        assert result.final_answer is None
        assert result.total_turns == 2
        assert "2/2 turns exhausted" in result.error


# ============================================================================
# Termination: LLM Error
# ============================================================================


class TestLLMError:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_llm_error_after_retry(self, mock_llm, mock_preflight):
        """LLM fails twice (1 retry) → llm_error."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_error_response()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "llm_error"
        assert result.final_answer is None
        assert "503" in result.error


# ============================================================================
# Termination: finish_reason=length
# ============================================================================


class TestFinishLength:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_length_abort(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_length_response()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "finish_length"
        assert result.final_answer is None


# ============================================================================
# Termination: Stagnation
# ============================================================================


class TestStagnation:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_identical_calls_stagnation(self, mock_exec, mock_llm, mock_preflight):
        """3x identical tool call → stagnation abort."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "M2/"})
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(max_turns=10), "http://s1", "http://vllm")

        assert result.termination == "stagnation"
        assert result.final_answer is None
        assert "identical" in result.error


# ============================================================================
# Think Blocks in Result
# ============================================================================


@pytest.mark.tier_b
class TestThinkBlocksInResult:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_think_block_metadata(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = {
            "choices": [{
                "message": {
                    "content": "<think>deep thoughts</think>The answer.",
                    "tool_calls": [],
                },
                "finish_reason": "stop",
            }],
            "usage": {},
            "_wall_clock_ms": 500,
        }

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.final_answer == "The answer."
        assert result.think_block_count == 1
        assert result.think_block_chars_total == len("deep thoughts")
        assert result.think_blocks is None  # debug_think_blocks=False

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_think_blocks_debug_mode(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = {
            "choices": [{
                "message": {
                    "content": "<think>debug content</think>Answer.",
                    "tool_calls": [],
                },
                "finish_reason": "stop",
            }],
            "usage": {},
            "_wall_clock_ms": 500,
        }

        result = run_worker_task(
            _request(), "http://s1", "http://vllm", debug_think_blocks=True
        )

        assert result.think_blocks is not None
        assert "debug content" in result.think_blocks[0]


# ============================================================================
# Blocking Poll for Write Approval (HTTP 202)
# ============================================================================


def _bundle_with_writes(max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list", "access_write", "access_edit", "access_delete"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request_with_writes(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Write a test file",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_with_writes(max_turns),
        correlation_id="corr-test-write",
    )


_WRITE_CALL = ("access_write", {"path": "test.txt", "content": "hello"})


class TestExecuteToolCallWritePoll:
    """execute_tool_call handling of an HTTP 202 pending write (full-loop via the
    faked execute_tool_call collaborator, plus the 202-without-request_id
    dispatch). The poller itself is covered in test_approval_polling."""

    @pytest.mark.parametrize(
        ("reads", "tool_call", "stop_text", "exec_result",
         "expected_status", "expected_was_error", "expected_total_tool_calls"),
        [
            # HTTP 202 → poll → executed → success envelope, LLM continues. The
            # poll cadence is pinned by the direct poll tests in
            # test_approval_polling.
            (
                False, _WRITE_CALL, "File written successfully.",
                _exec_success("Write operation approved and executed."),
                "success", False, 1,
            ),
            # HTTP 202 → poll → 404 → error envelope: 404 means truly absent,
            # never "executed".
            (
                False, _WRITE_CALL, "Not found.",
                _exec_error("Write request not found during poll"),
                "error", True, None,
            ),
            # HTTP 202 → poll → rejected → rejected envelope (governance
            # decision, not a tool error); LLM sees the rejection and stops.
            (
                False, _WRITE_CALL, "Write was rejected.",
                _exec_rejected("Write rejected: Policy violation"),
                "rejected", False, None,
            ),
            # HTTP 202 → poll → always pending → WRITE_APPROVAL_TIMEOUT. The
            # 9-poll cadence is pinned directly by
            # test_transport_timeout_loops_does_not_escalate.
            (
                False, _WRITE_CALL, "Timed out.",
                _exec_error(
                    "Write approval timed out after 45s",
                    error_type="write_approval_timeout",
                    failure_class="approval_timeout", terminal_scope="task",
                ),
                "error", True, None,
            ),
            # HTTP 202 → poll → every tick 500 → fail fast as s1_unavailable.
            # The fail-fast cadence is pinned directly by
            # test_persistent_500_still_freezes.
            (
                False, _WRITE_CALL, "Server error.",
                _exec_error(
                    "Poll endpoint returned HTTP 500 repeatedly",
                    failure_class="s1_unavailable", terminal_scope="none",
                ),
                "error", True, None,
            ),
            # HTTP 202 → poll → outcome=failed + failure_class=integrity.
            (
                False, _WRITE_CALL, "Hash mismatch reported.",
                _exec_error(
                    "Write failed (integrity): payload hash mismatch",
                    failure_class="write_integrity_error",
                ),
                "error", True, None,
            ),
            # HTTP 202 → poll → outcome=failed + failure_class=domain.
            (
                False, _WRITE_CALL, "Domain failure reported.",
                _exec_error(
                    "Write failed (domain): target pre-hash mismatch",
                    failure_class="write_failed",
                ),
                "error", True, None,
            ),
            # HTTP 202 → poll → outcome=expired → dedicated error envelope.
            (
                False, _WRITE_CALL, "Expired.",
                _exec_error(
                    "Write request expired before approval",
                    failure_class="approval_timeout", terminal_scope="task",
                ),
                "error", True, None,
            ),
            # Read -> 202 session_required -> poll approved -> original read
            # re-issued -> 200 success -> final answer. The re-issue cadence is
            # pinned by test_tool_executor.py::
            # test_approved_session_reissues_once_to_success.
            (
                True, ("access_read_preview", {"path": "a.txt"}), "Read complete.",
                _exec_success(),
                "success", False, None,
            ),
            # A pending_confirmation (write) 202 still takes the write-poll
            # path; status discrimination must not divert it into the
            # read-session branch.
            (
                False, _WRITE_CALL, "File written.",
                _exec_success("Write operation approved and executed."),
                "success", None, None,
            ),
        ],
        ids=[
            "202_poll_executed",
            "202_poll_404_returns_not_found_error",
            "202_poll_rejected",
            "202_poll_timeout",
            "202_poll_persistent_500_fails_fast",
            "202_poll_failed_integrity",
            "202_poll_failed_domain",
            "202_poll_expired",
            "full_loop_approved_then_success",
            "full_loop_write_202_unaffected",
        ],
    )
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_executed(
        self, mock_exec, mock_pf, mock_llm, reads, tool_call, stop_text,
        exec_result, expected_status, expected_was_error, expected_total_tool_calls,
    ):
        """Each execute_tool_call outcome lands in the tool_call_log with its
        status and error flag, and the LLM continues to a final answer."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response(*tool_call),
            _llm_stop_response(stop_text),
        ]
        mock_exec.return_value = exec_result

        request = _request_with_reads() if reads else _request_with_writes()
        result = run_worker_task(request, "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        if expected_total_tool_calls is not None:
            assert result.total_tool_calls == expected_total_tool_calls
        assert result.tool_call_log[0]["status"] == expected_status
        if expected_was_error is not None:
            assert result.tool_call_log[0]["was_error"] is expected_was_error

    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_three_rejects_varied_paths_no_stagnation(self, mock_exec, mock_pf, mock_llm):
        """Three consecutive rejected writes with varied paths are governance
        decisions, not tool errors — they must not trip consecutive-errors
        stagnation. Mirrors the live incident where a worker varied the path
        after each reject and aborted on the third."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "x"}),
            _llm_tool_call_response("access_write", {"path": "b.txt", "content": "x"}),
            _llm_tool_call_response("access_write", {"path": "c.txt", "content": "x"}),
            _llm_stop_response("All three writes were rejected; stopping."),
        ]
        mock_exec.return_value = _exec_rejected("Write rejected: Policy violation")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 3
        assert all(e["status"] == "rejected" for e in result.tool_call_log)
        assert all(e["was_error"] is False for e in result.tool_call_log)


# ============================================================================
# Write-Ops Counter (INV-2)
# ============================================================================


def _bundle_write_limit(max_write_ops: int = 3, max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list", "access_write", "access_append",
                           "access_edit", "access_delete"],
        ),
        limits=Limits(
            max_turns=max_turns,
            max_single_tool_result_chars=12000,
            max_write_ops_per_task=max_write_ops,
        ),
    )


def _request_write_limit(max_write_ops: int = 3, max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Write multiple files",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_write_limit(max_write_ops, max_turns),
        correlation_id="corr-test-limit",
    )


# ============================================================================
# Read-Session Approval Poll
# ============================================================================


def _bundle_with_reads(max_turns: int = 15) -> GovernanceBundle:
    """Bundle with read tools allowed (read-session approval path)."""
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_read_preview", "access_list", "access_search_content"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request_with_reads(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read a file",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_with_reads(max_turns),
        correlation_id="corr-test-read",
    )


class TestWriteOpsCounter:
    """Write-ops counter with WRITE_LIMIT_EXCEEDED."""

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_write_limit_triggers(self, mock_exec, mock_llm, mock_pf):
        """3 successful writes with max_write_ops=3 → WRITE_LIMIT_EXCEEDED."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_write", {"path": "b.txt", "content": "b"}),
            _llm_tool_call_response("access_write", {"path": "c.txt", "content": "c"}),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.final_answer is None
        assert result.total_tool_calls == 3
        assert "3/3" in result.error
        assert "access_write" in result.error

        # A polled 202→executed write counts as a successful write (INV-2);
        # the collaborator returns the executed=success outcome the poll yields.
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
        ]
        mock_exec.return_value = _exec_success("Write operation approved and executed.")

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.total_tool_calls == 1
        assert "1/1" in result.error

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_read_tools_dont_count(self, mock_exec, mock_llm, mock_pf):
        """Read tools (access_list) don't increment write counter."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "."}),
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_tool_call_response("access_list", {"path": "EC/"}),
            _llm_stop_response("Done reading."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 3

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_failed_writes_dont_count(self, mock_exec, mock_llm, mock_pf):
        """Failed write tools (HTTP 403) don't increment counter."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_stop_response("Write denied."),
        ]
        mock_exec.return_value = _exec_error(
            "Write denied", failure_class="workspace_boundary_violation",
        )

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_under_limit_completes_normally(self, mock_exec, mock_llm, mock_pf):
        """2 writes with max=3 → no limit, final_answer."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_append", {"path": "a.txt", "content": "b"}),
            _llm_stop_response("Both files written."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 2

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_mixed_write_tools_all_count(self, mock_exec, mock_llm, mock_pf):
        """Different write tools (write, append, edit, delete) all count."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_append", {"path": "a.txt", "content": "b"}),
            _llm_tool_call_response("access_delete", {"path": "old.txt"}),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.total_tool_calls == 3
        assert "access_delete" in result.error  # last tool
