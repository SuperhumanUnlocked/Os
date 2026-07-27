# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Preparation v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignPreparationV1Tests"
# FilePath: "tests/e3/test_campaign_preparation_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Runtime Column Preparation and Candidate Admission Decision:
#   identity versus digest separation, tag and order independence, pass/parent/scope
#   closure, the operator-only admission gate and non-mutating validators.
# Version: "0.1.0"
# DocID: "30dd9310f65afd36c5c92e7226150c6a51e9e40a490d42c64596e0f9dfabb73d"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.CampaignPreparationV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cp
from Gepetto.E3.llmac.contracts.campaign_preparation_v1 import CampaignPreparationError

from .campaign_preparation_v1_test_support import (
    AGENT,
    GEMMA4_CU130,
    GEMMA4_TAG,
    MANIFEST_REF,
    NGC_2606,
    OPERATOR,
    PARENT_COLUMN,
    RECORD_A,
    RECORD_B,
    VENDOR,
    candidate,
    candidate_draft,
    column,
    column_draft,
    deviation,
    exact,
    family,
    supplemental_draft,
)
from .corpus_v2_test_support import GEMMA, NEMOTRON


class TestColumnEnvelope:
    def test_a_valid_base_column_validates(self):
        record = column()
        assert cp.validate_column_preparation(record) is record

    def test_a_valid_supplemental_column_validates(self):
        record = cp.seal_column_preparation(supplemental_draft())
        assert record["pass_kind"] == cp.PASS_SUPPLEMENTAL
        assert cp.validate_column_preparation(record) is record

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert cp.COLUMN_FIELDS == (
            "column_schema_version",
            "column_id",
            "record_digest",
            "supersedes",
            "pass_kind",
            "parent_column_id",
            "pass_scope",
            "platform_class",
            "runtime_family",
            "baseline_runtime_version",
            "baseline_image_tag",
            "baseline_image_digest",
            "image_deviations",
            "runtime_evidence_manifest_refs",
            "device_descriptor_ref",
            "storage_headroom_observation_ref",
            "parser_inventory",
            "launch_mechanism_inventory",
            "runtime_issue_sweep_ref",
            "candidate_decision_refs",
            "opened_at",
            "authority_ref",
            "column_verdict",
            "blockers",
        )

    def test_an_unknown_field_refuses(self):
        record = dict(column(), cell_count=4)
        with pytest.raises(CampaignPreparationError, match="unknown field"):
            cp.validate_column_preparation(record)

    def test_a_missing_field_refuses(self):
        record = column()
        record.pop("runtime_issue_sweep_ref")
        with pytest.raises(CampaignPreparationError, match="missing required field"):
            cp.validate_column_preparation(record)

    @pytest.mark.parametrize("field", cp.FORBIDDEN_COLUMN_FIELDS)
    def test_a_lifecycle_field_refuses_by_name(self, field):
        record = dict(column())
        record[field] = "x"
        with pytest.raises(CampaignPreparationError, match="lifecycle or downstream"):
            cp.validate_column_preparation(record)

    def test_a_foreign_schema_version_refuses(self):
        with pytest.raises(CampaignPreparationError, match="column_schema_version"):
            cp.seal_column_preparation(column_draft(column_schema_version=2))

    def test_a_boolean_schema_version_refuses(self):
        with pytest.raises(CampaignPreparationError, match="column_schema_version"):
            cp.seal_column_preparation(column_draft(column_schema_version=True))


class TestColumnIdentity:
    def test_identity_excludes_tag_timestamp_authority_and_justification(self):
        assert cp.COLUMN_IDENTITY_FIELDS == (
            "platform_class",
            "runtime_family",
            "baseline_runtime_version",
            "baseline_image_digest",
            "canonical_image_deviations",
            "pass_kind",
            "pass_scope",
            "column_schema_version",
        )

    def test_another_baseline_tag_leaves_column_id_put(self):
        first = column()
        second = column(baseline_image_tag="nvcr.io/nvidia/vllm:26.06-py3-mirror")
        assert first["column_id"] == second["column_id"]
        assert first["record_digest"] != second["record_digest"]

    def test_another_deviation_tag_leaves_column_id_put(self):
        first = column(deviations=[deviation()])
        second = column(deviations=[deviation(image_tag="mirror.local/vllm-openai:gemma4-cu130")])
        assert first["column_id"] == second["column_id"]
        assert first["record_digest"] != second["record_digest"]

    def test_deviation_input_order_leaves_column_id_put(self):
        one = deviation()
        two = deviation(
            image_digest="sha256:" + "1" * 64,
            image_tag="vllm/vllm-openai:cu130-nightly",
            runtime_version="cu130-nightly",
            classification=cp.OUT_OF_VENDOR_SPEC,
            subject_selectors=[exact(NEMOTRON)],
        )
        ordered = sorted([one, two], key=lambda entry: entry["image_digest"])
        first = column(deviations=ordered)
        assert cp.compute_column_id(dict(first, image_deviations=list(reversed(ordered)))) == first["column_id"]

    def test_deviations_must_be_stored_sorted(self):
        one = deviation()
        two = deviation(
            image_digest="sha256:" + "1" * 64,
            subject_selectors=[exact(NEMOTRON)],
        )
        ordered = sorted([one, two], key=lambda entry: entry["image_digest"])
        with pytest.raises(CampaignPreparationError, match="sorted by image digest"):
            cp.seal_column_preparation(column_draft(deviations=list(reversed(ordered))))

    def test_a_changed_deviation_image_digest_moves_column_id(self):
        first = column(deviations=[deviation()])
        second = column(deviations=[deviation(image_digest="sha256:" + "1" * 64)])
        assert first["column_id"] != second["column_id"]

    def test_a_changed_deviation_runtime_version_moves_column_id(self):
        first = column(deviations=[deviation()])
        second = column(deviations=[deviation(runtime_version="gemma4-cu130.post1")])
        assert first["column_id"] != second["column_id"]

    def test_one_digest_under_two_runtime_versions_stays_two_identities(self):
        one = deviation(runtime_version="gemma4-cu130")
        two = deviation(runtime_version="gemma4-cu130.post1")
        record = column(deviations=[one, two])
        assert len(record["image_deviations"]) == 2
        projected = cp.canonical_image_deviations([one, two])
        assert projected[0] != projected[1]
        assert [entry["runtime_version"] for entry in projected] == [
            "gemma4-cu130",
            "gemma4-cu130.post1",
        ]

    def test_a_repeated_deviation_identity_refuses(self):
        with pytest.raises(CampaignPreparationError, match="must not repeat a deviation identity"):
            cp.seal_column_preparation(column_draft(deviations=[deviation(), deviation()]))

    def test_the_runtime_version_tie_break_order_is_enforced_and_deterministic(self):
        one = deviation(runtime_version="gemma4-cu130")
        two = deviation(runtime_version="gemma4-cu130.post1")
        assert column(deviations=[one, two])["column_id"] == cp.compute_column_id(
            dict(column_draft(deviations=[one, two]), image_deviations=[two, one])
        )
        with pytest.raises(CampaignPreparationError, match="then runtime version"):
            cp.seal_column_preparation(column_draft(deviations=[two, one]))

    def test_a_changed_baseline_image_digest_moves_column_id(self):
        assert column()["column_id"] != column(baseline_image_digest=GEMMA4_CU130)["column_id"]

    def test_a_changed_supplemental_scope_moves_column_id(self):
        first = cp.seal_column_preparation(supplemental_draft())
        second = cp.seal_column_preparation(supplemental_draft(selectors=[exact(NEMOTRON)]))
        assert first["column_id"] != second["column_id"]

    def test_pass_kind_moves_column_id(self):
        base = column(selectors=[exact()])
        supplemental = cp.seal_column_preparation(supplemental_draft(deviations=[]))
        assert base["column_id"] != supplemental["column_id"]

    def test_a_deviation_classification_moves_column_id(self):
        first = column(deviations=[deviation(classification=cp.VENDOR_REQUIRED)])
        second = column(deviations=[deviation(classification=cp.OUT_OF_VENDOR_SPEC)])
        assert first["column_id"] != second["column_id"]

    def test_deviation_rationale_and_evidence_stay_out_of_identity(self):
        first = column(deviations=[deviation()])
        second = column(
            deviations=[deviation(rationale="restated warrant", evidence_record_ids=[RECORD_A])]
        )
        assert first["column_id"] == second["column_id"]
        assert first["record_digest"] != second["record_digest"]

    def test_a_stated_column_id_that_does_not_reproduce_refuses(self):
        record = dict(column(), column_id="0" * 64)
        record["record_digest"] = cp.compute_record_digest(record)
        with pytest.raises(CampaignPreparationError, match="column_id does not reproduce"):
            cp.validate_column_preparation(record)

    def test_identity_content_refuses_a_missing_input(self):
        record = column()
        record.pop("pass_scope")
        with pytest.raises(CampaignPreparationError, match="missing identity input"):
            cp.column_identity_content(record)


class TestColumnPassRules:
    def test_base_with_a_parent_refuses(self):
        with pytest.raises(CampaignPreparationError, match="BASE forbids a parent_column_id"):
            cp.seal_column_preparation(column_draft(parent_column_id=PARENT_COLUMN))

    def test_supplemental_without_a_parent_refuses(self):
        with pytest.raises(CampaignPreparationError, match="requires a parent_column_id"):
            cp.seal_column_preparation(supplemental_draft(parent_column_id=None))

    def test_supplemental_with_an_empty_scope_refuses(self):
        draft = supplemental_draft()
        draft["pass_scope"] = {"subject_selectors": []}
        with pytest.raises(CampaignPreparationError, match="must not be empty"):
            cp.seal_column_preparation(draft)

    def test_base_may_carry_an_empty_scope(self):
        assert column()["pass_scope"] == {"subject_selectors": []}

    def test_a_malformed_parent_column_id_refuses(self):
        with pytest.raises(CampaignPreparationError, match="parent_column_id"):
            cp.seal_column_preparation(supplemental_draft(parent_column_id="not-a-hash"))

    def test_an_unknown_pass_kind_refuses(self):
        with pytest.raises(CampaignPreparationError, match="pass_kind"):
            cp.seal_column_preparation(column_draft(pass_kind="RERUN"))

    def test_pass_scope_has_no_inheritance_or_rerun_slot(self):
        assert cp.PASS_SCOPE_FIELDS == ("subject_selectors",)
        draft = column_draft()
        draft["pass_scope"] = {"subject_selectors": [], "inherits_from": PARENT_COLUMN}
        with pytest.raises(CampaignPreparationError, match="unknown field"):
            cp.seal_column_preparation(draft)


class TestColumnSelectorsAndDeviations:
    def test_selectors_must_be_sorted_by_canonical_form(self):
        selectors = sorted([exact(), family()], key=cp.selector_order)
        with pytest.raises(CampaignPreparationError, match="sorted by canonical selector form"):
            cp.seal_column_preparation(supplemental_draft(selectors=list(reversed(selectors))))

    def test_a_repeated_selector_refuses(self):
        with pytest.raises(CampaignPreparationError, match="must not repeat a selector"):
            cp.seal_column_preparation(supplemental_draft(selectors=[exact(), exact()]))

    def test_a_non_canonical_artifact_selector_refuses(self):
        bad = {"scope": "EXACT", "artifact_identity": "HF:nvidia/Gemma-4-31B-IT-NVFP4@abc"}
        with pytest.raises(CampaignPreparationError, match="not a valid subject selector"):
            cp.seal_column_preparation(supplemental_draft(selectors=[bad]))

    def test_a_deviation_needs_a_non_empty_scope(self):
        with pytest.raises(CampaignPreparationError, match="must not be empty"):
            cp.seal_column_preparation(column_draft(deviations=[deviation(subject_selectors=[])]))

    def test_a_deviation_field_set_is_exact(self):
        broken = dict(deviation(), pulled_at="2026-07-26T00:00:00Z")
        with pytest.raises(CampaignPreparationError, match="unknown field"):
            cp.seal_column_preparation(column_draft(deviations=[broken]))

    def test_a_bare_deviation_digest_refuses(self):
        with pytest.raises(CampaignPreparationError, match="image_digest"):
            cp.seal_column_preparation(column_draft(deviations=[deviation(image_digest="a" * 64)]))

    def test_an_unknown_classification_refuses(self):
        with pytest.raises(CampaignPreparationError, match="classification"):
            cp.seal_column_preparation(column_draft(deviations=[deviation(classification="OPTIONAL")]))

    def test_canonical_deviations_project_only_the_identity_fields(self):
        projected = cp.canonical_image_deviations([deviation()])
        assert [sorted(entry) for entry in projected] == [
            sorted(("runtime_version", "image_digest", "classification", "subject_selectors"))
        ]
        assert projected[0]["image_digest"] == GEMMA4_CU130
        assert projected[0]["runtime_version"] == "gemma4-cu130"
        assert GEMMA4_TAG not in str(projected)

    def test_the_deviation_identity_projection_is_the_four_stated_axes(self):
        assert sorted(cp.DEVIATION_IDENTITY_FIELDS) == [
            "classification",
            "image_digest",
            "runtime_version",
            "subject_selectors",
        ]
        assert "image_tag" not in cp.DEVIATION_IDENTITY_FIELDS
        assert "rationale" not in cp.DEVIATION_IDENTITY_FIELDS
        assert "evidence_record_ids" not in cp.DEVIATION_IDENTITY_FIELDS


class TestColumnVerdict:
    def test_column_ready_with_blockers_refuses(self):
        with pytest.raises(CampaignPreparationError, match="COLUMN_READY forbids blockers"):
            cp.seal_column_preparation(column_draft(blockers=["BLOCKED_EVIDENCE"]))

    def test_a_blocked_verdict_without_blockers_refuses(self):
        with pytest.raises(CampaignPreparationError, match="requires at least one blocker"):
            cp.seal_column_preparation(column_draft(column_verdict="BLOCKED_EVIDENCE"))

    def test_a_blocked_column_validates(self):
        record = cp.seal_column_preparation(
            column_draft(
                column_verdict="BLOCKED_EVIDENCE",
                blockers=["BLOCKED_CONFLICT", "BLOCKED_EVIDENCE"],
                device_descriptor_ref=None,
            )
        )
        assert cp.validate_column_preparation(record) is record

    @pytest.mark.parametrize("field", cp.COLUMN_READY_REQUIRED_REFS)
    def test_column_ready_requires_every_bound_reference(self, field):
        with pytest.raises(CampaignPreparationError, match="requires bound reference"):
            cp.seal_column_preparation(column_draft(**{field: None}))

    def test_column_ready_requires_the_runtime_issue_sweep(self):
        assert "runtime_issue_sweep_ref" in cp.COLUMN_READY_REQUIRED_REFS
        with pytest.raises(CampaignPreparationError, match="runtime_issue_sweep_ref"):
            cp.seal_column_preparation(column_draft(runtime_issue_sweep_ref=None))

    def test_a_blocked_column_may_leave_the_issue_sweep_unbound(self):
        record = cp.seal_column_preparation(
            column_draft(
                column_verdict="BLOCKED_EVIDENCE",
                blockers=["BLOCKED_EVIDENCE"],
                runtime_issue_sweep_ref=None,
            )
        )
        assert record["runtime_issue_sweep_ref"] is None
        assert cp.validate_column_preparation(record) is record

    def test_column_ready_requires_a_candidate_decision(self):
        with pytest.raises(CampaignPreparationError, match="requires non-empty"):
            cp.seal_column_preparation(column_draft(candidate_decision_refs=[]))

    def test_column_ready_requires_runtime_evidence(self):
        with pytest.raises(CampaignPreparationError, match="requires non-empty"):
            cp.seal_column_preparation(column_draft(runtime_evidence_manifest_refs=[]))

    def test_unsorted_blockers_refuse(self):
        with pytest.raises(CampaignPreparationError, match="must be sorted"):
            cp.seal_column_preparation(
                column_draft(
                    column_verdict="BLOCKED_EVIDENCE",
                    blockers=["BLOCKED_EVIDENCE", "BLOCKED_CONFLICT"],
                )
            )

    def test_an_unknown_blocker_refuses(self):
        with pytest.raises(CampaignPreparationError, match="blockers"):
            cp.seal_column_preparation(
                column_draft(column_verdict="BLOCKED_EVIDENCE", blockers=["BLOCKED_VIBES"])
            )

    def test_column_ready_is_not_in_the_blocker_vocabulary(self):
        assert cp.COLUMN_READY not in cp.COLUMN_BLOCKERS
        assert cp.COLUMN_VERDICTS == (cp.COLUMN_READY,) + cp.COLUMN_BLOCKERS

    def test_the_column_blocker_set_is_column_wide_only(self):
        assert cp.COLUMN_BLOCKERS == (
            "BLOCKED_CANDIDACY",
            "BLOCKED_CONFLICT",
            "BLOCKED_DESCRIPTOR",
            "BLOCKED_DEVICE",
            "BLOCKED_ENVIRONMENT",
            "BLOCKED_EVIDENCE",
            "BLOCKED_STORAGE",
        )

    @pytest.mark.parametrize("blocker", cp.COLUMN_BLOCKERS)
    def test_every_column_blocker_is_accepted(self, blocker):
        record = cp.seal_column_preparation(
            column_draft(column_verdict=blocker, blockers=[blocker], device_descriptor_ref=None)
        )
        assert cp.validate_column_preparation(record) is record

    @pytest.mark.parametrize("downstream", ["BLOCKED_CATALOG", "BLOCKED_PROFILE"])
    def test_a_downstream_cell_blocker_refuses_as_a_column_verdict(self, downstream):
        with pytest.raises(CampaignPreparationError, match="column_verdict"):
            cp.seal_column_preparation(
                column_draft(column_verdict=downstream, blockers=["BLOCKED_EVIDENCE"])
            )

    @pytest.mark.parametrize("downstream", ["BLOCKED_CATALOG", "BLOCKED_PROFILE"])
    def test_a_downstream_cell_blocker_refuses_in_the_blocker_list(self, downstream):
        with pytest.raises(CampaignPreparationError, match="blockers"):
            cp.seal_column_preparation(
                column_draft(column_verdict="BLOCKED_EVIDENCE", blockers=[downstream])
            )


class TestColumnReferences:
    @pytest.mark.parametrize("field", cp.COLUMN_ID_LISTS)
    def test_reference_lists_must_be_sorted_and_unique(self, field):
        with pytest.raises(CampaignPreparationError, match="must be sorted"):
            cp.seal_column_preparation(column_draft(**{field: [RECORD_B, RECORD_A]}))

    @pytest.mark.parametrize("field", cp.COLUMN_ID_LISTS)
    def test_reference_lists_reject_a_repeat(self, field):
        with pytest.raises(CampaignPreparationError, match="must not repeat"):
            cp.seal_column_preparation(column_draft(**{field: [RECORD_A, RECORD_A]}))

    def test_unsorted_inventories_refuse(self):
        with pytest.raises(CampaignPreparationError, match="must be sorted"):
            cp.seal_column_preparation(column_draft(parser_inventory=["qwen3", "gemma4"]))

    def test_an_executable_reference_refuses(self):
        with pytest.raises(CampaignPreparationError, match="non-executable reference"):
            cp.seal_column_preparation(column_draft(device_descriptor_ref="descriptor; rm -rf /"))

    def test_a_malformed_platform_refuses(self):
        with pytest.raises(CampaignPreparationError, match="platform_class"):
            cp.seal_column_preparation(column_draft(platform_class="dgx-spark"))

    def test_a_malformed_runtime_family_refuses(self):
        with pytest.raises(CampaignPreparationError, match="runtime_family"):
            cp.seal_column_preparation(column_draft(runtime_family="vLLM"))

    def test_a_malformed_baseline_digest_refuses(self):
        with pytest.raises(CampaignPreparationError, match="baseline_image_digest"):
            cp.seal_column_preparation(column_draft(baseline_image_digest="sha256:nope"))

    def test_a_non_utc_opened_at_refuses(self):
        with pytest.raises(CampaignPreparationError, match="opened_at"):
            cp.seal_column_preparation(column_draft(opened_at="2026-07-27T08:00:00+02:00"))

    def test_an_impossible_opened_at_refuses(self):
        with pytest.raises(CampaignPreparationError, match="not a real UTC instant"):
            cp.seal_column_preparation(column_draft(opened_at="2026-02-30T08:00:00Z"))


class TestRecordDigest:
    def test_the_digest_covers_every_field_except_itself(self):
        record = column()
        assert cp.record_content(record) == {
            key: value for key, value in record.items() if key != "record_digest"
        }
        assert cp.compute_record_digest(record) == record["record_digest"]

    @pytest.mark.parametrize(
        "field,value",
        [
            ("baseline_image_tag", "nvcr.io/nvidia/vllm:26.05-py3"),
            ("opened_at", "2026-07-27T09:00:00Z"),
            ("runtime_issue_sweep_ref", "sweep:other/2026-07-26"),
            ("authority_ref", {"kind": "OPERATOR", "id": "operator:someone-else"}),
        ],
    )
    def test_tampering_a_non_identity_field_invalidates_the_digest(self, field, value):
        record = dict(column())
        record[field] = value
        with pytest.raises(CampaignPreparationError, match="record_digest does not reproduce"):
            cp.validate_column_preparation(record)

    def test_tampering_a_candidate_field_invalidates_the_digest(self):
        record = dict(candidate(), rationale="quietly rewritten")
        with pytest.raises(CampaignPreparationError, match="record_digest does not reproduce"):
            cp.validate_candidate_decision(record)

    def test_a_predecessor_digest_is_accepted_as_supersedes(self):
        first = column()
        second = column(supersedes=first["record_digest"], opened_at="2026-07-27T09:00:00Z")
        assert second["supersedes"] == first["record_digest"]
        assert second["column_id"] == first["column_id"]
        assert second["record_digest"] != first["record_digest"]

    def test_a_malformed_supersedes_refuses(self):
        with pytest.raises(CampaignPreparationError, match="supersedes"):
            cp.seal_column_preparation(column_draft(supersedes="previous-column"))

    def test_a_record_cannot_supersede_itself(self):
        record = dict(column())
        record["supersedes"] = record["record_digest"]
        with pytest.raises(CampaignPreparationError, match="record_digest does not reproduce"):
            cp.validate_column_preparation(record)
        assert cp.compute_record_digest(record) != record["supersedes"]

    def test_business_id_and_digest_are_different_values(self):
        record = column()
        assert record["column_id"] != record["record_digest"]


class TestCandidateEnvelope:
    def test_a_valid_decision_validates(self):
        record = candidate()
        assert cp.validate_candidate_decision(record) is record

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert cp.CANDIDATE_DECISION_FIELDS == (
            "candidate_decision_schema_version",
            "candidate_decision_id",
            "record_digest",
            "supersedes",
            "artifact_identity",
            "platform_class",
            "column_id",
            "profile_variant",
            "operational_role_hypotheses",
            "evidence_record_ids",
            "decision",
            "rationale",
            "authority_ref",
        )

    def test_the_four_decisions_are_closed(self):
        assert cp.CANDIDATE_DECISIONS == ("ADMITTED", "DEFERRED", "EVIDENCE_ONLY", "EXCLUDED")

    def test_an_unknown_decision_refuses(self):
        with pytest.raises(CampaignPreparationError, match="decision"):
            cp.seal_candidate_decision(candidate_draft(decision="MAYBE"))

    def test_an_unknown_field_refuses(self):
        record = dict(candidate(), notes="x")
        with pytest.raises(CampaignPreparationError, match="unknown field"):
            cp.validate_candidate_decision(record)

    def test_a_missing_field_refuses(self):
        record = candidate()
        record.pop("rationale")
        with pytest.raises(CampaignPreparationError, match="missing required field"):
            cp.validate_candidate_decision(record)

    @pytest.mark.parametrize("field", cp.FORBIDDEN_CANDIDATE_FIELDS)
    def test_an_evidence_scope_or_lifecycle_field_refuses_by_name(self, field):
        record = dict(candidate())
        record[field] = "x"
        with pytest.raises(CampaignPreparationError, match="evidence-scope or lifecycle"):
            cp.validate_candidate_decision(record)

    def test_admission_carries_no_runtime_target_to_infer_from(self):
        assert "runtime_target" not in cp.CANDIDATE_DECISION_FIELDS
        assert "evidence_runtime_targets" in cp.FORBIDDEN_CANDIDATE_FIELDS

    def test_a_non_canonical_artifact_identity_refuses(self):
        with pytest.raises(CampaignPreparationError, match="artifact_identity"):
            cp.seal_candidate_decision(candidate_draft(artifact="nvidia/Gemma-4-31B-IT-NVFP4"))

    def test_a_malformed_column_id_refuses(self):
        with pytest.raises(CampaignPreparationError, match="column_id"):
            cp.seal_candidate_decision(candidate_draft(column_id="column-1"))


class TestCandidateIdentity:
    def test_identity_hashes_only_the_five_stated_inputs(self):
        assert cp.CANDIDATE_DECISION_IDENTITY_FIELDS == (
            "artifact_identity",
            "platform_class",
            "column_id",
            "profile_variant",
            "candidate_decision_schema_version",
        )

    def test_the_decision_itself_stays_out_of_identity(self):
        admitted = candidate(decision=cp.ADMITTED)
        deferred = candidate(decision=cp.DEFERRED, authority=AGENT)
        assert admitted["candidate_decision_id"] == deferred["candidate_decision_id"]
        assert admitted["record_digest"] != deferred["record_digest"]

    def test_another_artifact_moves_the_decision_id(self):
        assert candidate()["candidate_decision_id"] != candidate(artifact=NEMOTRON)["candidate_decision_id"]

    def test_another_profile_variant_moves_the_decision_id(self):
        first = candidate()
        second = candidate(profile_variant="default")
        assert first["candidate_decision_id"] != second["candidate_decision_id"]

    def test_another_column_moves_the_decision_id(self):
        other = column(baseline_image_digest=GEMMA4_CU130)
        first = candidate()
        second = candidate(column_id=other["column_id"])
        assert first["candidate_decision_id"] != second["candidate_decision_id"]

    def test_a_stated_decision_id_that_does_not_reproduce_refuses(self):
        record = dict(candidate(), candidate_decision_id="0" * 64)
        record["record_digest"] = cp.compute_record_digest(record)
        with pytest.raises(CampaignPreparationError, match="candidate_decision_id does not reproduce"):
            cp.validate_candidate_decision(record)


class TestCandidateAuthority:
    @pytest.mark.parametrize("decision", cp.AUTHORIZING_DECISIONS)
    def test_an_agent_cannot_author_a_binding_decision(self, decision):
        with pytest.raises(CampaignPreparationError, match="requires an authority kind"):
            cp.seal_candidate_decision(candidate_draft(decision=decision, authority=AGENT))

    @pytest.mark.parametrize("decision", cp.AUTHORIZING_DECISIONS)
    def test_a_vendor_cannot_author_a_binding_decision(self, decision):
        with pytest.raises(CampaignPreparationError, match="requires an authority kind"):
            cp.seal_candidate_decision(candidate_draft(decision=decision, authority=VENDOR))

    @pytest.mark.parametrize("decision", cp.AUTHORIZING_DECISIONS)
    def test_the_operator_may_author_a_binding_decision(self, decision):
        record = cp.seal_candidate_decision(candidate_draft(decision=decision))
        assert record["decision"] == decision
        assert record["authority_ref"] == OPERATOR

    @pytest.mark.parametrize("decision", cp.PROPOSABLE_DECISIONS)
    def test_an_agent_may_propose_a_non_executable_decision(self, decision):
        record = cp.seal_candidate_decision(candidate_draft(decision=decision, authority=AGENT))
        assert cp.validate_candidate_decision(record) is record

    def test_only_admitted_and_excluded_are_authorizing(self):
        assert cp.AUTHORIZING_DECISIONS == ("ADMITTED", "EXCLUDED")
        assert cp.PROPOSABLE_DECISIONS == ("DEFERRED", "EVIDENCE_ONLY")

    def test_an_authority_kind_and_namespace_must_agree(self):
        bad = {"kind": "OPERATOR", "id": "github:someone"}
        with pytest.raises(CampaignPreparationError, match="authority_ref is invalid"):
            cp.seal_candidate_decision(candidate_draft(authority=bad))

    def test_free_prose_authority_refuses(self):
        with pytest.raises(CampaignPreparationError, match="authority_ref is invalid"):
            cp.seal_candidate_decision(candidate_draft(authority={"kind": "OPERATOR", "id": "Mirko K."}))


class TestOperationalRoleHypotheses:
    def test_an_empty_list_refuses(self):
        with pytest.raises(CampaignPreparationError, match="must not be empty"):
            cp.seal_candidate_decision(candidate_draft(operational_role_hypotheses=[]))

    @pytest.mark.parametrize("role", ["coding assistant", "Coding Assistant", "  coding   assistant "])
    def test_a_generic_role_refuses_however_it_is_spelled(self, role):
        with pytest.raises(CampaignPreparationError, match="generic placeholder"):
            cp.seal_candidate_decision(candidate_draft(operational_role_hypotheses=[role]))

    @pytest.mark.parametrize("role", sorted(cp.GENERIC_ROLE_HYPOTHESES))
    def test_every_listed_placeholder_refuses(self, role):
        with pytest.raises(CampaignPreparationError, match="generic placeholder"):
            cp.seal_candidate_decision(candidate_draft(operational_role_hypotheses=[role]))

    def test_a_concrete_role_that_contains_a_generic_phrase_is_accepted(self):
        record = cp.seal_candidate_decision(
            candidate_draft(
                operational_role_hypotheses=["coding assistant for the Gepetto S5 worker tool loop"]
            )
        )
        assert cp.validate_candidate_decision(record) is record

    def test_a_blank_role_refuses(self):
        with pytest.raises(CampaignPreparationError, match="non-empty string"):
            cp.seal_candidate_decision(candidate_draft(operational_role_hypotheses=["   "]))

    def test_roles_must_be_sorted_and_unique(self):
        with pytest.raises(CampaignPreparationError, match="must be sorted"):
            cp.seal_candidate_decision(
                candidate_draft(operational_role_hypotheses=["zeta role for S5", "alpha role for S2"])
            )

    def test_a_repeated_role_refuses(self):
        with pytest.raises(CampaignPreparationError, match="must not repeat"):
            cp.seal_candidate_decision(
                candidate_draft(operational_role_hypotheses=["alpha role for S2", "alpha role for S2"])
            )

    def test_evidence_ids_must_be_sorted_and_unique(self):
        with pytest.raises(CampaignPreparationError, match="must be sorted"):
            cp.seal_candidate_decision(candidate_draft(evidence_record_ids=[RECORD_B, RECORD_A]))


class TestEvidenceScopeVersusCandidacy:
    def test_evidence_only_base_and_admitted_derivative_stay_distinct(self):
        shared = column()["column_id"]
        base = cp.seal_candidate_decision(
            candidate_draft(
                artifact=NEMOTRON,
                decision=cp.EVIDENCE_ONLY,
                authority=AGENT,
                column_id=shared,
                rationale="complete evidence scope; no campaign slot this pass",
            )
        )
        derivative = candidate(column_id=shared)
        assert base["decision"] == cp.EVIDENCE_ONLY
        assert derivative["decision"] == cp.ADMITTED
        assert base["candidate_decision_id"] != derivative["candidate_decision_id"]
        assert base["record_digest"] != derivative["record_digest"]

    def test_one_artifact_may_hold_different_decisions_in_different_columns(self):
        first = candidate()
        other_column = column(runtime_family="trtllm", baseline_runtime_version="1.3.0rc22")
        second = cp.seal_candidate_decision(
            candidate_draft(
                decision=cp.DEFERRED, authority=AGENT, column_id=other_column["column_id"]
            )
        )
        assert first["candidate_decision_id"] != second["candidate_decision_id"]


class TestValidatorsDoNotMutate:
    def test_column_validation_leaves_the_record_untouched(self):
        record = column()
        before = copy.deepcopy(record)
        assert cp.validate_column_preparation(record) is record
        assert record == before

    def test_candidate_validation_leaves_the_record_untouched(self):
        record = candidate()
        before = copy.deepcopy(record)
        assert cp.validate_candidate_decision(record) is record
        assert record == before

    def test_sealing_a_column_never_touches_the_draft(self):
        draft = column_draft()
        before = copy.deepcopy(draft)
        sealed = cp.seal_column_preparation(draft)
        assert draft == before
        assert sealed is not draft
        assert "column_id" not in draft

    def test_sealing_a_candidate_never_touches_the_draft(self):
        draft = candidate_draft()
        before = copy.deepcopy(draft)
        sealed = cp.seal_candidate_decision(draft)
        assert draft == before
        assert sealed is not draft
        assert "candidate_decision_id" not in draft

    def test_a_rejected_seal_leaves_the_draft_untouched(self):
        draft = column_draft(blockers=["BLOCKED_EVIDENCE"])
        before = copy.deepcopy(draft)
        with pytest.raises(CampaignPreparationError):
            cp.seal_column_preparation(draft)
        assert draft == before

    def test_canonical_deviations_leave_the_input_untouched(self):
        deviations = [deviation()]
        before = copy.deepcopy(deviations)
        cp.canonical_image_deviations(deviations)
        assert deviations == before

    @pytest.mark.parametrize("factory", [column, candidate])
    def test_a_non_mapping_record_refuses(self, factory):
        validator = (
            cp.validate_column_preparation if factory is column else cp.validate_candidate_decision
        )
        with pytest.raises(CampaignPreparationError, match="must be a mapping"):
            validator(["not", "a", "record"])


class TestSharedRules:
    def test_both_records_use_the_same_digest_rule(self):
        assert cp.compute_record_digest(column()) == column()["record_digest"]
        assert cp.compute_record_digest(candidate()) == candidate()["record_digest"]

    def test_the_hash_rules_are_named_and_versioned(self):
        assert cp.RECORD_DIGEST_RULE == "llmac-preparation-record-digest@v1"
        assert cp.COLUMN_ID_RULE == "llmac-column-id@v1"
        assert cp.CANDIDATE_DECISION_ID_RULE == "llmac-candidate-decision-id@v1"

    def test_the_manifest_reference_shape_matches_a_manifest_digest(self):
        assert column()["runtime_evidence_manifest_refs"] == [MANIFEST_REF]
        assert len(MANIFEST_REF) == 64

    def test_the_baseline_digest_shape_matches_the_evidence_contract(self):
        assert column()["baseline_image_digest"] == NGC_2606
        assert NGC_2606.startswith("sha256:")

    def test_gemma_stays_the_shared_artifact_fixture(self):
        assert candidate()["artifact_identity"] == GEMMA
