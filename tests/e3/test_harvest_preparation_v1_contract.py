# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Harvest Preparation v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HarvestPreparationV1Tests"
# FilePath: "tests/e3/test_harvest_preparation_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Harvest Step and Harvest Completion: outcome and timestamp closure,
#   reading-ref binding, the four dependency classes a COMPLETE verdict is proved against,
#   summary-versus-evidence shape, the admitted EXACT duty and stage-4 exclusion.
# Version: "0.1.0"
# DocID: "c4999f68571e02e5d8c88770204b160c718a9ac14e853ae577931680409ce113"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HarvestPreparationV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as hp
from Gepetto.E3.llmac.contracts.harvest_preparation_v1 import HarvestPreparationError

from .corpus_v2_test_support import GEMMA, NEMOTRON, absent_record, applicability, source_record
from .harvest_preparation_v1_test_support import (
    AGENT_AUTHORITY,
    CANDIDATE,
    CANDIDATE_REF,
    EV_CONTAINER_DOCS,
    EV_KNOWN_ISSUES,
    EV_KNOWN_ISSUES_COVERAGE,
    EV_MODEL_CARD,
    EVIDENCE,
    INTERACTION_STEP,
    MANIFEST,
    MANIFEST_REF,
    STEP_REF,
    blocked_completion,
    candidate,
    completion,
    completion_draft,
    dependencies,
    interaction_result,
    lead_step,
    result,
    runtime_target,
    sealed_manifest,
    source_class_results,
    step,
    step_draft,
)


def hand_stamped(**kwargs):
    """A structurally perfect, correctly stamped record that was never proved."""
    draft = completion_draft(**kwargs)
    draft[hp.HARVEST_COMPLETION_ID_FIELD] = hp.compute_harvest_completion_id(draft)
    draft[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(draft)
    return draft


class TestHarvestStep:
    def test_a_valid_step_validates(self):
        record = step()
        assert hp.validate_harvest_step(record) is record

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert hp.HARVEST_STEP_FIELDS == (
            "harvest_step_schema_version",
            "harvest_step_id",
            "record_digest",
            "supersedes",
            "sequence",
            "knowledge_domain",
            "acquisition_surface",
            "source_class",
            "targets_sought",
            "selector",
            "queries_or_argv",
            "outcome",
            "resulting_record_ids",
            "blocker",
            "started_at",
            "completed_at",
        )

    def test_the_v03_vocabularies_are_closed(self):
        assert hp.KNOWLEDGE_DOMAINS == ("MODEL_ARTIFACT", "RUNTIME", "RUNTIME_MODEL_INTERACTION")
        assert hp.STEP_OUTCOMES == ("BLOCKED", "HIT", "MISS", "PARTIAL")
        assert len(hp.ACQUISITION_SURFACES) == 12

    @pytest.mark.parametrize(
        "field,value",
        [
            ("knowledge_domain", "RUNTIME_ONLY"),
            ("acquisition_surface", "BLOG_POST"),
            ("source_class", "release_notes"),
            ("outcome", "SKIPPED"),
        ],
    )
    def test_an_out_of_vocabulary_value_refuses(self, field, value):
        with pytest.raises(HarvestPreparationError, match=field):
            hp.seal_harvest_step(step_draft(**{field: value}))

    @pytest.mark.parametrize("sequence", [0, -1, True, "1"])
    def test_a_non_positive_sequence_refuses(self, sequence):
        with pytest.raises(HarvestPreparationError, match="sequence"):
            hp.seal_harvest_step(step_draft(sequence=sequence))

    def test_blocked_requires_a_blocker(self):
        with pytest.raises(HarvestPreparationError, match="blocker"):
            hp.seal_harvest_step(step_draft(outcome="BLOCKED"))

    @pytest.mark.parametrize("outcome", ["HIT", "MISS", "PARTIAL"])
    def test_a_non_blocked_outcome_forbids_a_blocker(self, outcome):
        with pytest.raises(HarvestPreparationError, match="forbids a blocker"):
            hp.seal_harvest_step(step_draft(outcome=outcome, blocker="tracker rate limit"))

    def test_a_blocked_step_with_a_blocker_validates(self):
        record = hp.seal_harvest_step(
            step_draft(outcome="BLOCKED", blocker="tracker rate limit", resulting_record_ids=())
        )
        assert hp.validate_harvest_step(record) is record

    def test_completed_before_started_refuses(self):
        with pytest.raises(HarvestPreparationError, match="must not precede started_at"):
            hp.seal_harvest_step(
                step_draft(started_at="2026-07-26T11:05:00Z", completed_at="2026-07-26T11:00:00Z")
            )

    def test_equal_timestamps_are_accepted(self):
        record = step(started_at="2026-07-26T11:00:00Z", completed_at="2026-07-26T11:00:00Z")
        assert hp.validate_harvest_step(record) is record

    def test_a_non_utc_timestamp_refuses(self):
        with pytest.raises(HarvestPreparationError, match="started_at"):
            hp.seal_harvest_step(step_draft(started_at="2026-07-26T11:00:00+02:00"))

    def test_unsorted_result_ids_refuse(self):
        with pytest.raises(HarvestPreparationError, match="must be sorted"):
            hp.seal_harvest_step(step_draft(resulting_record_ids=["b" * 64, "a" * 64]))

    def test_an_empty_selector_refuses(self):
        with pytest.raises(HarvestPreparationError, match="selector is invalid"):
            hp.seal_harvest_step(step_draft(selector=[]))

    def test_the_selector_reuses_subject_selector_validation(self):
        bad = {"scope": "EXACT", "artifact_identity": "HF:nvidia/Gemma@abc"}
        with pytest.raises(HarvestPreparationError, match="selector is invalid"):
            hp.seal_harvest_step(step_draft(selector=[bad]))

    def test_identity_covers_the_search_and_not_its_result(self):
        assert hp.HARVEST_STEP_IDENTITY_FIELDS == (
            "sequence",
            "knowledge_domain",
            "acquisition_surface",
            "source_class",
            "targets_sought",
            "selector",
            "queries_or_argv",
            "harvest_step_schema_version",
        )

    def test_a_rerun_that_changes_the_outcome_keeps_the_step_id(self):
        first = step(outcome="MISS", resulting_record_ids=())
        second = step()
        assert first["harvest_step_id"] == second["harvest_step_id"]
        assert first["record_digest"] != second["record_digest"]

    def test_a_changed_query_moves_the_step_id(self):
        assert step()["harvest_step_id"] != step(queries_or_argv=["gb10 sm121"])["harvest_step_id"]

    def test_tampering_invalidates_the_digest(self):
        record = dict(step(), completed_at="2026-07-26T12:00:00Z")
        with pytest.raises(HarvestPreparationError, match="record_digest does not reproduce"):
            hp.validate_harvest_step(record)

    def test_a_stage_4_surface_is_recognised(self):
        assert hp.STAGE_4_SURFACES == ("FORUM_OR_SOCIAL_LEAD",)
        assert hp.is_stage_4_surface("FORUM_OR_SOCIAL_LEAD")
        assert not hp.is_stage_4_surface("OFFICIAL_ISSUE_OR_PR")


class TestHarvestCompletionEnvelope:
    def test_a_valid_completion_validates(self):
        record = completion()
        assert hp.validate_harvest_completion(record, **dependencies()) is record

    def test_the_field_set_carries_both_the_id_and_the_reading_ref(self):
        assert hp.HARVEST_COMPLETION_FIELDS == (
            "harvest_completion_schema_version",
            "harvest_completion_id",
            "record_digest",
            "supersedes",
            "artifact_identity",
            "runtime_target",
            "platform_class",
            "profile_variant",
            "candidate_decision_id",
            "candidate_decision_ref",
            "harvest_step_refs",
            "evidence_manifest_refs",
            "source_class_results",
            "issue_sweep_ref",
            "runtime_model_interaction_result",
            "conflict_refs",
            "unresolved_profile_questions",
            "terminal_blocker",
            "verdict",
        )

    def test_the_reading_ref_stays_out_of_the_business_identity(self):
        assert "candidate_decision_ref" not in hp.HARVEST_COMPLETION_IDENTITY_FIELDS
        assert "candidate_decision_id" in hp.HARVEST_COMPLETION_IDENTITY_FIELDS

    def test_source_class_results_hold_exactly_the_four_ap3_classes(self):
        assert sorted(completion()["source_class_results"]) == [
            "container_docs",
            "known_issues",
            "model_card",
            "vendor_playbook",
        ]

    def test_a_missing_source_class_refuses(self):
        results = source_class_results()
        results.pop("vendor_playbook")
        with pytest.raises(HarvestPreparationError, match="missing required field"):
            hp.seal_harvest_completion(completion_draft(results=results), **dependencies())

    def test_a_fifth_source_class_refuses(self):
        results = dict(source_class_results(), release_notes=result())
        with pytest.raises(HarvestPreparationError, match="unknown field"):
            hp.seal_harvest_completion(completion_draft(results=results), **dependencies())

    def test_complete_requires_a_record_for_every_class(self):
        results = source_class_results(container_docs=result(hp.STATUS_ASSERTED, []))
        with pytest.raises(HarvestPreparationError, match="requires a record for every source class"):
            hp.seal_harvest_completion(completion_draft(results=results), **dependencies())

    def test_complete_requires_the_issue_sweep(self):
        with pytest.raises(HarvestPreparationError, match="requires a bound issue_sweep_ref"):
            hp.seal_harvest_completion(completion_draft(issue_sweep_ref=None), **dependencies())

    @pytest.mark.parametrize("field", hp.COMPLETION_REQUIRED_LISTS)
    def test_complete_requires_non_empty_steps_and_manifests(self, field):
        with pytest.raises(HarvestPreparationError, match="requires non-empty"):
            hp.seal_harvest_completion(completion_draft(**{field: []}), **dependencies())

    def test_complete_forbids_a_terminal_blocker(self):
        with pytest.raises(HarvestPreparationError, match="forbids a terminal_blocker"):
            hp.seal_harvest_completion(
                completion_draft(terminal_blocker="BLOCKED_EVIDENCE"), **dependencies()
            )

    def test_complete_forbids_unresolved_questions(self):
        with pytest.raises(HarvestPreparationError, match="forbids unresolved_profile_questions"):
            hp.seal_harvest_completion(
                completion_draft(unresolved_profile_questions=["which kv fraction holds?"]),
                **dependencies(),
            )

    def test_blocked_requires_a_terminal_blocker(self):
        with pytest.raises(HarvestPreparationError, match="terminal_blocker"):
            hp.seal_harvest_completion(completion_draft(verdict="BLOCKED"))

    def test_a_blocked_completion_validates_without_a_dependency_set(self):
        record = blocked_completion(
            results=source_class_results(container_docs=result(hp.STATUS_ASSERTED, [])),
            issue_sweep_ref=None,
            unresolved_profile_questions=["which kv fraction holds?"],
        )
        assert hp.validate_harvest_completion(record) is record

    def test_the_runtime_target_subject_must_match_the_artifact(self):
        with pytest.raises(HarvestPreparationError, match="does not match artifact_identity"):
            hp.seal_harvest_completion(
                completion_draft(runtime_target=runtime_target(artifact=NEMOTRON)), **dependencies()
            )

    def test_the_verdict_stays_out_of_identity(self):
        first = completion()
        second = blocked_completion(issue_sweep_ref=None)
        assert first["harvest_completion_id"] == second["harvest_completion_id"]
        assert first["record_digest"] != second["record_digest"]


class TestCompletionDependencyClasses:
    @pytest.mark.parametrize("missing", hp.COMPLETION_DEPENDENCY_KINDS)
    def test_complete_without_a_dependency_class_refuses(self, missing):
        record = completion()
        deps = dependencies()
        deps[missing] = None
        with pytest.raises(HarvestPreparationError, match=f"dependency class\\(es\\): {missing}"):
            hp.validate_harvest_completion(record, **deps)

    def test_complete_cannot_be_certified_bare(self):
        record = completion()
        with pytest.raises(HarvestPreparationError, match="cannot be certified without"):
            hp.validate_harvest_completion(record)

    def test_the_sealer_also_demands_the_dependency_set(self):
        with pytest.raises(HarvestPreparationError, match="cannot be certified without"):
            hp.seal_harvest_completion(completion_draft())


class TestCompletionStepBinding:
    def test_steps_are_addressed_by_reading_digest(self):
        record = completion()
        assert record["harvest_step_refs"] == [STEP_REF]
        assert STEP_REF == INTERACTION_STEP["record_digest"]

    def test_a_step_business_id_cannot_substitute_for_its_digest(self):
        record = hand_stamped(step_refs=[INTERACTION_STEP["harvest_step_id"]])
        with pytest.raises(HarvestPreparationError, match=r"step reading\(s\) that were not supplied"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_an_unsupplied_step_reading_refuses(self):
        record = hand_stamped(step_refs=["a" * 64])
        with pytest.raises(HarvestPreparationError, match="were not supplied"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_a_duplicate_supplied_step_refuses(self):
        record = completion()
        with pytest.raises(HarvestPreparationError, match="duplicate record_digest"):
            hp.validate_harvest_completion(
                record, **dependencies(steps=[INTERACTION_STEP, dict(INTERACTION_STEP)])
            )

    def test_stage_4_leads_alone_cannot_complete(self):
        lead = lead_step()
        record = hand_stamped(step_refs=[lead["record_digest"]])
        with pytest.raises(HarvestPreparationError, match="stage-4 discovery leads alone"):
            hp.validate_harvest_completion(record, **dependencies(steps=[lead]))

    def test_a_stage_4_lead_beside_an_official_step_is_fine(self):
        lead = lead_step()
        record = completion(
            step_refs=sorted([lead["record_digest"], STEP_REF]), steps=[lead, INTERACTION_STEP]
        )
        assert (
            hp.validate_harvest_completion(record, **dependencies(steps=[lead, INTERACTION_STEP]))
            is record
        )

    def test_interaction_records_need_an_interaction_step(self):
        runtime_only = step(knowledge_domain="RUNTIME", sequence=4)
        record = hand_stamped(step_refs=[runtime_only["record_digest"]])
        with pytest.raises(HarvestPreparationError, match="no referenced RUNTIME_MODEL_INTERACTION"):
            hp.validate_harvest_completion(record, **dependencies(steps=[runtime_only]))


class TestCompletionCandidateBinding:
    def test_both_the_id_and_the_reading_ref_are_carried(self):
        record = completion()
        assert record["candidate_decision_ref"] == CANDIDATE_REF
        assert record["candidate_decision_id"] == CANDIDATE["candidate_decision_id"]

    def test_a_matching_id_with_the_wrong_reading_refuses(self):
        record = hand_stamped(candidate_decision_ref="a" * 64)
        with pytest.raises(HarvestPreparationError, match="candidate_decision_ref .* does not match"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_a_superseding_candidate_reading_refuses_the_old_ref(self):
        successor = candidate(rationale="re-read after the vendor card moved")
        assert successor["candidate_decision_id"] == CANDIDATE["candidate_decision_id"]
        assert successor["record_digest"] != CANDIDATE["record_digest"]
        record = completion()
        with pytest.raises(HarvestPreparationError, match="candidate_decision_ref"):
            hp.validate_harvest_completion(record, **dependencies(candidate=successor))

    def test_a_mismatched_candidate_id_refuses(self):
        other = candidate(artifact=NEMOTRON)
        record = completion()
        with pytest.raises(HarvestPreparationError, match="candidate_decision_id .* does not match"):
            hp.validate_harvest_completion(record, **dependencies(candidate=other))


class TestCompletionEvidenceProof:
    def test_a_referenced_record_that_was_not_supplied_refuses(self):
        record = completion()
        with pytest.raises(HarvestPreparationError, match="does not supply referenced record"):
            hp.validate_harvest_completion(
                record, **dependencies(evidence_records=[EV_MODEL_CARD, EV_CONTAINER_DOCS])
            )

    def test_an_evidence_id_outside_every_sealed_manifest_refuses(self):
        thin = sealed_manifest([EV_MODEL_CARD["record_id"]])
        record = hand_stamped(evidence_manifest_refs=[thin["manifest_digest"]])
        with pytest.raises(HarvestPreparationError, match="not carried by any supplied SEALED manifest"):
            hp.validate_harvest_completion(record, **dependencies(manifests=[thin]))

    def test_an_unsealed_manifest_cannot_vouch(self):
        opened = dict(MANIFEST, manifest_state="OPEN", sealed_at=None, manifest_digest=None)
        record = completion()
        with pytest.raises(HarvestPreparationError, match="only a SEALED manifest may vouch"):
            hp.validate_harvest_completion(record, **dependencies(manifests=[opened]))

    def test_a_manifest_the_completion_never_named_refuses(self):
        extra = sealed_manifest([EV_MODEL_CARD["record_id"]])
        record = completion()
        with pytest.raises(HarvestPreparationError, match="does not name"):
            hp.validate_harvest_completion(record, **dependencies(manifests=[MANIFEST, extra]))

    def test_a_named_manifest_that_was_not_supplied_refuses(self):
        record = hand_stamped(evidence_manifest_refs=sorted([MANIFEST_REF, "a" * 64]))
        with pytest.raises(HarvestPreparationError, match=r"manifest\(s\) that were not supplied"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_an_invalid_evidence_record_refuses(self):
        broken = dict(EV_MODEL_CARD, confidence="VERY_HIGH")
        record = completion()
        with pytest.raises(HarvestPreparationError, match="invalid record"):
            hp.validate_harvest_completion(
                record,
                **dependencies(
                    evidence_records=[broken] + EVIDENCE[1:]
                ),
            )

    def test_a_fabricated_asserted_status_refuses(self):
        record = hand_stamped(
            results=source_class_results(
                known_issues=result(hp.STATUS_ASSERTED, [EV_KNOWN_ISSUES["record_id"]])
            )
        )
        with pytest.raises(HarvestPreparationError, match="claims ASSERTED but .* carries status"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_a_fabricated_coverage_only_status_refuses(self):
        record = hand_stamped(
            results=source_class_results(
                model_card=result(hp.STATUS_COVERAGE_ONLY, [EV_MODEL_CARD["record_id"]])
            )
        )
        with pytest.raises(
            HarvestPreparationError, match="is a SOURCE_ASSERTION, not a COVERAGE_REFERENCE"
        ):
            hp.validate_harvest_completion(record, **dependencies())

    def test_a_record_from_another_source_class_refuses(self):
        record = hand_stamped(
            results=source_class_results(
                model_card=result(hp.STATUS_ASSERTED, [EV_CONTAINER_DOCS["record_id"]])
            )
        )
        with pytest.raises(HarvestPreparationError, match="carries source_class"):
            hp.validate_harvest_completion(record, **dependencies())

    @pytest.mark.parametrize("status", hp.SOURCE_RESULT_STATUSES)
    def test_every_status_maps_to_a_declared_evidence_shape(self, status):
        assert status in hp.STATUS_EVIDENCE_SHAPE


class TestAdmittedExactSubjectDuty:
    def test_the_admitted_duty_reads_actual_applicability_not_the_label(self):
        family_issue = absent_record(
            source_class="known_issues",
            applicability=applicability(subject_scope="FAMILY", model_family="Gemma-4"),
        )
        manifest = sealed_manifest(
            [record["record_id"] for record in EVIDENCE] + [family_issue["record_id"]]
        )
        emitting = step(resulting_record_ids=[family_issue["record_id"]])
        record = hand_stamped(
            results=source_class_results(
                known_issues=result(hp.STATUS_ABSENT_VERIFIED, [family_issue["record_id"]])
            ),
            interaction=result(hp.STATUS_ABSENT_VERIFIED, [family_issue["record_id"]]),
            step_refs=[emitting["record_digest"]],
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        assert record["source_class_results"]["known_issues"]["status"] == hp.STATUS_ABSENT_VERIFIED
        with pytest.raises(HarvestPreparationError, match="applies to .* not EXACT"):
            hp.validate_harvest_completion(
                record,
                **dependencies(
                    steps=[emitting],
                    evidence_records=EVIDENCE + [family_issue],
                    manifests=[manifest],
                ),
            )

    def test_a_coverage_only_known_issues_result_refuses_for_an_admitted_cell(self):
        record = hand_stamped(
            results=source_class_results(
                known_issues=result(hp.STATUS_COVERAGE_ONLY, [EV_KNOWN_ISSUES_COVERAGE["record_id"]])
            )
        )
        with pytest.raises(HarvestPreparationError, match="exact-subject evidence"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_a_non_admitted_candidate_does_not_carry_the_duty(self):
        proposal = candidate(decision=cprep.EVIDENCE_ONLY, authority=AGENT_AUTHORITY)
        record = completion(
            results=source_class_results(
                known_issues=result(hp.STATUS_COVERAGE_ONLY, [EV_KNOWN_ISSUES_COVERAGE["record_id"]])
            ),
            candidate_decision_id=proposal["candidate_decision_id"],
            candidate_decision_ref=proposal["record_digest"],
            candidate=proposal,
        )
        assert hp.validate_harvest_completion(record, **dependencies(candidate=proposal)) is record

    def test_exact_subject_statuses_are_the_two_stated_ones(self):
        assert hp.EXACT_SUBJECT_STATUSES == ("ABSENT_VERIFIED", "ASSERTED")


class TestValidatorsDoNotMutate:
    def test_step_validation_leaves_the_record_untouched(self):
        record = step()
        before = copy.deepcopy(record)
        assert hp.validate_harvest_step(record) is record
        assert record == before

    def test_completion_validation_leaves_record_and_dependencies_untouched(self):
        record = completion()
        deps = dependencies()
        before = (copy.deepcopy(record), copy.deepcopy(deps))
        hp.validate_harvest_completion(record, **deps)
        assert (record, deps) == before

    def test_sealing_never_touches_the_draft(self):
        draft = completion_draft()
        before = copy.deepcopy(draft)
        sealed = hp.seal_harvest_completion(draft, **dependencies())
        assert draft == before
        assert "harvest_completion_id" not in draft
        assert sealed is not draft

    def test_a_rejected_seal_leaves_the_draft_untouched(self):
        draft = completion_draft(issue_sweep_ref=None)
        before = copy.deepcopy(draft)
        with pytest.raises(HarvestPreparationError):
            hp.seal_harvest_completion(draft, **dependencies())
        assert draft == before

    @pytest.mark.parametrize("validator", [hp.validate_harvest_step, hp.validate_harvest_completion])
    def test_a_non_mapping_record_refuses(self, validator):
        with pytest.raises(HarvestPreparationError, match="must be a mapping"):
            validator(["not", "a", "record"])


class TestSharedRules:
    def test_the_digest_rule_is_shared_with_the_column_contract(self):
        assert hp.RECORD_DIGEST_RULE == cprep.RECORD_DIGEST_RULE
        assert hp.compute_record_digest is cprep.compute_record_digest

    def test_the_id_rules_are_named_and_versioned(self):
        assert hp.HARVEST_STEP_ID_RULE == "llmac-harvest-step-id@v1"
        assert hp.HARVEST_COMPLETION_ID_RULE == "llmac-harvest-completion-id@v1"

    def test_referenced_evidence_ids_gather_all_three_slots(self):
        record = completion()
        gathered = hp.referenced_evidence_ids(record)
        assert EV_MODEL_CARD["record_id"] in gathered
        assert EV_KNOWN_ISSUES["record_id"] in gathered
        assert gathered == sorted(set(gathered))

    def test_a_hand_stamped_complete_record_is_still_refused(self):
        record = hand_stamped()
        assert record[hp.RECORD_DIGEST_FIELD] == hp.compute_record_digest(record)
        with pytest.raises(HarvestPreparationError, match="cannot be certified without"):
            hp.validate_harvest_completion(record)

    def test_the_artifact_fixture_stays_shared(self):
        assert completion()["artifact_identity"] == GEMMA
        assert interaction_result()["record_ids"] == [EV_KNOWN_ISSUES["record_id"]]
        assert source_record is not None
