# ---
# Header_Standard: "V1.4"
# Title: "EC vLLM Strategy Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Tests.StrategyVllm"
# FilePath: "Gepetto/EC/launch/tests/test_strategy_vllm.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Flag convention, boolean forms, structured serialization, entrypoint grammar, bind origin, refusals, and the D-18 axis classification with its completeness test."
# DocID: "ec-launch-strategy-vllm-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.StrategyVllm", "Gepetto.EC.Launch.Plan"]
# DependsOn: ["pip:pytest"]
# ---

"""Every refusal here is a token that would otherwise have been dropped in silence, which is
the one failure mode a renderer must never have.
"""

import json

import pytest

from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch import strategy_vllm as sv
from Gepetto.EC.launch.strategy_vllm import StrategyError


def artifact(**overrides):
    fields = {"scheme": "hf", "model_ref": "nvidia/Model", "revision": "abc123"}
    fields.update(overrides)
    return pl.ArtifactIdentity(**fields)


def parameter(**overrides):
    fields = {
        "key": "vllm.gpu_memory_utilization",
        "value": 0.8,
        "surface": pl.SURFACE_ARGV,
        "value_shape": "FRACTION",
        "native_name": "gpu_memory_utilization",
    }
    fields.update(overrides)
    return pl.ParameterEntry(**fields)


def boolean(**overrides):
    fields = {
        "key": "vllm.trust_remote_code",
        "value": True,
        "surface": pl.SURFACE_ARGV,
        "value_shape": pl.SHAPE_BOOLEAN,
        "native_name": "trust_remote_code",
        "boolean_render": pl.BOOLEAN_OMIT_IF_FALSE,
    }
    fields.update(overrides)
    return pl.ParameterEntry(**fields)


def render_plan(**overrides):
    fields = {
        "runtime_family": "vllm",
        "launch_mode": "served",
        "artifact": artifact(),
        "bind_host": "0.0.0.0",
        "bind_port": 8001,
    }
    fields.update(overrides)
    return sv.render(pl.RenderPlan(**fields))


def argv(**overrides):
    return list(render_plan(**overrides)["argv"])


class TestTheEntrypointGrammar:
    def test_the_entrypoint_is_vllm_serve_model(self):
        rendered = render_plan()
        assert rendered["argv"][:3] == ("vllm", "serve", "nvidia/Model")
        assert rendered["entrypoint_len"] == 3

    def test_the_revision_follows_the_model(self):
        assert argv()[3:5] == ["--revision", "abc123"]

    @pytest.mark.parametrize("mode", sv.LAUNCH_MODES)
    def test_every_known_launch_mode_renders(self, mode):
        assert render_plan(launch_mode=mode)["argv"]

    def test_auto_deploy_is_refused_by_name(self):
        with pytest.raises(StrategyError, match=sv.LAUNCH_MODE_AUTO_DEPLOY):
            render_plan(launch_mode=sv.LAUNCH_MODE_AUTO_DEPLOY)

    @pytest.mark.parametrize("mode", ["batch", "offline", "SERVED"])
    def test_an_unknown_launch_mode_is_refused(self, mode):
        with pytest.raises(StrategyError, match="launch_mode must be one of"):
            render_plan(launch_mode=mode)

    @pytest.mark.parametrize("scheme", ["local", "registry", "s3"])
    def test_a_non_hf_scheme_is_refused(self, scheme):
        with pytest.raises(StrategyError, match="is not renderable"):
            render_plan(artifact=artifact(scheme=scheme))

    def test_another_family_is_refused(self):
        with pytest.raises(StrategyError, match="renders vllm only"):
            render_plan(runtime_family="trtllm")


class TestTheBindOriginIsTheOnlySourceOfHostAndPort:
    def test_host_and_port_come_from_the_bind_fields(self):
        rendered = argv(bind_host="127.0.0.1", bind_port=9001)
        assert rendered[rendered.index("--host") + 1] == "127.0.0.1"
        assert rendered[rendered.index("--port") + 1] == "9001"

    def test_the_readiness_endpoint_never_reaches_the_command(self):
        readiness = pl.ReadinessTarget(endpoint="http://192.168.50.151:8000/v1", path="/health")
        rendered = render_plan(readiness=readiness, bind_host="0.0.0.0", bind_port=8001)
        joined = " ".join(rendered["argv"]) + " " + " ".join(rendered["environment"].values())
        assert "192.168.50.151" not in joined
        assert "8000" not in joined
        assert "/health" not in joined

    def test_the_served_model_name_is_rendered_when_stated(self):
        rendered = argv(served_model_name="gate-model-0123456789ab")
        assert rendered[rendered.index(sv.SERVED_NAME_FLAG) + 1] == "gate-model-0123456789ab"

    def test_an_absent_served_model_name_renders_nothing(self):
        assert sv.SERVED_NAME_FLAG not in argv()


class TestTheFlagConvention:
    def test_underscores_become_dashes(self):
        assert "--gpu-memory-utilization" in argv(parameters=(parameter(),))

    def test_an_override_wins_verbatim(self):
        entry = parameter(flag_token_override="--free_gpu_memory_fraction")
        assert "--free_gpu_memory_fraction" in argv(parameters=(entry,))
        assert "--gpu-memory-utilization" not in argv(parameters=(entry,))

    def test_the_value_follows_its_flag(self):
        rendered = argv(parameters=(parameter(),))
        assert rendered[rendered.index("--gpu-memory-utilization") + 1] == "0.8"

    def test_parameters_render_in_key_order(self):
        entries = (
            parameter(key="vllm.max_num_seqs", value=1, value_shape="POSITIVE_INT", native_name="max_num_seqs"),
            parameter(),
        )
        rendered = argv(parameters=entries)
        assert rendered.index("--gpu-memory-utilization") < rendered.index("--max-num-seqs")

    def test_a_parameter_of_another_family_is_refused_not_dropped(self):
        entry = parameter(key="trtllm.max_seq_len", value=8192, value_shape="POSITIVE_INT", native_name="max_seq_len")
        with pytest.raises(StrategyError, match="belongs to another runtime family"):
            argv(parameters=(entry,))

    def test_a_value_shape_it_cannot_render_is_refused(self):
        entry = parameter(value=["a", "b"], value_shape="IDENTIFIER_SET", native_name="quantization", key="vllm.quantization")
        with pytest.raises(StrategyError, match="cannot render"):
            argv(parameters=(entry,))


class TestBooleanForms:
    def test_omit_if_false_emits_a_bare_flag_when_true(self):
        assert argv(parameters=(boolean(value=True),)).count("--trust-remote-code") == 1

    def test_omit_if_false_emits_nothing_when_false(self):
        assert "--trust-remote-code" not in argv(parameters=(boolean(value=False),))

    def test_an_absent_parameter_renders_nothing_under_every_form(self):
        # Unset is the plan simply not carrying the entry; explicit false is the entry above.
        assert "--trust-remote-code" not in argv()

    def test_with_value_emits_the_flag_and_a_literal(self):
        entry = boolean(boolean_render=pl.BOOLEAN_WITH_VALUE, value=False)
        rendered = argv(parameters=(entry,))
        assert rendered[rendered.index("--trust-remote-code") + 1] == "false"

    def test_with_value_emits_true_when_true(self):
        entry = boolean(boolean_render=pl.BOOLEAN_WITH_VALUE, value=True)
        rendered = argv(parameters=(entry,))
        assert rendered[rendered.index("--trust-remote-code") + 1] == "true"

    def test_paired_flags_pick_the_positive_token(self):
        entry = boolean(
            boolean_render=pl.BOOLEAN_PAIRED_FLAGS, negative_flag_token="--no-trust-remote-code"
        )
        assert "--trust-remote-code" in argv(parameters=(entry,))

    def test_paired_flags_pick_the_negative_token(self):
        entry = boolean(
            value=False,
            boolean_render=pl.BOOLEAN_PAIRED_FLAGS,
            negative_flag_token="--no-trust-remote-code",
        )
        rendered = argv(parameters=(entry,))
        assert "--no-trust-remote-code" in rendered
        assert "--trust-remote-code" not in rendered

    def test_a_non_boolean_value_on_a_boolean_parameter_is_refused(self):
        entry = boolean(value="yes")
        with pytest.raises(StrategyError, match="carries 'yes'"):
            argv(parameters=(entry,))

    def test_an_undeclared_form_falls_back_to_omit_if_false(self):
        # The supplier resolves the default; a plan that states none still renders sanely.
        assert "--trust-remote-code" in argv(parameters=(boolean(boolean_render=None),))


class TestEnvironmentRendering:
    def test_a_literal_entry_is_carried_through(self):
        entries = (pl.EnvironmentEntry(name="HF_HUB_OFFLINE", value="1"),)
        assert render_plan(environment=entries)["environment"] == {"HF_HUB_OFFLINE": "1"}

    def test_a_boolean_parameter_becomes_one_or_zero(self):
        entry = pl.ParameterEntry(
            key="vllm.use_flashinfer_moe_fp4",
            value=False,
            surface=pl.SURFACE_ENVIRONMENT,
            value_shape=pl.SHAPE_BOOLEAN,
            environment_name="VLLM_USE_FLASHINFER_MOE_FP4",
        )
        assert render_plan(parameters=(entry,))["environment"] == {
            "VLLM_USE_FLASHINFER_MOE_FP4": sv.ENVIRONMENT_FALSE
        }

    def test_a_true_boolean_parameter_becomes_one(self):
        entry = pl.ParameterEntry(
            key="vllm.allow_long_max_model_len",
            value=True,
            surface=pl.SURFACE_ENVIRONMENT,
            value_shape=pl.SHAPE_BOOLEAN,
            environment_name="VLLM_ALLOW_LONG_MAX_MODEL_LEN",
        )
        assert render_plan(parameters=(entry,))["environment"] == {
            "VLLM_ALLOW_LONG_MAX_MODEL_LEN": sv.ENVIRONMENT_TRUE
        }

    def test_an_identifier_parameter_keeps_its_token(self):
        entry = pl.ParameterEntry(
            key="vllm.nvfp4_gemm_backend",
            value="marlin",
            surface=pl.SURFACE_ENVIRONMENT,
            value_shape="IDENTIFIER",
            environment_name="VLLM_NVFP4_GEMM_BACKEND",
        )
        assert render_plan(parameters=(entry,))["environment"]["VLLM_NVFP4_GEMM_BACKEND"] == "marlin"

    def test_the_environment_is_sorted(self):
        entries = (
            pl.EnvironmentEntry(name="HF_HUB_OFFLINE", value="1"),
            pl.EnvironmentEntry(name="HF_HOME", value="/mnt"),
        )
        assert list(render_plan(environment=entries)["environment"]) == ["HF_HOME", "HF_HUB_OFFLINE"]


class TestStructuredValues:
    def test_a_structured_argv_value_is_canonical_json(self):
        entry = parameter(
            key="vllm.speculative_config",
            value={"num_speculative_tokens": 3, "method": "mtp"},
            value_shape=pl.SHAPE_STRUCTURED,
            native_name="speculative_config",
        )
        rendered = argv(parameters=(entry,))
        assert rendered[rendered.index("--speculative-config") + 1] == (
            '{"method":"mtp","num_speculative_tokens":3}'
        )

    def test_the_serialization_is_sorted_and_tight(self):
        value = {"b": 1, "a": [2, {"d": 4, "c": 3}]}
        assert sv.canonical_structured(value) == json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )

    def test_a_non_serializable_structure_is_refused(self):
        with pytest.raises(StrategyError, match="not canonically serializable"):
            sv.canonical_structured({"a": {1, 2}})

    def test_a_non_finite_number_is_refused(self):
        with pytest.raises(StrategyError, match="not canonically serializable"):
            sv.canonical_structured({"a": float("inf")})


class TestFirstClassFields:
    def test_the_context_cap_renders_its_flag(self):
        entries = (pl.FirstClassEntry(role="context_cap", value=32768, native_name="max_model_len"),)
        rendered = argv(first_class=entries)
        assert rendered[rendered.index("--max-model-len") + 1] == "32768"

    def test_a_model_default_cap_renders_nothing(self):
        entries = (pl.FirstClassEntry(role="context_cap", value=sv.CONTEXT_CAP_MODEL_DEFAULT),)
        assert "--max-model-len" not in argv(first_class=entries)

    def test_the_execution_mode_is_silent_because_serve_already_states_it(self):
        entries = (pl.FirstClassEntry(role="execution_mode", value="served"),)
        assert argv(first_class=entries) == argv()

    @pytest.mark.parametrize(
        "role,token",
        [
            ("tensor_parallel_size", "--tensor-parallel-size"),
            ("pipeline_parallel_size", "--pipeline-parallel-size"),
            ("data_parallel_size", "--data-parallel-size"),
            ("backend", "--moe-backend"),
        ],
    )
    def test_a_strategy_owned_role_renders_its_token(self, role, token):
        entries = (pl.FirstClassEntry(role=role, value=1 if "size" in role else "marlin"),)
        assert token in argv(first_class=entries)

    def test_an_unknown_role_is_refused_not_dropped(self):
        entries = (pl.FirstClassEntry(role="swap_space", value=4),)
        with pytest.raises(StrategyError, match="refused rather than dropped"):
            argv(first_class=entries)

    def test_a_supplier_named_flag_is_used_when_the_table_has_none(self):
        entries = (pl.FirstClassEntry(role="swap_space", value=4, native_name="swap_space"),)
        assert "--swap-space" in argv(first_class=entries)


class TestParserAxes:
    def test_a_builtin_tool_parser_renders_its_flag(self):
        axes = (pl.ParserAxis(axis="tool_call_parser", mode=pl.MODE_BUILTIN, parser_id="hermes"),)
        rendered = argv(parser_axes=axes)
        assert rendered[rendered.index("--tool-call-parser") + 1] == "hermes"

    def test_automatic_tool_choice_adds_its_flag(self):
        axes = (
            pl.ParserAxis(
                axis="tool_call_parser",
                mode=pl.MODE_BUILTIN,
                parser_id="hermes",
                automatic_tool_choice=pl.TOOL_CHOICE_ENABLED,
            ),
        )
        assert sv.AUTOMATIC_TOOL_CHOICE_FLAG in argv(parser_axes=axes)

    def test_a_disabled_axis_renders_nothing(self):
        axes = (pl.ParserAxis(axis="tool_call_parser", mode=pl.MODE_DISABLED),)
        assert argv(parser_axes=axes) == argv()

    def test_a_plugin_axis_registers_before_it_selects(self):
        axes = (
            pl.ParserAxis(
                axis="reasoning_parser",
                mode=pl.MODE_PLUGIN,
                parser_id="super_v3",
                plugin_path="/app/super_v3_reasoning_parser.py",
            ),
        )
        rendered = argv(parser_axes=axes)
        assert rendered.index("--reasoning-parser-plugin") < rendered.index("--reasoning-parser")
        assert rendered[rendered.index("--reasoning-parser-plugin") + 1] == (
            "/app/super_v3_reasoning_parser.py"
        )

    def test_a_tool_plugin_has_no_registration_flag_and_is_refused(self):
        axes = (
            pl.ParserAxis(
                axis="tool_call_parser", mode=pl.MODE_PLUGIN, parser_id="x", plugin_path="/p.py"
            ),
        )
        with pytest.raises(StrategyError, match="no registration flag"):
            argv(parser_axes=axes)

    def test_an_unknown_axis_is_refused(self):
        axes = (pl.ParserAxis(axis="thinking_parser", mode=pl.MODE_BUILTIN, parser_id="x"),)
        with pytest.raises(StrategyError, match="refused rather than dropped"):
            argv(parser_axes=axes)

    def test_automatic_tool_choice_without_a_parser_is_refused(self):
        axes = (
            pl.ParserAxis(
                axis="tool_call_parser",
                mode=pl.MODE_DISABLED,
                automatic_tool_choice=pl.TOOL_CHOICE_ENABLED,
            ),
        )
        with pytest.raises(StrategyError, match="needs a parser"):
            argv(parser_axes=axes)


class TestTheAxisClassification:
    """D-18: every axis crossing the boundary classified exactly once."""

    def test_the_classes_are_closed(self):
        assert sv.AXIS_CLASSES == (
            "NOT_APPLICABLE",
            "PROVENANCE_ONLY",
            "READINESS_ONLY",
            "RENDERED",
        )

    def test_every_plan_axis_is_classified(self):
        assert set(sv.AXIS_CLASSIFICATION) == set(pl.PLAN_AXES)

    def test_no_axis_is_classified_twice(self):
        assert len(sv.AXIS_CLASSIFICATION) == len(set(sv.AXIS_CLASSIFICATION))

    def test_no_unknown_axis_is_classified(self):
        assert not set(sv.AXIS_CLASSIFICATION) - set(pl.PLAN_AXES)

    @pytest.mark.parametrize("axis", sorted(sv.AXIS_CLASSIFICATION))
    def test_every_classification_is_a_declared_class(self, axis):
        assert sv.AXIS_CLASSIFICATION[axis] in sv.AXIS_CLASSES

    def test_every_class_is_actually_used(self):
        assert set(sv.AXIS_CLASSIFICATION.values()) == set(sv.AXIS_CLASSES)

    def test_the_readiness_axis_is_the_only_readiness_one(self):
        readiness = [a for a, c in sv.AXIS_CLASSIFICATION.items() if c == sv.CLASS_READINESS_ONLY]
        assert readiness == ["readiness"]

    def test_the_secret_axis_is_carried_not_rendered(self):
        assert sv.AXIS_CLASSIFICATION["secret_bindings"] == sv.CLASS_PROVENANCE_ONLY

    def test_the_accessor_lists_every_axis(self):
        assert sv.classified_axes() == tuple(sorted(pl.PLAN_AXES))


class TestRenderingIsDeterministic:
    def test_the_same_plan_renders_identically(self):
        entries = (parameter(), boolean())
        assert argv(parameters=entries) == argv(parameters=entries)

    def test_secret_bindings_pass_through_untouched(self):
        bindings = (pl.SecretBinding(ref="secret:hf", destination="ENVIRONMENT", name="HF_TOKEN"),)
        rendered = render_plan(secret_bindings=bindings)
        assert rendered["secret_bindings"] == bindings
        assert "secret:hf" not in rendered["argv"]
        assert "secret:hf" not in rendered["environment"].values()

    def test_a_non_plan_is_refused(self):
        with pytest.raises(StrategyError, match="must be a RenderPlan"):
            sv.render({"runtime_family": "vllm"})
