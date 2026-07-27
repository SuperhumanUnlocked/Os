# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Profile v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ProfileV1Tests"
# FilePath: "tests/e3/test_profile_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the Profile Record v1 envelope, scope, Technical Configuration
#   closure, the two hashes and the evidence-backed decision map.
# Version: "0.1.0"
# DocID: "37395a00a18f9fbee7fda862661a7c831d33f964476b528e684fbe53455007c7"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.CorpusV2TestSupport", "E3.LlmacContracts.ProfileV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts.profile_v1 import ProfileContractError

from .corpus_v2_test_support import GEMMA, applicability
from .profile_v1_test_support import (
    RECORD_A,
    GMU,
    technical_config,
    evidence,
    decision,
    profile,
)


class TestEnvelopeAndHashes:
    def test_a_valid_profile_validates(self):
        record = profile()
        assert pf.validate_profile(record) is record

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_only_schema_version_one_is_supported(self, version):
        record = profile()
        record["profile_schema_version"] = version
        with pytest.raises(ProfileContractError, match="profile_schema_version"):
            pf.validate_profile(record)

    @pytest.mark.parametrize("field", pf.PROFILE_FIELDS)
    def test_every_envelope_field_is_required(self, field):
        record = profile()
        del record[field]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(record)

    def test_an_unknown_envelope_field_is_rejected(self):
        record = profile()
        record["notes"] = "why"
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_profile(record)

    def test_the_startup_hash_covers_only_the_technical_config(self):
        record = profile()
        assert record["startup_profile_hash"] == pf.startup_profile_hash(record["technical_config"])

    def test_a_tampered_startup_hash_is_refused(self):
        record = profile()
        record["startup_profile_hash"] = "0" * 64
        with pytest.raises(ProfileContractError, match="does not reproduce from technical_config"):
            pf.validate_profile(record)

    def test_a_tampered_technical_config_is_refused(self):
        record = profile()
        record["technical_config"]["parser"] = "gemma4"
        with pytest.raises(ProfileContractError, match="does not reproduce from technical_config"):
            pf.validate_profile(record)

    def test_a_tampered_profile_record_id_is_refused(self):
        record = profile()
        record["profile_record_id"] = "0" * 64
        with pytest.raises(ProfileContractError, match="profile_record_id does not reproduce"):
            pf.validate_profile(record)

    def test_the_record_id_excludes_itself(self):
        assert "profile_record_id" not in pf.profile_content(profile())

    def test_the_two_hash_rules_are_named(self):
        assert pf.STARTUP_PROFILE_HASH_RULE == "llmac-startup-profile@v1"
        assert pf.PROFILE_RECORD_RULE == "llmac-profile-record@v1"

    def test_the_config_carries_its_own_hash_rule(self):
        config = technical_config(hash_rule="llmac-startup-profile@v2")
        with pytest.raises(ProfileContractError, match="hash_rule must be"):
            pf.validate_technical_config(config)


class TestParentHashExamples:
    def test_same_config_different_rationale_keeps_the_startup_hash(self):
        one = evidence()
        base = technical_config()
        first = profile(config=copy.deepcopy(base), decision_map={"parameters." + GMU: decision([one["record_id"]])})
        second_map = {"parameters." + GMU: decision([one["record_id"]])}
        second_map["parameters." + GMU]["rationale"] = "a different but equally true reason"
        second = profile(config=copy.deepcopy(base), decision_map=second_map)
        assert pf.validate_profile(first, [one]) and pf.validate_profile(second, [one])
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["profile_record_id"] != second["profile_record_id"]

    def test_a_different_memory_fraction_moves_both_hashes(self):
        first = profile()
        second = profile(config=technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.7}}))
        assert first["startup_profile_hash"] != second["startup_profile_hash"]
        assert first["profile_record_id"] != second["profile_record_id"]

    @pytest.mark.parametrize(
        "change",
        [
            {"parser": "gemma4"},
            {"backend": "marlin"},
            {"context_cap": 32768},
            {"execution_mode": "offline"},
        ],
        ids=lambda v: str(v),
    )
    def test_a_technical_change_moves_the_startup_hash(self, change):
        assert pf.startup_profile_hash(technical_config(**change)) != pf.startup_profile_hash(
            technical_config()
        )

    def test_a_different_image_digest_moves_the_startup_hash(self):
        other = technical_config()
        other["runtime"] = dict(other["runtime"], image_digest="sha256:" + "b" * 64)
        assert pf.startup_profile_hash(other) != pf.startup_profile_hash(technical_config())

    def test_evidence_references_do_not_move_the_startup_hash(self):
        one = evidence()
        base = technical_config()
        without = profile(config=copy.deepcopy(base))
        with_refs = profile(
            config=copy.deepcopy(base),
            decision_map={"parameters." + GMU: decision([one["record_id"]])},
        )
        assert without["startup_profile_hash"] == with_refs["startup_profile_hash"]


class TestProfileScope:
    def test_a_non_canonical_artifact_identity_is_refused(self):
        record = profile()
        record["profile_scope"]["artifact_identity"] = GEMMA.replace("hf:", "HF:")
        with pytest.raises(ProfileContractError, match="must already be canonical"):
            pf.validate_profile(record)

    @pytest.mark.parametrize("platform", ["ALL", "dgx-spark", "spark", "", None])
    def test_the_platform_class_must_be_concrete(self, platform):
        record = profile()
        record["profile_scope"]["platform_class"] = platform
        with pytest.raises(ProfileContractError, match="platform_class must be one of"):
            pf.validate_profile(record)

    @pytest.mark.parametrize("token", ["", "two words", "semi;colon", 7, None])
    def test_the_profile_variant_must_be_a_strict_token(self, token):
        record = profile()
        record["profile_scope"]["profile_variant"] = token
        with pytest.raises(ProfileContractError, match="profile_variant"):
            pf.validate_profile(record)

    def test_the_scope_artifact_must_equal_the_model_binding(self):
        record = profile()
        record["profile_scope"]["artifact_identity"] = (
            "hf:nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4@0d6fa3ecad422a12f475b6896dd68e6bb79460b5"
        )
        record["profile_record_id"] = pf.compute_profile_record_id(record)
        with pytest.raises(ProfileContractError, match="must equal profile_scope.artifact_identity"):
            pf.validate_profile(record)

    def test_the_scope_quantization_must_equal_the_model_binding(self):
        record = profile()
        record["profile_scope"]["quantization_build"] = "FP8"
        record["profile_record_id"] = pf.compute_profile_record_id(record)
        with pytest.raises(ProfileContractError, match="must equal profile_scope.quantization_build"):
            pf.validate_profile(record)


class TestTechnicalConfigClosure:
    def test_a_valid_config_validates(self):
        assert pf.validate_technical_config(technical_config())

    @pytest.mark.parametrize("field", pf.TECHNICAL_CONFIG_FIELDS)
    def test_every_config_field_is_required(self, field):
        config = technical_config()
        del config[field]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("field", pf.FORBIDDEN_TECHNICAL_CONFIG_FIELDS)
    def test_a_deployment_local_field_is_refused_by_name(self, field):
        config = technical_config()
        config[field] = "x"
        with pytest.raises(ProfileContractError, match="must not carry deployment-local field"):
            pf.validate_technical_config(config)

    def test_an_unknown_config_field_is_refused(self):
        config = technical_config()
        config["notes"] = "why"
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_technical_config(config)

    def test_execution_mode_is_top_level_not_under_runtime(self):
        assert "execution_mode" in pf.TECHNICAL_CONFIG_FIELDS
        assert "execution_mode" not in pf.RUNTIME_FIELDS

    @pytest.mark.parametrize("family", ["ALL", "vLLM", "tensorrt", "", None])
    def test_the_runtime_family_must_be_named(self, family):
        config = technical_config()
        config["runtime"] = dict(config["runtime"], family=family)
        with pytest.raises(ProfileContractError, match="runtime.family must be one of"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("digest", ["bebcf957", "sha256:short", "a" * 64, ""])
    def test_the_image_digest_must_be_strict(self, digest):
        config = technical_config()
        config["runtime"] = dict(config["runtime"], image_digest=digest)
        with pytest.raises(ProfileContractError, match="image_digest"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("cap", [32768, "model_default"])
    def test_a_valid_context_cap_is_accepted(self, cap):
        assert pf.validate_technical_config(technical_config(context_cap=cap))

    @pytest.mark.parametrize("cap", [0, -1, 1.5, True, "default", "", None])
    def test_an_invalid_context_cap_is_refused(self, cap):
        with pytest.raises(ProfileContractError, match="context_cap"):
            pf.validate_technical_config(technical_config(context_cap=cap))

    @pytest.mark.parametrize("field", pf.PARALLELISM_FIELDS)
    @pytest.mark.parametrize("value", [0, -1, 1.0, True, "1", None])
    def test_parallelism_must_be_ints_at_least_one(self, field, value):
        config = technical_config()
        config["parallelism"] = dict(config["parallelism"], **{field: value})
        with pytest.raises(ProfileContractError, match=f"parallelism.{field}"):
            pf.validate_technical_config(config)

    def test_the_config_must_be_canonicalizable(self):
        config = technical_config(resource_limits={"cpus": {1, 2}})
        with pytest.raises(ProfileContractError, match="not canonicalizable"):
            pf.validate_technical_config(config)


class TestParameters:
    def test_an_explicit_parameter_requires_a_value(self):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT"}})
        with pytest.raises(ProfileContractError, match="mode EXPLICIT requires a value"):
            pf.validate_technical_config(config)

    def test_a_runtime_default_parameter_forbids_a_value(self):
        config = technical_config(parameters={GMU: {"mode": "RUNTIME_DEFAULT", "value": 0.8}})
        with pytest.raises(ProfileContractError, match="must not carry a value"):
            pf.validate_technical_config(config)

    def test_a_runtime_default_records_intentional_omission(self):
        assert pf.validate_technical_config(
            technical_config(parameters={GMU: {"mode": "RUNTIME_DEFAULT"}})
        )

    @pytest.mark.parametrize("mode", ["explicit", "DEFAULT", "", None])
    def test_an_unknown_mode_is_refused(self, mode):
        config = technical_config(parameters={GMU: {"mode": mode}})
        with pytest.raises(ProfileContractError, match="mode must be one of"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("value", [1.5, -0.1, "0.8", True, None])
    def test_a_value_must_match_the_target_contract(self, value):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": value}})
        with pytest.raises(ProfileContractError, match="does not match its target contract"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize(
        "key", ["vllm.max_model_len", "trtllm.max_seq_len", "sglang.context_length"]
    )
    def test_a_first_class_field_may_not_be_duplicated_as_a_parameter(self, key):
        config = technical_config(parameters={key: {"mode": "EXPLICIT", "value": 32768}})
        with pytest.raises(ProfileContractError, match="not a free profile parameter"):
            pf.validate_technical_config(config)

    def test_an_evidence_only_target_may_not_be_a_parameter(self):
        config = technical_config(parameters={"runtime.known_issue": {"mode": "RUNTIME_DEFAULT"}})
        with pytest.raises(ProfileContractError, match="not a free profile parameter"):
            pf.validate_technical_config(config)

    def test_a_parameter_from_another_runtime_namespace_is_refused(self):
        config = technical_config(
            parameters={"sglang.mem_fraction_static": {"mode": "EXPLICIT", "value": 0.8}}
        )
        with pytest.raises(ProfileContractError, match="but the runtime family is 'vllm'"):
            pf.validate_technical_config(config)

    def test_an_alias_parameter_key_is_refused(self):
        config = technical_config(parameters={"vllm.gmu": {"mode": "EXPLICIT", "value": 0.8}})
        with pytest.raises(ProfileContractError, match="not a free profile parameter"):
            pf.validate_technical_config(config)

    def test_an_unknown_parameter_field_is_refused(self):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.8, "why": "x"}})
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_technical_config(config)


class TestEnvironment:
    def _env(self, **overrides):
        env = copy.deepcopy(technical_config()["environment"])
        env.update(overrides)
        return technical_config(environment=env)

    def test_a_valid_environment_validates(self):
        assert pf.validate_technical_config(technical_config())

    @pytest.mark.parametrize("name", ["1BAD", "has-dash", "has space", "HAS=VALUE", ""])
    def test_an_invalid_env_name_is_refused(self, name):
        with pytest.raises(ProfileContractError, match="environment"):
            pf.validate_technical_config(self._env(literal_values={name: "1"}))

    def test_a_literal_value_must_be_a_string(self):
        with pytest.raises(ProfileContractError, match="must be a string"):
            pf.validate_technical_config(self._env(literal_values={"HF_HUB_OFFLINE": 1}))

    @pytest.mark.parametrize("ref", ["a secret value", "hunter2!", "tok=en", "", 7])
    def test_a_secret_ref_must_be_a_reference_not_a_value(self, ref):
        with pytest.raises(ProfileContractError, match="secret_refs"):
            pf.validate_technical_config(self._env(secret_refs={"HF_TOKEN": ref}))

    def test_there_is_no_field_for_a_secret_value(self):
        env = copy.deepcopy(technical_config()["environment"])
        env["secret_values"] = {"HF_TOKEN": "hunter2"}
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_technical_config(technical_config(environment=env))

    @pytest.mark.parametrize(
        "first,second",
        [
            ("literal_values", "binding_refs"),
            ("literal_values", "secret_refs"),
            ("binding_refs", "secret_refs"),
        ],
    )
    def test_the_name_maps_are_pairwise_disjoint(self, first, second):
        env = copy.deepcopy(technical_config()["environment"])
        env[first] = {"SHARED": "binding:x" if first != "literal_values" else "1"}
        env[second] = {"SHARED": "binding:x" if second != "literal_values" else "1"}
        with pytest.raises(ProfileContractError, match="share name"):
            pf.validate_technical_config(technical_config(environment=env))

    @pytest.mark.parametrize("field", pf.ENVIRONMENT_NAME_MAPS)
    def test_a_name_may_not_be_both_set_and_deliberately_unset(self, field):
        env = copy.deepcopy(technical_config()["environment"])
        env[field] = {"COLLIDE": "1" if field == "literal_values" else "binding:x"}
        env["deliberately_unset"] = ["COLLIDE"]
        with pytest.raises(ProfileContractError, match="share name"):
            pf.validate_technical_config(technical_config(environment=env))

    def test_deliberately_unset_must_be_sorted_and_unique(self):
        with pytest.raises(ProfileContractError, match="deliberately_unset"):
            pf.validate_technical_config(self._env(deliberately_unset=["B_VAR", "A_VAR"]))
        with pytest.raises(ProfileContractError, match="must not repeat"):
            pf.validate_technical_config(self._env(deliberately_unset=["A_VAR", "A_VAR"]))

    def test_the_environment_is_part_of_the_startup_hash(self):
        other = self._env(literal_values={"HF_HUB_OFFLINE": "0"})
        assert pf.startup_profile_hash(other) != pf.startup_profile_hash(technical_config())


class TestMounts:
    def _mount(self, **overrides):
        mount = {"source_binding_ref": "binding:hf-cache", "target": "/root/.cache", "mode": "rw"}
        mount.update(overrides)
        return technical_config(mounts=[mount])

    def test_a_valid_mount_validates(self):
        assert pf.validate_technical_config(self._mount())

    @pytest.mark.parametrize(
        "target",
        ["relative/path", "C:/hosts", "C:\\hosts", "/root/../etc", "/root/./x", "/root//x", "", "   "],
    )
    def test_an_unsafe_mount_target_is_refused(self, target):
        with pytest.raises(ProfileContractError, match="target"):
            pf.validate_technical_config(self._mount(target=target))

    def test_a_host_path_cannot_hide_in_the_source_ref(self):
        with pytest.raises(ProfileContractError, match="source_binding_ref"):
            pf.validate_technical_config(self._mount(source_binding_ref="D:\\Lab\\cache"))

    def test_mounts_must_be_sorted_and_unique(self):
        one = {"source_binding_ref": "binding:a", "target": "/a", "mode": "ro"}
        two = {"source_binding_ref": "binding:b", "target": "/b", "mode": "ro"}
        with pytest.raises(ProfileContractError, match="must be sorted"):
            pf.validate_technical_config(technical_config(mounts=[two, one]))
        with pytest.raises(ProfileContractError, match="must not repeat"):
            pf.validate_technical_config(technical_config(mounts=[one, copy.deepcopy(one)]))

    @pytest.mark.parametrize("field", pf.MOUNT_FIELDS)
    def test_every_mount_field_is_required(self, field):
        mount = {"source_binding_ref": "binding:a", "target": "/a", "mode": "ro"}
        del mount[field]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_technical_config(technical_config(mounts=[mount]))


class TestDecisionMap:
    def test_a_valid_decision_validates(self):
        one = evidence()
        record = profile(decision_map={"parameters." + GMU: decision([one["record_id"]])})
        assert pf.validate_profile(record, [one])

    def test_a_key_must_name_a_real_config_path(self):
        record = profile(decision_map={"parameters.vllm.not_a_knob": decision(kind="CONTRACT_DEFAULT")})
        with pytest.raises(ProfileContractError, match="does not name a technical_config path"):
            pf.validate_profile(record)

    def test_a_non_parameter_path_resolves(self):
        record = profile(decision_map={"runtime.image_digest": decision(kind="CONTRACT_DEFAULT")})
        assert pf.validate_profile(record)

    def test_a_missing_config_path_is_refused(self):
        record = profile(decision_map={"runtime.nonexistent": decision(kind="CONTRACT_DEFAULT")})
        with pytest.raises(ProfileContractError, match="does not name a technical_config path"):
            pf.validate_profile(record)

    def test_guidance_fact_is_supported_by_a_guidance_fact_assertion(self):
        one = evidence(observation_kind="GUIDANCE_FACT")
        record = profile(
            decision_map={"parameters." + GMU: decision([one["record_id"]], kind="GUIDANCE_FACT")}
        )
        assert pf.validate_profile(record, [one])

    def test_empirical_observation_is_supported_by_an_empirical_assertion(self):
        one = evidence(observation_kind="EMPIRICAL_OBSERVATION")
        record = profile(
            decision_map={
                "parameters." + GMU: decision([one["record_id"]], kind="EMPIRICAL_OBSERVATION")
            }
        )
        assert pf.validate_profile(record, [one])

    def test_operator_override_is_supported_by_an_operator_assertion(self):
        one = evidence(
            observation_kind="OPERATOR_OVERRIDE",
            authority={"kind": "OPERATOR", "id": "operator:mirko"},
        )
        record = profile(
            decision_map={
                "parameters." + GMU: decision([one["record_id"]], kind="OPERATOR_OVERRIDE")
            }
        )
        assert pf.validate_profile(record, [one])

    def test_derived_constraint_is_supported_by_a_derived_assertion(self):
        from .corpus_v2_test_support import derived_record

        base = evidence()
        derived = derived_record(
            inputs=[base["record_id"]], applicability=applicability(), target_key=GMU,
            claim={"kind": "FACT", "value": 0.8},
        )
        record = profile(
            decision_map={
                "parameters." + GMU: decision(
                    kind="DERIVED_CONSTRAINT", derivations=[derived["record_id"]]
                )
            }
        )
        assert pf.validate_profile(record, [base, derived])

    @pytest.mark.parametrize(
        "kind,observation",
        [
            ("GUIDANCE_FACT", "EMPIRICAL_OBSERVATION"),
            ("GUIDANCE_FACT", "OPERATOR_OVERRIDE"),
            ("GUIDANCE_FACT", "CONTRACT_DEFAULT"),
            ("EMPIRICAL_OBSERVATION", "GUIDANCE_FACT"),
            ("EMPIRICAL_OBSERVATION", "CONTRACT_DEFAULT"),
            ("OPERATOR_OVERRIDE", "GUIDANCE_FACT"),
            ("OPERATOR_OVERRIDE", "EMPIRICAL_OBSERVATION"),
        ],
        ids=lambda v: str(v),
    )
    def test_a_decision_kind_is_not_supported_by_another_observation_kind(self, kind, observation):
        one = evidence(observation_kind=observation)
        record = profile(
            decision_map={"parameters." + GMU: decision([one["record_id"]], kind=kind)}
        )
        with pytest.raises(ProfileContractError, match="is not supported by its references"):
            pf.validate_profile(record, [one])

    def test_operator_override_needs_operator_authority(self):
        one = evidence(observation_kind="OPERATOR_OVERRIDE")  # PUBLISHER authority
        record = profile(
            decision_map={
                "parameters." + GMU: decision([one["record_id"]], kind="OPERATOR_OVERRIDE")
            }
        )
        with pytest.raises(ProfileContractError, match="declared by an OPERATOR authority"):
            pf.validate_profile(record, [one])

    def test_derived_constraint_is_not_supported_by_source_evidence_alone(self):
        one = evidence()
        record = profile(
            decision_map={
                "parameters." + GMU: decision([one["record_id"]], kind="DERIVED_CONSTRAINT")
            }
        )
        with pytest.raises(ProfileContractError, match="at least one matching DERIVED_ASSERTION"):
            pf.validate_profile(record, [one])

    def test_an_unrelated_reference_cannot_be_laundered_by_a_matching_one(self):
        good = evidence()
        unrelated = evidence(target_key="vllm.quantization", claim_kind="FACT", value="modelopt")
        record = profile(
            decision_map={
                "parameters." + GMU: decision([good["record_id"], unrelated["record_id"]])
            }
        )
        with pytest.raises(ProfileContractError, match="whose target does not match this path"):
            pf.validate_profile(record, [good, unrelated])

    def test_a_derivation_with_unresolved_inputs_is_refused(self):
        from .corpus_v2_test_support import derived_record

        derived = derived_record(
            inputs=[RECORD_A], applicability=applicability(), target_key=GMU,
            claim={"kind": "FACT", "value": 0.8},
        )
        record = profile(
            decision_map={
                "parameters." + GMU: decision(
                    kind="DERIVED_CONSTRAINT", derivations=[derived["record_id"]]
                )
            }
        )
        with pytest.raises(ProfileContractError, match="input\\(s\\) do not resolve"):
            pf.validate_profile(record, [derived])


class TestNonTargetPathsFailClosed:
    @pytest.mark.parametrize(
        "path", ["runtime.image_digest", "runtime.launch_mode", "model_binding.binding_kind", "hash_rule"]
    )
    def test_a_non_target_path_accepts_a_bare_contract_default(self, path):
        record = profile(decision_map={path: decision(kind="CONTRACT_DEFAULT")})
        assert pf.validate_profile(record)

    @pytest.mark.parametrize("kind", ["GUIDANCE_FACT", "EMPIRICAL_OBSERVATION", "OPERATOR_OVERRIDE"])
    def test_a_non_target_path_refuses_any_other_kind(self, kind):
        one = evidence()
        record = profile(
            decision_map={"runtime.image_digest": decision([one["record_id"]], kind=kind)}
        )
        with pytest.raises(ProfileContractError, match="no Target Definition mapping"):
            pf.validate_profile(record, [one])

    def test_a_non_target_path_refuses_a_contract_default_carrying_ids(self):
        one = evidence()
        record = profile(
            decision_map={
                "runtime.image_digest": decision([one["record_id"]], kind="CONTRACT_DEFAULT")
            }
        )
        with pytest.raises(ProfileContractError, match="no Target Definition mapping"):
            pf.validate_profile(record, [one])

    def test_a_parameter_path_keeps_the_exact_matching_rules(self):
        one = evidence()
        record = profile(decision_map={"parameters." + GMU: decision([one["record_id"]])})
        assert pf.validate_profile(record, [one])

    def test_a_mapped_first_class_path_keeps_the_exact_matching_rules(self):
        cap = evidence(target_key="vllm.max_model_len", claim_kind="FACT", value=32768)
        record = profile(
            config=technical_config(context_cap=32768),
            decision_map={"context_cap": decision([cap["record_id"]])},
        )
        assert pf.validate_profile(record, [cap])


class TestDecisionMapContinued:

    @pytest.mark.parametrize("kind", ["guidance", "GUESS", "", None])
    def test_an_unknown_decision_kind_is_refused(self, kind):
        one = evidence()
        record = profile(
            decision_map={"parameters." + GMU: decision([one["record_id"]], kind=kind)}
        )
        with pytest.raises(ProfileContractError, match="decision_kind must be one of"):
            pf.validate_profile(record, [one])

    def test_contract_default_may_carry_no_ids(self):
        record = profile(decision_map={"parameters." + GMU: decision(kind="CONTRACT_DEFAULT")})
        assert pf.validate_profile(record)

    def test_another_kind_requires_at_least_one_id(self):
        record = profile(decision_map={"parameters." + GMU: decision(kind="GUIDANCE_FACT")})
        with pytest.raises(ProfileContractError, match="requires at least one referenced record"):
            pf.validate_profile(record)

    def test_an_unknown_record_reference_is_refused(self):
        record = profile(decision_map={"parameters." + GMU: decision([RECORD_A])})
        with pytest.raises(ProfileContractError, match="references unknown record"):
            pf.validate_profile(record, [])

    def test_evidence_ids_must_reference_source_assertions(self):
        from .corpus_v2_test_support import derived_record

        base = evidence()
        derived = derived_record(inputs=[base["record_id"]], applicability=applicability())
        record = profile(decision_map={"parameters." + GMU: decision([derived["record_id"]])})
        with pytest.raises(ProfileContractError, match="must reference SOURCE_ASSERTIONs"):
            pf.validate_profile(record, [base, derived])

    def test_derivation_ids_must_reference_derived_assertions(self):
        one = evidence()
        record = profile(
            decision_map={
                "parameters." + GMU: decision(kind="DERIVED_CONSTRAINT", derivations=[one["record_id"]])
            }
        )
        with pytest.raises(ProfileContractError, match="must reference DERIVED_ASSERTIONs"):
            pf.validate_profile(record, [one])

    def test_a_reference_must_match_the_path_target(self):
        other = evidence(target_key="vllm.quantization", claim_kind="FACT", value="modelopt")
        record = profile(decision_map={"parameters." + GMU: decision([other["record_id"]])})
        with pytest.raises(ProfileContractError, match="whose target does not match this path"):
            pf.validate_profile(record, [other])

    def test_a_first_class_path_matches_via_first_class_field(self):
        cap = evidence(target_key="vllm.max_model_len", claim_kind="FACT", value=32768)
        record = profile(
            config=technical_config(context_cap=32768),
            decision_map={"context_cap": decision([cap["record_id"]])},
        )
        assert pf.validate_profile(record, [cap])

    def test_rationale_must_be_non_empty(self):
        one = evidence()
        entry = decision([one["record_id"]])
        entry["rationale"] = "   "
        record = profile(decision_map={"parameters." + GMU: entry})
        with pytest.raises(ProfileContractError, match="rationale"):
            pf.validate_profile(record, [one])

    def test_ids_must_be_sorted_and_unique(self):
        one = evidence()
        two = evidence(value=0.7)
        entry = decision()
        entry["evidence_record_ids"] = sorted([one["record_id"], two["record_id"]], reverse=True)
        record = profile(decision_map={"parameters." + GMU: entry})
        with pytest.raises(ProfileContractError, match="must be sorted"):
            pf.validate_profile(record, [one, two])

    @pytest.mark.parametrize("field", pf.DECISION_FIELDS)
    def test_every_decision_field_is_required(self, field):
        one = evidence()
        entry = decision([one["record_id"]])
        del entry[field]
        record = profile(decision_map={"parameters." + GMU: entry})
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(record, [one])




class TestOpenBlocks:
    @pytest.mark.parametrize("field", ["validation_expectations", "readiness_policy"])
    def test_an_open_block_accepts_any_canonical_mapping(self, field):
        record = profile(**{field: {"anything": [1, 2, {"nested": True}]}})
        assert pf.validate_profile(record)

    @pytest.mark.parametrize("field", ["validation_expectations", "readiness_policy"])
    def test_an_open_block_must_still_be_canonicalizable(self, field):
        # Set after sealing: a set cannot be hashed, so the id could not be computed for it
        # either. The validator must reject it as a typed contract failure first.
        record = profile()
        record[field] = {"bad": {1, 2}}
        with pytest.raises(ProfileContractError, match="not canonicalizable"):
            pf.validate_profile(record)

    @pytest.mark.parametrize("field", ["validation_expectations", "readiness_policy"])
    def test_an_open_block_must_be_a_mapping(self, field):
        record = profile(**{field: ["not", "a", "mapping"]})
        with pytest.raises(ProfileContractError, match="must be a mapping"):
            pf.validate_profile(record)

    def test_resource_limits_is_open(self):
        assert pf.validate_technical_config(
            technical_config(resource_limits={"memory_bytes": 137438953472})
        )

    def test_an_unknown_risk_control_is_refused(self):
        record = profile(risk_controls={"unknown_watch": {}})
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_profile(record)
