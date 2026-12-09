"""The pre-call context budget cascade."""

import json
from unittest.mock import patch

import pytest

from os_organism.EC.workerbee.result_envelope import (
    BudgetBranch,
    Termination,
    WorkerErrorType,
    decide_call_budget,
    resolve_context_budget,
)
from os_organism.EC.workerbee.worker_loop import run_worker_task

from .test_bl077_ap4a_ceiling import _request
from .test_worker_loop import (
    _exec_success,
    _llm_stop_response,
    _llm_tool_call_response,
    _preflight_pass,
)

# Fixture profile: max_tokens=2048; AP-4a defaults MIN_OUTPUT=1024,
# MARGIN 512 anchored / 2048 anchor-less (BL-130 AP-5a restored 512).
REQUESTED = 2048
MIN_OUTPUT = 1024
MARGIN_ANCHORED = 512
MARGIN_ANCHORLESS = 2048


def _params(ceiling: int = 32768):
    return resolve_context_budget(ceiling, None)


def _decide(ceiling, predicted_input, requested=REQUESTED, anchored=True):
    return decide_call_budget(
        _params(ceiling), predicted_input, requested, anchored=anchored
    )


# ============================================================================
# A — the three branches, driven directly across the full range
# ============================================================================


class TestCascadeArithmetic:
    """Branch coverage is proven here, not by a live run: the reduced band is
    exactly max_tokens - MIN_OUTPUT = 1024 tokens wide for this profile, and a
    single capped tool result is far larger, so an integration run can step
    straight over it."""

    def test_full_when_everything_fits(self):
        d = _decide(32768, predicted_input=1000)
        assert d.branch == BudgetBranch.FULL.value
        assert d.effective_max_tokens == REQUESTED

    def test_reduced_spends_output_down_instead_of_refusing(self):
        """Output is the free variable: capacity that is genuinely usable must
        not be discarded by reserving the full request unconditionally."""
        # ceiling - predicted - margin = 4000 - 1000 - 512 = 2488 -> FULL
        # ceiling - predicted - margin = 3000 - 1000 - 512 = 1488 -> REDUCED
        d = _decide(3000, predicted_input=1000)
        assert d.branch == BudgetBranch.REDUCED.value
        assert d.effective_max_tokens == 1488

    def test_infeasible_below_the_output_floor(self):
        d = _decide(2144, predicted_input=1000)
        assert d.available == 632
        assert d.branch == BudgetBranch.INFEASIBLE.value
        assert d.effective_max_tokens is None

    def test_full_range_sweep_matches_the_declared_arithmetic(self):
        """Drive predicted_input across the whole span and check every turn
        against the cascade as specified, rung by rung."""
        ceiling = 8192
        for predicted in range(0, ceiling + MARGIN_ANCHORED + 64, 7):
            d = _decide(ceiling, predicted)
            available = ceiling - predicted - MARGIN_ANCHORED
            assert d.available == available
            if available >= REQUESTED:
                assert d.branch == "full" and d.effective_max_tokens == REQUESTED
            elif available >= MIN_OUTPUT:
                assert d.branch == "reduced" and d.effective_max_tokens == available
            else:
                assert d.branch == "infeasible" and d.effective_max_tokens is None

    def test_every_feasible_turn_respects_the_runtime_constraint(self):
        """Fact 1: the runtime binds input and output together, and the
        production death overshot by one token. On every feasible branch
        input + max_tokens must sit at or below the ceiling, with the margin
        still unspent."""
        ceiling = 8192
        for predicted in range(0, ceiling + 64, 3):
            d = _decide(ceiling, predicted)
            if d.feasible:
                assert predicted + d.effective_max_tokens <= ceiling - d.margin
                assert predicted + d.effective_max_tokens <= ceiling

    def test_all_three_branches_are_reachable_in_one_sweep(self):
        seen = {
            _decide(8192, p).branch
            for p in range(0, 8192 + MARGIN_ANCHORED + 64, 7)
        }
        assert seen == {"full", "reduced", "infeasible"}


class TestBranchBoundaries:

    @pytest.mark.parametrize("ceiling,predicted,available,branch,effective", [
        # available == requested is FULL, not REDUCED.
        pytest.param(REQUESTED + 1000 + MARGIN_ANCHORED, 1000, REQUESTED,
                     "full", None, id="exactly_enough_is_full"),
        pytest.param(REQUESTED + 1000 + MARGIN_ANCHORED - 1, 1000, REQUESTED - 1,
                     "reduced", REQUESTED - 1, id="one_token_short_is_reduced"),
        pytest.param(MIN_OUTPUT + 1000 + MARGIN_ANCHORED, 1000, MIN_OUTPUT,
                     "reduced", MIN_OUTPUT, id="exactly_the_floor_is_reduced"),
        pytest.param(MIN_OUTPUT + 1000 + MARGIN_ANCHORED - 1, 1000, MIN_OUTPUT - 1,
                     "infeasible", None, id="one_token_below_the_floor_is_infeasible"),
        # available=None: headroom is asserted negative rather than exact.
        pytest.param(1000, 5000, None,
                     "infeasible", None, id="negative_headroom_is_infeasible"),
    ])
    def test_exactly_enough_is_full(
        self, ceiling, predicted, available, branch, effective
    ):
        d = _decide(ceiling, predicted_input=predicted)
        if available is None:
            assert d.available < 0
        else:
            assert d.available == available
        assert d.branch == branch
        if effective is not None:
            assert d.effective_max_tokens == effective

    def test_reduced_band_width_is_requested_minus_floor(self):
        """The band the invariant warns about: narrow enough for one tool
        result to jump clean over it."""
        ceiling = 8192
        band = [
            p for p in range(0, ceiling + MARGIN_ANCHORED)
            if _decide(ceiling, p).branch == "reduced"
        ]
        assert len(band) == REQUESTED - MIN_OUTPUT == 1024

    def test_a_small_request_is_served_in_full_below_the_floor(self):
        """A profile asking for less than MIN_OUTPUT is honoured, not refused:
        the floor bounds what the guard will *cut to*, not what a caller may
        ask for."""
        d = _decide(3000, predicted_input=1000, requested=500)
        assert d.available == 1488
        assert d.branch == "full"
        assert d.effective_max_tokens == 500


# ============================================================================
# Margin split: anchor-less applies to the first call only
# ============================================================================


class TestMarginSplit:

    def test_anchorless_uses_the_larger_margin(self):
        assert _decide(8192, 1000, anchored=False).margin == MARGIN_ANCHORLESS
        assert _decide(8192, 1000, anchored=True).margin == MARGIN_ANCHORED

    def test_the_margin_is_the_only_difference(self):
        a = _decide(8192, 1000, anchored=True)
        u = _decide(8192, 1000, anchored=False)
        assert a.available - u.available == MARGIN_ANCHORLESS - MARGIN_ANCHORED

    def test_anchorless_can_flip_a_branch(self):
        """The measured anchor-less residual is an order of magnitude larger
        (640 vs 72), so the margin difference is not cosmetic: the same ceiling
        and the same prediction land on different branches."""
        # 1536 tokens of margin difference is wide enough to skip a whole band.
        ceiling = 1000 + MARGIN_ANCHORLESS + MIN_OUTPUT - 1
        assert _decide(ceiling, 1000, anchored=False).branch == "infeasible"
        assert _decide(ceiling, 1000, anchored=True).branch == "full"

    def test_anchorless_can_flip_infeasible_to_reduced(self):
        """The narrower flip, landing in the middle band."""
        ceiling = 3012
        assert _decide(ceiling, 1000, anchored=False).available == -36
        assert _decide(ceiling, 1000, anchored=False).branch == "infeasible"
        anchored = _decide(ceiling, 1000, anchored=True)
        assert anchored.available == 1500
        assert anchored.branch == "reduced"
        assert anchored.effective_max_tokens == 1500

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_only_the_first_call_is_anchorless_in_the_loop(
        self, mock_exec, mock_llm, mock_preflight
    ):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("done"),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://v")

        margins = [e["margin"] for e in result.context_budget_events]
        assert margins == [MARGIN_ANCHORLESS, MARGIN_ANCHORED]

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_a_usageless_response_does_not_void_an_existing_anchor(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """Fact 3: the delta window merely grows. Turn 3 stays anchored even
        though turn 2 returned no usage."""
        no_usage = {
            "choices": [{
                "message": {
                    "content": "",
                    "tool_calls": [{
                        "id": "tc_2",
                        "function": {"name": "access_list", "arguments": "{}"},
                    }],
                },
                "finish_reason": "tool_calls",
            }],
        }
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),  # anchors
            no_usage,                                                 # no usage
            _llm_stop_response("done"),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://v")

        margins = [e["margin"] for e in result.context_budget_events]
        assert margins == [MARGIN_ANCHORLESS, MARGIN_ANCHORED, MARGIN_ANCHORED]


# ============================================================================
# B — the terminal state, and the reduced budget reaching the client
# ============================================================================


class TestReducedBudgetReachesTheClient:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_cut_value_is_what_is_sent(self, mock_llm, mock_preflight):
        """The whole point of the guard: the unreduced figure is exactly what
        would overrun the runtime's combined limit."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(context_limit=3400), "http://s1", "http://v")

        event = result.context_budget_events[0]
        assert event["branch"] == "reduced"
        sent = mock_llm.call_args.kwargs["max_tokens"]
        assert sent == event["effective_max_tokens"]
        assert sent < REQUESTED          # actually reduced
        assert sent != REQUESTED         # the profile value did not slip through

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_record_states_the_size_of_the_cut(self, mock_llm, mock_preflight):
        """BL-077 AP-7.1: the effective value alone cannot say how much budget
        was taken away. Both figures ride the same record, so a reader can
        subtract them instead of inferring a cut from a branch name."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(context_limit=3400), "http://s1", "http://v")

        event = result.context_budget_events[0]
        assert event["branch"] == "reduced"
        assert event["requested_max_tokens"] > event["effective_max_tokens"]
        # The pre-cut figure is the profile's ask, not a recomputation.
        assert event["requested_max_tokens"] == REQUESTED

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_full_branch_sends_the_profile_value_unchanged(
        self, mock_llm, mock_preflight
    ):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        run_worker_task(_request(), "http://s1", "http://v")

        assert mock_llm.call_args.kwargs["max_tokens"] == REQUESTED

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_every_call_sends_its_own_turn_decision(self, mock_llm, mock_preflight):
        """No stale value: what is sent equals that turn's recorded decision."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        for ceiling in (32768, 5000, 4000, 3600, 3400):
            mock_llm.reset_mock()
            result = run_worker_task(_request(context_limit=ceiling), "http://s1", "http://v")
            event = result.context_budget_events[0]
            assert mock_llm.call_args.kwargs["max_tokens"] == event["effective_max_tokens"]


class TestTerminalState:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_produces_the_declared_but_unproduced_terminal(
        self, mock_llm, mock_preflight
    ):
        """Termination.CONTEXT_LIMIT existed with no producer; this is it."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=3000), "http://s1", "http://v")

        assert result.termination == Termination.CONTEXT_LIMIT.value == "context_limit"
        assert result.final_answer is None
        mock_llm.assert_not_called()

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_error_carries_the_taxonomy_code_and_the_arithmetic(
        self, mock_llm, mock_preflight
    ):
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=3000), "http://s1", "http://v")

        assert result.error.startswith(WorkerErrorType.CONTEXT_LIMIT.value)
        for figure in ("3000", "2048", "841", "1024"):
            assert figure in result.error

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_terminates_fail_closed_within_the_margin(self, mock_llm, mock_preflight):
        """No recovery path exists and none is added: the run ends."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=1024), "http://s1", "http://v")

        assert result.termination == "context_limit"
        mock_llm.assert_not_called()


# ============================================================================
# No retry on any branch
# ============================================================================


class TestNoRetry:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_infeasible_does_not_iterate_again(self, mock_llm, mock_preflight):
        """max_turns is 15; an infeasible first turn must end the run at turn 1
        rather than looping to try again."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=3000), "http://s1", "http://v")

        assert result.total_turns == 1
        assert mock_llm.call_count == 0
        assert len(result.context_budget_events) == 1

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_mid_loop_infeasible_stops_immediately(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """Turn 1 fits; a large tool result puts turn 2 over. The run ends at
        turn 2 with exactly one LLM call made -- no second attempt."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("never reached"),
        ]
        mock_exec.return_value = _exec_success("x" * 40000)

        result = run_worker_task(_request(context_limit=5000), "http://s1", "http://v")

        assert result.termination == "context_limit"
        assert result.total_turns == 2
        assert mock_llm.call_count == 1
        branches = [e["branch"] for e in result.context_budget_events]
        assert branches == ["full", "infeasible"]

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_reduced_calls_exactly_once(self, mock_llm, mock_preflight):
        """A reduced turn is not retried at full budget, nor re-attempted."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        run_worker_task(_request(context_limit=3400), "http://s1", "http://v")

        assert mock_llm.call_count == 1

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_infeasible_is_not_reached_through_the_llm_retry_path(
        self, mock_llm, mock_preflight
    ):
        """The pre-existing transport retry is unrelated to the cascade and is
        never entered: the guard refuses before any call is attempted."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = {"error": True, "message": "should not be called"}

        result = run_worker_task(_request(context_limit=3000), "http://s1", "http://v")

        assert result.termination == "context_limit"   # not llm_error
        mock_llm.assert_not_called()


# ============================================================================
# B — the decision in the per-turn record
# ============================================================================


class TestDecisionRecord:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_record_carries_the_whole_decision(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(context_limit=3400), "http://s1", "http://v")
        event = result.context_budget_events[0]

        assert event["branch"] == "reduced"
        assert event["ceiling"] == 3400
        assert event["margin"] == MARGIN_ANCHORLESS
        assert event["effective_max_tokens"] == 1241
        # Self-consistent: the branch can be re-derived from the entry alone.
        assert event["available"] == (
            event["ceiling"] - event["predicted_input"] - event["margin"]
        )

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_infeasible_turn_is_recorded_not_dropped(self, mock_llm, mock_preflight):
        """A transport error records nothing because it carries no measurement;
        an infeasible turn IS the measurement, so it is recorded."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=3000), "http://s1", "http://v")
        event = result.context_budget_events[0]

        assert event["branch"] == "infeasible"
        assert event["effective_max_tokens"] is None
        assert event["actual_input"] is None      # no call was made
        assert event["residual"] is None
        assert event["completion_tokens"] is None

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_no_competing_record_type(self, mock_llm, mock_preflight):
        """The guard extends the existing entry; it does not open a second
        series alongside it."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(context_limit=3400), "http://s1", "http://v")

        assert set(result.context_budget_events[0]) == {
            "turn", "anchor", "delta_tokens", "predicted_input", "actual_input",
            "residual", "completion_tokens", "ceiling", "ceiling_provenance",
            "branch", "margin", "available",
            "requested_max_tokens", "effective_max_tokens",
            "breach",
        }
        # AP-4c rides on this entry; it does not open a parallel series.
        assert result.context_budget_events[0]["breach"] is None
        # One series, on the field AP-1 created.
        assert isinstance(result.context_budget_events, list)


# ============================================================================
# Provenance and running state do NOT influence the cascade
# ============================================================================


class TestProvenanceDoesNotInfluence:

    def test_same_ceiling_same_decision_regardless_of_provenance(self):
        declared = resolve_context_budget(4000, None)
        qualified = resolve_context_budget(32768, 4000)
        assert declared.ceiling == qualified.ceiling == 4000
        assert declared.ceiling_provenance != qualified.ceiling_provenance

        d = decide_call_budget(declared, 1000, REQUESTED, anchored=True)
        q = decide_call_budget(qualified, 1000, REQUESTED, anchored=True)
        assert (d.branch, d.effective_max_tokens, d.margin) == (
            q.branch, q.effective_max_tokens, q.margin
        )

    @pytest.mark.parametrize("running", [True, False, None])
    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_running_state_does_not_move_the_branch(
        self, mock_llm, mock_preflight, running
    ):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(
            _request(context_limit=3400, runtime_running=running),
            "http://s1", "http://v",
        )
        event = result.context_budget_events[0]

        assert event["branch"] == "reduced"
        assert event["margin"] == MARGIN_ANCHORLESS
        assert event["effective_max_tokens"] == 1241


# ============================================================================
# The cascade is the only feasibility test
# ============================================================================


class TestSoleFeasibilityTest:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_a_ceiling_too_small_to_serve_terminates_through_the_cascade(
        self, mock_llm, mock_preflight
    ):
        """Not through a separate rule: the termination is CONTEXT_LIMIT and the
        record names the branch that produced it."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=1200), "http://s1", "http://v")

        assert result.termination == "context_limit"
        assert result.context_budget_events[0]["branch"] == "infeasible"
        mock_llm.assert_not_called()

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    @patch("os_organism.EC.workerbee.worker_loop.execute_tool_call")
    def test_a_roomy_task_is_unaffected(self, mock_exec, mock_llm, mock_preflight):
        """The guard is invisible when there is room: same path, same result."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("M2 has policy, flow, identity."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.termination == "final_answer"
        assert result.total_turns == 2
        assert result.total_tool_calls == 1
        assert all(e["branch"] == "full" for e in result.context_budget_events)
