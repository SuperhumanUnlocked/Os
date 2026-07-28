# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Target Definition Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.TargetTests"
# FilePath: "tests/e3/test_target_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the Target Definition registry: key grammar, alias refusal,
#   registry immutability, value contracts and profile-destination gating.
# Version: "0.1.0"
# DocID: "1949895ce3cb002882e2af66e3bc716ed7aac168a5bdb9af651304fd3e992cff"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.Targets"]
# DependsOn: ["pip:pytest"]
# ---

import pytest

from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.targets import TargetContractError, TargetDefinition

REGISTERED_KEYS = (
    "vllm.gpu_memory_utilization",
    "vllm.max_model_len",
    "vllm.max_num_batched_tokens",
    "vllm.quantization",
    "vllm.async_scheduling",
    "vllm.dtype",
    "vllm.kv_cache_dtype",
    "vllm.max_num_seqs",
    "vllm.enable_chunked_prefill",
    "vllm.mamba_ssm_cache_dtype",
    "vllm.speculative_config",
    "vllm.limit_mm_per_prompt",
    "vllm.trust_remote_code",
    "vllm.nvfp4_gemm_backend",
    "vllm.use_flashinfer_moe_fp4",
    "vllm.flashinfer_allreduce_backend",
    "vllm.allow_long_max_model_len",
    "vllm.use_v2_model_runner",
    "trtllm.kv_cache_free_gpu_memory_fraction",
    "trtllm.max_seq_len",
    "sglang.mem_fraction_static",
    "sglang.context_length",
    "runtime.support_status",
    "runtime.known_issue",
    "runtime.quantization_detection",
    "model.lineage",
    "model.quantization_algorithm",
    "model_config.quant_algo",
    "tool_call.carried_by",
    "runtime.parser_activation",
    "runtime.reasoning_parser_activation",
    "runtime.tool_call_parser_activation",
    "runtime.backend_activation",
)

# The keys AP-3 sealed. Appending is allowed; losing one would orphan sealed v1 records.
AP3_KEYS = tuple(
    key
    for key in REGISTERED_KEYS
    if key
    not in {
        "vllm.async_scheduling",
        "vllm.dtype",
        "vllm.kv_cache_dtype",
        "vllm.max_num_seqs",
        "vllm.enable_chunked_prefill",
        "vllm.mamba_ssm_cache_dtype",
        "vllm.speculative_config",
        "vllm.limit_mm_per_prompt",
        "vllm.trust_remote_code",
        "vllm.nvfp4_gemm_backend",
        "vllm.use_flashinfer_moe_fp4",
        "vllm.flashinfer_allreduce_backend",
        "vllm.allow_long_max_model_len",
        "vllm.use_v2_model_runner",
        "runtime.reasoning_parser_activation",
        "runtime.tool_call_parser_activation",
    }
)


class TestTheRegistry:
    @pytest.mark.parametrize("key", REGISTERED_KEYS)
    def test_every_registered_target_is_defined(self, key):
        assert targets.definition(key).key == key

    def test_the_registry_holds_exactly_the_registered_set(self):
        assert set(targets.keys()) == set(REGISTERED_KEYS)

    @pytest.mark.parametrize("key", AP3_KEYS)
    def test_no_ap3_key_was_renamed_or_removed(self, key):
        assert targets.is_registered(key)

    def test_definitions_are_immutable(self):
        found = targets.definition("vllm.max_model_len")
        with pytest.raises(Exception):
            found.key = "vllm.other"

    def test_lookup_is_pure_and_returns_the_same_object(self):
        assert targets.definition("model.lineage") is targets.definition("model.lineage")

    def test_an_unknown_but_well_formed_key_is_rejected(self):
        with pytest.raises(TargetContractError, match="unknown target key"):
            targets.definition("vllm.not_a_real_flag")


class TestKeyGrammar:
    @pytest.mark.parametrize(
        "bad",
        [
            "vllm",                      # no namespace separator
            "vllm.max.model.len",        # more than one dot
            "VLLM.max_model_len",        # uppercase namespace
            "vllm.MaxModelLen",          # uppercase name
            "vllm.",                     # empty name
            ".max_model_len",            # empty namespace
            "vllm max_model_len",        # whitespace
            "1vllm.max_model_len",       # namespace must start with a letter
            "vllm.-max",                 # name must start with a letter
            "vllm.max-model-len",        # dashes are not the native spelling
        ],
    )
    def test_a_malformed_key_is_rejected(self, bad):
        with pytest.raises(TargetContractError, match="lowercase <namespace>.<name>"):
            targets.validate_key(bad)

    def test_a_non_string_key_is_rejected(self):
        with pytest.raises(TargetContractError, match="must be str"):
            targets.validate_key(7)

    @pytest.mark.parametrize("key", REGISTERED_KEYS)
    def test_every_initial_key_satisfies_the_grammar(self, key):
        assert targets.validate_key(key) == key


class TestAliasRejection:
    @pytest.mark.parametrize("alias,canonical", sorted(targets.REJECTED_ALIASES.items()))
    def test_an_alias_is_rejected_and_names_the_canonical_key(self, alias, canonical):
        with pytest.raises(TargetContractError, match="rejected alias") as exc:
            targets.validate_key(alias)
        assert canonical in str(exc.value)

    def test_gmu_is_rejected(self):
        with pytest.raises(TargetContractError, match="rejected alias"):
            targets.validate_key("gmu")

    def test_an_alias_never_resolves_to_its_canonical_definition(self):
        with pytest.raises(TargetContractError):
            targets.definition("vllm.gmu")

    def test_every_rejected_alias_points_at_a_registered_key(self):
        for canonical in targets.REJECTED_ALIASES.values():
            assert targets.is_registered(canonical), canonical

    def test_no_alias_is_itself_registered(self):
        assert not set(targets.REJECTED_ALIASES) & set(targets.keys())


class TestDuplicateAndConflictingDefinitions:
    def test_the_same_key_twice_is_rejected(self):
        one = targets.definition("vllm.quantization")
        with pytest.raises(TargetContractError, match="duplicate target key"):
            targets._build_registry((one, one))

    def test_a_conflicting_redefinition_is_rejected(self):
        one = targets.definition("vllm.quantization")
        conflicting = TargetDefinition(
            "vllm.quantization", "MODEL_CONFIG", "quantization", None, "EVIDENCE_ONLY", "STRUCTURED"
        )
        with pytest.raises(TargetContractError, match="conflicting definition"):
            targets._build_registry((one, conflicting))

    def test_the_live_registry_has_no_duplicates(self):
        assert len(targets.definitions()) == len(set(targets.keys()))


class TestFirstClassMapping:
    @pytest.mark.parametrize(
        "key", ["vllm.max_model_len", "trtllm.max_seq_len", "sglang.context_length"]
    )
    def test_a_native_context_key_maps_to_the_first_class_field(self, key):
        found = targets.definition(key)
        assert found.semantic_role == "context_cap"
        assert found.profile_destination == "FIRST_CLASS_FIELD"
        assert found.first_class_field == "technical_config.context_cap"

    def test_the_three_native_context_keys_agree_on_one_destination(self):
        fields = {
            targets.first_class_field(k)
            for k in ("vllm.max_model_len", "trtllm.max_seq_len", "sglang.context_length")
        }
        assert fields == {"technical_config.context_cap"}

    def test_native_names_stay_runtime_exact(self):
        assert targets.definition("vllm.max_model_len").native_name == "max_model_len"
        assert targets.definition("trtllm.max_seq_len").native_name == "max_seq_len"
        assert targets.definition("sglang.context_length").native_name == "context_length"

    @pytest.mark.parametrize(
        "key", ["vllm.max_model_len", "trtllm.max_seq_len", "sglang.context_length"]
    )
    def test_a_first_class_target_may_not_be_a_free_profile_parameter(self, key):
        with pytest.raises(TargetContractError, match="may not also be a free profile parameter"):
            targets.require_free_profile_parameter(key)

    @pytest.mark.parametrize(
        "key",
        [
            "vllm.gpu_memory_utilization",
            "vllm.max_num_batched_tokens",
            "vllm.quantization",
            "trtllm.kv_cache_free_gpu_memory_fraction",
            "sglang.mem_fraction_static",
        ],
    )
    def test_a_plain_runtime_parameter_is_a_free_profile_parameter(self, key):
        assert targets.require_free_profile_parameter(key).profile_destination == "RUNTIME_PARAMETER"

    @pytest.mark.parametrize(
        "key",
        [
            "runtime.known_issue",
            "model.lineage",
            "runtime.quantization_detection",
            "runtime.support_status",
            "model.quantization_algorithm",
            "model_config.quant_algo",
            "tool_call.carried_by",
            "runtime.parser_activation",
            "runtime.backend_activation",
        ],
    )
    def test_an_evidence_only_target_is_not_a_free_profile_parameter(self, key):
        with pytest.raises(TargetContractError, match="only RUNTIME_PARAMETER targets"):
            targets.require_free_profile_parameter(key)

    def test_all_three_destination_classes_are_covered_by_the_gate(self):
        passed, refused = set(), set()
        for found in targets.definitions():
            try:
                targets.require_free_profile_parameter(found.key)
                passed.add(found.profile_destination)
            except TargetContractError:
                refused.add(found.profile_destination)
        assert passed == {"RUNTIME_PARAMETER"}
        assert refused == {"FIRST_CLASS_FIELD", "EVIDENCE_ONLY"}

    def test_a_non_first_class_target_has_no_field(self):
        assert targets.first_class_field("vllm.gpu_memory_utilization") is None

    def test_role_and_destination_cannot_be_set_apart(self):
        with pytest.raises(TargetContractError, match="must be set together"):
            TargetDefinition("vllm.probe", "RUNTIME_PARAMETER", "probe", "context_cap", "RUNTIME_PARAMETER", "POSITIVE_INT")
        with pytest.raises(TargetContractError, match="must be set together"):
            TargetDefinition("vllm.probe", "RUNTIME_PARAMETER", "probe", None, "FIRST_CLASS_FIELD", "POSITIVE_INT")

    def test_every_first_class_role_names_a_technical_config_path(self):
        for role, path in targets.FIRST_CLASS_FIELDS.items():
            assert path.startswith("technical_config."), role

    def test_the_registry_agrees_with_itself_on_the_biconditional(self):
        for found in targets.definitions():
            assert (found.semantic_role is not None) == (
                found.profile_destination == "FIRST_CLASS_FIELD"
            ), found.key


class TestQuantizationDimensionsStaySeparate:
    DIMENSIONS = (
        "vllm.quantization",
        "model_config.quant_algo",
        "runtime.quantization_detection",
        "model.quantization_algorithm",
    )

    def test_each_quantization_dimension_is_its_own_target(self):
        found = [targets.definition(k) for k in self.DIMENSIONS]
        assert len({d.key for d in found}) == len(self.DIMENSIONS)

    def test_the_requested_flag_is_a_runtime_parameter(self):
        found = targets.definition("vllm.quantization")
        assert found.kind == "RUNTIME_PARAMETER"
        assert found.profile_destination == "RUNTIME_PARAMETER"

    def test_the_model_config_declaration_is_evidence_only(self):
        found = targets.definition("model_config.quant_algo")
        assert found.kind == "MODEL_CONFIG"
        assert found.profile_destination == "EVIDENCE_ONLY"
        assert found.native_name == "quant_algo"

    def test_the_observed_detection_is_a_behavior(self):
        assert targets.definition("runtime.quantization_detection").kind == "BEHAVIOR"

    def test_the_observed_detection_is_list_shaped(self):
        # A runtime may detect more than one format; a scalar would silently drop all but one.
        found = targets.definition("runtime.quantization_detection")
        assert found.value_contract == "IDENTIFIER_SET"
        assert found.is_list_valued

    def test_detection_does_not_share_a_value_contract_with_the_scalar_dimensions(self):
        detection = targets.definition("runtime.quantization_detection").value_contract
        for key in ("vllm.quantization", "model_config.quant_algo", "model.quantization_algorithm"):
            assert targets.definition(key).value_contract == "IDENTIFIER"
            assert targets.definition(key).value_contract != detection
            assert not targets.definition(key).is_list_valued

    def test_a_mixed_detection_cannot_collapse_onto_a_scalar_target(self):
        scalars = {
            k for k in targets.keys()
            if targets.definition(k).value_contract == "IDENTIFIER"
        }
        assert "runtime.quantization_detection" not in scalars
        assert targets.definition("runtime.quantization_detection").is_list_valued

    def test_the_subject_identity_dimension_is_not_a_target(self):
        # quantization_build belongs to subject identity, not to the target registry.
        assert not targets.is_registered("model.quantization_build")
        assert not targets.is_registered("subject.quantization_build")

    def test_the_expectation_dimension_is_not_a_target(self):
        # validation_expectations.quantization is a profile contract, not an evidence target.
        assert not targets.is_registered("validation_expectations.quantization")

    def test_no_two_quantization_dimensions_share_a_native_name(self):
        native = [targets.definition(k).native_name for k in self.DIMENSIONS]
        present = [n for n in native if n is not None]
        assert len(present) == len(set(present))


class TestDefinitionFieldContracts:
    def test_an_unknown_kind_is_rejected(self):
        with pytest.raises(TargetContractError, match="kind must be one of"):
            TargetDefinition("vllm.probe", "GUESS", "probe", None, "RUNTIME_PARAMETER", "FRACTION")

    def test_an_unknown_destination_is_rejected(self):
        with pytest.raises(TargetContractError, match="profile_destination must be one of"):
            TargetDefinition("vllm.probe", "RUNTIME_PARAMETER", "probe", None, "PROFILE", "FRACTION")

    def test_an_unknown_value_contract_is_rejected(self):
        with pytest.raises(TargetContractError, match="value_contract must be one of"):
            TargetDefinition("vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "NUMBER")

    def test_an_unknown_semantic_role_is_rejected(self):
        with pytest.raises(TargetContractError, match="semantic_role must be one of"):
            TargetDefinition("vllm.probe", "RUNTIME_PARAMETER", "probe", "kv_budget", "FIRST_CLASS_FIELD", "FRACTION")

    def test_a_runtime_parameter_must_carry_its_native_name(self):
        with pytest.raises(TargetContractError, match="either a native flag name or"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "FRACTION",
                render_target="ARGV",
            )

    def test_a_native_name_must_match_the_key(self):
        with pytest.raises(TargetContractError, match="must be the key's own name part"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "gmu", None, "RUNTIME_PARAMETER", "FRACTION",
                render_target="ARGV",
            )


class TestRenderTargetContracts:
    def test_the_three_render_surfaces_are_closed(self):
        assert targets.RENDER_TARGETS == ("ARGV", "ENVIRONMENT", "GENERATED_ARTIFACT")

    def test_a_free_parameter_without_a_render_target_is_rejected(self):
        with pytest.raises(TargetContractError, match="render_target and RUNTIME_PARAMETER"):
            TargetDefinition("vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION")

    def test_an_evidence_only_target_may_not_carry_a_render_target(self):
        with pytest.raises(TargetContractError, match="render_target and RUNTIME_PARAMETER"):
            TargetDefinition(
                "runtime.probe", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER",
                render_target="ARGV",
            )

    def test_an_unknown_render_target_is_rejected(self):
        with pytest.raises(TargetContractError, match="render_target must be one of"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION",
                render_target="STDIN",
            )

    def test_an_environment_parameter_needs_a_variable_name(self):
        with pytest.raises(TargetContractError, match="environment_name is set exactly for"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target="ENVIRONMENT",
            )

    def test_an_argv_parameter_may_not_carry_a_variable_name(self):
        with pytest.raises(TargetContractError, match="environment_name is set exactly for"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target="ARGV", environment_name="VLLM_PROBE",
            )

    @pytest.mark.parametrize("name", ["vllm_probe", "1PROBE", "HAS-DASH", "HAS SPACE", ""])
    def test_a_malformed_variable_name_is_rejected(self, name):
        with pytest.raises(TargetContractError, match="environment_name"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target="ENVIRONMENT", environment_name=name,
            )

    def test_an_environment_parameter_may_not_also_carry_a_flag_name(self):
        with pytest.raises(TargetContractError, match="either a native flag name or"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target="ENVIRONMENT", environment_name="VLLM_PROBE",
            )

    def test_two_parameters_may_not_claim_one_variable(self):
        pair = (
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target="ENVIRONMENT", environment_name="VLLM_PROBE",
            ),
            TargetDefinition(
                "vllm.other", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target="ENVIRONMENT", environment_name="VLLM_PROBE",
            ),
        )
        with pytest.raises(TargetContractError, match="is claimed by both"):
            targets._build_environment_owners(pair)

    def test_the_registered_variables_resolve_to_their_owners(self):
        for name in targets.environment_names():
            assert targets.definition(targets.environment_owner(name)).environment_name == name

    def test_an_unregistered_variable_has_no_owner(self):
        assert targets.environment_owner("HF_HOME") is None
        assert targets.environment_owner(7) is None

    @pytest.mark.parametrize("found", targets.definitions(), ids=lambda d: d.key)
    def test_every_definition_declares_a_closed_value_contract(self, found):
        assert found.value_contract in targets.VALUE_CONTRACTS

    def test_fractions_and_token_counts_do_not_share_a_value_contract(self):
        assert targets.definition("vllm.gpu_memory_utilization").value_contract == "FRACTION"
        assert targets.definition("vllm.max_model_len").value_contract == "POSITIVE_INT"

    def test_every_list_contract_is_a_declared_value_contract(self):
        assert set(targets.LIST_VALUE_CONTRACTS) <= set(targets.VALUE_CONTRACTS)


class TestTheRegistryIsImmutableAfterImport:
    def test_the_lookup_mapping_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            targets._REGISTRY["vllm.injected"] = targets.definition("vllm.quantization")
        assert not targets.is_registered("vllm.injected")

    def test_an_existing_definition_cannot_be_replaced_through_the_mapping(self):
        before = targets.definition("vllm.quantization")
        with pytest.raises(TypeError):
            targets._REGISTRY["vllm.quantization"] = TargetDefinition(
                "vllm.quantization", "MODEL_CONFIG", "quantization", None, "EVIDENCE_ONLY", "STRUCTURED"
            )
        assert targets.definition("vllm.quantization") is before

    def test_a_definition_cannot_be_deleted_through_the_mapping(self):
        with pytest.raises(TypeError):
            del targets._REGISTRY["vllm.max_model_len"]
        assert targets.is_registered("vllm.max_model_len")

    def test_first_class_fields_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            targets.FIRST_CLASS_FIELDS["context_cap"] = "technical_config.elsewhere"
        assert targets.first_class_field("vllm.max_model_len") == "technical_config.context_cap"

    def test_a_new_first_class_role_cannot_be_injected(self):
        with pytest.raises(TypeError):
            targets.FIRST_CLASS_FIELDS["kv_budget"] = "technical_config.kv_budget"
        assert "kv_budget" not in targets.SEMANTIC_ROLES

    def test_rejected_aliases_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            targets.REJECTED_ALIASES["gmu"] = "vllm.max_model_len"
        with pytest.raises(TargetContractError, match="vllm.gpu_memory_utilization"):
            targets.validate_key("gmu")

    def test_an_alias_cannot_be_removed_to_smuggle_it_through(self):
        with pytest.raises(TypeError):
            del targets.REJECTED_ALIASES["gmu"]
        with pytest.raises(TargetContractError, match="rejected alias"):
            targets.validate_key("gmu")

    def test_public_apis_still_return_tuples(self):
        assert isinstance(targets.keys(), tuple)
        assert isinstance(targets.definitions(), tuple)
        assert isinstance(targets.SEMANTIC_ROLES, tuple)
        assert isinstance(targets.VALUE_CONTRACTS, tuple)
