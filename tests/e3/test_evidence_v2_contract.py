# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Evidence v2 Record Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.EvidenceV2Tests"
# FilePath: "tests/e3/test_evidence_v2_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Evidence Record v2 records and claims: variants, required-iff
#   fields, authority, derived/coverage rules, opaque relations and record identity.
# Version: "0.1.0"
# DocID: "fb6876201ee8c77426502040a0bf7f6f052d6c2fa9e136e90be62beeebcfa222"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.EvidenceV2TestSupport", "E3.LlmacContracts.Targets", "E3.Llmac.Harvest"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts.evidence_v2 import EvidenceContractError

from .evidence_v2_test_support import (
    DROP,
    RECORD_A,
    RECORD_B,
    RECORD_C,
    APPLICABILITY,
    SEARCH,
    source,
    absent,
    not_applicable,
    derived,
    coverage,
)


class TestTheThreeVariantsValidate:
    @pytest.mark.parametrize("factory", [source, absent, not_applicable, derived, coverage])
    def test_each_variant_validates(self, factory):
        record = factory()
        assert ev.validate_record(record) is record

    def test_the_validator_returns_the_record_unchanged(self):
        import json

        record = source()
        before = json.dumps(record, sort_keys=True)
        ev.validate_record(record)
        assert json.dumps(record, sort_keys=True) == before

    @pytest.mark.parametrize("value", [None, [], "record", 7])
    def test_a_non_mapping_is_a_typed_failure(self, value):
        with pytest.raises(EvidenceContractError, match="must be a mapping"):
            ev.validate_record(value)

    @pytest.mark.parametrize("version", [1, 3, "2", 2.0, True, None])
    def test_only_schema_version_two_is_supported(self, version):
        with pytest.raises(EvidenceContractError, match="record_schema_version"):
            ev.validate_record(source(record_schema_version=version))

    @pytest.mark.parametrize("kind", ["source_assertion", "SOURCE", "ASSERTION", "", None])
    def test_an_unknown_record_kind_is_rejected(self, kind):
        with pytest.raises(EvidenceContractError, match="record_kind must be one of"):
            ev.validate_record(source(record_kind=kind))


class TestRequiredIffBothDirections:
    @pytest.mark.parametrize("missing", ["claim", "excerpt"])
    def test_found_requires_claim_and_excerpt(self, missing):
        with pytest.raises(EvidenceContractError, match=f"status=FOUND requires {missing!r}"):
            ev.validate_record(source(**{missing: DROP}))

    def test_absent_verified_requires_a_search_scope(self):
        with pytest.raises(EvidenceContractError, match="requires 'search_scope'"):
            ev.validate_record(absent(search_scope=DROP))

    def test_source_not_applicable_requires_a_reason(self):
        with pytest.raises(EvidenceContractError, match="requires 'reason'"):
            ev.validate_record(not_applicable(reason=DROP))

    @pytest.mark.parametrize("forbidden,value", [("search_scope", SEARCH), ("reason", "because")])
    def test_found_forbids_the_other_variants_fields(self, forbidden, value):
        with pytest.raises(EvidenceContractError, match=f"{forbidden!r} is not permitted"):
            ev.validate_record(source(**{forbidden: value}))

    @pytest.mark.parametrize(
        "forbidden,value",
        [("claim", {"kind": "FACT", "value": 0.9}), ("excerpt", "quoted"), ("reason", "because")],
    )
    def test_absent_verified_forbids_claim_excerpt_and_reason(self, forbidden, value):
        with pytest.raises(EvidenceContractError, match=f"{forbidden!r} is not permitted"):
            ev.validate_record(absent(**{forbidden: value}))

    @pytest.mark.parametrize(
        "forbidden,value",
        [("claim", {"kind": "FACT", "value": 0.9}), ("excerpt", "quoted"), ("search_scope", SEARCH)],
    )
    def test_source_not_applicable_forbids_claim_excerpt_and_search(self, forbidden, value):
        with pytest.raises(EvidenceContractError, match=f"{forbidden!r} is not permitted"):
            ev.validate_record(not_applicable(**{forbidden: value}))

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_excerpt_does_not_satisfy_found(self, blank):
        with pytest.raises(EvidenceContractError, match="excerpt"):
            ev.validate_record(source(excerpt=blank))

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_reason_does_not_satisfy_source_not_applicable(self, blank):
        with pytest.raises(EvidenceContractError, match="reason"):
            ev.validate_record(not_applicable(reason=blank))

    def test_the_v1_not_applicable_status_is_gone(self):
        assert "NOT_APPLICABLE" not in ev.STATUSES
        with pytest.raises(EvidenceContractError, match="status must be one of"):
            ev.validate_record(source(status="NOT_APPLICABLE"))

    def test_unsupported_support_is_a_positive_assertion(self):
        # The replacement for v1 NOT_APPLICABLE: a FOUND claim on runtime.support_status.
        record = source(
            target_key="runtime.support_status",
            claim={"kind": "FACT", "value": "UNSUPPORTED"},
            excerpt="Gemma-4 is not in the support matrix",
        )
        assert ev.validate_record(record)["status"] == "FOUND"


class TestClaimShapes:
    @pytest.mark.parametrize("value", [0, 1, 0.85, 0.9])
    def test_a_fraction_accepts_zero_to_one(self, value):
        assert ev.validate_claim({"kind": "FACT", "value": value}, "vllm.gpu_memory_utilization")

    @pytest.mark.parametrize("value", [-0.1, 1.1, 2, True, False, "0.9", None, [0.9]])
    def test_a_fraction_rejects_out_of_range_and_non_numeric(self, value):
        with pytest.raises(EvidenceContractError):
            ev.validate_claim({"kind": "FACT", "value": value}, "vllm.gpu_memory_utilization")

    @pytest.mark.parametrize("value", [1, 8192, 262144])
    def test_a_positive_int_accepts_positive_integers(self, value):
        assert ev.validate_claim({"kind": "FACT", "value": value}, "vllm.max_model_len")

    @pytest.mark.parametrize("value", [0, -1, 1.0, True, "8192", None])
    def test_a_positive_int_rejects_zero_negative_bool_and_non_int(self, value):
        with pytest.raises(EvidenceContractError):
            ev.validate_claim({"kind": "FACT", "value": value}, "vllm.max_model_len")

    @pytest.mark.parametrize("value", ["marlin", "qwen3_coder", "NVFP4", "modelopt_fp4"])
    def test_an_identifier_accepts_a_reference_token(self, value):
        assert ev.validate_claim({"kind": "FACT", "value": value}, "vllm.quantization")

    @pytest.mark.parametrize("value", ["two words", "", "-leading", "semi;colon", 7, None, ["marlin"]])
    def test_an_identifier_rejects_prose_and_non_tokens(self, value):
        with pytest.raises(EvidenceContractError):
            ev.validate_claim({"kind": "FACT", "value": value}, "vllm.quantization")

    def test_an_identifier_set_accepts_a_sorted_unique_list(self):
        assert ev.validate_claim(
            {"kind": "OBSERVATION", "value": ["FP8", "NVFP4"]}, "runtime.quantization_detection"
        )

    def test_a_mixed_quantization_detection_keeps_both_formats(self):
        # The reason the target is list-shaped: a scalar would drop one of these.
        claim = {"kind": "OBSERVATION", "value": ["FP8", "NVFP4"]}
        assert ev.validate_claim(claim, "runtime.quantization_detection")["value"] == ["FP8", "NVFP4"]

    @pytest.mark.parametrize(
        "value",
        [
            ["NVFP4", "FP8"],          # unsorted
            ["NVFP4", "NVFP4"],        # duplicated
            [],                        # empty
            "NVFP4",                   # scalar where a set is required
            ["NVFP4", 7],              # non-token member
        ],
    )
    def test_an_identifier_set_rejects_unsorted_duplicate_empty_and_scalar(self, value):
        with pytest.raises(EvidenceContractError):
            ev.validate_claim({"kind": "OBSERVATION", "value": value}, "runtime.quantization_detection")

    def test_a_scalar_quantization_target_rejects_a_list(self):
        with pytest.raises(EvidenceContractError):
            ev.validate_claim({"kind": "FACT", "value": ["FP8", "NVFP4"]}, "model_config.quant_algo")

    @pytest.mark.parametrize("value", [{"base": "Qwen/Qwen3.6-27B"}, [{"relation": "finetune"}]])
    def test_structured_accepts_canonicalizable_dicts_and_lists(self, value):
        assert ev.validate_claim({"kind": "FACT", "value": value}, "model.lineage")

    @pytest.mark.parametrize("value", ["prose", 7, None, True])
    def test_structured_rejects_scalars(self, value):
        with pytest.raises(EvidenceContractError, match="must be a dict or list"):
            ev.validate_claim({"kind": "FACT", "value": value}, "model.lineage")

    def test_structured_rejects_a_non_canonicalizable_value(self):
        with pytest.raises(EvidenceContractError, match="not canonicalizable"):
            ev.validate_claim({"kind": "FACT", "value": [{"a", "b"}]}, "model.lineage")

    @pytest.mark.parametrize("kind", ev.CLAIM_KINDS)
    def test_every_claim_kind_is_accepted(self, kind):
        assert ev.validate_claim({"kind": kind, "value": 0.9}, "vllm.gpu_memory_utilization")

    @pytest.mark.parametrize("kind", ["fact", "Fact", "GUESS", "", None])
    def test_an_unknown_claim_kind_is_rejected(self, kind):
        with pytest.raises(EvidenceContractError, match="claim.kind must be one of"):
            ev.validate_claim({"kind": kind, "value": 0.9}, "vllm.gpu_memory_utilization")

    def test_the_optional_unit_is_a_strict_token(self):
        assert ev.validate_claim(
            {"kind": "FACT", "value": 8192, "unit": "tokens"}, "vllm.max_model_len"
        )

    @pytest.mark.parametrize("unit", ["two words", "", 7, "semi;colon"])
    def test_a_prose_unit_is_rejected(self, unit):
        with pytest.raises(EvidenceContractError, match="claim.unit"):
            ev.validate_claim({"kind": "FACT", "value": 8192, "unit": unit}, "vllm.max_model_len")

    def test_an_unregistered_target_key_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="not a registered target"):
            ev.validate_claim({"kind": "FACT", "value": 0.9}, "vllm.gmu")

    def test_an_unknown_claim_field_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="claim has unknown field"):
            ev.validate_claim(
                {"kind": "FACT", "value": 0.9, "note": "why"}, "vllm.gpu_memory_utilization"
            )


class TestAuthority:
    @pytest.mark.parametrize(
        "kind,actor",
        [
            ("PUBLISHER", "org:nvidia"),
            ("VENDOR", "org:nvidia"),
            ("PROJECT_MAINTAINER", "project:vllm-project/vllm"),
            ("PROJECT_MAINTAINER", "github:vllm-project"),
            ("COMMUNITY_AUTHOR", "github:ocicek"),
            ("ISSUE_REPORTER", "github:foloumi"),
            ("LOCAL_OBSERVATION", "device:spark-509a"),
            ("OPERATOR", "operator:mirko"),
            ("DERIVATION_RULE", "rule:context-cap@v1"),
        ],
    )
    def test_every_kind_accepts_its_namespace(self, kind, actor):
        assert ev.validate_authority({"kind": kind, "id": actor})

    @pytest.mark.parametrize(
        "kind,actor",
        [
            ("PUBLISHER", "github:nvidia"),
            ("VENDOR", "device:spark-509a"),
            ("PROJECT_MAINTAINER", "operator:mirko"),
            ("COMMUNITY_AUTHOR", "org:nvidia"),
            ("ISSUE_REPORTER", "project:vllm"),
            ("LOCAL_OBSERVATION", "operator:mirko"),
            ("OPERATOR", "github:mirko"),
            ("DERIVATION_RULE", "operator:mirko"),
        ],
    )
    def test_a_namespace_mismatch_is_rejected(self, kind, actor):
        with pytest.raises(EvidenceContractError, match="requires an id namespace"):
            ev.validate_authority({"kind": kind, "id": actor})

    @pytest.mark.parametrize("kind", ["publisher", "MAINTAINER", "", None])
    def test_an_unknown_authority_kind_is_rejected(self, kind):
        with pytest.raises(EvidenceContractError, match="authority.kind must be one of"):
            ev.validate_authority({"kind": kind, "id": "org:nvidia"})

    @pytest.mark.parametrize("actor", ["nvidia", "org:the nvidia corp", "org:$(id)", "org:a:b"])
    def test_a_malformed_authority_id_is_a_typed_failure(self, actor):
        with pytest.raises(EvidenceContractError, match="authority.id is invalid"):
            ev.validate_authority({"kind": "PUBLISHER", "id": actor})

    def test_an_unknown_authority_field_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="authority has unknown field"):
            ev.validate_authority({"kind": "PUBLISHER", "id": "org:nvidia", "name": "NVIDIA"})

    def test_every_kind_has_a_namespace_rule(self):
        assert set(ev.AUTHORITY_NAMESPACES_BY_KIND) == set(ev.AUTHORITY_KINDS)




class TestFailClosedValueContractDispatch:
    def test_the_handled_set_equals_the_target_registry_vocabulary(self):
        from Gepetto.E3.llmac.contracts import targets

        # If a value contract is added to targets.py, Evidence v2 must be taught it here
        # before this test can pass again.
        assert set(ev.HANDLED_VALUE_CONTRACTS) == set(targets.VALUE_CONTRACTS)

    def test_an_unhandled_value_contract_is_refused(self, monkeypatch):
        from Gepetto.E3.llmac.contracts import targets

        future = targets.TargetDefinition(
            "vllm.future_knob", "RUNTIME_PARAMETER", "future_knob", None, "RUNTIME_PARAMETER", "FRACTION",
            render_target="ARGV",
        )
        object.__setattr__(future, "value_contract", "TIMEDELTA")
        monkeypatch.setattr(ev, "target_definition", lambda key: future)
        with pytest.raises(EvidenceContractError, match="is not handled by Evidence v2"):
            ev.validate_claim({"kind": "FACT", "value": 1}, "vllm.future_knob")

    def test_an_unhandled_contract_does_not_fall_through_to_structured(self, monkeypatch):
        from Gepetto.E3.llmac.contracts import targets

        future = targets.TargetDefinition(
            "vllm.future_knob", "RUNTIME_PARAMETER", "future_knob", None, "RUNTIME_PARAMETER", "STRUCTURED",
            render_target="ARGV",
        )
        object.__setattr__(future, "value_contract", "TIMEDELTA")
        monkeypatch.setattr(ev, "target_definition", lambda key: future)
        with pytest.raises(EvidenceContractError, match="is not handled by Evidence v2"):
            ev.validate_claim({"kind": "FACT", "value": {"seconds": 30}}, "vllm.future_knob")

    @pytest.mark.parametrize("contract", ev.HANDLED_VALUE_CONTRACTS)
    def test_every_handled_contract_is_a_declared_target_contract(self, contract):
        from Gepetto.E3.llmac.contracts import targets

        assert contract in targets.VALUE_CONTRACTS




class TestDerivedAssertion:
    def test_a_valid_derived_assertion_validates(self):
        assert ev.validate_record(derived())

    @pytest.mark.parametrize(
        "field",
        ["source_class", "source_locator", "source_capture", "authority", "status",
         "observation_kind", "evidence_tier", "excerpt", "search_scope", "reason"],
    )
    def test_it_carries_no_source_assertion_field(self, field):
        with pytest.raises(EvidenceContractError, match="unknown field"):
            ev.validate_record(derived(**{field: "x"}))

    @pytest.mark.parametrize("rule", ["operator:mirko", "context-cap", "org:nvidia", ""])
    def test_the_derivation_rule_must_use_the_rule_namespace(self, rule):
        with pytest.raises(EvidenceContractError, match="derivation_rule"):
            ev.validate_record(derived(derivation_rule=rule))

    @pytest.mark.parametrize("version", ["", "  ", "two words", 7, None])
    def test_the_rule_version_must_be_a_strict_token(self, version):
        with pytest.raises(EvidenceContractError, match="rule_version"):
            ev.validate_record(derived(rule_version=version))

    @pytest.mark.parametrize(
        "ids",
        [
            [],                       # empty
            [RECORD_B, RECORD_A],     # unsorted
            [RECORD_A, RECORD_A],     # duplicated
            [RECORD_A, "short"],      # not a record id
            RECORD_A,                 # scalar
            None,
        ],
    )
    def test_input_record_ids_must_be_sorted_unique_and_non_empty(self, ids):
        with pytest.raises(EvidenceContractError, match="input_record_ids"):
            ev.validate_record(derived(input_record_ids=ids))

    def test_it_still_requires_a_typed_claim(self):
        with pytest.raises(EvidenceContractError, match="missing required field"):
            ev.validate_record(derived(claim=DROP))

    def test_its_claim_obeys_the_target_value_contract(self):
        with pytest.raises(EvidenceContractError, match="must be an int"):
            ev.validate_record(derived(claim={"kind": "FACT", "value": "262144"}))


class TestCoverageReference:
    def test_a_valid_coverage_reference_validates(self):
        assert ev.validate_record(coverage())

    def test_transfer_claim_is_fixed_false(self):
        assert ev.validate_record(coverage())["transfer_claim"] is False

    @pytest.mark.parametrize("value", [True, "false", 0, None])
    def test_a_non_false_transfer_claim_is_rejected(self, value):
        with pytest.raises(EvidenceContractError, match="transfer_claim must be exactly false"):
            ev.validate_record(coverage(transfer_claim=value))

    def test_it_may_not_carry_a_claim(self):
        with pytest.raises(EvidenceContractError, match="unknown field"):
            ev.validate_record(coverage(claim={"kind": "FACT", "value": 0.9}))

    @pytest.mark.parametrize("field", ["target_key", "source_locator", "evidence_tier", "excerpt"])
    def test_it_carries_no_assertion_field(self, field):
        with pytest.raises(EvidenceContractError, match="unknown field"):
            ev.validate_record(coverage(**{field: "x"}))

    @pytest.mark.parametrize(
        "ids", [[], [RECORD_C, RECORD_A], [RECORD_A, RECORD_A], [RECORD_A, "short"], None]
    )
    def test_covered_by_record_ids_must_be_sorted_unique_and_non_empty(self, ids):
        with pytest.raises(EvidenceContractError, match="covered_by_record_ids"):
            ev.validate_record(coverage(covered_by_record_ids=ids))

    @pytest.mark.parametrize("rationale", ["", "   ", 7, None])
    def test_a_blank_rationale_is_rejected(self, rationale):
        with pytest.raises(EvidenceContractError, match="rationale"):
            ev.validate_record(coverage(rationale=rationale))


class TestRecordIdentity:
    def test_the_same_content_yields_the_same_id(self):
        assert ev.compute_record_id(source()) == ev.compute_record_id(source())

    def test_key_order_does_not_change_the_id(self):
        record = source()
        shuffled = {key: record[key] for key in reversed(list(record))}
        assert ev.compute_record_id(shuffled) == ev.compute_record_id(record)
        assert ev.validate_record(shuffled)

    def test_the_id_does_not_commit_to_itself(self):
        assert "record_id" not in ev.content_of(source())

    def test_a_content_change_changes_the_id(self):
        assert ev.compute_record_id(source(confidence="LOW")) != ev.compute_record_id(source())

    def test_relations_are_hashed(self):
        with_relation = source(relations=[{"kind": "CORROBORATES", "target": RECORD_A}])
        assert with_relation["record_id"] != source()["record_id"]

    def test_a_stated_id_that_does_not_reproduce_is_rejected(self):
        record = source()
        record["record_id"] = "0" * 64
        with pytest.raises(EvidenceContractError, match="does not reproduce"):
            ev.validate_record(record)

    def test_editing_a_field_without_resealing_is_caught(self):
        tampered = source()
        tampered["confidence"] = "LOW"
        with pytest.raises(EvidenceContractError, match="does not reproduce"):
            ev.validate_record(tampered)

    @pytest.mark.parametrize("bad", ["", "abc", "A" * 64, 7, None])
    def test_a_malformed_record_id_is_a_typed_failure(self, bad):
        record = source()
        record["record_id"] = bad
        with pytest.raises(EvidenceContractError, match="record_id"):
            ev.validate_record(record)

    def test_each_variant_produces_a_distinct_id(self):
        ids = {source()["record_id"], derived()["record_id"], coverage()["record_id"]}
        assert len(ids) == 3


class TestRelationsAreOpaqueHere:
    @pytest.mark.parametrize(
        "relations",
        [[], [{"kind": "RESOLVES", "target": RECORD_A}], ["anything"], [1, 2, 3], [{"nested": {"deep": [1]}}]],
    )
    def test_any_canonicalizable_list_is_accepted(self, relations):
        assert ev.validate_record(source(relations=relations))

    @pytest.mark.parametrize("relations", [None, {}, "CORROBORATES", 7])
    def test_a_non_list_is_rejected(self, relations):
        with pytest.raises(EvidenceContractError, match="relations must be a list"):
            ev.validate_record(source(relations=relations))

    def test_a_non_canonicalizable_relation_is_rejected(self):
        # Set after sealing: a set has no canonical order, so the id could not be computed
        # for it either — the validator must reject it as a typed contract failure.
        record = source()
        record["relations"] = [{"targets": {RECORD_A, RECORD_B}}]
        with pytest.raises(EvidenceContractError, match="not canonicalizable"):
            ev.validate_record(record)

    def test_the_canonicalizability_check_precedes_the_id_check(self):
        record = source()
        record["relations"] = [{"targets": {RECORD_A}}]
        with pytest.raises(EvidenceContractError, match="not canonicalizable"):
            ev.validate_record(record)

    def test_relations_are_required(self):
        with pytest.raises(EvidenceContractError, match="relations must be a list"):
            ev.validate_record(source(relations=DROP))


class TestSharedVocabulariesAreImportedNotRelisted:
    def test_source_classes_come_from_v1(self):
        from Gepetto.E3.llmac import harvest

        assert ev.SOURCE_CLASSES is harvest.SOURCE_CLASSES

    def test_tiers_and_confidences_come_from_v1(self):
        from Gepetto.E3.llmac import harvest

        assert ev.EVIDENCE_TIERS is harvest.EVIDENCE_TIERS
        assert ev.CONFIDENCES is harvest.CONFIDENCES

    def test_observation_kinds_are_v1_provenance_minus_the_derived_constraint(self):
        from Gepetto.E3.llmac import harvest

        assert set(ev.OBSERVATION_KINDS) == set(harvest.PROVENANCE_KINDS) - {harvest.PROVENANCE_DERIVED}
        assert harvest.PROVENANCE_DERIVED not in ev.OBSERVATION_KINDS

    def test_a_derived_constraint_is_not_an_observation_kind(self):
        with pytest.raises(EvidenceContractError, match="observation_kind must be one of"):
            ev.validate_record(source(observation_kind="DERIVED_CONSTRAINT"))

    def test_applicability_is_validated_by_the_shared_contract(self):
        broken = copy.deepcopy(APPLICABILITY)
        broken["runtime"]["family"] = "vLLM"
        with pytest.raises(EvidenceContractError, match="applicability is invalid"):
            ev.validate_record(source(applicability=broken))

    def test_an_unspecified_runtime_version_still_validates_as_a_record(self):
        # Authorization capability is a separate question; the record itself is well-formed.
        block = copy.deepcopy(APPLICABILITY)
        block["runtime"]["version"] = {"scope": "UNSPECIFIED"}
        assert ev.validate_record(source(applicability=block))


class TestCrossVariantAndUnknownFields:
    def test_an_unknown_top_level_field_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="unknown field\\(s\\): notes"):
            ev.validate_record(source(notes="freeform"))

    def test_a_misspelled_known_field_is_rejected_rather_than_absorbed(self):
        with pytest.raises(EvidenceContractError, match="unknown field\\(s\\): exerpt"):
            ev.validate_record(source(excerpt=DROP, exerpt="typo"))

    @pytest.mark.parametrize(
        "field,value",
        [
            ("derivation_rule", "rule:x@v1"),
            ("rule_version", "v1"),
            ("input_record_ids", [RECORD_A]),
            ("covered_by_record_ids", [RECORD_A]),
            ("transfer_claim", False),
            ("rationale", "why"),
        ],
    )
    def test_a_source_assertion_rejects_other_variants_fields(self, field, value):
        with pytest.raises(EvidenceContractError, match="unknown field"):
            ev.validate_record(source(**{field: value}))

    @pytest.mark.parametrize("missing", ["applicability", "source_class", "authority", "target_key"])
    def test_every_required_source_field_is_actually_required(self, missing):
        with pytest.raises(EvidenceContractError):
            ev.validate_record(source(**{missing: DROP}))
