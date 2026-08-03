# ---
# Header_Standard: "V1.4"
# Title: "Response Observation V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.ResponseObservationContractTests"
# FilePath: "tests/e3/test_response_observation_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The closed observation shape: unknown and missing fields, the exact schema version, the
#   channel label held against the two text fields it describes, normalized call validation
#   delegated to the FC contract, and a neutral view that drops the reasoning text.
# Version: "0.1.0"
# DocID: "e3-llmac-response-observation-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResponseObservationV1", "E3.LlmacContracts.FcObservationV1"]
# DependsOn: ["pip:pytest"]
# ---

"""The channel check is the one that earns its keep: `carried_by` is derivable from content
and reasoning, so a record carrying a label that disagrees with its own text is a producer
defect and must not reach an evaluator that trusts the label. Everything else is closure --
an unknown field is never ignored, and a call is validated by the contract that owns calls.
"""

import pathlib

import pytest

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro

TASK = "L1_CHANNEL_SEPARATION"

MODULE_PATH = pathlib.Path(ro.__file__)


BUILD_ARGS = (
    "task_kind",
    "content",
    "reasoning",
    "finish_reason",
    "tool_calls",
    "pseudo_call_in_content",
)


def record(**overrides):
    """Built through the contract's own helper so the channel label stays derived.

    Anything that is not a `build` argument -- `carried_by`, the schema field, an unknown
    key -- is applied raw afterwards, which is how a contradicting record is constructed.
    """
    fields = {"task_kind": TASK, "content": "42", "finish_reason": "stop"}
    fields.update({name: overrides.pop(name) for name in BUILD_ARGS if name in overrides})
    block = ro.build(**fields)
    block.update(overrides)
    return block


def broken(**overrides):
    """A valid record with fields forced in raw, past `build`'s own shaping.

    `build` would coerce or choke on the values a type refusal has to reach, so a
    producer that writes the field directly is what the validator must be tested against.
    """
    block = ro.build(task_kind=TASK, content="42", finish_reason="stop")
    block.update(overrides)
    return block


class TestTheShapeIsClosed:
    def test_a_built_record_validates(self):
        assert ro.validate(record()) == record()

    def test_the_declared_field_set_is_what_build_produces(self):
        assert sorted(record()) == sorted(ro.OBSERVATION_FIELDS)

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(ro.ResponseObservationError, match="unknown field"):
            ro.validate(record(latency_s=0.4))

    @pytest.mark.parametrize("name", ro.OBSERVATION_FIELDS)
    def test_a_missing_field_is_refused(self, name):
        block = record()
        block.pop(name)
        with pytest.raises(ro.ResponseObservationError, match="missing required field"):
            ro.validate(block)

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(ro.ResponseObservationError, match="must be a mapping"):
            ro.validate(["not", "a", "record"])


class TestTheSchemaVersionIsExact:
    def test_the_declared_version_is_one(self):
        assert ro.SCHEMA_V1 == 1
        assert record()[ro.SCHEMA_FIELD] == ro.SCHEMA_V1

    @pytest.mark.parametrize("bad", [2, 0, "1", 1.0, True, None])
    def test_any_other_version_is_refused(self, bad):
        with pytest.raises(ro.ResponseObservationError, match=ro.SCHEMA_FIELD):
            ro.validate(record(**{ro.SCHEMA_FIELD: bad}))


class TestTheChannelLabelMustMatchTheText:
    """A label is only evidence if it cannot disagree with what it labels."""

    @pytest.mark.parametrize(
        "content,reasoning,expected",
        [
            ("42", "", fc.CARRIED_BY_CONTENT),
            ("", "thinking", fc.CARRIED_BY_REASONING),
            ("42", "thinking", fc.CARRIED_BY_BOTH),
            ("", "", fc.CARRIED_BY_NEITHER),
            ("   ", "  ", fc.CARRIED_BY_NEITHER),
        ],
    )
    def test_the_channel_is_derived_from_the_two_texts(self, content, reasoning, expected):
        assert ro.channel_of(content, reasoning) == expected

    @pytest.mark.parametrize(
        "content,reasoning,claimed",
        [
            ("42", "", fc.CARRIED_BY_BOTH),
            ("42", "", fc.CARRIED_BY_NEITHER),
            ("", "thinking", fc.CARRIED_BY_CONTENT),
            ("42", "thinking", fc.CARRIED_BY_CONTENT),
            ("", "", fc.CARRIED_BY_CONTENT),
        ],
    )
    def test_a_contradicting_label_is_refused(self, content, reasoning, claimed):
        block = record(content=content, reasoning=reasoning, carried_by=claimed)
        with pytest.raises(ro.ResponseObservationError, match="contradicts its own channel"):
            ro.validate(block)

    def test_a_label_outside_the_vocabulary_is_refused(self):
        with pytest.raises(ro.ResponseObservationError, match="carried_by must be one of"):
            ro.validate(record(carried_by="tool"))

    def test_the_vocabulary_is_the_fc_contract_s_own(self):
        assert ro.CARRIED_BY_VALUES is fc.CARRIED_BY_VALUES

    def test_the_content_bearing_pair_is_the_answered_content_channels(self):
        assert ro.CONTENT_BEARING == (fc.CARRIED_BY_CONTENT, fc.CARRIED_BY_BOTH)

    def test_build_always_produces_a_consistent_label(self):
        for content, reasoning in (("42", ""), ("", "t"), ("42", "t"), ("", "")):
            block = ro.build(
                task_kind=TASK, content=content, reasoning=reasoning, finish_reason="stop"
            )
            assert ro.validate(block) == block


class TestTheFieldTypes:
    @pytest.mark.parametrize("bad", ["", "   ", 42, None])
    def test_a_blank_or_non_string_task_kind_is_refused(self, bad):
        with pytest.raises(ro.ResponseObservationError, match="task_kind"):
            ro.validate(broken(task_kind=bad))

    @pytest.mark.parametrize("name", ["content", "reasoning"])
    def test_a_non_string_text_field_is_refused(self, name):
        with pytest.raises(ro.ResponseObservationError, match=name):
            ro.validate(broken(**{name: 42}))

    def test_an_empty_content_is_admissible(self):
        """Saying nothing is an observation, not a malformed record."""
        block = ro.build(task_kind=TASK, content="", finish_reason="stop")
        assert ro.validate(block)["carried_by"] == fc.CARRIED_BY_NEITHER

    @pytest.mark.parametrize("bad", ["", "  ", None, 7])
    def test_a_blank_or_non_string_finish_reason_is_refused(self, bad):
        with pytest.raises(ro.ResponseObservationError, match="finish_reason"):
            ro.validate(broken(finish_reason=bad))

    @pytest.mark.parametrize("bad", [1, 0, "true", None])
    def test_a_non_bool_pseudo_call_flag_is_refused(self, bad):
        with pytest.raises(ro.ResponseObservationError, match="pseudo_call_in_content"):
            ro.validate(broken(pseudo_call_in_content=bad))

    def test_the_pseudo_call_flag_is_carried_not_recomputed(self):
        """The producer detects; this contract records. It owns no call-shape pattern."""
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "tool_call" in source  # the field exists
        assert "re.compile" not in source
        assert "import re" not in source


class TestToolCallsGoThroughTheContractThatOwnsThem:
    def test_a_non_list_is_refused(self):
        with pytest.raises(ro.ResponseObservationError, match="tool_calls must be a list"):
            ro.validate(broken(tool_calls={"name": "get_weather"}))

    def test_a_normalized_call_is_accepted(self):
        block = record(tool_calls=[fc.tool_call("get_weather", {"city": "Berlin"})])
        assert ro.validate(block)["tool_calls"][0]["name"] == "get_weather"

    def test_a_malformed_call_is_refused_by_the_fc_validator(self):
        block = record(tool_calls=[{"name": "get_weather"}])
        with pytest.raises(fc.FcObservationError, match="missing required field"):
            ro.validate(block)

    def test_a_status_contradicting_its_name_is_refused(self):
        broken = fc.tool_call("get_weather", call_status=fc.CALL_NAME_MISSING)
        with pytest.raises(fc.FcObservationError, match="contradicts name"):
            ro.validate(record(tool_calls=[broken]))

    def test_the_module_declares_no_call_vocabulary_of_its_own(self):
        for name in ("CALL_STATUSES", "CALL_VALID", "TOOL_CALL_FIELDS", "normalize_tool_calls"):
            assert not hasattr(ro, name), name


class TestTheNeutralView:
    def test_the_view_carries_what_an_evaluator_needs(self):
        view = ro.observe(record(reasoning="thinking"))
        assert sorted(view) == sorted(
            [
                "task_kind",
                "schema_version",
                "content",
                "reasoning_present",
                "carried_by",
                "finish_reason",
                "tool_calls",
                "tool_calls_present",
                "tool_calls_count",
                "pseudo_call_in_content",
            ]
        )

    def test_the_reasoning_text_does_not_survive(self):
        view = ro.observe(record(reasoning="the model's private chain of thought"))
        assert "reasoning" not in view
        assert view["reasoning_present"] is True
        assert "chain of thought" not in " ".join(str(v) for v in view.values())

    def test_reasoning_presence_ignores_whitespace(self):
        assert ro.observe(record(reasoning="   "))["reasoning_present"] is False

    def test_the_call_counters_are_derived_not_trusted(self):
        view = ro.observe(record(tool_calls=[fc.tool_call("get_weather", {"city": "Berlin"})]))
        assert view["tool_calls_present"] is True
        assert view["tool_calls_count"] == 1

    def test_an_empty_call_list_reads_as_no_call(self):
        view = ro.observe(record())
        assert view["tool_calls_present"] is False
        assert view["tool_calls_count"] == 0

    def test_the_view_is_a_copy_not_a_window(self):
        block = record(tool_calls=[fc.tool_call("get_weather", {"city": "Berlin"})])
        view = ro.observe(block)
        view["tool_calls"][0]["name"] = "mutated"
        assert block["tool_calls"][0]["name"] == "get_weather"

    def test_the_view_refuses_what_validate_refuses(self):
        with pytest.raises(ro.ResponseObservationError):
            ro.observe(record(latency_s=0.4))


class TestTheContractIsRuntimeNeutral:
    @pytest.mark.parametrize(
        "token", ["vllm", "sglang", "trtllm", "ollama", "openai", "http", "endpoint", "127.0.0.1"]
    )
    def test_no_runtime_or_transport_token_appears(self, token):
        assert token not in MODULE_PATH.read_text(encoding="utf-8").casefold()

    def test_the_module_reaches_no_run_machinery(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for module in ("driver", "client", "evidence", "ledger", "manifest", "validity"):
            assert f"llmac.{module}" not in source, module

    def test_the_only_llmac_import_is_the_fc_contract(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        imports = [line for line in source.splitlines() if "Gepetto.E3.llmac" in line]
        assert imports == ["from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc"]
