# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Profile v1 Validation Expectations Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ProfileV1ExpectationsTests"
# FilePath: "tests/e3/test_profile_v1_expectations_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the closed validation_expectations block: activation expectations
#   and their evidence targets, quantization match modes, the two evaluators and the
#   hash boundary that keeps expectations out of the startup identity.
# Version: "0.1.0"
# DocID: "79512b3a3cdc971c526451a5777a3a4c168942a91572b57756683ec08e49b39c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.CorpusV2TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.Llmac.Identity"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts.profile_v1 import ProfileContractError
from Gepetto.E3.llmac.identity import SERVED_MODEL_NAME_RULE

from .corpus_v2_test_support import source_record
from .profile_v1_test_support import (
    BACKEND_TARGET,
    PARSER_TARGET,
    RECORD_A,
    activation,
    expectations,
    profile,
    technical_config,
)


# The activation expectations must mirror the configuration, so a fixture that states an
# arbitrary value no longer validates; both come from the same place.
REQUESTED = {field: technical_config()[field] for field in ("parser", "backend")}


def activation_record(target_key, value="hermes"):
    return source_record(
        target_key=target_key,
        claim={"kind": "OBSERVATION", "value": value},
        excerpt=f"detected {value}",
    )


class TestExpectationShape:
    def test_the_default_expectations_validate(self):
        record = profile()
        assert pf.validate_profile(record) is record

    def test_the_block_is_exactly_four_fields(self):
        assert pf.VALIDATION_EXPECTATION_FIELDS == (
            "parser",
            "backend",
            "quantization",
            "served_model_name_rule",
        )

    @pytest.mark.parametrize("field", pf.VALIDATION_EXPECTATION_FIELDS)
    def test_every_field_is_required(self, field):
        block = expectations()
        del block[field]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_an_unknown_field_is_refused(self):
        block = expectations(readiness_probe={"path": "/health"})
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("field", ["parser", "backend"])
    def test_an_activation_expectation_is_exactly_three_fields(self, field):
        block = expectations(**{field: activation(REQUESTED[field])})
        block[field]["notes"] = "why"
        with pytest.raises(ProfileContractError, match=f"validation_expectations.{field} has unknown field"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("field", ["parser", "backend"])
    @pytest.mark.parametrize("name", pf.ACTIVATION_EXPECTATION_FIELDS)
    def test_every_activation_field_is_required(self, field, name):
        block = expectations(**{field: activation(REQUESTED[field])})
        del block[field][name]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("value", ["--parser hermes", "two words", "", 7, None, True])
    def test_a_requested_value_must_be_a_strict_token(self, value):
        block = expectations(parser={
            "requested_value": value,
            "confirmation_mode": "REQUIRED",
            "evidence_record_ids": [],
        })
        with pytest.raises(ProfileContractError, match="requested_value must be a strict token"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_the_three_confirmation_modes_are_closed(self):
        assert pf.CONFIRMATION_MODES == ("KNOWN_UNOBSERVABLE", "NOT_APPLICABLE", "REQUIRED")

    @pytest.mark.parametrize("mode", pf.CONFIRMATION_MODES)
    def test_every_confirmation_mode_validates(self, mode):
        block = expectations(backend=activation("vllm", mode=mode))
        assert pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("mode", ["PASS", "OPTIONAL", "required", "", None])
    def test_an_unknown_confirmation_mode_is_refused(self, mode):
        block = expectations(backend=activation("vllm", mode=mode))
        with pytest.raises(ProfileContractError, match="confirmation_mode must be one of"):
            pf.validate_profile(profile(validation_expectations=block))


class TestExpectationsBindToConfig:
    def test_the_default_expectations_mirror_the_configuration(self):
        record = profile()
        config, block = record["technical_config"], record["validation_expectations"]
        assert block["parser"]["requested_value"] == config["parser"]
        assert block["backend"]["requested_value"] == config["backend"]

    @pytest.mark.parametrize("field", ["parser", "backend"])
    @pytest.mark.parametrize("mode", pf.CONFIRMATION_MODES)
    def test_a_mismatch_is_refused_in_every_mode(self, field, mode):
        block = expectations(**{field: activation("mismatched", mode=mode)})
        with pytest.raises(
            ProfileContractError,
            match=f"validation_expectations.{field}.requested_value must equal technical_config.{field}",
        ):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("field", ["parser", "backend"])
    def test_a_configuration_change_the_expectation_did_not_follow_is_refused(self, field):
        config = technical_config(**{field: "hermes"})
        with pytest.raises(ProfileContractError, match=f"must equal technical_config.{field}"):
            pf.validate_profile(profile(config=config))

    @pytest.mark.parametrize("field", ["parser", "backend"])
    def test_an_expectation_that_follows_the_configuration_validates(self, field):
        config = technical_config(**{field: "hermes"})
        block = expectations(**{field: activation("hermes")})
        assert pf.validate_profile(profile(config=config, validation_expectations=block))

    def test_the_other_activation_value_does_not_satisfy_the_binding(self):
        block = expectations(parser=activation(REQUESTED["backend"]))
        with pytest.raises(ProfileContractError, match="validation_expectations.parser.requested_value"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_the_binding_reads_the_configuration_not_the_evidence(self):
        one = activation_record(PARSER_TARGET, REQUESTED["parser"])
        block = expectations(parser=activation("mismatched", record_ids=[one["record_id"]]))
        with pytest.raises(ProfileContractError, match="must equal technical_config.parser"):
            pf.validate_profile(profile(validation_expectations=block), [one])


class TestExpectationEvidence:
    def _profile(self, field, records, ids=None):
        block = expectations(**{
            field: activation(
                REQUESTED[field],
                record_ids=[r["record_id"] for r in records] if ids is None else ids,
            )
        })
        return profile(validation_expectations=block)

    @pytest.mark.parametrize(
        "field,target", [("parser", PARSER_TARGET), ("backend", BACKEND_TARGET)]
    )
    def test_an_expectation_accepts_evidence_on_its_own_activation_target(self, field, target):
        one = activation_record(target)
        assert pf.validate_profile(self._profile(field, [one]), [one])

    @pytest.mark.parametrize(
        "field,foreign", [("parser", BACKEND_TARGET), ("backend", PARSER_TARGET)]
    )
    def test_the_other_activation_target_cannot_vouch(self, field, foreign):
        one = activation_record(foreign)
        with pytest.raises(ProfileContractError, match="must reference runtime."):
            pf.validate_profile(self._profile(field, [one]), [one])

    def test_an_unrelated_target_cannot_vouch(self):
        one = source_record()
        with pytest.raises(ProfileContractError, match="must reference runtime.parser_activation"):
            pf.validate_profile(self._profile("parser", [one]), [one])

    def test_an_unresolvable_evidence_id_is_refused(self):
        with pytest.raises(ProfileContractError, match="references unknown record"):
            pf.validate_profile(self._profile("parser", [], ids=[RECORD_A]))

    def test_evidence_ids_must_be_sorted(self):
        one = activation_record(PARSER_TARGET, "hermes")
        two = activation_record(PARSER_TARGET, "llama3-json")
        ids = sorted([one["record_id"], two["record_id"]], reverse=True)
        with pytest.raises(ProfileContractError, match="must be sorted"):
            pf.validate_profile(self._profile("parser", [], ids=ids), [one, two])

    def test_evidence_ids_must_be_unique(self):
        one = activation_record(PARSER_TARGET)
        ids = [one["record_id"], one["record_id"]]
        with pytest.raises(ProfileContractError, match="must not repeat an id"):
            pf.validate_profile(self._profile("parser", [], ids=ids), [one])

    def test_an_evidence_id_must_be_a_record_id(self):
        with pytest.raises(ProfileContractError, match="is not a record id"):
            pf.validate_profile(self._profile("parser", [], ids=["not-a-hash"]))

    def test_no_evidence_is_a_legal_expectation(self):
        assert pf.validate_profile(self._profile("parser", [], ids=[]))


class TestQuantizationExpectation:
    def test_the_authoring_default_is_exact_set(self):
        assert pf.quantization_expectation(["nvfp4"]) == {
            "expected_values": ["nvfp4"],
            "match_mode": "EXACT_SET",
        }
        assert pf.QUANTIZATION_MATCH_MODE_DEFAULT == "EXACT_SET"

    def test_the_authoring_helper_sorts(self):
        assert pf.quantization_expectation(["nvfp4", "fp8"])["expected_values"] == ["fp8", "nvfp4"]

    def test_a_serialized_expectation_must_state_its_mode(self):
        block = expectations(quantization={"expected_values": ["nvfp4"]})
        with pytest.raises(ProfileContractError, match="missing required field.*match_mode"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("mode", pf.QUANTIZATION_MATCH_MODES)
    def test_every_match_mode_validates(self, mode):
        block = expectations(quantization=pf.quantization_expectation(["nvfp4"], mode))
        assert pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("mode", ["SUBSET", "exact_set", "", None])
    def test_an_unknown_match_mode_is_refused(self, mode):
        block = expectations(quantization={"expected_values": ["nvfp4"], "match_mode": mode})
        with pytest.raises(ProfileContractError, match="match_mode must be one of"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_expected_values_must_not_be_empty(self):
        block = expectations(quantization=pf.quantization_expectation([]))
        with pytest.raises(ProfileContractError, match="must not be empty"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_expected_values_must_be_sorted(self):
        block = expectations(quantization={"expected_values": ["nvfp4", "fp8"], "match_mode": "ANY"})
        with pytest.raises(ProfileContractError, match="must be sorted"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_expected_values_must_be_unique(self):
        block = expectations(quantization={"expected_values": ["fp8", "fp8"], "match_mode": "ANY"})
        with pytest.raises(ProfileContractError, match="must not repeat a value"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("value", ["two words", "", 4, None])
    def test_expected_values_must_be_tokens(self, value):
        block = expectations(quantization={"expected_values": [value], "match_mode": "ANY"})
        with pytest.raises(ProfileContractError, match="must be a strict token"):
            pf.validate_profile(profile(validation_expectations=block))

    def test_expected_values_must_be_a_list(self):
        block = expectations(quantization={"expected_values": "nvfp4", "match_mode": "ANY"})
        with pytest.raises(ProfileContractError, match="expected_values must be a list"):
            pf.validate_profile(profile(validation_expectations=block))


class TestServedModelNameRule:
    def test_the_rule_is_the_canonical_identity_rule(self):
        assert profile()["validation_expectations"]["served_model_name_rule"] == SERVED_MODEL_NAME_RULE

    @pytest.mark.parametrize("rule", ["gate-served-model-name@v2", "", None, SERVED_MODEL_NAME_RULE.upper()])
    def test_another_rule_is_refused(self, rule):
        block = expectations(served_model_name_rule=rule)
        with pytest.raises(ProfileContractError, match="served_model_name_rule must be"):
            pf.validate_profile(profile(validation_expectations=block))


class TestConfirmationEvaluator:
    def test_required_plus_the_exact_observation_confirms(self):
        assert pf.confirms(activation("hermes"), "hermes") is True

    def test_required_plus_a_different_observation_does_not_confirm(self):
        assert pf.confirms(activation("hermes"), "llama3-json") is False

    @pytest.mark.parametrize("mode", ["KNOWN_UNOBSERVABLE", "NOT_APPLICABLE"])
    def test_a_non_required_mode_never_confirms_even_on_an_exact_match(self, mode):
        assert pf.confirms(activation("hermes", mode=mode), "hermes") is False

    @pytest.mark.parametrize("observed", [None, "", 1, True, ["hermes"]])
    def test_a_non_observation_does_not_confirm(self, observed):
        assert pf.confirms(activation("hermes"), observed) is False


class TestQuantizationEvaluator:
    EXPECTED = ["fp8", "nvfp4"]

    def _expectation(self, mode):
        return pf.quantization_expectation(self.EXPECTED, mode)

    @pytest.mark.parametrize(
        "observed,expected",
        [
            (["fp8", "nvfp4"], True),
            (["nvfp4", "fp8"], True),
            (["fp8"], False),
            (["fp8", "nvfp4", "int4"], False),
            ([], False),
        ],
    )
    def test_exact_set(self, observed, expected):
        assert pf.quantization_matches(self._expectation("EXACT_SET"), observed) is expected

    @pytest.mark.parametrize(
        "observed,expected",
        [
            (["fp8", "nvfp4"], True),
            (["fp8", "int4", "nvfp4"], True),
            (["fp8"], False),
            ([], False),
        ],
    )
    def test_contains_all(self, observed, expected):
        assert pf.quantization_matches(self._expectation("CONTAINS_ALL"), observed) is expected

    @pytest.mark.parametrize(
        "observed,expected",
        [
            (["fp8"], True),
            (["int4", "nvfp4"], True),
            (["int4"], False),
            ([], False),
        ],
    )
    def test_any(self, observed, expected):
        assert pf.quantization_matches(self._expectation("ANY"), observed) is expected

    @pytest.mark.parametrize("observed", [None, "nvfp4", {"nvfp4": True}, 4])
    def test_a_non_list_observation_never_matches(self, observed):
        assert pf.quantization_matches(self._expectation("EXACT_SET"), observed) is False

    def test_an_unevaluable_mode_fails_closed(self):
        with pytest.raises(ProfileContractError, match="is not evaluable"):
            pf.quantization_matches({"expected_values": ["fp8"], "match_mode": "SUBSET"}, ["fp8"])

    def test_neither_input_is_mutated(self):
        expectation = self._expectation("CONTAINS_ALL")
        before = copy.deepcopy(expectation)
        observed = ["nvfp4", "fp8", "int4"]
        assert pf.quantization_matches(expectation, observed) is True
        assert expectation == before
        assert observed == ["nvfp4", "fp8", "int4"]


class TestExpectationHashBoundary:
    def test_expectations_move_the_record_id_but_not_the_startup_hash(self):
        config = technical_config()
        first = profile(config=copy.deepcopy(config))
        second = profile(
            config=copy.deepcopy(config),
            validation_expectations=expectations(quantization=pf.quantization_expectation(["nvfp4"], "ANY")),
        )
        assert pf.validate_profile(first) and pf.validate_profile(second)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["profile_record_id"] != second["profile_record_id"]

    def test_a_confirmation_mode_change_moves_the_record_id_only(self):
        config = technical_config()
        first = profile(config=copy.deepcopy(config))
        second = profile(
            config=copy.deepcopy(config),
            validation_expectations=expectations(
                backend=activation(config["backend"], mode="NOT_APPLICABLE")
            ),
        )
        assert pf.validate_profile(first) and pf.validate_profile(second)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["profile_record_id"] != second["profile_record_id"]

    def test_the_startup_hash_input_carries_no_expectations(self):
        record = profile()
        assert "validation_expectations" not in record["technical_config"]
        assert record["startup_profile_hash"] == pf.startup_profile_hash(record["technical_config"])

    def test_the_record_id_input_carries_the_expectations(self):
        assert "validation_expectations" in pf.profile_content(profile())
