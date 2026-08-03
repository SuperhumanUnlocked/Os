# ---
# Header_Standard: "V1.4"
# Title: "L0 Startup Binding V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L0StartupBindingContractTests"
# FilePath: "tests/e3/test_l0_startup_binding_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The three closed L0 shapes: observation, manifest-owned expectation and result. Readiness
#   and identity cannot be silently omitted, a backend argument echo never confirms, the
#   run-level parser path is exactly two values, and no assessment or binding claim fits.
# Version: "0.1.0"
# DocID: "e3-llmac-l0-startup-binding-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L0StartupBindingV1", "E3.Llmac.Validity", "E3.Llmac.RuntimeEvidence"]
# DependsOn: ["pip:pytest"]
# ---

"""Nothing here scores a startup -- the decision function is AP-6a's and does not exist yet.
What is proven is that a record which could not be scored honestly is refused: a readiness that
was never polled, an identity check that quietly went missing, a backend claiming registration
while naming nothing, a verdict disagreeing with its own reasons.

The one deliberately negative proof is about `validity.evaluate_run_validity`: it is exercised
here to show it is NOT this contract's evaluator, because its QUALIFICATION branch still
invalidates a run for the absent parser registration that v2 stopped requiring.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac import validity
from Gepetto.E3.llmac.contracts import l0_startup_binding_v1 as l0
from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_KIND_ARGS_ECHO,
    EVIDENCE_KIND_REGISTRATION,
    LEGITIMATELY_ABSENT,
)

MODULE_PATH = pathlib.Path(l0.__file__)

MODEL = "nvidia/Model-A"


def readiness(**overrides):
    block = {"reached": True, "polls": 4, "elapsed_s": 12.5, "last_status": 200}
    block.update(overrides)
    return block


def identity(**overrides):
    block = {
        "derived_model_id": MODEL,
        "request_model_ids": [MODEL],
        "advertised_model_ids": [MODEL],
        "expected_model_resolves": True,
        "negative_control_rejected": True,
    }
    block.update(overrides)
    return block


def binding(observed="MARLIN", evidence_kind=EVIDENCE_KIND_REGISTRATION):
    return {"observed": observed, "evidence_kind": evidence_kind}


IMAGE_DIGEST = "sha256:" + "a" * 64
PROFILE_HASH = "b" * 64
LAUNCH_REF = "launch:node-1/2026-08-03"
PLUGIN_DIGEST = "sha256:" + "c" * 64
PLUGIN_PATH = "/opt/parsers/super_v3.whl"


def effective_binding(**overrides):
    block = {
        "image_digest": IMAGE_DIGEST,
        "startup_profile_hash": PROFILE_HASH,
        "rendered_launch_ref": LAUNCH_REF,
        "parser_mode": l0.PARSER_MODE_BUILT_IN,
        "plugin_artifact_digest": None,
        "plugin_load_path": None,
        "capture_complete": True,
    }
    block.update(overrides)
    return block


def plugin_binding(**overrides):
    """Plugin defaults first, then the caller's -- so a test may blank either half."""
    fields = {
        "parser_mode": l0.PARSER_MODE_PLUGIN,
        "plugin_artifact_digest": PLUGIN_DIGEST,
        "plugin_load_path": PLUGIN_PATH,
    }
    fields.update(overrides)
    return effective_binding(**fields)


def observation(**overrides):
    block = {
        l0.SCHEMA_FIELD: l0.SCHEMA_V1,
        "readiness": readiness(),
        "identity": identity(),
        "backend": binding(),
        "parser": binding("qwen3_coder"),
        "effective_binding": effective_binding(),
    }
    block.update(overrides)
    return block


def expectation(**overrides):
    block = {
        "assessment_contract_version": l0.ASSESSMENT_CONTRACT_VERSION,
        "run_kind": l0.RUN_KIND_QUALIFICATION,
        "expected_model_id": MODEL,
        "expected_backend": "MARLIN",
        "expected_parser": "qwen3_coder",
        "expected_parser_mode": l0.PARSER_MODE_BUILT_IN,
        "expected_plugin_artifact_digest": None,
        "expected_plugin_load_path": None,
        "image_digest": IMAGE_DIGEST,
        "startup_profile_hash": PROFILE_HASH,
        "rendered_launch_ref": LAUNCH_REF,
    }
    block.update(overrides)
    return block


def plugin_expectation(**overrides):
    fields = {
        "expected_parser_mode": l0.PARSER_MODE_PLUGIN,
        "expected_plugin_artifact_digest": PLUGIN_DIGEST,
        "expected_plugin_load_path": PLUGIN_PATH,
    }
    fields.update(overrides)
    return expectation(**fields)


def result(**overrides):
    block = {
        "assessment_contract_version": l0.ASSESSMENT_CONTRACT_VERSION,
        "run_kind": l0.RUN_KIND_QUALIFICATION,
        "run_validity": "VALID",
        "invalid_reasons": [],
        "observability_gaps": [],
        "readiness_metrics": readiness(),
        "identity_control_detail": "",
        "parser_evidence_path": l0.PARSER_PATH_REGISTRATION,
        "backend_confirmed": True,
    }
    block.update(overrides)
    return block


class TestTheThreeShapesAreClosed:
    @pytest.mark.parametrize(
        "validator,build,fields",
        [
            (l0.validate_observation, observation, l0.OBSERVATION_FIELDS),
            (l0.validate_expectation, expectation, l0.EXPECTATION_FIELDS),
            (l0.validate_result, result, l0.RESULT_FIELDS),
        ],
        ids=["observation", "expectation", "result"],
    )
    def test_the_canonical_block_validates_and_matches_its_field_set(self, validator, build, fields):
        block = build()
        assert validator(block) == block
        assert sorted(block) == sorted(fields)

    @pytest.mark.parametrize(
        "validator,build",
        [
            (l0.validate_observation, observation),
            (l0.validate_expectation, expectation),
            (l0.validate_result, result),
        ],
        ids=["observation", "expectation", "result"],
    )
    def test_an_unknown_field_is_refused(self, validator, build):
        block = build()
        block["device"] = "spark-509a"
        with pytest.raises(l0.L0StartupBindingError, match="unknown field"):
            validator(block)

    @pytest.mark.parametrize(
        "validator,build",
        [
            (l0.validate_observation, observation),
            (l0.validate_expectation, expectation),
            (l0.validate_result, result),
        ],
        ids=["observation", "expectation", "result"],
    )
    def test_a_non_mapping_is_refused(self, validator, build):
        with pytest.raises(l0.L0StartupBindingError, match="must be a mapping"):
            validator(["not", "a", "block"])

    @pytest.mark.parametrize("name", l0.OBSERVATION_FIELDS)
    def test_a_missing_observation_field_is_refused(self, name):
        block = observation()
        block.pop(name)
        with pytest.raises(l0.L0StartupBindingError, match="missing required field"):
            l0.validate_observation(block)

    @pytest.mark.parametrize("name", l0.EXPECTATION_FIELDS)
    def test_a_missing_expectation_field_is_refused(self, name):
        block = expectation()
        block.pop(name)
        with pytest.raises(l0.L0StartupBindingError, match="missing required field"):
            l0.validate_expectation(block)

    @pytest.mark.parametrize("name", l0.RESULT_FIELDS)
    def test_a_missing_result_field_is_refused(self, name):
        block = result()
        block.pop(name)
        with pytest.raises(l0.L0StartupBindingError, match="missing required field"):
            l0.validate_result(block)

    @pytest.mark.parametrize("bad", [2, 0, "1", 1.0, True, None])
    def test_any_other_observation_schema_version_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match=l0.SCHEMA_FIELD):
            l0.validate_observation(observation(**{l0.SCHEMA_FIELD: bad}))

    @pytest.mark.parametrize(
        "build,validator",
        [(observation, l0.validate_observation), (expectation, l0.validate_expectation),
         (result, l0.validate_result)],
        ids=["observation", "expectation", "result"],
    )
    def test_the_block_canonicalizes(self, build, validator):
        """Every value survives the estate's canonical encoder, so it can be digested."""
        block = validator(build())
        assert json.loads(canonical_bytes(block).decode("utf-8")) == block


class TestTheContractAndRunKindArePinned:
    @pytest.mark.parametrize("validator", [l0.validate_expectation, l0.validate_result])
    def test_the_contract_version_must_be_v2(self, validator):
        build = expectation if validator is l0.validate_expectation else result
        with pytest.raises(l0.L0StartupBindingError, match="assessment_contract_version"):
            validator(build(assessment_contract_version="assessment-contract@v1"))

    @pytest.mark.parametrize("validator", [l0.validate_expectation, l0.validate_result])
    def test_the_run_kind_must_be_qualification(self, validator):
        build = expectation if validator is l0.validate_expectation else result
        with pytest.raises(l0.L0StartupBindingError, match="run_kind"):
            validator(build(run_kind="PRP"))

    def test_the_declared_version_and_kind_are_the_expected_tokens(self):
        assert l0.ASSESSMENT_CONTRACT_VERSION == "assessment-contract@v2"
        assert l0.RUN_KIND_QUALIFICATION == "QUALIFICATION"


class TestReadinessCannotBeSilentlyOmitted:
    @pytest.mark.parametrize("name", l0.READINESS_FIELDS)
    def test_a_missing_readiness_field_is_refused(self, name):
        block = readiness()
        block.pop(name)
        with pytest.raises(l0.L0StartupBindingError, match="missing required field"):
            l0.validate_observation(observation(readiness=block))

    def test_readiness_records_all_four_measurements(self):
        assert sorted(l0.READINESS_FIELDS) == sorted(
            ["reached", "polls", "elapsed_s", "last_status"]
        )

    @pytest.mark.parametrize("bad", [1, 0, "true", None])
    def test_a_non_bool_reached_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="reached"):
            l0.validate_observation(observation(readiness=readiness(reached=bad)))

    @pytest.mark.parametrize("bad", [-1, 1.5, "4", True, None])
    def test_a_non_integer_poll_count_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="polls"):
            l0.validate_observation(observation(readiness=readiness(polls=bad)))

    @pytest.mark.parametrize("bad", [-0.1, "12", True, None])
    def test_a_negative_or_non_numeric_elapsed_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="elapsed_s"):
            l0.validate_observation(observation(readiness=readiness(elapsed_s=bad)))

    @pytest.mark.parametrize("bad", [99, 600, "200", 200.0, True])
    def test_a_non_http_last_status_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="last_status"):
            l0.validate_observation(observation(readiness=readiness(last_status=bad)))

    def test_readiness_reached_without_a_poll_is_a_contradiction(self):
        with pytest.raises(l0.L0StartupBindingError, match="observed at least once"):
            l0.validate_observation(observation(readiness=readiness(polls=0)))

    def test_readiness_reached_without_a_status_is_a_contradiction(self):
        with pytest.raises(l0.L0StartupBindingError, match="records no last_status"):
            l0.validate_observation(observation(readiness=readiness(last_status=None)))

    def test_readiness_not_reached_may_record_no_status(self):
        """A startup that never answered has nothing to report but the attempt."""
        block = readiness(reached=False, polls=30, last_status=None)
        assert l0.validate_observation(observation(readiness=block))

    def test_readiness_not_reached_may_record_a_failing_status(self):
        """A failed poll still got an answer; the status is evidence, not a contradiction."""
        block = readiness(reached=False, polls=30, last_status=503)
        assert l0.validate_observation(observation(readiness=block))

    @pytest.mark.parametrize("status", [None, 404, 500, 503])
    def test_a_failed_readiness_admits_any_status_or_none(self, status):
        """Null or non-null in either direction; the status a failed poll got is evidence."""
        block = readiness(reached=False, polls=12, last_status=status)
        assert l0.validate_observation(observation(readiness=block))
        # A result carrying an unreached readiness cannot be VALID, so it is scored INVALID
        # here -- the readiness shape is what this asserts, not the verdict.
        assert l0.validate_result(
            result(
                run_validity="INVALID",
                invalid_reasons=["TELEMETRY_INCOMPLETE"],
                readiness_metrics=block,
                backend_confirmed=False,
            )
        )

    def test_a_failed_readiness_status_survives_into_the_result(self):
        block = readiness(reached=False, polls=12, last_status=503)
        scored = l0.validate_result(
            result(
                run_validity="INVALID",
                invalid_reasons=["DEVICE_PRECONDITION"],
                readiness_metrics=block,
                backend_confirmed=False,
            )
        )
        assert scored["readiness_metrics"] == block


class TestIdentityEvidenceIsSufficientForSectionSixA:
    """The base contract's §6.A reads five things. All five have a home, and none may vanish."""

    @pytest.mark.parametrize("name", l0.IDENTITY_FIELDS)
    def test_a_missing_identity_field_is_refused(self, name):
        block = identity()
        block.pop(name)
        with pytest.raises(l0.L0StartupBindingError, match="missing required field"):
            l0.validate_observation(observation(identity=block))

    def test_the_identity_block_carries_every_input_section_six_a_reads(self):
        assert sorted(l0.IDENTITY_FIELDS) == sorted(
            [
                "derived_model_id",
                "request_model_ids",
                "advertised_model_ids",
                "expected_model_resolves",
                "negative_control_rejected",
            ]
        )

    def test_the_identity_block_feeds_the_existing_section_six_a_rules(self):
        """Not a claim that this module evaluates: the base function accepts the shape."""
        block = identity()
        verdict = validity.evaluate_identity_validity(
            {"expected_model_id": MODEL, **block}
        )
        assert verdict["run_validity"] == "VALID"
        assert verdict["negative_identity_control"] == validity.CONTROL_PASS

    @pytest.mark.parametrize("bad", ["", "   ", None, 7])
    def test_a_blank_derived_model_id_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="derived_model_id"):
            l0.validate_observation(observation(identity=identity(derived_model_id=bad)))

    @pytest.mark.parametrize("bad", ["one", None, [""], [7]])
    def test_a_malformed_request_model_id_list_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="request_model_ids"):
            l0.validate_observation(observation(identity=identity(request_model_ids=bad)))

    def test_advertised_model_ids_may_be_null_for_a_check_that_did_not_run(self):
        """Null is "not performed"; the base rules turn that into a recorded gap."""
        assert l0.validate_observation(observation(identity=identity(advertised_model_ids=None)))

    @pytest.mark.parametrize("bad", ["one", [""], [7]])
    def test_a_malformed_advertised_list_is_still_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="advertised_model_ids"):
            l0.validate_observation(observation(identity=identity(advertised_model_ids=bad)))

    @pytest.mark.parametrize("name", ["expected_model_resolves", "negative_control_rejected"])
    def test_a_tri_state_check_admits_null_but_not_a_stand_in(self, name):
        assert l0.validate_observation(observation(identity=identity(**{name: None})))
        for bad in ("yes", 1, 0, ""):
            with pytest.raises(l0.L0StartupBindingError, match=name):
                l0.validate_observation(observation(identity=identity(**{name: bad})))

    def test_the_expected_model_id_lives_in_the_manifest_not_the_observation(self):
        """The record says what it saw; what it should have seen is the manifest's."""
        assert "expected_model_id" not in l0.IDENTITY_FIELDS
        assert "expected_model_id" in l0.EXPECTATION_FIELDS


class TestBackendRequiresRegistration:
    def test_registration_is_the_only_confirming_evidence_kind(self):
        assert l0.BACKEND_CONFIRMING_EVIDENCE_KINDS == (EVIDENCE_KIND_REGISTRATION,)

    @pytest.mark.parametrize("kind", [EVIDENCE_KIND_ARGS_ECHO, LEGITIMATELY_ABSENT])
    def test_an_echo_or_an_absence_is_declared_insufficient(self, kind):
        assert kind in l0.BACKEND_INSUFFICIENT_EVIDENCE_KINDS
        assert kind not in l0.BACKEND_CONFIRMING_EVIDENCE_KINDS

    def test_the_two_sets_are_disjoint_and_cover_the_vocabulary(self):
        confirming = set(l0.BACKEND_CONFIRMING_EVIDENCE_KINDS)
        insufficient = set(l0.BACKEND_INSUFFICIENT_EVIDENCE_KINDS)
        assert not confirming & insufficient
        assert confirming | insufficient == set(l0.EVIDENCE_KINDS)

    def test_an_echo_record_is_admissible_but_never_confirming(self):
        """The record is well-formed; what it cannot do is confirm."""
        block = observation(backend=binding("MARLIN", EVIDENCE_KIND_ARGS_ECHO))
        assert l0.validate_observation(block)
        assert block["backend"]["evidence_kind"] in l0.BACKEND_INSUFFICIENT_EVIDENCE_KINDS

    def test_an_unknown_evidence_kind_is_refused(self):
        with pytest.raises(l0.L0StartupBindingError, match="evidence_kind must be one of"):
            l0.validate_observation(observation(backend=binding("MARLIN", "inferred")))

    def test_registration_naming_nothing_is_a_contradiction(self):
        for observed in (None, "", "   "):
            with pytest.raises(l0.L0StartupBindingError, match="identifies the selection"):
                l0.validate_observation(
                    observation(backend=binding(observed, EVIDENCE_KIND_REGISTRATION))
                )

    def test_registration_naming_the_absence_token_is_a_contradiction(self):
        with pytest.raises(l0.L0StartupBindingError, match="identifies the selection"):
            l0.validate_observation(
                observation(backend=binding(LEGITIMATELY_ABSENT, EVIDENCE_KIND_REGISTRATION))
            )

    def test_a_stated_absence_that_also_names_a_selection_is_a_contradiction(self):
        with pytest.raises(l0.L0StartupBindingError, match="cannot also have emitted"):
            l0.validate_observation(observation(backend=binding("MARLIN", LEGITIMATELY_ABSENT)))

    def test_the_same_rules_hold_on_the_parser_axis(self):
        with pytest.raises(l0.L0StartupBindingError, match="identifies the selection"):
            l0.validate_observation(observation(parser=binding(None, EVIDENCE_KIND_REGISTRATION)))


class TestTheParserRunLevelPaths:
    def test_exactly_two_run_level_paths_exist(self):
        assert sorted(l0.PARSER_RUN_LEVEL_PATHS) == sorted(["none_reached", "registration_confirmed"])

    def test_the_registration_path_is_the_token_the_evidence_port_owns(self):
        assert l0.PARSER_PATH_REGISTRATION == EVIDENCE_KIND_REGISTRATION

    @pytest.mark.parametrize("path", l0.PARSER_RUN_LEVEL_PATHS)
    def test_each_declared_path_is_accepted_by_the_result(self, path):
        assert l0.validate_result(result(parser_evidence_path=path))

    @pytest.mark.parametrize(
        "path",
        ["operational_binding_confirmed", "requested_args_echo", "LEGITIMATELY_ABSENT", "", None],
    )
    def test_any_other_path_is_refused(self, path):
        with pytest.raises(l0.L0StartupBindingError, match="parser_evidence_path"):
            l0.validate_result(result(parser_evidence_path=path))

    def test_the_derived_path_is_refused_by_name(self):
        with pytest.raises(l0.L0StartupBindingError, match="qualification-bundle claim"):
            l0.validate_result(result(parser_evidence_path="operational_binding_confirmed"))

    def test_none_reached_alone_carries_no_invalid_reason(self):
        block = l0.validate_result(
            result(parser_evidence_path=l0.PARSER_PATH_NONE_REACHED, run_validity="VALID",
                   invalid_reasons=[])
        )
        assert block["run_validity"] == "VALID"
        assert block["invalid_reasons"] == []

    def test_none_reached_is_declared_non_invalidating(self):
        assert l0.PATHS_THAT_DO_NOT_INVALIDATE == (l0.PARSER_PATH_NONE_REACHED,)
        assert l0.PARSER_PATH_REGISTRATION not in l0.PATHS_THAT_DO_NOT_INVALIDATE

    def test_none_reached_may_still_accompany_an_unrelated_invalidity(self):
        """The path does not invalidate; it also does not immunize."""
        block = result(
            parser_evidence_path=l0.PARSER_PATH_NONE_REACHED,
            run_validity="INVALID",
            invalid_reasons=["PROFILE_MISMATCH"],
        )
        assert l0.validate_result(block)


class TestTheEffectiveBindingIsEvidence:
    """Values the startup had, not a verdict about them. The comparison is AP-6a's."""

    def test_a_built_in_binding_has_one_valid_closed_shape(self):
        block = observation(effective_binding=effective_binding())
        assert l0.validate_observation(block) == block
        assert sorted(effective_binding()) == sorted(l0.EFFECTIVE_BINDING_FIELDS)

    def test_a_plugin_binding_has_one_valid_closed_shape(self):
        block = observation(effective_binding=plugin_binding())
        assert l0.validate_observation(block) == block
        assert sorted(plugin_binding()) == sorted(l0.EFFECTIVE_BINDING_FIELDS)

    @pytest.mark.parametrize("name", l0.EFFECTIVE_BINDING_FIELDS)
    def test_a_missing_binding_field_is_refused(self, name):
        block = effective_binding()
        block.pop(name)
        with pytest.raises(l0.L0StartupBindingError, match="missing required field"):
            l0.validate_observation(observation(effective_binding=block))

    def test_an_unknown_binding_field_is_refused(self):
        block = effective_binding()
        block["kv_dtype"] = "fp8"
        with pytest.raises(l0.L0StartupBindingError, match="unknown field"):
            l0.validate_observation(observation(effective_binding=block))

    @pytest.mark.parametrize(
        "name", ["image_digest", "startup_profile_hash", "rendered_launch_ref"]
    )
    @pytest.mark.parametrize("bad", ["", "   ", None, 7])
    def test_missing_image_profile_or_launch_evidence_is_refused(self, name, bad):
        with pytest.raises(l0.L0StartupBindingError, match=name):
            l0.validate_observation(observation(effective_binding=effective_binding(**{name: bad})))

    def test_the_two_parser_modes_are_the_only_ones(self):
        assert sorted(l0.PARSER_MODES) == sorted(["BUILT_IN", "PLUGIN"])

    @pytest.mark.parametrize("bad", ["builtin", "plugin", "", None, "NATIVE"])
    def test_an_unknown_parser_mode_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="parser_mode must be one of"):
            l0.validate_observation(observation(effective_binding=effective_binding(parser_mode=bad)))

    @pytest.mark.parametrize("name", ["plugin_artifact_digest", "plugin_load_path"])
    def test_a_built_in_parser_carrying_plugin_data_is_refused(self, name):
        block = effective_binding(**{name: PLUGIN_DIGEST})
        with pytest.raises(l0.L0StartupBindingError, match="loaded from no artifact"):
            l0.validate_observation(observation(effective_binding=block))

    @pytest.mark.parametrize("name", ["plugin_artifact_digest", "plugin_load_path"])
    @pytest.mark.parametrize("bad", [None, "", "   "])
    def test_a_plugin_parser_without_its_digest_or_path_is_refused(self, name, bad):
        block = plugin_binding(**{name: bad})
        with pytest.raises(l0.L0StartupBindingError, match="artifact and mount are known"):
            l0.validate_observation(observation(effective_binding=block))

    def test_a_plugin_parser_needs_both_halves(self):
        block = plugin_binding(plugin_artifact_digest=None, plugin_load_path=None)
        with pytest.raises(l0.L0StartupBindingError, match="artifact and mount are known"):
            l0.validate_observation(observation(effective_binding=block))

    @pytest.mark.parametrize("bad", [1, 0, "true", None, ""])
    def test_capture_completeness_cannot_be_non_bool(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="capture_complete"):
            l0.validate_observation(
                observation(effective_binding=effective_binding(capture_complete=bad))
            )

    def test_capture_completeness_cannot_be_omitted(self):
        block = effective_binding()
        block.pop("capture_complete")
        with pytest.raises(l0.L0StartupBindingError, match="capture_complete"):
            l0.validate_observation(observation(effective_binding=block))

    def test_an_incomplete_capture_is_recorded_not_refused(self):
        """Whether that invalidates anything is a decision, and no decision lives here."""
        block = observation(effective_binding=effective_binding(capture_complete=False))
        assert l0.validate_observation(block)["effective_binding"]["capture_complete"] is False

    def test_the_binding_states_no_verdict_about_itself(self):
        for name in l0.EFFECTIVE_BINDING_FIELDS:
            assert "mismatch" not in name
            assert "match" not in name or name == "capture_complete"


class TestNoFixedMismatchAdjudicationRemains:
    """The reason follows from the proven cause, so no table may decide it in advance."""

    @pytest.mark.parametrize("name", ["MISMATCH_DOMAINS", "MISMATCH_INVALID_REASONS"])
    def test_the_retired_symbol_is_gone(self, name):
        assert not hasattr(l0, name), name

    def test_no_mismatch_boolean_survives_in_the_observation(self):
        assert "mismatches" not in l0.OBSERVATION_FIELDS
        assert "mismatches" not in observation()

    def test_the_module_declares_no_domain_to_reason_table(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for reason in validity.INVALID_REASONS:
            assert f'"{reason}"' not in source, reason

    def test_the_module_records_why_there_is_no_table(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "no domain-to-invalid-reason table" in source
        assert "C5-R2" in source

    def test_invalid_reasons_still_draw_only_on_the_existing_enum(self):
        for reason in validity.INVALID_REASONS:
            assert l0.validate_result(result(run_validity="INVALID", invalid_reasons=[reason]))
        with pytest.raises(l0.L0StartupBindingError, match="frozen enum"):
            l0.validate_result(
                result(run_validity="INVALID", invalid_reasons=["ARTIFACT_MISMATCH"])
            )


class TestTheResultCarriesValidityAndNothingElse:
    @pytest.mark.parametrize("name", l0.FORBIDDEN_RESULT_FIELDS)
    def test_a_forbidden_field_is_refused_by_name(self, name):
        with pytest.raises(l0.L0StartupBindingError, match="may never state"):
            l0.validate_result(result(**{name: "anything"}))

    def test_the_forbidden_set_names_the_four_claims_that_matter(self):
        for name in (
            "assessment_outcome",
            "operational_binding_confirmed",
            "qualification_evidence_complete",
            "candidate_attribution",
        ):
            assert name in l0.FORBIDDEN_RESULT_FIELDS

    def test_no_forbidden_field_is_also_a_declared_field(self):
        assert not set(l0.FORBIDDEN_RESULT_FIELDS) & set(l0.RESULT_FIELDS)

    def test_the_result_carries_the_five_things_it_owes(self):
        for name in (
            "run_validity",
            "invalid_reasons",
            "observability_gaps",
            "readiness_metrics",
            "identity_control_detail",
        ):
            assert name in l0.RESULT_FIELDS

    def test_the_validity_vocabulary_is_the_base_contract_s(self):
        for verdict in validity.RUN_VALIDITY:
            block = result(
                run_validity=verdict,
                invalid_reasons=["PROFILE_MISMATCH"] if verdict == "INVALID" else [],
            )
            assert l0.validate_result(block)

    @pytest.mark.parametrize("reason", validity.INVALID_REASONS)
    def test_every_frozen_reason_is_representable(self, reason):
        """The whole enum, not a preparation-fault subset."""
        assert l0.validate_result(result(run_validity="INVALID", invalid_reasons=[reason]))

    @pytest.mark.parametrize("reason", ["DEVICE_PRECONDITION", "BACKEND_SUBSTITUTION"])
    def test_the_non_preparation_l0_causes_are_representable(self, reason):
        """Named because a preparation-only vocabulary would have lost exactly these."""
        assert reason in validity.INVALID_REASONS
        assert l0.validate_result(result(run_validity="INVALID", invalid_reasons=[reason]))

    def test_an_unknown_verdict_is_refused(self):
        with pytest.raises(l0.L0StartupBindingError, match="run_validity must be one of"):
            l0.validate_result(result(run_validity="PROBABLY_VALID"))

    def test_an_invented_invalid_reason_is_refused(self):
        with pytest.raises(l0.L0StartupBindingError, match="frozen enum"):
            l0.validate_result(
                result(run_validity="INVALID", invalid_reasons=["PARSER_EVIDENCE_MISSING"])
            )

    def test_a_repeated_invalid_reason_is_refused(self):
        with pytest.raises(l0.L0StartupBindingError, match="lists a reason twice"):
            l0.validate_result(
                result(run_validity="INVALID", invalid_reasons=["PROFILE_MISMATCH"] * 2)
            )

    def test_a_valid_verdict_with_reasons_is_a_contradiction(self):
        with pytest.raises(l0.L0StartupBindingError, match="is VALID and lists"):
            l0.validate_result(result(run_validity="VALID", invalid_reasons=["HARNESS_DEFECT"]))

    def test_an_invalid_verdict_without_a_reason_is_a_contradiction(self):
        with pytest.raises(l0.L0StartupBindingError, match="names no reason"):
            l0.validate_result(result(run_validity="INVALID", invalid_reasons=[]))

    def test_an_aborted_run_carries_no_reasons(self):
        assert l0.validate_result(result(run_validity="ABORTED", invalid_reasons=[]))
        with pytest.raises(l0.L0StartupBindingError, match="never judged"):
            l0.validate_result(result(run_validity="ABORTED", invalid_reasons=["HARNESS_DEFECT"]))

    @pytest.mark.parametrize("bad", ["gap", None, [7], [""]])
    def test_a_malformed_gap_list_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="observability_gaps"):
            l0.validate_result(result(observability_gaps=bad))

    def test_the_readiness_metrics_obey_the_same_readiness_rules(self):
        with pytest.raises(l0.L0StartupBindingError, match="observed at least once"):
            l0.validate_result(result(readiness_metrics=readiness(polls=0)))

    @pytest.mark.parametrize("bad", [None, 7, ["x"]])
    def test_a_non_string_identity_control_detail_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="identity_control_detail"):
            l0.validate_result(result(identity_control_detail=bad))

    def test_the_identity_control_detail_vocabulary_is_closed_to_two(self):
        assert l0.IDENTITY_CONTROL_DETAILS == ("", validity.IDENTITY_CONTROL_DISABLED)

    @pytest.mark.parametrize("detail", ["", "MODEL_NAME_VALIDATION_DISABLED"])
    def test_each_admitted_detail_validates_under_a_verdict_that_admits_it(self, detail):
        """Both tokens are in the vocabulary; which verdict each may sit on is a separate
        rule, so the empty one is scored VALID and the disabled one INVALID."""
        block = result(
            identity_control_detail=detail,
            run_validity="VALID" if detail == "" else "INVALID",
            invalid_reasons=[] if detail == "" else ["PROFILE_MISMATCH"],
        )
        assert l0.validate_result(block)

    def test_the_disabled_token_is_the_base_contract_s(self):
        assert validity.IDENTITY_CONTROL_DISABLED == "MODEL_NAME_VALIDATION_DISABLED"
        assert l0.validate_result(
            result(
                identity_control_detail=validity.IDENTITY_CONTROL_DISABLED,
                run_validity="INVALID",
                invalid_reasons=["PROFILE_MISMATCH"],
            )
        )

    @pytest.mark.parametrize(
        "bad",
        ["NOT_PERFORMED", "CONTROL_SKIPPED", "MODEL_NAME_VALIDATION_ENABLED", "disabled", " "],
    )
    def test_an_arbitrary_detail_token_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="identity_control_detail"):
            l0.validate_result(result(identity_control_detail=bad))

    def test_a_control_that_did_not_run_is_a_gap_not_a_token(self):
        """`NOT_PERFORMED` is the base gate's control STATE, never a detail string here."""
        assert validity.CONTROL_NOT_PERFORMED not in l0.IDENTITY_CONTROL_DETAILS
        block = result(
            identity_control_detail="", observability_gaps=["identity_control:not_performed"]
        )
        assert l0.validate_result(block)


class TestAValidResultCannotContradictItself:
    """One direction only: VALID implies both, neither implies VALID."""

    def test_valid_requires_readiness_reached(self):
        block = result(readiness_metrics=readiness(reached=False, polls=30, last_status=503))
        with pytest.raises(l0.L0StartupBindingError, match="readiness was never reached"):
            l0.validate_result(block)

    def test_valid_requires_a_confirmed_backend(self):
        with pytest.raises(l0.L0StartupBindingError, match="backend was not confirmed"):
            l0.validate_result(result(backend_confirmed=False))

    def test_valid_requires_an_empty_identity_control_detail(self):
        """The control accepted a name that exists nowhere, so nothing was addressed."""
        block = result(identity_control_detail=validity.IDENTITY_CONTROL_DISABLED)
        with pytest.raises(l0.L0StartupBindingError, match="states MODEL_NAME_VALIDATION_DISABLED"):
            l0.validate_result(block)

    def test_the_identity_refusal_says_why_the_experiment_was_not_addressed(self):
        with pytest.raises(l0.L0StartupBindingError) as refused:
            l0.validate_result(result(identity_control_detail=validity.IDENTITY_CONTROL_DISABLED))
        assert "exists nowhere" in str(refused.value)
        assert "never addressed to a confirmed subject" in str(refused.value)

    def test_a_valid_result_with_all_three_validates(self):
        block = l0.validate_result(result())
        assert block["readiness_metrics"]["reached"] is True
        assert block["backend_confirmed"] is True
        assert block["identity_control_detail"] == ""

    def test_an_empty_detail_does_not_make_a_run_valid(self):
        """One direction only: the empty token is necessary, never sufficient."""
        block = result(
            run_validity="INVALID",
            invalid_reasons=["DEVICE_PRECONDITION"],
            identity_control_detail="",
        )
        assert l0.validate_result(block)

    def test_an_invalid_result_may_carry_the_disabled_detail(self):
        block = result(
            run_validity="INVALID",
            invalid_reasons=["PROFILE_MISMATCH"],
            identity_control_detail=validity.IDENTITY_CONTROL_DISABLED,
        )
        assert l0.validate_result(block)["identity_control_detail"] == (
            validity.IDENTITY_CONTROL_DISABLED
        )

    def test_the_validator_requires_no_particular_reason_beside_the_disabled_detail(self):
        """It refuses the VALID contradiction; which reason an INVALID names is AP-6a's."""
        for reason in validity.INVALID_REASONS:
            assert l0.validate_result(
                result(
                    run_validity="INVALID",
                    invalid_reasons=[reason],
                    identity_control_detail=validity.IDENTITY_CONTROL_DISABLED,
                )
            )

    @pytest.mark.parametrize("detail", ["", "MODEL_NAME_VALIDATION_DISABLED"])
    def test_aborted_admits_either_detail(self, detail):
        block = result(
            run_validity=l0.ABORTED,
            invalid_reasons=[],
            readiness_metrics=readiness(reached=False, polls=2, last_status=None),
            backend_confirmed=False,
            identity_control_detail=detail,
        )
        assert l0.validate_result(block)

    def test_invalid_may_still_have_reached_readiness_and_confirmed_the_backend(self):
        """Another independent reason may apply; the converse is deliberately not enforced."""
        block = result(
            run_validity="INVALID",
            invalid_reasons=["DEVICE_PRECONDITION"],
            readiness_metrics=readiness(reached=True, polls=3, last_status=200),
            backend_confirmed=True,
        )
        assert l0.validate_result(block)

    def test_invalid_may_also_have_neither(self):
        block = result(
            run_validity="INVALID",
            invalid_reasons=["TELEMETRY_INCOMPLETE"],
            readiness_metrics=readiness(reached=False, polls=30, last_status=503),
            backend_confirmed=False,
        )
        assert l0.validate_result(block)

    def test_aborted_is_unchanged_by_the_coherence_rules(self):
        block = result(
            run_validity=l0.ABORTED,
            invalid_reasons=[],
            readiness_metrics=readiness(reached=False, polls=2, last_status=None),
            backend_confirmed=False,
        )
        assert l0.validate_result(block)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"readiness_metrics": {"reached": False, "polls": 9, "elapsed_s": 4.0,
                                   "last_status": 503}},
            {"backend_confirmed": False},
            {"identity_control_detail": "MODEL_NAME_VALIDATION_DISABLED"},
        ],
    )
    def test_the_validator_chooses_no_reason_when_it_refuses(self, overrides):
        """It refuses the contradiction; naming the cause is AP-6a's."""
        with pytest.raises(l0.L0StartupBindingError) as refused:
            l0.validate_result(result(**overrides))
        for reason in validity.INVALID_REASONS:
            assert reason not in str(refused.value), reason

    @pytest.mark.parametrize("bad", [1, 0, "true", None])
    def test_a_non_bool_backend_confirmation_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="backend_confirmed"):
            l0.validate_result(result(backend_confirmed=bad))


class TestExpectationOwnershipIsManifestOnly:
    def test_the_expectation_carries_the_concrete_binding_values(self):
        for name in (
            "expected_model_id",
            "expected_backend",
            "expected_parser",
            "image_digest",
            "startup_profile_hash",
            "rendered_launch_ref",
        ):
            assert name in l0.EXPECTATION_FIELDS

    @pytest.mark.parametrize("name", l0.EXPECTATION_REQUIRED_STRINGS)
    @pytest.mark.parametrize("bad", ["", "   ", None, 7])
    def test_a_blank_manifest_value_is_refused(self, name, bad):
        with pytest.raises(l0.L0StartupBindingError, match=name):
            l0.validate_expectation(expectation(**{name: bad}))

    def test_the_expectation_carries_the_parser_mode_and_plugin_binding(self):
        for name in (
            "expected_parser_mode",
            "expected_plugin_artifact_digest",
            "expected_plugin_load_path",
        ):
            assert name in l0.EXPECTATION_FIELDS

    def test_a_plugin_expectation_has_one_valid_closed_shape(self):
        block = plugin_expectation()
        assert l0.validate_expectation(block) == block

    @pytest.mark.parametrize(
        "name", ["expected_plugin_artifact_digest", "expected_plugin_load_path"]
    )
    def test_a_built_in_expectation_carrying_plugin_data_is_refused(self, name):
        with pytest.raises(l0.L0StartupBindingError, match="loaded from no artifact"):
            l0.validate_expectation(expectation(**{name: PLUGIN_DIGEST}))

    @pytest.mark.parametrize(
        "name", ["expected_plugin_artifact_digest", "expected_plugin_load_path"]
    )
    def test_a_plugin_expectation_without_its_digest_or_path_is_refused(self, name):
        with pytest.raises(l0.L0StartupBindingError, match="artifact and mount are known"):
            l0.validate_expectation(plugin_expectation(**{name: None}))

    @pytest.mark.parametrize("bad", ["builtin", "", None])
    def test_an_unknown_expected_parser_mode_is_refused(self, bad):
        with pytest.raises(l0.L0StartupBindingError, match="expected_parser_mode must be one of"):
            l0.validate_expectation(expectation(expected_parser_mode=bad))

    def test_the_expectation_and_the_observation_stay_separate_inputs(self):
        """Same concepts, two blocks, no field in either saying whether they agree."""
        observed = l0.validate_observation(observation())["effective_binding"]
        declared = l0.validate_expectation(expectation())
        assert observed["image_digest"] == declared["image_digest"]
        assert observed["parser_mode"] == declared["expected_parser_mode"]
        assert not set(observed) & set(declared) - {
            "image_digest",
            "startup_profile_hash",
            "rendered_launch_ref",
        }

    def test_a_divergent_pair_is_admissible_because_nothing_compares_them(self):
        """The whole point: AP-6a decides, so a disagreement is data, not a refusal."""
        assert l0.validate_observation(
            observation(effective_binding=effective_binding(image_digest="sha256:" + "f" * 64))
        )
        assert l0.validate_expectation(expectation())

    def test_the_expectation_declares_no_check_list(self):
        """Which checks run is the reusable task's; the manifest supplies only values."""
        assert "required_checks" not in l0.EXPECTATION_FIELDS

    def test_the_check_vocabulary_is_the_four_startup_checks(self):
        assert sorted(l0.STARTUP_CHECKS) == sorted(
            ["readiness", "identity", "backend_binding", "parser_binding"]
        )


class TestNoDecisionFunctionLivesHere:
    """The AP is explicit: contracts only. These pin that nothing scored anything."""

    @pytest.mark.parametrize(
        "name", ["evaluate", "evaluate_startup", "evaluate_run_validity", "decide", "score"]
    )
    def test_the_module_exposes_no_evaluator(self, name):
        assert not hasattr(l0, name), name

    def test_the_module_exports_only_validators_and_vocabularies(self):
        """Functions only -- the error type is the module's, and everything else is data."""
        functions = sorted(
            name
            for name, value in vars(l0).items()
            if not name.startswith("_")
            and callable(value)
            and not isinstance(value, type)
            and getattr(value, "__module__", "") == l0.__name__
        )
        assert functions == ["validate_expectation", "validate_observation", "validate_result"]

    def test_the_only_exported_type_is_the_refusal(self):
        types = sorted(
            name
            for name, value in vars(l0).items()
            if not name.startswith("_")
            and isinstance(value, type)
            and getattr(value, "__module__", "") == l0.__name__
        )
        assert types == ["L0StartupBindingError"]

    def test_the_module_states_that_the_decision_is_not_here(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "NO DECISION FUNCTION LIVES HERE" in source

    def test_the_existing_validity_gate_is_not_this_contract_s_evaluator(self):
        """The reason the AP forbids reusing it, demonstrated on the real function.

        A QUALIFICATION run whose parser emitted no registration record is INVALID there. Under
        assessment-contract@v2 that same run reaches `none_reached` at run level and stays
        valid, so the two disagree and the v2 decision has to be written rather than borrowed.
        """
        verdict = validity.evaluate_run_validity(
            {
                "run_kind": validity.QUALIFICATION_RUN_KIND,
                "runtime": "vllm",
                "expected_backend": "MARLIN",
                "observed_backend": "MARLIN",
                "backend_evidence_kind": EVIDENCE_KIND_REGISTRATION,
                "expected_parser": "qwen3_coder",
                "observed_parser": None,
                "parser_evidence_kind": LEGITIMATELY_ABSENT,
            }
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]
        # The same situation, expressed in this contract's run-level vocabulary, is valid.
        assert l0.validate_result(
            result(parser_evidence_path=l0.PARSER_PATH_NONE_REACHED, run_validity="VALID",
                   invalid_reasons=[])
        )


class TestTheContractIsRuntimeNeutral:
    @pytest.mark.parametrize("token", ["vllm", "sglang", "trtllm", "ollama", "127.0.0.1", "spark"])
    def test_no_runtime_or_host_token_appears(self, token):
        assert token not in MODULE_PATH.read_text(encoding="utf-8").casefold()

    @pytest.mark.parametrize(
        "module", ["driver", "client", "evidence", "ledger", "manifest", "d21", "probe_specs"]
    )
    def test_the_module_reaches_no_run_or_ledger_machinery(self, module):
        assert f"llmac.{module}" not in MODULE_PATH.read_text(encoding="utf-8")

    def test_the_only_llmac_imports_are_the_evidence_port_and_the_validity_vocabulary(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "from Gepetto.E3.llmac.ports.runtime_evidence import" in source
        assert "from Gepetto.E3.llmac.validity import" in source
        for name in ("IDENTITY_CONTROL_DISABLED", "INVALID_REASONS", "RUN_VALIDITY"):
            assert name in source, name

    def test_the_validity_import_is_vocabulary_only(self):
        """Names, not behaviour: no decision function is imported from the base gate."""
        source = MODULE_PATH.read_text(encoding="utf-8")
        for name in ("evaluate_run_validity", "evaluate_identity_validity", "ValidityContractError"):
            assert name not in source.split('"""')[-1], name
