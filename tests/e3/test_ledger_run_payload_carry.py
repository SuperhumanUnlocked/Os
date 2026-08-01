# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Run Payload Carry Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerRunPayloadCarryTests"
# FilePath: "tests/e3/test_ledger_run_payload_carry.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The five manifest fields RUN_RECORDED now carries, proven lossless from manifest through
#   append and replay against the real S1 fixture manifests, and the conformance check tying
#   admitted run keys to what the row builder emits plus what is declared unprojected.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-run-payload-carry-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Losslessness is the claim, so the fixtures decide it: all three real S1 manifests are PRP
runs carrying null for three of the five, which is the path a non-null-only test would miss.
The QUALIFICATION side is exercised separately because no real bundle covers it yet.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac.ledger import bundles as bnd
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projection_rebuild
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import writer

from . import ledger_test_support as lts

BUNDLES = pathlib.Path(__file__).parent / "fixtures" / "s1_bundles"
REAL_RUNS = ("019f8194", "019f8a17", "019f8b04")
CARRIED = ("layer", "qualification_layer", "qualification_id",
           "task_reference", "judged_results")


def _manifest(name):
    return json.loads((BUNDLES / name / "manifest.json").read_text(encoding="utf-8"))


def _append(db, event):
    """The production append path, driven with the event `build_run_event` produced."""
    return writer.append_event(
        db,
        event_class=event.event_class,
        authority_ref=event.authority_ref,
        payload=event.payload,
        recorded_at="2026-08-01T00:00:00+00:00",
    )


def _facts(manifest, name):
    return bnd.BundleFacts(
        path=BUNDLES / name,
        ref=f"s1/{name}",
        state_dir="completed",
        classification="FINALIZED",
        subject_id="b" * 64,
        legacy_campaign_ref="bl-052-w5",
        run_event_id=manifest["run_event_id"],
        manifest=manifest,
    )


class TestConformance:
    """_RUN_KEYS, what _run_row emits, and NON_PROJECTED_RUN_FIELDS are three independently
    written things; this is the only place they are compared."""

    def _emitted(self):
        # Derived from a real call, never a hand-written list.
        row = projector._run_row(
            {"run_event_id": "019f8194-0000-7000-8000-000000000000",
             "run_state": "COMPLETED"}
        )
        return set(row)

    def test_every_admitted_run_key_is_projected_or_declared_unprojected(self):
        assert set(projector._RUN_KEYS) == self._emitted() | projector.NON_PROJECTED_RUN_FIELDS

    def test_the_two_halves_do_not_overlap(self):
        assert self._emitted() & projector.NON_PROJECTED_RUN_FIELDS == set()

    def test_the_five_carried_fields_are_exactly_the_unprojected_ones(self):
        assert projector.NON_PROJECTED_RUN_FIELDS == set(CARRIED)

    def test_no_carried_field_reaches_a_row(self):
        manifest = _manifest("019f8194")
        manifest.update(qualification_layer="L1", qualification_id="q" * 64,
                        run_kind="QUALIFICATION", layer="L1")
        block = bnd._run_block(_facts(manifest, "019f8194"))
        for field in CARRIED:
            assert field in block
        assert set(projector._run_row(block)) & projector.NON_PROJECTED_RUN_FIELDS == set()


class TestRoundTrip:
    @pytest.mark.parametrize("name", REAL_RUNS)
    def test_the_five_survive_append_and_replay(self, name, tmp_path):
        manifest = _manifest(name)
        event = bnd.build_run_event(_facts(manifest, name))
        db = lts.ledger_db(tmp_path / name)
        _append(db, event)

        with cx.read_session(db) as conn:
            stored = list(projection_rebuild.iter_stored_events(conn))
        assert len(stored) == 1
        replayed = stored[0].payload["run"]

        for field in CARRIED:
            assert replayed.get(field) == manifest.get(field), field
        # The PRP path: three of the five are null in every real bundle, and null and absent
        # are one fact here -- RUN_RECORDED refuses a serialized null.
        for field in ("layer", "qualification_layer", "qualification_id"):
            assert manifest[field] is None
            assert field not in replayed

    @pytest.mark.parametrize("name", REAL_RUNS)
    def test_a_mapping_field_survives_byte_equal(self, name, tmp_path):
        manifest = _manifest(name)
        event = bnd.build_run_event(_facts(manifest, name))
        db = lts.ledger_db(tmp_path / name)
        _append(db, event)
        with cx.read_session(db) as conn:
            stored = list(projection_rebuild.iter_stored_events(conn))
        run = stored[0].payload["run"]
        assert run["task_reference"] == manifest["task_reference"]
        assert run["judged_results"] == manifest["judged_results"]
        # An empty mapping is a value, not an absence: it says judged, no results.
        assert "judged_results" in run

    def test_the_qualification_side_survives_too(self, tmp_path):
        manifest = _manifest("019f8194")
        manifest.update(run_kind="QUALIFICATION", qualification_layer="L2",
                        qualification_id="q" * 64, layer="L2",
                        judged_results={"probe-1": {"verdict": "PASS"}})
        event = bnd.build_run_event(_facts(manifest, "019f8194"))
        db = lts.ledger_db(tmp_path)
        _append(db, event)
        with cx.read_session(db) as conn:
            stored = list(projection_rebuild.iter_stored_events(conn))
        run = stored[0].payload["run"]
        for field in CARRIED:
            assert run[field] == manifest[field], field

    def test_a_rebuild_reproduces_the_payload(self, tmp_path):
        manifest = _manifest("019f8b04")
        event = bnd.build_run_event(_facts(manifest, "019f8b04"))
        db = lts.ledger_db(tmp_path)
        _append(db, event)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        assert report.parity_ok
        with cx.read_session(report.scratch_path) as conn:
            rebuilt = list(projection_rebuild.iter_stored_events(conn))[0].payload["run"]
        for field in CARRIED:
            assert rebuilt.get(field) == manifest.get(field), field


class TestSemantics:
    def test_a_prp_run_may_not_carry_a_qualification_id(self, tmp_path):
        manifest = _manifest("019f8194")
        manifest["qualification_id"] = "q" * 64
        with pytest.raises(bnd.BundleIngestError, match="PRP runs carry no qualification_id"):
            bnd._run_block(_facts(manifest, "019f8194"))

    def test_the_layer_rule_is_the_manifest_module_s(self, tmp_path):
        manifest = _manifest("019f8194")
        manifest["qualification_layer"] = "L1"
        with pytest.raises(Exception, match="PRP runs carry no qualification_layer"):
            bnd._run_block(_facts(manifest, "019f8194"))

    @pytest.mark.parametrize("field", ("task_reference", "judged_results"))
    def test_a_non_mapping_is_refused(self, field):
        manifest = _manifest("019f8194")
        manifest[field] = ["not", "a", "mapping"]
        with pytest.raises(bnd.BundleIngestError, match=f"{field} must be a mapping"):
            bnd._run_block(_facts(manifest, "019f8194"))

    def test_a_qualification_run_needs_no_qualification_id(self):
        manifest = _manifest("019f8194")
        manifest.update(run_kind="QUALIFICATION", qualification_layer="L0",
                        qualification_id=None)
        block = bnd._run_block(_facts(manifest, "019f8194"))
        assert "qualification_id" not in block


class TestNoProjection:
    def test_the_runs_table_gained_no_column(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with cx.read_session(db) as conn:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
        assert columns & projector.NON_PROJECTED_RUN_FIELDS == set()

    def test_an_ingested_run_writes_no_carried_value_anywhere(self, tmp_path):
        manifest = _manifest("019f8194")
        manifest.update(run_kind="QUALIFICATION", qualification_layer="L3",
                        qualification_id="q" * 64, layer="L3")
        event = bnd.build_run_event(_facts(manifest, "019f8194"))
        db = lts.ledger_db(tmp_path)
        _append(db, event)
        with cx.read_session(db) as conn:
            row = conn.execute("SELECT * FROM runs").fetchone()
            assert row is not None
            assert set(row.keys()) & projector.NON_PROJECTED_RUN_FIELDS == set()
