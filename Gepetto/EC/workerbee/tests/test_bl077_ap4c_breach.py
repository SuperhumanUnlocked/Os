# ---
# Header_Standard: "V1.4"
# Title: "S5 BL-077 AP-4c Breach Attribution Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl077Ap4cBreach"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl077_ap4c_breach.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for AP-4c breach attribution: extraction of the runtime's own numbers
#   behind llm_client, classification against the three things the guard
#   asserted (ceiling / prediction+margin / effective max_tokens), the
#   multi-cause and unclassified outcomes, termination as CONTEXT_LIMIT with the
#   attribution on the per-turn record, capture of reported_input as a D9
#   residual sample, a non-budget 400 left as an ordinary retried error, and the
#   AST-level proof that no retry path exists on the breach branch.
# DocID: "s5-test-bl077-ap4c-breach-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.LlmClient"
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
# DependsOn:
#   - "pip:pytest"
# ---

"""Breach attribution for a 400 the guard did not prevent (BL-077 AP-4c)."""

import ast
import inspect
import json
import textwrap
from unittest.mock import MagicMock, patch

import pytest

from Gepetto.EC.workerbee import worker_loop as wl
from Gepetto.EC.workerbee.llm_client import call_llm, extract_context_overflow
from Gepetto.EC.workerbee.result_envelope import (
    BreachClass,
    classify_context_breach,
    decide_call_budget,
    resolve_context_budget,
)
from Gepetto.EC.workerbee.worker_loop import run_worker_task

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

    def test_the_loop_never_parses_runtime_text(self):
        """Fact 5: the provider contract lives in llm_client, so the loop stays
        runtime-agnostic and compares structured values only."""
        tree = _loop_ast()

        # No regex anywhere in the loop body.
        regex_calls = [
            n for n in _nodes(tree, ast.Call)
            if isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id == "re"
        ]
        assert regex_calls == []

        # The breach path branches on the structured key the client produced,
        # never on the message. (The message is still logged and quoted into the
        # diagnostic verbatim -- carrying text is not parsing it.)
        source = ast.unparse(tree)
        assert "context_overflow" in source
        assert 'overflow is not None' in source


# ============================================================================
# A — classification against the guard's three assertions
# ============================================================================


class TestClassification:

    def test_ceiling_contract_breach(self):
        """The runtime's window is smaller than the ceiling the guard used ->
        the ceiling was not the real one. Owner: BL-052."""
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(_overflow(inp=1000, out=4096, ctx=16384), d)
        assert breach.classification == (BreachClass.CEILING_CONTRACT.value,)

    def test_prediction_breach(self):
        """True input exceeded prediction + margin -> the margin did not cover
        the estimator error. Owner: D9 calibration, not BL-052."""
        d = _decision(ceiling=32768, predicted=20000, requested=4096)
        breach = classify_context_breach(
            _overflow(inp=28673, out=4096, ctx=32768), d
        )
        assert breach.classification == (BreachClass.PREDICTION.value,)

    def test_request_plumbing_breach(self):
        """The output value that arrived is not the one the guard decided ->
        ours to fix, in this BL."""
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(_overflow(inp=1000, out=8192, ctx=32768), d)
        assert breach.classification == (BreachClass.REQUEST_PLUMBING.value,)

    def test_several_causes_set_several_flags(self):
        """Not a precedence contest: two findings for two owners."""
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(_overflow(inp=30000, out=8192, ctx=16384), d)
        assert set(breach.classification) == {
            BreachClass.CEILING_CONTRACT.value,
            BreachClass.PREDICTION.value,
            BreachClass.REQUEST_PLUMBING.value,
        }

    def test_unreadable_numbers_are_unclassified(self):
        d = _decision()
        breach = classify_context_breach(
            {"reported_input": None, "reported_output": None,
             "reported_context_length": None}, d
        )
        assert breach.classification == (BreachClass.UNCLASSIFIED.value,)

    def test_all_numbers_agreeing_is_unclassified_not_silence(self):
        """The call was still refused. Saying nothing would hide a real event."""
        d = _decision(ceiling=32768, predicted=20000, requested=4096)
        breach = classify_context_breach(
            _overflow(inp=20000, out=4096, ctx=32768), d
        )
        assert breach.classification == (BreachClass.UNCLASSIFIED.value,)

    def test_a_partial_read_still_attributes_what_it_can(self):
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(
            {"reported_input": None, "reported_output": None,
             "reported_context_length": 8192}, d
        )
        assert breach.classification == (BreachClass.CEILING_CONTRACT.value,)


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

    def test_equal_is_not_a_breach(self):
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(
            _overflow(inp=1000, out=4096, ctx=32768), d
        )
        assert breach.classification == (BreachClass.UNCLASSIFIED.value,)

    def test_one_token_below_is_a_breach(self):
        d = _decision(ceiling=32768, predicted=1000, requested=4096)
        breach = classify_context_breach(
            _overflow(inp=1000, out=4096, ctx=32767), d
        )
        assert BreachClass.CEILING_CONTRACT.value in breach.classification


class TestClassifierInventsNothing:

    def test_margin_is_included_in_the_prediction_comparison(self):
        """The guard's assertion was prediction + margin, not prediction; using
        the bare prediction would report a breach the guard never claimed."""
        d = _decision(ceiling=32768, predicted=20000, requested=4096)
        assert d.margin == 256
        # inside the margin -> not a breach
        inside = classify_context_breach(_overflow(inp=20256, out=4096), d)
        assert BreachClass.PREDICTION.value not in inside.classification
        # one token past it -> breach
        past = classify_context_breach(_overflow(inp=20257, out=4096), d)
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

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_error_names_the_classification(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert "prediction_breach" in result.error
        assert result.final_answer is None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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
# No retry — behavioural, then structural
# ============================================================================


class TestNoRetryBehavioural:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_a_breach_is_never_retried(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert mock_llm.call_count == 1
        assert result.total_turns == 1

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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


def _loop_ast() -> ast.AST:
    return ast.parse(textwrap.dedent(inspect.getsource(run_worker_task)))


def _nodes(tree, kind):
    return [n for n in ast.walk(tree) if isinstance(n, kind)]


class TestNoRetryStructural:
    """A behavioural test covers the paths it exercises and cannot show that no
    *second* path retries. These read the function itself."""

    def test_there_is_exactly_one_llm_call_site(self):
        """Nothing can re-issue a request with an extracted limit if there is
        only one place a request is issued at all."""
        calls = [
            n for n in _nodes(_loop_ast(), ast.Call)
            if isinstance(n.func, ast.Name) and n.func.id == "call_llm"
        ]
        assert len(calls) == 1

    def test_there_is_exactly_one_continue_and_it_is_the_transport_retry(self):
        tree = _loop_ast()
        continues = _nodes(tree, ast.Continue)
        assert len(continues) == 1

        # ...and it lives inside the `llm_retry_count < 1` guard, not on the
        # breach path.
        retry_guards = [
            n for n in _nodes(tree, ast.If)
            if "llm_retry_count" in ast.unparse(n.test)
        ]
        assert len(retry_guards) == 1
        assert continues[0] in _nodes(retry_guards[0], ast.Continue)

    def test_the_breach_branch_contains_no_retry_machinery(self):
        """The `if overflow is not None:` block: no continue, no loop, no
        second call — and it ends by returning."""
        tree = _loop_ast()
        branches = [
            n for n in _nodes(tree, ast.If)
            if ast.unparse(n.test) == "overflow is not None"
        ]
        assert len(branches) == 1
        branch = branches[0]

        assert _nodes(branch, ast.Continue) == []
        assert _nodes(branch, ast.While) == []
        assert _nodes(branch, ast.For) == []
        assert [
            n for n in _nodes(branch, ast.Call)
            if isinstance(n.func, ast.Name) and n.func.id == "call_llm"
        ] == []
        assert isinstance(branch.body[-1], ast.Return)

    def test_no_reported_number_reaches_a_call_argument(self):
        """The extracted window must not flow into any outgoing request."""
        tree = _loop_ast()
        call = [
            n for n in _nodes(tree, ast.Call)
            if isinstance(n.func, ast.Name) and n.func.id == "call_llm"
        ][0]
        rendered = ast.unparse(call)
        for forbidden in (
            "reported_context_length", "reported_input", "reported_output",
            "context_overflow", "overflow", "breach",
        ):
            assert forbidden not in rendered


# ============================================================================
# Decisions 2 and 3 — the record
# ============================================================================


class TestBreachRecord:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_the_breach_turn_produces_an_entry(self, mock_llm, mock_preflight):
        """AP-4b omits entries for calls with no usage because they carry no
        measurement. A breach carries the runtime's own numbers instead, so it
        is recorded."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert len(result.context_budget_events) == 1
        assert result.context_budget_events[0]["breach"] is not None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_the_record_shape(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _error_response()

        result = run_worker_task(_request(), "http://s1", "http://v")
        breach = result.context_budget_events[0]["breach"]

        assert set(breach) == {
            "classification", "reported_input", "reported_output",
            "reported_context_length",
        }
        assert breach["reported_input"] == 28673
        assert breach["reported_output"] == 2048     # matches what was sent
        assert breach["reported_context_length"] == 32768
        assert breach["classification"] == ["prediction_breach"]

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_ordinary_turns_carry_a_null_breach(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.context_budget_events[0]["breach"] is None


# ============================================================================
# D — reported_input as a D9 residual sample
# ============================================================================


class TestResidualCapture:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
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
