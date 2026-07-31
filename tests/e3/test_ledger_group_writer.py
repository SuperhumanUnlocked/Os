# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Group Writer and Command Lifecycle Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerGroupWriterTests"
# FilePath: "tests/e3/test_ledger_group_writer.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The append_event_group writer contract -- all-or-nothing, derived insertion order,
#   mis-ordered refusal, mid-group conflict leaving zero rows -- the two command lifecycle
#   classes and their projections, and the null-regression trio for semantic explicit nulls.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-group-writer-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Every all-or-nothing claim here is asserted by counting rows AFTER a refusal, never by
reading the exception alone: a writer that raised and still wrote is exactly the failure this
estate exists to catch.

The null trio guards the AP-4 fold-in. A sealed record's `supersedes: None` STATES that the
record is a root, so it must survive seal -> payload -> projection unchanged, and it must not
collapse into the same canonical form as an omitted field.
"""

import pytest

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

from . import campaign_preparation_v1_test_support as prepsup
from . import hypothesis_attempt_v1_test_support as attsup
from . import hypothesis_v1_test_support as hysup
from . import ledger_test_support as lts

DIGEST = cprep.RECORD_DIGEST_FIELD


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def entry(event_class, payload, *, operation_id="op-1"):
    return {
        "event_class": event_class,
        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
        "payload": payload,
        "operation_id": operation_id,
    }


def accepted_payload(command_id="cmd-1", *, digest="a" * 64, command_type="SEAL_COLUMN"):
    return {
        "command_id": command_id,
        "command_digest": digest,
        "command_schema_version": 1,
        "command_type": command_type,
        "target_kind": "COLUMN",
        "target_id": "c" * 64,
        "authority_ref": {"kind": "OPERATOR", "id": "mirko"},
        "preconditions": [{"name": "COLUMN_ABSENT", "as_read": None, "input_event_digest": None}],
        "accepted_at": "2026-07-31T10:00:00Z",
    }


def terminated_payload(command_id="cmd-1", *, accepted_ref, outcome="COMPLETED",
                       produced=(), refusal_reason=None):
    return {
        "command_id": command_id,
        "accepted_event_ref": accepted_ref,
        "outcome": outcome,
        "refusal_reason": refusal_reason,
        "produced": list(produced),
        "terminated_at": "2026-07-31T10:00:05Z",
    }


def rows(db, table):
    with cx.read_session(db) as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY ledger_seq")]


def event_count(db):
    with cx.read_session(db) as conn:
        return conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]


class TestCommandClasses:
    def test_both_are_registered_decision_classes(self):
        assert len(ev.CAMPAIGN_COMMAND_CLASSES) == 2
        for cls in ev.CAMPAIGN_COMMAND_CLASSES:
            assert cls in ev.EVENT_CLASSES
            assert cls in ev.OPERATION_ID_MANDATORY
            assert ev.AUTHORITY_MATRIX[cls] == (ev.SCHEME_IMPORTER,)
            assert ev.PERMITTED_BLOCKS[cls] == ()
            assert cls not in ev.REQUIRED_BLOCKS

    def test_an_accepted_command_projects_its_intent(self, db):
        result = writer.append_event(
            db, **{k: v for k, v in entry(
                ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED, accepted_payload(), operation_id="cmd-1"
            ).items()}
        )
        row = rows(db, "campaign_commands_accepted")[0]
        assert row["command_id"] == "cmd-1"
        assert row["command_type"] == "SEAL_COLUMN"
        assert row["origin_event_digest"] == result.event_digest

    def test_the_command_id_must_be_the_operation_id(self, db):
        with pytest.raises(Exception, match="command id IS the operation id"):
            writer.append_event(
                db, event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=accepted_payload("cmd-1"), operation_id="a-different-id",
            )
        assert event_count(db) == 0

    def test_a_termination_without_an_acceptance_is_refused(self, db):
        with pytest.raises(Exception, match="never accepted"):
            writer.append_event(
                db, event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=terminated_payload(accepted_ref="b" * 64), operation_id="cmd-1",
            )
        assert event_count(db) == 0

    def test_exactly_one_termination_per_command(self, db):
        accepted = writer.append_event(
            db, event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=accepted_payload(), operation_id="cmd-1",
        )
        writer.append_event(
            db, event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=terminated_payload(accepted_ref=accepted.event_digest),
            operation_id="cmd-1",
        )
        with pytest.raises(Exception):
            writer.append_event(
                db, event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=terminated_payload(
                    accepted_ref=accepted.event_digest, outcome="REFUSED",
                    refusal_reason="late change of mind"),
                operation_id="cmd-1",
            )
        assert len(rows(db, "campaign_commands_terminated")) == 1

    def test_an_open_command_is_derived_by_anti_join(self, db):
        accepted = writer.append_event(
            db, event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=accepted_payload(), operation_id="cmd-1",
        )
        with cx.read_session(db) as conn:
            assert [r["command_id"] for r in
                    conn.execute("SELECT * FROM campaign_commands_open")] == ["cmd-1"]
        writer.append_event(
            db, event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=terminated_payload(accepted_ref=accepted.event_digest),
            operation_id="cmd-1",
        )
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_no_status_column_exists_to_disagree_with_the_events(self, db):
        with cx.read_session(db) as conn:
            for table in ("campaign_commands_accepted", "campaign_commands_terminated"):
                names = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                assert "status" not in names
                assert "state" not in names


class TestGroupWriter:
    def test_a_group_lands_every_event_in_one_transaction(self, db):
        result = writer.append_event_group(db, [
            entry(ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, operation_id="op-1"),
            entry(ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1,
                  operation_id="op-2"),
        ])
        assert result.inserted == 2
        assert event_count(db) == 2
        assert len(rows(db, "campaign_hypotheses")) == 1
        assert len(rows(db, "campaign_hypothesis_authorizations")) == 1

    def test_a_mis_ordered_group_is_refused_not_reordered(self, db):
        with pytest.raises(writer.WriterError, match="mis-ordered"):
            writer.append_event_group(db, [
                entry(ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1,
                      operation_id="op-2"),
                entry(ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, operation_id="op-1"),
            ])
        assert event_count(db) == 0

    def test_a_mis_ordered_command_pair_is_refused(self, db):
        with pytest.raises(writer.WriterError, match="mis-ordered"):
            writer.append_event_group(db, [
                entry(ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
                      terminated_payload(accepted_ref="b" * 64), operation_id="cmd-1"),
                entry(ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED, accepted_payload(),
                      operation_id="cmd-1"),
            ])
        assert event_count(db) == 0

    def test_a_mid_group_conflict_leaves_zero_rows(self, db):
        writer.append_event(
            db, event_class=ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=attsup.attempt(), operation_id="seed",
        )
        before = event_count(db)
        # Second causal attempt on the same hypothesis: the partial index refuses it, and
        # the column that would have landed first must not survive.
        with pytest.raises(writer.WriterError, match=writer.COMMAND_STALE):
            writer.append_event_group(db, [
                entry(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column(), operation_id="op-1"),
                entry(ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
                      attsup.attempt(run_event_id="0197c4c0-9a00-7e5c-a143-bd8f601c3e99"),
                      operation_id="op-2"),
            ])
        assert event_count(db) == before
        assert rows(db, "campaign_columns") == []

    def test_a_validation_fault_writes_nothing(self, db):
        broken = dict(prepsup.column())
        broken["opened_at"] = "2026-01-01T00:00:00Z"  # digest no longer reproduces
        with pytest.raises(Exception):
            writer.append_event_group(db, [
                entry(ev.CLASS_CAMPAIGN_CELL_SEALED, hysup.CELL, operation_id="op-1"),
                entry(ev.CLASS_CAMPAIGN_COLUMN_SEALED, broken, operation_id="op-2"),
            ])
        assert event_count(db) == 0

    def test_the_same_event_twice_in_one_group_is_refused(self, db):
        with pytest.raises(writer.WriterError, match="same event twice"):
            writer.append_event_group(db, [
                entry(ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, operation_id="op-1"),
                entry(ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, operation_id="op-1"),
            ])
        assert event_count(db) == 0

    def test_an_empty_group_is_refused(self, db):
        with pytest.raises(writer.WriterError, match="at least one event"):
            writer.append_event_group(db, [])

    def test_a_replayed_group_is_a_no_op(self, db):
        payload = [
            entry(ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, operation_id="op-1"),
            entry(ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1,
                  operation_id="op-2"),
        ]
        first = writer.append_event_group(db, payload)
        again = writer.append_event_group(db, payload)
        assert first.inserted == 2
        assert again.inserted == 0
        assert again.event_digests == first.event_digests
        assert event_count(db) == 2

    def test_append_event_is_the_single_event_special_case(self, db):
        result = writer.append_event(
            db, event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=prepsup.column(), operation_id="op-1",
        )
        assert result.inserted is True
        assert len(rows(db, "campaign_columns")) == 1


class TestNullRegression:
    """The AP-4 fold-in: a semantic explicit null is a value, not an absence."""

    def test_an_explicit_null_survives_seal_to_projection(self, db):
        record = prepsup.column()
        assert record["supersedes"] is None
        writer.append_event(
            db, event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY, payload=record, operation_id="op-1",
        )
        with cx.read_session(db) as conn:
            stored = conn.execute("SELECT payload FROM events").fetchone()["payload"]
        assert '"supersedes":null' in stored.replace(" ", "")
        assert rows(db, "campaign_columns")[0]["supersedes"] is None

    def test_an_omitted_field_and_an_explicit_null_are_different_facts(self):
        with_null = prepsup.column()
        omitted = {k: v for k, v in with_null.items() if k != "supersedes"}
        cls = ev.CLASS_CAMPAIGN_COLUMN_SEALED
        assert ev.canonical_payload_bytes(with_null, cls) != \
            ev.canonical_payload_bytes(omitted, cls)
        assert ev.compute_payload_digest(with_null, cls) != \
            ev.compute_payload_digest(omitted, cls)

    def test_nulls_stay_refused_for_every_non_campaign_class(self):
        assert ev.payload_admits_nulls(ev.CLASS_CAMPAIGN_COLUMN_SEALED) is True
        assert ev.payload_admits_nulls(ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED) is True
        for cls in (ev.CLASS_SOURCE_FACT_INGESTED, ev.CLASS_RUN_RECORDED,
                    ev.CLASS_INTERPRETATION_ADDED, ev.CLASS_SPECIFICATION_AUTHORIZED):
            assert ev.payload_admits_nulls(cls) is False
            with pytest.raises(ev.EventContractError, match="is null"):
                ev.validate_payload(cls, {"anything": None})
