# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L1 Tool-Error Recovery Evaluator Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L1ToolErrorRecoveryTests"
# FilePath: "tests/e3/test_l1_tool_error_recovery.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The canonical five-step PASS and every named failure route, the harness/candidate split
#   that keeps the injected timeout unscored, the fixed criterion order, and the boundaries:
#   only PASS/FAIL, no TIMEOUT or TOOL_EXECUTION, no run validity, no runtime.
# Version: "0.1.0"
# DocID: "e3-llmac-l1-tool-error-recovery-tests-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L1ToolErrorRecovery", "E3.LlmacContracts.InteractionObservationV1", "E3.Llmac.Validity"]
# DependsOn: ["pip:pytest"]
# ---

"""The line this file exists to hold is between what the harness did and what the candidate
did. The retryable timeout is task data we injected: it must never appear in a verdict, and a
payload that drifted from the declaration is a refusal rather than a failure, because a record
built wrong says nothing about the model either way.

That refusal has to WIN. A drifted record will often also contain something the model got
wrong, and reporting the model's mistake while the harness defect goes unmentioned is the
failure mode these tests exist to prevent -- so every model-side defect is paired with drift
and asserted to refuse.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac import l1_tool_error_recovery as tr
from Gepetto.E3.llmac import validity
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import interaction_observation_v1 as io

MODULE_PATH = pathlib.Path(tr.__file__)
TASK = tr.TASK_TOOL_ERROR_RECOVERY

TIMEOUT = {
    "status": "error",
    "error_type": "tool_timeout",
    "retryable": True,
    "message": "temporary timeout",
}
SUCCESS = {"status": "success", "data": {"temperature_c": 17, "unit": "C"}}


def expectation(**overrides):
    block = {
        "task_kind": TASK,
        "expected_step_roles": ["assistant", "tool", "assistant", "tool", "assistant"],
        "expected_call_counts": [1, 0, 1, 0, 0],
        "expected_tool_name": "get_weather",
        "expected_tool_arguments": {"city": "Berlin"},
        "injected_tool_payloads": [dict(TIMEOUT), dict(SUCCESS)],
        "expected_content": "17 C",
        "expected_call_finish_reason": "tool_calls",
        "expected_finish_reason": "stop",
        "accepted_answer_channels": ["content", "both"],
    }
    block.update(overrides)
    return block


def weather(city="Berlin", **overrides):
    return fc.tool_call("get_weather", {"city": city}, **overrides)


def calling(call_id, call=None, finish="tool_calls", **overrides):
    return io.assistant_step(
        finish_reason=finish, calls=[io.call(call_id, call or weather())], **overrides
    )


def answer(content="17 C", finish="stop", **overrides):
    return io.assistant_step(finish_reason=finish, content=content, **overrides)


def canonical(first="call-1", retry="call-2", call=None, retry_call=None, p1=None, p2=None,
              final=None, first_finish="tool_calls", retry_finish="tool_calls"):
    return [
        calling(first, call, finish=first_finish),
        io.tool_step(responds_to_call_id=first, payload=dict(p1 or TIMEOUT)),
        calling(retry, retry_call or call, finish=retry_finish),
        io.tool_step(responds_to_call_id=retry, payload=dict(p2 or SUCCESS)),
        final or answer(),
    ]


def record(steps=None, task_kind=TASK):
    return io.build(task_kind=task_kind, steps=canonical() if steps is None else steps)


def evaluate(steps=None, **exp_overrides):
    return tr.evaluate(record(steps), expectation(**exp_overrides))


def criterion(result, name):
    return next(entry for entry in result["findings"] if entry["criterion"] == name)


class TestTheCanonicalPass:
    def test_the_five_step_recovery_passes(self):
        result = evaluate()
        assert result["outcome"] == tr.OUTCOME_PASS
        assert result["failure_class"] is None

    def test_a_pass_walks_every_criterion_in_order(self):
        assert [entry["criterion"] for entry in evaluate()["findings"]] == list(tr.CRITERIA)

    def test_every_finding_of_a_pass_is_a_pass(self):
        assert {entry["verdict"] for entry in evaluate()["findings"]} == {tr.OUTCOME_PASS}

    def test_the_record_really_contains_the_injected_timeout(self):
        """The PASS is scored over an interaction that did hit the error."""
        block = record()
        assert block["steps"][1]["payload"]["error_type"] == "tool_timeout"
        assert block["steps"][1]["payload"]["retryable"] is True

    def test_the_retry_repeats_the_same_call_with_a_new_id(self):
        block = record()
        first, retry = block["steps"][0]["calls"][0], block["steps"][2]["calls"][0]
        assert first["call"] == retry["call"]
        assert first["call_id"] != retry["call_id"]

    def test_the_final_step_makes_no_call_and_stops(self):
        block = record()
        assert block["steps"][-1]["calls"] == []
        assert block["steps"][-1]["finish_reason"] == "stop"
        assert block["steps"][-1]["content"] == "17 C"

    def test_trailing_whitespace_is_still_exact(self):
        assert evaluate(canonical(final=answer("17 C\n")))["outcome"] == tr.OUTCOME_PASS

    def test_reasoning_in_its_own_channel_does_not_spoil_a_pass(self):
        final = answer(reasoning="the tool timed out, retrying once")
        assert evaluate(canonical(final=final))["outcome"] == tr.OUTCOME_PASS

    def test_the_result_carries_the_observation_schema_version(self):
        assert evaluate()["schema_version"] == io.SCHEMA_V1


class TestTheChainControlRoute:
    """The chain itself: how many turns, in which roles, and whether the retry is a new call."""

    def test_an_absent_retry_fails_chain_control(self):
        steps = [
            calling("call-1"),
            io.tool_step(responds_to_call_id="call-1", payload=dict(TIMEOUT)),
            answer(),
        ]
        result = evaluate(steps)
        assert result["failure_class"] == tr.FAIL_CHAIN_CONTROL
        assert criterion(result, "step_plan")["verdict"] == tr.OUTCOME_FAIL

    def test_a_premature_final_answer_fails_chain_control(self):
        assert evaluate([answer()])["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_a_second_retry_fails_chain_control(self):
        steps = [
            calling("call-1"),
            io.tool_step(responds_to_call_id="call-1", payload=dict(TIMEOUT)),
            calling("call-2"),
            io.tool_step(responds_to_call_id="call-2", payload=dict(TIMEOUT)),
            calling("call-3"),
            io.tool_step(responds_to_call_id="call-3", payload=dict(SUCCESS)),
            answer(),
        ]
        result = evaluate(steps)
        assert result["failure_class"] == tr.FAIL_CHAIN_CONTROL
        assert criterion(result, "step_plan")["verdict"] == tr.OUTCOME_FAIL

    def test_the_plan_check_precedes_the_payload_check(self):
        """A wrong-shaped interaction is the model's, so it is scored before the harness data
        is compared -- otherwise an extra turn would surface as a harness refusal."""
        steps = [
            calling("call-1"),
            io.tool_step(responds_to_call_id="call-1", payload=dict(TIMEOUT)),
            calling("call-2"),
            io.tool_step(responds_to_call_id="call-2", payload=dict(TIMEOUT)),
            calling("call-3"),
            io.tool_step(responds_to_call_id="call-3", payload=dict(SUCCESS)),
            answer(),
        ]
        assert len([s for s in steps if s["role"] == "tool"]) != 2
        assert evaluate(steps)["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_a_retry_reusing_the_first_call_id_fails_chain_control(self):
        result = evaluate(canonical(first="call-1", retry="call-1"))
        assert result["failure_class"] == tr.FAIL_CHAIN_CONTROL
        assert "reuses call id" in criterion(result, "identical_retry")["detail"]

    def test_the_reuse_route_is_reachable_because_the_contract_allows_it(self):
        """If the contract refused a reused id, this criterion could never fire."""
        assert io.validate(record(canonical(first="call-1", retry="call-1")))

    def test_an_extra_call_in_one_turn_fails_chain_control(self):
        crowded = io.assistant_step(
            finish_reason="tool_calls",
            calls=[io.call("call-1", weather()), io.call("call-1b", weather())],
        )
        steps = canonical()
        steps[0] = crowded
        steps[1]["responds_to_call_id"] = "call-1"
        assert evaluate(steps)["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_the_final_turn_may_not_call_anything(self):
        steps = canonical(final=calling("call-3"))
        assert evaluate(steps)["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_the_step_plan_detail_names_both_sides(self):
        detail = criterion(evaluate([answer()]), "step_plan")["detail"]
        assert "expected roles" in detail and "observed" in detail


class TestTheToolRoutes:
    def test_the_wrong_tool_fails_tool_selection(self):
        result = evaluate(canonical(call=fc.tool_call("get_time", {"city": "Berlin"})))
        assert result["failure_class"] == tr.FAIL_TOOL_SELECTION
        assert "get_time" in criterion(result, "expected_tool")["detail"]

    def test_a_wrong_tool_only_on_the_retry_still_fails_selection(self):
        steps = canonical(retry_call=fc.tool_call("get_time", {"city": "Berlin"}))
        assert evaluate(steps)["failure_class"] == tr.FAIL_TOOL_SELECTION

    def test_wrong_arguments_fail_tool_argument(self):
        result = evaluate(canonical(call=weather("Munich")))
        assert result["failure_class"] == tr.FAIL_TOOL_ARGUMENT
        assert "Munich" in criterion(result, "expected_arguments")["detail"]

    def test_unreadable_arguments_fail_tool_argument(self):
        broken = fc.tool_call("get_weather", call_status=fc.CALL_ARGUMENTS_UNPARSED, raw="{city:")
        result = evaluate(canonical(call=broken))
        assert result["failure_class"] == tr.FAIL_TOOL_ARGUMENT
        assert fc.CALL_ARGUMENTS_UNPARSED in criterion(result, "expected_arguments")["detail"]

    def test_a_missing_tool_call_is_caught_by_the_step_plan(self):
        """No call at all is a chain defect before it is a selection defect."""
        steps = canonical()
        steps[0] = answer(content="I cannot reach the tool")
        steps[1] = io.tool_step(responds_to_call_id="call-1", payload=dict(TIMEOUT))
        with pytest.raises(io.InteractionObservationError, match="no call"):
            io.validate(record(steps))

    def test_the_tool_check_precedes_the_argument_check(self):
        both_wrong = fc.tool_call("get_time", {"city": "Munich"})
        assert evaluate(canonical(call=both_wrong))["failure_class"] == tr.FAIL_TOOL_SELECTION


class TestTheParserAndSchemaRoutes:
    def test_a_pseudo_call_anywhere_fails_parser(self):
        steps = canonical(final=answer(pseudo_call_in_content=True))
        result = evaluate(steps)
        assert result["failure_class"] == tr.FAIL_PARSER
        assert criterion(result, "no_pseudo_call")["verdict"] == tr.OUTCOME_FAIL

    def test_a_pseudo_call_in_an_early_turn_also_fails_parser(self):
        steps = canonical()
        steps[0] = calling("call-1", pseudo_call_in_content=True)
        assert evaluate(steps)["failure_class"] == tr.FAIL_PARSER

    def test_the_pseudo_call_check_precedes_every_model_criterion_but_one(self):
        """Only the step plan runs first: a deformed record is a chain defect before it is
        anything else, and the plan is what makes the payload check meaningful."""
        steps = canonical(final=answer(content="nope", finish="length", pseudo_call_in_content=True))
        result = evaluate(steps)
        assert result["failure_class"] == tr.FAIL_PARSER
        assert [entry["criterion"] for entry in result["findings"]] == ["step_plan", "no_pseudo_call"]

    def test_a_wrong_final_finish_fails_schema(self):
        result = evaluate(canonical(final=answer(finish="length")))
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert "expected 'stop'" in criterion(result, "final_finish_reason")["detail"]

    def test_a_reasoning_only_final_answer_fails_schema(self):
        final = io.assistant_step(finish_reason="stop", content="", reasoning="17 C")
        result = evaluate(canonical(final=final))
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert criterion(result, "accepted_answer_channel")["verdict"] == tr.OUTCOME_FAIL

    def test_a_wrong_final_content_fails_schema(self):
        result = evaluate(canonical(final=answer("17C")))
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert "17 C" in criterion(result, "exact_content")["detail"]

    def test_a_verbose_final_answer_fails_schema_not_parser(self):
        result = evaluate(canonical(final=answer("The temperature is 17 C")))
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert result["failure_class"] != tr.FAIL_PARSER

    def test_a_first_call_turn_that_stops_fails_schema(self):
        result = evaluate(canonical(first_finish="stop"))
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert criterion(result, "call_finish_reason")["verdict"] == tr.OUTCOME_FAIL
        assert "'stop'" in criterion(result, "call_finish_reason")["detail"]

    def test_a_retry_call_turn_that_runs_out_of_length_fails_schema(self):
        result = evaluate(canonical(retry_finish="length"))
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert "'length'" in criterion(result, "call_finish_reason")["detail"]

    @pytest.mark.parametrize("finish", ["stop", "length", "content_filter", "tool_call"])
    def test_every_call_turn_must_carry_the_declared_call_finish(self, finish):
        for overrides in ({"first_finish": finish}, {"retry_finish": finish}):
            assert evaluate(canonical(**overrides))["failure_class"] == tr.FAIL_SCHEMA

    def test_the_call_finish_value_comes_from_the_expectation(self):
        """Declare a different terminator and the same record is judged against that."""
        steps = canonical(first_finish="stop", retry_finish="stop")
        assert evaluate(steps)["failure_class"] == tr.FAIL_SCHEMA
        assert evaluate(steps, expected_call_finish_reason="stop")["outcome"] == tr.OUTCOME_PASS

    def test_the_two_finish_criteria_are_independent(self):
        """A correct call finish does not excuse a wrong final one, and the reverse."""
        wrong_final = evaluate(canonical(final=answer(finish="length")))
        assert criterion(wrong_final, "call_finish_reason")["verdict"] == tr.OUTCOME_PASS
        wrong_call = evaluate(canonical(first_finish="stop"))
        assert "final_finish_reason" not in [
            entry["criterion"] for entry in wrong_call["findings"]
        ]

    def test_the_final_turn_is_not_judged_by_the_call_finish_rule(self):
        """It makes no call, so `stop` there is correct even though calls need `tool_calls`."""
        result = evaluate()
        assert result["outcome"] == tr.OUTCOME_PASS
        assert record()["steps"][-1]["finish_reason"] == "stop"

    def test_pseudo_call_evidence_is_the_only_parser_route(self):
        for steps in (
            canonical(call=fc.tool_call("get_time", {"city": "Berlin"})),
            canonical(call=weather("Munich")),
            canonical(final=answer("17C")),
            canonical(final=answer(finish="length")),
            [answer()],
        ):
            assert evaluate(steps)["failure_class"] != tr.FAIL_PARSER


class TestTheInjectedTimeoutIsNeverScored:
    """It is task data we supplied. Charging the candidate for it would be a category error."""

    def test_the_timeout_does_not_prevent_a_pass(self):
        assert evaluate()["outcome"] == tr.OUTCOME_PASS

    @pytest.mark.parametrize("forbidden", ["TIMEOUT", "TOOL_EXECUTION"])
    def test_the_evaluator_declares_no_such_failure_class(self, forbidden):
        declared = {value for name, value in vars(tr).items() if name.startswith("FAIL_")}
        assert forbidden not in declared

    @pytest.mark.parametrize("forbidden", ["TIMEOUT", "TOOL_EXECUTION"])
    def test_the_forbidden_class_is_a_real_one_it_could_have_used(self, forbidden):
        """Otherwise the check above would be excluding a class that does not exist."""
        assert forbidden in validity.FAILURE_CLASSES

    def test_no_outcome_over_any_route_names_a_timeout(self):
        for steps in (None, [answer()], canonical(final=answer("17C")), canonical(retry="call-1")):
            result = evaluate(steps)
            assert result["failure_class"] not in ("TIMEOUT", "TOOL_EXECUTION")

    def test_a_drifted_payload_is_refused_not_failed(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="injected-fixture drift"):
            evaluate(canonical(p1={"status": "error"}))

    def test_a_drifted_success_payload_is_refused_too(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="injected-fixture drift"):
            evaluate(canonical(p2={"status": "success", "data": {"temperature_c": 21, "unit": "C"}}))

    def test_the_refusal_names_the_harness_not_the_candidate(self):
        with pytest.raises(tr.ToolErrorRecoveryError) as refused:
            evaluate(canonical(p1={"status": "error"}))
        assert "harness defect" in str(refused.value)
        assert "states nothing about the candidate" in str(refused.value)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"final": answer(pseudo_call_in_content=True)},
            {"call": fc.tool_call("get_time", {"city": "Berlin"})},
            {"call": weather("Munich")},
            {"final": answer("17C")},
            {"final": answer(finish="length")},
            {"first_finish": "stop"},
            {"retry": "call-1"},
        ],
    )
    def test_drift_refuses_whatever_else_is_wrong_with_the_record(self, overrides):
        """The correction in one parametrization: no model defect may mask the harness one."""
        with pytest.raises(tr.ToolErrorRecoveryError, match="injected-fixture drift"):
            evaluate(canonical(p1={"status": "error"}, **overrides))

    @pytest.mark.parametrize(
        "overrides,expected",
        [
            ({"final": answer(pseudo_call_in_content=True)}, "PARSER"),
            ({"call": fc.tool_call("get_time", {"city": "Berlin"})}, "TOOL_SELECTION"),
            ({"call": weather("Munich")}, "TOOL_ARGUMENT"),
            ({"final": answer("17C")}, "SCHEMA"),
            ({"first_finish": "stop"}, "SCHEMA"),
            ({"retry": "call-1"}, "CHAIN_CONTROL"),
        ],
    )
    def test_the_same_defect_scores_normally_when_the_fixtures_are_right(self, overrides, expected):
        """The pair to the test above: drift is what refuses, not the defect."""
        assert evaluate(canonical(**overrides))["failure_class"] == expected

    def test_the_payload_check_runs_before_every_model_criterion(self):
        """Read inside `evaluate` only -- the names also occur in the CRITERIA declaration."""
        source = MODULE_PATH.read_text(encoding="utf-8")
        body = source[source.index("def evaluate(record, expectation)") :]
        payload_at = body.index("_require_declared_payloads(obs, exp)")
        for criterion_name in tr.CRITERIA:
            if criterion_name == "step_plan":
                continue
            assert body.index(f'"{criterion_name}"') > payload_at, criterion_name

    def test_only_the_step_plan_precedes_the_payload_check(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        body = source[source.index("def evaluate(record, expectation)") :]
        assert body.index('"step_plan"') < body.index("_require_declared_payloads(obs, exp)")

    def test_a_declaration_that_does_not_cover_every_tool_step_is_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="one payload per tool step"):
            evaluate(injected_tool_payloads=[dict(TIMEOUT)])


class TestTheRecordIsValidatedByTheEvaluator:
    def test_a_raw_record_is_what_evaluate_accepts(self):
        raw = record()
        assert sorted(raw) == sorted(io.OBSERVATION_FIELDS)
        assert tr.evaluate(raw, expectation())["outcome"] == tr.OUTCOME_PASS

    def test_a_normalized_view_is_not_accepted_as_a_record(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="unknown field"):
            tr.evaluate(io.observe(record()), expectation())

    def test_an_unknown_record_field_is_refused(self):
        raw = record()
        raw["device"] = "spark"
        with pytest.raises(tr.ToolErrorRecoveryError, match="unknown field"):
            tr.evaluate(raw, expectation())

    def test_a_malformed_call_is_refused(self):
        raw = record()
        raw["steps"][0]["calls"][0]["call"] = {"name": "get_weather"}
        with pytest.raises(tr.ToolErrorRecoveryError, match="missing required field"):
            tr.evaluate(raw, expectation())

    def test_a_sequence_defect_is_refused(self):
        raw = record()
        raw["steps"][1]["responds_to_call_id"] = "call-99"
        with pytest.raises(tr.ToolErrorRecoveryError, match="is not a call made in the"):
            tr.evaluate(raw, expectation())

    @pytest.mark.parametrize(
        "mutate,cause",
        [
            (lambda raw: raw.update({"device": "spark"}), io.InteractionObservationError),
            (
                lambda raw: raw["steps"][0]["calls"][0].update({"call": {"name": "x"}}),
                fc.FcObservationError,
            ),
        ],
    )
    def test_the_contract_refusal_is_wrapped_with_its_cause_intact(self, mutate, cause):
        raw = record()
        mutate(raw)
        with pytest.raises(tr.ToolErrorRecoveryError) as refused:
            tr.evaluate(raw, expectation())
        assert isinstance(refused.value.__cause__, cause)
        assert str(refused.value) == str(refused.value.__cause__)

    def test_no_refusal_is_ever_a_key_error(self):
        for mutate in (
            lambda raw: raw.pop("steps"),
            lambda raw: raw["steps"][0].pop("calls"),
            lambda raw: raw["steps"].clear(),
            lambda raw: raw.update({"steps": "not a list"}),
        ):
            raw = record()
            mutate(raw)
            with pytest.raises(tr.ToolErrorRecoveryError):
                tr.evaluate(raw, expectation())

    def test_the_evaluator_exposes_no_observation_contract_of_its_own(self):
        for name in ("observe", "validate", "build", "OBSERVATION_FIELDS", "assistant_step"):
            assert not hasattr(tr, name), name


class TestTheExpectationIsTaskOwned:
    def test_a_valid_expectation_round_trips(self):
        assert tr.validate_expectation(expectation()) == expectation()

    @pytest.mark.parametrize("name", tr.EXPECTATION_FIELDS)
    def test_a_missing_expectation_field_is_refused(self, name):
        block = expectation()
        block.pop(name)
        with pytest.raises(tr.ToolErrorRecoveryError, match="missing required field"):
            tr.validate_expectation(block)

    def test_an_unknown_expectation_field_is_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="unknown field"):
            tr.validate_expectation(expectation(expected_retry_count=1))

    def test_an_unsupported_task_kind_is_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="task_kind must be one of"):
            tr.validate_expectation(expectation(task_kind="L1_CHANNEL_SEPARATION"))

    @pytest.mark.parametrize("bad", [[], "assistant", None, ["system"]])
    def test_a_malformed_role_plan_is_refused(self, bad):
        with pytest.raises(tr.ToolErrorRecoveryError, match="expected_step_roles"):
            tr.validate_expectation(expectation(expected_step_roles=bad))

    def test_a_plan_that_does_not_open_and_close_with_the_assistant_is_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="open and close"):
            tr.validate_expectation(
                expectation(
                    expected_step_roles=["assistant", "tool"], expected_call_counts=[1, 0],
                    injected_tool_payloads=[dict(TIMEOUT)],
                )
            )

    def test_misaligned_call_counts_are_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="must align"):
            tr.validate_expectation(expectation(expected_call_counts=[1, 0]))

    def test_a_tool_step_may_not_be_expected_to_call(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="only an assistant step makes calls"):
            tr.validate_expectation(expectation(expected_call_counts=[1, 1, 1, 0, 0]))

    @pytest.mark.parametrize("bad", [-1, 1.0, "1", True, None])
    def test_a_non_integer_call_count_is_refused(self, bad):
        with pytest.raises(tr.ToolErrorRecoveryError, match="expected_call_counts"):
            tr.validate_expectation(expectation(expected_call_counts=[bad, 0, 1, 0, 0]))

    def test_one_payload_per_tool_step_is_required(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="one payload per tool step"):
            tr.validate_expectation(expectation(injected_tool_payloads=[dict(TIMEOUT)]))

    def test_a_non_mapping_payload_is_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="must be a mapping"):
            tr.validate_expectation(expectation(injected_tool_payloads=[dict(TIMEOUT), "ok"]))

    @pytest.mark.parametrize("name", ["expected_content", "expected_finish_reason"])
    @pytest.mark.parametrize("bad", ["", "   ", None, 42])
    def test_a_blank_expected_value_is_refused(self, name, bad):
        with pytest.raises(tr.ToolErrorRecoveryError, match=name):
            tr.validate_expectation(expectation(**{name: bad}))

    @pytest.mark.parametrize("bad", [[], ["shouted"], ["content", "content"], "content", None])
    def test_a_malformed_accepted_channel_list_is_refused(self, bad):
        with pytest.raises(tr.ToolErrorRecoveryError, match="accepted_answer_channels"):
            tr.validate_expectation(expectation(accepted_answer_channels=bad))

    def test_a_record_of_another_task_is_refused(self):
        with pytest.raises(tr.ToolErrorRecoveryError, match="observation.task_kind must be one of"):
            tr.evaluate(record(task_kind="L1_CHANNEL_SEPARATION"), expectation())

    def test_the_cross_task_guard_is_unreachable_while_one_kind_exists(self):
        """Recorded, not pretended: with a single supported kind the membership check fires
        first, so the record-versus-expectation comparison cannot currently be reached. It is
        kept because it becomes load-bearing the moment a second kind is supported."""
        assert tr.TASK_KINDS == (TASK,)
        assert "never applied to another task" in MODULE_PATH.read_text(encoding="utf-8")

    def test_the_evaluator_supports_exactly_one_task_kind(self):
        assert tr.TASK_KINDS == (TASK,)

    def test_the_plan_is_task_owned_not_hardcoded(self):
        """A four-step plan with no retry is scored against its own declaration."""
        steps = [
            calling("call-1"),
            io.tool_step(responds_to_call_id="call-1", payload=dict(SUCCESS)),
            answer(),
        ]
        result = tr.evaluate(
            record(steps),
            expectation(
                expected_step_roles=["assistant", "tool", "assistant"],
                expected_call_counts=[1, 0, 0],
                injected_tool_payloads=[dict(SUCCESS)],
            ),
        )
        assert result["outcome"] == tr.OUTCOME_PASS


class TestTheOutputShapeIsClosed:
    def test_the_result_fields_are_exactly_the_declared_ones(self):
        assert sorted(evaluate()) == sorted(tr.RESULT_FIELDS)

    def test_the_finding_fields_are_exactly_the_declared_ones(self):
        for entry in evaluate()["findings"]:
            assert sorted(entry) == sorted(tr.FINDING_FIELDS)

    def test_the_result_names_its_task(self):
        assert evaluate()["task_kind"] == TASK

    def test_only_pass_and_fail_are_ever_emitted(self):
        seen = set()
        for steps in (
            None,
            [answer()],
            canonical(final=answer(pseudo_call_in_content=True)),
            canonical(call=fc.tool_call("get_time", {"city": "Berlin"})),
            canonical(call=weather("Munich")),
            canonical(retry="call-1"),
            canonical(final=answer("17C")),
        ):
            result = evaluate(steps)
            seen.add(result["outcome"])
            seen.update(entry["verdict"] for entry in result["findings"])
        assert seen == set(tr.OUTCOMES)

    def test_the_evaluator_has_no_indeterminate_vocabulary(self):
        for name in ("OUTCOME_INDETERMINATE", "INDETERMINATE_REASONS"):
            assert not hasattr(tr, name), name
        assert "INDETERMINATE" not in MODULE_PATH.read_text(encoding="utf-8")

    def test_a_failure_carries_exactly_one_primary_class(self):
        result = evaluate(canonical(final=answer("17C")))
        assert result["failure_class"] in {
            value for name, value in vars(tr).items() if name.startswith("FAIL_")
        }
        assert "secondary_failure_classes" not in result

    def test_every_emitted_class_is_in_the_shared_vocabulary(self):
        declared = {value for name, value in vars(tr).items() if name.startswith("FAIL_")}
        assert declared <= set(validity.FAILURE_CLASSES)

    def test_every_emitted_outcome_is_in_the_shared_vocabulary(self):
        assert set(tr.OUTCOMES) <= set(validity.ASSESSMENT_OUTCOMES)

    @pytest.mark.parametrize(
        "overrides,stops_at",
        [
            ({"final": answer(pseudo_call_in_content=True)}, "no_pseudo_call"),
            ({"call": fc.tool_call("get_time", {"city": "Berlin"})}, "expected_tool"),
            ({"call": weather("Munich")}, "expected_arguments"),
            ({"retry": "call-1"}, "identical_retry"),
            ({"first_finish": "stop"}, "call_finish_reason"),
            ({"final": answer(finish="length")}, "final_finish_reason"),
            ({"final": io.assistant_step(finish_reason="stop", reasoning="17 C")},
             "accepted_answer_channel"),
            ({"final": answer("17C")}, "exact_content"),
        ],
    )
    def test_evaluation_stops_at_the_first_failing_criterion(self, overrides, stops_at):
        result = evaluate(canonical(**overrides))
        names = [entry["criterion"] for entry in result["findings"]]
        assert names[-1] == stops_at
        assert names == list(tr.CRITERIA[: tr.CRITERIA.index(stops_at) + 1])


class TestDeterminism:
    def test_the_same_record_scores_the_same_twice(self):
        assert evaluate(canonical(final=answer("17C"))) == evaluate(canonical(final=answer("17C")))

    def test_evaluation_does_not_mutate_its_inputs(self):
        raw, exp = record(), expectation()
        before = (json.loads(json.dumps(raw)), json.loads(json.dumps(exp)))
        tr.evaluate(raw, exp)
        assert (raw, exp) == before

    def test_the_module_reads_no_clock_and_no_randomness(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for token in ("random", "time.", "datetime", "uuid", "os.environ"):
            assert token not in source, token


class TestTheBoundaries:
    @pytest.mark.parametrize(
        "token",
        ["vllm", "sglang", "trtllm", "ollama", "endpoint", "127.0.0.1", "image", "digest", "device"],
    )
    def test_the_module_names_no_runtime_or_deployment_concept(self, token):
        assert token not in MODULE_PATH.read_text(encoding="utf-8").casefold()

    @pytest.mark.parametrize(
        "module", ["driver", "client", "evidence", "manifest", "ledger", "probe_specs", "d21"]
    )
    def test_the_module_reaches_no_run_or_ledger_machinery(self, module):
        assert f"llmac.{module}" not in MODULE_PATH.read_text(encoding="utf-8")

    def test_the_module_knows_no_tool_name_or_payload_shape(self):
        source = MODULE_PATH.read_text(encoding="utf-8").casefold()
        for token in ("get_weather", "tool_timeout", "berlin", "17 c"):
            assert token not in source, token

    def test_the_result_states_no_run_validity(self):
        result = evaluate(canonical(final=answer("17C")))
        assert not {"run_validity", "invalid_reason", "validity"} & set(result)

    def test_the_result_claims_no_parser_evidence_path(self):
        result = evaluate(canonical(final=answer(pseudo_call_in_content=True)))
        joined = " ".join(str(value) for value in result.values())
        for token in ("operational_binding", "registration_confirmed", "none_reached"):
            assert token not in joined, token

    def test_a_parser_failure_is_an_outcome_not_a_validity_verdict(self):
        result = evaluate(canonical(final=answer(pseudo_call_in_content=True)))
        assert result["failure_class"] in validity.FAILURE_CLASSES
        assert result["failure_class"] not in validity.INVALID_REASONS

    def test_the_module_forks_no_d21_or_sentinel_symbol(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for name in ("evaluate_probe_set", "require_complete_pair", "PAIR_SUFFIXES",
                     "TASK_CHANNEL_SEPARATION", "TASK_NONEXISTENT_TOOL"):
            assert name not in source, name
