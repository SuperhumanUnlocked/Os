# ---
# Header_Standard: "V1.4"
# Title: "EC RenderPlan Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Tests.PlanContract"
# FilePath: "Gepetto/EC/launch/tests/test_plan_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "RenderPlan as a public capability interface: required fields, optionality, refusal invariants and the organ-leak guard."
# DocID: "ec-launch-plan-contract-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.Plan"]
# DependsOn: ["pip:pytest"]
# ---

"""A change here must move every supplier and strategy test in the same commit; that is what
makes this an interface rather than one supplier's private shape.
"""

import dataclasses

import pytest

from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch.plan import PlanError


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


def render_plan(**overrides):
    fields = {
        "runtime_family": "vllm",
        "launch_mode": "served",
        "artifact": artifact(),
        "bind_host": "0.0.0.0",
        "bind_port": 8001,
    }
    fields.update(overrides)
    return pl.RenderPlan(**fields)


class TestTheRequiredSurface:
    def test_a_minimal_plan_builds(self):
        assert render_plan().bind_port == 8001

    @pytest.mark.parametrize(
        "field", ["runtime_family", "launch_mode", "artifact", "bind_host", "bind_port"]
    )
    def test_every_required_field_has_no_default(self, field):
        found = {f.name: f for f in dataclasses.fields(pl.RenderPlan)}[field]
        assert found.default is dataclasses.MISSING

    @pytest.mark.parametrize(
        "field",
        ["served_model_name", "parameters", "environment", "secret_bindings", "parser_axes",
         "first_class", "readiness"],
    )
    def test_every_optional_field_has_a_default(self, field):
        found = {f.name: f for f in dataclasses.fields(pl.RenderPlan)}[field]
        assert found.default is not dataclasses.MISSING

    def test_a_plan_is_immutable(self):
        with pytest.raises(Exception):
            render_plan().bind_port = 9000


class TestTheBindOriginIsRequiredHere:
    """D-16: absence is a supplier-side refusal, so a plan that got this far must carry one."""

    @pytest.mark.parametrize("host", ["", "  ", "0.0.0.0 ", "a host", "http://x", None, 7])
    def test_a_host_that_is_not_a_bare_address_is_refused(self, host):
        with pytest.raises(PlanError, match="bind_host"):
            render_plan(bind_host=host)

    @pytest.mark.parametrize("port", [0, -1, 65536, "8001", 8001.0, True, None])
    def test_a_port_outside_the_range_is_refused(self, port):
        with pytest.raises(PlanError, match="bind_port"):
            render_plan(bind_port=port)

    @pytest.mark.parametrize("port", [pl.PORT_MIN, 8001, pl.PORT_MAX])
    def test_a_port_inside_the_range_is_accepted(self, port):
        assert render_plan(bind_port=port).bind_port == port


class TestNoOrganLeaksThroughTheInterface:
    def test_no_plan_field_name_carries_an_organ_marker(self):
        offenders = [
            name
            for name in pl.field_names()
            for marker in pl.FORBIDDEN_FIELD_MARKERS
            if marker in name
        ]
        assert offenders == []

    def test_the_axis_vocabulary_is_the_plan_itself(self):
        assert pl.PLAN_AXES == tuple(f.name for f in dataclasses.fields(pl.RenderPlan))

    def test_every_member_type_is_a_dataclass(self):
        for kind in pl.PLAN_MEMBER_TYPES:
            assert dataclasses.is_dataclass(kind), kind

    def test_the_field_inventory_covers_every_member(self):
        for kind in pl.PLAN_MEMBER_TYPES:
            assert {f.name for f in dataclasses.fields(kind)} <= set(pl.field_names())


class TestParameterEntryInvariants:
    def test_an_argv_parameter_needs_a_flag_or_an_override(self):
        with pytest.raises(PlanError, match="names neither a native flag nor an override"):
            parameter(native_name=None)

    def test_an_override_alone_is_enough(self):
        assert parameter(native_name=None, flag_token_override="--free_gpu").flag_token_override

    def test_an_argv_parameter_may_not_name_a_variable(self):
        with pytest.raises(PlanError, match="names a variable"):
            parameter(environment_name="VLLM_X")

    def test_an_environment_parameter_needs_a_variable(self):
        with pytest.raises(PlanError, match="names no variable"):
            parameter(surface=pl.SURFACE_ENVIRONMENT, native_name=None)

    def test_an_environment_parameter_may_not_name_a_flag(self):
        with pytest.raises(PlanError, match="names a flag"):
            parameter(
                surface=pl.SURFACE_ENVIRONMENT,
                native_name=None,
                environment_name="VLLM_X",
                flag_token_override="--x",
            )

    @pytest.mark.parametrize("surface", ["STDIN", "", None, "argv"])
    def test_an_unknown_surface_is_refused(self, surface):
        with pytest.raises(PlanError, match="surface must be one of"):
            parameter(surface=surface)

    @pytest.mark.parametrize("key", ["vllm", "VLLM.x", "vllm.X", "vllm.a.b", ""])
    def test_a_malformed_key_is_refused(self, key):
        with pytest.raises(PlanError, match="parameter key must be"):
            parameter(key=key)

    @pytest.mark.parametrize("token", ["x", "-x", "--X", "--a b", ""])
    def test_a_malformed_override_is_refused(self, token):
        with pytest.raises(PlanError, match="flag_token_override"):
            parameter(flag_token_override=token)

    def test_a_boolean_form_needs_a_boolean_on_argv(self):
        with pytest.raises(PlanError, match="declares a boolean form but is a"):
            parameter(boolean_render=pl.BOOLEAN_WITH_VALUE)

    @pytest.mark.parametrize("form", ["MAYBE", "", "omit_if_false"])
    def test_an_unknown_boolean_form_is_refused(self, form):
        with pytest.raises(PlanError, match="boolean_render must be one of"):
            parameter(value=True, value_shape=pl.SHAPE_BOOLEAN, boolean_render=form)

    def test_paired_flags_needs_a_negative_token(self):
        with pytest.raises(PlanError, match="negative_flag_token is set exactly"):
            parameter(
                value=True, value_shape=pl.SHAPE_BOOLEAN, boolean_render=pl.BOOLEAN_PAIRED_FLAGS
            )

    def test_a_negative_token_without_paired_flags_is_refused(self):
        with pytest.raises(PlanError, match="negative_flag_token is set exactly"):
            parameter(value=True, value_shape=pl.SHAPE_BOOLEAN, negative_flag_token="--no-x")


class TestCollectionInvariants:
    def test_a_repeated_parameter_key_is_refused(self):
        with pytest.raises(PlanError, match="parameters repeats key"):
            render_plan(parameters=(parameter(), parameter()))

    def test_a_repeated_variable_is_refused(self):
        entries = (
            pl.EnvironmentEntry(name="HF_HOME", value="/a"),
            pl.EnvironmentEntry(name="HF_HOME", value="/b"),
        )
        with pytest.raises(PlanError, match="environment repeats name"):
            render_plan(environment=entries)

    def test_a_repeated_secret_name_is_refused(self):
        bindings = (
            pl.SecretBinding(ref="secret:a", destination="ENVIRONMENT", name="HF_TOKEN"),
            pl.SecretBinding(ref="secret:b", destination="ENVIRONMENT", name="HF_TOKEN"),
        )
        with pytest.raises(PlanError, match="secret_bindings repeats name"):
            render_plan(secret_bindings=bindings)

    def test_a_secret_and_an_ordinary_variable_may_not_collide(self):
        with pytest.raises(PlanError, match="both set"):
            render_plan(
                environment=(pl.EnvironmentEntry(name="HF_TOKEN", value="x"),),
                secret_bindings=(
                    pl.SecretBinding(ref="secret:a", destination="ENVIRONMENT", name="HF_TOKEN"),
                ),
            )

    def test_a_reference_may_not_appear_as_an_environment_value(self):
        with pytest.raises(PlanError, match="carry a secret reference"):
            render_plan(
                environment=(pl.EnvironmentEntry(name="HF_HOME", value="secret:a"),),
                secret_bindings=(
                    pl.SecretBinding(ref="secret:a", destination="ENVIRONMENT", name="HF_TOKEN"),
                ),
            )

    @pytest.mark.parametrize("member", ["parameters", "environment", "secret_bindings", "parser_axes"])
    def test_a_list_instead_of_a_tuple_is_refused(self, member):
        with pytest.raises(PlanError, match="must be a tuple"):
            render_plan(**{member: []})

    def test_a_wrong_member_type_is_refused(self):
        with pytest.raises(PlanError, match="must be a ParameterEntry"):
            render_plan(parameters=({"key": "vllm.x"},))


class TestSecretBindingsStayUnresolved:
    def test_environment_is_the_only_destination(self):
        assert pl.SECRET_DESTINATIONS == (pl.DESTINATION_ENVIRONMENT,)

    @pytest.mark.parametrize("destination", ["ARGV", "FILE", "", None])
    def test_any_other_destination_is_refused(self, destination):
        with pytest.raises(PlanError, match="destination must be one of"):
            pl.SecretBinding(ref="secret:a", destination=destination, name="HF_TOKEN")

    def test_a_binding_carries_no_value_field(self):
        assert {f.name for f in dataclasses.fields(pl.SecretBinding)} == {"ref", "destination", "name"}


class TestParserAxisInvariants:
    @pytest.mark.parametrize("mode", ["OFF", "", None])
    def test_an_unknown_mode_is_refused(self, mode):
        with pytest.raises(PlanError, match="mode must be one of"):
            pl.ParserAxis(axis="tool_call_parser", mode=mode)

    def test_a_disabled_axis_may_not_name_a_parser(self):
        with pytest.raises(PlanError, match="but names"):
            pl.ParserAxis(axis="tool_call_parser", mode=pl.MODE_DISABLED, parser_id="hermes")

    def test_an_enabled_axis_must_name_a_parser(self):
        with pytest.raises(PlanError, match="parser_id"):
            pl.ParserAxis(axis="tool_call_parser", mode=pl.MODE_BUILTIN)

    def test_a_plugin_path_belongs_to_the_plugin_mode_alone(self):
        with pytest.raises(PlanError, match="plugin path is stated exactly"):
            pl.ParserAxis(
                axis="reasoning_parser", mode=pl.MODE_BUILTIN, parser_id="x", plugin_path="/p.py"
            )
        with pytest.raises(PlanError, match="plugin path is stated exactly"):
            pl.ParserAxis(axis="reasoning_parser", mode=pl.MODE_PLUGIN, parser_id="x")

    @pytest.mark.parametrize("choice", ["ON", "", "enabled"])
    def test_an_unknown_tool_choice_is_refused(self, choice):
        with pytest.raises(PlanError, match="tool choice"):
            pl.ParserAxis(
                axis="tool_call_parser",
                mode=pl.MODE_BUILTIN,
                parser_id="hermes",
                automatic_tool_choice=choice,
            )


class TestReadinessIsSeparateFromTheBindOrigin:
    def test_a_readiness_target_carries_no_port_field(self):
        names = {f.name for f in dataclasses.fields(pl.ReadinessTarget)}
        assert names == {"endpoint", "path"}
        assert "bind_port" not in names

    def test_readiness_is_optional(self):
        assert render_plan().readiness is None

    def test_a_wrong_readiness_type_is_refused(self):
        with pytest.raises(PlanError, match="readiness must be"):
            render_plan(readiness="http://host:8001/health")
