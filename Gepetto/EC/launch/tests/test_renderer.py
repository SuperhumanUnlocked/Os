# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Renderer Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Tests.Renderer"
# FilePath: "Gepetto/EC/launch/tests/test_renderer.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Dispatch by runtime family, the RenderResult shape, the renderer identity, and the secret-leak guard on the way out."
# DocID: "ec-launch-renderer-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.Renderer", "Gepetto.EC.Launch.Plan"]
# DependsOn: ["pip:pytest"]
# ---

"""The identity a result carries is what a consumer later compares against, so it is pinned
here rather than left to whatever the caller happened to pass.
"""

import dataclasses

import pytest

from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch import renderer as rn
from Gepetto.EC.launch import strategy_vllm as sv
from Gepetto.EC.launch.renderer import RenderError


def render_plan(**overrides):
    fields = {
        "runtime_family": "vllm",
        "launch_mode": "served",
        "artifact": pl.ArtifactIdentity(scheme="hf", model_ref="nvidia/Model", revision="abc123"),
        "bind_host": "0.0.0.0",
        "bind_port": 8001,
    }
    fields.update(overrides)
    return pl.RenderPlan(**fields)


class TestDispatch:
    def test_the_registered_families_are_the_strategies(self):
        assert rn.families() == (sv.RUNTIME_FAMILY,)

    def test_a_vllm_plan_renders(self):
        result = rn.render(render_plan())
        assert result.argv[:2] == ("vllm", "serve")

    @pytest.mark.parametrize("family", ["trtllm", "sglang", "ollama"])
    def test_an_unregistered_family_is_refused(self, family):
        with pytest.raises(RenderError, match="no rendering strategy"):
            rn.render(render_plan(runtime_family=family))

    def test_the_refusal_names_what_is_registered(self):
        with pytest.raises(RenderError, match=sv.RUNTIME_FAMILY):
            rn.render(render_plan(runtime_family="sglang"))

    def test_a_non_plan_is_refused(self):
        with pytest.raises(RenderError, match="must be a RenderPlan"):
            rn.render({"runtime_family": "vllm"})

    def test_a_strategy_refusal_arrives_as_a_render_error(self):
        with pytest.raises(RenderError, match="launch_mode"):
            rn.render(render_plan(launch_mode="auto_deploy"))


class TestTheRenderResult:
    def test_it_carries_the_renderer_identity(self):
        result = rn.render(render_plan())
        assert result.renderer_id == rn.RENDERER_ID
        assert result.renderer_version == rn.RENDERER_VERSION

    def test_it_is_immutable(self):
        with pytest.raises(Exception):
            rn.render(render_plan()).entrypoint_len = 1

    def test_it_carries_no_organ_field(self):
        names = {f.name for f in dataclasses.fields(rn.RenderResult)}
        for marker in pl.FORBIDDEN_FIELD_MARKERS:
            assert not [name for name in names if marker in name], marker

    def test_the_entrypoint_splits_the_argv(self):
        result = rn.render(render_plan())
        assert 0 < result.entrypoint_len <= len(result.argv)

    @pytest.mark.parametrize("length", [0, -1, 99])
    def test_a_split_outside_the_argv_is_refused(self, length):
        with pytest.raises(RenderError, match="entrypoint_len"):
            rn.RenderResult(argv=("vllm", "serve"), entrypoint_len=length, environment={}, secret_bindings=())

    def test_an_empty_argv_is_refused(self):
        with pytest.raises(RenderError, match="non-empty tuple"):
            rn.RenderResult(argv=(), entrypoint_len=1, environment={}, secret_bindings=())

    @pytest.mark.parametrize("argument", ["", "   ", None, 7])
    def test_an_empty_argument_is_refused(self, argument):
        with pytest.raises(RenderError, match=r"argv\[1\]"):
            rn.RenderResult(
                argv=("vllm", argument), entrypoint_len=1, environment={}, secret_bindings=()
            )

    def test_a_non_string_environment_value_is_refused(self):
        with pytest.raises(RenderError, match="must be str to str"):
            rn.RenderResult(
                argv=("vllm",), entrypoint_len=1, environment={"HF": 1}, secret_bindings=()
            )

    def test_a_list_argv_is_refused(self):
        with pytest.raises(RenderError, match="non-empty tuple"):
            rn.RenderResult(argv=["vllm"], entrypoint_len=1, environment={}, secret_bindings=())


class TestTheSecretGuardOnTheWayOut:
    BINDING = pl.SecretBinding(ref="secret:hf-token", destination="ENVIRONMENT", name="HF_TOKEN")

    def test_a_reference_in_argv_is_refused(self):
        with pytest.raises(RenderError, match="carry a secret reference"):
            rn.RenderResult(
                argv=("vllm", "secret:hf-token"),
                entrypoint_len=1,
                environment={},
                secret_bindings=(self.BINDING,),
            )

    def test_a_reference_in_an_environment_value_is_refused(self):
        with pytest.raises(RenderError, match="carry a secret reference"):
            rn.RenderResult(
                argv=("vllm",),
                entrypoint_len=1,
                environment={"HF_HOME": "secret:hf-token"},
                secret_bindings=(self.BINDING,),
            )

    def test_an_undeclared_lookalike_is_not_a_leak(self):
        assert rn.RenderResult(
            argv=("vllm", "secret:other"),
            entrypoint_len=1,
            environment={},
            secret_bindings=(self.BINDING,),
        ).argv[1] == "secret:other"

    def test_bindings_reach_the_result_unresolved(self):
        result = rn.render(render_plan(secret_bindings=(self.BINDING,)))
        assert result.secret_bindings == (self.BINDING,)
        assert not [f for f in dataclasses.fields(pl.SecretBinding) if f.name == "value"]
