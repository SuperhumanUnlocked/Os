# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Issue Sweep v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.IssueSweepV1Tests"
# FilePath: "tests/e3/test_issue_sweep_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Issue Sweep v1: canonical runtime tracker, open-and-closed scope,
#   the five closed query classes, per-class proof that declared terms were literally
#   searched, Stage-2 backing steps, and the two dependency classes COMPLETE demands.
# Version: "0.1.0"
# DocID: "a8a95bab7d7929368459ce1b67afccb021b9285a22a934278c8859c73d4eb39d"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.IssueSweepV1", "E3.LlmacContracts.HarvestStepV1", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.HarvestStepV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import harvest_step_v1 as hs
from Gepetto.E3.llmac.contracts import issue_sweep_v1 as iss
from Gepetto.E3.llmac.contracts.issue_sweep_v1 import IssueSweepError

from .corpus_v2_test_support import NEMOTRON
from .harvest_preparation_v1_test_support import (
    CANDIDATE,
    CLASS_STEPS,
    STEP_REFS,
    STEPS,
    SWEEP,
    candidate,
    query_class_result,
    query_class_results,
    runtime_target,
    sweep,
    sweep_draft,
)
from .harvest_step_v1_test_support import CLASS_TERMS, class_step

ARTIFACT_STEP = CLASS_STEPS["EXACT_ARTIFACT"]


def stamped(*, backed_by=None, terms=("repo:vllm-project/vllm",), **kwargs):
    """A structurally perfect, correctly stamped sweep that was never certified.

    Terms default to the tracker prefix every class query carries, so these fixtures exercise
    the step-shape rules rather than tripping the per-class term proof first.
    """
    if backed_by is not None:
        refs = sorted(backed_by)
        kwargs["step_refs"] = refs
        kwargs["results"] = query_class_results(
            **{
                name: query_class_result(name=name, step_refs=refs, terms=list(terms))
                for name in iss.QUERY_CLASSES
            }
        )
    draft = sweep_draft(**kwargs)
    draft[iss.ISSUE_SWEEP_ID_FIELD] = iss.compute_issue_sweep_id(draft)
    draft[iss.RECORD_DIGEST_FIELD] = iss.compute_record_digest(draft)
    return draft


def deps(**overrides):
    block = {"candidate": CANDIDATE, "steps": list(STEPS)}
    block.update(overrides)
    return block


def without(query_class):
    """The four class steps and refs that remain when one class is not searched."""
    names = [name for name in iss.QUERY_CLASSES if name != query_class]
    steps = [CLASS_STEPS[name] for name in names]
    return steps, sorted(entry["record_digest"] for entry in steps)


class TestEnvelope:
    def test_a_valid_sweep_validates(self):
        record = sweep()
        assert iss.validate_issue_sweep(record, **deps()) is record

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert iss.ISSUE_SWEEP_FIELDS == (
            "issue_sweep_schema_version",
            "issue_sweep_id",
            "record_digest",
            "supersedes",
            "artifact_identity",
            "runtime_target",
            "platform_class",
            "profile_variant",
            "candidate_decision_id",
            "candidate_decision_ref",
            "runtime_tracker_ref",
            "artifact_tracker_refs",
            "state_scope",
            "searched_fields",
            "query_class_results",
            "harvest_step_refs",
            "searched_at",
            "verdict",
            "terminal_blocker",
        )

    def test_an_unknown_field_refuses(self):
        with pytest.raises(IssueSweepError, match="unknown field"):
            iss.validate_issue_sweep(dict(SWEEP, notes="x"))

    def test_a_missing_field_refuses(self):
        record = dict(SWEEP)
        record.pop("searched_at")
        with pytest.raises(IssueSweepError, match="missing required field"):
            iss.validate_issue_sweep(record)

    def test_tampering_invalidates_the_digest(self):
        with pytest.raises(IssueSweepError, match="record_digest does not reproduce"):
            iss.validate_issue_sweep(dict(SWEEP, searched_at="2026-07-27T00:00:00Z"))

    def test_identity_is_scope_plus_candidate_business_id(self):
        assert iss.ISSUE_SWEEP_IDENTITY_FIELDS == (
            "artifact_identity",
            "runtime_target",
            "platform_class",
            "profile_variant",
            "candidate_decision_id",
            "issue_sweep_schema_version",
        )
        for content_only in ("candidate_decision_ref", "query_class_results", "harvest_step_refs"):
            assert content_only not in iss.ISSUE_SWEEP_IDENTITY_FIELDS

    def test_a_rerun_over_the_same_scope_keeps_the_sweep_id(self):
        later = sweep(searched_at="2026-07-27T09:00:00Z")
        assert later["issue_sweep_id"] == SWEEP["issue_sweep_id"]
        assert later["record_digest"] != SWEEP["record_digest"]

    def test_another_artifact_moves_the_sweep_id(self):
        other = candidate(artifact=NEMOTRON)
        moved = stamped(
            artifact_identity=NEMOTRON,
            runtime_target=runtime_target(artifact=NEMOTRON),
            candidate_decision_id=other["candidate_decision_id"],
            candidate_decision_ref=other["record_digest"],
        )
        assert moved["issue_sweep_id"] != SWEEP["issue_sweep_id"]


class TestDependencyClasses:
    def test_the_two_dependency_classes_are_declared(self):
        assert iss.SWEEP_DEPENDENCY_KINDS == ("candidate", "steps")

    @pytest.mark.parametrize("missing", iss.SWEEP_DEPENDENCY_KINDS)
    def test_complete_without_a_dependency_class_refuses(self, missing):
        with pytest.raises(IssueSweepError, match=rf"dependency class\(es\): {missing}"):
            iss.validate_issue_sweep(SWEEP, **deps(**{missing: None}))

    def test_complete_cannot_be_certified_bare(self):
        with pytest.raises(IssueSweepError, match="cannot be certified without"):
            iss.validate_issue_sweep(SWEEP)

    def test_the_sealer_also_demands_the_dependency_set(self):
        with pytest.raises(IssueSweepError, match="cannot be certified without"):
            iss.seal_issue_sweep(sweep_draft())

    def test_a_blocked_sweep_validates_on_what_is_supplied(self):
        record = sweep(verdict=iss.SWEEP_BLOCKED, terminal_blocker="BLOCKED_ENVIRONMENT")
        assert iss.validate_issue_sweep(record, steps=list(STEPS)) is record

    def test_a_blocked_sweep_with_named_steps_still_needs_them(self):
        record = sweep(verdict=iss.SWEEP_BLOCKED, terminal_blocker="BLOCKED_ENVIRONMENT")
        with pytest.raises(IssueSweepError, match="no steps were supplied"):
            iss.validate_issue_sweep(record)


class TestTrackers:
    def test_the_canonical_runtime_trackers_are_the_three_stated_ones(self):
        assert dict(iss.RUNTIME_TRACKERS) == {
            "vllm": "github:vllm-project/vllm",
            "trtllm": "github:NVIDIA/TensorRT-LLM",
            "sglang": "github:sgl-project/sglang",
        }

    @pytest.mark.parametrize("family,tracker", sorted(iss.RUNTIME_TRACKERS.items()))
    def test_each_family_resolves_to_its_canonical_tracker(self, family, tracker):
        assert iss.canonical_runtime_tracker(family) == tracker

    def test_an_unknown_family_has_no_tracker(self):
        with pytest.raises(IssueSweepError, match="no canonical issue tracker"):
            iss.canonical_runtime_tracker("ollama")

    def test_another_projects_tracker_refuses(self):
        with pytest.raises(IssueSweepError, match="must be the canonical tracker"):
            sweep(runtime_tracker_ref="github:sgl-project/sglang")

    def test_a_malformed_tracker_reference_refuses(self):
        with pytest.raises(IssueSweepError, match="github:<owner>/<repo>"):
            sweep(runtime_tracker_ref="vllm-project/vllm")

    def test_artifact_trackers_are_optional_sorted_and_unique(self):
        record = sweep(artifact_tracker_refs=["github:huggingface/transformers"])
        assert record["artifact_tracker_refs"] == ["github:huggingface/transformers"]
        with pytest.raises(IssueSweepError, match="must be sorted"):
            sweep(artifact_tracker_refs=["github:z/z", "github:a/a"])

    def test_a_malformed_artifact_tracker_refuses(self):
        with pytest.raises(IssueSweepError, match="artifact_tracker_refs"):
            sweep(artifact_tracker_refs=["gitlab:a/a"])


class TestScopeAndFields:
    def test_the_state_scope_is_open_and_closed(self):
        assert SWEEP["state_scope"] == "OPEN_AND_CLOSED"

    def test_a_narrower_state_scope_refuses(self):
        with pytest.raises(IssueSweepError, match="state_scope must be OPEN_AND_CLOSED"):
            sweep(state_scope="OPEN")

    def test_the_searched_fields_are_body_and_title(self):
        assert SWEEP["searched_fields"] == ["body", "title"]

    @pytest.mark.parametrize("fields", [["title"], ["body"], ["title", "body"], []])
    def test_any_other_searched_field_set_refuses(self, fields):
        with pytest.raises(IssueSweepError, match="searched_fields must be"):
            sweep(searched_fields=fields)

    def test_a_non_utc_searched_at_refuses(self):
        with pytest.raises(IssueSweepError, match="searched_at"):
            sweep(searched_at="2026-07-26T11:05:00+02:00")

    def test_searched_at_may_not_precede_a_backing_step(self):
        with pytest.raises(IssueSweepError, match="searched_at .* precedes"):
            sweep(searched_at="2026-07-26T10:00:00Z")

    def test_searched_at_equal_to_the_last_step_is_accepted(self):
        record = sweep(searched_at="2026-07-26T11:05:00Z")
        assert iss.validate_issue_sweep(record, **deps()) is record


class TestQueryClasses:
    def test_the_five_query_classes_are_closed(self):
        assert iss.QUERY_CLASSES == (
            "EXACT_ARTIFACT",
            "MODEL_FAMILY_ARCHITECTURE",
            "QUANTIZATION_BUILD",
            "PLATFORM_SILICON",
            "RUNTIME_VERSION_IMAGE",
        )

    def test_a_missing_query_class_refuses(self):
        results = query_class_results()
        results.pop("PLATFORM_SILICON")
        with pytest.raises(IssueSweepError, match="missing required field"):
            sweep(results=results)

    def test_a_sixth_query_class_refuses(self):
        results = dict(query_class_results(), LICENSE=query_class_result(name="EXACT_ARTIFACT"))
        with pytest.raises(IssueSweepError, match="unknown field"):
            sweep(results=results)

    @pytest.mark.parametrize("query_class", iss.MANDATORY_QUERY_CLASSES)
    def test_the_first_four_classes_must_be_searched(self, query_class):
        steps, refs = without(query_class)
        results = query_class_results(
            **{
                query_class: query_class_result(
                    iss.STATUS_NOT_SEARCHABLE,
                    name=query_class,
                    step_refs=[],
                    reason="the tracker rejects it",
                )
            }
        )
        for name in iss.QUERY_CLASSES:
            if name != query_class:
                results[name] = query_class_result(name=name, step_refs=refs)
        with pytest.raises(IssueSweepError, match="must be SEARCHED"):
            sweep(results=results, step_refs=refs, steps=steps)

    def test_the_runtime_image_class_may_be_not_searchable(self):
        steps, refs = without("RUNTIME_VERSION_IMAGE")
        results = query_class_results(
            RUNTIME_VERSION_IMAGE=query_class_result(
                iss.STATUS_NOT_SEARCHABLE,
                name="RUNTIME_VERSION_IMAGE",
                step_refs=[],
                reason="the tracker cannot be queried by image tag",
            )
        )
        record = sweep(results=results, step_refs=refs, steps=steps)
        assert record["query_class_results"]["RUNTIME_VERSION_IMAGE"]["status"] == "NOT_SEARCHABLE"

    def test_searched_requires_step_refs(self):
        results = query_class_results(
            EXACT_ARTIFACT=query_class_result(name="EXACT_ARTIFACT", step_refs=[])
        )
        with pytest.raises(IssueSweepError, match="requires step_refs"):
            sweep(results=results)

    def test_searched_forbids_a_reason(self):
        results = query_class_results(
            EXACT_ARTIFACT=query_class_result(name="EXACT_ARTIFACT", reason="because")
        )
        with pytest.raises(IssueSweepError, match="forbids a reason"):
            sweep(results=results)

    def test_not_searchable_forbids_step_refs(self):
        results = query_class_results(
            RUNTIME_VERSION_IMAGE=query_class_result(
                iss.STATUS_NOT_SEARCHABLE, name="RUNTIME_VERSION_IMAGE", reason="unqueryable"
            )
        )
        with pytest.raises(IssueSweepError, match="forbids step_refs"):
            sweep(results=results)

    def test_not_searchable_requires_a_reason(self):
        results = query_class_results(
            RUNTIME_VERSION_IMAGE=query_class_result(
                iss.STATUS_NOT_SEARCHABLE, name="RUNTIME_VERSION_IMAGE", step_refs=[]
            )
        )
        with pytest.raises(IssueSweepError, match="reason"):
            sweep(results=results)

    def test_terms_must_be_non_empty(self):
        results = query_class_results(
            EXACT_ARTIFACT=query_class_result(name="EXACT_ARTIFACT", terms=[])
        )
        with pytest.raises(IssueSweepError, match="must not be empty"):
            sweep(results=results)

    def test_terms_must_be_sorted_and_unique(self):
        results = query_class_results()
        results["EXACT_ARTIFACT"]["terms"] = ["zeta", "alpha"]
        with pytest.raises(IssueSweepError, match="must be sorted"):
            sweep(results=results)

    def test_harvest_step_refs_must_equal_the_union_of_class_refs(self):
        extra = class_step("EXACT_ARTIFACT", queries_or_argv=["an unused search"], sequence=6)
        with pytest.raises(IssueSweepError, match="must equal the union"):
            sweep(step_refs=sorted(STEP_REFS + [extra["record_digest"]]))

    def test_a_class_ref_missing_from_harvest_step_refs_refuses(self):
        with pytest.raises(IssueSweepError, match="must equal the union"):
            sweep(step_refs=STEP_REFS[:2])


class TestQueryClassProof:
    def test_a_declared_term_no_step_searched_refuses(self):
        results = query_class_results(
            EXACT_ARTIFACT=query_class_result(
                name="EXACT_ARTIFACT", terms=sorted(CLASS_TERMS["EXACT_ARTIFACT"] + ["Gemma-9"])
            )
        )
        with pytest.raises(IssueSweepError, match=r"term\(s\) no backing step searched: Gemma-9"):
            sweep(results=results)

    def test_matching_is_case_sensitive(self):
        results = query_class_results(
            QUANTIZATION_BUILD=query_class_result(name="QUANTIZATION_BUILD", terms=["NvFp4"])
        )
        with pytest.raises(IssueSweepError, match="no backing step searched: NvFp4"):
            sweep(results=results)

    def test_a_term_that_is_a_literal_substring_is_covered(self):
        silicon = SWEEP["query_class_results"]["PLATFORM_SILICON"]["terms"]
        assert "sm_121" in silicon and "sm_121a" in silicon

    def test_several_steps_may_jointly_cover_a_term_set(self):
        first = class_step("QUANTIZATION_BUILD", queries_or_argv=["repo:vllm-project/vllm NVFP4"])
        second = class_step(
            "QUANTIZATION_BUILD", queries_or_argv=["repo:vllm-project/vllm nvfp4"], sequence=6
        )
        refs = sorted([first["record_digest"], second["record_digest"]])
        results = query_class_results(
            **{
                name: query_class_result(name=name, step_refs=refs, terms=["NVFP4", "nvfp4"])
                for name in iss.QUERY_CLASSES
            }
        )
        record = sweep(results=results, step_refs=refs, steps=[first, second])
        assert record["query_class_results"]["QUANTIZATION_BUILD"]["terms"] == ["NVFP4", "nvfp4"]

    def test_one_of_a_jointly_covered_pair_alone_is_not_enough(self):
        only_upper = class_step(
            "QUANTIZATION_BUILD", queries_or_argv=["repo:vllm-project/vllm NVFP4"]
        )
        refs = [only_upper["record_digest"]]
        results = query_class_results(
            **{
                name: query_class_result(name=name, step_refs=refs, terms=["NVFP4", "nvfp4"])
                for name in iss.QUERY_CLASSES
            }
        )
        with pytest.raises(IssueSweepError, match="no backing step searched: nvfp4"):
            sweep(results=results, step_refs=refs, steps=[only_upper])

    def test_a_step_may_back_two_classes_only_when_it_covers_both_term_sets(self):
        both = class_step(
            "EXACT_ARTIFACT",
            queries_or_argv=["repo:vllm-project/vllm nvidia/Gemma-4-31B-IT-NVFP4 NVFP4 nvfp4"],
        )
        refs = [both["record_digest"]]
        results = query_class_results(
            **{
                name: query_class_result(name=name, step_refs=refs, terms=["NVFP4"])
                for name in iss.QUERY_CLASSES
            }
        )
        results["EXACT_ARTIFACT"] = query_class_result(
            name="EXACT_ARTIFACT", step_refs=refs, terms=CLASS_TERMS["EXACT_ARTIFACT"]
        )
        record = sweep(results=results, step_refs=refs, steps=[both])
        assert record["harvest_step_refs"] == refs

    def test_a_step_that_covers_only_one_class_cannot_back_the_other(self):
        artifact_only = class_step("EXACT_ARTIFACT")
        refs = [artifact_only["record_digest"]]
        results = query_class_results(
            **{
                name: query_class_result(
                    name=name, step_refs=refs, terms=CLASS_TERMS["EXACT_ARTIFACT"]
                )
                for name in iss.QUERY_CLASSES
            }
        )
        results["PLATFORM_SILICON"] = query_class_result(
            name="PLATFORM_SILICON", step_refs=refs, terms=CLASS_TERMS["PLATFORM_SILICON"]
        )
        with pytest.raises(IssueSweepError, match="PLATFORM_SILICON declares term"):
            sweep(results=results, step_refs=refs, steps=[artifact_only])

    def test_a_not_searchable_class_needs_no_proof(self):
        steps, refs = without("RUNTIME_VERSION_IMAGE")
        results = query_class_results(
            RUNTIME_VERSION_IMAGE=query_class_result(
                iss.STATUS_NOT_SEARCHABLE,
                name="RUNTIME_VERSION_IMAGE",
                terms=["a term nobody searched"],
                step_refs=[],
                reason="the tracker cannot be queried by image tag",
            )
        )
        record = sweep(results=results, step_refs=refs, steps=steps)
        assert iss.validate_issue_sweep(record, candidate=CANDIDATE, steps=steps) is record


class TestBackingSteps:
    def test_the_backing_step_shape_is_declared(self):
        assert iss.REQUIRED_STEP_SEARCH_STAGE == 2
        assert iss.REQUIRED_STEP_SURFACE == "OFFICIAL_ISSUE_OR_PR"
        assert iss.REQUIRED_STEP_SOURCE_CLASS == "known_issues"

    def test_an_unsupplied_step_reading_refuses(self):
        record = stamped(backed_by=["a" * 64])
        with pytest.raises(IssueSweepError, match="were not supplied"):
            iss.validate_issue_sweep(record, **deps())

    def test_a_step_business_id_cannot_substitute_for_its_digest(self):
        record = stamped(backed_by=[ARTIFACT_STEP["harvest_step_id"]])
        with pytest.raises(IssueSweepError, match="were not supplied"):
            iss.validate_issue_sweep(record, **deps())

    def test_steps_are_validated_through_the_step_contract(self):
        broken = dict(ARTIFACT_STEP, completed_at="2026-07-26T20:00:00Z")
        record = stamped(backed_by=[ARTIFACT_STEP["record_digest"]])
        with pytest.raises(IssueSweepError, match="harvest steps are invalid"):
            iss.validate_issue_sweep(record, candidate=CANDIDATE, steps=[broken])

    def test_a_stage_1_step_cannot_back_a_sweep(self):
        card = class_step("EXACT_ARTIFACT", acquisition_surface="OFFICIAL_ARTIFACT_CARD")
        record = stamped(backed_by=[card["record_digest"]])
        with pytest.raises(IssueSweepError, match="a sweep is backed only by stage-2 steps"):
            iss.validate_issue_sweep(record, candidate=CANDIDATE, steps=[card])

    def test_a_step_of_another_source_class_cannot_back_a_sweep(self):
        docs = class_step("EXACT_ARTIFACT", source_class="container_docs")
        record = stamped(backed_by=[docs["record_digest"]])
        with pytest.raises(IssueSweepError, match="carries source_class"):
            iss.validate_issue_sweep(record, candidate=CANDIDATE, steps=[docs])

    def test_a_step_that_searched_another_subject_refuses(self):
        foreign = class_step(
            "EXACT_ARTIFACT", selector=[{"scope": "EXACT", "artifact_identity": NEMOTRON}]
        )
        record = stamped(backed_by=[foreign["record_digest"]])
        with pytest.raises(IssueSweepError, match="searched a subject this sweep is not bound to"):
            iss.validate_issue_sweep(record, candidate=CANDIDATE, steps=[foreign])

    def test_a_family_selector_step_backs_a_family_member(self):
        family = class_step(
            "EXACT_ARTIFACT", selector=[{"scope": "FAMILY", "model_family": "Gemma-4"}]
        )
        record = stamped(backed_by=[family["record_digest"]])
        assert iss.validate_issue_sweep(record, candidate=CANDIDATE, steps=[family]) is record


class TestCandidateBinding:
    def test_both_the_id_and_the_reading_ref_must_match(self):
        record = stamped(candidate_decision_ref="a" * 64)
        with pytest.raises(IssueSweepError, match="candidate_decision_ref .* does not match"):
            iss.validate_issue_sweep(record, **deps())

    def test_a_mismatched_candidate_id_refuses(self):
        other = candidate(artifact=NEMOTRON)
        with pytest.raises(IssueSweepError, match="candidate_decision_id .* does not match"):
            iss.validate_issue_sweep(SWEEP, **deps(candidate=other))

    def test_a_mismatched_axis_refuses(self):
        other = candidate(profile_variant="default")
        record = stamped(
            candidate_decision_id=other["candidate_decision_id"],
            candidate_decision_ref=other["record_digest"],
        )
        with pytest.raises(IssueSweepError, match="profile_variant does not match"):
            iss.validate_issue_sweep(record, **deps(candidate=other))

    def test_the_runtime_target_subject_must_match_the_artifact(self):
        with pytest.raises(IssueSweepError, match="does not match artifact_identity"):
            sweep(runtime_target=runtime_target(artifact=NEMOTRON))

    def test_the_runtime_target_variant_must_match_the_profile_variant(self):
        with pytest.raises(IssueSweepError, match="does not match profile_variant"):
            sweep(runtime_target=runtime_target(variant="default"))


class TestVerdict:
    def test_complete_forbids_a_terminal_blocker(self):
        with pytest.raises(IssueSweepError, match="forbids a terminal_blocker"):
            sweep(terminal_blocker="BLOCKED_EVIDENCE")

    @pytest.mark.parametrize("blocker", iss.SWEEP_TERMINAL_BLOCKERS)
    def test_blocked_accepts_only_its_two_blockers(self, blocker):
        record = sweep(verdict=iss.SWEEP_BLOCKED, terminal_blocker=blocker)
        assert record["terminal_blocker"] == blocker

    @pytest.mark.parametrize("blocker", ["BLOCKED_PROFILE", "BLOCKED_CATALOG", "BLOCKED_DEVICE"])
    def test_a_cell_blocker_a_sweep_cannot_conclude_refuses(self, blocker):
        with pytest.raises(IssueSweepError, match="terminal_blocker"):
            sweep(verdict=iss.SWEEP_BLOCKED, terminal_blocker=blocker)

    def test_blocked_requires_a_terminal_blocker(self):
        with pytest.raises(IssueSweepError, match="terminal_blocker"):
            sweep(verdict=iss.SWEEP_BLOCKED)


class TestValidatorsDoNotMutate:
    def test_validation_leaves_the_record_and_dependencies_untouched(self):
        record = sweep()
        dependencies = deps()
        before = (copy.deepcopy(record), copy.deepcopy(dependencies))
        iss.validate_issue_sweep(record, **dependencies)
        assert (record, dependencies) == before

    def test_sealing_never_touches_the_draft(self):
        draft = sweep_draft()
        before = copy.deepcopy(draft)
        sealed = iss.seal_issue_sweep(draft, **deps())
        assert draft == before
        assert "issue_sweep_id" not in draft
        assert sealed is not draft

    def test_a_non_mapping_record_refuses(self):
        with pytest.raises(IssueSweepError, match="must be a mapping"):
            iss.validate_issue_sweep(["not", "a", "record"])


class TestSharedRules:
    def test_the_digest_rule_is_shared_across_the_ap4_contracts(self):
        from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep

        assert iss.RECORD_DIGEST_RULE == cprep.RECORD_DIGEST_RULE
        assert iss.compute_record_digest is cprep.compute_record_digest

    def test_the_id_rule_is_named_and_versioned(self):
        assert iss.ISSUE_SWEEP_ID_RULE == "llmac-issue-sweep-id@v1"

    def test_the_business_id_differs_from_the_digest(self):
        assert SWEEP["issue_sweep_id"] != SWEEP["record_digest"]

    def test_referenced_step_digests_gather_every_class(self):
        assert iss.referenced_step_digests(SWEEP) == STEP_REFS
        assert len(STEP_REFS) == 5

    def test_the_required_stage_comes_from_the_step_contract(self):
        assert iss.REQUIRED_STEP_SEARCH_STAGE is hs.STAGE_ISSUE_TRACKER
