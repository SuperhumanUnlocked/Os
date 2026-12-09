"""Breach attribution for a 400 the guard did not prevent."""

import json
from unittest.mock import MagicMock, patch

import pytest

from os_organism.EC.workerbee import worker_loop as wl
from os_organism.EC.workerbee.llm_client import call_llm, extract_context_overflow
from os_organism.EC.workerbee.result_envelope import (
    BreachClass,
    classify_context_breach,
    decide_call_budget,
    resolve_context_budget,
)
from os_organism.EC.workerbee.worker_loop import run_worker_task

from .test_bl077_ap4a_ceiling import _request
from .test_worker_loop import _llm_stop_response, _preflight_pass

# The production death, verbatim (fact 1).
PROD_MESSAGE = (
    "You passed 28673 input tokens and requested 4096 output tokens. "
    "However, the model's context length is only 32768 tokens."
)
PROD_BODY = json.dumps({
    "object": "error", "message": PROD_MESSAGE,
    "type": "BadRequestError", "code": 400,
})


def _body(inp: int, out: int, ctx: int) -> str:
    """A refusal body in the runtime's wording, with chosen numbers."""
    return json.dumps({
        "object": "error",
        "message": (
            f"You passed {inp} input tokens and requested {out} output tokens. "
            f"However, the model's context length is only {ctx} tokens."
        ),
        "type": "BadRequestError", "code": 400,
    })


# Coherent with the _request fixture (max_tokens=2048, ceiling 32768): the only
# thing wrong is the input, so this isolates prediction_breach.
LOOP_BODY = _body(28673, 2048, 32768)


def _overflow(inp=28673, out=4096, ctx=32768) -> dict:
    return {
        "reported_input": inp,
        "reported_output": out,
        "reported_context_length": ctx,
    }


def _decision(ceiling=32768, predicted=20000, requested=4096, anchored=True):
    return decide_call_budget(
        resolve_context_budget(ceiling, None), predicted, requested,
        anchored=anchored,
    )


def _error_response(body: str = LOOP_BODY, status: int = 400) -> dict:
    """What call_llm actually returns for this refusal -- built by the client,
    not hand-written, so the seam the loop consumes is the real one."""
    def fake_post(url, **kwargs):
        resp = MagicMock()
        resp.status_code = status
        resp.text = body
        return resp

    return call_llm([], [], "http://vllm", "m", 0.0, 4096, post_fn=fake_post)


# ============================================================================
# C — extraction behind llm_client
# ============================================================================


class TestExtraction:

    def test_reads_all_three_numbers_from_the_production_message(self):
        got = extract_context_overflow(400, PROD_BODY)
        assert got == _overflow()

    def test_the_client_attaches_it_to_the_error_envelope(self):
        result = _error_response(PROD_BODY)
        assert result["error"] is True
        assert result["context_overflow"] == _overflow()

    def test_a_malformed_request_400_is_not_a_budget_story(self):
        """Fact 6: treating an ordinary 400 as a breach invents one."""
        body = json.dumps({"message": "field 'messages' is required", "code": 400})
        assert extract_context_overflow(400, body) is None
        assert "context_overflow" not in _error_response(body)

    @pytest.mark.parametrize("status", [401, 404, 413, 429, 500, 503])
    def test_only_a_400_is_considered(self, status):
        assert extract_context_overflow(status, PROD_BODY) is None

    def test_success_path_is_untouched(self):
        def fake_post(url, **kwargs):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"choices": [], "usage": {}}
            return resp

        result = call_llm([], [], "http://vllm", "m", 0.0, 10, post_fn=fake_post)
        assert "context_overflow" not in result
        assert "error" not in result

    def test_a_partially_readable_message_is_still_recognised(self):
        """Recognition and extraction are separate on purpose: losing one number
        must cost that number, not the whole attribution."""
        got = extract_context_overflow(
            400, "the model's context length is only 32768 tokens"
        )
        assert got == {
            "reported_input": None,
            "reported_output": None,
            "reported_context_length": 32768,
        }

    def test_numbers_without_the_marker_are_not_an_overflow(self):
        assert extract_context_overflow(400, "you passed 5 input tokens") is None

    def test_extraction_tolerates_wording_drift_around_the_numbers(self):
        got = extract_context_overflow(
            400,
            "Request rejected: 900 input tokens with 100 output tokens; "
            "this model's context length is 512 tokens.",
        )
        assert got == {
            "reported_input": 900,
            "reported_output": 100,
            "reported_context_length": 512,
        }


# ============================================================================
# A — classification against the guard's three assertions
# ============================================================================


_SMALL = {"ceiling": 32768, "predicted": 1000, "requested": 4096}
_LARGE = {"ceiling": 32768, "predicted": 20000, "requested": 4096}


class TestClassification:

    # match: "exact" = the classification tuple, "set" = the flags in any
    # order, "contains" = the expected flag is among them.
    @pytest.mark.parametrize(
        ("decision", "overflow", "expected", "match"),
        [
            # Runtime window below the guard's ceiling -> ceiling not real.
            (_SMALL, _overflow(inp=1000, out=4096, ctx=16384),
             (BreachClass.CEILING_CONTRACT.value,), "exact"),
            # True input past prediction + margin -> estimator error.
            (_LARGE, _overflow(inp=28673, out=4096, ctx=32768),
             (BreachClass.PREDICTION.value,), "exact"),
            # Output value that arrived is not the one the guard decided.
            (_SMALL, _overflow(inp=1000, out=8192, ctx=32768),
             (BreachClass.REQUEST_PLUMBING.value,), "exact"),
            # Not a precedence contest: several findings, several owners.
            (_SMALL, _overflow(inp=30000, out=8192, ctx=16384),
             {BreachClass.CEILING_CONTRACT.value, BreachClass.PREDICTION.value,
              BreachClass.REQUEST_PLUMBING.value}, "set"),
            ({}, {"reported_input": None, "reported_output": None,
                  "reported_context_length": None},
             (BreachClass.UNCLASSIFIED.value,), "exact"),
            # Still refused: saying nothing would hide a real event.
            (_LARGE, _overflow(inp=20000, out=4096, ctx=32768),
             (BreachClass.UNCLASSIFIED.value,), "exact"),
            (_SMALL, {"reported_input": None, "reported_output": None,
                      "reported_context_length": 8192},
             (BreachClass.CEILING_CONTRACT.value,), "exact"),
            (_SMALL, _overflow(inp=1000, out=4096, ctx=32768),
             (BreachClass.UNCLASSIFIED.value,), "exact"),
            (_SMALL, _overflow(inp=1000, out=4096, ctx=32767),
             BreachClass.CEILING_CONTRACT.value, "contains"),
        ],
        ids=[
            "ceiling_contract_breach",
            "prediction_breach",
            "request_plumbing_breach",
            "several_causes_set_several_flags",
            "unreadable_numbers_are_unclassified",
            "all_numbers_agreeing_is_unclassified_not_silence",
            "a_partial_read_still_attributes_what_it_can",
            "equal_is_not_a_breach",
            "one_token_below_is_a_breach",
        ],
    )
    def test_ceiling_contract_breach(self, decision, overflow, expected, match):
        breach = classify_context_breach(overflow, _decision(**decision))
        if match == "exact":
            assert breach.classification == expected
        elif match == "set":
            assert set(breach.classification) == expected
        else:
            assert expected in breach.classification


class TestCeilingBelowWindowIsNeverABreach:
    """Binding invariant: a governed budget under the container window is
    legitimate and expected -- it is in fact the normal configuration."""

    @pytest.mark.parametrize("reported_ctx", [32768, 40000, 131072])
    def test_reported_at_or_above_the_ceiling_is_not_a_ceiling_breach(
        self, reported_ctx
    ):
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(
            _overflow(inp=1000, out=4096, ctx=reported_ctx), d
        )
        assert BreachClass.CEILING_CONTRACT.value not in breach.classification


class TestClassifierInventsNothing:

    def test_margin_is_included_in_the_prediction_comparison(self):
        """The guard's assertion was prediction + margin, not prediction; using
        the bare prediction would report a breach the guard never claimed."""
        d = _decision(ceiling=32768, predicted=20000, requested=4096)
        assert d.margin == 512
        # inside the margin -> not a breach
        inside = classify_context_breach(_overflow(inp=20512, out=4096), d)
        assert BreachClass.PREDICTION.value not in inside.classification
        # one token past it -> breach
        past = classify_context_breach(_overflow(inp=20513, out=4096), d)
        assert BreachClass.PREDICTION.value in past.classification

    def test_reported_numbers_are_carried_through_unaltered(self):
        d = _decision()
        breach = classify_context_breach(_overflow(inp=28673, out=4096, ctx=32768), d)
        assert (breach.reported_input, breach.reported_output,
                breach.reported_context_length) == (28673, 4096, 32768)


# ============================================================================
# B — terminate as CONTEXT_LIMIT, ordinary errors untouched
# ============================================================================


class TestBreachTermination:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_client_output_drives_the_loop_end_to_end(
        self, mock_llm, mock_preflight
    ):
        """Closes the seam: the dict the real client builds from the real
        production body is the dict the loop consumes."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.termination == "context_limit"
        assert result.error.startswith("context_budget_breach")
        assert mock_llm.call_count == 1

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_error_names_the_classification(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert "prediction_breach" in result.error
        assert result.final_answer is None

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_verbatim_production_refusal_attributes_two_owners(
        self, mock_llm, mock_preflight
    ):
        """The real message against this fixture: the input overran the
        prediction AND the runtime reports an output value the guard did not
        send. Two findings, two owners, no precedence contest."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response(PROD_BODY)

        result = run_worker_task(_request(), "http://s1", "http://v")
        breach = result.context_budget_events[0]["breach"]

        assert set(breach["classification"]) == {
            "prediction_breach", "request_plumbing_breach",
        }
        # ...and NOT the ceiling: 32768 reported == 32768 asserted.
        assert "ceiling_contract_breach" not in breach["classification"]
        assert result.termination == "context_limit"

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_a_non_budget_400_stays_an_ordinary_error(self, mock_llm, mock_preflight):
        """Fact 6 + the invariant: the single transport retry is narrowed, not
        removed. A malformed-request 400 is still retried once, then LLM_ERROR."""
        mock_preflight.return_value = _preflight_pass()
        body = json.dumps({"message": "field 'messages' is required", "code": 400})
        mock_llm.return_value = _error_response(body)

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.termination == "llm_error"
        assert mock_llm.call_count == 2          # retried exactly once
        assert result.context_budget_events == []

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_a_transport_error_still_retries(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            {"error": True, "message": "LLM timeout after 600s"},
            _llm_stop_response("recovered"),
        ]

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.termination == "final_answer"
        assert mock_llm.call_count == 2


# ============================================================================
# No retry
# ============================================================================


class TestNoRetryBehavioural:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_a_breach_is_never_retried(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert mock_llm.call_count == 1
        assert result.total_turns == 1

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_extracted_limit_is_never_sent_back(self, mock_llm, mock_preflight):
        """Reconciling our budget against a number volunteered mid-failure is
        the compensation layer this BL is scoped against."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        run_worker_task(_request(), "http://s1", "http://v")

        assert mock_llm.call_count == 1
        sent = mock_llm.call_args.kwargs["max_tokens"]
        assert sent == 2048                       # the guard's value
        assert sent != 32768                      # not the reported window


# ============================================================================
# Decisions 2 and 3 — the record
# ============================================================================


class TestBreachRecord:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_record_shape(self, mock_llm, mock_preflight):
        """A call with no usage still gets an entry when it breached: the
        breach carries the runtime's own numbers."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")
        assert len(result.context_budget_events) == 1
        breach = result.context_budget_events[0]["breach"]
        assert breach is not None

        assert set(breach) == {
            "classification", "reported_input", "reported_output",
            "reported_context_length",
        }
        assert breach["reported_input"] == 28673
        assert breach["reported_output"] == 2048     # matches what was sent
        assert breach["reported_context_length"] == 32768
        assert breach["classification"] == ["prediction_breach"]

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_the_asserted_values_are_not_duplicated_into_the_breach(
        self, mock_llm, mock_preflight
    ):
        """They live on the entry already; a second copy is a second place for
        them to disagree."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        event = run_worker_task(
            _request(), "http://s1", "http://v"
        ).context_budget_events[0]

        for asserted in ("ceiling", "margin", "predicted_input",
                        "effective_max_tokens"):
            assert asserted in event
            assert asserted not in event["breach"]

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_ordinary_turns_carry_a_null_breach(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.context_budget_events[0]["breach"] is None


# ============================================================================
# D — reported_input as a D9 residual sample
# ============================================================================


class TestResidualCapture:

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_reported_input_populates_the_residual_series(
        self, mock_llm, mock_preflight
    ):
        """Fact 4: the same quantity usage.prompt_tokens supplies, on a path
        where usage never arrives -- and precisely the turn where the prediction
        may have been wrong, so the series cannot afford to lose it."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        event = run_worker_task(
            _request(), "http://s1", "http://v"
        ).context_budget_events[0]

        assert event["actual_input"] == 28673
        assert event["residual"] == 28673 - event["predicted_input"]
        assert event["completion_tokens"] is None   # nothing was generated

    @patch("os_organism.EC.workerbee.worker_loop.run_preflight")
    @patch("os_organism.EC.workerbee.worker_loop.call_llm")
    def test_an_unreadable_input_leaves_the_series_null(
        self, mock_llm, mock_preflight
    ):
        """No number is invented to fill the sample."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response(
            "the model's context length is only 32768 tokens"
        )

        event = run_worker_task(
            _request(), "http://s1", "http://v"
        ).context_budget_events[0]

        assert event["actual_input"] is None
        assert event["residual"] is None
        assert event["breach"]["classification"] == ["unclassified"]
