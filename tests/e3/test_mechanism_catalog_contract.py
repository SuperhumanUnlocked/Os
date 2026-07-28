# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Mechanism Class Catalog Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.MechanismCatalogTests"
# FilePath: "tests/e3/test_mechanism_catalog_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Proves the six approved Spark mechanism classes are representable: every Profile and
#   paired descriptor validates and reproduces both hashes, the classes separate where the
#   contract says they must, and no fixture claims runtime fitness or qualification.
# Version: "0.1.0"
# DocID: "c6a6478b0b00f3584357d8c959fa113b2589a5d1cb4d5ff79548f66a7b3a378d"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.MechanismCatalogTestSupport", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ArtifactBindingV1"]
# DependsOn: ["pip:pytest"]
# ---

import copy
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl

from . import mechanism_catalog_test_support as mc
from .test_prp_snapshots import (
    gemma_vendor_launch_descriptor,
    nemotron_vendor_environment_values,
    nemotron_vendor_launch_descriptor,
)

KEYS = mc.FIXTURE_KEYS
HISTORICAL = ("custom_container", "vllm_plugin")


def reseal(descriptor):
    descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(descriptor)
    return descriptor


class TestTheCatalogIsExact:
    def test_the_six_classes_are_the_approved_set(self):
        assert mc.FIXTURE_KEYS == (
            "custom_container",
            "gemma_text_only",
            "trt_autodeploy",
            "trt_standard",
            "vllm_plugin",
            "vllm_standard",
        )

    def test_the_catalog_holds_exactly_those_keys(self):
        assert sorted(mc.catalog()) == sorted(KEYS)

    @pytest.mark.parametrize("key", KEYS)
    def test_every_entry_exposes_the_exact_fields(self, key):
        assert sorted(mc.build(key)) == sorted(mc.ENTRY_FIELDS)

    @pytest.mark.parametrize("key", KEYS)
    def test_the_entry_names_itself(self, key):
        assert mc.build(key)["fixture_key"] == key

    def test_an_unknown_class_is_refused(self):
        with pytest.raises(KeyError, match="unknown mechanism class"):
            mc.build("sglang_standard")

    @pytest.mark.parametrize("key", KEYS)
    def test_every_basis_is_declared(self, key):
        assert mc.build(key)["basis"] in (mc.HISTORICAL_REPRODUCER, mc.CONTRACT_SYNTHETIC)

    @pytest.mark.parametrize("key", KEYS)
    def test_only_the_two_historical_classes_claim_a_reproducer(self, key):
        expected = mc.HISTORICAL_REPRODUCER if key in HISTORICAL else mc.CONTRACT_SYNTHETIC
        assert mc.build(key)["basis"] == expected

    def test_the_catalog_is_not_an_all_candidate_profile_set(self):
        """Six mechanism classes, not one profile per shortlist candidate."""
        assert len(KEYS) == 6


class TestBuildersAreFreshAndDeterministic:
    @pytest.mark.parametrize("key", KEYS)
    def test_repeat_builds_have_equal_content(self, key):
        assert mc.build(key) == mc.build(key)

    @pytest.mark.parametrize("key", KEYS)
    @pytest.mark.parametrize("half", ["profile", "resolved_launch", "expected_facts"])
    def test_repeat_builds_share_no_object(self, key, half):
        assert mc.build(key)[half] is not mc.build(key)[half]

    @pytest.mark.parametrize("key", KEYS)
    def test_mutating_one_build_does_not_reach_another(self, key):
        first = mc.build(key)
        first["profile"]["technical_config"]["parameters"]["injected"] = {"mode": "EXPLICIT"}
        first["resolved_launch"]["mounts"].append({"source_path": "/x", "target": "/y", "mode": "ro"})
        second = mc.build(key)
        assert "injected" not in second["profile"]["technical_config"]["parameters"]
        assert len(second["resolved_launch"]["mounts"]) == 1

    @pytest.mark.parametrize("key", KEYS)
    def test_the_catalog_returns_the_same_content_as_a_direct_build(self, key):
        assert mc.catalog()[key] == mc.build(key)


class TestEveryPairValidates:
    @pytest.mark.parametrize("key", KEYS)
    def test_the_profile_validates(self, key):
        entry = mc.build(key)
        record = entry["profile"]
        assert pf.validate_profile(record, entry["evidence_records"]) is record

    @pytest.mark.parametrize("key", KEYS)
    def test_the_descriptor_validates_against_its_profile(self, key):
        entry = mc.build(key)
        assert rl.validate_resolved_launch(entry["resolved_launch"], entry["profile"])

    @pytest.mark.parametrize("key", KEYS)
    def test_both_hashes_reproduce(self, key):
        entry = mc.build(key)
        record, descriptor = entry["profile"], entry["resolved_launch"]
        assert record["startup_profile_hash"] == pf.startup_profile_hash(record["technical_config"])
        assert record["profile_record_id"] == pf.compute_profile_record_id(record)
        assert descriptor["resolved_launch_hash"] == rl.compute_resolved_launch_hash(descriptor)

    @pytest.mark.parametrize("key", KEYS)
    def test_the_descriptor_carries_the_profiles_identities(self, key):
        entry = mc.build(key)
        for field in rl.BARE_ID_FIELDS:
            assert entry["resolved_launch"][field] == entry["profile"][field]

    @pytest.mark.parametrize("key", KEYS)
    def test_the_helper_validates_the_whole_entry(self, key):
        entry = mc.build(key)
        assert mc.validate(entry) is entry


class TestFactsMatchTheFixtures:
    @pytest.mark.parametrize("key", KEYS)
    def test_runtime_mode_and_backend_match(self, key):
        entry = mc.build(key)
        config, facts = entry["profile"]["technical_config"], entry["expected_facts"]
        assert config["runtime"]["family"] == facts["runtime_family"]
        assert config["runtime"]["launch_mode"] == facts["launch_mode"]
        assert config["execution_mode"] == facts["execution_mode"]
        assert config["backend"] == facts["backend"]

    @pytest.mark.parametrize("key", KEYS)
    def test_both_parser_axes_match(self, key):
        entry = mc.build(key)
        axes, facts = entry["profile"]["technical_config"]["parser_config"], entry["expected_facts"]
        assert axes[pc.REASONING_AXIS]["mode"] == facts["reasoning_mode"]
        assert axes[pc.TOOL_CALL_AXIS]["mode"] == facts["tool_call_mode"]
        assert axes[pc.TOOL_CALL_AXIS][pc.TOOL_CHOICE_FIELD] == facts["automatic_tool_choice"]

    @pytest.mark.parametrize("key", KEYS)
    def test_artifact_binding_roles_match(self, key):
        entry = mc.build(key)
        roles = tuple(e["artifact_role"] for e in entry["profile"]["technical_config"]["artifact_bindings"])
        assert roles == entry["expected_facts"]["artifact_binding_roles"]

    @pytest.mark.parametrize("key", KEYS)
    def test_generated_artifact_roles_match_on_both_sides(self, key):
        entry = mc.build(key)
        declared = tuple(
            e["artifact_role"] for e in entry["profile"]["technical_config"]["generated_artifact_inputs"]
        )
        rendered = tuple(e["artifact_role"] for e in entry["resolved_launch"]["generated_artifact_refs"])
        assert declared == entry["expected_facts"]["generated_artifact_roles"]
        assert rendered == entry["expected_facts"]["generated_artifact_roles"]

    @pytest.mark.parametrize("key", KEYS)
    def test_the_profile_variant_matches(self, key):
        entry = mc.build(key)
        assert entry["profile"]["profile_scope"]["profile_variant"] == entry["expected_facts"]["profile_variant"]

    @pytest.mark.parametrize("key", KEYS)
    def test_image_tag_and_dual_identity_match(self, key):
        entry = mc.build(key)
        identity, facts = entry["resolved_launch"]["runtime_identity"], entry["expected_facts"]
        assert identity["image_tag"] == facts["image_tag"]
        assert (identity["trt_dual_identity"] is not None) == facts["trt_dual_identity"]

    @pytest.mark.parametrize("key", KEYS)
    def test_the_readiness_path_matches(self, key):
        entry = mc.build(key)
        assert entry["profile"]["readiness_policy"]["path"] == entry["expected_facts"]["readiness_path"]


class TestTheStandardVllmClass:
    KEY = "vllm_standard"

    def test_it_carries_both_render_surfaces(self):
        facts = mc.build(self.KEY)["expected_facts"]
        parameters = mc.build(self.KEY)["profile"]["technical_config"]["parameters"]
        for key in facts["argv_parameters"]:
            assert pf.targets.definition(key).render_target == "ARGV"
            assert key in parameters
        for key in facts["environment_parameters"]:
            assert pf.targets.definition(key).render_target == "ENVIRONMENT"
            assert key in parameters

    def test_it_binds_no_artifact_and_generates_none(self):
        config = mc.build(self.KEY)["profile"]["technical_config"]
        assert config["artifact_bindings"] == []
        assert config["generated_artifact_inputs"] == []

    def test_it_states_an_api_identity_and_an_endpoint(self):
        descriptor = mc.build(self.KEY)["resolved_launch"]
        assert descriptor["derived_api_identity"]["served_model_name"].startswith("gate-")
        assert descriptor["endpoint"].startswith("http")


class TestThePluginClassClosesItsChain:
    KEY = "vllm_plugin"

    def test_it_reproduces_the_repository_recipe_rather_than_restating_it(self):
        recipe = nemotron_vendor_launch_descriptor()
        config = mc.build(self.KEY)["profile"]["technical_config"]
        assert config["runtime"]["image_digest"] == recipe["runtime_image_digest"]
        assert config["context_cap"] == recipe["context_cap"]
        assert recipe["model_path"] in config["model_binding"]["artifact_identity"]
        assert recipe["model_revision"] in config["model_binding"]["artifact_identity"]

    def test_the_reasoning_plugin_reaches_a_resolved_binding(self):
        entry = mc.build(self.KEY)
        config, descriptor = entry["profile"]["technical_config"], entry["resolved_launch"]
        ref = config["parser_config"][pc.REASONING_AXIS]["plugin_artifact_ref"]
        bound = ab.bindings_by_ref(config["artifact_bindings"])
        assert set(bound) == {ref}
        resolved = descriptor["resolved_artifact_bindings"]
        assert [e["artifact_ref"] for e in resolved] == [ref]
        assert resolved[0]["container_target"] == bound[ref]["container_target"]
        assert resolved[0]["content_sha256"] == bound[ref]["content_sha256"]

    def test_the_tool_parser_is_structured_configuration_not_an_artifact(self):
        recipe = nemotron_vendor_launch_descriptor()
        axis = mc.build(self.KEY)["profile"]["technical_config"]["parser_config"][pc.TOOL_CALL_AXIS]
        assert axis["mode"] == pc.MODE_BUILTIN
        assert axis["parser_id"] == recipe["launch_params"]["tool_call_parser"]
        assert axis["plugin_artifact_ref"] is None
        assert axis[pc.TOOL_CHOICE_FIELD] == pc.TOOL_CHOICE_ENABLED

    def test_the_plugin_is_pinned_where_the_recipe_mounts_it(self):
        recipe = nemotron_vendor_launch_descriptor()
        config = mc.build(self.KEY)["profile"]["technical_config"]
        assert config["artifact_bindings"][0]["container_target"] == recipe["mounts"][0]

    def test_the_recipes_semantic_variables_are_parameters_not_raw_entries(self):
        recipe = nemotron_vendor_launch_descriptor()
        config = mc.build(self.KEY)["profile"]["technical_config"]
        semantic = [name for name in recipe["environment_names"] if name.startswith("VLLM_")]
        for name in semantic:
            owner = pf.targets.environment_owner(name)
            assert owner is not None, name
            assert owner in config["parameters"], name

    def test_every_environment_value_equals_the_repository_reproducer(self):
        source = nemotron_vendor_environment_values()
        parameters = mc.build(self.KEY)["profile"]["technical_config"]["parameters"]
        assert len(source) == 4
        for name, value in source.items():
            owner = pf.targets.environment_owner(name)
            assert parameters[owner] == {"mode": "EXPLICIT", "value": value}, name

    @pytest.mark.parametrize(
        "name,substituted",
        [
            ("VLLM_FLASHINFER_ALLREDUCE_BACKEND", "nccl"),
            ("VLLM_USE_FLASHINFER_MOE_FP4", True),
        ],
    )
    def test_the_earlier_substitutions_no_longer_hold(self, name, substituted):
        """The two values the fixture used to invent; each must now differ from the source."""
        source = nemotron_vendor_environment_values()
        assert source[name] != substituted
        owner = pf.targets.environment_owner(name)
        parameters = mc.build(self.KEY)["profile"]["technical_config"]["parameters"]
        assert parameters[owner]["value"] != substituted

    def test_the_values_are_owned_by_the_reproducer_not_the_catalog(self):
        """One table: the catalog reads it, it does not keep a copy."""
        source = pathlib.Path(mc.__file__).read_text(encoding="utf-8")
        assert "nemotron_vendor_environment_values()" in source
        for spelling in ("VLLM_FLASHINFER_ALLREDUCE_BACKEND", "VLLM_USE_FLASHINFER_MOE_FP4"):
            assert spelling not in source

    def test_the_explicit_memory_fraction_is_the_recipe_value(self):
        recipe = nemotron_vendor_launch_descriptor()
        parameters = mc.build(self.KEY)["profile"]["technical_config"]["parameters"]
        assert parameters["vllm.gpu_memory_utilization"] == {
            "mode": "EXPLICIT",
            "value": recipe["launch_params"]["gpu_memory_utilization"],
        }
        assert recipe["launch_params"]["gpu_memory_utilization"] > pf.MEMORY_TIERS["regular_max"]

    def test_the_elevated_value_carries_a_freeze_watch_and_its_record(self):
        entry = mc.build(self.KEY)
        watch = entry["profile"]["risk_controls"]["uma_freeze_watch"]
        assert watch["enabled"] is True
        assert watch["monitored_target_key"] == "vllm.gpu_memory_utilization"
        referenced = entry["profile"]["decision_map"]["parameters.vllm.gpu_memory_utilization"]
        assert referenced["evidence_record_ids"] == [entry["evidence_records"][0]["record_id"]]
        assert pf.validate_profile(entry["profile"], entry["evidence_records"])

    def test_the_supporting_evidence_is_labelled_synthetic(self):
        entry = mc.build(self.KEY)
        assert entry["expected_facts"]["supporting_evidence_basis"] == mc.FIXTURE_AUTHORIZATION
        assert len(entry["evidence_records"]) == 1

    def test_the_evidence_applies_to_the_exact_subject_platform_and_version(self):
        record = mc.build(self.KEY)["evidence_records"][0]
        recipe = nemotron_vendor_launch_descriptor()
        assert record["target_key"] == "vllm.gpu_memory_utilization"
        assert record["claim"]["value"] == recipe["launch_params"]["gpu_memory_utilization"]
        assert record["applicability"]["platform"]["device_class"] == "dgx_spark"
        assert record["applicability"]["runtime"]["version"]["scope"] == "EXACT"
        assert record["applicability"]["subject"]["artifact_identity"] == mc.NEMOTRON_IDENTITY

    def test_without_the_evidence_the_profile_refuses(self):
        entry = mc.build(self.KEY)
        with pytest.raises(pf.ProfileContractError, match="references unknown record"):
            pf.validate_profile(entry["profile"], [])

    @pytest.mark.parametrize(
        "change",
        [
            {"claim": {"kind": "RECOMMENDATION", "value": 0.8}},
            {"applicability": mc.applicability(artifact=mc.NEMOTRON_IDENTITY, device_class="proart_p16")},
            {"applicability": mc.applicability(artifact=mc.NEMOTRON_IDENTITY, version={"scope": "UNSPECIFIED"})},
        ],
        ids=["wrong_value", "wrong_platform", "unspecified_version"],
    )
    def test_a_non_qualifying_record_refuses(self, change):
        entry = mc.build(self.KEY)
        broken = mc.source_record(
            target_key="vllm.gpu_memory_utilization",
            excerpt="--gpu-memory-utilization 0.90",
            source_class="vendor_playbook",
            claim=change.get("claim", {"kind": "RECOMMENDATION", "value": 0.9}),
            applicability=change.get("applicability", mc.applicability(artifact=mc.NEMOTRON_IDENTITY)),
        )
        record = copy.deepcopy(entry["profile"])
        record["decision_map"]["parameters.vllm.gpu_memory_utilization"]["evidence_record_ids"] = [
            broken["record_id"]
        ]
        record["profile_record_id"] = pf.compute_profile_record_id(record)
        with pytest.raises(pf.ProfileContractError):
            pf.validate_profile(record, [broken])

    def test_without_the_freeze_watch_the_profile_refuses(self):
        entry = mc.build(self.KEY)
        record = copy.deepcopy(entry["profile"])
        record["risk_controls"] = {}
        record["profile_record_id"] = pf.compute_profile_record_id(record)
        with pytest.raises(pf.ProfileContractError, match="requires risk_controls.uma_freeze_watch"):
            pf.validate_profile(record, entry["evidence_records"])


class TestTheCustomContainerClass:
    KEY = "custom_container"

    def test_it_reproduces_the_p3c_image_identity(self):
        recipe = gemma_vendor_launch_descriptor()
        entry = mc.build(self.KEY)
        assert entry["resolved_launch"]["runtime_identity"]["image_tag"] == recipe["runtime_image_tag"]
        assert (
            entry["profile"]["technical_config"]["runtime"]["image_digest"]
            == recipe["runtime_image_digest"]
        )

    def test_its_image_identity_differs_from_standard_vllm(self):
        custom = mc.build(self.KEY)
        standard = mc.build("vllm_standard")
        assert (
            custom["profile"]["technical_config"]["runtime"]["image_digest"]
            != standard["profile"]["technical_config"]["runtime"]["image_digest"]
        )
        assert (
            custom["resolved_launch"]["runtime_identity"]["image_tag"]
            != standard["resolved_launch"]["runtime_identity"]["image_tag"]
        )

    def test_its_launch_mode_token_is_distinct(self):
        custom = mc.build(self.KEY)["profile"]["technical_config"]["runtime"]["launch_mode"]
        standard = mc.build("vllm_standard")["profile"]["technical_config"]["runtime"]["launch_mode"]
        assert custom != standard

    def test_it_stays_a_vllm_family_profile(self):
        """A non-vendor image is a different launch mechanism, not a different runtime family."""
        assert mc.build(self.KEY)["profile"]["technical_config"]["runtime"]["family"] == "vllm"

    def test_it_claims_nothing_about_other_images(self):
        facts = mc.build(self.KEY)["expected_facts"]
        assert facts["image_digest"] == gemma_vendor_launch_descriptor()["runtime_image_digest"]
        assert facts["historical_command_equality"] is False


class TestTheTrtClasses:
    def test_both_carry_dual_identity_and_the_trt_namespace(self):
        for key in ("trt_standard", "trt_autodeploy"):
            entry = mc.build(key)
            assert entry["resolved_launch"]["runtime_identity"]["trt_dual_identity"] == mc.TRT_DUAL_RC22
            parameters = entry["profile"]["technical_config"]["parameters"]
            assert all(name.startswith("trtllm.") for name in parameters), key

    def test_standard_generates_no_artifact(self):
        entry = mc.build("trt_standard")
        assert entry["profile"]["technical_config"]["generated_artifact_inputs"] == []
        assert entry["resolved_launch"]["generated_artifact_refs"] == []

    def test_autodeploy_declares_one_structured_input_and_one_matching_output(self):
        entry = mc.build("trt_autodeploy")
        declared = entry["profile"]["technical_config"]["generated_artifact_inputs"]
        rendered = entry["resolved_launch"]["generated_artifact_refs"]
        assert [e["artifact_role"] for e in declared] == [ab.ROLE_TRT_AUTODEPLOY_CONFIG]
        assert [e["artifact_role"] for e in rendered] == [ab.ROLE_TRT_AUTODEPLOY_CONFIG]

    def test_autodeploy_carries_structure_not_yaml_bytes(self):
        declared = mc.build("trt_autodeploy")["profile"]["technical_config"]["generated_artifact_inputs"]
        assert isinstance(declared[0]["renderer_input"], dict)
        assert "yaml" not in repr(declared[0]["renderer_input"]).lower()

    def test_autodeploy_invents_no_target_key(self):
        assert [key for key in pf.targets.keys() if key.startswith("trt_autodeploy.")] == []

    def test_the_two_trt_classes_are_different_technical_configurations(self):
        standard = mc.build("trt_standard")["profile"]["technical_config"]
        autodeploy = mc.build("trt_autodeploy")["profile"]["technical_config"]
        assert standard != autodeploy
        assert standard["runtime"]["launch_mode"] != autodeploy["runtime"]["launch_mode"]

    def test_the_two_trt_classes_have_different_startup_hashes(self):
        assert (
            mc.build("trt_standard")["profile"]["startup_profile_hash"]
            != mc.build("trt_autodeploy")["profile"]["startup_profile_hash"]
        )

    def test_they_share_the_recorded_rc22_image(self):
        assert (
            mc.build("trt_standard")["profile"]["technical_config"]["runtime"]["image_digest"]
            == mc.build("trt_autodeploy")["profile"]["technical_config"]["runtime"]["image_digest"]
        )


class TestTheGemmaTextOnlyClass:
    KEY = "gemma_text_only"

    def test_the_variant_is_labelled_text_only(self):
        assert mc.build(self.KEY)["profile"]["profile_scope"]["profile_variant"] == "text-only"

    def test_the_multimodal_allowance_is_explicitly_zero(self):
        parameters = mc.build(self.KEY)["profile"]["technical_config"]["parameters"]
        entry = parameters["vllm.limit_mm_per_prompt"]
        assert entry["mode"] == "EXPLICIT"
        assert entry["value"] == {"image": 0, "video": 0}

    def test_the_neutralization_not_the_label_separates_the_startup_hash(self):
        """The twin carries the same label and the same everything else."""
        neutralized = mc.build(self.KEY)["profile"]
        plain = mc.gemma_without_multimodal_neutralization()
        assert plain["profile_scope"] == neutralized["profile_scope"]
        assert plain["startup_profile_hash"] != neutralized["startup_profile_hash"]

    def test_the_twin_differs_in_exactly_that_one_parameter(self):
        neutralized = mc.build(self.KEY)["profile"]["technical_config"]
        plain = mc.gemma_without_multimodal_neutralization()["technical_config"]
        assert set(neutralized["parameters"]) - set(plain["parameters"]) == {"vllm.limit_mm_per_prompt"}
        for field in pf.TECHNICAL_CONFIG_FIELDS:
            if field != "parameters":
                assert neutralized[field] == plain[field], field

    def test_the_twin_is_itself_a_valid_profile(self):
        record = mc.gemma_without_multimodal_neutralization()
        assert pf.validate_profile(record) is record

    def test_it_makes_no_multimodal_claim(self):
        assert mc.build(self.KEY)["expected_facts"]["multimodal_claim"] is None


class TestDeploymentLocalValuesStayOutOfProfileIdentity:
    @pytest.mark.parametrize("key", KEYS)
    @pytest.mark.parametrize(
        "path,value",
        [
            (("endpoint",), "http://127.0.0.1:9001/v1"),
            (("device_binding", "device_id"), "spark-other"),
            (("runtime_identity", "image_tag"), "example.invalid/image:latest"),
        ],
        ids=["endpoint", "device_id", "image_tag"],
    )
    def test_a_deployment_local_change_moves_only_the_resolved_hash(self, key, path, value):
        entry = mc.build(key)
        record, first = entry["profile"], entry["resolved_launch"]
        second = copy.deepcopy(first)
        node = second
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = value
        reseal(second)
        # Still a valid descriptor for the same Profile: the change is genuinely local.
        assert rl.validate_resolved_launch(second, record)
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert record["startup_profile_hash"] == pf.startup_profile_hash(record["technical_config"])

    @pytest.mark.parametrize("key", KEYS)
    def test_no_deployment_local_field_reached_the_technical_config(self, key):
        config = mc.build(key)["profile"]["technical_config"]
        assert not set(config) & set(pf.FORBIDDEN_TECHNICAL_CONFIG_FIELDS)

    @pytest.mark.parametrize("key", KEYS)
    def test_the_host_path_lives_only_in_the_descriptor(self, key):
        entry = mc.build(key)
        assert mc.HOST_CACHE not in repr(entry["profile"]["technical_config"])
        assert mc.HOST_CACHE in repr(entry["resolved_launch"])


class TestNoFixtureOverclaims:
    @pytest.mark.parametrize("key", KEYS)
    def test_no_fixture_claims_qualification_eligibility(self, key):
        assert mc.build(key)["expected_facts"]["qualification_eligible"] is False

    @pytest.mark.parametrize("key", KEYS)
    def test_no_fixture_claims_historical_command_equality(self, key):
        assert mc.build(key)["expected_facts"]["historical_command_equality"] is False

    @pytest.mark.parametrize("key", KEYS)
    def test_no_fixture_claims_multimodal_fitness(self, key):
        assert mc.build(key)["expected_facts"]["multimodal_claim"] is None

    @pytest.mark.parametrize("key", KEYS)
    def test_a_synthetic_fixture_is_labelled_as_such(self, key):
        entry = mc.build(key)
        if entry["basis"] == mc.CONTRACT_SYNTHETIC:
            assert key not in HISTORICAL

    @pytest.mark.parametrize("key", HISTORICAL)
    def test_a_historical_fixture_derives_from_a_repository_reproducer(self, key):
        source = {
            "vllm_plugin": nemotron_vendor_launch_descriptor,
            "custom_container": gemma_vendor_launch_descriptor,
        }[key]()
        digest = mc.build(key)["profile"]["technical_config"]["runtime"]["image_digest"]
        assert digest == source["runtime_image_digest"]


class TestEveryEntryCarriesAnEvidenceSlot:
    @pytest.mark.parametrize("key", KEYS)
    def test_the_slot_exists_and_is_a_list(self, key):
        assert isinstance(mc.build(key)["evidence_records"], list)

    @pytest.mark.parametrize("key", KEYS)
    def test_only_the_plugin_needs_a_record(self, key):
        expected = 1 if key == "vllm_plugin" else 0
        assert len(mc.build(key)["evidence_records"]) == expected

    @pytest.mark.parametrize("key", KEYS)
    def test_the_records_are_fresh_objects(self, key):
        first, second = mc.build(key), mc.build(key)
        assert first["evidence_records"] == second["evidence_records"]
        assert first["evidence_records"] is not second["evidence_records"]

    @pytest.mark.parametrize("key", KEYS)
    def test_a_class_with_no_record_declares_no_evidence_basis(self, key):
        entry = mc.build(key)
        if not entry["evidence_records"]:
            assert entry["expected_facts"]["supporting_evidence_basis"] is None
