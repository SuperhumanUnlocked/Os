# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Record Projection Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerCampaignTests"
# FilePath: "tests/e3/test_ledger_campaign_projections.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Append-to-projection round trips for the seven sealed campaign record classes, every
#   uniqueness rule violated once, the handoff lineage with its anti-join head view, the
#   record_digest re-verification, and rebuild parity over a campaign-bearing ledger.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-campaign-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Records are built by the contract modules' own test-support builders, never by hand: a
projection test that hand-rolled a record would assert against a shape the contract does not
actually seal.

Uniqueness is asserted by violating it. Each rule gets a test that appends a second, genuinely
different record the index must refuse -- an index nothing tests against is an index that can
silently stop constraining.
"""

import pytest

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import window_handoff_v1 as wh
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projection_rebuild
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import writer

from . import campaign_cell_v1_test_support as cellsup
from . import campaign_preparation_v1_test_support as prepsup
from . import hypothesis_attempt_v1_test_support as attsup
from . import hypothesis_v1_test_support as hysup
from . import ledger_test_support as lts
from . import window_handoff_v1_test_support as whsup

DIGEST = cprep.RECORD_DIGEST_FIELD

RUN_A = "0197c4c0-3a00-7e5c-a143-bd8f601c3e77"
RUN_B = "0197c4c0-4b00-7f6d-b254-ce9f712d4f88"


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def seal(db, event_class, record, *, operation_id="op-1"):
    return writer.append_event(
        db,
        event_class=event_class,
        authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=record,
        operation_id=operation_id,
    )


def rows(db, table):
    with cx.read_session(db) as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY ledger_seq")]


SEVEN = (
    (ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column, "campaign_columns", "column_id"),
    (ev.CLASS_CANDIDATE_DECISION_SEALED, prepsup.candidate,
     "campaign_candidate_decisions", "candidate_decision_id"),
    (ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell, "campaign_cells", "cell_id"),
    (ev.CLASS_HYPOTHESIS_SEALED, lambda: hysup.H1, "campaign_hypotheses", "hypothesis_id"),
    (ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt, "campaign_attempts",
     "attempt_event_id"),
    (ev.CLASS_WINDOW_HANDOFF_SEALED, lambda: whsup.ROOT_A, "campaign_handoffs",
     "record_digest"),
)


class TestClassRegistration:
    def test_every_campaign_record_class_is_registered(self):
        # The set grows as records arrive; what must hold is that each one is an event class
        # and that the seven this file exercises are all in it.
        assert set(ev.CAMPAIGN_RECORD_CLASSES) <= set(ev.EVENT_CLASSES)
        assert {cls for cls, _b, _t, _k in SEVEN} <= set(ev.CAMPAIGN_RECORD_CLASSES)
        assert ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED in ev.CAMPAIGN_RECORD_CLASSES

    def test_every_one_requires_a_caller_supplied_operation_id(self):
        for cls in ev.CAMPAIGN_RECORD_CLASSES:
            assert cls in ev.OPERATION_ID_MANDATORY
            with pytest.raises(ev.EventContractError, match="requires a caller-supplied"):
                ev.validate_operation_id(cls, None)

    def test_the_envelope_authority_is_the_sealing_producer(self):
        for cls in ev.CAMPAIGN_RECORD_CLASSES:
            assert ev.AUTHORITY_MATRIX[cls] == (ev.SCHEME_IMPORTER,)
        assert ev.CAMPAIGN_SEAL_AUTHORITY == "importer:llmac-campaign-seal@1"
        ev.validate_authority_ref(
            ev.CLASS_CAMPAIGN_COLUMN_SEALED, ev.CAMPAIGN_SEAL_AUTHORITY
        )

    def test_an_operator_may_not_authorize_the_envelope(self):
        # The operator decided inside the record; restating it on the envelope would give
        # one fact two owners.
        for cls in ev.CAMPAIGN_RECORD_CLASSES:
            with pytest.raises(ev.EventContractError):
                ev.validate_authority_ref(cls, "operator:mirko")

    def test_no_reserved_projection_block_is_permitted(self):
        for cls in ev.CAMPAIGN_RECORD_CLASSES:
            assert ev.PERMITTED_BLOCKS[cls] == ()
            assert cls not in ev.REQUIRED_BLOCKS

    def test_a_campaign_event_cannot_reach_the_run_projection(self, db):
        with pytest.raises(ev.EventContractError, match="may not carry projection block"):
            seal(db, ev.CLASS_CAMPAIGN_COLUMN_SEALED,
                 {**prepsup.column(), ev.BLOCK_RUN: {"run_event_id": RUN_A}})

    def test_the_seven_tables_are_append_only_projections(self):
        for table in ("campaign_columns", "campaign_candidate_decisions", "campaign_cells",
                      "campaign_hypotheses", "campaign_hypothesis_authorizations",
                      "campaign_attempts", "campaign_handoffs"):
            assert table in cx.PROJECTION_TABLES
            assert table not in cx._MUTATE_ALLOWED[cx.MODE_APPEND]


class TestRoundTrip:
    @pytest.mark.parametrize("event_class,build,table,key", SEVEN)
    def test_a_sealed_record_projects_one_row(self, db, event_class, build, table, key):
        record = build()
        result = seal(db, event_class, record)
        assert result.inserted is True
        projected = rows(db, table)
        assert len(projected) == 1
        assert projected[0][key] == record[key]
        assert projected[0]["record_digest"] == record[DIGEST]
        assert projected[0]["origin_event_digest"] == result.event_digest
        assert projected[0]["ledger_seq"] == result.ledger_seq

    def test_an_authorization_projects_with_the_ordinal_of_its_hypothesis(self, db):
        seal(db, ev.CLASS_HYPOTHESIS_SEALED, hysup.H1)
        seal(db, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1, operation_id="op-2")
        row = rows(db, "campaign_hypothesis_authorizations")[0]
        assert row["hypothesis_id"] == hysup.H1["hypothesis_id"]
        assert row["ordinal"] == hysup.H1["ordinal"]

    def test_an_authorization_before_its_hypothesis_is_refused(self, db):
        with pytest.raises(Exception, match="has not recorded"):
            seal(db, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1)
        assert rows(db, "campaign_hypothesis_authorizations") == []

    def test_re_sealing_identical_content_is_an_event_layer_no_op(self, db):
        first = seal(db, ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell())
        again = seal(db, ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell())
        assert first.inserted is True and again.inserted is False
        assert len(rows(db, "campaign_cells")) == 1

    def test_the_f2_columns_land_as_schema_and_stay_empty(self, db):
        seal(db, ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell())
        seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt(), operation_id="op-2")
        f2 = ("comparability_key", "suite_version", "task_version", "sampling_metadata",
              "aggregation_rule")
        for table in ("campaign_cells", "campaign_attempts"):
            row = rows(db, table)[0]
            for name in f2:
                assert name in row, f"{table}.{name} missing"
                assert row[name] is None, f"{table}.{name} was invented"


class TestDigestReverification:
    def test_an_edited_record_is_refused(self, db):
        record = dict(cellsup.cell())
        record["verdict"] = "BLOCKED_PROFILE"
        with pytest.raises(Exception, match="does not reproduce"):
            seal(db, ev.CLASS_CAMPAIGN_CELL_SEALED, record)
        assert rows(db, "campaign_cells") == []

    def test_a_payload_without_a_record_digest_is_refused(self, db):
        record = {k: v for k, v in cellsup.cell().items() if k != DIGEST}
        with pytest.raises(Exception, match="carries no record_digest"):
            seal(db, ev.CLASS_CAMPAIGN_CELL_SEALED, record)

    def test_a_refusal_leaves_no_event_behind(self, db):
        record = dict(prepsup.column())
        record["opened_at"] = "2026-01-01T00:00:00Z"
        with pytest.raises(Exception):
            seal(db, ev.CLASS_CAMPAIGN_COLUMN_SEALED, record)
        with cx.read_session(db) as conn:
            assert conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"] == 0


class TestUniqueness:
    def test_two_divergent_readings_of_one_column_id_are_refused(self, db):
        seal(db, ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column())
        divergent = prepsup.column(opened_at="2026-07-31T08:00:00Z")
        assert divergent["column_id"] == prepsup.column()["column_id"]
        assert divergent[DIGEST] != prepsup.column()[DIGEST]
        with pytest.raises(Exception):
            seal(db, ev.CLASS_CAMPAIGN_COLUMN_SEALED, divergent, operation_id="op-2")
        assert len(rows(db, "campaign_columns")) == 1

    def test_one_authorization_per_hypothesis(self, db):
        seal(db, ev.CLASS_HYPOTHESIS_SEALED, hysup.H1)
        seal(db, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1, operation_id="a1")
        other = hysup.authorization(authorized_at="2026-07-28T09:00:00Z")
        assert other["hypothesis_id"] == attsup.AUTH_H1["hypothesis_id"]
        with pytest.raises(Exception):
            seal(db, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, other, operation_id="a2")
        assert len(rows(db, "campaign_hypothesis_authorizations")) == 1

    def test_one_run_may_not_be_two_attempts(self, db):
        seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt())
        second = attsup.attempt(occurred_at="2026-07-27T11:15:00Z")
        assert second["run_event_id"] == attsup.attempt()["run_event_id"]
        with pytest.raises(Exception):
            seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, second, operation_id="op-2")
        assert len(rows(db, "campaign_attempts")) == 1

    def test_a_second_causal_attempt_on_one_hypothesis_is_refused(self, db):
        seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt())
        again = attsup.attempt(run_event_id=RUN_A)
        assert again["disposition"] == ha.CAUSAL_ATTEMPT
        assert again["hypothesis_id"] == attsup.attempt()["hypothesis_id"]
        assert again["run_event_id"] != attsup.attempt()["run_event_id"]
        with pytest.raises(Exception):
            seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, again, operation_id="op-2")

    def test_blocked_attempts_do_not_consume_the_hypothesis(self, db):
        # A block terminates the run, not the hypothesis. The partial index must admit a
        # second blocked attempt while still refusing a second causal one.
        seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
             attsup.attempt(disposition=ha.BLOCKED_INFRASTRUCTURE, run_event_id=RUN_A))
        seal(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
             attsup.attempt(disposition=ha.BLOCKED_ENVIRONMENT, run_event_id=RUN_B),
             operation_id="op-2")
        projected = rows(db, "campaign_attempts")
        assert len(projected) == 2
        assert {r["disposition"] for r in projected} == {
            ha.BLOCKED_INFRASTRUCTURE, ha.BLOCKED_ENVIRONMENT
        }


class TestHandoffLineage:
    def root(self, db):
        seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.ROOT_A)

    def test_a_root_reading_projects_with_no_predecessor(self, db):
        self.root(db)
        row = rows(db, "campaign_handoffs")[0]
        assert row["predecessor_record_digest"] is None
        assert row["visit"] in wh.VISITS
        assert row["cell_id"] == whsup.ROOT_A["cell_id"]

    def test_a_successor_carries_the_edge_it_supersedes(self, db):
        self.root(db)
        seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.SUCCESSOR_A, operation_id="op-2")
        successor = rows(db, "campaign_handoffs")[1]
        assert successor["predecessor_record_digest"] == whsup.ROOT_A[DIGEST]

    def test_a_predecessor_this_ledger_does_not_hold_is_refused(self, db):
        with pytest.raises(Exception, match="does not hold"):
            seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.ORPHAN_A)
        assert rows(db, "campaign_handoffs") == []

    def test_a_predecessor_from_another_group_is_refused(self, db):
        self.root(db)
        seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.ROOT_B, operation_id="op-2")
        with pytest.raises(Exception, match="not of its own"):
            seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.CROSS_LINEAGE, operation_id="op-3")

    def test_a_fork_is_refused(self, db):
        self.root(db)
        seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.SUCCESSOR_A, operation_id="op-2")
        assert whsup.FORK_A["supersedes"] == whsup.SUCCESSOR_A["supersedes"]
        with pytest.raises(Exception):
            seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.FORK_A, operation_id="op-3")

    def test_a_second_root_in_one_group_is_refused(self, db):
        self.root(db)
        assert whsup.COMPETING_A["supersedes"] is None
        assert whsup.COMPETING_A["cell_id"] == whsup.ROOT_A["cell_id"]
        assert whsup.COMPETING_A["visit"] == whsup.ROOT_A["visit"]
        with pytest.raises(Exception):
            seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.COMPETING_A, operation_id="op-2")

    def test_the_head_is_the_reading_nothing_supersedes(self, db):
        chain = (whsup.ROOT_A, whsup.SUCCESSOR_A, whsup.SPENT_AFTER_SUCCESSOR) \
            if hasattr(whsup, "SPENT_AFTER_SUCCESSOR") else (whsup.ROOT_A, whsup.SUCCESSOR_A)
        for index, record in enumerate(chain):
            seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, record, operation_id=f"op-{index}")
        with cx.read_session(db) as conn:
            heads = [dict(r) for r in conn.execute("SELECT * FROM campaign_handoff_head")]
        assert len(heads) == 1
        assert heads[0]["record_digest"] == chain[-1][DIGEST]

    def test_the_head_of_two_groups_is_one_reading_each(self, db):
        for index, record in enumerate(
            (whsup.ROOT_A, whsup.SUCCESSOR_A, whsup.ROOT_B, whsup.SUCCESSOR_B)
        ):
            seal(db, ev.CLASS_WINDOW_HANDOFF_SEALED, record, operation_id=f"op-{index}")
        with cx.read_session(db) as conn:
            heads = {
                (r["cell_id"], r["visit"]): r["record_digest"]
                for r in conn.execute("SELECT * FROM campaign_handoff_head")
            }
        assert len(heads) == 2
        assert heads[(whsup.ROOT_A["cell_id"], whsup.ROOT_A["visit"])] == whsup.SUCCESSOR_A[DIGEST]
        assert heads[(whsup.ROOT_B["cell_id"], whsup.ROOT_B["visit"])] == whsup.SUCCESSOR_B[DIGEST]


class TestRebuildParity:
    def campaign_ledger(self, db):
        """One of everything, in an order the projection-time checks accept."""
        plan = (
            (ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column()),
            (ev.CLASS_CANDIDATE_DECISION_SEALED, prepsup.candidate()),
            (ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell()),
            (ev.CLASS_HYPOTHESIS_SEALED, hysup.H1),
            (ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1),
            (ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt()),
            (ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.ROOT_A),
            (ev.CLASS_WINDOW_HANDOFF_SEALED, whsup.SUCCESSOR_A),
        )
        for index, (event_class, record) in enumerate(plan):
            seal(db, event_class, record, operation_id=f"op-{index}")
        return db

    def test_a_replay_reproduces_every_campaign_row(self, tmp_path, db):
        self.campaign_ledger(db)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        assert report.parity_ok
        assert report.differences == ()
        assert report.source_untouched

    def test_the_replay_carries_the_new_projection_version(self, tmp_path, db):
        self.campaign_ledger(db)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        # The number moves with every projection change; what must hold is that the
        # replayed database and the code that replayed it agree on it.
        assert report.projection_schema_version == projector.PROJECTION_SCHEMA_VERSION
        with cx.read_session(report.scratch_path) as conn:
            stored = conn.execute(
                "SELECT value FROM ledger_meta WHERE key = ?",
                (projector.META_KEY_PROJECTION_VERSION,),
            ).fetchone()["value"]
        assert int(stored) == projector.PROJECTION_SCHEMA_VERSION

    def test_the_replay_lands_every_campaign_row_in_the_scratch_database(self, tmp_path, db):
        self.campaign_ledger(db)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        with cx.read_session(report.scratch_path) as conn:
            counts = {
                table: conn.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]
                for table in ("campaign_columns", "campaign_candidate_decisions",
                              "campaign_cells", "campaign_hypotheses",
                              "campaign_hypothesis_authorizations", "campaign_attempts",
                              "campaign_handoffs")
            }
        assert counts == {
            "campaign_columns": 1, "campaign_candidate_decisions": 1, "campaign_cells": 1,
            "campaign_hypotheses": 1, "campaign_hypothesis_authorizations": 1,
            "campaign_attempts": 1, "campaign_handoffs": 2,
        }

    def test_an_injected_campaign_difference_breaks_parity(self, tmp_path, db):
        self.campaign_ledger(db)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        assert report.parity_ok
        with cx.migration_session(db) as conn:
            conn.execute("UPDATE campaign_cells SET verdict = 'TAMPERED'")
        again = projection_rebuild.rebuild(db, tmp_path / "scratch2")
        assert not again.parity_ok
        assert "campaign_cells" in {d.table for d in again.differences}
