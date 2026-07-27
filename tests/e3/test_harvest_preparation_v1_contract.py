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
#   Contract tests for Harvest Completion: reading-ref binding, the five dependency classes
#   a COMPLETE verdict is proved against, summary-versus-evidence shape and reach, conflict
#   applicability, the admitted EXACT duty, sweep closure and partial-BLOCKED truth.
# Version: "0.1.0"
# DocID: "c4999f68571e02e5d8c88770204b160c718a9ac14e853ae577931680409ce113"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HarvestPreparationV1", "E3.LlmacContracts.HarvestStepV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.HarvestStepV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as hp
from Gepetto.E3.llmac.contracts import harvest_step_v1 as hs
from Gepetto.E3.llmac.contracts.harvest_preparation_v1 import HarvestPreparationError

from .corpus_v2_test_support import GEMMA, NEMOTRON, absent_record, applicability, source_record
from .harvest_step_v1_test_support import class_step, lead_step, step
from .harvest_preparation_v1_test_support import (
    AGENT_AUTHORITY,
    SWEEP,
    SWEEP_REF,
    bare_results,
    blocked_sweep,
    reaching,
    sweep,
    sweep_for,
    CANDIDATE,
    CANDIDATE_REF,
    EV_CONTAINER_DOCS,
    EV_KNOWN_ISSUES,
    EV_KNOWN_ISSUES_COVERAGE,
    EV_MODEL_CARD,
    EV_VENDOR_PLAYBOOK,
    EVIDENCE,
    INTERACTION_STEP,
    MANIFEST,
    MANIFEST_REF,
    STEP_REF,
    STEP_REFS,
    STEPS,
    blocked_completion,
    candidate,
    completion,
    completion_draft,
    dependencies,
    interaction_result,
    result,
    runtime_target,
    sealed_manifest,
    source_class_results,
)


def hand_stamped(**kwargs):
    """A structurally perfect, correctly stamped record that was never proved."""
    draft = completion_draft(**kwargs)
    draft[hp.HARVEST_COMPLETION_ID_FIELD] = hp.compute_harvest_completion_id(draft)
    draft[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(draft)
    return draft


def hand_stamped_blocked(**kwargs):
    """A blocked reading stamped without ever being checked against a dependency set."""
    kwargs.setdefault("verdict", hp.COMPLETION_BLOCKED)
    kwargs.setdefault("terminal_blocker", "BLOCKED_EVIDENCE")
    kwargs.setdefault("step_refs", [])
    kwargs.setdefault("evidence_manifest_refs", [])
    kwargs.setdefault("results", bare_results())
    kwargs.setdefault("interaction", result(hp.STATUS_ASSERTED, []))
    kwargs.setdefault("issue_sweep_ref", None)
    draft = completion_draft(**kwargs)
    draft[hp.HARVEST_COMPLETION_ID_FIELD] = hp.compute_harvest_completion_id(draft)
    draft[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(draft)
    return draft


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

    def test_a_bare_blocked_completion_validates_without_a_dependency_set(self):
        record = blocked_completion(unresolved_profile_questions=["which kv fraction holds?"])
        assert hp.validate_harvest_completion(record) is record

    def test_the_runtime_target_subject_must_match_the_artifact(self):
        with pytest.raises(HarvestPreparationError, match="does not match artifact_identity"):
            hp.seal_harvest_completion(
                completion_draft(runtime_target=runtime_target(artifact=NEMOTRON)), **dependencies()
            )

    def test_the_verdict_stays_out_of_identity(self):
        first = completion()
        second = blocked_completion()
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
        assert record["harvest_step_refs"] == STEP_REFS
        assert STEP_REF in STEP_REFS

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
                record, **dependencies(steps=list(STEPS) + [dict(INTERACTION_STEP)])
            )

    def test_stage_4_leads_alone_cannot_complete(self):
        lead = lead_step()
        record = hand_stamped(step_refs=[lead["record_digest"]])
        with pytest.raises(HarvestPreparationError, match="discovery leads"):
            hp.validate_harvest_completion(record, **dependencies(steps=[lead]))

    def test_a_stage_4_lead_beside_an_official_step_is_fine(self):
        lead = lead_step()
        refs = sorted(STEP_REFS + [lead["record_digest"]])
        steps = list(STEPS) + [lead]
        record = completion(step_refs=refs, steps=steps)
        assert hp.validate_harvest_completion(record, **dependencies(steps=steps)) is record

    def test_interaction_records_need_an_interaction_step(self):
        runtime_only = step(knowledge_domain="RUNTIME", sequence=4)
        record = hand_stamped(step_refs=[runtime_only["record_digest"]])
        with pytest.raises(HarvestPreparationError, match="no referenced RUNTIME_MODEL_INTERACTION"):
            hp.validate_harvest_completion(record, **dependencies(steps=[runtime_only]))

    def test_a_sweep_backed_by_uncited_steps_refuses(self):
        other = class_step(
            "EXACT_ARTIFACT",
            sequence=7,
            queries_or_argv=["repo:vllm-project/vllm nvidia/Gemma-4-31B-IT-NVFP4 is:closed"],
        )
        record = hand_stamped(issue_sweep_ref=sweep_for(other)["record_digest"])
        with pytest.raises(HarvestPreparationError, match="does not cite"):
            hp.validate_harvest_completion(
                record,
                **dependencies(steps=list(STEPS) + [other], issue_sweep=sweep_for(other)),
            )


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
            applicability=reaching(subject_scope="FAMILY", model_family="Gemma-4"),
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
            issue_sweep_ref=sweep_for(emitting)["record_digest"],
        )
        assert record["source_class_results"]["known_issues"]["status"] == hp.STATUS_ABSENT_VERIFIED
        with pytest.raises(HarvestPreparationError, match="applies to .* not EXACT"):
            hp.validate_harvest_completion(
                record,
                **dependencies(
                    steps=[emitting],
                    evidence_records=EVIDENCE + [family_issue],
                    manifests=[manifest],
                    issue_sweep=sweep_for(emitting),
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
        proposal_sweep = sweep(
            candidate=proposal,
            candidate_decision_id=proposal["candidate_decision_id"],
            candidate_decision_ref=proposal["record_digest"],
        )
        deps = dependencies(candidate=proposal, issue_sweep=proposal_sweep)
        record = completion(
            results=source_class_results(
                known_issues=result(hp.STATUS_COVERAGE_ONLY, [EV_KNOWN_ISSUES_COVERAGE["record_id"]])
            ),
            candidate_decision_id=proposal["candidate_decision_id"],
            candidate_decision_ref=proposal["record_digest"],
            issue_sweep_ref=proposal_sweep["record_digest"],
            **deps,
        )
        assert hp.validate_harvest_completion(record, **deps) is record

    def test_exact_subject_statuses_are_the_two_stated_ones(self):
        assert hp.EXACT_SUBJECT_STATUSES == ("ABSENT_VERIFIED", "ASSERTED")


class TestValidatorsDoNotMutate:
    def test_step_validation_leaves_the_record_untouched(self):
        record = step()
        before = copy.deepcopy(record)
        assert hs.validate_harvest_step(record) is record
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

    def test_a_non_mapping_record_refuses(self):
        with pytest.raises(HarvestPreparationError, match="must be a mapping"):
            hp.validate_harvest_completion(["not", "a", "record"])


class TestSharedRules:
    def test_the_digest_rule_is_shared_with_the_column_contract(self):
        assert hp.RECORD_DIGEST_RULE == cprep.RECORD_DIGEST_RULE
        assert hp.compute_record_digest is cprep.compute_record_digest

    def test_the_id_rules_are_named_and_versioned(self):
        assert hs.HARVEST_STEP_ID_RULE == "llmac-harvest-step-id@v1"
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


class TestCompletionRequiresTheSweep:
    def test_the_sweep_is_the_fifth_dependency_class(self):
        assert hp.COMPLETION_DEPENDENCY_KINDS == (
            "candidate",
            "evidence_records",
            "issue_sweep",
            "manifests",
            "steps",
        )

    def test_complete_without_the_sweep_refuses(self):
        record = completion()
        deps = dependencies()
        deps["issue_sweep"] = None
        with pytest.raises(HarvestPreparationError, match="dependency class\\(es\\): issue_sweep"):
            hp.validate_harvest_completion(record, **deps)

    def test_the_sweep_ref_is_a_record_digest_not_a_prose_reference(self):
        assert completion()["issue_sweep_ref"] == SWEEP_REF
        with pytest.raises(HarvestPreparationError, match="issue_sweep_ref"):
            hp.seal_harvest_completion(
                completion_draft(issue_sweep_ref="sweep:vllm-project/vllm"), **dependencies()
            )

    def test_a_sweep_business_id_cannot_substitute_for_its_reading(self):
        record = hand_stamped(issue_sweep_ref=SWEEP["issue_sweep_id"])
        with pytest.raises(HarvestPreparationError, match="issue_sweep_ref .* does not match"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_a_sweep_for_another_candidate_reading_refuses(self):
        """Same business id, different reading: the proposal shares the decision identity."""
        proposal = candidate(decision=cprep.DEFERRED, authority=AGENT_AUTHORITY)
        other = sweep(
            candidate=proposal,
            candidate_decision_id=proposal["candidate_decision_id"],
            candidate_decision_ref=proposal["record_digest"],
        )
        record = hand_stamped(issue_sweep_ref=other["record_digest"])
        assert other["candidate_decision_id"] == SWEEP["candidate_decision_id"]
        with pytest.raises(HarvestPreparationError, match="candidate_decision_ref"):
            hp.validate_harvest_completion(record, **dependencies(issue_sweep=other))


class TestCompletionApplicability:
    def test_evidence_must_reach_the_bound_runtime_target(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.05"}),
        )
        manifest = sealed_manifest(
            [record["record_id"] for record in EVIDENCE] + [stray["record_id"]]
        )
        record = hand_stamped(
            results=source_class_results(
                model_card=result(hp.STATUS_ASSERTED, [stray["record_id"]])
            ),
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        with pytest.raises(HarvestPreparationError, match="does not reach runtime_target"):
            hp.validate_harvest_completion(
                record,
                **dependencies(
                    evidence_records=EVIDENCE + [stray], manifests=[manifest]
                ),
            )

    def test_evidence_for_another_platform_refuses(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(
                version={"scope": "EXACT", "exact": "26.06"}, device_class="proart_p16"
            ),
        )
        manifest = sealed_manifest(
            [record["record_id"] for record in EVIDENCE] + [stray["record_id"]]
        )
        record = hand_stamped(
            results=source_class_results(
                model_card=result(hp.STATUS_ASSERTED, [stray["record_id"]])
            ),
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        with pytest.raises(HarvestPreparationError, match="does not reach runtime_target"):
            hp.validate_harvest_completion(
                record,
                **dependencies(
                    evidence_records=EVIDENCE + [stray], manifests=[manifest]
                ),
            )

    def test_an_unspecified_runtime_version_cannot_answer_for_a_build(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "UNSPECIFIED"}),
        )
        manifest = sealed_manifest(
            [record["record_id"] for record in EVIDENCE] + [stray["record_id"]]
        )
        record = hand_stamped(
            results=source_class_results(
                model_card=result(hp.STATUS_ASSERTED, [stray["record_id"]])
            ),
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        with pytest.raises(HarvestPreparationError, match="does not reach runtime_target"):
            hp.validate_harvest_completion(
                record,
                **dependencies(
                    evidence_records=EVIDENCE + [stray], manifests=[manifest]
                ),
            )

    def test_the_interaction_result_is_held_to_the_same_reach(self):
        assert hp.validate_harvest_completion(completion(), **dependencies()) is not None


class TestBlockedDependencyBearing:
    def test_the_terminal_blockers_are_the_three_a_harvest_can_conclude(self):
        assert hp.COMPLETION_TERMINAL_BLOCKERS == (
            "BLOCKED_CONFLICT",
            "BLOCKED_ENVIRONMENT",
            "BLOCKED_EVIDENCE",
        )

    @pytest.mark.parametrize("blocker", ["BLOCKED_PROFILE", "BLOCKED_CATALOG", "BLOCKED_DEVICE"])
    def test_a_cell_blocker_a_harvest_cannot_conclude_refuses(self, blocker):
        with pytest.raises(HarvestPreparationError, match="terminal_blocker"):
            blocked_completion(terminal_blocker=blocker)

    def test_named_step_refs_require_supplied_steps(self):
        record = blocked_completion(step_refs=STEP_REFS, steps=list(STEPS))
        with pytest.raises(HarvestPreparationError, match="no steps were supplied"):
            hp.validate_harvest_completion(record)

    def test_named_step_refs_resolve_against_supplied_steps(self):
        record = blocked_completion(step_refs=STEP_REFS, steps=list(STEPS))
        assert hp.validate_harvest_completion(record, steps=list(STEPS)) is record

    def test_referenced_evidence_requires_records_and_manifests(self):
        record = blocked_completion(
            results=bare_results(
                model_card=result(hp.STATUS_ASSERTED, [EV_MODEL_CARD["record_id"]])
            ),
            evidence_manifest_refs=[MANIFEST_REF],
            evidence_records=EVIDENCE,
            manifests=[MANIFEST],
        )
        with pytest.raises(HarvestPreparationError, match="no evidence_records or"):
            hp.validate_harvest_completion(record)

    def test_evidence_records_and_manifests_must_arrive_together(self):
        record = blocked_completion(
            results=bare_results(
                model_card=result(hp.STATUS_ASSERTED, [EV_MODEL_CARD["record_id"]])
            ),
            evidence_manifest_refs=[MANIFEST_REF],
            evidence_records=EVIDENCE,
            manifests=[MANIFEST],
        )
        with pytest.raises(HarvestPreparationError, match="must be supplied together"):
            hp.validate_harvest_completion(record, evidence_records=EVIDENCE)

    def test_a_blocked_record_still_refuses_an_unresolvable_evidence_ref(self):
        record = hand_stamped_blocked(
            results=bare_results(model_card=result(hp.STATUS_ASSERTED, ["a" * 64])),
            evidence_manifest_refs=[MANIFEST_REF],
        )
        with pytest.raises(HarvestPreparationError, match="does not supply referenced record"):
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE, manifests=[MANIFEST]
            )

    def test_a_named_sweep_requires_the_supplied_sweep(self):
        record = blocked_completion(
            issue_sweep_ref=SWEEP_REF,
            step_refs=STEP_REFS,
            steps=list(STEPS),
            issue_sweep=SWEEP,
            candidate=CANDIDATE,
        )
        with pytest.raises(HarvestPreparationError, match="no issue_sweep was supplied"):
            hp.validate_harvest_completion(record, steps=list(STEPS), candidate=CANDIDATE)

    def test_a_named_sweep_resolves_against_the_supplied_sweep(self):
        record = blocked_completion(
            issue_sweep_ref=SWEEP_REF,
            step_refs=STEP_REFS,
            steps=list(STEPS),
            issue_sweep=SWEEP,
            candidate=CANDIDATE,
        )
        assert (
            hp.validate_harvest_completion(
                record, steps=list(STEPS), candidate=CANDIDATE, issue_sweep=SWEEP
            )
            is record
        )

    def test_a_bare_blocked_record_ignores_an_unrelated_supplied_sweep(self):
        record = blocked_completion()
        assert hp.validate_harvest_completion(record, issue_sweep=SWEEP) is record


class TestSweepVerdictClosure:
    def test_a_complete_completion_requires_a_complete_sweep(self):
        blocked = blocked_sweep()
        record = hand_stamped(issue_sweep_ref=blocked["record_digest"])
        with pytest.raises(HarvestPreparationError, match="may only be referenced by a BLOCKED"):
            hp.validate_harvest_completion(record, **dependencies(issue_sweep=blocked))

    @pytest.mark.parametrize("blocker", ["BLOCKED_ENVIRONMENT", "BLOCKED_EVIDENCE"])
    def test_a_blocked_sweep_fixes_the_completion_blocker(self, blocker):
        sweep_record = blocked_sweep(blocker)
        record = blocked_completion(
            issue_sweep_ref=sweep_record["record_digest"],
            terminal_blocker=blocker,
            step_refs=STEP_REFS,
            steps=list(STEPS),
            candidate=CANDIDATE,
            issue_sweep=sweep_record,
        )
        assert (
            hp.validate_harvest_completion(
                record, steps=list(STEPS), candidate=CANDIDATE, issue_sweep=sweep_record
            )
            is record
        )

    @pytest.mark.parametrize(
        "sweep_blocker,completion_blocker",
        [
            ("BLOCKED_ENVIRONMENT", "BLOCKED_EVIDENCE"),
            ("BLOCKED_EVIDENCE", "BLOCKED_ENVIRONMENT"),
            ("BLOCKED_EVIDENCE", "BLOCKED_CONFLICT"),
        ],
    )
    def test_an_incompatible_blocker_pair_refuses(self, sweep_blocker, completion_blocker):
        sweep_record = blocked_sweep(sweep_blocker)
        draft = completion_draft(
            verdict=hp.COMPLETION_BLOCKED,
            terminal_blocker=completion_blocker,
            issue_sweep_ref=sweep_record["record_digest"],
            results=bare_results(),
            interaction=result(hp.STATUS_ASSERTED, []),
            evidence_manifest_refs=[],
        )
        draft[hp.HARVEST_COMPLETION_ID_FIELD] = hp.compute_harvest_completion_id(draft)
        draft[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(draft)
        with pytest.raises(HarvestPreparationError, match="requires terminal_blocker"):
            hp.validate_harvest_completion(
                draft, steps=list(STEPS), candidate=CANDIDATE, issue_sweep=sweep_record
            )

    def test_the_blocker_map_is_the_two_stated_pairs(self):
        assert dict(hp.BLOCKER_BY_SWEEP_BLOCKER) == {
            "BLOCKED_ENVIRONMENT": "BLOCKED_ENVIRONMENT",
            "BLOCKED_EVIDENCE": "BLOCKED_EVIDENCE",
        }


class TestBlockedResultTruth:
    def _partial(self, **kwargs):
        kwargs.setdefault("verdict", hp.COMPLETION_BLOCKED)
        kwargs.setdefault("terminal_blocker", "BLOCKED_EVIDENCE")
        kwargs.setdefault("step_refs", [])
        kwargs.setdefault("interaction", result(hp.STATUS_ASSERTED, []))
        kwargs.setdefault("issue_sweep_ref", None)
        draft = completion_draft(**kwargs)
        draft[hp.HARVEST_COMPLETION_ID_FIELD] = hp.compute_harvest_completion_id(draft)
        draft[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(draft)
        return draft

    def test_a_blocked_fabricated_status_refuses(self):
        record = self._partial(
            results=bare_results(
                known_issues=result(hp.STATUS_ASSERTED, [EV_KNOWN_ISSUES["record_id"]])
            )
        )
        with pytest.raises(HarvestPreparationError, match="claims ASSERTED but .* carries status"):
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE, manifests=[MANIFEST]
            )

    def test_a_blocked_cross_source_class_record_refuses(self):
        record = self._partial(
            results=bare_results(
                model_card=result(hp.STATUS_ASSERTED, [EV_CONTAINER_DOCS["record_id"]])
            )
        )
        with pytest.raises(HarvestPreparationError, match="carries source_class"):
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE, manifests=[MANIFEST]
            )

    def test_a_blocked_unreachable_record_refuses(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.05"}),
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [stray["record_id"]]
        )
        record = self._partial(
            results=bare_results(model_card=result(hp.STATUS_ASSERTED, [stray["record_id"]])),
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        with pytest.raises(HarvestPreparationError, match="does not reach runtime_target"):
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE + [stray], manifests=[manifest]
            )

    def test_a_blocked_interaction_record_needs_an_interaction_step(self):
        runtime_only = class_step("EXACT_ARTIFACT", knowledge_domain="RUNTIME", sequence=8)
        record = self._partial(
            step_refs=[runtime_only["record_digest"]],
            interaction=result(hp.STATUS_ABSENT_VERIFIED, [EV_KNOWN_ISSUES["record_id"]]),
        )
        with pytest.raises(HarvestPreparationError, match="no referenced RUNTIME_MODEL_INTERACTION"):
            hp.validate_harvest_completion(
                record,
                steps=[runtime_only],
                evidence_records=EVIDENCE,
                manifests=[MANIFEST],
            )

    def test_a_blocked_record_is_not_held_to_four_class_closure(self):
        record = self._partial(
            results=bare_results(
                model_card=result(hp.STATUS_ASSERTED, [EV_MODEL_CARD["record_id"]])
            )
        )
        assert (
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE, manifests=[MANIFEST]
            )
            is record
        )

    def test_a_blocked_record_is_not_held_to_the_admitted_exact_subject_duty(self):
        record = self._partial(
            results=bare_results(
                known_issues=result(
                    hp.STATUS_COVERAGE_ONLY, [EV_KNOWN_ISSUES_COVERAGE["record_id"]]
                )
            )
        )
        assert (
            hp.validate_harvest_completion(
                record,
                candidate=CANDIDATE,
                evidence_records=EVIDENCE,
                manifests=[MANIFEST],
            )
            is record
        )


class TestConflictApplicability:
    def _conflicting(self, **applicability_overrides):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(**applicability_overrides),
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [stray["record_id"]]
        )
        return stray, manifest

    def test_complete_refuses_a_conflict_for_another_runtime_version(self):
        stray, manifest = self._conflicting(version={"scope": "EXACT", "exact": "26.05"})
        record = hand_stamped(
            conflict_refs=[stray["record_id"]],
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        with pytest.raises(HarvestPreparationError, match="conflict_refs names .* does not reach"):
            hp.validate_harvest_completion(
                record,
                **dependencies(evidence_records=EVIDENCE + [stray], manifests=[manifest]),
            )

    def test_blocked_refuses_a_conflict_for_another_platform(self):
        stray, manifest = self._conflicting(
            version={"scope": "EXACT", "exact": "26.06"}, device_class="proart_p16"
        )
        record = self._blocked(stray, manifest)
        with pytest.raises(HarvestPreparationError, match="conflict_refs names .* does not reach"):
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE + [stray], manifests=[manifest]
            )

    def test_blocked_refuses_a_conflict_for_another_subject(self):
        stray, manifest = self._conflicting(
            version={"scope": "EXACT", "exact": "26.06"}, artifact=NEMOTRON
        )
        record = self._blocked(stray, manifest)
        with pytest.raises(HarvestPreparationError, match="conflict_refs names .* does not reach"):
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE + [stray], manifests=[manifest]
            )

    def _blocked(self, stray, manifest):
        draft = completion_draft(
            verdict=hp.COMPLETION_BLOCKED,
            terminal_blocker="BLOCKED_CONFLICT",
            step_refs=[],
            results=bare_results(),
            interaction=result(hp.STATUS_ASSERTED, []),
            issue_sweep_ref=None,
            conflict_refs=[stray["record_id"]],
            evidence_manifest_refs=[manifest["manifest_digest"]],
        )
        draft[hp.HARVEST_COMPLETION_ID_FIELD] = hp.compute_harvest_completion_id(draft)
        draft[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(draft)
        return draft

    def test_a_reachable_manifested_conflict_stays_valid(self):
        record = completion(conflict_refs=[EV_CONTAINER_DOCS["record_id"]])
        assert hp.validate_harvest_completion(record, **dependencies()) is record

    def test_a_reachable_conflict_stays_valid_on_a_blocked_reading(self):
        record = self._blocked(EV_CONTAINER_DOCS, MANIFEST)
        assert (
            hp.validate_harvest_completion(
                record, evidence_records=EVIDENCE, manifests=[MANIFEST]
            )
            is record
        )

    def test_the_check_is_kind_agnostic(self):
        """A coverage reference is admitted on reach alone; no kind or status rule is added."""
        record = completion(conflict_refs=[EV_VENDOR_PLAYBOOK["record_id"]])
        assert hp.validate_harvest_completion(record, **dependencies()) is record

    def test_no_conflict_refs_needs_no_further_dependency(self):
        record = blocked_completion()
        assert record["conflict_refs"] == []
        assert hp.validate_harvest_completion(record) is record

    def test_an_unmanifested_conflict_still_refuses_first(self):
        record = hand_stamped(conflict_refs=["a" * 64])
        with pytest.raises(HarvestPreparationError, match="does not supply referenced record"):
            hp.validate_harvest_completion(record, **dependencies())

    def test_the_conflict_check_leaves_records_and_dependencies_untouched(self):
        record = completion(conflict_refs=[EV_CONTAINER_DOCS["record_id"]])
        deps = dependencies()
        before = (copy.deepcopy(record), copy.deepcopy(deps))
        hp.validate_harvest_completion(record, **deps)
        assert (record, deps) == before
