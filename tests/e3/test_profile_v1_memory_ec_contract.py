# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Profile v1 Memory and EC Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ProfileV1MemoryEcTests"
# FilePath: "tests/e3/test_profile_v1_memory_ec_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the tiered UMA/KV memory controls, freeze watch and the E3/EC
#   comparison of rule id, canonical deployment projection and digest.
# Version: "0.1.0"
# DocID: "28e8b27a2748342bbdfa9f8cefa8e4128856303e2d6795b83faea3a18a5a6ec4"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.Targets", "E3.LlmacContracts.CorpusV2TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.Llmac.Identity"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import applicability as ap
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts.profile_v1 import ProfileContractError

from .corpus_v2_test_support import applicability
from .profile_v1_test_support import (
    GMU,
    technical_config,
    evidence,
    decision,
    profile,
)


class TestMemoryControls:
    def _elevated(self, value, records, *, watch=True, kind="GUIDANCE_FACT"):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": value}})
        controls = (
            {
                "uma_freeze_watch": {
                    "enabled": True,
                    "monitored_target_key": GMU,
                    "abort_policy_ref": "policy:uma-abort-v1",
                }
            }
            if watch
            else {}
        )
        return profile(
            config=config,
            decision_map={
                "parameters." + GMU: decision([r["record_id"] for r in records], kind=kind)
            },
            risk_controls=controls,
        )

    @pytest.mark.parametrize("value", [0.0, 0.5, 0.8, 0.85])
    def test_the_regular_range_needs_no_controls(self, value):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": value}})
        assert pf.validate_profile(profile(config=config))

    def test_0_85_is_accepted_without_elevated_controls(self):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.85}})
        assert pf.validate_profile(profile(config=config))

    def test_0_92_is_accepted_with_qualifying_evidence_and_watch(self):
        one = evidence(value=0.92)
        record = self._elevated(0.92, [one])
        assert pf.validate_profile(record, [one])

    def test_0_92_is_refused_without_a_watch(self):
        one = evidence(value=0.92)
        record = self._elevated(0.92, [one], watch=False)
        with pytest.raises(ProfileContractError, match="requires risk_controls.uma_freeze_watch"):
            pf.validate_profile(record, [one])

    def test_0_92_is_refused_without_qualifying_evidence(self):
        record = self._elevated(0.92, [], kind="CONTRACT_DEFAULT")
        with pytest.raises(ProfileContractError, match="no referenced evidence qualifies"):
            pf.validate_profile(record, [])

    @pytest.mark.parametrize("value", [0.951, 0.96, 1.0])
    def test_above_0_95_is_refused_unconditionally(self, value):
        one = evidence(value=value)
        record = self._elevated(value, [one])
        with pytest.raises(ProfileContractError, match="exceeds the physical maximum"):
            pf.validate_profile(record, [one])

    def test_0_95_is_the_last_admissible_value(self):
        one = evidence(value=0.95)
        record = self._elevated(0.95, [one])
        assert pf.validate_profile(record, [one])

    def test_version_unspecified_evidence_alone_cannot_authorize(self):
        one = evidence(
            value=0.92, applicability=applicability(version={"scope": "UNSPECIFIED"})
        )
        record = self._elevated(0.92, [one])
        with pytest.raises(ProfileContractError, match="no referenced evidence qualifies"):
            pf.validate_profile(record, [one])

    def test_evidence_for_another_platform_does_not_qualify(self):
        one = evidence(value=0.92, applicability=applicability(device_class="proart_p16"))
        record = self._elevated(0.92, [one])
        with pytest.raises(ProfileContractError, match="no referenced evidence qualifies"):
            pf.validate_profile(record, [one])

    def test_evidence_for_every_platform_class_qualifies(self):
        """A selector naming every class reaches this profile's class; Applicability decides."""
        one = evidence(value=0.92, applicability=applicability(device_class="ALL"))
        record = self._elevated(0.92, [one])
        assert pf.validate_profile(record, [one])

    def test_an_unspecified_runtime_version_still_does_not_qualify(self):
        one = evidence(
            value=0.92, applicability=applicability(version={"scope": "UNSPECIFIED"})
        )
        record = self._elevated(0.92, [one])
        with pytest.raises(ProfileContractError, match="no referenced evidence qualifies"):
            pf.validate_profile(record, [one])

    def test_the_profile_delegates_reach_and_capability_to_applicability(self, monkeypatch):
        """Both questions leave the Profile; neither selector token is answered locally."""
        asked = []
        reach, capable = ap.matches_device_class, ap.classify_authorization
        monkeypatch.setattr(
            pf, "matches_device_class",
            lambda value, device_class: asked.append(("reach", device_class)) or reach(value, device_class),
        )
        monkeypatch.setattr(
            pf, "classify_authorization",
            lambda value: asked.append(("capability", None)) or capable(value),
        )
        one = evidence(value=0.92)
        record = self._elevated(0.92, [one])
        assert pf.validate_profile(record, [one])
        assert asked == [("reach", "dgx_spark"), ("capability", None)]

    def test_evidence_for_another_value_does_not_qualify(self):
        one = evidence(value=0.9)
        record = self._elevated(0.92, [one])
        with pytest.raises(ProfileContractError, match="no referenced evidence qualifies"):
            pf.validate_profile(record, [one])

    def test_evidence_for_another_target_does_not_qualify(self):
        one = evidence(target_key="vllm.quantization", claim_kind="FACT", value="modelopt")
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.92}})
        record = profile(
            config=config,
            decision_map={"parameters." + GMU: decision([one["record_id"]])},
            risk_controls={
                "uma_freeze_watch": {
                    "enabled": True,
                    "monitored_target_key": GMU,
                    "abort_policy_ref": "policy:uma-abort-v1",
                }
            },
        )
        with pytest.raises(ProfileContractError, match="whose target does not match this path"):
            pf.validate_profile(record, [one])

    def test_a_same_platform_empirical_observation_qualifies(self):
        one = evidence(value=0.92, claim_kind="FACT", observation_kind="EMPIRICAL_OBSERVATION")
        record = self._elevated(0.92, [one], kind="EMPIRICAL_OBSERVATION")
        assert pf.validate_profile(record, [one])

    def test_an_operator_override_by_an_operator_qualifies(self):
        one = evidence(
            value=0.92,
            claim_kind="FACT",
            observation_kind="OPERATOR_OVERRIDE",
            authority={"kind": "OPERATOR", "id": "operator:mirko"},
        )
        record = self._elevated(0.92, [one], kind="OPERATOR_OVERRIDE")
        assert pf.validate_profile(record, [one])

    def test_an_operator_override_without_operator_authority_does_not_qualify(self):
        # The decision itself is supported by a plain guidance fact, so the refusal that
        # surfaces is the memory rule, not the decision-kind rule.
        support = evidence(value=0.92, claim_kind="FACT", observation_kind="GUIDANCE_FACT")
        override = evidence(value=0.92, claim_kind="FACT", observation_kind="OPERATOR_OVERRIDE")
        record = self._elevated(0.92, [support, override], kind="GUIDANCE_FACT")
        with pytest.raises(ProfileContractError, match="no referenced evidence qualifies"):
            pf.validate_profile(record, [support, override])

    def test_community_authority_is_not_disqualifying(self):
        # The operator ruling: reproducible Spark evidence beats a generic vendor recipe.
        one = evidence(
            value=0.92, authority={"kind": "COMMUNITY_AUTHOR", "id": "github:ocicek"}
        )
        record = self._elevated(0.92, [one])
        assert pf.validate_profile(record, [one])

    def test_the_watch_must_monitor_the_elevated_key(self):
        one = evidence(value=0.92)
        record = self._elevated(0.92, [one])
        record["risk_controls"]["uma_freeze_watch"]["monitored_target_key"] = "vllm.quantization"
        record["profile_record_id"] = pf.compute_profile_record_id(record)
        with pytest.raises(ProfileContractError, match="monitored_target_key must be"):
            pf.validate_profile(record, [one])

    def test_the_watch_must_be_enabled(self):
        one = evidence(value=0.92)
        record = self._elevated(0.92, [one])
        record["risk_controls"]["uma_freeze_watch"]["enabled"] = False
        record["profile_record_id"] = pf.compute_profile_record_id(record)
        with pytest.raises(ProfileContractError, match="enabled must be exactly true"):
            pf.validate_profile(record, [one])

    def test_risk_controls_are_not_a_startup_hash_input(self):
        one = evidence(value=0.92)
        with_watch = self._elevated(0.92, [one])
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.92}})
        assert with_watch["startup_profile_hash"] == pf.startup_profile_hash(config)

    def test_the_governed_targets_are_an_explicit_semantic_subset(self):
        assert pf.MEMORY_FRACTION_TARGETS == (
            "sglang.mem_fraction_static",
            "trtllm.kv_cache_free_gpu_memory_fraction",
            "vllm.gpu_memory_utilization",
        )

    @pytest.mark.parametrize("key", pf.MEMORY_FRACTION_TARGETS)
    def test_every_governed_target_is_registered_free_and_a_fraction(self, key):
        from Gepetto.E3.llmac.contracts import targets as tg

        definition = tg.require_free_profile_parameter(key)
        assert definition.value_contract == "FRACTION"

    def test_the_import_time_guard_rejects_an_ungovernable_target(self, monkeypatch):
        monkeypatch.setattr(pf, "MEMORY_FRACTION_TARGETS", ("vllm.max_num_batched_tokens",))
        with pytest.raises(ProfileContractError, match="must carry the FRACTION value contract"):
            pf._assert_memory_targets_are_governable()

    def test_the_import_time_guard_rejects_an_unregistered_target(self, monkeypatch):
        monkeypatch.setattr(pf, "MEMORY_FRACTION_TARGETS", ("vllm.not_a_knob",))
        with pytest.raises(ProfileContractError, match="not a free profile parameter"):
            pf._assert_memory_targets_are_governable()

    def test_the_tier_boundaries_are_immutable(self):
        with pytest.raises(TypeError):
            pf.MEMORY_TIERS["regular_max"] = 0.99
        one = evidence(value=0.92)
        with pytest.raises(ProfileContractError, match="requires risk_controls.uma_freeze_watch"):
            pf.validate_profile(self._elevated(0.92, [one], watch=False), [one])

    def test_a_new_tier_cannot_be_injected(self):
        with pytest.raises(TypeError):
            pf.MEMORY_TIERS["absolute_max"] = 2.0
        one = evidence(value=0.96)
        with pytest.raises(ProfileContractError, match="exceeds the physical maximum"):
            pf.validate_profile(self._elevated(0.96, [one]), [one])


class TestFreezeWatchIsAlwaysValidated:
    def _with_watch(self, watch, *, value=0.8):
        config = technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": value}})
        return profile(config=config, risk_controls={"uma_freeze_watch": watch})

    def _watch(self, **overrides):
        watch = {
            "enabled": True,
            "monitored_target_key": GMU,
            "abort_policy_ref": "policy:uma-abort-v1",
        }
        watch.update(overrides)
        return watch

    def test_no_watch_and_no_elevation_is_valid(self):
        assert pf.validate_profile(profile())

    def test_a_well_formed_watch_in_the_regular_range_is_valid(self):
        assert pf.validate_profile(self._with_watch(self._watch()))

    @pytest.mark.parametrize("value", [0.5, 0.8, 0.85])
    def test_a_disabled_watch_fails_even_in_the_regular_range(self, value):
        with pytest.raises(ProfileContractError, match="enabled must be exactly true"):
            pf.validate_profile(self._with_watch(self._watch(enabled=False), value=value))

    @pytest.mark.parametrize("value", [0.5, 0.85])
    def test_a_wrong_key_watch_fails_even_in_the_regular_range(self, value):
        with pytest.raises(ProfileContractError, match="monitored_target_key must be one of"):
            pf.validate_profile(
                self._with_watch(self._watch(monitored_target_key="vllm.quantization"), value=value)
            )

    def test_a_watch_on_a_memory_key_the_config_does_not_set_fails(self):
        with pytest.raises(ProfileContractError, match="must name an EXPLICIT parameter"):
            pf.validate_profile(
                self._with_watch(self._watch(monitored_target_key="sglang.mem_fraction_static"))
            )

    def test_a_watch_on_a_runtime_default_parameter_fails(self):
        config = technical_config(parameters={GMU: {"mode": "RUNTIME_DEFAULT"}})
        record = profile(config=config, risk_controls={"uma_freeze_watch": self._watch()})
        with pytest.raises(ProfileContractError, match="must name an EXPLICIT parameter"):
            pf.validate_profile(record)

    @pytest.mark.parametrize("ref", ["a policy", "pol=icy", "", 7])
    def test_a_malformed_abort_reference_fails_in_the_regular_range(self, ref):
        with pytest.raises(ProfileContractError, match="abort_policy_ref"):
            pf.validate_profile(self._with_watch(self._watch(abort_policy_ref=ref)))

    @pytest.mark.parametrize("field", pf.FREEZE_WATCH_FIELDS)
    def test_every_watch_field_is_required_in_the_regular_range(self, field):
        watch = self._watch()
        del watch[field]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(self._with_watch(watch))

    def test_an_unknown_watch_field_fails_in_the_regular_range(self):
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_profile(self._with_watch(self._watch(note="why")))



class TestEcComputability:
    def test_the_projection_is_a_deep_copy(self):
        record = profile()
        projection = pf.deployment_projection(record)
        projection["backend"] = "mutated"
        projection["parallelism"]["tensor_parallel_size"] = 8
        assert record["technical_config"]["backend"] == "vllm"
        assert record["technical_config"]["parallelism"]["tensor_parallel_size"] == 1

    def test_an_independently_hashed_projection_matches(self):
        record = profile()
        projection = pf.deployment_projection(record)
        from Gepetto.E3.llmac.identity import sha256_id

        assert sha256_id(projection) == record["startup_profile_hash"]

    def test_an_identical_deployment_matches_the_baseline(self):
        record = profile()
        projection = pf.deployment_projection(record)
        assert (
            pf.compare_with_deployed(
                record,
                deployed_projection=projection,
                deployed_hash=record["startup_profile_hash"],
            )
            == pf.MATCHES_DEPLOYED_BASELINE
        )

    def test_a_different_but_valid_config_differs(self):
        record = profile()
        other = pf.deployment_projection(record)
        other["backend"] = "marlin"
        from Gepetto.E3.llmac.identity import sha256_id

        assert (
            pf.compare_with_deployed(
                record, deployed_projection=other, deployed_hash=sha256_id(other)
            )
            == pf.DIFFERS_REVIEW_ELIGIBLE
        )

    def test_a_rule_mismatch_is_not_comparable(self):
        record = profile()
        assert (
            pf.compare_with_deployed(
                record,
                deployed_projection=pf.deployment_projection(record),
                deployed_hash=record["startup_profile_hash"],
                deployed_rule="llmac-startup-profile@v2",
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_projection_with_another_rule_is_not_comparable(self):
        record = profile()
        other = pf.deployment_projection(record)
        other["hash_rule"] = "llmac-startup-profile@v2"
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=other, deployed_hash=record["startup_profile_hash"]
            )
            == pf.NOT_COMPARABLE
        )

    @pytest.mark.parametrize("projection", [None, 7, "config", []])
    def test_a_non_mapping_projection_is_not_comparable(self, projection):
        record = profile()
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=projection, deployed_hash=record["startup_profile_hash"]
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_non_canonical_projection_is_not_comparable(self):
        record = profile()
        other = pf.deployment_projection(record)
        other["resource_limits"] = {"cpus": {1, 2}}
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=other, deployed_hash=record["startup_profile_hash"]
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_deployed_hash_that_does_not_reproduce_is_stale(self):
        record = profile()
        assert (
            pf.compare_with_deployed(
                record,
                deployed_projection=pf.deployment_projection(record),
                deployed_hash="0" * 64,
            )
            == pf.STALE
        )

    def test_an_invalid_local_config_is_not_comparable(self):
        record = profile()
        record["technical_config"]["backend"] = "two words"
        assert (
            pf.compare_with_deployed(
                record,
                deployed_projection=pf.deployment_projection(record),
                deployed_hash=record["startup_profile_hash"],
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_local_hash_that_does_not_reproduce_is_not_comparable(self):
        record = profile()
        projection = pf.deployment_projection(record)
        record["startup_profile_hash"] = "0" * 64
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=projection, deployed_hash="0" * 64
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_structurally_invalid_deployed_projection_is_not_comparable(self):
        from Gepetto.E3.llmac.identity import sha256_id

        record = profile()
        other = pf.deployment_projection(record)
        other["parallelism"]["tensor_parallel_size"] = 0  # canonical, self-hashed, invalid
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=other, deployed_hash=sha256_id(other)
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_deployed_projection_with_a_forbidden_field_is_not_comparable(self):
        from Gepetto.E3.llmac.identity import sha256_id

        record = profile()
        other = pf.deployment_projection(record)
        other["device_id"] = "spark-509a"
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=other, deployed_hash=sha256_id(other)
            )
            == pf.NOT_COMPARABLE
        )

    def test_a_valid_projection_with_a_wrong_hash_is_stale_not_differs(self):
        record = profile()
        other = pf.deployment_projection(record)
        other["backend"] = "marlin"
        assert (
            pf.compare_with_deployed(
                record, deployed_projection=other, deployed_hash="0" * 64
            )
            == pf.STALE
        )

    def test_comparison_does_not_mutate_the_deployed_projection(self):
        record = profile()
        projection = pf.deployment_projection(record)
        before = copy.deepcopy(projection)
        pf.compare_with_deployed(
            record,
            deployed_projection=projection,
            deployed_hash=record["startup_profile_hash"],
        )
        assert projection == before

    def test_every_declared_outcome_is_reachable(self):
        assert set(pf.COMPARISON_OUTCOMES) == {
            pf.MATCHES_DEPLOYED_BASELINE,
            pf.DIFFERS_REVIEW_ELIGIBLE,
            pf.NOT_COMPARABLE,
            pf.STALE,
        }

    def test_comparison_does_not_mutate_the_profile(self):
        record = profile()
        before = copy.deepcopy(record)
        pf.compare_with_deployed(
            record,
            deployed_projection=pf.deployment_projection(record),
            deployed_hash=record["startup_profile_hash"],
        )
        assert record == before
