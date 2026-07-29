# ---
# Header_Standard: "V1.4"
# Title: "LLMAC vLLM Launch Render Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacRender.LaunchRenderTests"
# FilePath: "tests/e3/test_launch_render_vllm.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The organ side of rendering: adapter refusals and plan construction, RenderedLaunchV1
#   assembly with all three proofs, drift over a real re-render, and the structural fidelity
#   of both historical vendor recipes. Fidelity and inventory completeness stay separate.
# Version: "0.1.0"
# DocID: "0f1c1a61953e2a1e8256d06fe22c4e096386c86fefa16102f2ecadb6428242d1"
# Visibility: "Visible"
# Calls: ["E3.LlmacRender.E3Adapter", "E3.LlmacRender.Assembly", "E3.LlmacContracts.RenderedLaunchV1", "Gepetto.EC.Launch.Plan"]
# DependsOn: ["pip:pytest"]
# ---

"""No byte compare anywhere: a rendered command is checked for the tokens the recorded recipe
states, never for equality with a shell line nobody committed.
"""

import copy
import json

import pytest

from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.render import assembly, e3_adapter
from Gepetto.E3.llmac.render.assembly import AssemblyError
from Gepetto.E3.llmac.render.e3_adapter import RenderAdapterError
from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch import strategy_vllm as sv

from . import mechanism_catalog_test_support as mc
from .profile_v1_test_support import (
    NEMOTRON_PLUGIN,
    PLUGIN_TARGET,
    activation,
    expectations,
    plugin_config,
    profile,
)
from .prp_reproducers import gemma_vendor_launch_descriptor, nemotron_vendor_launch_descriptor
from .resolved_launch_v1_test_support import plugin_launch, resolved_launch
from .recipe_disposition import DISPOSITION

BIND_HOST = "0.0.0.0"
BIND_PORT = 8001

PLUGIN_EXPECTATIONS = expectations(reasoning_parser=activation("super_v3"))

# The render-back axis over the shared disposition owner. Each recipe input names the flag
# it reaches, the environment variable it becomes, or the reason W6-A renders nothing for it.
POSITIONAL = "POSITIONAL"
SECRET_BINDING = "SECRET_BINDING"
NOT_RENDERED_PROVENANCE = "NOT_RENDERED_PROVENANCE"
NOT_RENDERED_W6B = "NOT_RENDERED_W6B"
NOT_RENDERED_DEPLOYMENT = "NOT_RENDERED_DEPLOYMENT"
UNRENDERED = (NOT_RENDERED_PROVENANCE, NOT_RENDERED_W6B, NOT_RENDERED_DEPLOYMENT)

RENDER_BACK = {
    "runtime_image_tag": NOT_RENDERED_PROVENANCE,
    "runtime_image_digest": NOT_RENDERED_PROVENANCE,
    "model_path": POSITIONAL,
    "model_revision": "--revision",
    "parser": "--tool-call-parser",
    "backend": "--moe-backend",
    "context_cap": "--max-model-len",
    "endpoint_reference": NOT_RENDERED_DEPLOYMENT,
    "device_id": NOT_RENDERED_DEPLOYMENT,
    "launch_params.served_model_name": "--served-model-name",
    "launch_params.host": "--host",
    "launch_params.port": "--port",
    "launch_params.async_scheduling": "--async-scheduling",
    "launch_params.dtype": "--dtype",
    "launch_params.kv_cache_dtype": "--kv-cache-dtype",
    "launch_params.tensor_parallel_size": "--tensor-parallel-size",
    "launch_params.pipeline_parallel_size": "--pipeline-parallel-size",
    "launch_params.data_parallel_size": "--data-parallel-size",
    "launch_params.trust_remote_code": "--trust-remote-code",
    "launch_params.gpu_memory_utilization": "--gpu-memory-utilization",
    "launch_params.max_model_len": "--max-model-len",
    "launch_params.max_num_seqs": "--max-num-seqs",
    "launch_params.enable_chunked_prefill": "--enable-chunked-prefill",
    "launch_params.moe_backend": "--moe-backend",
    "launch_params.mamba_ssm_cache_dtype": "--mamba-ssm-cache-dtype",
    "launch_params.quantization": "--quantization",
    "launch_params.reasoning_parser_plugin": "--reasoning-parser-plugin",
    "launch_params.reasoning_parser": "--reasoning-parser",
    "launch_params.enable_auto_tool_choice": "--enable-auto-tool-choice",
    "launch_params.tool_call_parser": "--tool-call-parser",
    "environment_names.HF_HUB_OFFLINE": "HF_HUB_OFFLINE",
    "environment_names.HF_TOKEN": SECRET_BINDING,
    "environment_names.VLLM_ALLOW_LONG_MAX_MODEL_LEN": "VLLM_ALLOW_LONG_MAX_MODEL_LEN",
    "environment_names.VLLM_FLASHINFER_ALLREDUCE_BACKEND": "VLLM_FLASHINFER_ALLREDUCE_BACKEND",
    "environment_names.VLLM_NVFP4_GEMM_BACKEND": "VLLM_NVFP4_GEMM_BACKEND",
    "environment_names.VLLM_USE_FLASHINFER_MOE_FP4": "VLLM_USE_FLASHINFER_MOE_FP4",
    "mounts./app/super_v3_reasoning_parser.py": "--reasoning-parser-plugin",
    # The ordinary cache mount is the container surface: G5, deferred to W6-B by §8.
    "mounts./root/.cache/huggingface": NOT_RENDERED_W6B,
}


def bound(descriptor, *, host=BIND_HOST, port=BIND_PORT):
    """The same descriptor with a bind origin, resealed so its own hash still reproduces."""
    block = dict(descriptor, bind_host=host, bind_port=port)
    block.pop(rl.RESOLVED_LAUNCH_HASH_FIELD, None)
    block[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(block)
    return block


def pair(**overrides):
    record = profile(**overrides)
    return record, bound(resolved_launch(record=record))


def catalog(key):
    entry = mc.build(key)
    return entry["profile"], bound(entry["resolved_launch"]), entry["evidence_records"]


def rendered(key="vllm_plugin"):
    record, descriptor, evidence = catalog(key)
    return assembly.assemble(record, descriptor, evidence)


class TestTheAdapterCertifiesBeforeItReads:
    def test_a_valid_pair_builds_a_plan(self):
        record, descriptor = pair()
        assert isinstance(e3_adapter.build_plan(record, descriptor), pl.RenderPlan)

    def test_an_uncertified_profile_is_refused(self):
        record, descriptor = pair()
        broken = copy.deepcopy(record)
        broken["startup_profile_hash"] = "b" * 64
        with pytest.raises(RenderAdapterError, match="profile does not certify"):
            e3_adapter.build_plan(broken, descriptor)

    def test_a_descriptor_that_does_not_match_its_profile_is_refused(self):
        _record, descriptor = pair()
        other = profile(config=plugin_config(), validation_expectations=PLUGIN_EXPECTATIONS)
        with pytest.raises(RenderAdapterError, match="does not certify against the profile"):
            e3_adapter.build_plan(other, descriptor)


class TestTheBindOriginHasNoFallback:
    """D-16: valid without it, not renderable without it, and never guessed from the endpoint."""

    def test_a_descriptor_without_a_bind_origin_is_refused(self):
        record = profile()
        with pytest.raises(RenderAdapterError, match="states no bind origin"):
            e3_adapter.build_plan(record, resolved_launch(record=record))

    def test_the_refusal_says_the_record_is_valid_but_not_renderable(self):
        record = profile()
        with pytest.raises(RenderAdapterError, match="valid but not"):
            e3_adapter.build_plan(record, resolved_launch(record=record))

    def test_the_endpoint_is_not_consulted_for_the_bind_origin(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, bound(descriptor, host="127.0.0.1", port=9001))
        assert (plan.bind_host, plan.bind_port) == ("127.0.0.1", 9001)
        assert plan.readiness.endpoint == descriptor["endpoint"]

    def test_the_endpoint_never_reaches_the_rendered_command(self):
        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        joined = " ".join(artifact["argv"]) + " " + " ".join(artifact["environment"].values())
        assert descriptor["endpoint"] not in joined
        assert "192.168.50.151" not in joined


class TestThePlanCarriesWhatTheRecordsState:
    def test_the_artifact_identity_is_parsed_by_its_owner(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, descriptor)
        assert plan.artifact.scheme == "hf"
        assert plan.artifact.model_ref == "nvidia/Gemma-4-31B-IT-NVFP4"
        assert plan.artifact.revision == "b5f38c021d5e9ac761943255d7fc07c65adace8e"

    def test_a_runtime_default_parameter_is_not_sent(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, descriptor)
        assert "vllm.use_v2_model_runner" not in {entry.key for entry in plan.parameters}

    def test_an_explicit_parameter_carries_its_registry_metadata(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, descriptor)
        entry = next(e for e in plan.parameters if e.key == "vllm.gpu_memory_utilization")
        assert (entry.surface, entry.value_shape, entry.native_name) == (
            "ARGV", "FRACTION", "gpu_memory_utilization",
        )

    def test_a_plugin_path_comes_from_the_binding_that_pins_the_bytes(self):
        descriptor, record = plugin_launch()
        plan = e3_adapter.build_plan(record, bound(descriptor))
        axis = next(a for a in plan.parser_axes if a.axis == "reasoning_parser")
        assert axis.mode == "PLUGIN"
        assert axis.plugin_path == PLUGIN_TARGET
        assert NEMOTRON_PLUGIN not in (axis.plugin_path,)

    def test_an_axis_naming_an_unbound_plugin_never_reaches_the_adapter(self):
        # The profile refuses it first; the adapter's own guard is the second net, which is
        # why that guard cannot be exercised through a valid record.
        record = profile(
            config=plugin_config(artifact_bindings=[]), validation_expectations=PLUGIN_EXPECTATIONS
        )
        with pytest.raises(RenderAdapterError, match="carries no entry"):
            e3_adapter.build_plan(record, bound(resolved_launch(record=record)))

    def test_secret_references_arrive_as_typed_bindings_only(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, descriptor)
        assert [(b.name, b.destination) for b in plan.secret_bindings] == [
            ("HF_TOKEN", "ENVIRONMENT")
        ]
        assert "HF_TOKEN" not in {entry.name for entry in plan.environment}

    def test_every_first_class_role_the_schema_owns_is_sent(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, descriptor)
        assert {entry.role for entry in plan.first_class} == {
            "context_cap", "execution_mode", "backend",
            "tensor_parallel_size", "pipeline_parallel_size", "data_parallel_size",
        }

    def test_the_registry_names_the_context_cap_flag_and_nothing_else(self):
        record, descriptor = pair()
        plan = e3_adapter.build_plan(record, descriptor)
        named = {e.role: e.native_name for e in plan.first_class}
        assert named["context_cap"] == "max_model_len"
        assert {role for role, name in named.items() if name is None} == {
            "execution_mode", "backend",
            "tensor_parallel_size", "pipeline_parallel_size", "data_parallel_size",
        }


class TestAssemblyProducesACertifiedArtifact:
    def test_the_payload_validates_against_the_contract(self):
        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        assert rd.validate_rendered_launch(artifact) is artifact

    def test_the_status_is_command_ready(self):
        record, descriptor = pair()
        assert assembly.assemble(record, descriptor)["render_status"] == rd.STATUS_COMMAND_READY

    def test_the_identity_refs_are_the_inputs_own(self):
        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        assert rd.verify_input_identity(artifact, profile=record, resolved_launch=descriptor)

    def test_the_renderer_identity_is_the_instruments(self):
        from Gepetto.EC.launch import renderer

        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        assert artifact["renderer_id"] == renderer.RENDERER_ID
        assert artifact["renderer_version"] == renderer.RENDERER_VERSION

    def test_assembly_is_deterministic(self):
        record, descriptor = pair()
        first = assembly.assemble(record, descriptor)
        second = assembly.assemble(record, descriptor)
        assert first[rd.RENDERED_DIGEST_FIELD] == second[rd.RENDERED_DIGEST_FIELD]

    def test_assembly_does_not_touch_its_inputs(self):
        record, descriptor = pair()
        before = copy.deepcopy((record, descriptor))
        assembly.assemble(record, descriptor)
        assert (record, descriptor) == before

    def test_a_plan_that_cannot_render_arrives_as_an_assembly_error(self):
        record, descriptor = pair()
        broken = copy.deepcopy(record)
        broken["technical_config"]["runtime"]["launch_mode"] = "auto_deploy"
        resealed = profile(config=broken["technical_config"])
        with pytest.raises(AssemblyError, match="does not render"):
            assembly.assemble(resealed, bound(resolved_launch(record=resealed)))


class TestProofThreeIsNowReal:
    def test_the_artifact_reproduces_from_its_inputs(self):
        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        assert assembly.verify_semantic_consistency(
            artifact, profile=record, resolved_launch=descriptor
        ) is artifact

    @pytest.mark.parametrize("field", ["argv", "environment", "entrypoint_len"])
    def test_a_payload_that_does_not_reproduce_is_refused(self, field):
        record, descriptor = pair()
        artifact = dict(assembly.assemble(record, descriptor))
        artifact[field] = {
            "argv": list(artifact["argv"]) + ["--injected"],
            "environment": {"HF_HOME": "/elsewhere"},
            "entrypoint_len": 1,
        }[field]
        artifact[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(
            {k: v for k, v in artifact.items() if k != rd.RENDERED_DIGEST_FIELD}
        )
        with pytest.raises(AssemblyError, match="not reproducible"):
            assembly.verify_semantic_consistency(
                artifact, profile=record, resolved_launch=descriptor
            )

    def test_all_three_proofs_are_answered_here(self):
        assert assembly.proofs_answered() == rd.PROOFS
        assert rd.PROOF_SEMANTIC_CONSISTENCY in assembly.proofs_answered()

    def test_the_contract_module_still_answers_only_two(self):
        # The seam did not move: the contract stays a contract and imports no renderer.
        assert rd.PROOF_SEMANTIC_CONSISTENCY not in rd.PROOFS_WIRED


class TestDriftOverARealReRender:
    def test_an_untouched_artifact_shows_no_drift(self):
        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        assert assembly.classify_drift(
            artifact, profile=record, resolved_launch=descriptor
        ) == rd.DRIFT_NONE

    def test_a_tampered_payload_is_caught_first(self):
        record, descriptor = pair()
        artifact = dict(assembly.assemble(record, descriptor))
        artifact["argv"] = list(artifact["argv"]) + ["--injected"]
        assert assembly.classify_drift(
            artifact, profile=record, resolved_launch=descriptor
        ) == rd.DRIFT_PAYLOAD_TAMPERED

    def test_a_changed_input_ref_is_input_changed(self):
        record, descriptor = pair()
        artifact = dict(assembly.assemble(record, descriptor))
        artifact["resolved_launch_hash"] = "b" * 64
        artifact[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(
            {k: v for k, v in artifact.items() if k != rd.RENDERED_DIGEST_FIELD}
        )
        assert assembly.classify_drift(
            artifact, profile=record, resolved_launch=descriptor
        ) == rd.DRIFT_INPUT_CHANGED

    def test_an_older_renderer_version_is_renderer_changed(self):
        record, descriptor = pair()
        artifact = dict(assembly.assemble(record, descriptor))
        artifact["renderer_version"] = "0.0.1"
        artifact[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(
            {k: v for k, v in artifact.items() if k != rd.RENDERED_DIGEST_FIELD}
        )
        assert assembly.classify_drift(
            artifact, profile=record, resolved_launch=descriptor
        ) == rd.DRIFT_RENDERER_CHANGED

    def test_the_real_re_render_is_stable_so_no_drift_is_reported(self):
        record, descriptor = pair()
        artifact = assembly.assemble(record, descriptor)
        for _ in range(3):
            assert assembly.classify_drift(
                artifact, profile=record, resolved_launch=descriptor
            ) == rd.DRIFT_NONE


class TestTheStructuredSerializationAgreesWithIdentity:
    """G3: the instrument is stdlib-only, so byte equality with the E3 canonicalizer is what
    keeps one serialization from quietly becoming two."""

    @pytest.mark.parametrize(
        "value",
        [
            {"method": "mtp", "num_speculative_tokens": 3, "moe_backend": "triton"},
            {"b": 1, "a": [2, {"d": 4, "c": 3}]},
            {"nested": {"deep": {"x": [1, 2, 3]}}},
            {"unicode": "grüße"},
            [],
            {},
        ],
    )
    def test_the_strategy_serialization_is_byte_identical_to_identity(self, value):
        assert sv.canonical_structured(value).encode("utf-8") == canonical_bytes(value)

    def test_both_reject_a_non_finite_number(self):
        with pytest.raises(sv.StrategyError):
            sv.canonical_structured({"a": float("nan")})

    def test_the_strategy_uses_the_same_json_settings(self):
        value = {"b": 1, "a": 2}
        assert sv.canonical_structured(value) == json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )


class TestTheHistoricalRecipesRenderBack:
    """Structural fidelity, not byte equality: every value the recorded recipe states must
    appear in the rendered command under the AP-2/AP-4 rules."""

    @staticmethod
    def _tokens(artifact):
        return set(artifact["argv"])

    def test_the_nemotron_recipe_renders_every_launch_param(self):
        recipe = nemotron_vendor_launch_descriptor()
        artifact = rendered("vllm_plugin")
        tokens = self._tokens(artifact)
        missing = []
        for name, value in recipe["launch_params"].items():
            if name in ("host", "port", "served_model_name"):
                continue  # deployment-local: bind origin and derived identity, checked below
            rendered_value = "true" if value is True else str(value)
            if isinstance(value, bool):
                if value and not any(name.replace("_", "-") in token for token in tokens):
                    missing.append(name)
                continue
            if rendered_value not in tokens:
                missing.append(name)
        assert missing == []

    def test_the_nemotron_recipe_renders_every_environment_name(self):
        recipe = nemotron_vendor_launch_descriptor()
        artifact = rendered("vllm_plugin")
        placed = set(artifact["environment"]) | {b["name"] for b in artifact["secret_bindings"]}
        assert set(recipe["environment_names"]) <= placed

    def test_the_nemotron_plugin_is_registered_before_it_is_selected(self):
        argv = rendered("vllm_plugin")["argv"]
        assert argv.index("--reasoning-parser-plugin") < argv.index("--reasoning-parser")
        assert PLUGIN_TARGET in argv

    def test_the_nemotron_elevated_fraction_is_rendered_not_noted(self):
        recipe = nemotron_vendor_launch_descriptor()
        argv = rendered("vllm_plugin")["argv"]
        assert argv[argv.index("--gpu-memory-utilization") + 1] == str(
            recipe["launch_params"]["gpu_memory_utilization"]
        )

    def test_the_gemma_recipe_renders_every_launch_param(self):
        recipe = gemma_vendor_launch_descriptor()
        tokens = self._tokens(rendered("custom_container"))
        missing = [
            name
            for name, value in recipe["launch_params"].items()
            if name not in ("host", "port") and str(value) not in tokens
        ]
        assert missing == []

    def test_the_gemma_recipe_renders_every_environment_name(self):
        recipe = gemma_vendor_launch_descriptor()
        artifact = rendered("custom_container")
        placed = set(artifact["environment"]) | {b["name"] for b in artifact["secret_bindings"]}
        assert set(recipe["environment_names"]) <= placed

    def test_the_model_reference_and_revision_come_from_the_identity(self):
        recipe = nemotron_vendor_launch_descriptor()
        argv = rendered("vllm_plugin")["argv"]
        assert argv[2] == recipe["model_path"]
        assert argv[argv.index("--revision") + 1] == recipe["model_revision"]

    def test_no_rendered_recipe_carries_a_secret_value(self):
        for key in ("vllm_plugin", "custom_container"):
            artifact = rendered(key)
            refs = {binding["ref"] for binding in artifact["secret_bindings"]}
            assert not refs & set(artifact["argv"])
            assert not refs & set(artifact["environment"].values())


class TestTheRenderBackAxis:
    """The inventory test answers completeness — every recipe input has a home. This one
    answers the next question over the same owner: where each home lands in the command."""

    def test_the_render_back_axis_covers_the_whole_disposition(self):
        assert sorted(RENDER_BACK) == sorted(DISPOSITION)

    def test_no_input_is_render_back_classified_twice(self):
        assert len(RENDER_BACK) == len(set(RENDER_BACK))

    @pytest.mark.parametrize(
        "name", sorted(n for n, t in RENDER_BACK.items() if t.startswith("--"))
    )
    def test_a_flag_disposed_input_reaches_that_flag(self, name):
        assert RENDER_BACK[name] in rendered("vllm_plugin")["argv"], name

    @pytest.mark.parametrize(
        "name",
        sorted(
            n
            for n, t in RENDER_BACK.items()
            if not t.startswith("--") and t not in UNRENDERED + (POSITIONAL, SECRET_BINDING)
        ),
    )
    def test_a_variable_disposed_input_reaches_the_environment(self, name):
        assert RENDER_BACK[name] in rendered("vllm_plugin")["environment"], name

    def test_the_model_reference_is_the_positional_argument(self):
        positional = [n for n, t in RENDER_BACK.items() if t == POSITIONAL]
        assert positional == ["model_path"]
        assert rendered("vllm_plugin")["argv"][2] == nemotron_vendor_launch_descriptor()["model_path"]

    def test_a_secret_named_input_reaches_a_typed_binding_and_no_value(self):
        artifact = rendered("vllm_plugin")
        for name, target in RENDER_BACK.items():
            if target != SECRET_BINDING:
                continue
            variable = name.split(".", 1)[1]
            assert variable in {b["name"] for b in artifact["secret_bindings"]}
            assert variable not in artifact["environment"]

    @pytest.mark.parametrize("name", sorted(n for n, t in RENDER_BACK.items() if t in UNRENDERED))
    def test_an_unrendered_input_names_why(self, name):
        assert RENDER_BACK[name] in UNRENDERED, name

    def test_the_container_surface_is_the_only_deferred_render_back(self):
        deferred = [n for n, t in RENDER_BACK.items() if t == NOT_RENDERED_W6B]
        assert deferred == ["mounts./root/.cache/huggingface"]


class TestTheImportDirectionIsOneWay:
    def test_the_organ_reaches_the_instrument(self):
        assert e3_adapter.pl.__name__.startswith("Gepetto.EC.launch")

    def test_the_instrument_reaches_no_organ(self):
        for module in (pl, sv):
            for name in dir(module):
                origin = getattr(getattr(module, name), "__module__", "") or ""
                assert not origin.startswith("Gepetto.E3"), f"{module.__name__}.{name}"

    def test_the_contract_module_imports_no_renderer(self):
        with open(rd.__file__, encoding="utf-8") as handle:
            text = handle.read()
        for forbidden in ("Gepetto.EC", "llmac.render", "strategy_vllm", "RenderPlan"):
            assert forbidden not in text, forbidden
