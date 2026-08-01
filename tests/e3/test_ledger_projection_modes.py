# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Projection Mode Conformance Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerProjectionModes"
# FilePath: "tests/e3/test_ledger_projection_modes.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The projection-mode conformance estate: one mode per admitted class, the spec maps bound
#   to the class families that own them, the stored event_class CHECK crossed against the
#   Python vocabulary, and the fail-closed proof that a class with no dispatch entry refuses
#   instead of committing an invisible event.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-projection-modes-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The defect these tests close is silence, so nearly every assertion here counts rows AFTER a
refusal rather than reading the exception alone. An append that raised and still wrote, or a
class that projected nothing and was accepted, are the same failure seen from two sides.

Registration is asserted against the family that owns it -- `_CAMPAIGN_SPEC` against
`CAMPAIGN_RECORD_CLASSES`, `_COMMAND_SPEC` against `CAMPAIGN_COMMAND_CLASSES` -- never against
`EVENT_CLASSES`. Equality with the full class list is asserted only where it is actually true:
the mode map, and the stored CHECK.
"""

import re

import pytest

from Gepetto.E3.llmac.contracts import launch_admission_v1 as la
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import writer

from . import campaign_cell_v1_test_support as cellsup
from . import campaign_preparation_v1_test_support as prepsup
from . import hypothesis_attempt_v1_test_support as attsup
from . import hypothesis_v1_test_support as hysup
from . import ledger_test_support as lts
from . import window_handoff_v1_test_support as whsup


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def event_count(db):
    with cx.read_session(db) as conn:
        return conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]


# The enumerating CHECK on the column. The operation-id CHECK also names two classes, so an
# unanchored search would read the identity matrix as if it were the class vocabulary.
_CLASS_CHECK_RE = re.compile(
    r"event_class\s+TEXT\s+NOT NULL\s+CHECK\s*\(\s*event_class\s+IN\s*\((?P<body>[^)]*)\)",
    re.IGNORECASE,
)


def stored_class_check(db):
    """The class set the database itself admits, read from the stored CREATE statement."""
    with cx.read_session(db) as conn:
        row = conn.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = 'events'"
        ).fetchone()
    assert row is not None, "the migrated ledger carries no events table"
    match = _CLASS_CHECK_RE.search(row["sql"])
    assert match is not None, "the events table carries no enumerating event_class CHECK"
    return set(re.findall(r"'([^']+)'", match.group("body")))


# ==========================================================================
# One valid event per admitted class
# ==========================================================================
# Built once here so the fail-closed cases and the positive round trip exercise the same
# payloads. The two campaign families need a caller-supplied operation_id; a command needs
# the operation_id to BE its command_id, which is what `_command_row` cross-checks.

CAMPAIGN_COMMAND_ID = "cmd-modes-1"


def accepted_payload():
    return {
        "command_id": CAMPAIGN_COMMAND_ID,
        "command_digest": "a" * 64,
        "command_schema_version": 1,
        "command_type": "SEAL_COLUMN",
        "target_kind": "COLUMN",
        "target_id": "c" * 64,
        "authority_ref": {"kind": "OPERATOR", "id": "mirko"},
        "preconditions": [
            {"name": "COLUMN_ABSENT", "as_read": None, "input_event_digest": None}
        ],
        "accepted_at": "2026-08-01T10:00:00Z",
    }


def terminated_payload(accepted_ref):
    return {
        "command_id": CAMPAIGN_COMMAND_ID,
        "accepted_event_ref": accepted_ref,
        "outcome": "COMPLETED",
        "refusal_reason": None,
        "produced": [],
        "terminated_at": "2026-08-01T10:00:05Z",
    }


def admission_record():
    return la.seal_admission(
        {
            "admission_schema_version": la.ADMISSION_SCHEMA_VERSION,
            la.HANDOFF_REF_FIELD: whsup.ROOT_A[la.RECORD_DIGEST_FIELD],
            la.RECORD_DIGEST_FIELD: None,
            "cell_id": whsup.ROOT_A["cell_id"],
            "visit": whsup.ROOT_A["visit"],
            "catalog_resolution_event_ref": "d" * 64,
            "descriptor_event_ref": "e" * 64,
            "observation_event_ref": "f" * 64,
            "requested_by_authority_ref": {"kind": "OPERATOR", "id": "operator:mirko"},
            "computed_by": {"consumer": "llmac-window-consumer", "rule_version": "v1"},
            "artifact_generation_admissible": True,
            "live_start_admissible": True,
            "refusal_reasons": [],
            "computed_at": "2026-08-01T12:00:00Z",
        }
    )


RUN_ID = "0197c4c0-3a00-7e5c-a143-bd8f601c3e77"

# class -> (payload factory, the projection tables that append must touch). The table sets are
# read off the payloads, not off the mode: a mode that silently changed what projects would
# otherwise still pass.
CLASS_FIXTURES = (
    (ev.CLASS_SPECIFICATION_AUTHORIZED, lts.specification_payload, {"devices"}),
    (ev.CLASS_SOURCE_FACT_INGESTED, lts.source_fact_payload, {"source_artifacts"}),
    (
        ev.CLASS_RUN_RECORDED,
        lambda: lts.run_payload(RUN_ID),
        {"runs", "subjects", "campaigns", "run_observations", "devices"},
    ),
    (
        ev.CLASS_EXTRACTION_CORRECTED,
        lambda: lts.correction_payload(RUN_ID),
        {"run_observations"},
    ),
    (
        ev.CLASS_INTERPRETATION_ADDED,
        lambda: lts.overlay_payload(RUN_ID, overlay_kind=ev.OVERLAY_IDENTITY_MIGRATION),
        {"overlay_records"},
    ),
    (
        ev.CLASS_RECLASSIFICATION_AUTHORIZED,
        lambda: lts.overlay_payload(RUN_ID),
        {"overlay_records"},
    ),
    (ev.CLASS_RETENTION_RECORDED, lts.retention_payload, {"overlay_records"}),
    (ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column, {"campaign_columns"}),
    (
        ev.CLASS_CANDIDATE_DECISION_SEALED,
        prepsup.candidate,
        {"campaign_candidate_decisions"},
    ),
    (ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell, {"campaign_cells"}),
    (ev.CLASS_HYPOTHESIS_SEALED, lambda: hysup.H1, {"campaign_hypotheses"}),
    (
        ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED,
        lambda: attsup.AUTH_H1,
        {"campaign_hypothesis_authorizations"},
    ),
    (ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt, {"campaign_attempts"}),
    (ev.CLASS_WINDOW_HANDOFF_SEALED, lambda: whsup.ROOT_A, {"campaign_handoffs"}),
    (ev.CLASS_LAUNCH_ADMISSION_SEALED, admission_record, {"campaign_launch_admissions"}),
    (
        ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
        accepted_payload,
        {"campaign_commands_accepted"},
    ),
)

FIXTURED_CLASSES = {cls for cls, _p, _t in CLASS_FIXTURES} | {
    ev.CLASS_CAMPAIGN_COMMAND_TERMINATED
}

# An authorization resolves its ordinal from the hypothesis row inside the same transaction, so
# it cannot be the first event in a ledger. The only ordering the fixtures need.
PREREQUISITES: dict[str, tuple[tuple[str, object], ...]] = {
    ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED: (
        (ev.CLASS_HYPOTHESIS_SEALED, lambda: hysup.H1),
    ),
}


def append(db, event_class, payload):
    """One append with the class's own authority. Campaign classes carry the seal authority."""
    if event_class in ev.CAMPAIGN_CLASSES:
        operation_id = (
            CAMPAIGN_COMMAND_ID
            if event_class in ev.CAMPAIGN_COMMAND_CLASSES
            else f"op-{event_class.lower()}"
        )
        return writer.append_event(
            db,
            event_class=event_class,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=payload,
            operation_id=operation_id,
            recorded_at="2026-08-01T10:00:00+00:00",
        )
    return lts.append(db, event_class, payload)


# ==========================================================================
# The vocabulary
# ==========================================================================


class TestModeVocabulary:
    def test_the_vocabulary_is_closed_at_five(self):
        assert projector.PROJECTION_MODES == (
            "BLOCK_PROJECTION",
            "SEALED_RECORD",
            "COMMAND",
            "DIRECT_EVENT_VIEW",
            "EVENT_ONLY",
        )

    def test_every_admitted_class_carries_exactly_one_mode(self):
        # The one place equality with the whole class list is the true relationship: a class
        # the ledger admits but the projector cannot route is the defect itself.
        assert set(projector.PROJECTION_MODE) == set(ev.EVENT_CLASSES)
        for event_class in ev.EVENT_CLASSES:
            assert projector._require_mode(event_class) in projector.PROJECTION_MODES

    def test_a_class_the_ledger_does_not_admit_has_no_mode(self):
        assert "NOT_A_CLASS" not in projector.PROJECTION_MODE
        with pytest.raises(projector.ProjectionModeError, match="no projection mode"):
            projector._require_mode("NOT_A_CLASS")

    def test_the_sealed_record_mode_is_exactly_the_record_family(self):
        sealed = {
            cls
            for cls, mode in projector.PROJECTION_MODE.items()
            if mode == projector.MODE_SEALED_RECORD
        }
        assert sealed == set(ev.CAMPAIGN_RECORD_CLASSES)

    def test_the_command_mode_is_exactly_the_command_family(self):
        commands = {
            cls
            for cls, mode in projector.PROJECTION_MODE.items()
            if mode == projector.MODE_COMMAND
        }
        assert commands == set(ev.CAMPAIGN_COMMAND_CLASSES)

    def test_the_remaining_modes_cover_the_non_campaign_classes(self):
        base = set(ev.EVENT_CLASSES) - set(ev.CAMPAIGN_CLASSES)
        assigned = {
            cls
            for cls, mode in projector.PROJECTION_MODE.items()
            if mode
            in (projector.MODE_BLOCK_PROJECTION, projector.MODE_DIRECT_EVENT_VIEW)
        }
        assert assigned == base

    def test_a_block_projection_class_permits_at_least_one_block(self):
        # The mode's whole content: rows come from reserved blocks, so a class that may carry
        # none of them could never satisfy it.
        for cls, mode in projector.PROJECTION_MODE.items():
            if mode == projector.MODE_BLOCK_PROJECTION:
                assert ev.PERMITTED_BLOCKS[cls], cls

    def test_row_bearing_modes_are_the_two_that_carry_the_whole_fact(self):
        assert projector.ROW_BEARING_MODES == frozenset(
            {projector.MODE_SEALED_RECORD, projector.MODE_COMMAND}
        )

    def test_event_only_is_declared_and_currently_unpopulated(self):
        # Declaration is the only route in, so an empty set is a statement, not an oversight.
        assert projector.EVENT_ONLY_CLASSES == frozenset()
        assert projector.MODE_EVENT_ONLY not in set(projector.PROJECTION_MODE.values())


# ==========================================================================
# Registration
# ==========================================================================


class TestSpecRegistration:
    def test_the_campaign_spec_covers_the_record_family_and_nothing_else(self):
        assert set(projector._CAMPAIGN_SPEC) == set(ev.CAMPAIGN_RECORD_CLASSES)

    def test_the_command_spec_covers_the_command_family_and_nothing_else(self):
        assert set(projector._COMMAND_SPEC) == set(ev.CAMPAIGN_COMMAND_CLASSES)

    def test_the_two_spec_maps_are_disjoint(self):
        assert not set(projector._CAMPAIGN_SPEC) & set(projector._COMMAND_SPEC)

    def test_every_sealed_record_class_has_a_dispatch_entry(self):
        for cls, mode in projector.PROJECTION_MODE.items():
            if mode == projector.MODE_SEALED_RECORD:
                assert cls in projector._CAMPAIGN_SPEC, cls

    def test_every_command_class_has_a_dispatch_entry(self):
        for cls, mode in projector.PROJECTION_MODE.items():
            if mode == projector.MODE_COMMAND:
                assert cls in projector._COMMAND_SPEC, cls

    def test_every_table_a_spec_names_is_a_registered_projection(self):
        for _module, table, _fields in projector._CAMPAIGN_SPEC.values():
            assert table in cx.PROJECTION_TABLES, table
        for table, _fields in projector._COMMAND_SPEC.values():
            assert table in cx.PROJECTION_TABLES, table

    def test_every_table_a_spec_names_exists_after_a_fresh_migration(self, db):
        with cx.read_session(db) as conn:
            present = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table'"
                )
            }
        named = {t for _m, t, _f in projector._CAMPAIGN_SPEC.values()} | {
            t for t, _f in projector._COMMAND_SPEC.values()
        }
        assert named <= present, sorted(named - present)

    def test_every_spec_names_a_contract_module_that_can_digest_a_record(self):
        # The module name is resolved by import at projection time, so a typo is invisible
        # until an append reaches it.
        from importlib import import_module

        for module_name, _table, _fields in projector._CAMPAIGN_SPEC.values():
            module = import_module(f"Gepetto.E3.llmac.contracts.{module_name}")
            assert callable(module.compute_record_digest), module_name


# ==========================================================================
# The stored CHECK
# ==========================================================================


class TestStoredClassCheck:
    """The Python vocabulary and the database's own are two lists that must be one."""

    def test_the_stored_check_admits_exactly_the_declared_classes(self, db):
        assert stored_class_check(db) == set(ev.EVENT_CLASSES)

    def test_no_declared_class_is_refused_by_the_database(self, db):
        # Spelled out separately from the equality: this direction is the silent one, because
        # a class Python admits and SQLite refuses fails only when someone appends it.
        missing = sorted(set(ev.EVENT_CLASSES) - stored_class_check(db))
        assert not missing, f"the events CHECK would refuse: {', '.join(missing)}"

    def test_the_database_admits_no_class_the_ledger_does_not_declare(self, db):
        extra = sorted(stored_class_check(db) - set(ev.EVENT_CLASSES))
        assert not extra, f"the events CHECK admits unknown class(es): {', '.join(extra)}"


# ==========================================================================
# Direct event views
# ==========================================================================


class TestDirectEventViews:
    def test_every_direct_event_view_class_names_at_least_one_view(self):
        for cls, mode in projector.PROJECTION_MODE.items():
            if mode == projector.MODE_DIRECT_EVENT_VIEW:
                assert projector.DIRECT_EVENT_VIEWS.get(cls), cls

    def test_only_direct_event_view_classes_name_views(self):
        for cls in projector.DIRECT_EVENT_VIEWS:
            assert projector.PROJECTION_MODE[cls] == projector.MODE_DIRECT_EVENT_VIEW

    def test_every_named_view_exists_after_a_fresh_migration(self, db):
        with cx.read_session(db) as conn:
            projector.verify_direct_event_views(conn)

    def test_the_named_view_actually_reads_that_class_off_the_spine(self, db):
        # Binds the declaration to the migration that justifies it: a view that did not filter
        # on the class would not make the class readable.
        with cx.read_session(db) as conn:
            for cls, views in projector.DIRECT_EVENT_VIEWS.items():
                for view in views:
                    sql = conn.execute(
                        "SELECT sql FROM sqlite_schema WHERE type = 'view' AND name = ?",
                        (view,),
                    ).fetchone()["sql"]
                    assert cls in sql, f"{view} does not name {cls}"
                    assert "FROM events" in sql, f"{view} does not read the spine"

    def test_a_missing_view_is_refused_rather_than_assumed(self, db, monkeypatch):
        monkeypatch.setitem(
            projector.DIRECT_EVENT_VIEWS,
            ev.CLASS_SPECIFICATION_AUTHORIZED,
            ("catalog_entries_that_never_existed",),
        )
        with cx.read_session(db) as conn:
            with pytest.raises(projector.ProjectionModeError, match="no read view"):
                projector.verify_direct_event_views(conn)

    def test_the_session_gate_carries_the_view_check(self, db, monkeypatch):
        monkeypatch.setitem(
            projector.DIRECT_EVENT_VIEWS,
            ev.CLASS_SPECIFICATION_AUTHORIZED,
            ("catalog_entries_that_never_existed",),
        )
        with cx.read_session(db) as conn:
            with pytest.raises(projector.ProjectionModeError, match="no read view"):
                projector.require_projection_version(conn)

    def test_the_version_mismatch_still_wins_over_the_view_check(self, db, monkeypatch):
        # Precedence matters: a mixed-version database must report that, not a symptom.
        monkeypatch.setattr(projector, "PROJECTION_SCHEMA_VERSION", 99)
        monkeypatch.setitem(
            projector.DIRECT_EVENT_VIEWS,
            ev.CLASS_SPECIFICATION_AUTHORIZED,
            ("catalog_entries_that_never_existed",),
        )
        with cx.read_session(db) as conn:
            with pytest.raises(
                projector.ProjectorError, match="projection_schema_version"
            ):
                projector.require_projection_version(conn)


# ==========================================================================
# Fail-closed dispatch
# ==========================================================================


class TestFailClosedDispatch:
    def _event(self, event_class, payload):
        kwargs = {"event_class": event_class, "payload": payload}
        if event_class in ev.CAMPAIGN_CLASSES:
            kwargs["authority_ref"] = ev.CAMPAIGN_SEAL_AUTHORITY
            kwargs["operation_id"] = (
                CAMPAIGN_COMMAND_ID
                if event_class in ev.CAMPAIGN_COMMAND_CLASSES
                else "op-1"
            )
        else:
            kwargs["authority_ref"] = lts.AUTHORITY_BY_CLASS[event_class]
            if event_class in ev.OPERATION_ID_MANDATORY:
                kwargs["operation_id"] = "op-1"
        return ev.build_event(**kwargs)

    def test_a_class_with_no_mode_refuses(self, monkeypatch):
        event = self._event(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column())
        monkeypatch.delitem(
            projector.PROJECTION_MODE, ev.CLASS_CAMPAIGN_COLUMN_SEALED
        )
        with pytest.raises(projector.ProjectionModeError, match="no projection mode"):
            projector.project_event(event, 1)

    def test_a_sealed_record_without_a_dispatch_entry_refuses(self, monkeypatch):
        event = self._event(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column())
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_COLUMN_SEALED)
        with pytest.raises(projector.ProjectionModeError, match="_CAMPAIGN_SPEC"):
            projector.project_event(event, 1)

    def test_a_command_without_a_dispatch_entry_refuses(self, monkeypatch):
        event = self._event(ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED, accepted_payload())
        monkeypatch.delitem(
            projector._COMMAND_SPEC, ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED
        )
        with pytest.raises(projector.ProjectionModeError, match="_COMMAND_SPEC"):
            projector.project_event(event, 1)

    def test_a_row_bearing_mode_that_produces_nothing_refuses(self, monkeypatch):
        # The obligation itself, independent of the spec maps: a SEALED_RECORD whose row
        # builder returned nothing is the invisible-event defect.
        event = self._event(ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column())
        monkeypatch.setattr(projector, "_sealed_record_rows", lambda _e: {})
        with pytest.raises(
            projector.ProjectionModeError, match="produced no projection row"
        ):
            projector.project_event(event, 1)

    def test_a_direct_event_view_class_with_no_view_refuses(self, monkeypatch):
        event = self._event(
            ev.CLASS_SPECIFICATION_AUTHORIZED, lts.specification_payload()
        )
        monkeypatch.delitem(
            projector.DIRECT_EVENT_VIEWS, ev.CLASS_SPECIFICATION_AUTHORIZED
        )
        with pytest.raises(projector.ProjectionModeError, match="no spine-reading view"):
            projector.project_event(event, 1)

    def test_event_only_is_refused_for_a_class_that_never_declared_it(
        self, monkeypatch
    ):
        event = self._event(ev.CLASS_RETENTION_RECORDED, lts.retention_payload())
        monkeypatch.setitem(
            projector.PROJECTION_MODE,
            ev.CLASS_RETENTION_RECORDED,
            projector.MODE_EVENT_ONLY,
        )
        with pytest.raises(
            projector.ProjectionModeError, match="EVENT_ONLY_CLASSES"
        ):
            projector.project_event(event, 1)

    def test_a_declared_event_only_class_that_projects_a_row_refuses(
        self, monkeypatch
    ):
        event = self._event(ev.CLASS_RETENTION_RECORDED, lts.retention_payload())
        monkeypatch.setitem(
            projector.PROJECTION_MODE,
            ev.CLASS_RETENTION_RECORDED,
            projector.MODE_EVENT_ONLY,
        )
        monkeypatch.setattr(
            projector,
            "EVENT_ONLY_CLASSES",
            frozenset({ev.CLASS_RETENTION_RECORDED}),
        )
        with pytest.raises(
            projector.ProjectionModeError, match="the spine is the only record"
        ):
            projector.project_event(event, 1)

    def test_an_unknown_mode_string_refuses(self, monkeypatch):
        monkeypatch.setitem(
            projector.PROJECTION_MODE, ev.CLASS_RETENTION_RECORDED, "INVENTED"
        )
        with pytest.raises(projector.ProjectionModeError, match="unknown projection mode"):
            projector._require_mode(ev.CLASS_RETENTION_RECORDED)

    def test_the_mode_error_is_a_projector_error(self):
        assert issubclass(projector.ProjectionModeError, projector.ProjectorError)


# ==========================================================================
# The defect, against a real ledger
# ==========================================================================


class TestMissingDispatchEntryWritesNothing:
    """The IST defect: a campaign class whose `_CAMPAIGN_SPEC` entry is absent used to commit
    with no projection row and no error. These are real appends against a real database."""

    def test_a_sealed_record_with_no_dispatch_entry_writes_no_event(
        self, db, monkeypatch
    ):
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_COLUMN_SEALED)
        with pytest.raises(projector.ProjectionModeError, match="_CAMPAIGN_SPEC"):
            append(db, ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column())
        assert event_count(db) == 0
        with cx.read_session(db) as conn:
            assert conn.execute("SELECT COUNT(*) c FROM campaign_columns").fetchone()["c"] == 0

    def test_a_command_with_no_dispatch_entry_writes_no_event(self, db, monkeypatch):
        monkeypatch.delitem(
            projector._COMMAND_SPEC, ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED
        )
        with pytest.raises(projector.ProjectionModeError, match="_COMMAND_SPEC"):
            append(db, ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED, accepted_payload())
        assert event_count(db) == 0

    def test_the_refusal_leaves_an_already_populated_ledger_untouched(
        self, db, monkeypatch
    ):
        append(db, ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column())
        before = event_count(db)
        assert before == 1
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_CELL_SEALED)
        with pytest.raises(projector.ProjectionModeError):
            append(db, ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell())
        assert event_count(db) == before

    def test_a_group_append_refuses_whole_when_one_member_has_no_entry(
        self, db, monkeypatch
    ):
        monkeypatch.delitem(projector._CAMPAIGN_SPEC, ev.CLASS_CAMPAIGN_CELL_SEALED)
        with pytest.raises(projector.ProjectionModeError):
            writer.append_event_group(
                db,
                [
                    {
                        "event_class": ev.CLASS_CAMPAIGN_COLUMN_SEALED,
                        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
                        "payload": prepsup.column(),
                        "operation_id": "op-a",
                    },
                    {
                        "event_class": ev.CLASS_CAMPAIGN_CELL_SEALED,
                        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
                        "payload": cellsup.cell(),
                        "operation_id": "op-b",
                    },
                ],
                recorded_at="2026-08-01T10:00:00+00:00",
            )
        assert event_count(db) == 0


# ==========================================================================
# Behaviour is unchanged
# ==========================================================================


class TestEveryClassStillProjectsWhatItDid:
    @pytest.mark.parametrize(
        "event_class,payload,tables",
        CLASS_FIXTURES,
        ids=[cls for cls, _p, _t in CLASS_FIXTURES],
    )
    def test_one_append_touches_exactly_its_own_projections(
        self, db, event_class, payload, tables
    ):
        for prior_class, prior_payload in PREREQUISITES.get(event_class, ()):
            append(db, prior_class, prior_payload())
        result = append(db, event_class, payload())
        assert result.inserted is True
        assert set(result.projection_rows) == tables

    def test_the_terminal_command_projects_against_its_accepted_event(self, db):
        accepted = append(db, ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED, accepted_payload())
        result = append(
            db,
            ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
            terminated_payload(accepted.event_digest),
        )
        assert set(result.projection_rows) == {"campaign_commands_terminated"}

    def test_the_catalog_shape_of_a_specification_projects_no_row(self, db):
        # DIRECT_EVENT_VIEW earning its name: this is what `catalog_entries` reads.
        result = append(
            db,
            ev.CLASS_SPECIFICATION_AUTHORIZED,
            lts.specification_payload(with_device=False),
        )
        assert result.inserted is True
        assert result.projection_rows == {}
        assert event_count(db) == 1

    def test_every_admitted_class_has_a_fixture_here(self):
        # Keeps the parametrization honest as the class list grows: a class added without a
        # fixture would otherwise be silently unexercised by this file.
        assert FIXTURED_CLASSES == set(ev.EVENT_CLASSES)

    def test_the_seeded_multi_class_ledger_still_projects_as_before(self, db):
        """The ten-event spine every other ledger estate builds on, counted whole. Any mode
        that quietly stopped projecting would move one of these numbers."""
        lts.seed_multi_class_ledger(db)
        with cx.read_session(db) as conn:
            counts = {
                table: conn.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]
                for table in cx.PROJECTION_TABLES
            }
            assert conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"] == 10
        assert counts == {
            **{table: 0 for table in cx.PROJECTION_TABLES},
            "subjects": 2,
            "campaigns": 2,
            "runs": 3,
            "run_observations": 16,
            "source_artifacts": 2,
            "devices": 4,
            "overlay_records": 3,
        }
