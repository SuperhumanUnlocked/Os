# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis History v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisHistoryV1Tests"
# FilePath: "tests/e3/test_hypothesis_history_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the derived Attempt history: collection integrity, append-only
#   Hypothesis and Authorization lineages, the reading effective at each run, retry lineage
#   and the two eligibility routes, the derived budget, and next-hypothesis eligibility.
# Version: "0.2.0"
# DocID: "08db3f8cb8b4b89aaefc65c21046d1beef7e72ce96e6e64fe397cde11d41a86e"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HypothesisHistoryV1", "E3.LlmacContracts.HypothesisAttemptV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.HypothesisHistoryV1TestSupport", "E3.LlmacContracts.HypothesisV1TestSupport", "E3.LlmacContracts.CampaignCellV1TestSupport", "E3.LlmacContracts.HarvestPreparationV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_history_v1 as hh
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts.hypothesis_history_v1 import HypothesisHistoryError

from .campaign_cell_v1_test_support import RETRY_GMU
from .harvest_preparation_v1_test_support import EV_CONTAINER_DOCS
from .hypothesis_history_v1_test_support import (
    AUTH_1,
    AUTH_2,
    AUTH_3,
    CHAIN_AUTH,
    CHAIN_CELL,
    CROSS_ORDINAL,
    E1_BLOCKED,
    E1_CAUSAL,
    E2_CAUSAL,
    E3_CAUSAL,
    FULL_HISTORY,
    H1,
    H1_FIRST,
    H1_FORK,
    H1_SECOND,
    H1_UNLINKED,
    H2,
    H3,
    OOM,
    OPENING,
    OTHER_CELL,
    PROFILE_1,
    PROFILE_2,
    PROFILE_3,
    RUN_1,
    RUN_2,
    RUN_5,
    TWO_PATH_PROFILE,
    authorized_retry,
    chain_dependencies,
    chain_event,
    dependencies,
    event,
    register,
    retry,
    retry_event,
)
from .hypothesis_v1_test_support import CELL, authorization, moved_platform, profile_at


def history(events, **overrides):
    return hh.validate_attempt_history(events, **dependencies(events, **overrides))


def eligible(record, granted, ran, events=OPENING, **overrides):
    return hh.validate_next_hypothesis(
        record, granted, ran, attempt_events=events, **dependencies(events, **overrides)
    )


class TestDerivedSummary:
    def test_a_whole_campaign_derives(self):
        assert history(FULL_HISTORY) == {
            "cell_id": CELL["cell_id"],
            "causal_hashes": [
                PROFILE_1["startup_profile_hash"],
                PROFILE_2["startup_profile_hash"],
                PROFILE_3["startup_profile_hash"],
            ],
            "budget_consumed": 3,
            "budget_remaining": 0,
        }

    def test_the_summary_field_set_is_exact(self):
        assert sorted(history(OPENING)) == sorted(hh.SUMMARY_FIELDS)

    def test_an_empty_history_consumes_nothing(self):
        assert history([]) == {
            "cell_id": CELL["cell_id"],
            "causal_hashes": [],
            "budget_consumed": 0,
            "budget_remaining": hh.MAX_CAUSAL_HASHES,
        }

    def test_the_hashes_are_in_first_causal_order(self):
        assert history(FULL_HISTORY)["causal_hashes"] == [
            entry["startup_profile_hash"]
            for entry in FULL_HISTORY
            if entry["disposition"] == ha.CAUSAL_ATTEMPT
        ]

    def test_each_call_derives_a_fresh_summary(self):
        first = history(OPENING)
        first["causal_hashes"].append("mutated")
        assert history(OPENING)["causal_hashes"] != first["causal_hashes"]

    def test_nothing_that_looks_like_a_record_is_emitted(self):
        summary = history(OPENING)
        for stamped in ("record_digest", "attempt_event_id", "history_id", "state", "status"):
            assert stamped not in summary

    def test_the_budget_ceiling_is_three(self):
        assert hh.MAX_CAUSAL_HASHES == 3


class TestEmptyHistoryStillCertifiesTheCell:
    """No event means no owner contract fires by accident, so an empty history is exactly
    where a malformed cell would slip through unnoticed."""

    def test_an_empty_history_is_a_claim_about_a_valid_cell(self):
        assert history([])["budget_consumed"] == 0

    def test_a_malformed_cell_refuses(self):
        broken = dict(CELL, effective_evidence_view_ref="view:other")
        with pytest.raises(HypothesisHistoryError, match="campaign_cell is invalid"):
            history([], cell=broken)

    @pytest.mark.parametrize(
        "dependency",
        ["column", "candidate", "completion", "steps", "issue_sweep", "manifests",
         "evidence_records"],
    )
    def test_a_malformed_cell_dependency_refuses(self, dependency):
        block = dependencies([])
        supplied = block[dependency]
        block[dependency] = [] if isinstance(supplied, list) else dict(supplied, cell_id="0" * 64)
        with pytest.raises(HypothesisHistoryError, match="campaign_cell is invalid"):
            hh.validate_attempt_history([], **block)

    def test_an_empty_history_with_readings_still_certifies_them(self):
        broken = dict(H1, falsifiable_hypothesis="quietly rewritten")
        block = dependencies([], readings=[H1])
        block["hypotheses"] = [broken]
        with pytest.raises(HypothesisHistoryError, match=r"hypotheses\[0\] is invalid"):
            hh.validate_attempt_history([], **block)


class TestCollectionIntegrity:
    def test_the_dependency_classes_are_declared(self):
        assert hh.HISTORY_DEPENDENCY_KINDS == (
            "authorizations",
            "candidate",
            "cell",
            "column",
            "completion",
            "evidence_records",
            "hypotheses",
            "issue_sweep",
            "manifests",
            "profiles",
            "steps",
        )

    @pytest.mark.parametrize("missing", hh.HISTORY_DEPENDENCY_KINDS)
    def test_a_missing_dependency_class_refuses(self, missing):
        with pytest.raises(HypothesisHistoryError, match=f"dependency class\\(es\\): {missing}"):
            history(OPENING, **{missing: None})

    def test_a_duplicate_hypothesis_key_refuses(self):
        block = dependencies(OPENING)
        block["hypotheses"] = block["hypotheses"] + [H1]
        with pytest.raises(HypothesisHistoryError, match="hypotheses supplies record_digest"):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_duplicate_profile_key_refuses(self):
        block = dependencies(OPENING)
        block["profiles"] = block["profiles"] + [dict(PROFILE_1)]
        with pytest.raises(HypothesisHistoryError, match="profiles supplies profile_record_id"):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_profile_no_reading_names_refuses(self):
        block = dependencies(OPENING)
        block["profiles"] = block["profiles"] + [PROFILE_2]
        with pytest.raises(
            HypothesisHistoryError,
            match=r"profiles supplies record\(s\) no supplied hypothesis names",
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_an_authorization_of_no_supplied_reading_refuses(self):
        block = dependencies(OPENING)
        block["authorizations"] = block["authorizations"] + [AUTH_2]
        with pytest.raises(
            HypothesisHistoryError, match="names hypothesis_ref .* which was not supplied"
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_reading_no_authorization_grants_refuses(self):
        block = dependencies(OPENING)
        block["authorizations"] = []
        with pytest.raises(
            HypothesisHistoryError,
            match=r"hypotheses supplies reading\(s\) no supplied authorization grants",
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_reading_whose_profile_is_absent_refuses(self):
        block = dependencies(OPENING)
        block["profiles"] = []
        with pytest.raises(
            HypothesisHistoryError,
            match="names startup_profile_hash .* for which no Profile Record was supplied",
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_an_event_naming_an_unsupplied_reading_refuses(self):
        block = dependencies(OPENING, readings=[H2])
        block["hypotheses"] = [record for record in block["hypotheses"] if record is not H1]
        block["authorizations"] = [AUTH_2]
        block["profiles"] = [PROFILE_2]
        with pytest.raises(
            HypothesisHistoryError, match="names hypothesis_ref .* which was not supplied"
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_two_profiles_for_one_startup_hash_refuse(self):
        block = dependencies(OPENING)
        block["profiles"] = block["profiles"] + [moved_platform(PROFILE_1)]
        with pytest.raises(
            HypothesisHistoryError, match="supplies two records for startup_profile_hash"
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_second_root_grant_refuses(self):
        block = dependencies(OPENING)
        block["authorizations"] = block["authorizations"] + [
            authorization(record=H1, authorized_at="2026-07-27T09:05:00Z")
        ]
        with pytest.raises(
            HypothesisHistoryError,
            match=r"authorization lineage .* carries 2 reading\(s\) that supersede nothing",
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_corrected_grant_is_a_successor_not_an_ambiguity(self):
        """AP-4 gives Authorization a supersedes, so a corrected grant is a later reading of
        the same lineage — two readings are only ambiguous when neither declares the other."""
        corrected = authorization(
            record=H1,
            authorized_at="2026-07-27T10:30:00Z",
            supersedes=AUTH_1[hy.RECORD_DIGEST_FIELD],
        )
        block = dependencies(OPENING)
        block["authorizations"] = block["authorizations"] + [corrected]
        assert (
            corrected[hy.AUTHORIZATION_ID_FIELD] == AUTH_1[hy.AUTHORIZATION_ID_FIELD]
        )
        assert hh.validate_attempt_history(OPENING, **block)["budget_consumed"] == 1

    def test_a_grant_lineage_fork_refuses(self):
        block = dependencies(OPENING)
        block["authorizations"] = block["authorizations"] + [
            authorization(
                record=H1,
                authorized_at="2026-07-27T09:05:00Z",
                supersedes=AUTH_1[hy.RECORD_DIGEST_FIELD],
            ),
            authorization(
                record=H1,
                authorized_at="2026-07-27T09:06:00Z",
                supersedes=AUTH_1[hy.RECORD_DIGEST_FIELD],
            ),
        ]
        with pytest.raises(HypothesisHistoryError, match="authorization lineage .* forks"):
            hh.validate_attempt_history(OPENING, **block)

    def test_a_grant_whose_predecessor_is_absent_refuses(self):
        block = dependencies(OPENING)
        block["authorizations"] = [
            authorization(
                record=H1,
                authorized_at="2026-07-27T09:05:00Z",
                supersedes="e" * 64,
            )
        ]
        with pytest.raises(
            HypothesisHistoryError,
            match="not a supplied reading of the same lineage",
        ):
            hh.validate_attempt_history(OPENING, **block)

    def test_every_event_is_recertified_through_its_own_contract(self):
        broken = dict(E1_CAUSAL, occurred_at="2026-07-27T23:59:59Z")
        with pytest.raises(
            HypothesisHistoryError, match=r"attempt_events\[1\] is invalid: record_digest"
        ):
            hh.validate_attempt_history([E1_BLOCKED, broken], **dependencies(OPENING))

    def test_a_cell_the_records_do_not_belong_to_refuses(self):
        with pytest.raises(HypothesisHistoryError, match="campaign_cell is invalid"):
            history(OPENING, cell=OTHER_CELL)

    def test_a_non_list_event_sequence_refuses(self):
        with pytest.raises(HypothesisHistoryError, match="attempt_events must be a list"):
            hh.validate_attempt_history(E1_CAUSAL, **dependencies(OPENING))

    @pytest.mark.parametrize("entry", ["not a record", None, 42, ["nested"]])
    def test_a_non_mapping_event_entry_refuses(self, entry):
        """Ordering reads occurred_at and run_event_id, so a non-mapping must be refused
        before that read, not leak a TypeError from the sort key."""
        with pytest.raises(HypothesisHistoryError, match=r"attempt_events\[1\] must be a mapping"):
            hh.validate_attempt_history([E1_BLOCKED, entry], **dependencies(OPENING))

    def test_an_event_missing_its_order_fields_refuses(self):
        stripped = {name: value for name, value in E1_CAUSAL.items() if name != "occurred_at"}
        with pytest.raises(
            HypothesisHistoryError,
            match=r"attempt_events\[1\] is invalid: .*missing required field\(s\): occurred_at",
        ):
            hh.validate_attempt_history([E1_BLOCKED, stripped], **dependencies(OPENING))

    def test_a_malformed_collection_entry_refuses(self):
        block = dependencies(OPENING)
        block["profiles"] = [dict(PROFILE_1)]
        block["profiles"][0].pop("profile_record_id")
        with pytest.raises(
            HypothesisHistoryError, match=r"profiles\[0\] is invalid: .*profile_record_id"
        ):
            hh.validate_attempt_history(OPENING, **block)


class TestCanonicalOrder:
    def test_the_supplied_sequence_must_already_be_canonical(self):
        with pytest.raises(
            HypothesisHistoryError, match=r"canonical \('occurred_at', 'run_event_id'\) order"
        ):
            hh.validate_attempt_history([E1_CAUSAL, E1_BLOCKED], **dependencies(OPENING))

    def test_two_events_in_the_same_second_order_by_run_id(self):
        first = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:30:00Z",
            disposition=ha.BLOCKED_INFRASTRUCTURE,
        )
        second = chain_event(
            H1_FIRST,
            run_event_id=RUN_2,
            occurred_at="2026-07-27T09:30:00Z",
            disposition=ha.BLOCKED_ENVIRONMENT,
        )
        pair = [first, second]
        assert (
            hh.validate_attempt_history(pair, **chain_dependencies(pair))["budget_consumed"] == 0
        )
        with pytest.raises(HypothesisHistoryError, match="canonical"):
            hh.validate_attempt_history([second, first], **chain_dependencies(pair))

    def test_a_duplicate_run_id_refuses(self):
        twin = event(
            record=H1,
            ran=PROFILE_1,
            granted=AUTH_1,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:45:00Z",
            disposition=ha.BLOCKED_INFRASTRUCTURE,
        )
        pair = [E1_BLOCKED, twin]
        with pytest.raises(HypothesisHistoryError, match="repeats run_event_id"):
            hh.validate_attempt_history(pair, **dependencies(pair))

    def test_an_identical_repetition_refuses(self):
        with pytest.raises(HypothesisHistoryError, match="repeats run_event_id"):
            hh.validate_attempt_history(
                [E1_BLOCKED, E1_BLOCKED], **dependencies([E1_BLOCKED])
            )

    def test_one_run_yields_one_attempt_identity(self):
        """Same cell and run id, different content: the identity collides by construction."""
        twin = event(
            record=H1,
            ran=PROFILE_1,
            granted=AUTH_1,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:30:00Z",
            disposition=ha.BLOCKED_INFRASTRUCTURE,
        )
        assert twin[ha.ATTEMPT_EVENT_ID_FIELD] == E1_BLOCKED[ha.ATTEMPT_EVENT_ID_FIELD]
        assert twin[ha.RECORD_DIGEST_FIELD] != E1_BLOCKED[ha.RECORD_DIGEST_FIELD]


class TestOrdinalHistory:
    def test_a_block_on_h1_leaves_the_whole_budget(self):
        assert history([E1_BLOCKED])["budget_remaining"] == 3

    def test_a_causal_h1_leaves_two(self):
        assert history(OPENING)["budget_remaining"] == 2

    def test_blocks_may_repeat_against_the_same_authorized_reading(self):
        again = event(
            record=H1,
            ran=PROFILE_1,
            granted=AUTH_1,
            run_event_id=RUN_5,
            occurred_at="2026-07-27T09:45:00Z",
            disposition=ha.BLOCKED_INFRASTRUCTURE,
        )
        events = [E1_BLOCKED, again, E1_CAUSAL]
        assert history(events)["budget_consumed"] == 1

    def test_a_repeated_causal_on_the_same_reading_stays_one_unit(self):
        again = event(
            record=H1,
            ran=PROFILE_1,
            granted=AUTH_1,
            run_event_id=RUN_5,
            occurred_at="2026-07-27T10:05:00Z",
            failure_class=OOM,
        )
        events = [E1_CAUSAL, again]
        assert history(events)["budget_consumed"] == 1

    def test_h2_requires_exactly_one_prior_causal_hash(self):
        events = [E1_BLOCKED, E2_CAUSAL]
        with pytest.raises(
            HypothesisHistoryError, match="ordinal 2 requires exactly 1 prior distinct causal"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_h3_requires_exactly_two(self):
        events = [E1_BLOCKED, E1_CAUSAL, E3_CAUSAL]
        with pytest.raises(
            HypothesisHistoryError, match="ordinal 3 requires exactly 2 prior distinct causal"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_history_never_returns_to_a_lower_ordinal(self):
        late = event(
            record=H1,
            ran=PROFILE_1,
            granted=AUTH_1,
            run_event_id=RUN_5,
            occurred_at="2026-07-27T11:30:00Z",
            disposition=ha.BLOCKED_ENVIRONMENT,
        )
        events = [E1_BLOCKED, E1_CAUSAL, E2_CAUSAL, late]
        with pytest.raises(
            HypothesisHistoryError, match="ordinal 1 follows ordinal 2; history never returns"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_a_changed_reading_after_a_causal_attempt_refuses(self):
        opening = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:00:00Z",
            failure_class=OOM,
        )
        later = chain_event(
            H1_SECOND,
            run_event_id=RUN_2,
            occurred_at="2026-07-27T09:30:00Z",
            disposition=ha.BLOCKED_ENVIRONMENT,
        )
        events = [opening, later]
        with pytest.raises(
            HypothesisHistoryError, match="a reading that ran is never replaced"
        ):
            hh.validate_attempt_history(events, **chain_dependencies(events))

    def test_later_events_may_name_the_exact_causal_reading(self):
        opening = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:00:00Z",
            failure_class=OOM,
        )
        again = chain_event(
            H1_FIRST,
            run_event_id=RUN_2,
            occurred_at="2026-07-27T09:30:00Z",
            disposition=ha.BLOCKED_ENVIRONMENT,
        )
        events = [opening, again]
        assert (
            hh.validate_attempt_history(events, **chain_dependencies(events))["budget_consumed"]
            == 1
        )


class TestUnusedOrdinalSuccessorChain:
    def test_the_chain_readings_share_an_identity(self):
        assert H1_FIRST["hypothesis_id"] == H1_SECOND["hypothesis_id"] == H1_UNLINKED["hypothesis_id"]
        assert len({record["record_digest"] for record in (H1_FIRST, H1_SECOND, H1_UNLINKED)}) == 3

    def test_a_declared_successor_replaces_an_unattempted_ordinal(self):
        events = self._pair(H1_FIRST, H1_SECOND)
        assert (
            hh.validate_attempt_history(events, **chain_dependencies(events))["budget_consumed"]
            == 0
        )

    def test_a_replacement_that_names_no_predecessor_refuses(self):
        events = self._pair(H1_FIRST, H1_UNLINKED)
        with pytest.raises(
            HypothesisHistoryError, match=r"ordinal 1 carries 2 reading\(s\) that supersede nothing"
        ):
            hh.validate_attempt_history(events, **chain_dependencies(events))

    def test_a_replacement_that_names_the_wrong_predecessor_refuses(self):
        events = self._pair(H1_UNLINKED, H1_SECOND)
        with pytest.raises(
            HypothesisHistoryError, match="not a supplied reading of the same lineage"
        ):
            hh.validate_attempt_history(events, **chain_dependencies(events))

    def _pair(self, first, second):
        return [
            chain_event(
                first,
                run_event_id=RUN_1,
                occurred_at="2026-07-27T08:10:00Z",
                disposition=ha.BLOCKED_ENVIRONMENT,
            ),
            chain_event(
                second,
                run_event_id=RUN_2,
                occurred_at="2026-07-27T08:20:00Z",
                disposition=ha.BLOCKED_ENVIRONMENT,
            ),
        ]


class TestAuthorizedButUnattemptedReadings:
    """A hypothesis may be drafted and operator-authorized and then replaced before anything
    ran. Only the reading set can show that, so history must accept a reading with no event."""

    def test_a_reading_with_no_event_is_admitted_and_consumes_nothing(self):
        summary = hh.validate_attempt_history(
            [], **dependencies([], readings=[H1_FIRST], cell=CHAIN_CELL)
        )
        assert summary["budget_consumed"] == 0
        assert summary["budget_remaining"] == 3

    def test_an_unattempted_chain_is_admitted(self):
        block = dependencies([], readings=[H1_FIRST, H1_SECOND], cell=CHAIN_CELL)
        assert hh.validate_attempt_history([], **block)["budget_consumed"] == 0

    def test_an_unattempted_chain_must_be_linear(self):
        block = dependencies([], readings=[H1_FIRST, H1_UNLINKED], cell=CHAIN_CELL)
        with pytest.raises(
            HypothesisHistoryError, match=r"ordinal 1 carries 2 reading\(s\) that supersede nothing"
        ):
            hh.validate_attempt_history([], **block)

    def test_a_lone_successor_whose_predecessor_is_omitted_refuses(self):
        block = dependencies([], readings=[H1_SECOND], cell=CHAIN_CELL)
        with pytest.raises(
            HypothesisHistoryError,
            match="ordinal 1 reading .* supersedes .* not a supplied reading of the same lineage",
        ):
            hh.validate_attempt_history([], **block)

    def test_a_cross_ordinal_predecessor_refuses(self):
        block = dependencies([], readings=[H1_FIRST, CROSS_ORDINAL], cell=CHAIN_CELL)
        with pytest.raises(
            HypothesisHistoryError,
            match="ordinal 2 reading .* supersedes .* not a supplied reading of the same lineage",
        ):
            hh.validate_attempt_history([], **block)

    def test_a_reading_that_ran_is_never_replaced(self):
        opening = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:00:00Z",
            failure_class=OOM,
        )
        block = chain_dependencies([opening], readings=[H1_SECOND])
        with pytest.raises(
            HypothesisHistoryError, match="a reading that ran is never replaced"
        ):
            hh.validate_attempt_history([opening], **block)

    def test_a_pending_reading_replaces_the_terminal_unused_one(self):
        block = dependencies([], readings=[H1_FIRST], cell=CHAIN_CELL)
        summary = hh.validate_next_hypothesis(
            H1_SECOND, CHAIN_AUTH[H1_SECOND[hy.RECORD_DIGEST_FIELD]], PROFILE_1,
            attempt_events=[], **block,
        )
        assert summary["eligible_hypothesis_ref"] == H1_SECOND[hy.RECORD_DIGEST_FIELD]
        assert summary["budget_consumed"] == 0

    def test_a_pending_reading_that_names_no_predecessor_refuses(self):
        block = dependencies([], readings=[H1_FIRST], cell=CHAIN_CELL)
        with pytest.raises(HypothesisHistoryError, match="requires supersedes to name it"):
            hh.validate_next_hypothesis(
                H1_UNLINKED, CHAIN_AUTH[H1_UNLINKED[hy.RECORD_DIGEST_FIELD]], PROFILE_1,
                attempt_events=[], **block,
            )

    def test_a_pending_reading_that_names_a_superseded_predecessor_refuses(self):
        block = dependencies([], readings=[H1_FIRST, H1_SECOND], cell=CHAIN_CELL)
        with pytest.raises(HypothesisHistoryError, match="requires supersedes to name it"):
            hh.validate_next_hypothesis(
                H1_FORK, CHAIN_AUTH[H1_FORK[hy.RECORD_DIGEST_FIELD]], PROFILE_1,
                attempt_events=[], **block,
            )

    def test_a_forked_ordinal_refuses(self):
        block = dependencies([], readings=[H1_FIRST, H1_SECOND, H1_FORK], cell=CHAIN_CELL)
        with pytest.raises(HypothesisHistoryError, match="ordinal 1 forks: readings"):
            hh.validate_attempt_history([], **block)

    def test_the_terminal_reading_may_be_re_presented(self):
        block = dependencies([], readings=[H1_FIRST, H1_SECOND], cell=CHAIN_CELL)
        summary = hh.validate_next_hypothesis(
            H1_SECOND, CHAIN_AUTH[H1_SECOND[hy.RECORD_DIGEST_FIELD]], PROFILE_1,
            attempt_events=[], **block,
        )
        assert summary["eligible_hypothesis_ref"] == H1_SECOND[hy.RECORD_DIGEST_FIELD]

    def test_a_pending_grant_that_starts_a_second_root_refuses(self):
        block = dependencies([], readings=[H1_FIRST], cell=CHAIN_CELL)
        other = authorization(
            record=H1_FIRST, cell=CHAIN_CELL, authorized_at="2026-07-27T08:05:00Z"
        )
        with pytest.raises(
            HypothesisHistoryError, match="a replacement grant must supersede it"
        ):
            hh.validate_next_hypothesis(
                H1_FIRST, other, PROFILE_1, attempt_events=[], **block
            )

    def test_a_pending_grant_that_supersedes_the_terminal_one_is_admitted(self):
        block = dependencies([], readings=[H1_FIRST], cell=CHAIN_CELL)
        corrected = authorization(
            record=H1_FIRST,
            cell=CHAIN_CELL,
            authorized_at="2026-07-27T08:05:00Z",
            supersedes=CHAIN_AUTH[H1_FIRST[hy.RECORD_DIGEST_FIELD]][hy.RECORD_DIGEST_FIELD],
        )
        summary = hh.validate_next_hypothesis(
            H1_FIRST, corrected, PROFILE_1, attempt_events=[], **block
        )
        assert summary["eligible_hypothesis_ref"] == H1_FIRST[hy.RECORD_DIGEST_FIELD]

    def test_a_pending_grant_issued_before_the_one_it_supersedes_refuses(self):
        block = dependencies([], readings=[H1_FIRST], cell=CHAIN_CELL)
        backdated = authorization(
            record=H1_FIRST,
            cell=CHAIN_CELL,
            authorized_at="2026-07-27T07:30:00Z",
            supersedes=CHAIN_AUTH[H1_FIRST[hy.RECORD_DIGEST_FIELD]][hy.RECORD_DIGEST_FIELD],
        )
        with pytest.raises(
            HypothesisHistoryError, match="before the reading it supersedes at"
        ):
            hh.validate_next_hypothesis(
                H1_FIRST, backdated, PROFILE_1, attempt_events=[], **block
            )


class TestEffectiveReadingAtEventTime:
    """A run answers to whatever was effective when it happened, not to whatever is newest."""

    def test_an_event_before_a_successor_was_granted_stays_valid(self):
        events = [
            chain_event(
                H1_FIRST,
                run_event_id=RUN_1,
                occurred_at="2026-07-27T08:10:00Z",
                disposition=ha.BLOCKED_ENVIRONMENT,
            ),
            chain_event(
                H1_SECOND,
                run_event_id=RUN_2,
                occurred_at="2026-07-27T08:30:00Z",
                disposition=ha.BLOCKED_ENVIRONMENT,
            ),
        ]
        assert (
            hh.validate_attempt_history(events, **chain_dependencies(events))["budget_consumed"]
            == 0
        )

    def test_a_run_on_a_reading_already_replaced_refuses(self):
        stale = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T08:30:00Z",
            disposition=ha.BLOCKED_ENVIRONMENT,
        )
        block = chain_dependencies([stale], readings=[H1_SECOND])
        with pytest.raises(
            HypothesisHistoryError, match="was the effective reading of ordinal 1 then"
        ):
            hh.validate_attempt_history([stale], **block)

    def test_an_equal_second_replacement_resolves_to_the_successor(self):
        """H1_FORK is granted in the same second as the root it replaces, so at that second the
        lineage still selects exactly one reading — the successor."""
        at_the_second = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T08:00:00Z",
            disposition=ha.BLOCKED_ENVIRONMENT,
        )
        block = chain_dependencies([at_the_second], readings=[H1_FORK])
        with pytest.raises(
            HypothesisHistoryError, match="was the effective reading of ordinal 1 then"
        ):
            hh.validate_attempt_history([at_the_second], **block)

    def test_a_successor_granted_before_its_predecessor_refuses(self):
        early = register(
            H1_SECOND,
            PROFILE_1,
            authorization(
                record=H1_SECOND,
                cell=CHAIN_CELL,
                authorized_at="2026-07-27T07:50:00Z",
                supersedes=CHAIN_AUTH[H1_FIRST[hy.RECORD_DIGEST_FIELD]][hy.RECORD_DIGEST_FIELD],
            ),
        )
        assert early["authorized_at"] == "2026-07-27T07:50:00Z"
        block = dependencies([], readings=[H1_FIRST, H1_SECOND], cell=CHAIN_CELL)
        with pytest.raises(
            HypothesisHistoryError, match="was authorized before the reading it supersedes"
        ):
            hh.validate_attempt_history([], **block)
        register(H1_SECOND, PROFILE_1, CHAIN_AUTH[H1_SECOND[hy.RECORD_DIGEST_FIELD]])


class TestRetryLineage:
    def test_each_retry_names_the_latest_earlier_causal_event(self):
        assert H2["observed_problem_ref"] == E1_CAUSAL[ha.RECORD_DIGEST_FIELD]
        assert H3["observed_problem_ref"] == E2_CAUSAL[ha.RECORD_DIGEST_FIELD]
        assert history(FULL_HISTORY)["budget_consumed"] == 3

    def test_a_retry_naming_a_blocked_event_refuses(self):
        stray = retry(
            ordinal=2,
            answering=E1_CAUSAL,
            ran=PROFILE_2,
            value=RETRY_GMU,
            observed_problem_ref=E1_BLOCKED[ha.RECORD_DIGEST_FIELD],
        )
        granted = authorized_retry(stray, ran=PROFILE_2)
        events = OPENING + [retry_event(stray, granted, PROFILE_2)]
        with pytest.raises(
            HypothesisHistoryError, match="is not the latest earlier CAUSAL_ATTEMPT"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_a_retry_whose_failure_class_differs_refuses(self):
        stray = retry(
            ordinal=2, answering=E1_CAUSAL, ran=PROFILE_2, value=RETRY_GMU, failure_class="TIMEOUT"
        )
        granted = authorized_retry(stray, ran=PROFILE_2)
        events = OPENING + [retry_event(stray, granted, PROFILE_2)]
        with pytest.raises(
            HypothesisHistoryError, match="does not match the CAUSAL_ATTEMPT it answers"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_a_predecessor_without_a_failure_class_refuses(self):
        opening = event(
            record=H1,
            ran=PROFILE_1,
            granted=AUTH_1,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T10:00:00Z",
        )
        stray = retry(
            ordinal=2,
            answering=opening,
            ran=PROFILE_2,
            value=RETRY_GMU,
            failure_class=OOM,
        )
        granted = authorized_retry(stray, ran=PROFILE_2)
        events = [opening, retry_event(stray, granted, PROFILE_2)]
        with pytest.raises(
            HypothesisHistoryError, match="carries no failure_class, so there is nothing"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_a_predecessor_delta_of_two_paths_refuses(self):
        stray = retry(ordinal=2, answering=E1_CAUSAL, ran=TWO_PATH_PROFILE, value=RETRY_GMU)
        granted = authorized_retry(stray, ran=TWO_PATH_PROFILE)
        events = OPENING + [retry_event(stray, granted, TWO_PATH_PROFILE)]
        with pytest.raises(
            HypothesisHistoryError,
            match=r"differ on \['model_binding.logical_reference', 'parameters",
        ):
            hh.validate_attempt_history(events, **dependencies(events))


class TestEligibilityRoutes:
    def test_the_two_routes_are_named(self):
        assert hh.ELIGIBILITY_ROUTES == ("retry_option_set", "evidence_bound")

    def test_a_change_the_cell_pre_harvested_is_eligible(self):
        option = CELL["retry_option_set"][0]
        assert H2["load_bearing_change"] == option["load_bearing_change"]
        assert set(option["evidence_record_ids"]) <= set(H2["evidence_record_ids"])
        assert history(OPENING + [E2_CAUSAL])["budget_consumed"] == 2

    def test_a_change_no_option_carries_is_eligible_through_its_evidence(self):
        assert all(
            H3["load_bearing_change"] != option["load_bearing_change"]
            for option in CELL["retry_option_set"]
        )
        assert history(FULL_HISTORY)["budget_consumed"] == 3

    def test_an_option_whose_evidence_the_retry_drops_refuses(self):
        """Route 1 needs the option's own evidence carried; route 2 then needs every named
        record to target the path, and container docs target the parser instead."""
        stray = retry(
            ordinal=2,
            answering=E1_CAUSAL,
            ran=PROFILE_2,
            value=RETRY_GMU,
            evidence_record_ids=[EV_CONTAINER_DOCS["record_id"]],
        )
        granted = authorized_retry(stray, ran=PROFILE_2)
        events = OPENING + [retry_event(stray, granted, PROFILE_2)]
        with pytest.raises(
            HypothesisHistoryError, match="is neither a certified retry_option_set entry"
        ):
            hh.validate_attempt_history(events, **dependencies(events))

    def test_a_change_no_route_supports_refuses(self):
        unsupported = profile_at(0.72)
        stray = retry(
            ordinal=2,
            answering=E1_CAUSAL,
            ran=unsupported,
            value=0.72,
            evidence_record_ids=[EV_CONTAINER_DOCS["record_id"]],
        )
        granted = authorized_retry(stray, ran=unsupported)
        events = OPENING + [retry_event(stray, granted, unsupported)]
        with pytest.raises(
            HypothesisHistoryError, match="nor bound by evidence the cell certified for that path"
        ):
            hh.validate_attempt_history(events, **dependencies(events))


class TestBudget:
    def test_three_causal_hashes_exhaust_the_cell(self):
        assert history(FULL_HISTORY)["budget_remaining"] == 0

    def test_blocks_never_consume(self):
        assert history([E1_BLOCKED])["budget_consumed"] == 0

    def test_a_fourth_ordinal_does_not_exist(self):
        """The ordinal rules cap causal hashes at three: one causal reading per ordinal, one
        hash per reading, three ordinals. The explicit ceiling is a backstop."""
        assert hy.ORDINALS == (1, 2, 3)
        assert len(hy.ORDINALS) == hh.MAX_CAUSAL_HASHES

    def test_drafting_and_authorizing_consume_nothing(self):
        before = history(OPENING)
        after = eligible(H2, AUTH_2, PROFILE_2)
        assert after["budget_consumed"] == before["budget_consumed"] == 1
        assert after["budget_remaining"] == before["budget_remaining"] == 2


class TestNextHypothesis:
    def test_an_eligible_retry_is_admitted(self):
        summary = eligible(H2, AUTH_2, PROFILE_2)
        assert summary["eligible_hypothesis_id"] == H2["hypothesis_id"]
        assert summary["eligible_hypothesis_ref"] == H2[hy.RECORD_DIGEST_FIELD]

    def test_the_summary_field_set_is_exact(self):
        assert sorted(eligible(H2, AUTH_2, PROFILE_2)) == sorted(hh.NEXT_SUMMARY_FIELDS)

    def test_a_retry_without_a_prior_causal_attempt_refuses(self):
        with pytest.raises(
            HypothesisHistoryError, match="ordinal 2 requires exactly 1 prior distinct causal"
        ):
            eligible(H2, AUTH_2, PROFILE_2, events=[E1_BLOCKED])

    def test_h3_before_its_second_causal_attempt_refuses(self):
        with pytest.raises(
            HypothesisHistoryError, match="ordinal 3 requires exactly 2 prior distinct causal"
        ):
            eligible(H3, AUTH_3, PROFILE_3)

    def test_re_authorizing_the_causally_attempted_reading_is_admitted(self):
        summary = eligible(H1, AUTH_1, PROFILE_1)
        assert summary["eligible_hypothesis_ref"] == H1[hy.RECORD_DIGEST_FIELD]
        assert summary["budget_consumed"] == 1

    def test_another_reading_at_a_causally_attempted_ordinal_refuses(self):
        opening = chain_event(
            H1_FIRST,
            run_event_id=RUN_1,
            occurred_at="2026-07-27T09:00:00Z",
            failure_class=OOM,
        )
        with pytest.raises(
            HypothesisHistoryError, match="was already causally attempted as reading"
        ):
            hh.validate_next_hypothesis(
                H1_SECOND,
                CHAIN_AUTH[H1_SECOND[hy.RECORD_DIGEST_FIELD]],
                PROFILE_1,
                attempt_events=[opening],
                **chain_dependencies([opening]),
            )

    def test_an_invalid_pending_hypothesis_refuses(self):
        broken = dict(H2, falsifiable_hypothesis="quietly rewritten")
        with pytest.raises(HypothesisHistoryError, match="the pending hypothesis is invalid"):
            eligible(broken, AUTH_2, PROFILE_2)

    def test_a_pending_authorization_of_another_reading_refuses(self):
        with pytest.raises(HypothesisHistoryError, match="the pending hypothesis is invalid"):
            eligible(H2, AUTH_1, PROFILE_2)

    def test_a_pending_hypothesis_for_another_cell_refuses(self):
        with pytest.raises(HypothesisHistoryError, match="campaign_cell is invalid"):
            eligible(H2, AUTH_2, PROFILE_2, events=[], cell=OTHER_CELL)

    def test_an_ineligible_pending_change_refuses(self):
        stray = retry(
            ordinal=2,
            answering=E1_CAUSAL,
            ran=PROFILE_2,
            value=RETRY_GMU,
            evidence_record_ids=[EV_CONTAINER_DOCS["record_id"]],
        )
        granted = authorized_retry(stray, ran=PROFILE_2)
        with pytest.raises(
            HypothesisHistoryError, match="is neither a certified retry_option_set entry"
        ):
            eligible(stray, granted, PROFILE_2)


class TestValidatorsDoNotMutate:
    def test_history_validation_leaves_everything_untouched(self):
        block = dependencies(FULL_HISTORY)
        before = (copy.deepcopy(FULL_HISTORY), copy.deepcopy(block))
        hh.validate_attempt_history(FULL_HISTORY, **block)
        assert (FULL_HISTORY, block) == before

    def test_next_hypothesis_validation_leaves_everything_untouched(self):
        block = dependencies(OPENING)
        before = tuple(copy.deepcopy(x) for x in (OPENING, block, H2, AUTH_2, PROFILE_2))
        hh.validate_next_hypothesis(H2, AUTH_2, PROFILE_2, attempt_events=OPENING, **block)
        assert (OPENING, block, H2, AUTH_2, PROFILE_2) == before

    def test_a_non_mapping_collection_entry_refuses(self):
        block = dependencies(OPENING)
        block["hypotheses"] = ["not a record"]
        with pytest.raises(HypothesisHistoryError, match="must be a mapping"):
            hh.validate_attempt_history(OPENING, **block)
