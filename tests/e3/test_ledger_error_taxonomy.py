# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Error Taxonomy Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerErrorTaxonomy"
# FilePath: "tests/e3/test_ledger_error_taxonomy.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The split between technical state and business outcome: the writer claims COMMAND_STALE
#   only from a read that found the holder, names an unadmitted class before touching the
#   database, and the runner closes a command over a record refusal but never over a defect.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-error-taxonomy-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "Gepetto.E3.LLMAC.Campaign"]
# DependsOn: ["pip:pytest"]
# ---

"""Two failures wear the same face here, so every assertion separates them by what a retry
would do. A refusal is refused again; a defect succeeds once the code or the schema is fixed.
The writer's half of that is proof discipline: SQLite answers UNIQUE, CHECK, FK and NOT NULL
with one exception type, so staleness is asserted from a read that found the conflicting row
and never from the driver's text.
"""

import sqlite3

import pytest

from Gepetto.E3.llmac.campaign import command as cmd
from Gepetto.E3.llmac.campaign import runner
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import writer

from . import campaign_preparation_v1_test_support as prepsup
from . import hypothesis_attempt_v1_test_support as attsup
from . import ledger_test_support as lts
from . import projection_mode_test_support as modes


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def event_count(db):
    with cx.read_session(db) as conn:
        return conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]


def entry(event_class, payload, operation_id):
    return {
        "event_class": event_class,
        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
        "payload": payload,
        "operation_id": operation_id,
    }


def narrow_the_class_check(db, dropped):
    """Put a disposable ledger in the real schema-behind-the-code state, by removing one class
    from its stored CHECK. The same edit migration 006 makes, in the other direction."""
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


def seal_column_command(record, command_id="cmd-1"):
    spec = cmd.COMMAND_MATRIX[cmd.SEAL_COLUMN]
    return cmd.seal_command(
        {
            "command_schema_version": cmd.COMMAND_SCHEMA_VERSION,
            "command_id": command_id,
            "command_digest": None,
            "command_type": cmd.SEAL_COLUMN,
            "target_kind": spec.target_kind,
            "target_id": record["column_id"],
            "preconditions": [
                {"name": name, "as_read": None, "input_event_digest": None}
                for name in spec.preconditions
            ],
            "authority_ref": {"kind": "OPERATOR", "id": "mirko"},
            "rationale": None,
        }
    )


# ==========================================================================
# The hierarchy
# ==========================================================================


class TestProjectorHierarchy:
    def test_a_defect_is_a_projector_error(self):
        assert issubclass(projector.ProjectorDefect, projector.ProjectorError)
        assert issubclass(projector.ProjectionModeError, projector.ProjectorDefect)

    def test_a_bare_projector_error_is_not_a_defect(self):
        # The whole split: a caller that closes work over a refusal must be able to ask.
        assert not issubclass(projector.ProjectorError, projector.ProjectorDefect)

    def test_a_malformed_record_is_a_refusal_not_a_defect(self, db):
        broken = dict(prepsup.column())
        broken["opened_at"] = "2026-01-01T00:00:00Z"  # the digest no longer reproduces
        event = ev.build_event(
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=broken,
            operation_id="op-1",
        )
        with pytest.raises(projector.ProjectorError) as caught:
            projector.project_event(event, 1)
        assert not isinstance(caught.value, projector.ProjectorDefect)

    def test_a_bad_payload_block_is_a_refusal_not_a_defect(self):
        payload = lts.run_payload(lts.new_run_id())
        payload["run"]["run_stat"] = "COMPLETED"
        event = ev.build_event(
            event_class=ev.CLASS_RUN_RECORDED,
            authority_ref=lts.RUN_AUTHORITY,
            payload=payload,
        )
        with pytest.raises(projector.ProjectorError) as caught:
            projector.project_event(event, 1)
        assert not isinstance(caught.value, projector.ProjectorDefect)

    def test_a_missing_registration_is_a_defect(self, monkeypatch):
        event = ev.build_event(
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=prepsup.column(),
            operation_id="op-1",
        )
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_COLUMN_SEALED)
        with pytest.raises(projector.ProjectorDefect):
            projector.project_event(event, 1)

    def test_an_unknown_projection_table_is_a_defect(self, db):
        with cx.append_session(db) as conn:
            with pytest.raises(projector.ProjectorDefect, match="no such projection table"):
                projector.insert_projections(conn, {"not_a_table": [{}]})

    def test_a_schema_version_mismatch_is_a_defect(self, db, monkeypatch):
        # A mixed-version database is a deployment fault, so it must not close anyone's work.
        monkeypatch.setattr(projector, "PROJECTION_SCHEMA_VERSION", 99)
        with cx.read_session(db) as conn:
            with pytest.raises(projector.ProjectorDefect, match="projection_schema_version"):
                projector.require_projection_version(conn)

    def test_an_uninitialized_database_is_a_defect(self, tmp_path):
        empty = tmp_path / "empty.db"
        empty.write_bytes(b"")
        with cx.append_session(empty) as conn:
            with pytest.raises(projector.ProjectorDefect, match="not initialized"):
                projector.require_projection_version(conn)


# ==========================================================================
# What the database admits
# ==========================================================================


class TestAdmittedClasses:
    def test_a_fresh_ledger_admits_exactly_the_declared_classes(self, db):
        with cx.read_session(db) as conn:
            assert projector.admitted_event_classes(conn) == frozenset(ev.EVENT_CLASSES)

    def test_a_narrowed_check_is_read_as_narrowed(self, db):
        narrow_the_class_check(db, ev.CLASS_LAUNCH_ADMISSION_SEALED)
        with cx.read_session(db) as conn:
            admitted = projector.admitted_event_classes(conn)
        assert ev.CLASS_LAUNCH_ADMISSION_SEALED not in admitted
        assert len(admitted) == len(ev.EVENT_CLASSES) - 1

    def test_projected_tables_agrees_with_what_projection_writes(self):
        # One derivation, asked twice: admission would be worthless if it named other tables.
        for event_class, payload, tables in modes.CLASS_FIXTURES:
            event = modes.build(event_class, payload())
            assert projector.projected_tables(event) == frozenset(tables), event_class
            assert projector.projected_tables(event) == frozenset(
                projector.project_event(event, 1)
            ), event_class


# ==========================================================================
# The writer: prove staleness or do not claim it
# ==========================================================================


class TestWriterAdmission:
    def test_an_unadmitted_class_is_named_before_anything_is_attempted(self, db):
        narrow_the_class_check(db, ev.CLASS_LAUNCH_ADMISSION_SEALED)
        with pytest.raises(
            writer.WriterError, match=writer.EVENT_CLASS_NOT_ADMITTED
        ) as caught:
            writer.append_event(
                db,
                event_class=ev.CLASS_LAUNCH_ADMISSION_SEALED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=modes.admission_record(),
                operation_id="op-admit",
            )
        # The proof that no constraint failure produced it: nothing was chained to it.
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None
        assert event_count(db) == 0

    def test_no_sqlite_error_is_constructed_while_refusing_it(self, db, monkeypatch):
        narrow_the_class_check(db, ev.CLASS_LAUNCH_ADMISSION_SEALED)
        seen = []
        original = sqlite3.Error.__init__

        def spy(self, *args, **kwargs):
            seen.append(type(self).__name__)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(sqlite3.Error, "__init__", spy)
        with pytest.raises(writer.WriterError, match=writer.EVENT_CLASS_NOT_ADMITTED):
            writer.append_event(
                db,
                event_class=ev.CLASS_LAUNCH_ADMISSION_SEALED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=modes.admission_record(),
                operation_id="op-admit",
            )
        assert seen == []

    def test_an_admitted_class_still_appends(self, db):
        result = writer.append_event(
            db,
            event_class=ev.CLASS_LAUNCH_ADMISSION_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=modes.admission_record(),
            operation_id="op-admit",
        )
        assert result.inserted is True

    def test_a_missing_projection_table_is_an_integrity_error(self, db, monkeypatch):
        monkeypatch.setitem(
            projector._CAMPAIGN_SPEC,
            ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            ("campaign_preparation_v1", "campaign_columns_that_never_existed", ()),
        )
        with pytest.raises(writer.WriterError, match=writer.LEDGER_INTEGRITY_ERROR):
            writer.append_event(
                db,
                event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=prepsup.column(),
                operation_id="op-1",
            )
        assert event_count(db) == 0


class TestWriterStalenessIsProven:
    def test_a_lost_race_on_a_partial_index_is_demonstrated(self, db):
        writer.append_event(
            db,
            event_class=ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=attsup.attempt(),
            operation_id="seed",
        )
        with pytest.raises(writer.WriterError) as caught:
            writer.append_event_group(
                db,
                [
                    entry(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column(), "op-1"),
                    entry(
                        ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
                        attsup.attempt(
                            run_event_id="0197c4c0-9a00-7e5c-a143-bd8f601c3e99"
                        ),
                        "op-2",
                    ),
                ],
            )
        message = str(caught.value)
        assert message.startswith(writer.COMMAND_STALE)
        # The claim names the index and the holder, so it can be checked by hand.
        assert "idx_campaign_attempts_causal_hypothesis" in message
        assert event_count(db) == 1

    def test_the_named_holder_is_the_row_a_standalone_read_finds(self, db):
        seed = writer.append_event(
            db,
            event_class=ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=attsup.attempt(),
            operation_id="seed",
        )
        with pytest.raises(writer.WriterError) as caught:
            writer.append_event_group(
                db,
                [
                    entry(
                        ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
                        attsup.attempt(
                            run_event_id="0197c4c0-9a00-7e5c-a143-bd8f601c3e99"
                        ),
                        "op-2",
                    )
                ],
            )
        assert seed.event_digest[:12] in str(caught.value)

    def test_an_event_the_ledger_already_holds_is_demonstrated_by_its_seq(self, db):
        # The branch a real race reaches: another writer landed this exact event between the
        # duplicate check and the insert, so the demonstration is the seq it already has.
        payload = prepsup.column()
        first = writer.append_event(
            db,
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=payload,
            operation_id="op-1",
        )
        event = ev.build_event(
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=payload,
            operation_id="op-1",
        )
        demonstration = writer._demonstrate_conflict(db, [event])
        assert demonstration is not None
        assert f"ledger_seq {first.ledger_seq}" in demonstration

    def test_an_undemonstrated_refusal_is_not_called_stale(self, db, monkeypatch):
        # A NOT NULL violation: the database refuses, and no business key is held by anyone.
        real = projector._campaign_record_row

        def blank_pass_kind(event):
            table, row = real(event)
            return table, {**row, "pass_kind": None}

        monkeypatch.setattr(projector, "_campaign_record_row", blank_pass_kind)
        with pytest.raises(writer.WriterError) as caught:
            writer.append_event_group(
                db,
                [
                    entry(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column(), "op-1"),
                    entry(
                        ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
                        modes.accepted_payload(),
                        modes.CAMPAIGN_COMMAND_ID,
                    ),
                ],
            )
        message = str(caught.value)
        assert message.startswith(writer.LEDGER_INTEGRITY_ERROR)
        assert writer.COMMAND_STALE not in message
        assert event_count(db) == 0

    def test_the_driver_text_is_carried_but_never_read_as_taxonomy(self, db, monkeypatch):
        real = projector._campaign_record_row

        def blank_pass_kind(event):
            table, row = real(event)
            return table, {**row, "pass_kind": None}

        monkeypatch.setattr(projector, "_campaign_record_row", blank_pass_kind)
        with pytest.raises(writer.WriterError) as caught:
            writer.append_event_group(
                db, [entry(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column(), "op-1")]
            )
        # Carried for diagnosis, and the code was decided without it.
        assert isinstance(caught.value.__cause__, sqlite3.IntegrityError)
        assert str(caught.value).startswith(writer.LEDGER_INTEGRITY_ERROR)

    def test_nothing_is_demonstrated_against_a_ledger_that_holds_nothing(self, db):
        event = ev.build_event(
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=prepsup.column(),
            operation_id="op-1",
        )
        assert writer._demonstrate_conflict(db, [event]) is None


class TestSingleEventDuplicatePathIsUntouched:
    def test_a_re_append_is_still_an_idempotent_no_op(self, db):
        payload = prepsup.column()
        first = writer.append_event(
            db,
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=payload,
            operation_id="op-1",
        )
        again = writer.append_event(
            db,
            event_class=ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=payload,
            operation_id="op-1",
        )
        assert first.inserted is True
        assert again.inserted is False
        assert again.ledger_seq == first.ledger_seq
        assert event_count(db) == 1


# ==========================================================================
# The runner: a defect is not an outcome
# ==========================================================================


class TestRunnerSeparatesDefectFromRefusal:
    def test_a_record_refusal_still_closes_the_command(self, db):
        record = dict(prepsup.column())
        record["opened_at"] = "2026-01-01T00:00:00Z"  # the digest no longer reproduces
        outcome = runner.submit(db, seal_column_command(record), record=record)
        assert outcome.outcome == cmd.OUTCOME_REFUSED
        assert outcome.refusal_reason == cmd.REFUSAL_RECORD_REFUSED
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_a_defect_does_not_close_the_command(self, db, monkeypatch):
        record = prepsup.column()
        command = seal_column_command(record)
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_COLUMN_SEALED)
        with pytest.raises(projector.ProjectorDefect):
            runner.submit(db, command, record=record)
        with cx.read_session(db) as conn:
            accepted = conn.execute(
                "SELECT COUNT(*) c FROM campaign_commands_accepted"
            ).fetchone()["c"]
            terminated = conn.execute(
                "SELECT COUNT(*) c FROM campaign_commands_terminated"
            ).fetchone()["c"]
            still_open = [
                row["command_id"]
                for row in conn.execute("SELECT command_id FROM campaign_commands_open")
            ]
        assert accepted == 1
        assert terminated == 0
        assert still_open == [command[cmd.COMMAND_ID_FIELD]]

    def test_the_command_resumes_once_the_defect_is_fixed(self, db, monkeypatch):
        record = prepsup.column()
        command = seal_column_command(record)
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_COLUMN_SEALED)
        with pytest.raises(projector.ProjectorDefect):
            runner.submit(db, command, record=record)
        monkeypatch.undo()

        outcome = runner.submit(db, command, record=record)
        assert outcome.outcome == cmd.OUTCOME_COMPLETED
        assert outcome.replayed is False
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []
            assert (
                conn.execute("SELECT COUNT(*) c FROM campaign_columns").fetchone()["c"]
                == 1
            )
            # One acceptance, not two: the resume reused the intent already persisted.
            assert (
                conn.execute(
                    "SELECT COUNT(*) c FROM campaign_commands_accepted"
                ).fetchone()["c"]
                == 1
            )

    def test_the_defect_reaches_the_caller_unmasked(self, db, monkeypatch):
        record = prepsup.column()
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_COLUMN_SEALED)
        with pytest.raises(projector.ProjectionModeError, match="_CAMPAIGN_SPEC"):
            runner.submit(db, seal_column_command(record), record=record)


class TestNoNewRefusalVocabulary:
    def test_the_refusal_reasons_tuple_is_unchanged(self):
        # A refusal is a recorded business outcome; a technical state is not one, so none of
        # the writer's codes may appear here.
        assert cmd.REFUSAL_REASONS == (
            "LADDER_CLOSED",
            "NEXT_READING_REFUSED",
            "ORDINAL_UNAVAILABLE",
            "PRECONDITION_UNMET",
            "RECORD_REFUSED",
            "SPECIFICATION_DIGEST_MISMATCH",
        )

    def test_no_writer_code_is_a_refusal_reason(self):
        for code in (
            writer.COMMAND_STALE,
            writer.LEDGER_INTEGRITY_ERROR,
            writer.EVENT_CLASS_NOT_ADMITTED,
        ):
            assert code not in cmd.REFUSAL_REASONS

    def test_the_writer_codes_are_distinct(self):
        codes = (
            writer.COMMAND_STALE,
            writer.LEDGER_INTEGRITY_ERROR,
            writer.EVENT_CLASS_NOT_ADMITTED,
        )
        assert len(set(codes)) == len(codes)
