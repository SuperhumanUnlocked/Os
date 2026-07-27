# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis Attempt v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisAttemptV1Tests"
# FilePath: "tests/e3/test_hypothesis_attempt_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the terminal-run Attempt Event: exact fields, identity and digest,
#   the three dispositions and their failure-class conditionals, exact binding to the
#   Hypothesis, Authorization, Profile Record and Cell, and authorization-before-run order.
# Version: "0.2.0"
# DocID: "c62e28d399069561b4eec52588130cd69f801840cffa8f05b68947c86ec2105f"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HypothesisAttemptV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.ProfileV1", "E3.Llmac.Validity", "E3.LlmacContracts.HypothesisAttemptV1TestSupport", "E3.LlmacContracts.HypothesisV1TestSupport", "E3.LlmacContracts.CampaignCellV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts.hypothesis_attempt_v1 import HypothesisAttemptError
from Gepetto.E3.llmac.validity import FAILURE_CLASSES

from .campaign_cell_v1_test_support import blocked_cell
from .hypothesis_attempt_v1_test_support import (
    AUTH_H1,
    AUTH_H2,
    BLOCKED_H1,
    CAUSAL_H1,
    OTHER_RUN_EVENT,
    RUN_EVENT,
    attempt,
    attempt_draft,
    dependencies,
    stamp,
)
from .hypothesis_v1_test_support import H1, H2, PREPARED_PROFILE, RETRY_PROFILE, authorization


class TestAttemptEnvelope:
    def test_a_causal_attempt_validates(self):
        assert ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies()) is CAUSAL_H1

    def test_a_blocked_attempt_validates(self):
        assert ha.validate_hypothesis_attempt(BLOCKED_H1, **dependencies()) is BLOCKED_H1

    def test_a_retry_attempt_validates(self):
        record = attempt(record=H2, failure_class="OOM")
        assert record["ordinal"] == 2
        assert (
            ha.validate_hypothesis_attempt(record, **dependencies(record=H2)) is record
        )

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert ha.ATTEMPT_EVENT_FIELDS == (
            "attempt_event_schema_version",
            "attempt_event_id",
            "record_digest",
            "cell_id",
            "run_event_id",
            "hypothesis_id",
            "hypothesis_ref",
            "hypothesis_authorization_ref",
            "profile_record_id",
            "startup_profile_hash",
            "ordinal",
            "disposition",
            "failure_class",
            "occurred_at",
        )

    def test_an_unknown_field_refuses(self):
        with pytest.raises(HypothesisAttemptError, match="unknown field"):
            ha.validate_hypothesis_attempt(dict(CAUSAL_H1, notes="x"), **dependencies())

    def test_a_missing_field_refuses(self):
        record = dict(CAUSAL_H1)
        record.pop("occurred_at")
        with pytest.raises(HypothesisAttemptError, match="missing required field"):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_one_terminal_run_emits_one_immutable_event(self):
        assert "supersedes" not in ha.ATTEMPT_EVENT_FIELDS
        assert "supersedes" in ha.FORBIDDEN_ATTEMPT_FIELDS

    @pytest.mark.parametrize("field", ha.FORBIDDEN_ATTEMPT_FIELDS)
    def test_a_run_ledger_budget_or_lifecycle_field_refuses(self, field):
        with pytest.raises(HypothesisAttemptError, match="run-ledger, budget or lifecycle"):
            ha.validate_hypothesis_attempt(dict(CAUSAL_H1, **{field: "x"}), **dependencies())

    def test_a_foreign_schema_version_refuses(self):
        with pytest.raises(HypothesisAttemptError, match="attempt_event_schema_version"):
            ha.seal_hypothesis_attempt(
                attempt_draft(attempt_event_schema_version=2), **dependencies()
            )

    def test_tampering_invalidates_the_digest(self):
        record = dict(CAUSAL_H1, occurred_at="2026-07-27T23:59:59Z")
        with pytest.raises(HypothesisAttemptError, match="record_digest does not reproduce"):
            ha.validate_hypothesis_attempt(record, **dependencies())


class TestAttemptIdentity:
    def test_identity_is_the_run_in_its_cell(self):
        assert ha.ATTEMPT_EVENT_IDENTITY_FIELDS == (
            "cell_id",
            "run_event_id",
            "attempt_event_schema_version",
        )

    def test_the_disposition_and_its_readings_stay_out_of_identity(self):
        for content_only in (
            "disposition",
            "failure_class",
            "hypothesis_id",
            "hypothesis_ref",
            "hypothesis_authorization_ref",
            "ordinal",
            "occurred_at",
            "profile_record_id",
            "startup_profile_hash",
        ):
            assert content_only not in ha.ATTEMPT_EVENT_IDENTITY_FIELDS

    def test_the_run_id_moves_the_identity(self):
        assert CAUSAL_H1["attempt_event_id"] != BLOCKED_H1["attempt_event_id"]

    def test_two_events_of_one_run_share_an_identity(self):
        """Identity reproduction is all a single record proves; AP-4c2b rejects the pair."""
        other = attempt(disposition=ha.BLOCKED_INFRASTRUCTURE)
        assert other["attempt_event_id"] == CAUSAL_H1["attempt_event_id"]
        assert other["record_digest"] != CAUSAL_H1["record_digest"]

    def test_a_stated_id_that_does_not_reproduce_refuses(self):
        record = dict(CAUSAL_H1, attempt_event_id="0" * 64)
        record["record_digest"] = ha.compute_record_digest(record)
        with pytest.raises(HypothesisAttemptError, match="attempt_event_id does not reproduce"):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_the_id_rule_is_named_and_versioned(self):
        assert ha.ATTEMPT_EVENT_ID_RULE == "llmac-hypothesis-attempt-event-id@v1"

    def test_the_digest_rule_is_the_shared_ap4_one(self):
        assert ha.RECORD_DIGEST_RULE == cprep.RECORD_DIGEST_RULE
        assert ha.compute_record_digest is cprep.compute_record_digest


class TestRunEventId:
    def test_the_fixture_run_ids_are_canonical_uuids(self):
        assert CAUSAL_H1["run_event_id"] == RUN_EVENT
        assert BLOCKED_H1["run_event_id"] == OTHER_RUN_EVENT

    @pytest.mark.parametrize(
        "run_event_id",
        [
            "not-a-uuid",
            "0197C4C0-1E00-7C3A-8F21-9B6D4E0A1C55",
            "0197c4c01e007c3a8f219b6d4e0a1c55",
            "a" * 64,
            None,
            42,
        ],
    )
    def test_a_malformed_run_id_refuses(self, run_event_id):
        with pytest.raises(HypothesisAttemptError, match="run_event_id is invalid"):
            ha.seal_hypothesis_attempt(
                attempt_draft(run_event_id=run_event_id), **dependencies()
            )


class TestDispositions:
    def test_the_vocabulary_is_closed(self):
        assert ha.DISPOSITIONS == (
            "CAUSAL_ATTEMPT",
            "BLOCKED_INFRASTRUCTURE",
            "BLOCKED_ENVIRONMENT",
        )
        assert ha.BLOCK_DISPOSITIONS == ("BLOCKED_INFRASTRUCTURE", "BLOCKED_ENVIRONMENT")

    @pytest.mark.parametrize("disposition", ha.DISPOSITIONS)
    def test_every_disposition_seals(self, disposition):
        record = attempt(disposition=disposition)
        assert record["disposition"] == disposition

    def test_an_unknown_disposition_refuses(self):
        with pytest.raises(HypothesisAttemptError, match="disposition must be one of"):
            ha.seal_hypothesis_attempt(
                attempt_draft(disposition="ABORTED"), **dependencies()
            )

    @pytest.mark.parametrize("failure_class", FAILURE_CLASSES)
    def test_a_causal_attempt_carries_any_shared_failure_class(self, failure_class):
        record = attempt(failure_class=failure_class)
        assert record["failure_class"] == failure_class

    def test_a_causal_attempt_may_carry_no_failure_class(self):
        assert CAUSAL_H1["failure_class"] is None

    def test_a_causal_attempt_refuses_a_class_outside_the_vocabulary(self):
        with pytest.raises(HypothesisAttemptError, match="failure_class must be None or one of"):
            ha.seal_hypothesis_attempt(
                attempt_draft(failure_class="SOMETHING_ELSE"), **dependencies()
            )

    @pytest.mark.parametrize("disposition", ha.BLOCK_DISPOSITIONS)
    def test_a_block_disposition_refuses_a_failure_class(self, disposition):
        with pytest.raises(HypothesisAttemptError, match="carries no failure_class"):
            ha.seal_hypothesis_attempt(
                attempt_draft(disposition=disposition, failure_class="OOM"), **dependencies()
            )

    @pytest.mark.parametrize("ordinal", [0, 4, "1", True, None])
    def test_an_out_of_range_ordinal_refuses(self, ordinal):
        with pytest.raises(HypothesisAttemptError, match="ordinal must be one of"):
            ha.seal_hypothesis_attempt(attempt_draft(ordinal=ordinal), **dependencies())

    def test_the_ordinal_vocabulary_is_the_hypothesis_contracts(self):
        assert hy.ORDINALS == (1, 2, 3)


class TestOccurredAt:
    @pytest.mark.parametrize(
        "stamped_at",
        [
            "2026-07-27T10:15:00+02:00",
            "2026-07-27 10:15:00Z",
            "2026-07-27T10:15Z",
            "2026-02-30T10:15:00Z",
            "2026-07-27T10:15:00.500Z",
            None,
        ],
    )
    def test_a_non_utc_second_precision_stamp_refuses(self, stamped_at):
        with pytest.raises(HypothesisAttemptError, match="occurred_at"):
            ha.seal_hypothesis_attempt(
                attempt_draft(occurred_at=stamped_at), **dependencies()
            )

    def test_the_stamp_is_content_not_identity(self):
        later = attempt(occurred_at="2026-07-27T18:00:00Z")
        assert later["attempt_event_id"] == CAUSAL_H1["attempt_event_id"]
        assert later["record_digest"] != CAUSAL_H1["record_digest"]


class TestDependencyCertification:
    def test_the_eleven_dependency_classes_are_declared(self):
        assert ha.ATTEMPT_DEPENDENCY_KINDS == (
            "authorization",
            "candidate",
            "cell",
            "column",
            "completion",
            "evidence_records",
            "hypothesis",
            "issue_sweep",
            "manifests",
            "profile",
            "steps",
        )

    def test_they_extend_the_hypothesis_classes_by_exactly_two(self):
        assert set(ha.ATTEMPT_DEPENDENCY_KINDS) - set(hy.HYPOTHESIS_DEPENDENCY_KINDS) == {
            "authorization",
            "hypothesis",
        }

    @pytest.mark.parametrize("missing", ha.ATTEMPT_DEPENDENCY_KINDS)
    def test_a_missing_dependency_class_refuses(self, missing):
        with pytest.raises(HypothesisAttemptError, match=f"dependency class\\(es\\): {missing}"):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(**{missing: None}))

    def test_a_bare_event_cannot_be_certified(self):
        with pytest.raises(HypothesisAttemptError, match="cannot be certified without"):
            ha.validate_hypothesis_attempt(CAUSAL_H1)

    def test_the_hypothesis_is_recertified_through_its_own_contract(self):
        broken = dict(H1, falsifiable_hypothesis="quietly rewritten")
        with pytest.raises(HypothesisAttemptError, match="hypothesis is invalid"):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(hypothesis=broken))

    def test_the_cell_arrives_through_the_hypothesis_validator(self):
        bare = blocked_cell()
        with pytest.raises(
            HypothesisAttemptError, match="hypothesis is invalid: .* profile_input"
        ):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(cell=bare))

    def test_the_authorization_is_recertified_through_its_own_contract(self):
        broken = dict(AUTH_H1, authorized_at="2026-07-27T11:00:00Z")
        with pytest.raises(HypothesisAttemptError, match="hypothesis_authorization is invalid"):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(authorization=broken))

    def test_the_profile_is_recertified_through_ap3(self):
        broken = dict(PREPARED_PROFILE, readiness_policy=[])
        with pytest.raises(HypothesisAttemptError, match="profile is invalid"):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(profile=broken))


class TestExactBinding:
    @pytest.mark.parametrize("field", ["cell_id", "hypothesis_id", "startup_profile_hash"])
    def test_an_id_that_is_not_the_hypothesis_refuses(self, field):
        record = stamp(attempt_draft(**{field: "c" * 64}))
        with pytest.raises(
            HypothesisAttemptError, match=f"{field} does not match the supplied hypothesis"
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_an_ordinal_that_is_not_the_hypothesis_refuses(self):
        record = stamp(attempt_draft(ordinal=2))
        with pytest.raises(
            HypothesisAttemptError, match="ordinal does not match the supplied hypothesis"
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_a_hypothesis_ref_that_is_not_the_exact_reading_refuses(self):
        record = stamp(attempt_draft(hypothesis_ref=H1["hypothesis_id"]))
        with pytest.raises(HypothesisAttemptError, match="hypothesis_ref .* does not match"):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_an_event_for_another_hypothesis_of_the_same_cell_refuses(self):
        record = stamp(attempt_draft(record=H2, ran=RETRY_PROFILE, granted=AUTH_H2))
        assert record["cell_id"] == CAUSAL_H1["cell_id"]
        with pytest.raises(
            HypothesisAttemptError, match="hypothesis_id does not match the supplied hypothesis"
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_an_authorization_ref_that_is_not_the_exact_reading_refuses(self):
        record = stamp(attempt_draft(granted=AUTH_H2))
        with pytest.raises(
            HypothesisAttemptError, match="hypothesis_authorization_ref .* does not match"
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_an_authorization_of_another_reading_refuses(self):
        """The authorization certifies against its own hypothesis, so naming H2's grant while
        supplying H1 is refused by the Authorization contract before the refs are compared."""
        with pytest.raises(HypothesisAttemptError, match="hypothesis_authorization is invalid"):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(authorization=AUTH_H2))

    def test_a_later_reading_of_the_same_authorization_refuses(self):
        later = authorization(authorized_at="2026-07-27T12:00:00Z")
        assert later["hypothesis_authorization_id"] == AUTH_H1["hypothesis_authorization_id"]
        with pytest.raises(
            HypothesisAttemptError, match="hypothesis_authorization_ref .* does not match"
        ):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(authorization=later))

    def test_a_profile_record_id_that_is_not_the_supplied_records_refuses(self):
        record = stamp(attempt_draft(**{pf.PROFILE_RECORD_ID_FIELD: "d" * 64}))
        with pytest.raises(
            HypothesisAttemptError,
            match=f"{pf.PROFILE_RECORD_ID_FIELD} does not match the supplied Profile Record",
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_the_startup_hash_is_held_against_the_hypothesis_first(self):
        """Both the hypothesis and the Profile name the configuration that ran, so the event
        is compared to the hypothesis before it is compared to the Profile Record."""
        record = stamp(attempt_draft(**{pf.STARTUP_HASH_FIELD: "d" * 64}))
        with pytest.raises(
            HypothesisAttemptError,
            match=f"{pf.STARTUP_HASH_FIELD} does not match the supplied hypothesis",
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_another_profile_for_the_same_cell_refuses(self):
        record = stamp(attempt_draft(ran=RETRY_PROFILE))
        with pytest.raises(
            HypothesisAttemptError, match="startup_profile_hash does not match the supplied"
        ):
            ha.validate_hypothesis_attempt(record, **dependencies())

    def test_a_retry_event_binds_its_own_profile_and_authorization(self):
        record = attempt(record=H2)
        assert record["startup_profile_hash"] == RETRY_PROFILE["startup_profile_hash"]
        assert record["profile_record_id"] == RETRY_PROFILE["profile_record_id"]
        assert record["hypothesis_authorization_ref"] == AUTH_H2["record_digest"]


class TestAuthorizationPrecedesTheRun:
    def test_an_earlier_authorization_passes(self):
        assert AUTH_H1["authorized_at"] < CAUSAL_H1["occurred_at"]
        assert ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies()) is CAUSAL_H1

    def test_an_authorization_in_the_same_second_passes(self):
        granted = authorization(authorized_at=CAUSAL_H1["occurred_at"])
        record = attempt(granted=granted, deps={"authorization": granted})
        assert granted["authorized_at"] == record["occurred_at"]

    def test_an_authorization_one_second_later_refuses(self):
        granted = authorization(authorized_at="2026-07-27T10:15:01Z")
        record = stamp(attempt_draft(granted=granted))
        with pytest.raises(
            HypothesisAttemptError,
            match=r"issued at 2026-07-27T10:15:01Z, after the run occurred at 2026-07-27T10:15:00Z",
        ):
            ha.validate_hypothesis_attempt(
                record, **dependencies(authorization=granted)
            )

    def test_a_later_re_reading_carries_its_own_timestamp(self):
        """Same authorization business object, later reading: the event names that reading,
        so that reading's own stamp is what has to precede the run."""
        later = authorization(authorized_at="2026-07-27T18:00:00Z")
        assert later["hypothesis_authorization_id"] == AUTH_H1["hypothesis_authorization_id"]
        record = stamp(attempt_draft(granted=later))
        with pytest.raises(HypothesisAttemptError, match="after the run occurred at"):
            ha.validate_hypothesis_attempt(record, **dependencies(authorization=later))

    def test_the_current_clock_is_never_consulted(self):
        """Both fixtures sit in the past; nothing here compares against now."""
        past = authorization(authorized_at="2020-01-01T00:00:00Z")
        record = attempt(
            granted=past, occurred_at="2020-01-01T00:00:01Z", deps={"authorization": past}
        )
        assert record["occurred_at"] == "2020-01-01T00:00:01Z"

    def test_a_malformed_authorization_stamp_cannot_reach_the_comparison(self):
        broken = dict(AUTH_H1, authorized_at="2026-07-27T10:15Z")
        with pytest.raises(HypothesisAttemptError, match="hypothesis_authorization is invalid"):
            ha.validate_hypothesis_attempt(CAUSAL_H1, **dependencies(authorization=broken))


class TestValidatorsDoNotMutate:
    def test_validation_leaves_the_event_and_every_dependency_untouched(self):
        deps = dependencies()
        before = (copy.deepcopy(CAUSAL_H1), copy.deepcopy(deps))
        ha.validate_hypothesis_attempt(CAUSAL_H1, **deps)
        assert (CAUSAL_H1, deps) == before

    def test_sealing_never_touches_the_draft(self):
        draft = attempt_draft()
        deps = dependencies()
        before = (copy.deepcopy(draft), copy.deepcopy(deps))
        sealed = ha.seal_hypothesis_attempt(draft, **deps)
        assert (draft, deps) == before
        assert "attempt_event_id" not in draft
        assert sealed is not draft

    def test_a_non_mapping_record_refuses(self):
        with pytest.raises(HypothesisAttemptError, match="must be a mapping"):
            ha.validate_hypothesis_attempt(["not", "a", "record"])


class TestHistoryIsNotDecidedHere:
    def test_no_budget_or_history_vocabulary_is_declared(self):
        """AP-4c2b owns duplicate run ids, forks, reused ordinals and the three-hash budget."""
        for absent in (
            "BUDGET_MAX",
            "CAUSAL_HASH_LIMIT",
            "remaining_budget",
            "validate_attempt_history",
            "validate_attempt_events",
        ):
            assert not hasattr(ha, absent)

    def test_the_module_certifies_one_event_at_a_time(self):
        public = sorted(name for name in vars(ha) if not name.startswith("_"))
        assert "validate_hypothesis_attempt" in public
        assert "seal_hypothesis_attempt" in public
        assert not [name for name in public if "history" in name or "budget" in name.lower()]

    def test_a_second_causal_attempt_on_another_hash_still_validates_alone(self):
        record = attempt(record=H2, failure_class="OOM", run_event_id=OTHER_RUN_EVENT)
        assert ha.validate_hypothesis_attempt(record, **dependencies(record=H2)) is record
