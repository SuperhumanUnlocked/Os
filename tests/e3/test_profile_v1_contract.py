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
import re
from pathlib import Path

import pytest

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.profile_v1 import ProfileContractError

from .corpus_v2_test_support import GEMMA, applicability
from .profile_v1_test_support import (
    RECORD_A,
    GMU,
    NEMOTRON_PLUGIN,
    PLUGIN_TARGET,
    V2_RUNNER,
    V2_RUNNER_ENV,
    activation,
    artifact_binding,
    autodeploy_input,
    decision,
    expectations,
    plugin_config,
    environment,
    evidence,
    parser_axis,
    parser_config,
    profile,
    readiness,
    technical_config,
)

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "llmac" / "contracts"
# Every W5 contract module that reads a Profile, minus parser_config_v1, which owns the
# retirement constant and is the one place the spelling may legitimately appear.
W5_CONTRACT_MODULES = (
    "campaign_cell_content_v1.py",
    "campaign_cell_v1.py",
    "campaign_preparation_v1.py",
    "hypothesis_attempt_v1.py",
    "hypothesis_history_v1.py",
    "hypothesis_v1.py",
    "profile_v1.py",
    "readiness_policy_v1.py",
    "resolved_launch_v1.py",
    "window_handoff_v1.py",
)
_SINGULAR_PARSER_RE = re.compile(r"""["']parser["']|technical_config\.parser\b""")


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
        record["technical_config"]["backend"] = "marlin"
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
            {"parser_config": parser_config(reasoning=parser_axis(pc.MODE_BUILTIN, parser_id="super_v3"))},
            {"backend": "marlin"},
            {"context_cap": 32768},
            {"execution_mode": "offline"},
        ],
        ids=lambda v: str(sorted(v)),
    )
    def test_a_technical_change_moves_the_startup_hash(self, change):
        assert pf.startup_profile_hash(technical_config(**change)) != pf.startup_profile_hash(
            technical_config()
        )

    @pytest.mark.parametrize(
        "axis,change",
        [
            (pc.REASONING_AXIS, {"reasoning": parser_axis(pc.MODE_BUILTIN, parser_id="super_v3")}),
            (
                pc.TOOL_CALL_AXIS,
                {"tool_call": parser_axis(pc.MODE_BUILTIN, parser_id="qwen3_coder", tool_choice="ENABLED")},
            ),
        ],
    )
    def test_each_parser_axis_moves_the_startup_hash_on_its_own(self, axis, change):
        moved = technical_config(parser_config=parser_config(**change))
        assert pf.startup_profile_hash(moved) != pf.startup_profile_hash(technical_config())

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

    def test_the_admission_table_makes_a_shared_name_unreachable(self):
        """The pairwise-disjointness guard survives as defence in depth; the admission table
        is what actually forbids one name in two fields, and is checked at import."""
        for field in pf.ENVIRONMENT_RAW_FIELDS:
            for name in pf.RAW_ENVIRONMENT_ADMISSION[field]:
                claims = [
                    other
                    for other in pf.ENVIRONMENT_RAW_FIELDS
                    if name in pf.RAW_ENVIRONMENT_ADMISSION[other]
                ]
                assert claims == [field], name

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




class TestRetiredSingularParser:
    def test_the_config_carries_two_axes_not_one_parser(self):
        assert "parser_config" in pf.TECHNICAL_CONFIG_FIELDS
        assert "parser" not in pf.TECHNICAL_CONFIG_FIELDS

    def test_the_singular_field_is_refused_with_a_pointer(self):
        config = technical_config()
        config["parser"] = "qwen3_coder"
        with pytest.raises(ProfileContractError, match="is retired and has no alias"):
            pf.validate_technical_config(config)

    def test_the_singular_field_inside_parser_config_is_refused_with_a_pointer(self):
        config = technical_config()
        config["parser_config"]["parser"] = "qwen3_coder"
        with pytest.raises(ProfileContractError, match="is retired and has no alias"):
            pf.validate_technical_config(config)

    def test_no_semantic_role_still_points_at_the_retired_field(self):
        assert "parser" not in targets.SEMANTIC_ROLES
        assert "technical_config.parser" not in targets.FIRST_CLASS_FIELDS.values()

    @pytest.mark.parametrize("name", W5_CONTRACT_MODULES)
    def test_no_w5_contract_module_still_spells_the_singular_field(self, name):
        # parser_config_v1 is excluded by construction: it owns the retirement constant.
        source = (CONTRACTS_DIR / name).read_text(encoding="utf-8")
        assert not _SINGULAR_PARSER_RE.search(source), name


class TestStructuredParameters:
    SPEC = "vllm.speculative_config"

    def test_a_structured_parameter_accepts_an_explicit_value(self):
        config = technical_config(
            parameters={self.SPEC: {"mode": "EXPLICIT", "value": {"method": "mtp", "num_speculative_tokens": 2}}}
        )
        assert pf.validate_technical_config(config)

    def test_a_structured_parameter_accepts_a_valueless_runtime_default(self):
        config = technical_config(parameters={self.SPEC: {"mode": "RUNTIME_DEFAULT"}})
        assert pf.validate_technical_config(config)

    def test_a_structured_runtime_default_still_forbids_a_value(self):
        config = technical_config(parameters={self.SPEC: {"mode": "RUNTIME_DEFAULT", "value": {}}})
        with pytest.raises(ProfileContractError, match="must not carry a value"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("value", ["mtp", 2, True, None])
    def test_a_structured_parameter_refuses_a_scalar(self, value):
        config = technical_config(parameters={self.SPEC: {"mode": "EXPLICIT", "value": value}})
        with pytest.raises(ProfileContractError, match="does not match its target contract"):
            pf.validate_technical_config(config)


class TestTrustRemoteCode:
    KEY = "vllm.trust_remote_code"

    def test_it_is_an_argv_boolean_parameter(self):
        found = targets.definition(self.KEY)
        assert (found.value_contract, found.render_target, found.native_name) == (
            "BOOLEAN",
            "ARGV",
            "trust_remote_code",
        )

    @pytest.mark.parametrize("value", [True, False])
    def test_an_explicit_boolean_validates(self, value):
        config = technical_config(parameters={self.KEY: {"mode": "EXPLICIT", "value": value}})
        assert pf.validate_technical_config(config)

    def test_a_valueless_runtime_default_validates(self):
        config = technical_config(parameters={self.KEY: {"mode": "RUNTIME_DEFAULT"}})
        assert pf.validate_technical_config(config)

    @pytest.mark.parametrize("value", ["true", "True", 1, 0, None, [], {}])
    def test_a_non_boolean_explicit_value_refuses(self, value):
        config = technical_config(parameters={self.KEY: {"mode": "EXPLICIT", "value": value}})
        with pytest.raises(ProfileContractError, match="does not match its target contract"):
            pf.validate_technical_config(config)

    def test_the_two_boolean_values_are_different_configurations(self):
        on = technical_config(parameters={self.KEY: {"mode": "EXPLICIT", "value": True}})
        off = technical_config(parameters={self.KEY: {"mode": "EXPLICIT", "value": False}})
        assert pf.startup_profile_hash(on) != pf.startup_profile_hash(off)


class TestModelRunnerParameter:
    def test_it_owns_its_exact_environment_variable(self):
        found = targets.definition(V2_RUNNER)
        assert found.environment_name == V2_RUNNER_ENV
        assert found.render_target == "ENVIRONMENT"
        assert found.native_name is None
        assert targets.environment_owner(V2_RUNNER_ENV) == V2_RUNNER

    def test_the_default_intent_is_a_parameter_not_a_raw_entry(self):
        config = technical_config()
        assert config["parameters"][V2_RUNNER] == {"mode": "RUNTIME_DEFAULT"}
        assert config["environment"]["deliberately_unset"] == []

    def test_the_raw_spelling_no_longer_appears_in_any_environment_field(self):
        env = technical_config()["environment"]
        for field in pf.ENVIRONMENT_RAW_FIELDS:
            assert V2_RUNNER_ENV not in env[field], field

    @pytest.mark.parametrize("value", [True, False])
    def test_an_explicit_boolean_validates(self, value):
        config = technical_config(parameters={V2_RUNNER: {"mode": "EXPLICIT", "value": value}})
        assert pf.validate_technical_config(config)

    @pytest.mark.parametrize("value", ["1", "0", 1, None])
    def test_a_non_boolean_explicit_value_refuses(self, value):
        config = technical_config(parameters={V2_RUNNER: {"mode": "EXPLICIT", "value": value}})
        with pytest.raises(ProfileContractError, match="does not match its target contract"):
            pf.validate_technical_config(config)


class TestArtifactBindingLinkage:
    TOOL_PLUGIN = "mount:house-tool-parser"

    def _axis_config(self, axis, **overrides):
        """One axis on PLUGIN, its ref backed by exactly one binding."""
        ref = NEMOTRON_PLUGIN if axis == pc.REASONING_AXIS else self.TOOL_PLUGIN
        target = PLUGIN_TARGET if axis == pc.REASONING_AXIS else "/app/house_tool_parser.py"
        role = "REASONING_PARSER_PLUGIN" if axis == pc.REASONING_AXIS else "TOOL_CALL_PARSER_PLUGIN"
        built = parser_axis(pc.MODE_PLUGIN, parser_id="p_" + axis, plugin_artifact_ref=ref)
        if axis == pc.TOOL_CALL_AXIS:
            built[pc.TOOL_CHOICE_FIELD] = pc.TOOL_CHOICE_ENABLED
        fields = {
            "parser_config": parser_config(**{
                "reasoning" if axis == pc.REASONING_AXIS else "tool_call": built
            }),
            "artifact_bindings": [
                artifact_binding(artifact_role=role, artifact_ref=ref, container_target=target)
            ],
        }
        fields.update(overrides)
        return technical_config(**fields)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_each_axis_binds_its_plugin_independently(self, axis):
        assert pf.validate_technical_config(self._axis_config(axis))

    def test_both_axes_bind_two_distinct_plugins_at_once(self):
        config = technical_config(
            parser_config=parser_config(
                reasoning=parser_axis(
                    pc.MODE_PLUGIN, parser_id="super_v3", plugin_artifact_ref=NEMOTRON_PLUGIN
                ),
                tool_call=parser_axis(
                    pc.MODE_PLUGIN,
                    parser_id="house_tools",
                    plugin_artifact_ref=self.TOOL_PLUGIN,
                    tool_choice=pc.TOOL_CHOICE_ENABLED,
                ),
            ),
            artifact_bindings=sorted(
                [
                    artifact_binding(),
                    artifact_binding(
                        artifact_role="TOOL_CALL_PARSER_PLUGIN",
                        artifact_ref=self.TOOL_PLUGIN,
                        container_target="/app/house_tool_parser.py",
                    ),
                ],
                key=lambda e: (e["artifact_role"], e["artifact_ref"], e["container_target"]),
            ),
        )
        assert pf.validate_technical_config(config)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_a_dangling_plugin_reference_refuses(self, axis):
        config = self._axis_config(axis, artifact_bindings=[])
        with pytest.raises(ProfileContractError, match="carries no entry"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("axis", pc.PARSER_AXES)
    def test_a_substituted_binding_refuses(self, axis):
        config = self._axis_config(
            axis, artifact_bindings=[artifact_binding(artifact_ref="mount:something-else")]
        )
        with pytest.raises(ProfileContractError, match="carries no entry"):
            pf.validate_technical_config(config)

    def test_an_unreferenced_binding_refuses(self):
        config = technical_config(artifact_bindings=[artifact_binding()])
        with pytest.raises(ProfileContractError, match="no consumer names"):
            pf.validate_technical_config(config)

    @pytest.mark.parametrize("mode", [pc.MODE_BUILTIN, pc.MODE_DISABLED])
    def test_a_non_plugin_axis_references_no_binding(self, mode):
        parser_id = "super_v3" if mode == pc.MODE_BUILTIN else None
        config = technical_config(
            parser_config=parser_config(reasoning=parser_axis(mode, parser_id=parser_id))
        )
        assert pf.validate_technical_config(config)
        assert pf.artifact_consumers(config) == {}

    def test_a_plugin_may_not_be_carried_by_an_ordinary_mount_instead(self):
        """Mount-only: the axis names a ref no binding pins, so the bytes are unpinned."""
        config = technical_config(
            parser_config=parser_config(
                reasoning=parser_axis(
                    pc.MODE_PLUGIN, parser_id="super_v3", plugin_artifact_ref=NEMOTRON_PLUGIN
                )
            ),
            mounts=[
                {"source_binding_ref": "binding:plugin", "target": PLUGIN_TARGET, "mode": "ro"},
                {"source_binding_ref": "binding:hf-cache", "target": "/root/.cache/huggingface", "mode": "rw"},
            ],
        )
        with pytest.raises(ProfileContractError, match="carries no entry"):
            pf.validate_technical_config(config)

    def test_one_path_may_not_be_both_a_binding_and_a_mount(self):
        config = self._axis_config(
            pc.REASONING_AXIS,
            mounts=sorted(
                [
                    {"source_binding_ref": "binding:hf-cache", "target": "/root/.cache/huggingface", "mode": "rw"},
                    {"source_binding_ref": "binding:plugin", "target": PLUGIN_TARGET, "mode": "ro"},
                ],
                key=lambda m: (m["target"], m["source_binding_ref"], m["mode"]),
            ),
        )
        with pytest.raises(ProfileContractError, match="is also an ordinary mount target"):
            pf.validate_technical_config(config)

    def test_the_consumer_index_names_the_axis_that_reads_the_artifact(self):
        config = self._axis_config(pc.REASONING_AXIS)
        assert pf.artifact_consumers(config) == {
            NEMOTRON_PLUGIN: ["parser_config.reasoning_parser.plugin_artifact_ref"]
        }


class TestArtifactBindingsAreStartupIdentity:
    def _bound(self, **overrides):
        return plugin_config(artifact_bindings=[artifact_binding(**overrides)])

    def test_a_bound_plugin_config_validates(self):
        assert pf.validate_technical_config(plugin_config())

    @pytest.mark.parametrize(
        "change",
        [
            {"content_sha256": "sha256:" + "b" * 64},
            {"container_target": "/app/other_parser.py"},
            {"mode": "rw"},
        ],
        ids=lambda v: ",".join(sorted(v)),
    )
    def test_changing_the_bytes_target_or_mode_moves_the_startup_hash(self, change):
        assert pf.startup_profile_hash(self._bound(**change)) != pf.startup_profile_hash(plugin_config())

    def test_changing_the_role_moves_the_startup_hash(self):
        moved = plugin_config(artifact_bindings=[artifact_binding(artifact_role="OTHER_ROLE")])
        assert pf.startup_profile_hash(moved) != pf.startup_profile_hash(plugin_config())

    def test_binding_a_plugin_at_all_moves_the_startup_hash(self):
        assert pf.startup_profile_hash(plugin_config()) != pf.startup_profile_hash(technical_config())

    def test_a_bound_profile_reproduces_both_hashes(self):
        record = profile(
            config=plugin_config(),
            validation_expectations=expectations(reasoning_parser=activation("super_v3")),
        )
        assert pf.validate_profile(record) is record


class TestGeneratedArtifactInputs:
    def test_an_autodeploy_input_validates(self):
        assert pf.validate_technical_config(technical_config(generated_artifact_inputs=[autodeploy_input()]))

    def test_the_renderer_input_is_part_of_the_startup_hash(self):
        first = technical_config(generated_artifact_inputs=[autodeploy_input()])
        second = technical_config(generated_artifact_inputs=[autodeploy_input(max_seq_len=32768)])
        assert pf.startup_profile_hash(first) != pf.startup_profile_hash(second)
        assert pf.startup_profile_hash(first) != pf.startup_profile_hash(technical_config())

    def test_hand_authored_yaml_cannot_enter_the_profile(self):
        entry = dict(autodeploy_input(), renderer_input={"config": "---\nmax_seq_len: 8192\n"})
        with pytest.raises(ProfileContractError, match="carries hand-authored document text"):
            pf.validate_technical_config(technical_config(generated_artifact_inputs=[entry]))

    def test_a_generated_digest_cannot_enter_the_profile(self):
        entry = dict(autodeploy_input(), renderer_input={"rendered": "sha256:" + "c" * 64})
        with pytest.raises(ProfileContractError, match="carries a content digest"):
            pf.validate_technical_config(technical_config(generated_artifact_inputs=[entry]))

    def test_a_role_may_not_be_both_pre_existing_and_generated(self):
        config = plugin_config(
            artifact_bindings=[artifact_binding(artifact_role=ab.ROLE_TRT_AUTODEPLOY_CONFIG)],
            generated_artifact_inputs=[autodeploy_input()],
        )
        with pytest.raises(ProfileContractError, match="share role"):
            pf.validate_technical_config(config)

    def test_the_generated_refs_field_may_not_appear_in_the_technical_config(self):
        config = dict(technical_config(), generated_artifact_refs=[])
        with pytest.raises(ProfileContractError, match="must not carry deployment-local field"):
            pf.validate_technical_config(config)


class TestNoTrtAutodeployParametersAreRegistered:
    def test_no_key_is_invented_without_a_repository_owned_source(self):
        """The mechanism exists; the vocabulary waits for a harvested record that names keys."""
        assert [key for key in targets.keys() if key.startswith("trt_autodeploy.")] == []

    def test_the_generated_artifact_render_surface_exists_and_is_unused(self):
        assert "GENERATED_ARTIFACT" in targets.RENDER_TARGETS
        assert [
            key for key in targets.keys()
            if targets.definition(key).render_target == "GENERATED_ARTIFACT"
        ] == []


class TestRenderOwnership:
    ENV_KEY = "vllm.nvfp4_gemm_backend"
    ENV_NAME = "VLLM_NVFP4_GEMM_BACKEND"

    def test_every_free_parameter_names_a_render_surface(self):
        for key in targets.keys():
            found = targets.definition(key)
            if found.profile_destination == "RUNTIME_PARAMETER":
                assert found.render_target in targets.RENDER_TARGETS, key
            else:
                assert found.render_target is None, key

    def test_an_environment_parameter_owns_its_variable_name(self):
        assert targets.environment_owner(self.ENV_NAME) == self.ENV_KEY
        assert targets.environment_owner("HF_HUB_OFFLINE") is None

    def test_an_environment_parameter_validates_as_a_parameter(self):
        config = technical_config(
            parameters={self.ENV_KEY: {"mode": "EXPLICIT", "value": "marlin"}}
        )
        assert pf.validate_technical_config(config)

    @pytest.mark.parametrize("field", ["literal_values", "binding_refs", "secret_refs"])
    def test_an_owned_variable_may_not_be_a_raw_entry(self, field):
        value = "marlin" if field == "literal_values" else "binding:x"
        config = technical_config(environment=environment(**{field: {self.ENV_NAME: value}}))
        with pytest.raises(ProfileContractError, match="which registered parameter"):
            pf.validate_technical_config(config)

    def test_an_owned_variable_may_not_be_deliberately_unset(self):
        config = technical_config(environment=environment(deliberately_unset=[self.ENV_NAME]))
        with pytest.raises(ProfileContractError, match="which registered parameter"):
            pf.validate_technical_config(config)

    def test_the_parameter_and_the_literal_cannot_both_state_the_fact(self):
        config = technical_config(
            parameters={self.ENV_KEY: {"mode": "EXPLICIT", "value": "marlin"}},
            environment=environment(literal_values={self.ENV_NAME: "marlin"}),
        )
        with pytest.raises(ProfileContractError, match="which registered parameter"):
            pf.validate_technical_config(config)

    def test_the_literal_rule_is_versioned_and_pinned(self):
        assert pf.LITERAL_ENVIRONMENT_RULE == "llmac-literal-environment@v1"
        config = technical_config(environment=environment(literal_rule="llmac-literal-environment@v2"))
        with pytest.raises(ProfileContractError, match="literal_rule must be"):
            pf.validate_technical_config(config)

    def test_the_admission_vocabulary_is_pinned_to_the_rule_version(self):
        """Any change to the table below is a change of admission, so the rule version moves
        with it — this assertion is what forces that."""
        assert pf.LITERAL_ENVIRONMENT_RULE == "llmac-literal-environment@v1"
        assert dict(pf.RAW_ENVIRONMENT_ADMISSION) == {
            "literal_values": ("HF_HUB_OFFLINE",),
            "binding_refs": ("HF_HOME",),
            "secret_refs": ("HF_TOKEN",),
            "deliberately_unset": (),
        }


class TestRawEnvironmentAdmission:
    ADMITTED = [
        ("literal_values", "HF_HUB_OFFLINE", "1"),
        ("binding_refs", "HF_HOME", "binding:hf-cache"),
        ("secret_refs", "HF_TOKEN", "secret:hf-token"),
    ]
    UNKNOWN = ["TORCHINDUCTOR_CACHE_DIR", "OMP_NUM_THREADS", "PATH", "HF_HUB_OFFLINE_X"]

    def _entry(self, field, name, value):
        return environment(**{field: [name] if field == "deliberately_unset" else {name: value}})

    @pytest.mark.parametrize("field,name,value", ADMITTED)
    def test_an_admitted_name_validates_in_its_own_field(self, field, name, value):
        assert pf.validate_technical_config(technical_config(environment=self._entry(field, name, value)))

    @pytest.mark.parametrize("field,name,_value", ADMITTED)
    @pytest.mark.parametrize("other", pf.ENVIRONMENT_RAW_FIELDS)
    def test_an_admitted_name_refuses_in_any_other_field(self, field, name, _value, other):
        if other == field:
            pytest.skip("its own field is the accepting case")
        value = "binding:x" if other != "literal_values" else "1"
        with pytest.raises(ProfileContractError, match="an unknown raw environment name") as exc:
            pf.validate_technical_config(technical_config(environment=self._entry(other, name, value)))
        assert f"admits {name} only in {field}" in str(exc.value)

    @pytest.mark.parametrize("field", pf.ENVIRONMENT_RAW_FIELDS)
    @pytest.mark.parametrize("name", UNKNOWN)
    def test_an_unknown_raw_name_refuses_in_every_field(self, field, name):
        value = "binding:x" if field != "literal_values" else "1"
        with pytest.raises(ProfileContractError, match="an unknown raw environment name"):
            pf.validate_technical_config(technical_config(environment=self._entry(field, name, value)))

    @pytest.mark.parametrize("field", pf.ENVIRONMENT_RAW_FIELDS)
    @pytest.mark.parametrize("name", targets.environment_names())
    def test_a_registered_variable_refuses_in_every_field(self, field, name):
        value = "binding:x" if field != "literal_values" else "1"
        with pytest.raises(ProfileContractError, match="which registered parameter") as exc:
            pf.validate_technical_config(technical_config(environment=self._entry(field, name, value)))
        assert targets.environment_owner(name) in str(exc.value)

    @pytest.mark.parametrize("name", targets.environment_names())
    def test_an_owner_refusal_is_not_an_unknown_name_refusal(self, name):
        with pytest.raises(ProfileContractError) as exc:
            pf.validate_technical_config(
                technical_config(environment=environment(literal_values={name: "marlin"}))
            )
        assert "unknown raw environment name" not in str(exc.value)

    def test_deliberately_unset_admits_nothing_at_all(self):
        assert pf.RAW_ENVIRONMENT_ADMISSION["deliberately_unset"] == ()

    @pytest.mark.parametrize("name", ["HF_HUB_OFFLINE", "VLLM_USE_V2_MODEL_RUNNER"])
    def test_no_prefix_or_family_grants_admission(self, name):
        """Neither an HF_ nor a VLLM_ prefix admits anything; only the exact table does."""
        with pytest.raises(ProfileContractError):
            pf.validate_technical_config(
                technical_config(environment=environment(deliberately_unset=[name]))
            )

    def test_a_non_semantic_literal_is_still_free(self):
        config = technical_config(environment=environment(literal_values={"HF_HUB_OFFLINE": "1"}))
        assert pf.validate_technical_config(config)


class TestReadinessPolicyIsClosed:
    def test_the_default_policy_validates(self):
        assert pf.validate_profile(profile())

    def test_an_open_mapping_is_no_longer_accepted(self):
        record = profile(readiness_policy={"anything": [1, 2, {"nested": True}]})
        with pytest.raises(ProfileContractError, match="readiness_policy has unknown field"):
            pf.validate_profile(record)

    def test_a_malformed_response_check_is_refused(self):
        record = profile(readiness_policy=readiness(
            response_check={"kind": "REGEX", "pattern": "([", "pointer": None, "expected": None}
        ))
        with pytest.raises(ProfileContractError, match="not a valid regular expression"):
            pf.validate_profile(record)

    @pytest.mark.parametrize("field", ["validation_expectations", "readiness_policy"])
    def test_a_block_must_be_a_mapping(self, field):
        record = profile(**{field: ["not", "a", "mapping"]})
        with pytest.raises(ProfileContractError, match="must be a mapping"):
            pf.validate_profile(record)

    def test_the_policy_is_part_of_the_record_id_but_not_the_startup_hash(self):
        config = technical_config()
        first = profile(config=copy.deepcopy(config))
        second = profile(config=copy.deepcopy(config), readiness_policy=readiness(path="/health_generate"))
        assert pf.validate_profile(first) and pf.validate_profile(second)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["profile_record_id"] != second["profile_record_id"]


class TestOpenBlocks:
    def test_resource_limits_is_open(self):
        assert pf.validate_technical_config(
            technical_config(resource_limits={"memory_bytes": 137438953472})
        )

    def test_an_open_block_must_still_be_canonicalizable(self):
        # Set after sealing: a set cannot be hashed, so the id could not be computed for it
        # either. The validator must reject it as a typed contract failure first.
        config = technical_config()
        config["resource_limits"] = {"bad": {1, 2}}
        with pytest.raises(ProfileContractError, match="not canonicalizable"):
            pf.validate_technical_config(config)

    def test_an_unknown_risk_control_is_refused(self):
        record = profile(risk_controls={"unknown_watch": {}})
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_profile(record)
