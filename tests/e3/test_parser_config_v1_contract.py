# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Parser Configuration v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ParserConfigV1Tests"
# FilePath: "tests/e3/test_parser_config_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the two parser axes: the exhaustive mode/field table, independent
#   reasoning and tool plugins, automatic tool choice on the tool axis alone, and the
#   refusal of the retired singular parser field.
# Version: "0.1.0"
# DocID: "fb916958e0b4632a39974e16d7353b2d57ea01e7f90b32fe17283ad318cd3da4"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ParserConfigV1", "E3.LlmacContracts.ProfileV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import itertools

import pytest

from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts.parser_config_v1 import ParserConfigError

from .profile_v1_test_support import NEMOTRON_PLUGIN, parser_axis, parser_config

PARSER_ID = "super_v3"

# Every (mode, parser_id present, plugin ref present) combination, and whether it is the
# one honest shape for that mode. Exhaustive by construction, not by hand-picked cases.
MODE_TABLE = [
    (mode, has_id, has_ref, (mode, has_id, has_ref) in {
        (pc.MODE_DISABLED, False, False),
        (pc.MODE_BUILTIN, True, False),
        (pc.MODE_PLUGIN, True, True),
    })
    for mode, has_id, has_ref in itertools.product(pc.PARSER_MODES, (False, True), (False, True))
]


def axis_for(axis, mode, has_id, has_ref, tool_choice=pc.TOOL_CHOICE_DISABLED):
    return parser_axis(
        mode,
        parser_id=PARSER_ID if has_id else None,
        plugin_artifact_ref=NEMOTRON_PLUGIN if has_ref else None,
        tool_choice=tool_choice if axis == pc.TOOL_CALL_AXIS else None,
    )


class TestTheClosedVocabularies:
    def test_the_three_modes_are_closed(self):
        assert pc.PARSER_MODES == ("BUILTIN", "DISABLED", "PLUGIN")

    def test_the_two_tool_choices_are_closed(self):
        assert pc.AUTOMATIC_TOOL_CHOICES == ("DISABLED", "ENABLED")

    def test_the_two_axes_are_closed(self):
        assert pc.PARSER_AXES == ("reasoning_parser", "tool_call_parser")
        assert pc.PARSER_CONFIG_FIELDS == pc.PARSER_AXES


class TestTheModeFieldTable:
    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize("mode,has_id,has_ref,valid", MODE_TABLE)
    def test_every_mode_field_combination(self, axis, mode, has_id, has_ref, valid):
        block = axis_for(axis, mode, has_id, has_ref)
        if valid:
            assert pc.validate_parser_axis(block, axis) is block
        else:
            with pytest.raises(ParserConfigError):
                pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_a_builtin_parser_may_not_name_a_plugin_artifact(self, axis):
        block = axis_for(axis, pc.MODE_BUILTIN, True, True)
        with pytest.raises(ParserConfigError, match="ships inside the runtime image"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_a_plugin_parser_must_name_its_artifact(self, axis):
        block = axis_for(axis, pc.MODE_PLUGIN, True, False)
        with pytest.raises(ParserConfigError, match="plugin_artifact_ref must be a strict"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize("field", ["parser_id", "plugin_artifact_ref"])
    def test_a_disabled_axis_names_nothing(self, axis, field):
        block = axis_for(axis, pc.MODE_DISABLED, False, False)
        block[field] = PARSER_ID if field == "parser_id" else NEMOTRON_PLUGIN
        with pytest.raises(ParserConfigError, match="must be null when mode is DISABLED"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize("mode", ["builtin", "PLUGGED", "", None, True])
    def test_an_unknown_mode_is_refused(self, axis, mode):
        block = axis_for(axis, pc.MODE_BUILTIN, True, False)
        block["mode"] = mode
        with pytest.raises(ParserConfigError, match="mode must be one of"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize("value", ["two words", "--tool-call-parser", "", 7, True])
    def test_a_parser_id_must_be_a_strict_token(self, axis, value):
        block = axis_for(axis, pc.MODE_BUILTIN, True, False)
        block["parser_id"] = value
        with pytest.raises(ParserConfigError, match="parser_id must be a strict token"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize(
        "value", ["/app/parser.py --exec", "rm -rf /", "ref=value", "", 7, "a b"]
    )
    def test_a_plugin_artifact_ref_must_be_non_executable(self, axis, value):
        block = axis_for(axis, pc.MODE_PLUGIN, True, True)
        block["plugin_artifact_ref"] = value
        with pytest.raises(ParserConfigError, match="plugin_artifact_ref must be a strict"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize("name", pc.AXIS_FIELDS)
    def test_every_axis_field_is_required(self, axis, name):
        block = axis_for(axis, pc.MODE_BUILTIN, True, False)
        del block[name]
        with pytest.raises(ParserConfigError, match="missing required field"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_an_unknown_axis_field_is_refused(self, axis):
        block = axis_for(axis, pc.MODE_BUILTIN, True, False)
        block["chat_template"] = "/app/tool.jinja"
        with pytest.raises(ParserConfigError, match="has unknown field"):
            pc.validate_parser_axis(block, axis)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    @pytest.mark.parametrize("value", [["mode"], "BUILTIN", None, 7])
    def test_an_axis_must_be_a_mapping(self, axis, value):
        with pytest.raises(ParserConfigError, match="must be a mapping"):
            pc.validate_parser_axis(value, axis)

    def test_an_unknown_axis_name_is_refused(self):
        with pytest.raises(ParserConfigError, match="parser axis must be one of"):
            pc.validate_parser_axis(axis_for(pc.REASONING_AXIS, pc.MODE_DISABLED, False, False), "parser")


class TestAutomaticToolChoiceLivesOnTheToolAxisAlone:
    def test_the_tool_axis_carries_the_field(self):
        assert pc.TOOL_CHOICE_FIELD in pc.FIELDS_BY_AXIS[pc.TOOL_CALL_AXIS]

    def test_the_reasoning_axis_does_not(self):
        assert pc.TOOL_CHOICE_FIELD not in pc.FIELDS_BY_AXIS[pc.REASONING_AXIS]

    def test_the_reasoning_axis_refuses_a_tool_choice(self):
        block = parser_axis(pc.MODE_BUILTIN, parser_id=PARSER_ID, tool_choice=pc.TOOL_CHOICE_ENABLED)
        with pytest.raises(ParserConfigError, match=f"has unknown field\\(s\\): {pc.TOOL_CHOICE_FIELD}"):
            pc.validate_parser_axis(block, pc.REASONING_AXIS)

    def test_the_tool_axis_requires_an_explicit_tool_choice(self):
        block = parser_axis(pc.MODE_BUILTIN, parser_id=PARSER_ID)
        with pytest.raises(ParserConfigError, match=f"missing required field\\(s\\): {pc.TOOL_CHOICE_FIELD}"):
            pc.validate_parser_axis(block, pc.TOOL_CALL_AXIS)

    @pytest.mark.parametrize("choice", ["enabled", "AUTO", True, "", None])
    def test_an_unknown_tool_choice_is_refused(self, choice):
        # Set after building: the builder omits a None tool choice, and None is a case here.
        block = parser_axis(pc.MODE_BUILTIN, parser_id=PARSER_ID, tool_choice=pc.TOOL_CHOICE_DISABLED)
        block[pc.TOOL_CHOICE_FIELD] = choice
        with pytest.raises(ParserConfigError, match=f"{pc.TOOL_CHOICE_FIELD} must be one of"):
            pc.validate_parser_axis(block, pc.TOOL_CALL_AXIS)

    def test_automatic_choice_needs_a_tool_parser(self):
        block = parser_axis(pc.MODE_DISABLED, tool_choice=pc.TOOL_CHOICE_ENABLED)
        with pytest.raises(ParserConfigError, match="ENABLED requires a tool-call parser"):
            pc.validate_parser_axis(block, pc.TOOL_CALL_AXIS)

    def test_a_disabled_tool_axis_with_choice_disabled_is_coherent(self):
        block = parser_axis(pc.MODE_DISABLED, tool_choice=pc.TOOL_CHOICE_DISABLED)
        assert pc.validate_parser_axis(block, pc.TOOL_CALL_AXIS)

    @pytest.mark.parametrize("mode", [pc.MODE_BUILTIN, pc.MODE_PLUGIN])
    def test_a_tool_parser_may_run_without_automatic_choice(self, mode):
        ref = NEMOTRON_PLUGIN if mode == pc.MODE_PLUGIN else None
        block = parser_axis(
            mode, parser_id="qwen3_coder", plugin_artifact_ref=ref, tool_choice=pc.TOOL_CHOICE_DISABLED
        )
        assert pc.validate_parser_axis(block, pc.TOOL_CALL_AXIS)


class TestTheAxesAreIndependent:
    def test_a_reasoning_plugin_runs_beside_a_builtin_tool_parser(self):
        block = parser_config(
            reasoning=parser_axis(pc.MODE_PLUGIN, parser_id="super_v3", plugin_artifact_ref=NEMOTRON_PLUGIN),
            tool_call=parser_axis(
                pc.MODE_BUILTIN, parser_id="qwen3_coder", tool_choice=pc.TOOL_CHOICE_ENABLED
            ),
        )
        assert pc.validate_parser_config(block) is block

    def test_a_tool_plugin_runs_beside_a_disabled_reasoning_axis(self):
        block = parser_config(
            reasoning=parser_axis(),
            tool_call=parser_axis(
                pc.MODE_PLUGIN,
                parser_id="house_tools",
                plugin_artifact_ref="mount:house-tool-parser",
                tool_choice=pc.TOOL_CHOICE_ENABLED,
            ),
        )
        assert pc.validate_parser_config(block)

    def test_the_two_axes_may_carry_different_plugin_artifacts(self):
        block = parser_config(
            reasoning=parser_axis(pc.MODE_PLUGIN, parser_id="super_v3", plugin_artifact_ref=NEMOTRON_PLUGIN),
            tool_call=parser_axis(
                pc.MODE_PLUGIN,
                parser_id="house_tools",
                plugin_artifact_ref="mount:house-tool-parser",
                tool_choice=pc.TOOL_CHOICE_ENABLED,
            ),
        )
        assert pc.validate_parser_config(block)
        assert (
            block[pc.REASONING_AXIS]["plugin_artifact_ref"]
            != block[pc.TOOL_CALL_AXIS]["plugin_artifact_ref"]
        )

    def test_both_axes_disabled_is_the_text_only_shape(self):
        assert pc.validate_parser_config(parser_config())


class TestTheConfigEnvelope:
    def test_the_default_config_validates(self):
        block = parser_config()
        assert pc.validate_parser_config(block) is block

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_both_axes_are_required(self, axis):
        block = parser_config()
        del block[axis]
        with pytest.raises(ParserConfigError, match="missing required field"):
            pc.validate_parser_config(block)

    def test_an_unknown_axis_is_refused(self):
        block = parser_config()
        block["structured_output_parser"] = parser_axis()
        with pytest.raises(ParserConfigError, match="has unknown field"):
            pc.validate_parser_config(block)

    def test_the_retired_singular_field_is_refused_with_a_pointer(self):
        block = parser_config()
        block[pc.RETIRED_SINGULAR_FIELD] = "qwen3_coder"
        with pytest.raises(ParserConfigError, match="is retired and has no alias"):
            pc.validate_parser_config(block)

    def test_the_retirement_message_names_both_axes(self):
        for axis in pc.PARSER_AXES:
            assert axis in pc.RETIRED_MESSAGE

    @pytest.mark.parametrize("value", [["reasoning_parser"], "none", None, 7])
    def test_the_config_must_be_a_mapping(self, value):
        with pytest.raises(ParserConfigError, match="must be a mapping"):
            pc.validate_parser_config(value)

    def test_the_label_reaches_the_error(self):
        with pytest.raises(ParserConfigError, match="technical_config.parser_config.reasoning_parser"):
            pc.validate_parser_config(
                parser_config(reasoning=parser_axis("GUESS")), "technical_config.parser_config"
            )


class TestActiveParserId:
    def test_a_disabled_axis_requests_nothing(self):
        assert pc.active_parser_id(parser_axis()) is None

    @pytest.mark.parametrize("mode", [pc.MODE_BUILTIN, pc.MODE_PLUGIN])
    def test_an_active_axis_requests_its_parser_id(self, mode):
        ref = NEMOTRON_PLUGIN if mode == pc.MODE_PLUGIN else None
        assert pc.active_parser_id(parser_axis(mode, parser_id="super_v3", plugin_artifact_ref=ref)) == "super_v3"
