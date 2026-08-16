# ---
# Header_Standard: "V1.4"
# Title: "S5 BL-077 AP-4a Ceiling Resolution Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl077Ap4aCeiling"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl077_ap4a_ceiling.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for BL-077 AP-4a ceiling resolution: derived provenance (QUALIFIED /
#   DECLARED), D3 trust-only validation, the clamp of a governed budget onto a
#   lower runtime ceiling, corridor rungs and the deliberately empty override
#   table, ContextBudgetParams defaults, and the ceiling reaching the per-turn
#   context_budget_events record. QUALIFIED and the clamp are unreachable on
#   today's data (runtime_context_ceiling is None on every row), so their tests
#   are validated by mutation -- see the AP-4a report.
# DocID: "s5-test-bl077-ap4a-ceiling-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
# DependsOn:
#   - "pip:pytest"
# ---

"""Ceiling resolution and its derived provenance (BL-077 AP-4a)."""

from unittest.mock import patch

import pytest

from Gepetto.EC.workerbee.result_envelope import (
    CONTEXT_CORRIDOR,
    CORRIDOR_OVERRIDES,
    DEFAULT_FRAMING_TOKENS_PER_MESSAGE,
    DEFAULT_MARGIN_ANCHORED,
    DEFAULT_MARGIN_ANCHORLESS,
    DEFAULT_MIN_OUTPUT,
    CeilingProvenance,
    ContextBudgetError,
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
    WorkerTaskRequest,
    corridor_rung,
    resolve_context_budget,
)
from Gepetto.EC.workerbee.worker_loop import FRAMING_TOKENS_PER_MESSAGE, run_worker_task

from .test_worker_loop import (
    _exec_success,
    _llm_stop_response,
    _llm_tool_call_response,
    _preflight_pass,
)


def _request(
    *,
    context_limit=32768,
    runtime_context_ceiling=None,
    runtime_running=True,
    runtime_profile_id="vllm-nemotron-nano30b",
) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read M2 and explain",
        model_id="nvidia/Qwen3-8B-FP4",
        correlation_id="corr-ap4a",
        governance_bundle=GovernanceBundle(
            profile=ProfileInfo(
                model_display_name="Qwen3-8B-FP4",
                runtime="vllm",
                model_id="nvidia/Qwen3-8B-FP4",
                capabilities=["chat", "worker"],
                context_limit=context_limit,
                max_tokens=2048,
                temperature=0,
                runtime_profile_id=runtime_profile_id,
                runtime_context_ceiling=runtime_context_ceiling,
                runtime_running=runtime_running,
            ),
            permissions=Permissions(allowed_tools=["access_list"]),
            limits=Limits(max_turns=15, max_single_tool_result_chars=12000),
        ),
    )


# ============================================================================
# B — derived provenance
# ============================================================================


class TestProvenance:

    def test_declared_when_no_runtime_ceiling(self):
        """Today's every-row case: only the governed budget was stated."""
        params = resolve_context_budget(32768, None)
        assert params.ceiling == 32768
        assert params.ceiling_provenance == CeilingProvenance.DECLARED.value

    def test_qualified_when_runtime_ceiling_present(self):
        params = resolve_context_budget(32768, 16384)
        assert params.ceiling_provenance == CeilingProvenance.QUALIFIED.value

    def test_qualified_takes_the_minimum(self):
        assert resolve_context_budget(32768, 16384).ceiling == 16384
        assert resolve_context_budget(8192, 16384).ceiling == 8192

    def test_provenance_derives_from_presence_alone(self):
        """No transmitted provenance exists to contradict the value. The only
        input that moves it is whether the ceiling field is there."""
        assert resolve_context_budget(32768, None).ceiling_provenance == "declared"
        assert resolve_context_budget(32768, 32768).ceiling_provenance == "qualified"
        # Equal values still qualify: a ceiling was measured and recorded.
        assert resolve_context_budget(32768, 32768).ceiling == 32768

    def test_no_proven_state_exists(self):
        """A state with no producer is the defect this BL repairs elsewhere."""
        assert {p.value for p in CeilingProvenance} == {"qualified", "declared"}

    def test_qualified_does_not_claim_the_running_process(self):
        """QUALIFIED means measured-and-recorded, not currently-serving: a
        not-running row resolves to exactly the same provenance and value."""
        running = resolve_context_budget(32768, 16384)
        # runtime_running is not an input to resolution at all (see report).
        assert running.ceiling_provenance == "qualified"
        assert running.ceiling == 16384


# ============================================================================
# C — D3 trust only: structurally valid and positive, else refuse
# ============================================================================


class TestTrustOnlyValidation:

    @pytest.mark.parametrize("bad", [0, -1, -32768])
    def test_non_positive_budget_refused(self, bad):
        with pytest.raises(ContextBudgetError, match="positive"):
            resolve_context_budget(bad, None)

    @pytest.mark.parametrize("bad", [None, "32768", 32768.0, [], {}])
    def test_structurally_invalid_budget_refused(self, bad):
        with pytest.raises(ContextBudgetError, match="integer"):
            resolve_context_budget(bad, None)

    def test_bool_is_not_an_integer_budget(self):
        """bool is an int subclass; True must not read as a 1-token ceiling."""
        with pytest.raises(ContextBudgetError, match="integer"):
            resolve_context_budget(True, None)

    @pytest.mark.parametrize("bad", [0, -1])
    def test_non_positive_runtime_ceiling_refused(self, bad):
        with pytest.raises(ContextBudgetError, match="positive"):
            resolve_context_budget(32768, bad)

    def test_structurally_invalid_runtime_ceiling_refused(self):
        with pytest.raises(ContextBudgetError, match="integer"):
            resolve_context_budget(32768, "16384")

    def test_refusal_names_the_offending_field(self):
        """A caller must be able to tell which of the two quantities is bad."""
        with pytest.raises(ContextBudgetError, match="context_limit"):
            resolve_context_budget(0, None)
        with pytest.raises(ContextBudgetError, match="runtime_context_ceiling"):
            resolve_context_budget(32768, 0)

    def test_no_fallback_constant_on_refusal(self):
        """UNKNOWN is not a state this function can represent. It refuses
        rather than substituting a number."""
        with pytest.raises(ContextBudgetError):
            resolve_context_budget(None, None)


# ============================================================================
# C — clamp, never terminate
# ============================================================================


class TestClamp:

    def test_budget_above_runtime_ceiling_is_clamped_not_refused(self):
        params = resolve_context_budget(32768, 8192)
        assert params.ceiling == 8192
        assert params.clamped is True
        assert params.clamped_from == 32768

    def test_clamp_records_both_values(self):
        """The alarm has to be able to name both; the record carries both."""
        params = resolve_context_budget(65536, 16384)
        assert (params.clamped_from, params.ceiling) == (65536, 16384)

    def test_budget_below_runtime_ceiling_is_not_a_clamp(self):
        params = resolve_context_budget(8192, 32768)
        assert params.ceiling == 8192
        assert params.clamped is False
        assert params.clamped_from is None

    def test_equal_values_are_not_a_clamp(self):
        params = resolve_context_budget(32768, 32768)
        assert params.clamped is False

    def test_declared_path_never_clamps(self):
        assert resolve_context_budget(32768, None).clamped is False


# ============================================================================
# A — corridor and params
# ============================================================================


class TestCorridor:

    def test_overrides_ship_empty(self):
        """Binding: an empty rung is a measurement order, a pre-filled one is
        invented precision. Nothing may seed this table before measurement."""
        assert CORRIDOR_OVERRIDES == {}

    def test_grid_is_the_declared_one(self):
        assert CONTEXT_CORRIDOR == (
            8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576,
        )

    @pytest.mark.parametrize("ceiling,rung", [
        (8192, 8192), (12000, 8192), (16384, 16384), (32768, 32768),
        (40000, 32768), (1048576, 1048576), (2000000, 1048576),
    ])
    def test_rung_is_the_largest_at_or_below(self, ceiling, rung):
        assert corridor_rung(ceiling) == rung

    def test_below_grid_maps_to_lowest_rung(self):
        """The grid describes the windows that exist; a smaller ceiling is
        governed by the smallest of them, not by nothing."""
        assert corridor_rung(4096) == CONTEXT_CORRIDOR[0]
        assert corridor_rung(1) == CONTEXT_CORRIDOR[0]


class TestParams:

    def test_defaults_are_the_provisional_values(self):
        params = resolve_context_budget(32768, None)
        assert params.min_output == DEFAULT_MIN_OUTPUT == 1024
        assert params.margin_anchored == DEFAULT_MARGIN_ANCHORED == 512
        assert params.margin_anchorless == DEFAULT_MARGIN_ANCHORLESS == 2048
        assert params.framing_tokens_per_message == 4

    def test_framing_matches_the_loop_constant(self):
        """One framing value in the system, not two: AP-1 put it in the loop,
        AP-4a surfaces it through params. They must not drift."""
        assert DEFAULT_FRAMING_TOKENS_PER_MESSAGE == FRAMING_TOKENS_PER_MESSAGE

    def test_margin_selects_by_anchoring(self):
        params = resolve_context_budget(32768, None)
        assert params.margin(anchored=True) == 512
        assert params.margin(anchored=False) == 2048

    def test_non_scaling_values_are_identical_on_every_rung(self):
        """MIN_OUTPUT is model-bound and the anchored MARGIN error-bound; with
        the override table empty they cannot vary along the corridor."""
        seen = {
            (p.min_output, p.margin_anchored, p.framing_tokens_per_message)
            for p in (resolve_context_budget(rung, None) for rung in CONTEXT_CORRIDOR)
        }
        assert len(seen) == 1

    def test_an_override_reaches_params(self):
        """The mechanism works when a rung is measured -- proven by injecting
        one, never by shipping one."""
        with patch.dict(CORRIDOR_OVERRIDES, {32768: {"min_output": 4096}}, clear=False):
            params = resolve_context_budget(32768, None)
            assert params.min_output == 4096
            assert params.margin_anchored == DEFAULT_MARGIN_ANCHORED  # untouched
        assert resolve_context_budget(32768, None).min_output == DEFAULT_MIN_OUTPUT


# ============================================================================
# D — the ceiling reaches the per-turn record
# ============================================================================


class TestCeilingInTheRecord:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_declared_ceiling_on_every_turn(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(_request(context_limit=32768), "http://s1", "http://v")

        assert result.context_budget_events
        for event in result.context_budget_events:
            assert event["ceiling"] == 32768
            assert event["ceiling_provenance"] == "declared"

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_qualified_ceiling_reaches_every_turn(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """Latent path: no live row carries runtime_context_ceiling, so this is
        the only place the QUALIFIED branch is exercised end-to-end."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("done"),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request(context_limit=32768, runtime_context_ceiling=16384),
            "http://s1", "http://v",
        )

        assert len(result.context_budget_events) == 2
        for event in result.context_budget_events:
            assert event["ceiling"] == 16384
            assert event["ceiling_provenance"] == "qualified"

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_clamped_ceiling_is_the_one_recorded(self, mock_llm, mock_preflight):
        """The record must show what was used, not what was asked for."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        result = run_worker_task(
            _request(context_limit=32768, runtime_context_ceiling=8192),
            "http://s1", "http://v",
        )

        assert result.context_budget_events[0]["ceiling"] == 8192


# ============================================================================
# Alarms and the no-control-flow-change invariant
# ============================================================================


class TestAlarms:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_clamp_raises_a_distinct_alarm_naming_both_values(
        self, mock_llm, mock_preflight, caplog
    ):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            result = run_worker_task(
                _request(context_limit=32768, runtime_context_ceiling=8192),
                "http://s1", "http://v",
            )

        alarms = [m for m in caplog.messages if "CONTEXT_CEILING_CLAMP" in m]
        assert len(alarms) == 1
        assert "32768" in alarms[0] and "8192" in alarms[0]
        # Clamped, not terminated: capacity was costed, availability was not.
        assert result.termination == "final_answer"

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_no_clamp_alarm_on_the_ordinary_path(self, mock_llm, mock_preflight, caplog):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            run_worker_task(_request(), "http://s1", "http://v")

        assert not [m for m in caplog.messages if "CONTEXT_CEILING_CLAMP" in m]

    @pytest.mark.parametrize("running", [False, None])
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_non_running_row_warns_but_changes_nothing(
        self, mock_llm, mock_preflight, running, caplog
    ):
        """The policy call: runtime_running is a diagnostic, not an input to
        resolution. Same ceiling, same provenance, plus a warning."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            result = run_worker_task(
                _request(runtime_context_ceiling=16384, runtime_running=running),
                "http://s1", "http://v",
            )

        assert any("not running" in m for m in caplog.messages)
        event = result.context_budget_events[0]
        assert event["ceiling"] == 16384
        assert event["ceiling_provenance"] == "qualified"  # NOT downgraded

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_running_row_does_not_warn(self, mock_llm, mock_preflight, caplog):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            run_worker_task(_request(runtime_running=True), "http://s1", "http://v")

        assert not [m for m in caplog.messages if "not running" in m]


class TestNoControlFlowChange:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_identical_task_takes_the_identical_path(
        self, mock_exec, mock_llm, mock_preflight
    ):
        """Nothing in AP-4a terminates, clamps a request, or alters a call: a
        task with a resolvable ceiling runs exactly as before."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("M2 has policy, flow, identity."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://v")

        assert result.termination == "final_answer"
        assert result.final_answer == "M2 has policy, flow, identity."
        assert result.total_turns == 2
        assert result.total_tool_calls == 1
        assert mock_llm.call_count == 2

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_a_roomy_ceiling_leaves_the_request_untouched(
        self, mock_llm, mock_preflight
    ):
        """With room to spare the outgoing call is exactly what it always was.

        This assertion was stricter before AP-4b, which is the point: AP-4a
        altered no request at all, AP-4b introduces the cascade and therefore
        bounds max_tokens when — and only when — the ceiling requires it. The
        clamped-ceiling case moved to the AP-4b suite, where it now correctly
        terminates instead of calling.
        """
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("done")

        run_worker_task(
            _request(context_limit=32768, runtime_context_ceiling=32768),
            "http://s1", "http://v",
        )

        kwargs = mock_llm.call_args.kwargs
        assert kwargs["max_tokens"] == 2048   # profile value, untouched
        assert len(kwargs["messages"]) == 2   # nothing dropped


class TestUnusableBudgetTerminates:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_terminates_before_any_llm_call(self, mock_llm, mock_preflight):
        """D3: refuse rather than default. Unreachable through AP-3's Pydantic
        boundary, which is why it is asserted directly."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=0), "http://s1", "http://v")

        assert result.termination == "context_budget_mismatch"
        assert result.total_turns == 0
        assert "context budget unusable" in result.error
        assert "positive" in result.error
        mock_llm.assert_not_called()

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_never_raises_out_of_the_loop(self, mock_llm, mock_preflight):
        """run_worker_task's standing contract: always a WorkerResult."""
        mock_preflight.return_value = _preflight_pass()

        result = run_worker_task(_request(context_limit=-5), "http://s1", "http://v")

        assert result.final_answer is None
        assert result.context_budget_events == []
