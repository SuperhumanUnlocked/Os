# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Identity Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerIdentityTests"
# FilePath: "tests/e3/test_ledger_identity.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The identity contract: digest stability, the pinned canonicalization fixture, exclusion of
#   recording metadata, the operation-id and authority matrices, the reserved projection
#   blocks, and the UNIQUE no-op.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-identity-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The digest values below are literals, committed once. Recomputing them from the code under
test would prove only that the code agrees with itself; as literals they turn any change to
canonicalization, to the envelope field list, or to the hash into a red build.
"""

import json

import pytest

from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts

# Pinned: payload -> payload_digest. A change here is a change to the one canonical form.
CANONICAL_FIXTURE = (
    ("empty", {}, "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"),
    (
        "scalars",
        {"i": 7, "f": 41.5, "t": True, "f2": False, "s": "PASS"},
        "2b515d68270c04a6e625861135583d164cf416f2571838a1bc6f0fa505b21770",
    ),
    (
        "nested_unsorted",
        {"z": {"b": 2, "a": [3, 1, 2]}, "a": "first"},
        "94de99764769b137f597ec95e9b1e36820491716b029001d8db86a77847598f3",
    ),
    (
        "unicode",
        {"note": "Messwert über Erwartung — grun"},
        "096d9293e852eeca4305fa889eaf94cb00db529ec9c4cd75da9a5798fd383b91",
    ),
    (
        "deep_list",
        {"steps": [{"k": 1}, {"k": 2}, {"k": [True, "x", 0.5]}]},
        "0242f3d59af5a42a0e974728711aff8331914b0aa710a756e81138d2489dc393",
    ),
)

ENVELOPE_BASE = {
    "event_class": ev.CLASS_RUN_RECORDED,
    "event_schema_version": 1,
    "authority_ref": lts.RUN_AUTHORITY,
    "payload_digest": "a" * 64,
}

ENVELOPE_BASE_DIGEST = "1b26205a7ab2bc414b704de3f2d28a496bacafc42978d6a193a0b874acd15105"
ENVELOPE_WITH_SUPERSEDES = "e4da5a10b371b49657c1dfe372dace83e0009217cdc1b3e6d5a0e03fd151b521"
ENVELOPE_V2_DIGEST = "269645d573dd09e92cb87823986355cb5d2bd1c8300a4f42738ea2f9e970cf0d"


class TestCanonicalization:
    def test_payload_digest_matches_the_committed_fixture(self):
        for name, payload, digest in CANONICAL_FIXTURE:
            assert ev.compute_payload_digest(payload) == digest, name

    def test_key_order_is_not_part_of_the_payload(self):
        assert ev.compute_payload_digest({"a": 1, "b": 2}) == ev.compute_payload_digest(
            {"b": 2, "a": 1}
        )

    def test_canonical_form_is_a_fixed_point(self):
        payload = {"z": 1, "a": {"c": 2, "b": 3}}
        once = ev.canonical_payload_bytes(payload)
        assert ev.canonical_payload_bytes(json.loads(once)) == once

    def test_an_explicit_null_is_refused_rather_than_serialized(self):
        with pytest.raises(ev.EventContractError, match="null"):
            ev.compute_payload_digest({"a": None})

    def test_a_nested_null_is_refused_too(self):
        with pytest.raises(ev.EventContractError, match=r"payload\.a\[1\]"):
            ev.compute_payload_digest({"a": [1, None]})

    def test_a_set_has_no_canonical_order_and_is_refused(self):
        with pytest.raises(ev.EventContractError, match="canonicalizable"):
            ev.compute_payload_digest({"a": {1, 2}})

    def test_a_non_mapping_payload_is_refused(self):
        with pytest.raises(ev.EventContractError, match="mapping"):
            ev.compute_payload_digest([1, 2])


class TestEventDigest:
    def test_envelope_digest_matches_the_committed_fixture(self):
        assert ev.compute_event_digest(**ENVELOPE_BASE) == ENVELOPE_BASE_DIGEST

    def test_supersession_changes_identity(self):
        assert (
            ev.compute_event_digest(**ENVELOPE_BASE, supersedes_event_ref="b" * 64)
            == ENVELOPE_WITH_SUPERSEDES
        )
        assert ENVELOPE_WITH_SUPERSEDES != ENVELOPE_BASE_DIGEST

    def test_schema_version_changes_identity(self):
        assert (
            ev.compute_event_digest(**{**ENVELOPE_BASE, "event_schema_version": 2})
            == ENVELOPE_V2_DIGEST
        )

    def test_operation_id_changes_identity(self):
        envelope = {
            **ENVELOPE_BASE,
            "event_class": ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            "authority_ref": lts.TRIANGLE_AUTHORITY,
        }
        assert ev.compute_event_digest(
            **envelope, operation_id="recl-0001"
        ) != ev.compute_event_digest(**envelope, operation_id="recl-0002")

    def test_two_content_equal_decisions_differ_only_by_operation_id(self):
        payload = lts.overlay_payload(lts.new_run_id())
        one = ev.build_event(
            event_class=ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            authority_ref=lts.TRIANGLE_AUTHORITY,
            payload=payload,
            operation_id="recl-0001",
        )
        two = ev.build_event(
            event_class=ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            authority_ref=lts.TRIANGLE_AUTHORITY,
            payload=payload,
            operation_id="recl-0002",
        )
        assert one.payload_digest == two.payload_digest
        assert one.event_digest != two.event_digest

    def test_the_envelope_field_list_is_the_whole_definition(self):
        assert set(ev.EVENT_ENVELOPE_FIELDS) == {
            "event_class",
            "event_schema_version",
            "authority_ref",
            "supersedes_event_ref",
            "operation_id",
            "payload_digest",
        }
        assert "recorded_at" not in ev.EVENT_ENVELOPE_FIELDS
        assert "ledger_seq" not in ev.EVENT_ENVELOPE_FIELDS

    def test_payload_digest_and_event_digest_are_distinct(self):
        event = ev.build_event(
            event_class=ev.CLASS_RUN_RECORDED,
            authority_ref=lts.RUN_AUTHORITY,
            payload=lts.run_payload(lts.new_run_id()),
        )
        assert event.payload_digest != event.event_digest


class TestRecordingMetadataIsOutsideIdentity:
    def test_recorded_at_does_not_reach_the_digest(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        payload = lts.source_fact_payload()
        first = lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED, payload, stamp="2026-01-01T00:00:00+00:00"
        )
        second = lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED, payload, stamp="2026-12-31T23:59:59+00:00"
        )
        assert first.event_digest == second.event_digest
        assert second.inserted is False

    def test_the_duplicate_reports_the_original_sequence(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        payload = lts.source_fact_payload()
        first = lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, payload)
        second = lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, payload, stamp="later")
        assert second.ledger_seq == first.ledger_seq
        assert second.projection_rows == {}

    def test_the_duplicate_writes_no_second_row(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        payload = lts.source_fact_payload()
        lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, payload)
        lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, payload, stamp="later")
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 1
            assert len(views.effective_source_artifacts(conn)) == 1

    def test_the_stored_recording_stamp_is_the_first_one(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        payload = lts.source_fact_payload()
        first = lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED, payload, stamp="2026-01-01T00:00:00+00:00"
        )
        lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, payload, stamp="2026-06-06T00:00:00+00:00")
        with views.open_ledger(db) as conn:
            stored = views.event_by_digest(conn, first.event_digest)
        assert stored["recorded_at"] == "2026-01-01T00:00:00+00:00"


class TestOperationIdMatrix:
    def test_content_identified_classes_refuse_an_operation_id(self):
        for event_class in sorted(ev.OPERATION_ID_FORBIDDEN):
            with pytest.raises(ev.EventContractError, match="must not carry an operation_id"):
                ev.validate_operation_id(event_class, "op-1")

    def test_decision_classes_require_an_operation_id(self):
        for event_class in sorted(ev.OPERATION_ID_MANDATORY):
            with pytest.raises(ev.EventContractError, match="requires a caller-supplied"):
                ev.validate_operation_id(event_class, None)

    def test_the_two_matrix_halves_partition_the_seven_classes(self):
        assert ev.OPERATION_ID_FORBIDDEN | ev.OPERATION_ID_MANDATORY == set(ev.EVENT_CLASSES)
        assert not ev.OPERATION_ID_FORBIDDEN & ev.OPERATION_ID_MANDATORY

    def test_a_malformed_operation_id_is_refused(self):
        for bad in ("", "with space", "-leading", "x" * 200, 7):
            with pytest.raises(ev.EventContractError):
                ev.validate_operation_id(ev.CLASS_RETENTION_RECORDED, bad)

    def test_build_event_refuses_a_forbidden_operation_id(self):
        with pytest.raises(ev.EventContractError, match="must not carry"):
            ev.build_event(
                event_class=ev.CLASS_RUN_RECORDED,
                authority_ref=lts.RUN_AUTHORITY,
                payload=lts.run_payload(lts.new_run_id()),
                operation_id="op-1",
            )

    def test_build_event_refuses_a_missing_mandatory_operation_id(self):
        with pytest.raises(ev.EventContractError, match="requires a caller-supplied"):
            ev.build_event(
                event_class=ev.CLASS_RECLASSIFICATION_AUTHORIZED,
                authority_ref=lts.TRIANGLE_AUTHORITY,
                payload=lts.overlay_payload(lts.new_run_id()),
            )

    def test_a_retry_with_the_same_operation_id_is_one_event(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        run_id = lts.new_run_id()
        payload = lts.overlay_payload(run_id)
        first = lts.append(
            db, ev.CLASS_RECLASSIFICATION_AUTHORIZED, payload, operation_id="recl-0001"
        )
        retry = lts.append(
            db,
            ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            payload,
            operation_id="recl-0001",
            stamp="2026-08-01T00:00:00+00:00",
        )
        assert retry.inserted is False
        assert retry.ledger_seq == first.ledger_seq


class TestAuthorityMatrix:
    def test_every_class_accepts_its_own_authority(self):
        for event_class, authority in sorted(lts.AUTHORITY_BY_CLASS.items()):
            assert ev.validate_authority_ref(event_class, authority) == authority

    def test_a_specification_may_be_operator_interim(self):
        assert (
            ev.validate_authority_ref(
                ev.CLASS_SPECIFICATION_AUTHORIZED, ev.AUTHORITY_OPERATOR_INTERIM
            )
            == ev.AUTHORITY_OPERATOR_INTERIM
        )

    def test_no_other_class_may_be_operator_interim(self):
        with pytest.raises(ev.EventContractError, match="may not be authorized"):
            ev.validate_authority_ref(
                ev.CLASS_RUN_RECORDED, ev.AUTHORITY_OPERATOR_INTERIM
            )

    def test_a_source_fact_needs_a_versioned_importer_not_an_operator(self):
        with pytest.raises(ev.EventContractError, match="allowed schemes"):
            ev.validate_authority_ref(
                ev.CLASS_SOURCE_FACT_INGESTED, lts.OPERATOR_AUTHORITY
            )

    def test_a_run_needs_a_run_spec_ref(self):
        with pytest.raises(ev.EventContractError, match="allowed schemes"):
            ev.validate_authority_ref(ev.CLASS_RUN_RECORDED, lts.IMPORTER_AUTHORITY)

    def test_retention_is_an_operator_decision_only(self):
        with pytest.raises(ev.EventContractError, match="allowed schemes"):
            ev.validate_authority_ref(
                ev.CLASS_RETENTION_RECORDED, lts.TRIANGLE_AUTHORITY
            )

    def test_a_malformed_authority_ref_is_refused(self):
        malformed = (
            "",
            "   ",
            "no-scheme",
            "unknown:thing",
            "importer:noversion",
            f"run-spec:{'D' * 64}",
            "run-spec:short",
            "catalog:entry@v1",
            f"catalog:entry@v1#{'z' * 64}",
            "operator:",
            "operator:-leading",
        )
        for bad in malformed:
            with pytest.raises(ev.EventContractError):
                ev.normalize_authority_ref(bad)

    def test_a_non_string_authority_ref_is_refused(self):
        with pytest.raises(ev.EventContractError, match="must be str"):
            ev.normalize_authority_ref(7)

    def test_normalization_folds_whitespace_and_scheme_case(self):
        cases = (
            ("  operator:mirko  ", "operator:mirko"),
            ("OPERATOR:mirko", "operator:mirko"),
            ("Run-Spec:" + "d" * 64, "run-spec:" + "d" * 64),
            ("operator_interim", "OPERATOR_INTERIM"),
        )
        for raw, expected in cases:
            assert ev.normalize_authority_ref(raw) == expected

    def test_normalization_is_a_fixed_point(self):
        for raw in (
            "operator:mirko",
            "OPERATOR_INTERIM",
            lts.CATALOG_AUTHORITY,
            lts.IMPORTER_AUTHORITY,
            lts.RUN_AUTHORITY,
        ):
            once = ev.normalize_authority_ref(raw)
            assert ev.normalize_authority_ref(once) == once

    def test_the_matrix_covers_every_class(self):
        assert set(ev.AUTHORITY_MATRIX) == set(ev.EVENT_CLASSES)
        for schemes in ev.AUTHORITY_MATRIX.values():
            assert schemes
            assert set(schemes) <= set(ev.AUTHORITY_SCHEMES)


class TestFieldValidation:
    def test_an_unknown_event_class_is_refused(self):
        with pytest.raises(ev.EventContractError, match="unknown event_class"):
            ev.validate_event_class("RUN_HAPPENED")

    def test_a_bad_schema_version_is_refused(self):
        for bad in (0, -1, "1", 1.0, True):
            with pytest.raises(ev.EventContractError, match="event_schema_version"):
                ev.validate_event_schema_version(bad)

    def test_a_bad_digest_ref_is_refused(self):
        for bad in ("", "a" * 63, "A" * 64, "g" * 64, 7, None):
            with pytest.raises(ev.EventContractError, match="lowercase hex"):
                ev.validate_digest_ref(bad, label="supersedes_event_ref")


class TestProjectionBlockContract:
    def test_a_class_may_not_carry_a_foreign_block(self):
        with pytest.raises(ev.EventContractError, match="may not carry projection block"):
            ev.validate_payload(
                ev.CLASS_SOURCE_FACT_INGESTED,
                {**lts.source_fact_payload(), "run": {"run_event_id": "x"}},
            )

    def test_a_required_block_cannot_be_omitted(self):
        with pytest.raises(ev.EventContractError, match="requires projection block"):
            ev.validate_payload(ev.CLASS_RUN_RECORDED, {"run_event_id": "x"})

    def test_a_source_fact_must_register_something(self):
        with pytest.raises(ev.EventContractError, match="requires projection block"):
            ev.validate_payload(ev.CLASS_SOURCE_FACT_INGESTED, {"manifest_ref": "m"})

    def test_a_list_block_must_be_a_non_empty_list(self):
        for block in sorted(ev.LIST_BLOCKS):
            event_class = (
                ev.CLASS_SOURCE_FACT_INGESTED
                if block == ev.BLOCK_SOURCE_ARTIFACTS
                else ev.CLASS_EXTRACTION_CORRECTED
            )
            with pytest.raises(ev.EventContractError, match="non-empty list"):
                ev.validate_payload(event_class, {block: []})

    def test_a_list_block_entry_must_be_a_mapping(self):
        with pytest.raises(ev.EventContractError, match="must be a mapping"):
            ev.validate_payload(
                ev.CLASS_SOURCE_FACT_INGESTED, {"source_artifacts": ["nope"]}
            )

    def test_a_singular_block_must_be_a_non_empty_mapping(self):
        with pytest.raises(ev.EventContractError, match="non-empty mapping"):
            ev.validate_payload(ev.CLASS_RUN_RECORDED, {"run": {}})

    def test_class_specific_payload_keys_are_not_policed(self):
        payload = {**lts.source_fact_payload(), "importer_notes": {"anything": [1, 2]}}
        assert ev.validate_payload(ev.CLASS_SOURCE_FACT_INGESTED, payload) is payload

    def test_every_class_has_a_permitted_block_entry(self):
        assert set(ev.PERMITTED_BLOCKS) == set(ev.EVENT_CLASSES)
        for blocks in ev.PERMITTED_BLOCKS.values():
            assert set(blocks) <= set(ev.PROJECTION_BLOCKS)

    def test_required_blocks_are_a_subset_of_permitted_ones(self):
        for event_class, required in ev.REQUIRED_BLOCKS.items():
            assert set(required) <= set(ev.PERMITTED_BLOCKS[event_class])


class TestStoredIdentityVerification:
    def _stored(self, **overrides):
        event = ev.build_event(
            event_class=ev.CLASS_SOURCE_FACT_INGESTED,
            authority_ref=lts.IMPORTER_AUTHORITY,
            payload=lts.source_fact_payload(),
        )
        base = {
            "ledger_seq": 1,
            "event_digest": event.event_digest,
            "payload_digest": event.payload_digest,
            "event_class": event.event_class,
            "event_schema_version": event.event_schema_version,
            "authority_ref": event.authority_ref,
            "supersedes_event_ref": None,
            "operation_id": None,
            "payload": event.payload,
            "recorded_at": "2026-07-30T10:00:00+00:00",
        }
        return ev.StoredEvent(**{**base, **overrides})

    def test_an_untouched_row_verifies(self):
        ev.verify_stored_identity(self._stored())

    def test_a_tampered_payload_is_caught(self):
        stored = self._stored(payload={"source_artifacts": [{"artifact_ref": "other"}]})
        with pytest.raises(ev.EventContractError, match="payload_digest"):
            ev.verify_stored_identity(stored)

    def test_a_tampered_authority_is_caught(self):
        with pytest.raises(ev.EventContractError, match="event_digest"):
            ev.verify_stored_identity(self._stored(authority_ref="importer:other@9.9.9"))

    def test_recorded_at_is_not_verified_because_it_is_not_identity(self):
        ev.verify_stored_identity(self._stored(recorded_at="whenever"))
