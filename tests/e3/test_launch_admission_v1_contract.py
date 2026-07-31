# ---
# Header_Standard: "V1.4"
# Title: "Launch Admission V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LaunchAdmissionContractTests"
# FilePath: "tests/e3/test_launch_admission_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The admission record: closed field set, the requester/producer separation, the two
#   independent admissibility results and their consistency rules, the closed refusal
#   vocabulary, digest reproduction, and pairing to exactly one handoff reading.
# Version: "0.1.0"
# DocID: "e3-llmac-launch-admission-contract-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Contracts"]
# DependsOn: ["pip:pytest"]
# ---

"""The interesting assertions are the ones about what an admission may NOT say. A record that
admits everything while naming a refusal, or admits a live start while refusing the rendering
it would start from, is not a finding any input set can produce -- so the contract refuses it
rather than storing a contradiction.
"""

import pytest

from Gepetto.E3.llmac.contracts import launch_admission_v1 as la

HANDOFF = "a" * 64
CELL = "b" * 64
OTHER = "c" * 64


def draft(**overrides):
    body = {
        "admission_schema_version": la.ADMISSION_SCHEMA_VERSION,
        la.HANDOFF_REF_FIELD: HANDOFF,
        la.RECORD_DIGEST_FIELD: None,
        "cell_id": CELL,
        "visit": la.VISIT_A,
        "catalog_resolution_event_ref": "d" * 64,
        "descriptor_event_ref": "e" * 64,
        "observation_event_ref": "f" * 64,
        "requested_by_authority_ref": {"kind": "OPERATOR", "id": "operator:mirko"},
        "computed_by": {"consumer": "llmac-window-consumer", "rule_version": "v1"},
        "artifact_generation_admissible": True,
        "live_start_admissible": True,
        "refusal_reasons": [],
        "computed_at": "2026-07-31T12:00:00Z",
    }
    body.update(overrides)
    return body


def interim_draft(**overrides):
    """The case the concept names: render permitted, live start refused."""
    body = {
        "live_start_admissible": False,
        "refusal_reasons": [la.DESCRIPTOR_AUTHORITY_INTERIM],
    }
    body.update(overrides)
    return draft(**body)


class TestShape:
    def test_a_clean_admission_seals_and_certifies(self):
        record = la.seal_admission(draft())
        assert record[la.RECORD_DIGEST_FIELD] == la.compute_record_digest(record)
        assert la.validate_admission(record) is not None

    def test_the_field_set_is_closed(self):
        with pytest.raises(la.LaunchAdmissionError, match="unknown field"):
            la.seal_admission(draft(extra="not a field"))
        body = draft()
        del body["visit"]
        with pytest.raises(la.LaunchAdmissionError, match="is missing visit"):
            la.seal_admission(body)

    @pytest.mark.parametrize("name", la.FORBIDDEN_ADMISSION_FIELDS)
    def test_no_standing_permission_field_is_accepted(self, name):
        with pytest.raises(la.LaunchAdmissionError):
            la.seal_admission(draft(**{name: "anything"}))

    def test_an_edited_record_is_refused(self):
        record = la.seal_admission(draft())
        record["computed_at"] = "2026-07-31T13:00:00Z"
        with pytest.raises(la.LaunchAdmissionError, match="does not reproduce"):
            la.validate_admission(record)

    def test_the_input_refs_may_be_absent_but_never_malformed(self):
        assert la.seal_admission(draft(observation_event_ref=None)) is not None
        with pytest.raises(la.LaunchAdmissionError, match="64-char digest"):
            la.seal_admission(draft(descriptor_event_ref="short"))


class TestAuthoritySeparation:
    def test_the_requester_and_the_producer_are_different_fields(self):
        record = la.seal_admission(draft())
        assert record["requested_by_authority_ref"]["kind"] == "OPERATOR"
        assert record["computed_by"]["consumer"] == "llmac-window-consumer"

    def test_a_producer_without_a_rule_version_is_refused(self):
        with pytest.raises(la.LaunchAdmissionError, match="is missing rule_version"):
            la.seal_admission(draft(computed_by={"consumer": "llmac-window-consumer"}))

    def test_a_producer_cannot_stand_in_for_an_operator(self):
        with pytest.raises(la.LaunchAdmissionError):
            la.seal_admission(
                draft(requested_by_authority_ref={"consumer": "x", "rule_version": "v1"})
            )


class TestAdmissibility:
    def test_an_interim_descriptor_permits_rendering_and_refuses_starting(self):
        record = la.seal_admission(interim_draft())
        assert record["artifact_generation_admissible"] is True
        assert record["live_start_admissible"] is False
        assert record["refusal_reasons"] == [la.DESCRIPTOR_AUTHORITY_INTERIM]

    def test_admitting_everything_may_not_also_name_a_refusal(self):
        with pytest.raises(la.LaunchAdmissionError, match="states no refusal reason"):
            la.seal_admission(draft(refusal_reasons=[la.DESCRIPTOR_AUTHORITY_INTERIM]))

    def test_refusing_something_must_name_why(self):
        with pytest.raises(la.LaunchAdmissionError, match="must name why"):
            la.seal_admission(draft(live_start_admissible=False, refusal_reasons=[]))

    def test_a_live_start_may_not_be_admitted_while_rendering_is_refused(self):
        with pytest.raises(la.LaunchAdmissionError, match="refusing artifact generation"):
            la.seal_admission(draft(
                artifact_generation_admissible=False,
                refusal_reasons=[la.CATALOG_BINDING_UNRESOLVED],
            ))

    def test_only_an_artifact_blocking_reason_may_refuse_rendering(self):
        with pytest.raises(la.LaunchAdmissionError, match="which only"):
            la.seal_admission(draft(
                artifact_generation_admissible=False,
                live_start_admissible=False,
                refusal_reasons=[la.DESCRIPTOR_AUTHORITY_INTERIM],
            ))

    def test_an_artifact_blocking_reason_may_not_sit_beside_an_admitted_rendering(self):
        with pytest.raises(la.LaunchAdmissionError, match="which bars it"):
            la.seal_admission(draft(
                live_start_admissible=False,
                refusal_reasons=[la.CATALOG_BINDING_UNRESOLVED],
            ))

    def test_a_catalog_refusal_bars_both(self):
        record = la.seal_admission(draft(
            artifact_generation_admissible=False,
            live_start_admissible=False,
            refusal_reasons=[la.CATALOG_AUTHORITY_INADMISSIBLE],
        ))
        assert record["artifact_generation_admissible"] is False


class TestRefusalVocabulary:
    def test_the_set_is_closed(self):
        with pytest.raises(la.LaunchAdmissionError, match="unknown reason"):
            la.seal_admission(interim_draft(refusal_reasons=["BECAUSE_I_SAID_SO"]))

    def test_reasons_are_sorted_and_unique(self):
        doubled = [la.DESCRIPTOR_AUTHORITY_INTERIM, la.DESCRIPTOR_AUTHORITY_INTERIM]
        with pytest.raises(la.LaunchAdmissionError, match="sorted and unique"):
            la.seal_admission(interim_draft(refusal_reasons=doubled))

    def test_the_interim_reason_the_concept_names_exists(self):
        assert la.DESCRIPTOR_AUTHORITY_INTERIM in la.REFUSAL_REASONS
        assert la.DESCRIPTOR_AUTHORITY_INTERIM not in la.ARTIFACT_BLOCKING_REASONS

    def test_every_artifact_blocking_reason_is_a_refusal_reason(self):
        assert set(la.ARTIFACT_BLOCKING_REASONS) <= set(la.REFUSAL_REASONS)


class TestPairing:
    def test_an_admission_belongs_to_exactly_one_reading(self):
        record = la.seal_admission(draft())
        assert la.pairs_with(record, HANDOFF) is True
        assert la.pairs_with(record, OTHER) is False

    def test_a_new_reading_takes_a_new_admission(self):
        first = la.seal_admission(draft())
        second = la.seal_admission(draft(**{la.HANDOFF_REF_FIELD: OTHER}))
        assert first[la.RECORD_DIGEST_FIELD] != second[la.RECORD_DIGEST_FIELD]
        assert la.ADMISSION_IDENTITY_FIELDS == (
            la.HANDOFF_REF_FIELD, "admission_schema_version"
        )
