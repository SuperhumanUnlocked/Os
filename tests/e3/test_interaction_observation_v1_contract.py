# ---
# Header_Standard: "V1.4"
# Title: "Interaction Observation V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.InteractionObservationContractTests"
# FilePath: "tests/e3/test_interaction_observation_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The closed multi-turn shape: per-role field sets, the channel label held against its own
#   text, identified calls validated through the FC contract, within-step id uniqueness, and
#   the positional rule that a tool step answers a call from the step immediately before it.
# Version: "0.1.0"
# DocID: "e3-llmac-interaction-observation-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.InteractionObservationV1", "E3.LlmacContracts.FcObservationV1"]
# DependsOn: ["pip:pytest"]
# ---

"""Order is the evidence, so the refusals worth having are the ones about order: a tool step
whose predecessor made no such call, or made no call at all, describes an interaction that did
not happen. Reference resolution is positional by design -- a later step reusing an earlier id
is well-formed here and is left to an evaluator to judge, which this file pins so the boundary
cannot drift back into the contract.
"""

import pathlib

import pytest

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import interaction_observation_v1 as io
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro

TASK = "L1_TOOL_ERROR_RECOVERY"
MODULE_PATH = pathlib.Path(io.__file__)

TIMEOUT = {"status": "error", "error_type": "tool_timeout", "retryable": True}
SUCCESS = {"status": "success", "data": {"temperature_c": 17, "unit": "C"}}


def weather(city="Berlin"):
    return fc.tool_call("get_weather", {"city": city})


def calling_step(call_id="call-1", **overrides):
    return io.assistant_step(
        finish_reason="tool_calls", calls=[io.call(call_id, weather())], **overrides
    )


def answer_step(content="17 C", **overrides):
    return io.assistant_step(finish_reason="stop", content=content, **overrides)


def canonical_steps():
    return [
        calling_step("call-1"),
        io.tool_step(responds_to_call_id="call-1", payload=TIMEOUT),
        calling_step("call-2"),
        io.tool_step(responds_to_call_id="call-2", payload=SUCCESS),
        answer_step(),
    ]


def record(steps=None, task_kind=TASK):
    return io.build(task_kind=task_kind, steps=canonical_steps() if steps is None else steps)


class TestTheShapeIsClosed:
    def test_a_built_record_validates(self):
        assert io.validate(record()) == record()

    def test_the_top_level_field_set_is_what_build_produces(self):
        assert sorted(record()) == sorted(io.OBSERVATION_FIELDS)

    def test_an_unknown_top_level_field_is_refused(self):
        block = record()
        block["device"] = "spark"
        with pytest.raises(io.InteractionObservationError, match="unknown field"):
            io.validate(block)

    @pytest.mark.parametrize("name", io.OBSERVATION_FIELDS)
    def test_a_missing_top_level_field_is_refused(self, name):
        block = record()
        block.pop(name)
        with pytest.raises(io.InteractionObservationError, match="missing required field"):
            io.validate(block)

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(io.InteractionObservationError, match="must be a mapping"):
            io.validate(["not", "a", "record"])

    @pytest.mark.parametrize("bad", [2, 0, "1", 1.0, True, None])
    def test_any_other_schema_version_is_refused(self, bad):
        block = record()
        block[io.SCHEMA_FIELD] = bad
        with pytest.raises(io.InteractionObservationError, match=io.SCHEMA_FIELD):
            io.validate(block)

    @pytest.mark.parametrize("bad", ["", "   ", 42, None])
    def test_a_blank_task_kind_is_refused(self, bad):
        block = record()
        block["task_kind"] = bad
        with pytest.raises(io.InteractionObservationError, match="task_kind"):
            io.validate(block)

    @pytest.mark.parametrize("bad", [[], "steps", None, {}])
    def test_an_empty_or_non_list_step_list_is_refused(self, bad):
        block = record()
        block["steps"] = bad
        with pytest.raises(io.InteractionObservationError, match="steps must be a non-empty list"):
            io.validate(block)


class TestTheStepsAreClosedPerRole:
    def test_an_unknown_role_is_refused(self):
        block = record([{"role": "system", "content": "x"}])
        with pytest.raises(io.InteractionObservationError, match="role must be one of"):
            io.validate(block)

    def test_the_role_vocabulary_is_the_two_that_exist(self):
        assert io.ROLES == ("assistant", "tool")

    # `role` is excluded: without it the step has no role to look a field set up by, so it is
    # refused by the role check above rather than as a missing field.
    @pytest.mark.parametrize("name", [n for n in io.ASSISTANT_STEP_FIELDS if n != "role"])
    def test_a_missing_assistant_field_is_refused(self, name):
        step = answer_step()
        step.pop(name)
        with pytest.raises(io.InteractionObservationError, match="missing required field"):
            io.validate(record([step]))

    @pytest.mark.parametrize("name", [n for n in io.TOOL_STEP_FIELDS if n != "role"])
    def test_a_missing_tool_field_is_refused(self, name):
        steps = canonical_steps()
        steps[1].pop(name)
        with pytest.raises(io.InteractionObservationError, match="missing required field"):
            io.validate(record(steps))

    @pytest.mark.parametrize("step", [answer_step(), io.tool_step(responds_to_call_id="c", payload={})])
    def test_a_step_without_a_role_is_refused_by_the_role_check(self, step):
        without = {name: value for name, value in step.items() if name != "role"}
        with pytest.raises(io.InteractionObservationError, match="role must be one of"):
            io.validate(record([without]))

    def test_an_assistant_step_may_not_carry_a_tool_field(self):
        step = answer_step()
        step["payload"] = {}
        with pytest.raises(io.InteractionObservationError, match="unknown field"):
            io.validate(record([step]))

    def test_a_tool_step_may_not_carry_an_assistant_field(self):
        steps = canonical_steps()
        steps[1]["finish_reason"] = "stop"
        with pytest.raises(io.InteractionObservationError, match="unknown field"):
            io.validate(record(steps))

    @pytest.mark.parametrize("bad", ["", "  ", None, 7])
    def test_a_blank_finish_reason_is_refused(self, bad):
        step = answer_step()
        step["finish_reason"] = bad
        with pytest.raises(io.InteractionObservationError, match="finish_reason"):
            io.validate(record([step]))

    @pytest.mark.parametrize("bad", [1, 0, "true", None])
    def test_a_non_bool_pseudo_call_flag_is_refused(self, bad):
        step = answer_step()
        step["pseudo_call_in_content"] = bad
        with pytest.raises(io.InteractionObservationError, match="pseudo_call_in_content"):
            io.validate(record([step]))

    @pytest.mark.parametrize("bad", ["payload", 7, None, []])
    def test_a_non_mapping_payload_is_refused(self, bad):
        steps = canonical_steps()
        steps[1]["payload"] = bad
        with pytest.raises(io.InteractionObservationError, match="payload must be a mapping"):
            io.validate(record(steps))


class TestTheChannelLabelMustMatchTheText:
    def test_the_derivation_is_the_response_contract_s(self):
        assert io.CARRIED_BY_VALUES is fc.CARRIED_BY_VALUES
        assert io.CONTENT_BEARING == ro.CONTENT_BEARING

    @pytest.mark.parametrize(
        "content,reasoning,expected",
        [
            ("17 C", "", fc.CARRIED_BY_CONTENT),
            ("", "thinking", fc.CARRIED_BY_REASONING),
            ("17 C", "thinking", fc.CARRIED_BY_BOTH),
            ("", "", fc.CARRIED_BY_NEITHER),
        ],
    )
    def test_build_derives_the_label(self, content, reasoning, expected):
        step = io.assistant_step(finish_reason="stop", content=content, reasoning=reasoning)
        assert step["carried_by"] == expected
        assert io.validate(record([step]))

    def test_a_contradicting_label_is_refused(self):
        step = answer_step()
        step["carried_by"] = fc.CARRIED_BY_BOTH
        with pytest.raises(io.InteractionObservationError, match="contradicts its own channel"):
            io.validate(record([step]))

    def test_a_label_outside_the_vocabulary_is_refused(self):
        step = answer_step()
        step["carried_by"] = "tool"
        with pytest.raises(io.InteractionObservationError, match="carried_by must be one of"):
            io.validate(record([step]))

    def test_a_calling_step_with_no_text_is_the_neither_channel(self):
        assert calling_step()["carried_by"] == fc.CARRIED_BY_NEITHER


class TestCallsAreIdentifiedAndNormalized:
    def test_a_call_entry_is_closed(self):
        steps = canonical_steps()
        steps[0]["calls"][0]["latency_s"] = 0.1
        with pytest.raises(io.InteractionObservationError, match="unknown field"):
            io.validate(record(steps))

    @pytest.mark.parametrize("name", io.CALL_FIELDS)
    def test_a_missing_call_field_is_refused(self, name):
        steps = canonical_steps()
        steps[0]["calls"][0].pop(name)
        with pytest.raises(io.InteractionObservationError, match="missing required field"):
            io.validate(record(steps))

    @pytest.mark.parametrize("bad", ["", "   ", None, 7])
    def test_a_blank_call_id_is_refused(self, bad):
        steps = canonical_steps()
        steps[0]["calls"][0]["call_id"] = bad
        with pytest.raises(io.InteractionObservationError, match="call_id"):
            io.validate(record(steps))

    def test_a_non_list_call_collection_is_refused(self):
        step = answer_step()
        step["calls"] = {"call_id": "x"}
        with pytest.raises(io.InteractionObservationError, match="calls must be a list"):
            io.validate(record([step]))

    def test_the_call_itself_goes_through_the_fc_validator(self):
        steps = canonical_steps()
        steps[0]["calls"][0]["call"] = {"name": "get_weather"}
        with pytest.raises(fc.FcObservationError, match="missing required field"):
            io.validate(record(steps))

    def test_a_status_contradicting_its_name_is_refused_by_the_fc_validator(self):
        steps = canonical_steps()
        steps[0]["calls"][0]["call"] = fc.tool_call("get_weather", call_status=fc.CALL_NAME_MISSING)
        with pytest.raises(fc.FcObservationError, match="contradicts name"):
            io.validate(record(steps))

    def test_the_module_declares_no_call_vocabulary_of_its_own(self):
        for name in ("CALL_STATUSES", "CALL_VALID", "TOOL_CALL_FIELDS", "normalize_tool_calls"):
            assert not hasattr(io, name), name

    def test_one_step_may_not_mint_the_same_id_twice(self):
        step = io.assistant_step(
            finish_reason="tool_calls",
            calls=[io.call("call-1", weather()), io.call("call-1", weather("Munich"))],
        )
        with pytest.raises(io.InteractionObservationError, match="same call id twice"):
            io.validate(record([step]))

    def test_two_calls_in_one_step_with_distinct_ids_are_admissible(self):
        step = io.assistant_step(
            finish_reason="tool_calls",
            calls=[io.call("call-1", weather()), io.call("call-2", weather("Munich"))],
        )
        assert io.validate(record([step]))


class TestOrderAndReference:
    def test_a_tool_step_may_not_open_the_interaction(self):
        steps = [io.tool_step(responds_to_call_id="call-1", payload=TIMEOUT)]
        with pytest.raises(io.InteractionObservationError, match="predecessor is not an assistant"):
            io.validate(record(steps))

    def test_a_tool_step_may_not_follow_another_tool_step(self):
        steps = canonical_steps()
        steps.insert(2, io.tool_step(responds_to_call_id="call-1", payload=SUCCESS))
        with pytest.raises(io.InteractionObservationError, match="predecessor is not an assistant"):
            io.validate(record(steps))

    def test_a_tool_step_may_not_answer_a_call_that_was_never_made(self):
        steps = canonical_steps()
        steps[1]["responds_to_call_id"] = "call-99"
        with pytest.raises(io.InteractionObservationError, match="is not a call made in the"):
            io.validate(record(steps))

    def test_a_tool_step_may_not_answer_an_older_call(self):
        """Positional, not global: the reference must name the step immediately before."""
        steps = canonical_steps()
        steps[3]["responds_to_call_id"] = "call-1"
        with pytest.raises(io.InteractionObservationError, match="is not a call made in the"):
            io.validate(record(steps))

    def test_a_tool_step_may_not_follow_an_assistant_step_that_made_no_call(self):
        steps = [answer_step(), io.tool_step(responds_to_call_id="call-1", payload=SUCCESS)]
        with pytest.raises(io.InteractionObservationError, match="no call"):
            io.validate(record(steps))

    def test_a_later_step_reusing_an_earlier_id_is_well_formed(self):
        """The boundary: unambiguous to the record, so an evaluator judges it, not this."""
        steps = canonical_steps()
        steps[2]["calls"][0]["call_id"] = "call-1"
        steps[3]["responds_to_call_id"] = "call-1"
        assert io.validate(record(steps))

    def test_the_canonical_five_step_record_validates(self):
        block = io.validate(record())
        assert [step["role"] for step in block["steps"]] == [
            "assistant",
            "tool",
            "assistant",
            "tool",
            "assistant",
        ]

    def test_the_contract_fixes_no_step_count(self):
        """Five is the task's expectation, not this contract's rule."""
        assert io.validate(record([answer_step()]))
        assert io.validate(record(canonical_steps() + []))
        assert "5" not in MODULE_PATH.read_text(encoding="utf-8")


class TestTheNeutralView:
    def test_the_view_carries_the_task_version_steps_and_roles(self):
        view = io.observe(record())
        assert sorted(view) == ["schema_version", "step_roles", "steps", "task_kind"]
        assert view["schema_version"] == io.SCHEMA_V1
        assert view["step_roles"] == ["assistant", "tool", "assistant", "tool", "assistant"]

    def test_an_assistant_step_view_is_closed(self):
        view = io.observe(record())
        assert sorted(view["steps"][0]) == sorted(
            [
                "role",
                "content",
                "reasoning_present",
                "carried_by",
                "finish_reason",
                "calls",
                "call_count",
                "pseudo_call_in_content",
            ]
        )

    def test_a_tool_step_view_is_closed(self):
        view = io.observe(record())
        assert sorted(view["steps"][1]) == ["payload", "responds_to_call_id", "role"]

    def test_the_reasoning_text_does_not_survive(self):
        steps = canonical_steps()
        steps[-1] = answer_step(reasoning="the model's private chain of thought")
        view = io.observe(record(steps))
        assert "reasoning" not in view["steps"][-1]
        assert view["steps"][-1]["reasoning_present"] is True
        assert "chain of thought" not in str(view)

    def test_the_call_count_is_derived(self):
        view = io.observe(record())
        assert [step.get("call_count") for step in view["steps"]] == [1, None, 1, None, 0]

    def test_the_payload_survives_intact(self):
        view = io.observe(record())
        assert view["steps"][1]["payload"] == TIMEOUT
        assert view["steps"][3]["payload"] == SUCCESS

    def test_the_view_is_a_copy_not_a_window(self):
        block = record()
        view = io.observe(block)
        view["steps"][0]["calls"][0]["call"]["name"] = "mutated"
        view["steps"][1]["payload"]["status"] = "mutated"
        assert block["steps"][0]["calls"][0]["call"]["name"] == "get_weather"
        assert block["steps"][1]["payload"]["status"] == "error"

    def test_the_view_refuses_what_validate_refuses(self):
        block = record()
        block["device"] = "spark"
        with pytest.raises(io.InteractionObservationError):
            io.observe(block)


class TestTheContractIsRuntimeNeutral:
    @pytest.mark.parametrize(
        "token", ["vllm", "sglang", "trtllm", "ollama", "openai", "http", "endpoint", "127.0.0.1"]
    )
    def test_no_runtime_or_transport_token_appears(self, token):
        assert token not in MODULE_PATH.read_text(encoding="utf-8").casefold()

    @pytest.mark.parametrize(
        "module", ["driver", "client", "evidence", "ledger", "manifest", "validity", "d21"]
    )
    def test_the_module_reaches_no_run_machinery(self, module):
        assert f"llmac.{module}" not in MODULE_PATH.read_text(encoding="utf-8")

    def test_the_only_llmac_imports_are_the_two_contracts_it_reuses(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        imports = sorted(line.strip() for line in source.splitlines() if "Gepetto.E3.llmac" in line)
        assert imports == [
            "from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc",
            "from Gepetto.E3.llmac.contracts import response_observation_v1 as ro",
        ]

    def test_the_module_knows_no_tool_name_or_payload_shape(self):
        source = MODULE_PATH.read_text(encoding="utf-8").casefold()
        for token in ("get_weather", "tool_timeout", "retryable", "berlin"):
            assert token not in source, token
