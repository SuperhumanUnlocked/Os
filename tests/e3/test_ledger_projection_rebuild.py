# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Projection Rebuild Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerProjectionRebuildTests"
# FilePath: "tests/e3/test_ledger_projection_rebuild.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Rebuild parity over a multi-class ledger including supersessions, scratch isolation proven
#   by the live file digest, replay-time identity verification, and the version gate as the
#   rebuild path reaches it.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-projection-rebuild-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Parity is asserted against a rebuild of a ledger that actually contains every event class,
a supersession and both overlay kinds -- a projector that dropped a class would otherwise pass
by being uniformly empty on both sides.

The version gate lives in `projector` and is tested there; the one case here is the gate as the
rebuild path reaches it, which is a different call path through a different module.
"""

import pytest

from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projection_rebuild
from Gepetto.E3.llmac.ledger import projector

from . import ledger_test_support as lts


@pytest.fixture
def seeded(tmp_path):
    db = lts.ledger_db(tmp_path)
    lts.seed_multi_class_ledger(db)
    return db


class TestRebuildParity:
    def test_a_full_replay_reproduces_every_projection(self, seeded, tmp_path):
        report = projection_rebuild.rebuild(seeded, tmp_path / "scratch")
        assert report.parity_ok
        assert report.differences == ()
        assert report.event_count == 8

    def test_an_empty_ledger_rebuilds_to_an_empty_one(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        assert report.parity_ok
        assert report.event_count == 0

    def test_the_live_database_is_provably_untouched(self, seeded, tmp_path):
        report = projection_rebuild.rebuild(seeded, tmp_path / "scratch")
        assert report.source_untouched
        assert report.source_file_digest_before == report.source_file_digest_after

    def test_the_rebuild_lands_in_a_scratch_file_beside_the_live_one(self, seeded, tmp_path):
        report = projection_rebuild.rebuild(seeded, tmp_path / "scratch")
        assert report.scratch_path.name.endswith(cx.SCRATCH_SUFFIX)
        assert report.scratch_path != seeded
        assert report.scratch_path.is_file()

    def test_a_rebuild_never_reuses_an_existing_scratch_database(self, seeded, tmp_path):
        projection_rebuild.rebuild(seeded, tmp_path / "scratch")
        with pytest.raises(projector.ProjectorError, match="already exists"):
            projection_rebuild.rebuild(seeded, tmp_path / "scratch")

    def test_a_missing_ledger_is_a_clear_refusal(self, tmp_path):
        with pytest.raises(projector.ProjectorError, match="not found"):
            projection_rebuild.rebuild(tmp_path / "absent.db", tmp_path / "scratch")

    def test_parity_reports_an_injected_difference(self, seeded, tmp_path):
        report = projection_rebuild.rebuild(seeded, tmp_path / "scratch")
        with cx.rebuild_session(report.scratch_path) as conn:
            conn.execute("DELETE FROM devices")
        with cx.read_session(seeded) as source, cx.read_session(report.scratch_path) as target:
            differences = projection_rebuild.compare_tables(source, target)
        assert [d.table for d in differences] == ["devices"]
        assert differences[0].target_count == 0
        assert differences[0].only_in_source


class TestReplayVerifiesIdentity:
    def test_a_tampered_payload_stops_the_replay(self, seeded, tmp_path):
        with cx.migration_session(seeded) as conn:
            conn.execute(
                "UPDATE events SET payload = '{\"tampered\":true}' WHERE ledger_seq = 2"
            )
        with pytest.raises(ev.EventContractError, match="payload_digest"):
            projection_rebuild.rebuild(seeded, tmp_path / "scratch")

    def test_a_tampered_envelope_stops_the_replay(self, seeded, tmp_path):
        with cx.migration_session(seeded) as conn:
            conn.execute(
                "UPDATE events SET authority_ref = 'importer:other@9.9.9' "
                "WHERE event_class = 'SOURCE_FACT_INGESTED'"
            )
        with pytest.raises(ev.EventContractError, match="event_digest"):
            projection_rebuild.rebuild(seeded, tmp_path / "scratch")


class TestRebuildVersionGate:
    def test_a_version_mismatch_refuses_the_rebuild(self, seeded, tmp_path, monkeypatch):
        monkeypatch.setattr(projector, "PROJECTION_SCHEMA_VERSION", 99)
        with pytest.raises(projector.ProjectorError, match="projection_schema_version"):
            projection_rebuild.rebuild(seeded, tmp_path / "scratch")
