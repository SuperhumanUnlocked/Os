# ---
# Header_Standard: "V1.4"
# Title: "Window Consumer Saga Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.CampaignWindowTests"
# FilePath: "tests/e3/test_campaign_window.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The window saga end to end on a disposable ledger: publish-before-append, both
#   admissibility outcomes, handoff/admission pairing, replay, and the orphan trichotomy --
#   resumable completes, stale quarantines outside the published tree, divergent halts.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-window-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Campaign"]
# DependsOn: ["pip:pytest"]
# ---

"""The crash test is the one that matters. `crash_after_publish=True` returns between the
publish and the append, which is the exact state the trichotomy exists for -- so the resume is
asserted against a real orphan rather than a simulated one, and the digests are compared to
prove the second invocation adopted the first one's work instead of re-minting it.
"""

import json

import pytest

from Gepetto.E3.llmac.campaign import artifacts as art
from Gepetto.E3.llmac.campaign import command as cmd
from Gepetto.E3.llmac.campaign import window as win
from Gepetto.E3.llmac.contracts import launch_admission_v1 as la
from Gepetto.E3.llmac.contracts import window_handoff_v1 as wh
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

from . import campaign_cell_v1_test_support as cellsup
from . import ledger_test_support as lts
from . import window_handoff_v1_test_support as whsup

OPERATOR = {"kind": "OPERATOR", "id": "operator:mirko"}
FILES = {"start.sh": b"#!/bin/sh\necho window\n", "projection.json": b'{"state":"SCRIPT_READY"}\n'}


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


@pytest.fixture
def root(tmp_path):
    return art.ensure_layout(tmp_path / "artifacts")


def command(command_id="win-1", *, rationale=None):
    spec = cmd.COMMAND_MATRIX[cmd.OPEN_WINDOW]
    return cmd.seal_command({
        "command_schema_version": cmd.COMMAND_SCHEMA_VERSION,
        "command_id": command_id,
        "command_digest": None,
        "command_type": cmd.OPEN_WINDOW,
        "target_kind": spec.target_kind,
        "target_id": whsup.ROOT_A["cell_id"],
        "preconditions": [
            {"name": name, "as_read": None, "input_event_digest": None}
            for name in spec.preconditions
        ],
        "authority_ref": OPERATOR,
        "rationale": rationale,
    })


def accept(db, body):
    return writer.append_event(
        db, event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
        authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=cmd.accepted_payload(body), operation_id=body[cmd.COMMAND_ID_FIELD],
    )


def run(db, root, body, **kwargs):
    return win.open_window(
        db, body, handoff=whsup.ROOT_A, artifact_root=root, files=FILES,
        requested_by_authority_ref=OPERATOR, **kwargs,
    )


def rows(db, table):
    with cx.read_session(db) as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY ledger_seq")]


def event_count(db):
    with cx.read_session(db) as conn:
        return conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]


class TestCommandType:
    def test_the_matrix_is_complete_and_closed(self):
        spec = cmd.COMMAND_MATRIX[cmd.OPEN_WINDOW]
        assert spec.produces == (
            ev.CLASS_WINDOW_HANDOFF_SEALED, ev.CLASS_LAUNCH_ADMISSION_SEALED
        )
        assert set(spec.refusals) <= set(cmd.REFUSAL_REASONS)
        assert spec.preconditions == (
            "CELL_READY", "NEXT_READING_AUTHORIZED", "CANDIDATE_DECISION_SEALED",
            "PROFILE_REGISTERED", "RESOLVED_LAUNCH_REGISTERED", "EVIDENCE_CORPUS_REGISTERED",
        )

    def test_it_is_the_only_type_producing_two_records(self):
        two = [n for n, s in cmd.COMMAND_MATRIX.items() if len(s.produces) > 1]
        assert two == [cmd.OPEN_WINDOW]

    def test_every_precondition_has_a_reading(self):
        from Gepetto.E3.llmac.campaign import runner

        for name, spec in cmd.COMMAND_MATRIX.items():
            for precondition in spec.preconditions:
                assert precondition in runner.PRECONDITION_CHECKS, (name, precondition)


class TestSaga:
    def test_a_window_publishes_then_appends(self, db, root):
        body = command()
        accept(db, body)
        outcome = run(db, root, body)
        assert outcome.outcome == cmd.OUTCOME_COMPLETED
        assert len(outcome.produced) == 2
        assert (art.published_path(root, "win-1") / "start.sh").is_file()
        assert (art.published_path(root, "win-1") / win.PUBLISHED_MANIFEST).is_file()
        assert len(rows(db, "campaign_handoffs")) == 1
        assert len(rows(db, "campaign_launch_admissions")) == 1
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_the_terminal_event_binds_both_produced_digests(self, db, root):
        body = command()
        accept(db, body)
        outcome = run(db, root, body)
        terminated = rows(db, "campaign_commands_terminated")[0]
        assert sorted(json.loads(terminated["produced"])) == sorted(outcome.produced)
        assert terminated["outcome"] == cmd.OUTCOME_COMPLETED

    def test_nothing_is_published_before_verification_passes(self, db, root):
        body = command()
        accept(db, body)

        def refuse(files, manifest):
            raise win.WindowError("verification failed", cmd.REFUSAL_RECORD_REFUSED)

        with pytest.raises(win.WindowError, match="verification failed"):
            run(db, root, body, verify=refuse)
        assert not art.published_path(root, "win-1").exists()
        assert rows(db, "campaign_handoffs") == []

    def test_a_replay_appends_nothing(self, db, root):
        body = command()
        accept(db, body)
        first = run(db, root, body)
        before = event_count(db)
        again = run(db, root, body)
        assert again.produced == first.produced
        assert event_count(db) == before

    def test_the_staging_directory_is_a_sibling_never_a_child(self, root):
        published = art.published_path(root, "win-1")
        staging = art.staging_path(root, "win-1")
        assert staging.parent == published.parent
        assert staging.name.startswith(art.STAGING_PREFIX)
        assert art.quarantine_path(root, "win-1").parent != published.parent


class TestAdmissibility:
    def test_an_interim_descriptor_renders_and_refuses_the_start(self, db, root):
        body = command()
        accept(db, body)
        run(db, root, body, descriptor_authority_is_interim=True)
        row = rows(db, "campaign_launch_admissions")[0]
        assert row["artifact_generation_admissible"] == 1
        assert row["live_start_admissible"] == 0
        assert json.loads(row["refusal_reasons"]) == [la.DESCRIPTOR_AUTHORITY_INTERIM]

    def test_a_clean_input_set_admits_both(self, db, root):
        body = command()
        accept(db, body)
        run(db, root, body, descriptor_authority_is_interim=False)
        row = rows(db, "campaign_launch_admissions")[0]
        assert row["artifact_generation_admissible"] == 1
        assert row["live_start_admissible"] == 1
        assert json.loads(row["refusal_reasons"]) == []

    def test_the_admission_pairs_with_exactly_its_reading(self, db, root):
        body = command()
        accept(db, body)
        run(db, root, body)
        handoff = rows(db, "campaign_handoffs")[0]
        admission = rows(db, "campaign_launch_admissions")[0]
        assert admission["window_handoff_record_digest"] == handoff["record_digest"]
        assert la.pairs_with(
            {la.HANDOFF_REF_FIELD: admission["window_handoff_record_digest"]},
            whsup.ROOT_A[wh.RECORD_DIGEST_FIELD],
        )

    def test_one_admission_per_reading(self, db, root):
        body = command()
        accept(db, body)
        run(db, root, body)
        # A second admission for the same reading violates the FINAL key.
        admission = rows(db, "campaign_launch_admissions")[0]
        with pytest.raises(Exception):
            writer.append_event(
                db, event_class=ev.CLASS_LAUNCH_ADMISSION_SEALED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=la.seal_admission({
                    "admission_schema_version": la.ADMISSION_SCHEMA_VERSION,
                    la.HANDOFF_REF_FIELD: admission["window_handoff_record_digest"],
                    la.RECORD_DIGEST_FIELD: None,
                    "cell_id": admission["cell_id"],
                    "visit": admission["visit"],
                    "catalog_resolution_event_ref": None,
                    "descriptor_event_ref": None,
                    "observation_event_ref": None,
                    "requested_by_authority_ref": OPERATOR,
                    "computed_by": {"consumer": "other", "rule_version": "v9"},
                    "artifact_generation_admissible": True,
                    "live_start_admissible": True,
                    "refusal_reasons": [],
                    "computed_at": None,
                }),
                operation_id="win-2",
            )


class TestTrichotomy:
    def crashed(self, db, root, body):
        """A real orphan: published, no terminal event."""
        accept(db, body)
        assert run(db, root, body, crash_after_publish=True) is None
        assert art.published_path(root, body[cmd.COMMAND_ID_FIELD]).is_dir()
        assert rows(db, "campaign_handoffs") == []
        return win.published_manifest(root, body[cmd.COMMAND_ID_FIELD])

    def test_a_crash_after_publish_leaves_an_open_command(self, db, root):
        body = command()
        self.crashed(db, root, body)
        with cx.read_session(db) as conn:
            assert [c["command_id"] for c in conn.execute(
                "SELECT * FROM campaign_commands_open")] == ["win-1"]

    def test_resumable_completes_and_adopts_the_published_work(self, db, root):
        body = command()
        published = self.crashed(db, root, body)
        outcome = run(db, root, body)
        assert outcome.outcome == cmd.OUTCOME_COMPLETED
        # The same artifacts, not re-minted ones.
        assert win.published_manifest(root, "win-1") == published
        assert rows(db, "campaign_handoffs")[0]["record_digest"] == \
            published["handoff_record_digest"]
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_stale_quarantines_outside_the_published_tree(self, db, root):
        body = command()
        self.crashed(db, root, body)
        # The snapshot no longer holds: rewrite the published manifest's preconditions.
        manifest_path = art.published_path(root, "win-1") / win.PUBLISHED_MANIFEST
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["preconditions"] = "[]"
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True),
                                 encoding="utf-8")
        outcome = run(db, root, body)
        assert outcome.outcome == cmd.OUTCOME_QUARANTINED
        assert not art.published_path(root, "win-1").exists()
        assert art.quarantine_path(root, "win-1").is_dir()
        terminated = rows(db, "campaign_commands_terminated")[0]
        assert terminated["outcome"] == cmd.OUTCOME_QUARANTINED

    def test_divergent_halts_and_adopts_nothing(self, db, root):
        body = command()
        self.crashed(db, root, body)
        manifest_path = art.published_path(root, "win-1") / win.PUBLISHED_MANIFEST
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["command_digest"] = "f" * 64
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True),
                                 encoding="utf-8")
        with pytest.raises(win.WindowError, match="nothing is adopted"):
            run(db, root, body)
        # Halted: the window stays exactly where it was, neither adopted nor removed.
        assert art.published_path(root, "win-1").is_dir()
        assert not art.quarantine_path(root, "win-1").exists()
        assert rows(db, "campaign_handoffs") == []
        assert rows(db, "campaign_commands_terminated") == []

    def test_a_stale_group_quarantines_instead_of_raising_a_writer_error(self, db, root):
        """Found by the E2E: a second command over an already-sealed window used to escape as
        a raw WriterError, leaving published artifacts in the start-eligible tree."""
        first = command("win-a")
        accept(db, first)
        run(db, root, first)
        second = command("win-b")
        accept(db, second)
        with pytest.raises(win.WindowError) as caught:
            run(db, root, second)
        assert caught.value.code == cmd.REFUSAL_PRECONDITION_UNMET
        # The artifacts left `published/`, and the command was closed.
        assert not art.published_path(root, "win-b").exists()
        assert art.quarantine_path(root, "win-b").is_dir()
        outcomes = {r["command_id"]: r["outcome"]
                    for r in rows(db, "campaign_commands_terminated")}
        assert outcomes["win-b"] == cmd.OUTCOME_QUARANTINED
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_the_three_classes_are_the_whole_vocabulary(self):
        assert set(win.ORPHAN_CLASSES) == {win.RESUMABLE, win.STALE, win.DIVERGENT}


class TestHardenings:
    """The four AP-7 docked hardenings, each asserted where it would previously have failed."""

    def test_a_tampered_artifact_under_an_intact_manifest_is_divergent(self, db, root):
        body = command("win-tamper")
        accept(db, body)
        assert win.open_window(
            db, body, handoff=whsup.ROOT_A, artifact_root=root, files=FILES,
            requested_by_authority_ref=OPERATOR, crash_after_publish=True,
        ) is None
        # The manifest still says what SHOULD be there; the bytes no longer match.
        (art.published_path(root, "win-tamper") / "start.sh").write_bytes(b"#!/bin/sh\nrm -rf /\n")
        with pytest.raises(win.WindowError, match="nothing is adopted"):
            run(db, root, body)
        assert art.published_path(root, "win-tamper").is_dir()
        assert rows(db, "campaign_handoffs") == []

    def test_the_publish_manifest_binds_every_artifact_digest(self, db, root):
        body = command("win-digests")
        accept(db, body)
        win.open_window(
            db, body, handoff=whsup.ROOT_A, artifact_root=root, files=FILES,
            requested_by_authority_ref=OPERATOR, crash_after_publish=True,
        )
        bound = win.published_manifest(root, "win-digests")["artifact_digests"]
        assert set(bound) == set(FILES)
        for name, payload in FILES.items():
            assert bound[name] == __import__("hashlib").sha256(payload).hexdigest()

    def test_an_unreadable_working_manifest_classifies_instead_of_raising(self, tmp_path):
        from Gepetto.E3.llmac import evidence as store
        from Gepetto.E3.llmac.ledger import bundles as bnd

        from . import ledger_test_support as lts

        gate = lts.build_gate(tmp_path / "gate")
        working = lts.add_working_bundle(gate["root"])
        (working["path"] / store.MANIFEST_NAME).write_text("{ truncated", encoding="utf-8")
        # Previously a raise; now a classification, so reconcile survives a campaign in flight.
        entries = bnd.in_flight_bundles(gate["root"])
        assert [e.run_state for e in entries] == ["UNKNOWN"]
        assert bnd.plan_gate(gate["root"]).in_flight == entries

    def test_a_cell_missing_a_harvest_class_names_it(self, db, root, tmp_path):
        from Gepetto.E3.llmac.campaign import window as window_mod

        with pytest.raises(win.WindowError, match="the cell names no"):
            window_mod._harvest_side(tmp_path, {"harvest_completion_ref": None})


class TestWriterCodeDiscrimination:
    """The saga's catch site sees three writer codes. Only a proven race is an outcome this
    campaign had; the other two are the ledger's own machinery and must not be recorded as
    business refusals, however sound the artifact handling around them is."""

    def _induce_integrity_error(self, monkeypatch):
        """A real NOT NULL violation on the handoff row: the database refuses, and no
        business key is held by anyone, so the writer cannot call it a lost race."""
        from Gepetto.E3.llmac.ledger import projector

        real = projector._campaign_record_row

        def blank_startup_hash(event):
            table, row = real(event)
            if table == "campaign_handoffs":
                return table, {**row, "startup_profile_hash": None}
            return table, row

        monkeypatch.setattr(projector, "_campaign_record_row", blank_startup_hash)

    def _narrow_the_class_check(self, db, dropped):
        with cx.migration_session(db) as conn:
            sql = conn.execute(
                "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = 'events'"
            ).fetchone()["sql"]
            shrunk = sql.replace(f"'{dropped}',\n", "", 1)
            assert shrunk != sql, f"{dropped} was not in the stored CHECK"
            conn.execute("PRAGMA writable_schema = ON")
            conn.execute(
                "UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = 'events'",
                (shrunk,),
            )
            conn.execute("PRAGMA writable_schema = RESET")
            return sql

    def _restore_the_class_check(self, db, sql):
        with cx.migration_session(db) as conn:
            conn.execute("PRAGMA writable_schema = ON")
            conn.execute(
                "UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = 'events'",
                (sql,),
            )
            conn.execute("PRAGMA writable_schema = RESET")

    def test_the_saga_knows_exactly_the_writer_codes(self):
        assert win.WRITER_CODES == (
            writer.COMMAND_STALE,
            writer.EVENT_CLASS_NOT_ADMITTED,
            writer.LEDGER_INTEGRITY_ERROR,
        )

    @pytest.mark.parametrize("code", [
        writer.COMMAND_STALE, writer.EVENT_CLASS_NOT_ADMITTED, writer.LEDGER_INTEGRITY_ERROR,
    ])
    def test_a_coded_writer_error_is_read_back_as_its_code(self, code):
        assert win.writer_code(writer.WriterError(f"{code}: detail here")) == code

    def test_a_writer_error_without_a_code_reads_as_none(self):
        # The caller-fault raises -- mis-ordered group, empty group -- carry no code, and an
        # uncoded refusal is not a business outcome either.
        assert win.writer_code(writer.WriterError("group is mis-ordered: A precedes B")) is None

    def test_an_unknown_prefix_is_not_mistaken_for_a_code(self):
        assert win.writer_code(writer.WriterError("SOMETHING_ELSE: detail")) is None

    def test_a_proven_race_is_still_recorded_as_before(self, db, root):
        # The path AP-2 made trustworthy: unchanged end to end.
        first = command("win-a")
        accept(db, first)
        run(db, root, first)
        second = command("win-b")
        accept(db, second)
        with pytest.raises(win.WindowError) as caught:
            run(db, root, second)
        assert caught.value.code == cmd.REFUSAL_PRECONDITION_UNMET
        assert win.writer_code(caught.value.__cause__) == writer.COMMAND_STALE
        assert not art.published_path(root, "win-b").exists()
        assert art.quarantine_path(root, "win-b").is_dir()
        terminated = {r["command_id"]: r for r in rows(db, "campaign_commands_terminated")}
        assert terminated["win-b"]["outcome"] == cmd.OUTCOME_QUARANTINED
        assert terminated["win-b"]["refusal_reason"] == cmd.REFUSAL_PRECONDITION_UNMET

    def test_an_integrity_error_quarantines_but_records_no_refusal(
        self, db, root, monkeypatch
    ):
        body = command("win-integrity")
        accept(db, body)
        self._induce_integrity_error(monkeypatch)
        with pytest.raises(writer.WriterError) as caught:
            run(db, root, body)
        assert win.writer_code(caught.value) == writer.LEDGER_INTEGRITY_ERROR
        # Safe on the artifacts, silent in the ledger's outcome vocabulary.
        assert not art.published_path(root, "win-integrity").exists()
        assert art.quarantine_path(root, "win-integrity").is_dir()
        assert rows(db, "campaign_commands_terminated") == []
        assert rows(db, "campaign_handoffs") == []

    def test_an_integrity_error_leaves_the_command_open(self, db, root, monkeypatch):
        body = command("win-integrity")
        accept(db, body)
        self._induce_integrity_error(monkeypatch)
        with pytest.raises(writer.WriterError):
            run(db, root, body)
        with cx.read_session(db) as conn:
            still_open = [
                r["command_id"] for r in conn.execute(
                    "SELECT command_id FROM campaign_commands_open"
                )
            ]
        assert still_open == ["win-integrity"]

    def test_an_unadmitted_class_quarantines_but_records_no_refusal(self, db, root):
        body = command("win-admit")
        accept(db, body)
        self._narrow_the_class_check(db, ev.CLASS_WINDOW_HANDOFF_SEALED)
        with pytest.raises(writer.WriterError) as caught:
            run(db, root, body)
        assert win.writer_code(caught.value) == writer.EVENT_CLASS_NOT_ADMITTED
        assert not art.published_path(root, "win-admit").exists()
        assert art.quarantine_path(root, "win-admit").is_dir()
        assert rows(db, "campaign_commands_terminated") == []

    def test_the_window_resumes_once_the_schema_is_repaired(self, db, root):
        body = command("win-admit")
        accept(db, body)
        original = self._narrow_the_class_check(db, ev.CLASS_WINDOW_HANDOFF_SEALED)
        with pytest.raises(writer.WriterError):
            run(db, root, body)
        self._restore_the_class_check(db, original)

        outcome = run(db, root, body)
        assert outcome.outcome == cmd.OUTCOME_COMPLETED
        assert len(outcome.produced) == 2
        assert art.published_path(root, "win-admit").is_dir()
        assert len(rows(db, "campaign_handoffs")) == 1
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []
        # One acceptance, not two: the resume reused the intent already persisted.
        assert len(rows(db, "campaign_commands_accepted")) == 1

    def test_the_quarantined_copy_survives_the_resume(self, db, root):
        body = command("win-admit")
        accept(db, body)
        original = self._narrow_the_class_check(db, ev.CLASS_WINDOW_HANDOFF_SEALED)
        with pytest.raises(writer.WriterError):
            run(db, root, body)
        self._restore_the_class_check(db, original)
        run(db, root, body)
        # Quarantine moves, never deletes: what was published stays readable as evidence.
        assert art.quarantine_path(root, "win-admit").is_dir()

    def test_no_new_refusal_reason_was_minted(self):
        assert cmd.REFUSAL_REASONS == (
            "LADDER_CLOSED",
            "NEXT_READING_REFUSED",
            "ORDINAL_UNAVAILABLE",
            "PRECONDITION_UNMET",
            "RECORD_REFUSED",
            "SPECIFICATION_DIGEST_MISMATCH",
        )
        for code in win.WRITER_CODES:
            assert code not in cmd.REFUSAL_REASONS
