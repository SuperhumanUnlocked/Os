# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Projector Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerProjectorTests"
# FilePath: "tests/e3/test_ledger_projector.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Rebuild parity over a multi-class ledger including supersessions, scratch isolation proven
#   by the live file digest, the projection-version gate, replay-time identity verification,
#   and the block-level refusals the row mapping owns.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-projector-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Parity is asserted against a rebuild of a ledger that actually contains every event class,
a supersession and both overlay kinds -- a projector that dropped a class would otherwise pass
by being uniformly empty on both sides.
"""

import pytest

from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import writer

from . import ledger_test_support as lts


@pytest.fixture
def seeded(tmp_path):
    db = lts.ledger_db(tmp_path)
    lts.seed_multi_class_ledger(db)
    return db


class TestRebuildParity:
    def test_a_full_replay_reproduces_every_projection(self, seeded, tmp_path):
        report = projector.rebuild(seeded, tmp_path / "scratch")
        assert report.parity_ok
        assert report.differences == ()
        assert report.event_count == 10

    def test_an_empty_ledger_rebuilds_to_an_empty_one(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        report = projector.rebuild(db, tmp_path / "scratch")
        assert report.parity_ok
        assert report.event_count == 0

    def test_the_live_database_is_provably_untouched(self, seeded, tmp_path):
        report = projector.rebuild(seeded, tmp_path / "scratch")
        assert report.source_untouched
        assert report.source_file_digest_before == report.source_file_digest_after

    def test_the_rebuild_lands_in_a_scratch_file_beside_the_live_one(self, seeded, tmp_path):
        report = projector.rebuild(seeded, tmp_path / "scratch")
        assert report.scratch_path.name.endswith(cx.SCRATCH_SUFFIX)
        assert report.scratch_path != seeded
        assert report.scratch_path.is_file()

    def test_a_rebuild_never_reuses_an_existing_scratch_database(self, seeded, tmp_path):
        projector.rebuild(seeded, tmp_path / "scratch")
        with pytest.raises(projector.ProjectorError, match="already exists"):
            projector.rebuild(seeded, tmp_path / "scratch")

    def test_a_missing_ledger_is_a_clear_refusal(self, tmp_path):
        with pytest.raises(projector.ProjectorError, match="not found"):
            projector.rebuild(tmp_path / "absent.db", tmp_path / "scratch")

    def test_parity_reports_an_injected_difference(self, seeded, tmp_path):
        report = projector.rebuild(seeded, tmp_path / "scratch")
        with cx.rebuild_session(report.scratch_path) as conn:
            conn.execute("DELETE FROM devices")
        with cx.read_session(seeded) as source, cx.read_session(report.scratch_path) as target:
            differences = projector.compare_tables(source, target)
        assert [d.table for d in differences] == ["devices"]
        assert differences[0].target_count == 0
        assert differences[0].only_in_source


class TestProjectionVersionGate:
    def test_a_version_mismatch_refuses_the_write_path(self, tmp_path, monkeypatch):
        db = lts.ledger_db(tmp_path)
        monkeypatch.setattr(projector, "PROJECTION_SCHEMA_VERSION", 99)
        with pytest.raises(projector.ProjectorError, match="migration plus a full rebuild"):
            lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, lts.source_fact_payload())

    def test_a_version_mismatch_refuses_the_rebuild(self, seeded, tmp_path, monkeypatch):
        monkeypatch.setattr(projector, "PROJECTION_SCHEMA_VERSION", 99)
        with pytest.raises(projector.ProjectorError, match="projection_schema_version"):
            projector.rebuild(seeded, tmp_path / "scratch")

    def test_an_unmigrated_database_is_named_as_such(self, tmp_path):
        empty = tmp_path / "empty.db"
        empty.write_bytes(b"")
        with cx.append_session(empty) as conn:
            with pytest.raises(projector.ProjectorError, match="not initialized"):
                projector.require_projection_version(conn)

    def test_the_version_the_database_carries_is_the_one_this_code_is(self, seeded):
        with cx.read_session(seeded) as conn:
            assert (
                projector.require_projection_version(conn)
                == projector.PROJECTION_SCHEMA_VERSION
            )


class TestReplayVerifiesIdentity:
    def test_a_tampered_payload_stops_the_replay(self, seeded, tmp_path):
        with cx.migration_session(seeded) as conn:
            conn.execute(
                "UPDATE events SET payload = '{\"tampered\":true}' WHERE ledger_seq = 2"
            )
        with pytest.raises(ev.EventContractError, match="payload_digest"):
            projector.rebuild(seeded, tmp_path / "scratch")

    def test_a_tampered_envelope_stops_the_replay(self, seeded, tmp_path):
        with cx.migration_session(seeded) as conn:
            conn.execute(
                "UPDATE events SET authority_ref = 'importer:other@9.9.9' "
                "WHERE event_class = 'SOURCE_FACT_INGESTED'"
            )
        with pytest.raises(ev.EventContractError, match="event_digest"):
            projector.rebuild(seeded, tmp_path / "scratch")


class TestRowMapping:
    def _event(self, event_class, payload, **kwargs):
        kwargs.setdefault("authority_ref", lts.AUTHORITY_BY_CLASS[event_class])
        if event_class in ev.OPERATION_ID_MANDATORY:
            kwargs.setdefault("operation_id", "op-1")
        return ev.build_event(event_class=event_class, payload=payload, **kwargs)

    def test_projection_is_deterministic_in_the_event_alone(self):
        event = self._event(ev.CLASS_RUN_RECORDED, lts.run_payload(lts.new_run_id()))
        assert projector.project_event(event, 7) == projector.project_event(event, 7)

    def test_every_row_binds_its_origin_event_and_sequence(self):
        event = self._event(ev.CLASS_RUN_RECORDED, lts.run_payload(lts.new_run_id()))
        rows = projector.project_event(event, 7)
        for table_rows in rows.values():
            for row in table_rows:
                assert row["origin_event_digest"] == event.event_digest
                assert row["ledger_seq"] == 7

    def test_an_unknown_key_in_a_reserved_block_is_refused(self):
        payload = lts.run_payload(lts.new_run_id())
        payload["run"]["run_stat"] = "COMPLETED"
        event = self._event(ev.CLASS_RUN_RECORDED, payload)
        with pytest.raises(projector.ProjectorError, match="unknown key"):
            projector.project_event(event, 1)

    def test_observation_kinds_are_derived_from_the_value(self):
        run_id = lts.new_run_id()
        event = self._event(ev.CLASS_RUN_RECORDED, lts.run_payload(run_id))
        rows = {
            row["observation_key"]: row
            for row in projector.project_event(event, 1)["run_observations"]
        }
        assert rows["tokens_per_second"]["value_kind"] == ev.VALUE_KIND_REAL
        assert rows["tokens_per_second"]["value_num"] == 41.5
        assert rows["fc_verdict"]["value_kind"] == ev.VALUE_KIND_TEXT
        assert rows["fc_verdict"]["value_num"] is None
        assert rows["context_cap_respected"]["value_kind"] == ev.VALUE_KIND_BOOLEAN
        assert rows["prompt_tokens"]["value_kind"] == ev.VALUE_KIND_INTEGER
        assert rows["parser_detail"]["value_kind"] == ev.VALUE_KIND_JSON

    def test_a_repeated_observation_key_within_one_event_is_refused(self):
        payload = lts.run_payload(lts.new_run_id(), with_observations=False)
        payload["observations"] = [
            {"observation_key": "same", "value": 1},
            {"observation_key": "same", "value": 2},
        ]
        with pytest.raises(projector.ProjectorError, match="repeats observation_key"):
            projector.project_event(self._event(ev.CLASS_RUN_RECORDED, payload), 1)

    def test_a_repeated_artifact_ref_within_one_event_is_refused(self):
        payload = lts.source_fact_payload()
        payload["source_artifacts"].append(dict(payload["source_artifacts"][0]))
        with pytest.raises(projector.ProjectorError, match="repeats artifact_ref"):
            projector.project_event(
                self._event(ev.CLASS_SOURCE_FACT_INGESTED, payload), 1
            )

    def test_a_registration_can_never_be_marked_evidence(self):
        payload = lts.source_fact_payload(
            provenance=ev.PROVENANCE_RAW_REGISTERED,
            eligible=True,
            disposition=ev.DISPOSITION_REGISTER_ONLY,
        )
        with pytest.raises(projector.ProjectorError, match="a registration is not evidence"):
            projector.project_event(
                self._event(ev.CLASS_SOURCE_FACT_INGESTED, payload), 1
            )

    def test_the_run_state_vocabulary_has_one_owner(self):
        from Gepetto.E3.llmac.manifest import RUN_STATES

        assert ev.RUN_STATE_VOCABULARY is RUN_STATES
        payload = lts.run_payload(lts.new_run_id(), run_state="NEARLY_DONE")
        with pytest.raises(projector.ProjectorError, match="run_state"):
            projector.project_event(self._event(ev.CLASS_RUN_RECORDED, payload), 1)

    def test_an_overlay_kind_must_fit_its_event_class(self):
        payload = lts.overlay_payload(lts.new_run_id(), overlay_kind=ev.OVERLAY_RETENTION)
        with pytest.raises(projector.ProjectorError, match="not an overlay"):
            projector.project_event(
                self._event(ev.CLASS_RECLASSIFICATION_AUTHORIZED, payload), 1
            )

    def test_an_omitted_overlay_kind_comes_from_the_class(self):
        payload = lts.overlay_payload(lts.new_run_id())
        rows = projector.project_event(
            self._event(ev.CLASS_INTERPRETATION_ADDED, payload), 1
        )
        assert rows["overlay_records"][0]["overlay_kind"] == ev.OVERLAY_IDENTITY_MIGRATION

    def test_a_snapshot_digest_is_derived_never_supplied(self):
        payload = lts.run_payload(lts.new_run_id())
        payload["subject_snapshot"] = {
            "subject_id": lts.SUBJECT_A,
            "snapshot": {"memory_gib": 128},
        }
        rows = projector.project_event(self._event(ev.CLASS_RUN_RECORDED, payload), 1)
        row = rows["subject_snapshots"][0]
        assert len(row["snapshot_digest"]) == 64
        assert row["snapshot"] == '{"memory_gib":128}'

    def test_a_correction_attaches_to_the_run_it_names(self):
        run_id = lts.new_run_id()
        event = self._event(ev.CLASS_EXTRACTION_CORRECTED, lts.correction_payload(run_id))
        rows = projector.project_event(event, 3)
        assert rows["run_observations"][0]["run_event_id"] == run_id

    def test_a_correction_with_no_run_to_attach_to_is_refused(self):
        payload = {"observations": [{"observation_key": "k", "value": 1}]}
        with pytest.raises(projector.ProjectorError, match="needs a run to attach to"):
            projector.project_event(
                self._event(ev.CLASS_EXTRACTION_CORRECTED, payload), 1
            )

    def test_an_unknown_projection_table_is_refused(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with cx.append_session(db) as conn:
            with pytest.raises(projector.ProjectorError, match="no such projection table"):
                projector.insert_projections(conn, {"invented": [{}]})

    def test_the_projector_reads_the_authorizer_table_list(self):
        assert projector.PROJECTION_TABLES is cx.PROJECTION_TABLES
        assert projector.AUTHORITATIVE_TABLES is cx.AUTHORITATIVE_TABLES


class TestWriterReporting:
    def test_the_append_reports_what_it_wrote(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        result = lts.append(db, ev.CLASS_RUN_RECORDED, lts.run_payload(lts.new_run_id()))
        assert result.inserted is True
        assert result.ledger_seq == 1
        assert result.projection_rows == {
            "subjects": 1,
            "campaigns": 1,
            "runs": 1,
            "run_observations": 5,
            "devices": 1,
        }

    def test_a_blank_recording_stamp_is_refused(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with pytest.raises(writer.WriterError, match="recorded_at"):
            lts.append(
                db, ev.CLASS_SOURCE_FACT_INGESTED, lts.source_fact_payload(), stamp=""
            )
