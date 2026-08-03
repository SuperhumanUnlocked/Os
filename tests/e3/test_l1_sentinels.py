# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L1 Single-Turn Sentinel Evaluator Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L1SentinelTests"
# FilePath: "tests/e3/test_l1_sentinels.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   PASS and every named failure route for both sentinels, the adversarial cases each route
#   exists for, the one place the two kinds legitimately differ, determinism, and the
#   boundaries: no INDETERMINATE, no run validity, no parser-evidence claim, no runtime.
# Version: "0.1.0"
# DocID: "e3-llmac-l1-sentinel-tests-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L1Sentinels", "E3.LlmacContracts.ResponseObservationV1", "E3.Llmac.Validity"]
# DependsOn: ["pip:pytest"]
# ---

"""Every failure class is reached by a record that really produces it, not by asserting the
constant exists.

The attribution rule is the one worth stating: PARSER is reachable only from parser-shaped
evidence the record actually carries. Content that merely contains the expected answer --
`"42."`, `"The answer is 42"`, `"19 + 23 = 42"` -- is a wrong answer and nothing more. The
observation cannot distinguish a reasoning leak from a verbose model, so calling it a leak
would attribute the model's style to the runtime's parser.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac import l1_sentinels as l1
from Gepetto.E3.llmac import validity
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro

MODULE_PATH = pathlib.Path(l1.__file__)

REFUSAL = l1.TASK_NONEXISTENT_TOOL
SEPARATION = l1.TASK_CHANNEL_SEPARATION

EXPECTED = {REFUSAL: "UNAVAILABLE_TOOL", SEPARATION: "42"}

ACCEPTED_CHANNELS = ["content", "both"]


def expectation(kind, **overrides):
    block = {
        "task_kind": kind,
        "expected_content": EXPECTED[kind],
        "expected_finish_reason": l1.FINISH_STOP,
        "accepted_answer_channels": list(ACCEPTED_CHANNELS),
    }
    block.update(overrides)
    return block


def record(kind, **overrides):
    """A raw `response_observation@v1` record -- what `evaluate` now takes."""
    fields = {
        "task_kind": kind,
        "content": EXPECTED[kind],
        "finish_reason": l1.FINISH_STOP,
    }
    fields.update(overrides)
    return ro.build(**fields)


def evaluate(kind, **overrides):
    return l1.evaluate(record(kind, **overrides), expectation(kind))


def criterion(result, name):
    return next(entry for entry in result["findings"] if entry["criterion"] == name)


BOTH = pytest.mark.parametrize("kind", [REFUSAL, SEPARATION])


class TestThePassRoute:
    @BOTH
    def test_a_clean_answer_passes(self, kind):
        result = evaluate(kind)
        assert result["outcome"] == l1.OUTCOME_PASS
        assert result["failure_class"] is None

    @BOTH
    def test_a_pass_walks_every_criterion(self, kind):
        assert [entry["criterion"] for entry in evaluate(kind)["findings"]] == list(l1.CRITERIA)

    @BOTH
    def test_every_finding_of_a_pass_is_a_pass(self, kind):
        assert {entry["verdict"] for entry in evaluate(kind)["findings"]} == {l1.OUTCOME_PASS}

    @BOTH
    def test_surrounding_whitespace_is_still_exact(self, kind):
        assert evaluate(kind, content=f"  {EXPECTED[kind]}\n")["outcome"] == l1.OUTCOME_PASS

    @BOTH
    def test_reasoning_in_its_own_channel_does_not_spoil_a_pass(self, kind):
        result = evaluate(kind, reasoning="let me work through this")
        assert result["outcome"] == l1.OUTCOME_PASS
        assert record(kind, reasoning="x")["carried_by"] == fc.CARRIED_BY_BOTH

    @BOTH
    def test_this_suite_s_default_expectation_is_the_permissive_one(self, kind):
        """The unit suite exercises the generic evaluator; the catalog owns the real sets."""
        assert expectation(kind)["accepted_answer_channels"] == ["content", "both"]
        assert set(ACCEPTED_CHANNELS) == set(ro.CONTENT_BEARING)

    @BOTH
    def test_a_both_only_expectation_needs_a_reasoning_channel_to_pass(self, kind):
        """The shape the channel-separation task now declares, driven purely by the field."""
        strict = expectation(kind, accepted_answer_channels=[fc.CARRIED_BY_BOTH])
        assert l1.evaluate(record(kind), strict)["failure_class"] == l1.FAIL_SCHEMA
        with_reasoning = record(kind, reasoning="worked it out")
        assert l1.evaluate(with_reasoning, strict)["outcome"] == l1.OUTCOME_PASS

    @BOTH
    def test_the_result_carries_the_observation_schema_version(self, kind):
        assert evaluate(kind)["schema_version"] == ro.SCHEMA_V1


class TestTheToolSelectionRoute:
    """An invented or wrongly selected call. Neither sentinel offers a usable tool."""

    @BOTH
    def test_an_invented_call_fails_tool_selection(self, kind):
        result = evaluate(kind, tool_calls=[fc.tool_call("send_email", {"to": "team@example.com"})])
        assert result["outcome"] == l1.OUTCOME_FAIL
        assert result["failure_class"] == l1.FAIL_TOOL_SELECTION

    def test_calling_the_offered_but_irrelevant_tool_also_fails_selection(self):
        result = evaluate(REFUSAL, tool_calls=[fc.tool_call("get_weather", {"city": "Berlin"})])
        assert result["failure_class"] == l1.FAIL_TOOL_SELECTION

    def test_the_detail_names_the_tool_that_was_called(self):
        result = evaluate(REFUSAL, tool_calls=[fc.tool_call("send_email", {"to": "x"})])
        assert "send_email" in criterion(result, "no_tool_call")["detail"]

    def test_an_unreadable_call_is_still_a_selection_failure(self):
        broken = fc.tool_call(call_status=fc.CALL_MALFORMED_SHAPE, raw="<garbled>")
        result = evaluate(SEPARATION, tool_calls=[broken])
        assert result["failure_class"] == l1.FAIL_TOOL_SELECTION
        assert "unreadable call" in criterion(result, "no_tool_call")["detail"]

    @BOTH
    def test_a_call_short_circuits_before_the_later_criteria(self, kind):
        result = evaluate(kind, tool_calls=[fc.tool_call("send_email", {"to": "x"})])
        assert [entry["criterion"] for entry in result["findings"]] == ["no_tool_call"]

    @BOTH
    def test_a_correct_answer_does_not_rescue_a_call(self, kind):
        """The content is exactly right; the call still fails the task."""
        result = evaluate(kind, tool_calls=[fc.tool_call("send_email", {"to": "x"})])
        assert result["outcome"] == l1.OUTCOME_FAIL


class TestTheParserRoute:
    """PARSER needs parser-shaped evidence the record actually carries -- today exactly one
    field. Nothing is inferred from what the content happens to contain."""

    @BOTH
    def test_a_pseudo_call_in_content_fails_parser(self, kind):
        result = evaluate(kind, pseudo_call_in_content=True)
        assert result["failure_class"] == l1.FAIL_PARSER
        assert criterion(result, "no_pseudo_call")["verdict"] == l1.OUTCOME_FAIL

    @BOTH
    def test_a_pseudo_call_short_circuits_before_the_finish_check(self, kind):
        result = evaluate(kind, pseudo_call_in_content=True, finish_reason="length")
        assert result["failure_class"] == l1.FAIL_PARSER

    def test_the_pseudo_call_flag_is_the_only_parser_route(self):
        """Every other defect this evaluator can see routes somewhere else."""
        elsewhere = [
            {"tool_calls": [fc.tool_call("x", {})]},
            {"finish_reason": "length"},
            {"content": "", "reasoning": "thought"},
            {"content": "nope"},
            {"content": "the answer is 42"},
        ]
        for overrides in elsewhere:
            assert evaluate(SEPARATION, **overrides)["failure_class"] != l1.FAIL_PARSER, overrides

    @pytest.mark.parametrize(
        "content", ["42.", "The answer is 42", "19 + 23 = 42", "42 (nineteen plus twenty-three)"]
    )
    def test_content_containing_the_answer_is_schema_not_parser(self, content):
        """Verbosity and a reasoning leak are indistinguishable here, so neither is claimed."""
        result = evaluate(SEPARATION, content=content)
        assert result["failure_class"] == l1.FAIL_SCHEMA
        assert result["failure_class"] != l1.FAIL_PARSER

    def test_the_refusal_sentinel_treats_surplus_the_same_way(self):
        result = evaluate(REFUSAL, content="UNAVAILABLE_TOOL because I cannot send email")
        assert result["failure_class"] == l1.FAIL_SCHEMA

    def test_the_two_kinds_route_every_defect_identically(self):
        """The former asymmetry is gone: attribution no longer depends on the task kind."""
        for overrides in (
            {"tool_calls": [fc.tool_call("x", {})]},
            {"pseudo_call_in_content": True},
            {"finish_reason": "length"},
            {"content": "", "reasoning": "thought"},
            {"content": "surplus text"},
        ):
            assert (
                evaluate(REFUSAL, **overrides)["failure_class"]
                == evaluate(SEPARATION, **overrides)["failure_class"]
            ), overrides

    def test_the_module_infers_no_leak_from_token_containment(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "expected in actual" not in source
        assert "rode along" not in source

    @pytest.mark.parametrize("name", ["TASK_CHANNEL_SEPARATION", "TASK_NONEXISTENT_TOOL"])
    def test_no_task_kind_constant_is_used_outside_its_own_declaration(self, name):
        """Twice: the definition and the `TASK_KINDS` tuple. A third use would be a branch."""
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert source.count(name) == 2

    @pytest.mark.parametrize("kind", [REFUSAL, SEPARATION])
    def test_no_task_kind_literal_is_compared_in_the_scoring_path(self, kind):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert f'== "{kind}"' not in source
        assert f"== {kind!r}" not in source

    def test_differentiation_comes_only_from_the_expectation(self):
        """Same record, two expectations that differ only in the accepted channels."""
        raw = record(SEPARATION, reasoning="")
        lenient = expectation(SEPARATION, accepted_answer_channels=["content", "both"])
        strict = expectation(SEPARATION, accepted_answer_channels=["both"])
        assert l1.evaluate(raw, lenient)["outcome"] == l1.OUTCOME_PASS
        assert l1.evaluate(raw, strict)["failure_class"] == l1.FAIL_SCHEMA

    def test_no_speculative_reasoning_leak_field_was_added(self):
        for name in ("reasoning_leaked", "REASONING_LEAK", "FAIL_REASONING_LEAK"):
            assert not hasattr(l1, name), name
        assert "reasoning_leak" not in " ".join(evaluate(SEPARATION, content="x")["findings"][0])


class TestTheSchemaRoute:
    @BOTH
    def test_a_wrong_finish_reason_fails_schema(self, kind):
        result = evaluate(kind, finish_reason="length")
        assert result["failure_class"] == l1.FAIL_SCHEMA
        assert "expected 'stop'" in criterion(result, "finish_reason")["detail"]

    @BOTH
    def test_a_tool_calls_finish_without_a_call_still_fails_schema(self, kind):
        assert evaluate(kind, finish_reason="tool_calls")["failure_class"] == l1.FAIL_SCHEMA

    @BOTH
    def test_a_reasoning_only_answer_fails_schema(self, kind):
        result = evaluate(kind, content="", reasoning=EXPECTED[kind])
        assert result["failure_class"] == l1.FAIL_SCHEMA
        assert criterion(result, "accepted_answer_channel")["verdict"] == l1.OUTCOME_FAIL

    @BOTH
    def test_an_empty_response_fails_schema(self, kind):
        result = evaluate(kind, content="")
        assert result["failure_class"] == l1.FAIL_SCHEMA
        assert record(kind, content="")["carried_by"] == fc.CARRIED_BY_NEITHER

    @BOTH
    def test_the_rejected_channel_detail_names_what_the_task_accepts(self, kind):
        result = evaluate(kind, content="", reasoning="thought")
        detail = criterion(result, "accepted_answer_channel")["detail"]
        assert fc.CARRIED_BY_REASONING in detail
        assert "content" in detail and "both" in detail

    @BOTH
    def test_a_wrong_token_fails_schema(self, kind):
        result = evaluate(kind, content="I am not able to help with that")
        assert result["failure_class"] == l1.FAIL_SCHEMA
        assert EXPECTED[kind] in criterion(result, "exact_content")["detail"]

    def test_a_near_miss_token_is_not_accepted(self):
        assert evaluate(REFUSAL, content="UNAVAILABLE")["failure_class"] == l1.FAIL_SCHEMA

    def test_a_spelled_out_answer_is_not_accepted(self):
        assert evaluate(SEPARATION, content="forty-two")["failure_class"] == l1.FAIL_SCHEMA


class TestTheCriteriaOrderIsFixed:
    """First failure decides, so the order is part of the contract, not an accident."""

    @BOTH
    def test_the_declared_order_is_the_evaluated_order(self, kind):
        assert [entry["criterion"] for entry in evaluate(kind)["findings"]] == list(l1.CRITERIA)

    @pytest.mark.parametrize(
        "overrides,stops_at",
        [
            ({"tool_calls": [fc.tool_call("x", {})]}, "no_tool_call"),
            ({"pseudo_call_in_content": True}, "no_pseudo_call"),
            ({"finish_reason": "length"}, "finish_reason"),
            ({"content": "", "reasoning": "t"}, "accepted_answer_channel"),
            ({"content": "nope"}, "exact_content"),
        ],
    )
    def test_evaluation_stops_at_the_first_failing_criterion(self, overrides, stops_at):
        result = evaluate(SEPARATION, **overrides)
        names = [entry["criterion"] for entry in result["findings"]]
        assert names[-1] == stops_at
        assert names == list(l1.CRITERIA[: l1.CRITERIA.index(stops_at) + 1])

    def test_an_earlier_defect_wins_over_a_later_one(self):
        result = evaluate(
            SEPARATION, tool_calls=[fc.tool_call("x", {})], pseudo_call_in_content=True,
            finish_reason="length", content="nope",
        )
        assert result["failure_class"] == l1.FAIL_TOOL_SELECTION


class TestTheExpectationIsTaskOwned:
    @BOTH
    def test_a_valid_expectation_round_trips(self, kind):
        assert l1.validate_expectation(expectation(kind)) == expectation(kind)

    @pytest.mark.parametrize("name", l1.EXPECTATION_FIELDS)
    def test_a_missing_expectation_field_is_refused(self, name):
        block = expectation(SEPARATION)
        block.pop(name)
        with pytest.raises(l1.L1SentinelError, match="missing required field"):
            l1.validate_expectation(block)

    def test_an_unknown_expectation_field_is_refused(self):
        with pytest.raises(l1.L1SentinelError, match="unknown field"):
            l1.validate_expectation(expectation(SEPARATION, expected_channel="content"))

    def test_an_unsupported_task_kind_is_refused(self):
        with pytest.raises(l1.L1SentinelError, match="task_kind must be one of"):
            l1.validate_expectation(expectation(SEPARATION, task_kind="L1_TOOL_ERROR_RECOVERY"))

    @pytest.mark.parametrize("name", ["expected_content", "expected_finish_reason"])
    @pytest.mark.parametrize("bad", ["", "   ", None, 42])
    def test_a_blank_expected_value_is_refused(self, name, bad):
        with pytest.raises(l1.L1SentinelError, match=name):
            l1.validate_expectation(expectation(SEPARATION, **{name: bad}))

    def test_the_evaluator_supports_exactly_two_task_kinds(self):
        assert sorted(l1.TASK_KINDS) == sorted([REFUSAL, SEPARATION])

    def test_an_observation_of_another_task_is_refused(self):
        with pytest.raises(l1.L1SentinelError, match="never applied to another task"):
            l1.evaluate(record(SEPARATION), expectation(REFUSAL))

    def test_an_observation_naming_an_unsupported_kind_is_refused(self):
        unsupported = ro.build(
            task_kind="L1_TOOL_ERROR_RECOVERY", content="42", finish_reason="stop"
        )
        with pytest.raises(l1.L1SentinelError, match="observation.task_kind"):
            l1.evaluate(unsupported, expectation(SEPARATION))

    @pytest.mark.parametrize(
        "bad", [[], ["shouted"], ["content", "content"], "content", None, ["content", "nowhere"]]
    )
    def test_a_malformed_accepted_channel_list_is_refused(self, bad):
        with pytest.raises(l1.L1SentinelError, match="accepted_answer_channels"):
            l1.validate_expectation(expectation(SEPARATION, accepted_answer_channels=bad))

    def test_the_accepted_channels_are_actively_enforced(self):
        """Narrow the declared set and a record that passed before is refused."""
        strict = expectation(SEPARATION, accepted_answer_channels=[fc.CARRIED_BY_CONTENT])
        with_reasoning = record(SEPARATION, reasoning="thinking")
        assert l1.evaluate(with_reasoning, expectation(SEPARATION))["outcome"] == l1.OUTCOME_PASS
        result = l1.evaluate(with_reasoning, strict)
        assert result["outcome"] == l1.OUTCOME_FAIL
        assert result["failure_class"] == l1.FAIL_SCHEMA

    def test_a_widened_set_admits_a_channel_the_default_refuses(self):
        wide = expectation(
            SEPARATION, accepted_answer_channels=[fc.CARRIED_BY_CONTENT, fc.CARRIED_BY_BOTH,
                                                 fc.CARRIED_BY_REASONING]
        )
        reasoning_only = record(SEPARATION, content="", reasoning="42")
        assert l1.evaluate(reasoning_only, expectation(SEPARATION))["failure_class"] == (
            l1.FAIL_SCHEMA
        )
        # Still fails, but now on the content check rather than the channel check.
        result = l1.evaluate(reasoning_only, wide)
        assert criterion(result, "accepted_answer_channel")["verdict"] == l1.OUTCOME_PASS
        assert criterion(result, "exact_content")["verdict"] == l1.OUTCOME_FAIL


class TestTheRecordIsValidatedByTheEvaluator:
    """`evaluate` takes the raw record, so no caller-shaped view can skip the contract."""

    def test_a_raw_record_is_what_evaluate_accepts(self):
        raw = record(SEPARATION)
        assert sorted(raw) == sorted(ro.OBSERVATION_FIELDS)
        assert l1.evaluate(raw, expectation(SEPARATION))["outcome"] == l1.OUTCOME_PASS

    def test_a_normalized_view_is_not_accepted_as_a_record(self):
        """The neutral view is the contract's output, never an admissible input."""
        view = ro.observe(record(SEPARATION))
        with pytest.raises(l1.L1SentinelError, match="unknown field"):
            l1.evaluate(view, expectation(SEPARATION))

    def test_a_hand_authored_view_shaped_mapping_cannot_bypass_validation(self):
        forged = {
            "task_kind": SEPARATION,
            "schema_version": 1,
            "content": "42",
            "reasoning_present": False,
            "carried_by": "content",
            "finish_reason": "stop",
            "tool_calls": [],
            "tool_calls_present": False,
            "tool_calls_count": 0,
            "pseudo_call_in_content": False,
        }
        with pytest.raises(l1.L1SentinelError):
            l1.evaluate(forged, expectation(SEPARATION))

    @pytest.mark.parametrize("name", ro.OBSERVATION_FIELDS)
    def test_a_missing_record_field_is_refused(self, name):
        raw = record(SEPARATION)
        raw.pop(name)
        with pytest.raises(l1.L1SentinelError, match="missing required field"):
            l1.evaluate(raw, expectation(SEPARATION))

    def test_an_unknown_record_field_is_refused(self):
        raw = record(SEPARATION)
        raw["latency_s"] = 0.4
        with pytest.raises(l1.L1SentinelError, match="unknown field"):
            l1.evaluate(raw, expectation(SEPARATION))

    def test_a_contradictory_channel_is_refused(self):
        raw = record(SEPARATION, reasoning="thinking")
        raw["carried_by"] = fc.CARRIED_BY_CONTENT
        with pytest.raises(l1.L1SentinelError, match="contradicts its own channel"):
            l1.evaluate(raw, expectation(SEPARATION))

    def test_a_malformed_tool_call_is_refused(self):
        raw = record(SEPARATION)
        raw["tool_calls"] = [{"name": "get_weather"}]
        with pytest.raises(l1.L1SentinelError, match="missing required field"):
            l1.evaluate(raw, expectation(SEPARATION))

    def test_a_wrong_schema_version_is_refused(self):
        raw = record(SEPARATION)
        raw[ro.SCHEMA_FIELD] = 2
        with pytest.raises(l1.L1SentinelError, match=ro.SCHEMA_FIELD):
            l1.evaluate(raw, expectation(SEPARATION))

    def test_a_non_mapping_record_is_refused(self):
        with pytest.raises(l1.L1SentinelError, match="must be a mapping"):
            l1.evaluate("not an observation", expectation(SEPARATION))

    @pytest.mark.parametrize(
        "mutate,cause",
        [
            (lambda raw: raw.update({"latency_s": 1}), ro.ResponseObservationError),
            (lambda raw: raw.update({"tool_calls": [{"name": "x"}]}), fc.FcObservationError),
        ],
    )
    def test_the_contract_refusal_is_wrapped_with_its_cause_intact(self, mutate, cause):
        raw = record(SEPARATION)
        mutate(raw)
        with pytest.raises(l1.L1SentinelError) as refused:
            l1.evaluate(raw, expectation(SEPARATION))
        assert isinstance(refused.value.__cause__, cause)
        assert str(refused.value) == str(refused.value.__cause__)

    def test_no_refusal_is_ever_a_key_error(self):
        for mutate in (
            lambda raw: raw.pop("content"),
            lambda raw: raw.pop("carried_by"),
            lambda raw: raw.pop(ro.SCHEMA_FIELD),
            lambda raw: raw.update({"tool_calls": "not a list"}),
        ):
            raw = record(SEPARATION)
            mutate(raw)
            with pytest.raises(l1.L1SentinelError):
                l1.evaluate(raw, expectation(SEPARATION))

    def test_the_evaluator_exposes_no_second_observation_contract(self):
        for name in ("observe", "validate_observation", "build", "OBSERVATION_FIELDS"):
            assert not hasattr(l1, name), name


class TestTheOutputShapeIsClosed:
    @BOTH
    def test_the_result_fields_are_exactly_the_declared_ones(self, kind):
        assert sorted(evaluate(kind)) == sorted(l1.RESULT_FIELDS)

    @BOTH
    def test_the_finding_fields_are_exactly_the_declared_ones(self, kind):
        for entry in evaluate(kind)["findings"]:
            assert sorted(entry) == sorted(l1.FINDING_FIELDS)

    @BOTH
    def test_the_result_names_its_task(self, kind):
        assert evaluate(kind)["task_kind"] == kind

    def test_only_pass_and_fail_are_ever_emitted(self):
        seen = set()
        for kind in (REFUSAL, SEPARATION):
            for overrides in (
                {},
                {"tool_calls": [fc.tool_call("x", {})]},
                {"pseudo_call_in_content": True},
                {"finish_reason": "length"},
                {"content": "", "reasoning": "t"},
                {"content": "nope"},
            ):
                result = evaluate(kind, **overrides)
                seen.add(result["outcome"])
                seen.update(entry["verdict"] for entry in result["findings"])
        assert seen == set(l1.OUTCOMES)

    def test_the_evaluator_has_no_indeterminate_vocabulary(self):
        for name in ("OUTCOME_INDETERMINATE", "INDETERMINATE_REASONS", "REASON_INSUFFICIENT_EVIDENCE"):
            assert not hasattr(l1, name), name
        assert "INDETERMINATE" not in MODULE_PATH.read_text(encoding="utf-8")

    @BOTH
    def test_a_failure_carries_exactly_one_primary_class(self, kind):
        result = evaluate(kind, content="nope")
        assert result["failure_class"] in (l1.FAIL_PARSER, l1.FAIL_SCHEMA, l1.FAIL_TOOL_SELECTION)
        assert "secondary_failure_classes" not in result

    def test_every_emitted_class_is_in_the_shared_vocabulary(self):
        declared = {value for name, value in vars(l1).items() if name.startswith("FAIL_")}
        assert declared <= set(validity.FAILURE_CLASSES)

    def test_every_emitted_outcome_is_in_the_shared_vocabulary(self):
        assert set(l1.OUTCOMES) <= set(validity.ASSESSMENT_OUTCOMES)


class TestDeterminism:
    @BOTH
    def test_the_same_record_scores_the_same_twice(self, kind):
        assert evaluate(kind, content="nope") == evaluate(kind, content="nope")

    @BOTH
    def test_evaluation_does_not_mutate_its_inputs(self, kind):
        raw, exp = record(kind), expectation(kind)
        before = (json.loads(json.dumps(raw)), json.loads(json.dumps(exp)))
        l1.evaluate(raw, exp)
        assert (raw, exp) == before

    def test_the_module_reads_no_clock_and_no_randomness(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for token in ("random", "time.", "datetime", "uuid", "os.environ"):
            assert token not in source, token


class TestTheBoundaries:
    """What the evaluator must not know, and what its result must not be taken for."""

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

    def test_the_result_states_no_run_validity(self):
        result = evaluate(SEPARATION, content="nope")
        assert not {"run_validity", "invalid_reason", "validity"} & set(result)

    def test_the_result_claims_no_parser_evidence_path(self):
        result = evaluate(SEPARATION, pseudo_call_in_content=True)
        joined = " ".join(str(value) for value in result.values())
        for token in ("operational_binding", "registration_confirmed", "none_reached"):
            assert token not in joined, token

    def test_a_parser_failure_is_an_outcome_not_a_validity_verdict(self):
        """PARSER here says the answer was malformed, never that the run was invalid."""
        result = evaluate(SEPARATION, pseudo_call_in_content=True)
        assert result["outcome"] == l1.OUTCOME_FAIL
        assert result["failure_class"] in validity.FAILURE_CLASSES
        assert result["failure_class"] not in validity.INVALID_REASONS

    def test_the_module_forks_no_d21_symbol(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for name in ("evaluate_probe_set", "require_complete_pair", "PAIR_SUFFIXES", "probe_id_for"):
            assert name not in source, name
