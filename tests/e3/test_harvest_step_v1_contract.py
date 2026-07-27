# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Harvest Step v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HarvestStepV1Tests"
# FilePath: "tests/e3/test_harvest_step_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Harvest Step v1: outcome and timestamp closure, the closed surface
#   stage mapping, sequence-free identity, rerun invariants, and referenced-set plan
#   ordering with one linear append-only lineage per business ID.
# Version: "0.1.0"
# DocID: "4085636a2afb29bd53dcf68850150bc8fa114471f36cd951e40b38d739d8d50c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HarvestStepV1", "E3.LlmacContracts.HarvestStepV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import pytest

from Gepetto.E3.llmac.contracts import harvest_step_v1 as hs
from Gepetto.E3.llmac.contracts.harvest_step_v1 import HarvestStepError

from .harvest_step_v1_test_support import lead_step, step, step_draft

RECORD_A = "a" * 64
RECORD_B = "b" * 64

class TestHarvestStep:
    def test_a_valid_step_validates(self):
        record = step()
        assert hs.validate_harvest_step(record) is record

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert hs.HARVEST_STEP_FIELDS == (
            "harvest_step_schema_version",
            "harvest_step_id",
            "record_digest",
            "supersedes",
            "sequence",
            "knowledge_domain",
            "acquisition_surface",
            "search_stage",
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
        assert hs.KNOWLEDGE_DOMAINS == ("MODEL_ARTIFACT", "RUNTIME", "RUNTIME_MODEL_INTERACTION")
        assert hs.STEP_OUTCOMES == ("BLOCKED", "HIT", "MISS", "PARTIAL")
        assert len(hs.ACQUISITION_SURFACES) == 12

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
        with pytest.raises(HarvestStepError, match=field):
            hs.seal_harvest_step(step_draft(**{field: value}))

    @pytest.mark.parametrize("sequence", [0, -1, True, "1"])
    def test_a_non_positive_sequence_refuses(self, sequence):
        with pytest.raises(HarvestStepError, match="sequence"):
            hs.seal_harvest_step(step_draft(sequence=sequence))

    def test_blocked_requires_a_blocker(self):
        with pytest.raises(HarvestStepError, match="blocker"):
            hs.seal_harvest_step(step_draft(outcome="BLOCKED"))

    @pytest.mark.parametrize("outcome", ["HIT", "MISS", "PARTIAL"])
    def test_a_non_blocked_outcome_forbids_a_blocker(self, outcome):
        with pytest.raises(HarvestStepError, match="forbids a blocker"):
            hs.seal_harvest_step(step_draft(outcome=outcome, blocker="tracker rate limit"))

    def test_a_blocked_step_with_a_blocker_validates(self):
        record = hs.seal_harvest_step(
            step_draft(outcome="BLOCKED", blocker="tracker rate limit", resulting_record_ids=())
        )
        assert hs.validate_harvest_step(record) is record

    def test_completed_before_started_refuses(self):
        with pytest.raises(HarvestStepError, match="must not precede started_at"):
            hs.seal_harvest_step(
                step_draft(started_at="2026-07-26T11:05:00Z", completed_at="2026-07-26T11:00:00Z")
            )

    def test_equal_timestamps_are_accepted(self):
        record = step(started_at="2026-07-26T11:00:00Z", completed_at="2026-07-26T11:00:00Z")
        assert hs.validate_harvest_step(record) is record

    def test_a_non_utc_timestamp_refuses(self):
        with pytest.raises(HarvestStepError, match="started_at"):
            hs.seal_harvest_step(step_draft(started_at="2026-07-26T11:00:00+02:00"))

    def test_unsorted_result_ids_refuse(self):
        with pytest.raises(HarvestStepError, match="must be sorted"):
            hs.seal_harvest_step(step_draft(resulting_record_ids=["b" * 64, "a" * 64]))

    def test_an_empty_selector_refuses(self):
        with pytest.raises(HarvestStepError, match="selector is invalid"):
            hs.seal_harvest_step(step_draft(selector=[]))

    def test_the_selector_reuses_subject_selector_validation(self):
        bad = {"scope": "EXACT", "artifact_identity": "HF:nvidia/Gemma@abc"}
        with pytest.raises(HarvestStepError, match="selector is invalid"):
            hs.seal_harvest_step(step_draft(selector=[bad]))

    def test_identity_covers_the_search_and_not_its_result(self):
        assert "sequence" not in hs.HARVEST_STEP_IDENTITY_FIELDS
        assert hs.HARVEST_STEP_IDENTITY_FIELDS == (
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
        with pytest.raises(HarvestStepError, match="record_digest does not reproduce"):
            hs.validate_harvest_step(record)

    def test_a_discovery_lead_is_recognised_by_stage(self):
        assert hs.STAGE_DISCOVERY_LEAD == 4
        assert hs.is_discovery_lead(lead_step())
        assert not hs.is_discovery_lead(step())


class TestSearchStages:
    def test_the_stage_map_covers_exactly_the_surfaces(self):
        assert set(hs.SEARCH_STAGE_BY_SURFACE) == set(hs.ACQUISITION_SURFACES)
        assert hs.SEARCH_STAGES == (0, 1, 2, 3, 4)

    @pytest.mark.parametrize(
        "surface,stage",
        [
            ("IMAGE_EMBEDDED_DOC", 0),
            ("GENERATED_RUNTIME_HELP", 0),
            ("LOCAL_OBSERVATION", 0),
            ("OFFICIAL_SOURCE_REPOSITORY", 1),
            ("OFFICIAL_ARTIFACT_CARD", 1),
            ("OFFICIAL_WEB_DOCUMENTATION", 1),
            ("OFFICIAL_RELEASE_NOTE", 1),
            ("OFFICIAL_ISSUE_OR_PR", 2),
            ("COMMUNITY_ARTIFACT_CARD", 3),
            ("COMMUNITY_ISSUE_OR_REPORT", 3),
            ("INDEPENDENT_EVALUATION", 3),
            ("FORUM_OR_SOCIAL_LEAD", 4),
        ],
    )
    def test_every_surface_maps_to_its_stated_stage(self, surface, stage):
        assert hs.search_stage_for_surface(surface) == stage
        assert step(acquisition_surface=surface, sequence=1)["search_stage"] == stage

    def test_a_declared_stage_that_contradicts_the_surface_refuses(self):
        with pytest.raises(HarvestStepError, match="search_stage must be 2"):
            hs.seal_harvest_step(step_draft(search_stage=0))

    def test_an_unknown_surface_has_no_stage(self):
        with pytest.raises(HarvestStepError, match="no search stage"):
            hs.search_stage_for_surface("BLOG_POST")

    def test_the_stage_is_not_inferred_from_authority_or_tier(self):
        """A community card stays stage 3 however good its content turns out to be."""
        assert hs.search_stage_for_surface("COMMUNITY_ARTIFACT_CARD") == 3
        assert hs.search_stage_for_surface("OFFICIAL_ARTIFACT_CARD") == 1


class TestReferencedStepSet:
    def test_a_valid_referenced_set_resolves(self):
        one = step(sequence=1)
        two = step(acquisition_surface="COMMUNITY_ISSUE_OR_REPORT", sequence=2)
        refs = sorted([one["record_digest"], two["record_digest"]])
        supplied = hs.validate_referenced_steps(refs, [one, two])
        assert sorted(supplied) == refs

    def test_a_repeated_sequence_in_the_referenced_set_refuses(self):
        one = step(sequence=1)
        two = step(acquisition_surface="COMMUNITY_ISSUE_OR_REPORT", sequence=1)
        refs = sorted([one["record_digest"], two["record_digest"]])
        with pytest.raises(HarvestStepError, match="same sequence"):
            hs.validate_referenced_steps(refs, [one, two])

    def test_a_stage_that_falls_back_as_sequence_rises_refuses(self):
        early_lead = step(acquisition_surface="FORUM_OR_SOCIAL_LEAD", sequence=1)
        later_official = step(acquisition_surface="OFFICIAL_ISSUE_OR_PR", sequence=2)
        refs = sorted([early_lead["record_digest"], later_official["record_digest"]])
        with pytest.raises(HarvestStepError, match="nondecreasing by stage"):
            hs.validate_referenced_steps(refs, [early_lead, later_official])

    def test_equal_stages_at_rising_sequences_are_fine(self):
        one = step(sequence=1)
        two = step(sequence=2, queries_or_argv=["a second issue query"])
        refs = sorted([one["record_digest"], two["record_digest"]])
        assert len(hs.validate_referenced_steps(refs, [one, two])) == 2

    def test_an_unsupplied_reference_refuses(self):
        with pytest.raises(HarvestStepError, match="were not supplied"):
            hs.validate_referenced_steps(["a" * 64], [step()])

    def test_a_duplicate_supplied_reading_refuses(self):
        one = step()
        with pytest.raises(HarvestStepError, match="duplicate record_digest"):
            hs.validate_referenced_steps([one["record_digest"]], [one, dict(one)])


class TestStepRerun:
    def _rerun(self, original, **overrides):
        draft = step_draft(
            supersedes=original["record_digest"],
            outcome="HIT",
            completed_at="2026-07-26T12:00:00Z",
            **overrides,
        )
        return hs.seal_harvest_step(draft)

    def test_a_rerun_keeps_id_sequence_and_stage_and_moves_the_reading(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original)
        assert rerun["harvest_step_id"] == original["harvest_step_id"]
        assert rerun["sequence"] == original["sequence"]
        assert rerun["search_stage"] == original["search_stage"]
        assert rerun["supersedes"] == original["record_digest"]
        assert rerun["record_digest"] != original["record_digest"]
        hs.validate_referenced_steps([rerun["record_digest"]], [original, rerun])

    def test_a_rerun_that_moves_the_sequence_refuses(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, sequence=5)
        with pytest.raises(HarvestStepError, match="changes sequence"):
            hs.validate_referenced_steps([rerun["record_digest"]], [original, rerun])

    def test_a_rerun_that_moves_a_search_input_is_a_different_search(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, queries_or_argv=["a different query"])
        with pytest.raises(HarvestStepError, match="which is a different search"):
            hs.validate_referenced_steps([rerun["record_digest"]], [original, rerun])

    def test_a_rerun_that_moves_the_stage_is_a_different_search(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, acquisition_surface="COMMUNITY_ISSUE_OR_REPORT")
        with pytest.raises(HarvestStepError, match="which is a different search"):
            hs.validate_referenced_steps([rerun["record_digest"]], [original, rerun])

    def test_a_rerun_that_completed_before_its_predecessor_refuses(self):
        original = step(outcome="MISS", resulting_record_ids=(), completed_at="2026-07-26T13:00:00Z")
        rerun = self._rerun(original)
        with pytest.raises(HarvestStepError, match="completed earlier"):
            hs.validate_referenced_steps([rerun["record_digest"]], [original, rerun])

    def test_an_unsupplied_predecessor_is_not_checked(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, sequence=5)
        assert hs.validate_referenced_steps([rerun["record_digest"]], [rerun])


class TestLineageIntegrity:
    def _rerun(self, original, *, completed_at="2026-07-26T12:00:00Z", **overrides):
        return hs.seal_harvest_step(
            step_draft(
                supersedes=original["record_digest"],
                outcome="HIT",
                completed_at=completed_at,
                **overrides,
            )
        )

    def test_two_independent_readings_of_one_search_refuse(self):
        one = step(outcome="MISS", resulting_record_ids=())
        two = step(outcome="HIT", resulting_record_ids=[RECORD_A])
        assert one["harvest_step_id"] == two["harvest_step_id"]
        assert two["supersedes"] is None
        with pytest.raises(HarvestStepError, match="independent duplicate readings"):
            hs.validate_referenced_steps([two["record_digest"]], [one, two])

    def test_a_successor_fork_refuses(self):
        original = step(outcome="MISS", resulting_record_ids=())
        first = self._rerun(original, resulting_record_ids=[RECORD_A])
        second = self._rerun(original, resulting_record_ids=[RECORD_B])
        assert first["record_digest"] != second["record_digest"]
        with pytest.raises(HarvestStepError, match="superseded more than once"):
            hs.validate_referenced_steps([first["record_digest"]], [original, first, second])

    def test_a_referenced_superseded_reading_refuses(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, resulting_record_ids=[RECORD_A])
        with pytest.raises(HarvestStepError, match="names superseded reading"):
            hs.validate_referenced_steps([original["record_digest"]], [original, rerun])

    def test_the_terminal_reading_may_be_referenced(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, resulting_record_ids=[RECORD_A])
        supplied = hs.validate_referenced_steps([rerun["record_digest"]], [original, rerun])
        assert sorted(supplied) == sorted([original["record_digest"], rerun["record_digest"]])

    def test_a_three_reading_chain_resolves_to_its_terminal(self):
        first = step(outcome="MISS", resulting_record_ids=())
        second = self._rerun(first, completed_at="2026-07-26T12:00:00Z")
        third = hs.seal_harvest_step(
            step_draft(
                supersedes=second["record_digest"],
                outcome="HIT",
                resulting_record_ids=[RECORD_A],
                completed_at="2026-07-26T13:00:00Z",
            )
        )
        assert hs.validate_referenced_steps([third["record_digest"]], [first, second, third])
        with pytest.raises(HarvestStepError, match="names superseded reading"):
            hs.validate_referenced_steps([second["record_digest"]], [first, second, third])

    def test_a_single_reading_may_supersede_an_unsupplied_predecessor(self):
        original = step(outcome="MISS", resulting_record_ids=())
        rerun = self._rerun(original, resulting_record_ids=[RECORD_A])
        assert hs.validate_referenced_steps([rerun["record_digest"]], [rerun])

    def test_a_cross_identity_supersession_refuses(self):
        original = step(outcome="MISS", resulting_record_ids=())
        foreign = hs.seal_harvest_step(
            step_draft(
                supersedes=original["record_digest"],
                queries_or_argv=["an entirely different search"],
            )
        )
        with pytest.raises(HarvestStepError, match="which is a different search"):
            hs.validate_referenced_steps([foreign["record_digest"]], [original, foreign])
