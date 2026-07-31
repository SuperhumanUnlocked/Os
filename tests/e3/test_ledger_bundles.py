# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Gate-Bundle Ingestion Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerBundleTests"
# FilePath: "tests/e3/test_ledger_bundles.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Bundle mapping across completed/aborted/INVALID, the descriptor-absence rule, the
#   pre-campaign legacy marker, the legacy authority scope-lock, overlay scope (a verdict is
#   reinterpreted, never replaced), identity resolution, deferred entries, idempotence, and
#   the effective-verdict parity.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-bundle-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Parity is the point of this estate: the ledger must reproduce what the file store already
says, so the verdict assertions compare canonical JSON against `evidence.effective_verdict`
itself rather than against a hand-written expectation of it.

The committed fixture is the real gate's eight verdicts, captured once. It is the baseline a
post-cutover read gets compared against, so a change to it is a change to that baseline.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac.ledger import bundles as bnd
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import reconcile as rec
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "gate_effective_verdicts.json"


@pytest.fixture
def gate(tmp_path):
    return lts.build_gate(tmp_path / "gate")


@pytest.fixture
def ingested(tmp_path, gate):
    db = lts.ledger_db(tmp_path)
    bnd.ingest_bundles(db, gate["root"])
    return db, gate


class TestBundleMapping:
    def test_every_finalized_bundle_becomes_one_run_event(self, gate):
        plan = bnd.plan_gate(gate["root"])
        assert len(plan.run_events) == 3
        assert {e.event_class for e in plan.run_events} == {ev.CLASS_RUN_RECORDED}

    def test_a_run_event_carries_no_operation_id(self, gate):
        for event in bnd.plan_gate(gate["root"]).run_events:
            assert event.operation_id is None

    def test_the_run_spec_authorizes_the_run(self, gate):
        for event in bnd.plan_gate(gate["root"]).run_events:
            assert event.authority_ref == f"run-spec:{lts.GATE_RUN_SPEC}"

    def test_the_manifest_decides_the_state_not_the_directory(self, ingested):
        db, gate = ingested
        invalid = gate["runs"]["invalid-run"]
        with views.open_ledger(db) as conn:
            row = views.effective_run(conn, invalid["run_event_id"])
        assert invalid["state_dir"] == "aborted"
        assert row["run_state"] == "INVALID"
        assert row["run_validity"] == "INVALID"

    def test_an_aborted_run_stays_aborted(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            row = views.effective_run(conn, gate["runs"]["aborted-run"]["run_event_id"])
        assert row["run_state"] == "ABORTED"
        assert row["run_validity"] is None

    def test_the_source_path_is_preserved_as_the_locator(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            for entry in gate["runs"].values():
                row = views.effective_run(conn, entry["run_event_id"])
                assert row["evidence_bundle_ref"].startswith(entry["state_dir"] + "/")
                assert row["evidence_bundle_ref"].endswith(entry["run_event_id"])

    def test_metrics_become_long_format_observations(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            rows = views.effective_observations(
                conn, gate["runs"]["completed-run"]["run_event_id"]
            )
            decoded = {r["observation_key"]: views.decode_observation(r) for r in rows}
        assert decoded == {"fc_verdict": "PASS", "fc_requests": 2, "probe_latency_s": 0.5}

    def test_a_bundle_without_metrics_writes_no_observations(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            rows = views.effective_observations(
                conn, gate["runs"]["aborted-run"]["run_event_id"]
            )
        assert rows == []

    def test_a_device_row_appears_only_where_a_device_was_recorded(self, ingested):
        db, _ = ingested
        with views.open_ledger(db) as conn:
            devices = views.effective_devices(conn)
        assert [row["device_id"] for row in devices] == ["spark"]

    def test_partial_subject_facts_land_in_the_snapshot(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            snapshot = views.effective_subject_snapshot(conn, gate["subject_id"])
        content = json.loads(snapshot["snapshot"])
        assert "_expected" in content
        assert content["_expected"]["runtime"] == "vllm"

    def test_the_snapshot_carries_no_null_or_empty_leftovers(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            snapshot = views.effective_subject_snapshot(conn, gate["subject_id"])
        blob = snapshot["snapshot"]
        assert "null" not in blob
        assert '""' not in blob


class TestDescriptorAbsence:
    def test_a_legacy_subject_records_why_it_has_no_descriptor(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            row = views.effective_subject(conn, gate["subject_id"])
        assert row["subject_descriptor"] is None
        assert row["descriptor_absence_reason"] == "NOT_RECONSTRUCTABLE"

    def test_a_null_descriptor_without_a_reason_is_refused_by_the_projector(self):
        event = ev.build_event(
            event_class=ev.CLASS_RUN_RECORDED,
            authority_ref=f"run-spec:{lts.GATE_RUN_SPEC}",
            payload={
                "run": {"run_event_id": lts.new_run_id(), "run_state": "COMPLETED"},
                "subject": {"subject_id": lts.GATE_SUBJECT},
            },
        )
        with pytest.raises(projector.ProjectorError, match="never both and never neither"):
            projector.project_event(event, 1)

    def test_a_descriptor_and_a_reason_together_are_refused(self):
        event = ev.build_event(
            event_class=ev.CLASS_RUN_RECORDED,
            authority_ref=f"run-spec:{lts.GATE_RUN_SPEC}",
            payload={
                "run": {"run_event_id": lts.new_run_id(), "run_state": "COMPLETED"},
                "subject": {
                    "subject_id": lts.GATE_SUBJECT,
                    "subject_descriptor": {"artifact_identity": "hf:x@1"},
                    "descriptor_absence_reason": "NOT_RECONSTRUCTABLE",
                },
            },
        )
        with pytest.raises(projector.ProjectorError, match="never both and never neither"):
            projector.project_event(event, 1)

    def test_the_database_enforces_the_pairing_too(self, ingested):
        import sqlite3

        db, _ = ingested
        with cx.migration_session(db) as conn:
            origin = conn.execute("SELECT event_digest FROM events LIMIT 1").fetchone()[0]
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                conn.execute(
                    "INSERT INTO subjects (origin_event_digest, ledger_seq, subject_id, "
                    "subject_descriptor, descriptor_absence_reason) VALUES (?, 1, ?, NULL, NULL)",
                    (origin, "e" * 64),
                )

    def test_an_unknown_absence_reason_is_refused(self):
        with pytest.raises(projector.ProjectorError, match="descriptor_absence_reason"):
            projector.project_event(
                ev.build_event(
                    event_class=ev.CLASS_RUN_RECORDED,
                    authority_ref=f"run-spec:{lts.GATE_RUN_SPEC}",
                    payload={
                        "run": {"run_event_id": lts.new_run_id(), "run_state": "COMPLETED"},
                        "subject": {
                            "subject_id": lts.GATE_SUBJECT,
                            "descriptor_absence_reason": "COULDNT_BE_BOTHERED",
                        },
                    },
                ),
                1,
            )


class TestLegacyCampaign:
    def test_a_legacy_run_carries_the_token_but_no_campaign(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            row = views.effective_run(conn, gate["runs"]["completed-run"]["run_event_id"])
        assert row["campaign_id"] is None
        assert row["legacy_campaign_ref"] == lts.GATE_CAMPAIGN

    def test_no_campaigns_row_is_invented(self, ingested):
        db, _ = ingested
        with views.open_ledger(db) as conn:
            assert views.effective_campaigns(conn) == []

    def test_the_view_marks_the_run_pre_campaign(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            row = views.effective_run(conn, gate["runs"]["aborted-run"]["run_event_id"])
        assert row["campaign_scope"] == "PRE_CAMPAIGN_LEGACY"

    def test_the_token_has_no_foreign_key_behind_it(self, ingested):
        db, _ = ingested
        with cx.read_session(db) as conn:
            keys = conn.execute("PRAGMA foreign_key_list(runs)").fetchall()
        assert all(row["to"] != "campaign_id" for row in keys)


class TestLegacyAuthorityScope:
    def test_the_two_overlay_classes_accept_a_legacy_ref(self):
        ref = f"legacy:gate-identity-migration@v1#{'a' * 64}"
        for event_class in (
            ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            ev.CLASS_INTERPRETATION_ADDED,
        ):
            assert ev.validate_authority_ref(event_class, ref) == ref

    def test_no_other_class_accepts_a_legacy_ref(self):
        ref = f"legacy:gate-thing#{'a' * 64}"
        others = set(ev.EVENT_CLASSES) - {
            ev.CLASS_RECLASSIFICATION_AUTHORIZED,
            ev.CLASS_INTERPRETATION_ADDED,
        }
        for event_class in sorted(others):
            with pytest.raises(ev.EventContractError, match="may not be authorized"):
                ev.validate_authority_ref(event_class, ref)

    def test_a_legacy_body_needs_an_artifact_and_a_digest(self):
        for bad in ("legacy:gate-thing", f"legacy:#{'a' * 64}", "legacy:gate-thing#short"):
            with pytest.raises(ev.EventContractError):
                ev.normalize_authority_ref(bad)

    def test_the_version_segment_is_optional(self):
        bare = f"legacy:gate-reclassification#{'b' * 64}"
        versioned = f"legacy:gate-identity-migration@v1#{'b' * 64}"
        assert ev.normalize_authority_ref(bare) == bare
        assert ev.normalize_authority_ref(versioned) == versioned

    def test_a_body_that_only_repeats_its_scheme_is_refused(self):
        for bad in ("operator:operator", "TRIANGLE:triangle", "mk:MK", "legacy:legacy"):
            with pytest.raises(ev.EventContractError, match="placeholder"):
                ev.normalize_authority_ref(bad)

    def test_a_real_body_still_passes(self):
        assert ev.normalize_authority_ref("operator:mirko") == "operator:mirko"


class TestOverlays:
    def test_the_reclassification_targets_its_run_without_replacing_it(self, ingested):
        db, gate = ingested
        target = gate["runs"]["completed-run"]["run_event_id"]
        with views.open_ledger(db) as conn:
            overlays = views.effective_overlays(conn, target_kind="RUN", target_ref=target)
            assert [o["overlay_kind"] for o in overlays] == [ev.OVERLAY_RECLASSIFICATION]
            assert views.effective_run(conn, target) is not None

    def test_a_reclassification_never_sets_supersedes_event_ref(self, gate):
        events = bnd.plan_gate(gate["root"]).overlay_events
        reclassifications = [
            e for e in events if e.event_class == ev.CLASS_RECLASSIFICATION_AUTHORIZED
        ]
        assert reclassifications
        for event in reclassifications:
            assert event.supersedes_event_ref is None
            assert event.payload["target_run_event_id"]

    def test_the_run_keeps_its_own_recorded_reading(self, ingested):
        db, gate = ingested
        target = gate["runs"]["completed-run"]["run_event_id"]
        with views.open_ledger(db) as conn:
            row = views.effective_run(conn, target)
        assert row["run_validity"] == "VALID"

    def test_the_identity_migration_does_not_supersede_its_run(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            migrations = views.effective_overlays(
                conn, overlay_kind=ev.OVERLAY_IDENTITY_MIGRATION
            )
            assert len(migrations) == 1
            assert views.effective_run(
                conn, gate["runs"]["aborted-run"]["run_event_id"]
            ) is not None
        events = bnd.plan_gate(gate["root"]).overlay_events
        migration = [e for e in events if e.event_class == ev.CLASS_INTERPRETATION_ADDED][0]
        assert migration.supersedes_event_ref is None

    def test_an_identity_resolves_to_its_migrated_form(self, ingested):
        db, gate = ingested
        with cx.read_session(db) as conn:
            resolved = bnd.effective_identity(conn, gate["subject_id"])
        assert resolved["migrated"] is True
        assert resolved["subject_id"] == gate["migrated_subject_id"]
        assert resolved["identity_rule"] == "gate-subject-identity@v2"

    def test_an_unmigrated_identity_resolves_to_itself(self, ingested):
        db, _ = ingested
        with cx.read_session(db) as conn:
            resolved = bnd.effective_identity(conn, "f" * 64)
        assert resolved == {"subject_id": "f" * 64, "migrated": False}

    def test_each_overlay_carries_a_caller_supplied_operation_id(self, gate):
        for event in bnd.plan_gate(gate["root"]).overlay_events:
            assert event.operation_id
            assert ev._OPERATION_ID_RE.fullmatch(event.operation_id)

    def test_a_migration_operation_id_is_stable_and_entry_scoped(self, gate):
        first = bnd.plan_gate(gate["root"]).overlay_events
        second = bnd.plan_gate(gate["root"]).overlay_events
        assert [e.operation_id for e in first] == [e.operation_id for e in second]

    def test_an_entry_naming_no_local_run_is_deferred_not_dropped(self, gate):
        plan = bnd.plan_gate(gate["root"])
        assert len(plan.deferred) == 1
        deferred = plan.deferred[0]
        assert deferred.reason == bnd.DEFERRED_MISSING_TARGET
        assert deferred.target_ref == "6" * 64
        assert "deferred.json" in deferred.detail


class TestRegistrationAndCensus:
    def test_every_gate_file_is_registered(self, ingested):
        db, gate = ingested
        report = rec.reconcile_gate(db, gate["root"])
        assert report.axes.files_registered == report.axes.files
        assert report.unaccounted == 0
        assert report.clean

    def test_the_census_names_every_file_with_type_and_digest(self, gate):
        plan = bnd.plan_gate(gate["root"])
        on_disk = {p for p in gate["root"].rglob("*") if p.is_file()}
        assert len(plan.census) == len(on_disk)
        for entry in plan.census:
            assert entry.file_type != ""
            assert len(entry.digest) == 64
            assert entry.disposition == ev.DISPOSITION_REGISTER_ONLY

    def test_the_overlay_records_are_registered_as_artifacts_too(self, ingested):
        db, gate = ingested
        with views.open_ledger(db) as conn:
            refs = {r["artifact_ref"] for r in views.effective_source_artifacts(conn)}
        assert any(r.startswith(store.RECLASSIFICATION_DIR + "/") for r in refs)
        assert any(r.startswith(store.IDENTITY_MIGRATION_DIR + "/") for r in refs)
        assert "outbox/audit-events.jsonl" in refs

    def test_a_surprise_file_is_registered_rather_than_skipped(self, tmp_path, gate):
        (gate["root"] / "surprise.txt").write_text("unexpected\n", encoding="utf-8")
        db = lts.ledger_db(tmp_path)
        bnd.ingest_bundles(db, gate["root"])
        report = rec.reconcile_gate(db, gate["root"])
        assert report.clean
        assert any(e.ref == "surprise.txt" for e in report.census)
        assert any(e.file_type == "UNCLASSIFIED" for e in report.census)

    def test_no_registration_is_evidence_eligible(self, gate):
        for event in bnd.plan_gate(gate["root"]).registration_events:
            for artifact in event.payload["source_artifacts"]:
                assert artifact["evidence_eligible"] is False
                assert artifact["ingest_disposition"] == ev.DISPOSITION_REGISTER_ONLY

    def test_the_axes_are_counted_separately(self, ingested):
        db, gate = ingested
        axes = rec.reconcile_gate(db, gate["root"]).axes
        assert axes.files == 14
        assert axes.overlay_records == 2
        assert axes.semantic_events == 5
        assert axes.run_events == 3
        assert axes.reclassification_events == 1
        assert axes.identity_migration_events == 1
        assert axes.registration_events == 6
        assert axes.deferred == 1

    def test_the_render_never_collapses_the_axes_into_a_total(self, ingested):
        db, gate = ingested
        text = "\n".join(rec.render_gate(rec.reconcile_gate(db, gate["root"])))
        assert "semantic events" in text
        assert "registration events" in text
        assert "overlay records" in text
        assert "deferred" in text
        assert bnd.DEFERRED_MISSING_TARGET in text
        assert "ZERO UNACCOUNTED GATE FILES" in text


class TestSupersessionScope:
    """A reclassification reinterprets a verdict; it does not retire a run.

    The run, its observations and its device all stay effective, and only the verdict
    resolves through the overlay. supersedes_event_ref still exists for wholesale event
    replacement, so the mechanism is exercised synthetically below even though no
    production class uses it.
    """

    def test_a_reclassified_run_stays_in_the_effective_view(self, ingested):
        db, gate = ingested
        target = gate["runs"]["completed-run"]["run_event_id"]
        with views.open_ledger(db) as conn:
            run = views.effective_run(conn, target)
            assert run is not None
            assert run["run_state"] == "COMPLETED"
            assert len(views.effective_observations(conn, target)) == 3

    def test_its_device_row_stays_effective_too(self, ingested):
        db, _ = ingested
        with views.open_ledger(db) as conn:
            assert [r["device_id"] for r in views.effective_devices(conn)] == ["spark"]

    def test_only_the_verdict_resolves_through_the_overlay(self, ingested):
        db, gate = ingested
        target = gate["runs"]["completed-run"]["run_event_id"]
        with cx.read_session(db) as conn:
            verdict = bnd.effective_verdict_from_ledger(conn, target)
            run = views.effective_run(conn, target)
        assert run["run_validity"] == "VALID"
        assert verdict["effective"]["run_validity"] == "INVALID"
        assert verdict["effective"]["invalid_reasons"] == ["PROFILE_MISMATCH"]

    def test_the_gate_slice_supersedes_nothing_at_all(self, ingested):
        db, _ = ingested
        with views.open_ledger(db) as conn:
            assert views.superseded_events(conn) == []

    def test_wholesale_replacement_still_retires_the_earlier_reading(self, tmp_path):
        """The mechanism stays live: an event naming another as superseded retires every
        projection that event wrote."""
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
            lts.run_payload(run_id, with_device=False, with_observations=False),
            supersedes_event_ref=first.event_digest,
            stamp="2026-07-30T12:00:00+00:00",
        )
        with views.open_ledger(db) as conn:
            assert views.effective_run(conn, run_id)["run_state"] == "COMPLETED"
            # The device was stated only by the superseded event, so it is gone.
            assert views.effective_devices(conn) == []
            assert [e["ledger_seq"] for e in views.superseded_events(conn)] == [1]

    def test_the_earlier_rows_are_still_on_disk_after_wholesale_replacement(self, tmp_path):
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
            lts.run_payload(run_id, with_device=False, with_observations=False),
            supersedes_event_ref=first.event_digest,
            stamp="2026-07-30T12:00:00+00:00",
        )
        with cx.read_session(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2


class TestIdempotence:
    def test_a_second_ingest_appends_nothing(self, tmp_path, gate):
        db = lts.ledger_db(tmp_path)
        first = bnd.ingest_bundles(db, gate["root"])
        second = bnd.ingest_bundles(db, gate["root"])
        assert second.appended == 0
        assert second.no_ops == first.appended

    def test_ingestion_never_modifies_a_bundle_file(self, tmp_path, gate):
        import hashlib

        def digests():
            return {
                p.relative_to(gate["root"]).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in gate["root"].rglob("*")
                if p.is_file()
            }

        before = digests()
        bnd.ingest_bundles(lts.ledger_db(tmp_path), gate["root"])
        assert digests() == before


class TestParity:
    def test_the_ledger_reproduces_every_file_store_verdict(self, ingested):
        db, gate = ingested
        parity = bnd.verdict_parity(db, gate["root"])
        assert len(parity) == 3
        assert all(entry["match"] for entry in parity.values()), [
            run for run, entry in parity.items() if not entry["match"]
        ]

    def test_a_superseded_verdict_shows_both_readings(self, ingested):
        db, gate = ingested
        target = gate["runs"]["completed-run"]["run_event_id"]
        with cx.read_session(db) as conn:
            verdict = bnd.effective_verdict_from_ledger(conn, target)
        assert verdict["superseded"] is True
        assert verdict["recorded"]["run_validity"] == "VALID"
        assert verdict["effective"]["run_validity"] == "INVALID"
        assert verdict["effective"]["invalid_reasons"] == ["PROFILE_MISMATCH"]

    def test_an_unreclassified_verdict_reads_through(self, ingested):
        db, gate = ingested
        with cx.read_session(db) as conn:
            verdict = bnd.effective_verdict_from_ledger(
                conn, gate["runs"]["invalid-run"]["run_event_id"]
            )
        assert verdict["superseded"] is False
        assert verdict["recorded"] == verdict["effective"]
        assert verdict["recorded"]["run_validity"] == "INVALID"

    def test_an_unknown_run_reads_as_absent(self, ingested):
        db, _ = ingested
        with cx.read_session(db) as conn:
            assert bnd.effective_verdict_from_ledger(conn, lts.new_run_id()) is None


class TestCommittedFixture:
    def test_the_fixture_holds_the_eight_real_gate_verdicts(self):
        captured = json.loads(FIXTURE.read_text(encoding="utf-8"))
        assert len(captured) == 8
        assert sum(1 for v in captured.values() if v["superseded"]) == 1

    def test_every_fixture_entry_has_the_verdict_shape(self):
        captured = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for run_event_id, verdict in captured.items():
            assert set(verdict) >= {"superseded", "recorded", "effective"}
            for side in ("recorded", "effective"):
                assert set(verdict[side]) >= {"run_validity", "invalid_reasons"}
            if verdict["superseded"]:
                assert verdict["superseded_by_run_event_id"]
                assert verdict["reason"]

    def test_the_fixture_is_canonical_json(self):
        captured = json.loads(FIXTURE.read_text(encoding="utf-8"))
        assert bnd.canonical(captured) == bnd.canonical(json.loads(bnd.canonical(captured)))


class TestInFlight:
    """A working bundle is visible and inert: reported, never ingested (§3.4, D-S2b-2)."""

    def test_a_working_bundle_produces_no_run_event(self, gate):
        before = len(bnd.plan_gate(gate["root"]).run_events)
        lts.add_working_bundle(gate["root"])
        plan = bnd.plan_gate(gate["root"])
        assert len(plan.run_events) == before
        assert len(plan.in_flight) == 1

    def test_a_working_bundle_is_absent_from_the_ingestable_bundles(self, gate):
        working = lts.add_working_bundle(gate["root"])
        plan = bnd.plan_gate(gate["root"])
        assert working["run_event_id"] not in {b.run_event_id for b in plan.bundles}
        assert {b.state_dir for b in plan.bundles} <= set(bnd.BUNDLE_STATE_DIRS)

    def test_working_files_are_excluded_from_census_and_registrations(self, gate):
        before = {entry.ref for entry in bnd.plan_gate(gate["root"]).census}
        lts.add_working_bundle(gate["root"])
        plan = bnd.plan_gate(gate["root"])
        assert {entry.ref for entry in plan.census} == before
        assert not any(
            ref.startswith("working/")
            for event in plan.registration_events
            for ref in [a["artifact_ref"] for a in event.payload["source_artifacts"]]
        )

    def test_the_entry_carries_what_an_operator_needs(self, gate):
        working = lts.add_working_bundle(gate["root"], run_state="RUNNING")
        entry = bnd.plan_gate(gate["root"]).in_flight[0]
        assert entry.run_event_id == working["run_event_id"]
        assert entry.run_state == "RUNNING"
        assert entry.subject_id == lts.GATE_SUBJECT
        assert entry.classification == "WORKING"
        assert entry.since == "2026-07-22T14:00:00+00:00"

    def test_in_flight_bundles_matches_the_plan(self, gate):
        lts.add_working_bundle(gate["root"])
        assert bnd.in_flight_bundles(gate["root"]) == bnd.plan_gate(gate["root"]).in_flight

    def test_finalizing_makes_it_ingestable_on_the_next_plan(self, gate):
        working = lts.add_working_bundle(gate["root"])
        store.write_hash_index(working["path"])
        store.finalize_bundle(gate["root"], working["path"])
        plan = bnd.plan_gate(gate["root"])
        assert plan.in_flight == []
        assert working["run_event_id"] in {b.run_event_id for b in plan.bundles}
        assert working["run_event_id"] in {
            e.payload["run_event_id"] for e in plan.run_events
        }

    def test_an_all_finalized_root_plans_exactly_as_before(self, gate):
        plan = bnd.plan_gate(gate["root"])
        assert plan.in_flight == []
        assert len(plan.bundles) == 3
        assert len(plan.run_events) == 3

    def test_age_is_unknown_without_a_usable_timestamp(self):
        assert bnd.format_age(None) == "unknown"
        assert bnd.format_age("") == "unknown"
        assert bnd.format_age("not-a-timestamp") == "unknown"


class TestInFlightReconciliation:
    """In-flight is its own axis: not unaccounted, not deferred, not a gap."""

    def test_a_working_bundle_keeps_the_gate_clean(self, ingested):
        db, gate = ingested
        lts.add_working_bundle(gate["root"])
        report = rec.reconcile_gate(db, gate["root"])
        assert report.gaps == []
        assert report.unaccounted == 0
        assert report.clean

    def test_it_is_counted_on_its_own_axis(self, ingested):
        db, gate = ingested
        before = rec.reconcile_gate(db, gate["root"]).axes
        assert before.in_flight == 0
        lts.add_working_bundle(gate["root"])
        axes = rec.reconcile_gate(db, gate["root"]).axes
        assert axes.in_flight == 1
        assert axes.files == before.files
        assert axes.bundles == before.bundles
        assert axes.deferred == before.deferred

    def test_the_render_lists_it_and_still_reports_zero_unaccounted(self, ingested):
        db, gate = ingested
        working = lts.add_working_bundle(gate["root"])
        text = "\n".join(rec.render_gate(rec.reconcile_gate(db, gate["root"])))
        assert "in-flight      1 working, not yet ingestable" in text
        assert working["run_event_id"][:24] in text
        assert "RUNNING" in text
        assert "ZERO UNACCOUNTED GATE FILES" in text

    def test_zero_in_flight_still_prints_the_line(self, ingested):
        db, gate = ingested
        text = "\n".join(rec.render_gate(rec.reconcile_gate(db, gate["root"])))
        assert "in-flight      0 working, not yet ingestable" in text
