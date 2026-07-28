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
#   Contract tests for the closed validation_expectations block: the two parser activation
#   axes and the backend axis, their exact evidence targets, quantization match modes, the
#   two evaluators and the hash boundary that keeps expectations out of startup identity.
# Version: "0.1.0"
# DocID: "79512b3a3cdc971c526451a5777a3a4c168942a91572b57756683ec08e49b39c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ParserConfigV1", "E3.LlmacContracts.CorpusV2TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.Llmac.Identity"]
# DependsOn: ["pip:pytest"]
# ---

import copy
import dataclasses
import types

import pytest

from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.profile_v1 import ProfileContractError
from Gepetto.E3.llmac.identity import SERVED_MODEL_NAME_RULE

from .corpus_v2_test_support import derived_record, source_record
from .profile_v1_test_support import (
    BACKEND_TARGET,
    LEGACY_PARSER_TARGET,
    REASONING_TARGET,
    RECORD_A,
    TOOL_CALL_TARGET,
    activation,
    expectations,
    parser_axis,
    parser_config,
    profile,
    technical_config,
)

# The three axes an expectation may speak about; the two parser axes are the split.
AXES = (pc.REASONING_AXIS, pc.TOOL_CALL_AXIS, "backend")
TARGETS = {
    pc.REASONING_AXIS: REASONING_TARGET,
    pc.TOOL_CALL_AXIS: TOOL_CALL_TARGET,
    "backend": BACKEND_TARGET,
}
PARSER_AXIS_TARGETS = [(pc.REASONING_AXIS, REASONING_TARGET), (pc.TOOL_CALL_AXIS, TOOL_CALL_TARGET)]


def active_config(**overrides):
    """Both parser axes on, so every axis has a token to bind and compare."""
    fields = {
        "parser_config": parser_config(
            reasoning=parser_axis(pc.MODE_BUILTIN, parser_id="super_v3"),
            tool_call=parser_axis(
                pc.MODE_BUILTIN, parser_id="qwen3_coder", tool_choice=pc.TOOL_CHOICE_ENABLED
            ),
        )
    }
    fields.update(overrides)
    return technical_config(**fields)


ACTIVE = active_config()
REQUESTED = {field: pf.requested_activation_value(field, ACTIVE) for field in AXES}


def active_expectations(**overrides):
    block = expectations(
        reasoning_parser=activation(REQUESTED[pc.REASONING_AXIS]),
        tool_call_parser=activation(REQUESTED[pc.TOOL_CALL_AXIS]),
    )
    block.update(overrides)
    return block


def active_profile(**overrides):
    kwargs = {"config": copy.deepcopy(ACTIVE), "validation_expectations": active_expectations()}
    kwargs.update(overrides)
    return profile(**kwargs)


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

    def test_an_active_profile_validates(self):
        record = active_profile()
        assert pf.validate_profile(record) is record

    def test_the_block_is_exactly_five_fields(self):
        assert pf.VALIDATION_EXPECTATION_FIELDS == (
            "reasoning_parser",
            "tool_call_parser",
            "backend",
            "quantization",
            "served_model_name_rule",
        )

    def test_the_singular_parser_expectation_is_gone(self):
        assert "parser" not in pf.VALIDATION_EXPECTATION_FIELDS
        assert "parser" not in pf.ACTIVATION_EVIDENCE_TARGETS

    @pytest.mark.parametrize("field", pf.VALIDATION_EXPECTATION_FIELDS)
    def test_every_field_is_required(self, field):
        block = active_expectations()
        del block[field]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(active_profile(validation_expectations=block))

    def test_an_unknown_field_is_refused(self):
        block = active_expectations(readiness_probe={"path": "/health"})
        with pytest.raises(ProfileContractError, match="unknown field"):
            pf.validate_profile(active_profile(validation_expectations=block))

    @pytest.mark.parametrize("field", AXES)
    def test_an_activation_expectation_is_exactly_three_fields(self, field):
        block = active_expectations(**{field: activation(REQUESTED[field])})
        block[field]["notes"] = "why"
        with pytest.raises(ProfileContractError, match=f"validation_expectations.{field} has unknown field"):
            pf.validate_profile(active_profile(validation_expectations=block))

    @pytest.mark.parametrize("field", AXES)
    @pytest.mark.parametrize("name", pf.ACTIVATION_EXPECTATION_FIELDS)
    def test_every_activation_field_is_required(self, field, name):
        block = active_expectations(**{field: activation(REQUESTED[field])})
        del block[field][name]
        with pytest.raises(ProfileContractError, match="missing required field"):
            pf.validate_profile(active_profile(validation_expectations=block))

    @pytest.mark.parametrize("value", ["--parser hermes", "two words", "", 7, None, True])
    def test_a_requested_value_must_be_a_strict_token(self, value):
        block = active_expectations(backend={
            "requested_value": value,
            "confirmation_mode": "REQUIRED",
            "evidence_record_ids": [],
        })
        with pytest.raises(ProfileContractError, match="requested_value"):
            pf.validate_profile(active_profile(validation_expectations=block))

    def test_the_three_confirmation_modes_are_closed(self):
        assert pf.CONFIRMATION_MODES == ("KNOWN_UNOBSERVABLE", "NOT_APPLICABLE", "REQUIRED")

    @pytest.mark.parametrize("mode", pf.CONFIRMATION_MODES)
    def test_every_confirmation_mode_validates(self, mode):
        block = active_expectations(backend=activation("vllm", mode=mode))
        assert pf.validate_profile(active_profile(validation_expectations=block))

    @pytest.mark.parametrize("mode", ["PASS", "OPTIONAL", "required", "", None])
    def test_an_unknown_confirmation_mode_is_refused(self, mode):
        block = active_expectations(backend=activation("vllm", mode=mode))
        with pytest.raises(ProfileContractError, match="confirmation_mode must be one of"):
            pf.validate_profile(active_profile(validation_expectations=block))


class TestExpectationsBindToConfig:
    def test_the_default_expectations_mirror_the_configuration(self):
        record = profile()
        config, block = record["technical_config"], record["validation_expectations"]
        for field in AXES:
            assert block[field]["requested_value"] == pf.requested_activation_value(field, config)

    @pytest.mark.parametrize("field", AXES)
    @pytest.mark.parametrize("mode", pf.CONFIRMATION_MODES)
    def test_a_mismatch_is_refused_in_every_mode(self, field, mode):
        block = active_expectations(**{field: activation("mismatched", mode=mode)})
        with pytest.raises(
            ProfileContractError,
            match=f"validation_expectations.{field}.requested_value must equal the configured value",
        ):
            pf.validate_profile(active_profile(validation_expectations=block))

    def test_a_configuration_change_the_expectation_did_not_follow_is_refused(self):
        config = active_config(backend="marlin")
        with pytest.raises(ProfileContractError, match="validation_expectations.backend"):
            pf.validate_profile(active_profile(config=config))

    def test_a_parser_change_the_expectation_did_not_follow_is_refused(self):
        config = active_config(
            parser_config=parser_config(
                reasoning=parser_axis(pc.MODE_BUILTIN, parser_id="deepseek_r1"),
                tool_call=parser_axis(
                    pc.MODE_BUILTIN, parser_id="qwen3_coder", tool_choice=pc.TOOL_CHOICE_ENABLED
                ),
            )
        )
        with pytest.raises(
            ProfileContractError, match="validation_expectations.reasoning_parser.requested_value"
        ):
            pf.validate_profile(active_profile(config=config))

    def test_an_expectation_that_follows_the_configuration_validates(self):
        config = active_config(backend="marlin")
        block = active_expectations(backend=activation("marlin"))
        assert pf.validate_profile(active_profile(config=config, validation_expectations=block))

    @pytest.mark.parametrize(
        "field,other", [(pc.REASONING_AXIS, pc.TOOL_CALL_AXIS), (pc.TOOL_CALL_AXIS, pc.REASONING_AXIS)]
    )
    def test_the_other_axis_value_does_not_satisfy_the_binding(self, field, other):
        block = active_expectations(**{field: activation(REQUESTED[other])})
        with pytest.raises(ProfileContractError, match=f"validation_expectations.{field}.requested_value"):
            pf.validate_profile(active_profile(validation_expectations=block))

    def test_the_binding_reads_the_configuration_not_the_evidence(self):
        one = activation_record(REASONING_TARGET, REQUESTED[pc.REASONING_AXIS])
        block = active_expectations(
            reasoning_parser=activation("mismatched", record_ids=[one["record_id"]])
        )
        with pytest.raises(ProfileContractError, match="must equal the configured value"):
            pf.validate_profile(active_profile(validation_expectations=block), [one])


class TestDisabledAxisExpectations:
    @pytest.mark.parametrize("field", [pc.REASONING_AXIS, pc.TOOL_CALL_AXIS])
    def test_a_disabled_axis_requests_nothing(self, field):
        record = profile()
        assert record["technical_config"]["parser_config"][field]["mode"] == pc.MODE_DISABLED
        assert record["validation_expectations"][field]["requested_value"] is None

    @pytest.mark.parametrize("field", [pc.REASONING_AXIS, pc.TOOL_CALL_AXIS])
    def test_a_disabled_axis_may_not_state_a_requested_value(self, field):
        block = expectations(**{field: activation("hermes", mode="NOT_APPLICABLE")})
        with pytest.raises(ProfileContractError, match="requested_value must be null because"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("field", [pc.REASONING_AXIS, pc.TOOL_CALL_AXIS])
    @pytest.mark.parametrize("mode", ["REQUIRED", "KNOWN_UNOBSERVABLE"])
    def test_a_disabled_axis_confirms_nothing(self, field, mode):
        block = expectations(**{field: activation(None, mode=mode)})
        with pytest.raises(ProfileContractError, match="must be NOT_APPLICABLE because"):
            pf.validate_profile(profile(validation_expectations=block))

    @pytest.mark.parametrize("field", [pc.REASONING_AXIS, pc.TOOL_CALL_AXIS])
    def test_an_enabled_axis_may_not_leave_the_expectation_null(self, field):
        block = active_expectations(**{field: activation(None, mode="NOT_APPLICABLE")})
        with pytest.raises(ProfileContractError, match="requested_value must be a strict token"):
            pf.validate_profile(active_profile(validation_expectations=block))

    def test_one_axis_may_be_on_while_the_other_is_off(self):
        config = technical_config(
            parser_config=parser_config(
                reasoning=parser_axis(pc.MODE_BUILTIN, parser_id="super_v3"),
                tool_call=parser_axis(tool_choice=pc.TOOL_CHOICE_DISABLED),
            )
        )
        block = expectations(reasoning_parser=activation("super_v3"))
        assert pf.validate_profile(profile(config=config, validation_expectations=block))


class TestExpectationEvidence:
    def _profile(self, field, records, ids=None):
        block = active_expectations(**{
            field: activation(
                REQUESTED[field],
                record_ids=[r["record_id"] for r in records] if ids is None else ids,
            )
        })
        return active_profile(validation_expectations=block)

    @pytest.mark.parametrize("field", AXES)
    def test_an_expectation_accepts_evidence_on_its_own_activation_target(self, field):
        one = activation_record(TARGETS[field])
        assert pf.validate_profile(self._profile(field, [one]), [one])

    @pytest.mark.parametrize("field", AXES)
    @pytest.mark.parametrize("foreign", AXES)
    def test_only_the_exact_successor_target_may_vouch(self, field, foreign):
        if field == foreign:
            pytest.skip("the axis's own target is the accepting case")
        one = activation_record(TARGETS[foreign])
        with pytest.raises(ProfileContractError, match="must reference runtime."):
            pf.validate_profile(self._profile(field, [one]), [one])

    @pytest.mark.parametrize("field,target", PARSER_AXIS_TARGETS)
    def test_broad_legacy_activation_evidence_cannot_vouch_directly(self, field, target):
        legacy = activation_record(LEGACY_PARSER_TARGET, REQUESTED[field])
        with pytest.raises(ProfileContractError, match=f"must reference {target} records"):
            pf.validate_profile(self._profile(field, [legacy]), [legacy])

    @pytest.mark.parametrize("field,target", PARSER_AXIS_TARGETS)
    def test_a_derived_assertion_on_the_axis_carries_the_legacy_record(self, field, target):
        legacy = activation_record(LEGACY_PARSER_TARGET, REQUESTED[field])
        bridge = derived_record(
            inputs=[legacy["record_id"]],
            target_key=target,
            claim={"kind": "FACT", "value": REQUESTED[field]},
            derivation_rule="rule:parser-axis-from-legacy-activation@v1",
        )
        assert pf.validate_profile(self._profile(field, [bridge]), [legacy, bridge])

    @pytest.mark.parametrize("field,target", PARSER_AXIS_TARGETS)
    def test_a_derivation_whose_legacy_input_is_missing_is_refused(self, field, target):
        legacy = activation_record(LEGACY_PARSER_TARGET, REQUESTED[field])
        bridge = derived_record(
            inputs=[legacy["record_id"]],
            target_key=target,
            claim={"kind": "FACT", "value": REQUESTED[field]},
            derivation_rule="rule:parser-axis-from-legacy-activation@v1",
        )
        with pytest.raises(ProfileContractError, match="whose input\\(s\\) do not resolve"):
            pf.validate_profile(self._profile(field, [bridge]), [bridge])

    def test_an_unrelated_target_cannot_vouch(self):
        one = source_record()
        with pytest.raises(ProfileContractError, match="must reference runtime.reasoning_parser_activation"):
            pf.validate_profile(self._profile(pc.REASONING_AXIS, [one]), [one])

    def test_an_unresolvable_evidence_id_is_refused(self):
        with pytest.raises(ProfileContractError, match="references unknown record"):
            pf.validate_profile(self._profile(pc.REASONING_AXIS, [], ids=[RECORD_A]))

    def test_evidence_ids_must_be_sorted(self):
        one = activation_record(REASONING_TARGET, "hermes")
        two = activation_record(REASONING_TARGET, "llama3-json")
        ids = sorted([one["record_id"], two["record_id"]], reverse=True)
        with pytest.raises(ProfileContractError, match="must be sorted"):
            pf.validate_profile(self._profile(pc.REASONING_AXIS, [], ids=ids), [one, two])

    def test_evidence_ids_must_be_unique(self):
        one = activation_record(REASONING_TARGET)
        ids = [one["record_id"], one["record_id"]]
        with pytest.raises(ProfileContractError, match="must not repeat an id"):
            pf.validate_profile(self._profile(pc.REASONING_AXIS, [], ids=ids), [one])

    def test_an_evidence_id_must_be_a_record_id(self):
        with pytest.raises(ProfileContractError, match="is not a record id"):
            pf.validate_profile(self._profile(pc.REASONING_AXIS, [], ids=["not-a-hash"]))

    def test_no_evidence_is_a_legal_expectation(self):
        assert pf.validate_profile(self._profile(pc.REASONING_AXIS, [], ids=[]))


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

    def test_a_disabled_axis_expectation_never_confirms(self):
        assert pf.confirms(activation(None, mode="NOT_APPLICABLE"), None) is False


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


class TestTheActivationTargetsStayRegistered:
    """An expectation may be confirmed only by an evidence-only behaviour observation, so the
    three targets it names must keep that shape; drift in the registry fails at import."""

    @pytest.mark.parametrize(
        "field,key", sorted(pf.ACTIVATION_EVIDENCE_TARGETS.items()), ids=lambda v: str(v)
    )
    def test_every_activation_target_has_the_required_shape(self, field, key):
        definition = targets.definition(key)
        assert definition.kind == "BEHAVIOR"
        assert definition.profile_destination == "EVIDENCE_ONLY"
        assert definition.value_contract == "IDENTIFIER"

    def test_the_three_axes_are_the_expectation_axes(self):
        assert set(pf.ACTIVATION_EVIDENCE_TARGETS) == {pc.REASONING_AXIS, pc.TOOL_CALL_AXIS, "backend"}

    def test_an_unregistered_target_is_refused(self, monkeypatch):
        monkeypatch.setattr(
            pf, "ACTIVATION_EVIDENCE_TARGETS", {"backend": "runtime.no_such_activation"}
        )
        with pytest.raises(ProfileContractError, match="is not registered"):
            pf._assert_activation_targets_are_evidence_only()

    @pytest.mark.parametrize(
        "attribute,value",
        [
            ("kind", "DEFECT"),
            ("profile_destination", "RUNTIME_PARAMETER"),
            ("value_contract", "BOOLEAN"),
        ],
    )
    def test_a_semantically_changed_target_is_refused(self, monkeypatch, attribute, value):
        """A stub, so the guard's own comparison is what is proven — not the registry's."""
        key = pf.ACTIVATION_EVIDENCE_TARGETS["backend"]
        real = targets.definition
        shape = {"kind": "BEHAVIOR", "profile_destination": "EVIDENCE_ONLY", "value_contract": "IDENTIFIER"}
        shape[attribute] = value
        drifted = types.SimpleNamespace(**shape)
        monkeypatch.setattr(
            targets, "definition", lambda asked: drifted if asked == key else real(asked)
        )
        with pytest.raises(ProfileContractError, match=f"must carry {attribute}"):
            pf._assert_activation_targets_are_evidence_only()

    @pytest.mark.parametrize("attribute", ["kind", "profile_destination"])
    def test_the_registry_itself_also_refuses_a_runtime_parameter_drift(self, attribute):
        """Belt and braces: an activation target cannot even be declared as a launch flag."""
        key = pf.ACTIVATION_EVIDENCE_TARGETS["backend"]
        with pytest.raises(targets.TargetContractError):
            dataclasses.replace(targets.definition(key), **{attribute: "RUNTIME_PARAMETER"})
