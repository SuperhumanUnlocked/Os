# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Nemotron Vendor Recipe Input Inventory"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.NemotronRecipeInventoryTests"
# FilePath: "tests/e3/test_nemotron_recipe_input_inventory.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Inventory assertion, not a mechanism fixture: every load-bearing input of the recorded
#   Nemotron vendor recipe is disposed into exactly one home, and each claimed home is
#   proven to exist. A new recipe input with nowhere to go fails here.
# Version: "0.1.0"
# DocID: "dbb4aeb09575215cf11e7ef9d8def8a3edc25c566dcbcdf26f14dbbe2649911d"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.Targets", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

"""The recipe is imported from its own module rather than restated, so a change there
surfaces here instead of drifting silently.
"""

import pytest

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts import targets

from .profile_v1_test_support import NEMOTRON_PLUGIN, PLUGIN_TARGET, plugin_config, technical_config
from . import mechanism_catalog_test_support as mc
from .resolved_launch_v1_test_support import plugin_launch, resolved_launch
from .test_prp_snapshots import (
    nemotron_vendor_environment_values,
    nemotron_vendor_launch_descriptor,
)

FIRST_CLASS = "FIRST_CLASS"
PARSER_CONFIG = "PARSER_CONFIG"
PARAMETER = "PARAMETER"
RAW_ENVIRONMENT = "RAW_ENVIRONMENT"
ARTIFACT_BINDING = "ARTIFACT_BINDING"
DEPLOYMENT_LOCAL = "DEPLOYMENT_LOCAL"

# Every load-bearing input of the recipe and the single home that carries it. Container
# fields (launch_params, environment_names, mounts) are expanded, never disposed whole.
DISPOSITION = {
    # --- descriptor envelope -------------------------------------------------
    "runtime_image_tag": (DEPLOYMENT_LOCAL, "runtime_identity.image_tag"),
    "runtime_image_digest": (FIRST_CLASS, "runtime.image_digest"),
    "model_path": (FIRST_CLASS, "model_binding.artifact_identity"),
    "model_revision": (FIRST_CLASS, "model_binding.artifact_identity"),
    "parser": (PARSER_CONFIG, "parser_config.tool_call_parser.parser_id"),
    "backend": (FIRST_CLASS, "backend"),
    "context_cap": (FIRST_CLASS, "context_cap"),
    "endpoint_reference": (DEPLOYMENT_LOCAL, "endpoint"),
    "device_id": (DEPLOYMENT_LOCAL, "device_binding.device_id"),
    # --- launch_params -------------------------------------------------------
    "launch_params.served_model_name": (DEPLOYMENT_LOCAL, "derived_api_identity.served_model_name"),
    "launch_params.host": (DEPLOYMENT_LOCAL, "endpoint"),
    "launch_params.port": (DEPLOYMENT_LOCAL, "endpoint"),
    "launch_params.async_scheduling": (PARAMETER, "vllm.async_scheduling"),
    "launch_params.dtype": (PARAMETER, "vllm.dtype"),
    "launch_params.kv_cache_dtype": (PARAMETER, "vllm.kv_cache_dtype"),
    "launch_params.tensor_parallel_size": (FIRST_CLASS, "parallelism.tensor_parallel_size"),
    "launch_params.pipeline_parallel_size": (FIRST_CLASS, "parallelism.pipeline_parallel_size"),
    "launch_params.data_parallel_size": (FIRST_CLASS, "parallelism.data_parallel_size"),
    "launch_params.trust_remote_code": (PARAMETER, "vllm.trust_remote_code"),
    "launch_params.gpu_memory_utilization": (PARAMETER, "vllm.gpu_memory_utilization"),
    "launch_params.max_model_len": (FIRST_CLASS, "context_cap"),
    "launch_params.max_num_seqs": (PARAMETER, "vllm.max_num_seqs"),
    "launch_params.enable_chunked_prefill": (PARAMETER, "vllm.enable_chunked_prefill"),
    "launch_params.moe_backend": (FIRST_CLASS, "backend"),
    "launch_params.mamba_ssm_cache_dtype": (PARAMETER, "vllm.mamba_ssm_cache_dtype"),
    "launch_params.quantization": (PARAMETER, "vllm.quantization"),
    "launch_params.reasoning_parser_plugin": (ARTIFACT_BINDING, "artifact_bindings"),
    "launch_params.reasoning_parser": (PARSER_CONFIG, "parser_config.reasoning_parser.parser_id"),
    "launch_params.enable_auto_tool_choice": (
        PARSER_CONFIG,
        "parser_config.tool_call_parser.automatic_tool_choice",
    ),
    "launch_params.tool_call_parser": (PARSER_CONFIG, "parser_config.tool_call_parser.parser_id"),
    # --- environment_names ---------------------------------------------------
    "environment_names.HF_HUB_OFFLINE": (RAW_ENVIRONMENT, "literal_values"),
    "environment_names.HF_TOKEN": (RAW_ENVIRONMENT, "secret_refs"),
    "environment_names.VLLM_ALLOW_LONG_MAX_MODEL_LEN": (PARAMETER, "vllm.allow_long_max_model_len"),
    "environment_names.VLLM_FLASHINFER_ALLREDUCE_BACKEND": (
        PARAMETER,
        "vllm.flashinfer_allreduce_backend",
    ),
    "environment_names.VLLM_NVFP4_GEMM_BACKEND": (PARAMETER, "vllm.nvfp4_gemm_backend"),
    "environment_names.VLLM_USE_FLASHINFER_MOE_FP4": (PARAMETER, "vllm.use_flashinfer_moe_fp4"),
    # --- mounts --------------------------------------------------------------
    "mounts./app/super_v3_reasoning_parser.py": (ARTIFACT_BINDING, "artifact_bindings"),
    "mounts./root/.cache/huggingface": (FIRST_CLASS, "mounts"),
}

CONTAINER_FIELDS = ("launch_params", "environment_names", "mounts")

# The environment variable each registered parameter owns, for the recipe's env names.
ENVIRONMENT_OF = {
    "VLLM_ALLOW_LONG_MAX_MODEL_LEN": "vllm.allow_long_max_model_len",
    "VLLM_FLASHINFER_ALLREDUCE_BACKEND": "vllm.flashinfer_allreduce_backend",
    "VLLM_NVFP4_GEMM_BACKEND": "vllm.nvfp4_gemm_backend",
    "VLLM_USE_FLASHINFER_MOE_FP4": "vllm.use_flashinfer_moe_fp4",
}


def recipe_inputs():
    """Every leaf input the recipe states, flattened to the keys DISPOSITION is written in."""
    descriptor = nemotron_vendor_launch_descriptor()
    names = [key for key in descriptor if key not in CONTAINER_FIELDS]
    names += [f"launch_params.{key}" for key in descriptor["launch_params"]]
    names += [f"environment_names.{name}" for name in descriptor["environment_names"]]
    names += [f"mounts.{path}" for path in descriptor["mounts"]]
    return sorted(names)


def resolves(block, path):
    node = block
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


class TestEveryRecipeInputIsDisposed:
    def test_no_recipe_input_is_unclassified(self):
        assert sorted(DISPOSITION) == recipe_inputs()

    def test_the_disposition_names_no_input_the_recipe_does_not_state(self):
        assert not set(DISPOSITION) - set(recipe_inputs())

    @pytest.mark.parametrize("name", sorted(DISPOSITION))
    def test_every_disposition_names_a_known_home(self, name):
        kind, _detail = DISPOSITION[name]
        assert kind in (
            FIRST_CLASS,
            PARSER_CONFIG,
            PARAMETER,
            RAW_ENVIRONMENT,
            ARTIFACT_BINDING,
            DEPLOYMENT_LOCAL,
        )

    def test_nothing_remains_unhomed(self):
        """The AP-5b1 headline: no recipe input is left without a contract slot."""
        assert not [name for name, (kind, _) in DISPOSITION.items() if kind is None]


class TestEachClaimedHomeExists:
    @pytest.mark.parametrize(
        "name,path",
        sorted((n, d) for n, (k, d) in DISPOSITION.items() if k in (FIRST_CLASS, PARSER_CONFIG)),
    )
    def test_a_configuration_path_resolves_in_a_real_technical_config(self, name, path):
        assert resolves(technical_config(), path), name

    @pytest.mark.parametrize(
        "name,key", sorted((n, d) for n, (k, d) in DISPOSITION.items() if k == PARAMETER)
    )
    def test_a_parameter_key_is_a_registered_free_parameter(self, name, key):
        assert targets.require_free_profile_parameter(key).key == key

    @pytest.mark.parametrize("variable,key", sorted(ENVIRONMENT_OF.items()))
    def test_an_environment_parameter_owns_the_recipes_variable(self, variable, key):
        assert targets.environment_owner(variable) == key
        assert targets.definition(key).render_target == "ENVIRONMENT"

    @pytest.mark.parametrize(
        "name,field", sorted((n, d) for n, (k, d) in DISPOSITION.items() if k == RAW_ENVIRONMENT)
    )
    def test_a_raw_variable_is_admitted_in_exactly_that_field(self, name, field):
        variable = name.split(".", 1)[1]
        assert variable in pf.RAW_ENVIRONMENT_ADMISSION[field], name
        elsewhere = [f for f in pf.ENVIRONMENT_RAW_FIELDS if variable in pf.RAW_ENVIRONMENT_ADMISSION[f]]
        assert elsewhere == [field]

    @pytest.mark.parametrize(
        "name,path", sorted((n, d) for n, (k, d) in DISPOSITION.items() if k == DEPLOYMENT_LOCAL)
    )
    def test_a_deployment_local_path_resolves_in_a_resolved_launch(self, name, path):
        assert resolves(resolved_launch(), path), name

    @pytest.mark.parametrize(
        "name,path",
        sorted((n, d) for n, (k, d) in DISPOSITION.items() if k == ARTIFACT_BINDING),
    )
    def test_an_artifact_binding_pins_the_bytes_and_the_placement(self, name, path):
        """No longer deferred: the plugin's ref, digest and container target are all stated."""
        config = plugin_config()
        assert resolves(config, path), name
        binding = config["artifact_bindings"][0]
        assert binding["container_target"] == PLUGIN_TARGET
        assert binding["content_sha256"].startswith("sha256:")


class TestTheHomesAreDistinct:
    def test_no_input_is_both_a_parameter_and_a_first_class_field(self):
        parameters = {d for k, d in DISPOSITION.values() if k == PARAMETER}
        first_class = {d for k, d in DISPOSITION.values() if k == FIRST_CLASS}
        assert not parameters & first_class

    def test_no_registered_parameter_duplicates_a_first_class_field(self):
        for key in {d for k, d in DISPOSITION.values() if k == PARAMETER}:
            assert targets.definition(key).semantic_role is None, key

    def test_no_deployment_local_path_is_a_technical_config_field(self):
        for path in {d for k, d in DISPOSITION.values() if k == DEPLOYMENT_LOCAL}:
            assert not resolves(technical_config(), path), path

    def test_every_deployment_local_root_is_a_resolved_launch_field(self):
        for path in {d for k, d in DISPOSITION.values() if k == DEPLOYMENT_LOCAL}:
            assert path.split(".")[0] in rl.RESOLVED_LAUNCH_FIELDS, path


class TestThePluginChainIsClosedEndToEnd:
    """The recipe's one artifact, followed from the parser axis to the resolved placement."""

    def test_the_axis_names_the_binding_that_names_the_bytes(self):
        config = plugin_config()
        axis = config["parser_config"]["reasoning_parser"]
        assert axis["mode"] == "PLUGIN"
        assert axis["plugin_artifact_ref"] == NEMOTRON_PLUGIN
        bound = ab.bindings_by_ref(config["artifact_bindings"])
        assert set(bound) == {NEMOTRON_PLUGIN}
        assert bound[NEMOTRON_PLUGIN]["container_target"] == PLUGIN_TARGET

    def test_the_chain_reaches_exactly_one_resolved_binding(self):
        descriptor, record = plugin_launch()
        assert rl.validate_resolved_launch(descriptor, record) is descriptor
        assert len(descriptor["resolved_artifact_bindings"]) == 1
        assert descriptor["resolved_artifact_bindings"][0]["artifact_ref"] == NEMOTRON_PLUGIN

    def test_the_plugin_is_not_also_an_ordinary_mount(self):
        descriptor, _record = plugin_launch()
        assert PLUGIN_TARGET not in {mount["target"] for mount in descriptor["mounts"]}
        assert PLUGIN_TARGET not in {
            mount["target"] for mount in plugin_config()["mounts"]
        }

    def test_no_recipe_input_is_deferred_to_a_later_slice(self):
        """Requirement 9: the disposition carries no deferral kind at all."""
        assert not [name for name in DISPOSITION if "AP5" in DISPOSITION[name][0]]


class TestValuesAreSourceOwnedNotOnlyNames:
    """Disposing a name is half the job; a fixture that substitutes its value is still
    unrepresentative, so the values are checked against the same source."""

    def test_every_semantic_environment_leaf_has_a_source_owned_value(self):
        values = nemotron_vendor_environment_values()
        semantic = [
            name.split(".", 1)[1]
            for name, (kind, _detail) in DISPOSITION.items()
            if name.startswith("environment_names.") and kind == PARAMETER
        ]
        assert sorted(values) == sorted(semantic)

    def test_the_value_table_names_no_variable_the_recipe_omits(self):
        recipe = nemotron_vendor_launch_descriptor()
        assert set(nemotron_vendor_environment_values()) <= set(recipe["environment_names"])

    def test_the_catalog_fixture_carries_every_source_environment_value(self):
        parameters = mc.build("vllm_plugin")["profile"]["technical_config"]["parameters"]
        for name, value in nemotron_vendor_environment_values().items():
            owner = targets.environment_owner(name)
            assert parameters[owner] == {"mode": "EXPLICIT", "value": value}, name

    def test_every_launch_param_disposed_as_a_parameter_carries_its_recipe_value(self):
        recipe = nemotron_vendor_launch_descriptor()
        parameters = mc.build("vllm_plugin")["profile"]["technical_config"]["parameters"]
        checked = 0
        for name, (kind, key) in DISPOSITION.items():
            if not name.startswith("launch_params.") or kind != PARAMETER:
                continue
            leaf = name.split(".", 1)[1]
            assert parameters[key] == {
                "mode": "EXPLICIT",
                "value": recipe["launch_params"][leaf],
            }, name
            checked += 1
        assert checked == 9

    def test_no_recipe_leaf_is_omitted_or_defaulted_away(self):
        """Requirement 6: nothing survives as RUNTIME_DEFAULT standing in for a real value."""
        parameters = mc.build("vllm_plugin")["profile"]["technical_config"]["parameters"]
        defaulted = sorted(k for k, v in parameters.items() if v["mode"] == "RUNTIME_DEFAULT")
        assert defaulted == []

    def test_the_elevated_memory_fraction_is_represented_not_noted(self):
        recipe = nemotron_vendor_launch_descriptor()
        entry = mc.build("vllm_plugin")
        parameters = entry["profile"]["technical_config"]["parameters"]
        assert parameters["vllm.gpu_memory_utilization"] == {
            "mode": "EXPLICIT",
            "value": recipe["launch_params"]["gpu_memory_utilization"],
        }
        assert "elevated_memory_fraction_not_represented" not in entry["expected_facts"]
