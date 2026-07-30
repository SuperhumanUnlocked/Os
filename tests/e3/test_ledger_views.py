# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Effective-View Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerViewTests"
# FilePath: "tests/e3/test_ledger_views.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   What holds now: supersession chains, restatement without supersession, superseded rows
#   staying readable, overlays that add rather than replace, and the ledger head the backup
#   watermark will read.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-view-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Every assertion here is about a reading, never about a row count alone: a view that returned
the right number of wrong rows would pass a count and fail a reader.
"""

import pytest

from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts


@pytest.fixture
def seeded(tmp_path):
    db = lts.ledger_db(tmp_path)
    return db, lts.seed_multi_class_ledger(db)


class TestSupersessionChains:
    def test_the_last_link_of_a_chain_is_the_effective_reading(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        run_id = lts.new_run_id()
        states = ("PLANNED", "RUNNING", "COMPLETED")
        previous = None
        for index, state in enumerate(states):
            result = lts.append(
                db,
                ev.CLASS_RUN_RECORDED,
                lts.run_payload(run_id, run_state=state, run_validity=None),
                supersedes_event_ref=previous,
                stamp=f"2026-07-30T1{index}:00:00+00:00",
            )
            previous = result.event_digest
        with views.open_ledger(db) as conn:
            assert views.effective_run(conn, run_id)["run_state"] == "COMPLETED"
            assert len(views.effective_events(conn)) == 1
            assert len(views.superseded_events(conn)) == 2

    def test_a_superseded_reading_stays_readable(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        run_id = lts.new_run_id()
        first = lts.append(
            db,
            ev.CLASS_RUN_RECORDED,
            lts.run_payload(run_id, run_state="RUNNING", run_validity=None),
        )
        lts.append(
            db,
            ev.CLASS_RUN_RECORDED,
            lts.run_payload(run_id),
            supersedes_event_ref=first.event_digest,
            stamp="2026-07-30T11:00:00+00:00",
        )
        with views.open_ledger(db) as conn:
            assert views.is_superseded(conn, first.event_digest) is True
            assert views.event_by_digest(conn, first.event_digest) is not None
            history = conn.execute(
                "SELECT run_state FROM runs ORDER BY ledger_seq"
            ).fetchall()
        assert [row["run_state"] for row in history] == ["RUNNING", "COMPLETED"]

    def test_a_restatement_without_supersession_still_wins_by_sequence(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        run_id = lts.new_run_id()
        lts.append(
            db,
            ev.CLASS_RUN_RECORDED,
            lts.run_payload(run_id, run_state="RUNNING", run_validity=None),
        )
        lts.append(
            db, ev.CLASS_RUN_RECORDED, lts.run_payload(run_id), stamp="2026-07-30T11:00:00+00:00"
        )
        with views.open_ledger(db) as conn:
            assert views.effective_run(conn, run_id)["run_state"] == "COMPLETED"
            assert len(views.effective_events(conn)) == 2

    def test_a_correction_supersedes_only_the_key_it_corrects(self, seeded):
        db, seed = seeded
        with views.open_ledger(db) as conn:
            observations = {
                row["observation_key"]: views.decode_observation(row)
                for row in views.effective_observations(conn, seed["run_id"])
            }
        assert observations["tokens_per_second"] == 39.0
        assert observations["fc_verdict"] == "PASS"
        assert observations["context_cap_respected"] is True


class TestOverlays:
    def test_overlays_of_different_kinds_on_one_target_all_stand(self, seeded):
        db, seed = seeded
        with views.open_ledger(db) as conn:
            kinds = {
                row["overlay_kind"]
                for row in views.effective_overlays(
                    conn, target_kind="RUN", target_ref=seed["run_id"]
                )
            }
        assert kinds == {ev.OVERLAY_RECLASSIFICATION, ev.OVERLAY_IDENTITY_MIGRATION}

    def test_a_later_overlay_of_the_same_kind_replaces_the_earlier_one(self, seeded):
        db, seed = seeded
        lts.append(
            db,
            ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            lts.overlay_payload(seed["run_id"], new_reading={"run_validity": "ABORTED"}),
            operation_id="recl-0002",
            stamp="2026-07-30T12:00:00+00:00",
        )
        with views.open_ledger(db) as conn:
            rows = views.effective_overlays(
                conn, target_ref=seed["run_id"], overlay_kind=ev.OVERLAY_RECLASSIFICATION
            )
        assert len(rows) == 1
        assert rows[0]["new_reading"] == '{"run_validity":"ABORTED"}'

    def test_an_identity_migration_does_not_supersede_the_run_it_reinterprets(self, seeded):
        db, seed = seeded
        with views.open_ledger(db) as conn:
            run = views.effective_run(conn, seed["run_id"])
            migration = views.effective_overlays(
                conn, target_ref=seed["run_id"], overlay_kind=ev.OVERLAY_IDENTITY_MIGRATION
            )
            assert (
                views.is_superseded(conn, seed["run_completed"].event_digest) is False
            )
        assert run["origin_event_digest"] == seed["run_completed"].event_digest
        assert lts.SUBJECT_B in migration[0]["new_reading"]

    def test_a_retention_overlay_targets_an_artifact_not_a_run(self, seeded):
        db, _ = seeded
        with views.open_ledger(db) as conn:
            rows = views.effective_overlays(conn, overlay_kind=ev.OVERLAY_RETENTION)
        assert [row["target_kind"] for row in rows] == ["ARTIFACT"]


class TestDispositionReads:
    def test_only_sealed_records_are_evidence_eligible(self, seeded):
        db, _ = seeded
        with views.open_ledger(db) as conn:
            eligible = views.effective_source_artifacts(conn, evidence_eligible=True)
            quarantined = views.effective_source_artifacts(
                conn, provenance_status=ev.PROVENANCE_UNMANIFESTED
            )
        assert [row["provenance_status"] for row in eligible] == [ev.PROVENANCE_SEALED]
        assert [row["ingest_disposition"] for row in quarantined] == [
            ev.DISPOSITION_REGISTER_ONLY
        ]
        assert quarantined[0]["evidence_eligible"] == 0

    def test_a_quarantined_sidecar_is_still_accounted_for(self, seeded):
        db, _ = seeded
        with views.open_ledger(db) as conn:
            everything = views.effective_source_artifacts(conn)
        assert len(everything) == 2


class TestReadApi:
    def test_the_head_of_an_empty_ledger_is_empty(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with views.open_ledger(db) as conn:
            head = views.ledger_head(conn)
        assert head.is_empty
        assert head.ledger_seq == 0
        assert head.head_event_digest is None

    def test_the_head_counts_superseded_events_too(self, seeded):
        db, seed = seeded
        with views.open_ledger(db) as conn:
            head = views.ledger_head(conn)
        assert head.event_count == 10
        assert head.ledger_seq == 10
        assert head.head_event_digest == seed["retention"].event_digest

    def test_listings_are_ordered_and_return_plain_dicts(self, seeded):
        db, _ = seeded
        with views.open_ledger(db) as conn:
            sequences = [row["ledger_seq"] for row in views.effective_events(conn)]
            subjects = views.effective_subjects(conn)
            devices = views.effective_devices(conn)
        assert sequences == sorted(sequences)
        assert all(type(row) is dict for row in subjects + devices)
        assert [row["device_id"] for row in devices] == [lts.DEVICE_ID]

    def test_filters_narrow_without_changing_the_reading(self, seeded):
        db, seed = seeded
        with views.open_ledger(db) as conn:
            by_campaign = views.effective_runs(conn, campaign_id=lts.CAMPAIGN_A)
            by_class = views.effective_events(conn, event_class=ev.CLASS_RUN_RECORDED)
            campaigns = views.effective_campaigns(conn, subject_id=lts.SUBJECT_A)
        assert [row["run_event_id"] for row in by_campaign] == [seed["run_id"]]
        assert len(by_class) == 2
        assert [row["campaign_id"] for row in campaigns] == [lts.CAMPAIGN_A]

    def test_an_unknown_identity_reads_as_absent(self, seeded):
        db, _ = seeded
        with views.open_ledger(db) as conn:
            assert views.effective_run(conn, lts.new_run_id()) is None
            assert views.effective_subject(conn, "9" * 64) is None
            assert views.effective_device(conn, "no-such-device") is None
            assert views.effective_campaign(conn, "9" * 64) is None
            assert views.event_by_digest(conn, "9" * 64) is None

    def test_observation_values_round_trip_through_their_kinds(self, seeded):
        db, seed = seeded
        with views.open_ledger(db) as conn:
            decoded = {
                row["observation_key"]: views.decode_observation(row)
                for row in views.effective_observations(conn, seed["other_run_id"])
            }
        assert decoded["prompt_tokens"] == 1024
        assert decoded["parser_detail"] == {"backend": "hermes", "hits": 3}
        assert decoded["context_cap_respected"] is True
        assert decoded["tokens_per_second"] == 41.5

    def test_a_subject_snapshot_reads_back_by_subject(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        payload = lts.run_payload(lts.new_run_id())
        payload["subject_snapshot"] = {
            "subject_id": lts.SUBJECT_A,
            "snapshot": {"memory_gib": 128},
            "captured_at": "2026-07-30T09:00:00+00:00",
        }
        lts.append(db, ev.CLASS_RUN_RECORDED, payload)
        with views.open_ledger(db) as conn:
            snapshot = views.effective_subject_snapshot(conn, lts.SUBJECT_A)
        assert snapshot["snapshot"] == '{"memory_gib":128}'


class TestViewInventory:
    def test_every_authoritative_table_has_an_effective_view(self, seeded):
        db, _ = seeded
        with cx.read_session(db) as conn:
            present = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'view'"
                )
            }
        # Subset, not equality: later migrations add read views of their own (the catalog
        # is one), and the claim here is about the authoritative tables having theirs.
        assert set(views.EFFECTIVE_VIEWS) <= present
        assert len(views.EFFECTIVE_VIEWS) == len(cx.AUTHORITATIVE_TABLES)
        for table in cx.AUTHORITATIVE_TABLES:
            assert f"{table}{views.VIEW_SUFFIX}" in present

    def test_the_read_api_never_opens_a_writable_connection(self, seeded):
        db, _ = seeded
        with views.open_ledger(db) as conn:
            with pytest.raises(Exception, match="not authorized"):
                conn.execute("DELETE FROM runs")
