# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Enforcement Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerEnforcementTests"
# FilePath: "tests/e3/test_ledger_enforcement.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Append-only as a measured property: per-mode authorizer denials across all five surfaces,
#   the scratch-only rebuild guard, no connection reuse, no raw writable connection exported,
#   append-only projections, and the database-level constraints behind them.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-enforcement-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""A denial is only worth asserting where the statement would otherwise have worked, so every
refusal below is checked against a database that really holds the rows the statement names.

The static scans are here rather than in a review checklist: `operation_id` must never be
generated inside the package, and no write may reach a business identity through an UPSERT.
Both are properties of the source, so the source is what gets read.
"""

import ast
import pathlib
import sqlite3

import pytest

from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts

LEDGER_DIR = pathlib.Path(cx.__file__).resolve().parent
LEDGER_SOURCES = tuple(sorted(LEDGER_DIR.glob("*.py")))

WRITABLE_SESSIONS = ("append_session", "rebuild_session", "migration_session")
ALL_SESSIONS = WRITABLE_SESSIONS + ("read_session", "restore_session")


@pytest.fixture
def seeded(tmp_path):
    """A ledger with a row in every authoritative table, so a denial is a real refusal."""
    db = lts.ledger_db(tmp_path)
    lts.seed_multi_class_ledger(db)
    return db


def _denied(conn, sql, params=()):
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        conn.execute(sql, params)


class TestAppendSurface:
    def test_the_spine_cannot_be_updated(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, "UPDATE events SET recorded_at = 'x'")

    def test_the_spine_cannot_be_deleted_from(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, "DELETE FROM events")

    def test_no_projection_can_be_mutated(self, seeded):
        with cx.append_session(seeded) as conn:
            for table in cx.PROJECTION_TABLES:
                _denied(conn, f"UPDATE {table} SET ledger_seq = 999")
                _denied(conn, f"DELETE FROM {table}")

    def test_every_authoritative_table_accepts_an_insert(self, seeded):
        """The complement of the denials: append is INSERT-only, not read-only."""
        with cx.append_session(seeded) as conn:
            for table in cx.AUTHORITATIVE_TABLES:
                with pytest.raises(sqlite3.DatabaseError) as caught:
                    conn.execute(f"INSERT INTO {table} (ledger_seq) VALUES (NULL)")
                assert "not authorized" not in str(caught.value), table

    def test_meta_is_not_writable_from_the_append_path(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, "INSERT INTO ledger_meta (key, value) VALUES ('k', 'v')")
            _denied(conn, "UPDATE ledger_meta SET value = '99'")

    def test_the_framework_version_table_is_not_writable(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, "DELETE FROM _schema_version")

    def test_no_ddl_from_the_append_path(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, "CREATE TABLE side(x)")
            _denied(conn, "DROP TABLE runs")
            _denied(conn, "ALTER TABLE runs ADD COLUMN x")
            _denied(conn, "DROP VIEW runs_effective")

    def test_no_pragma_from_the_append_path(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, "PRAGMA writable_schema = ON")

    def test_no_second_database_can_be_attached(self, seeded, tmp_path):
        with cx.append_session(seeded) as conn:
            _denied(conn, f"ATTACH DATABASE '{(tmp_path / 'other.db').as_posix()}' AS o")

    def test_reads_are_available(self, seeded):
        with cx.append_session(seeded) as conn:
            assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 8


class TestRebuildSurface:
    @pytest.fixture
    def scratch(self, tmp_path):
        path = cx.scratch_db_path(tmp_path / "s")
        path.parent.mkdir(parents=True, exist_ok=True)
        cx.apply_migrations(path)
        return path

    def test_the_spine_stays_insert_only(self, scratch):
        with cx.rebuild_session(scratch) as conn:
            _denied(conn, "UPDATE events SET recorded_at = 'x'")
            _denied(conn, "DELETE FROM events")

    def test_projections_are_writable(self, scratch):
        with cx.rebuild_session(scratch) as conn:
            for table in cx.PROJECTION_TABLES:
                conn.execute(f"DELETE FROM {table}")
                conn.execute(f"UPDATE {table} SET ledger_seq = 1")

    def test_the_live_ledger_cannot_be_opened_for_rebuild(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with pytest.raises(cx.LedgerConnectionError, match="scratch databases only"):
            with cx.rebuild_session(db):
                pass

    def test_the_scratch_name_shape_is_the_guard(self, tmp_path):
        path = cx.scratch_db_path(tmp_path)
        assert path.name.endswith(cx.SCRATCH_SUFFIX)
        cx.apply_migrations(path)
        with cx.rebuild_session(path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

    def test_no_ddl_from_the_rebuild_path(self, scratch):
        with cx.rebuild_session(scratch) as conn:
            _denied(conn, "CREATE TABLE side(x)")


class TestReadSurface:
    def test_every_write_is_refused(self, seeded):
        with cx.read_session(seeded) as conn:
            _denied(conn, "INSERT INTO runs (ledger_seq) VALUES (1)")
            _denied(conn, "UPDATE runs SET run_state = 'ABORTED'")
            _denied(conn, "DELETE FROM events")

    def test_views_are_readable(self, seeded):
        with cx.read_session(seeded) as conn:
            assert conn.execute("SELECT COUNT(*) FROM runs_effective").fetchone()[0] == 2

    def test_a_missing_database_is_a_clear_refusal(self, tmp_path):
        with pytest.raises(cx.LedgerConnectionError, match="not found"):
            with cx.read_session(tmp_path / "absent.db"):
                pass


class TestDeclaredSurfaces:
    def test_restore_is_declared_and_not_yet_built(self, seeded):
        with pytest.raises(NotImplementedError, match="atomic replace"):
            with cx.restore_session(seeded):
                pass

    def test_migration_is_the_only_ddl_surface(self, seeded):
        with cx.migration_session(seeded) as conn:
            conn.execute("CREATE TABLE side(x)")
            conn.execute("CREATE INDEX idx_side ON side(x)")

    def test_an_unknown_mode_is_refused(self, seeded):
        with pytest.raises(cx.LedgerConnectionError, match="unknown ledger connection mode"):
            cx._open(seeded, "readwrite")

    def test_the_mode_list_and_the_permission_tables_agree(self):
        assert set(cx.MODES) == {
            cx.MODE_APPEND,
            cx.MODE_REBUILD,
            cx.MODE_MIGRATION,
            cx.MODE_RESTORE,
            cx.MODE_RO,
        }
        writable_modes = set(cx.MODES) - {cx.MODE_RESTORE}
        assert set(cx._INSERT_ALLOWED) == writable_modes
        assert set(cx._MUTATE_ALLOWED) == writable_modes


class TestConnectionDiscipline:
    def test_nothing_is_pooled_across_calls(self, seeded):
        with cx.append_session(seeded) as first:
            with cx.append_session(seeded) as second:
                assert first is not second

    def test_a_connection_is_closed_when_its_session_ends(self, seeded):
        with cx.append_session(seeded) as conn:
            pass
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_a_failing_body_closes_the_connection_too(self, seeded):
        with pytest.raises(RuntimeError, match="boom"):
            with cx.append_session(seeded) as conn:
                raise RuntimeError("boom")
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_no_writable_connection_is_exported_unguarded(self, seeded):
        """Every writable surface hands out an authorizer-bound handle, never a raw one."""
        for name in WRITABLE_SESSIONS:
            path = seeded
            if name == "rebuild_session":
                path = cx.scratch_db_path(seeded.parent)
                cx.apply_migrations(path)
            with getattr(cx, name)(path) as conn:
                with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                    conn.execute(
                        f"ATTACH DATABASE '{(seeded.parent / 'x.db').as_posix()}' AS x"
                    )

    def test_the_module_exports_no_bare_connection_factory(self):
        public = {n for n in dir(cx) if not n.startswith("_")}
        assert "connect" not in public
        assert not {n for n in public if n.endswith("_connection")}
        assert set(ALL_SESSIONS) <= public


class TestAppendOnlyProjections:
    def test_a_successor_is_a_new_row_and_the_earlier_one_survives(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        run_id = lts.new_run_id()
        first = lts.append(
            db, ev.CLASS_RUN_RECORDED, lts.run_payload(run_id, run_state="RUNNING", run_validity=None)
        )
        lts.append(
            db,
            ev.CLASS_RUN_RECORDED,
            lts.run_payload(run_id),
            supersedes_event_ref=first.event_digest,
            stamp="2026-07-30T11:00:00+00:00",
        )
        with cx.read_session(db) as conn:
            rows = conn.execute(
                "SELECT run_state, origin_event_digest FROM runs ORDER BY ledger_seq"
            ).fetchall()
        assert [row["run_state"] for row in rows] == ["RUNNING", "COMPLETED"]
        assert rows[0]["origin_event_digest"] != rows[1]["origin_event_digest"]

    def test_every_projection_row_names_its_origin_event(self, seeded):
        with cx.read_session(seeded) as conn:
            for table in cx.PROJECTION_TABLES:
                orphans = conn.execute(
                    f"SELECT COUNT(*) FROM {table} p WHERE NOT EXISTS ("
                    f"  SELECT 1 FROM events e WHERE e.event_digest = p.origin_event_digest)"
                ).fetchone()[0]
                assert orphans == 0, table

    def test_the_package_writes_no_upsert(self):
        for source in LEDGER_SOURCES:
            text = source.read_text(encoding="utf-8").upper()
            for construct in ("ON CONFLICT", "INSERT OR REPLACE", "REPLACE INTO", "UPSERT"):
                assert construct not in text, f"{source.name} contains {construct}"

    def test_only_the_rebuild_surface_may_mutate_anything(self):
        mutating = {
            mode for mode, tables in cx._MUTATE_ALLOWED.items() if tables
        }
        assert mutating == {cx.MODE_REBUILD, cx.MODE_MIGRATION}
        assert cx.EVENTS_TABLE not in cx._MUTATE_ALLOWED[cx.MODE_REBUILD]


class TestOperationIdIsNeverGenerated:
    def test_no_identifier_generator_is_imported(self):
        """A retry must reuse the caller's operation_id, so nothing here can mint one."""
        for source in LEDGER_SOURCES:
            tree = ast.parse(source.read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[0])
            assert not imported & {"uuid", "random", "secrets"}, source.name

    def test_the_writer_signature_takes_the_operation_id_from_the_caller(self):
        from Gepetto.E3.llmac.ledger import writer

        source = pathlib.Path(writer.__file__).read_text(encoding="utf-8")
        assert "operation_id: object | None = None" in source


class TestDatabaseLevelConstraints:
    """Defence in depth: the constraints hold even against a statement the writer never issues."""

    def test_the_identity_matrix_is_a_database_constraint(self, seeded):
        with cx.migration_session(seeded) as conn:
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                conn.execute(
                    "INSERT INTO events (event_digest, payload_digest, event_class, "
                    "event_schema_version, authority_ref, operation_id, payload, recorded_at) "
                    "VALUES (?, ?, 'RUN_RECORDED', 1, ?, 'op-1', '{}', 't')",
                    ("9" * 64, "8" * 64, lts.RUN_AUTHORITY),
                )

    def test_a_decision_without_an_operation_id_is_refused_by_the_database(self, seeded):
        with cx.migration_session(seeded) as conn:
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                conn.execute(
                    "INSERT INTO events (event_digest, payload_digest, event_class, "
                    "event_schema_version, authority_ref, payload, recorded_at) "
                    "VALUES (?, ?, 'RETENTION_RECORDED', 1, ?, '{}', 't')",
                    ("7" * 64, "6" * 64, lts.OPERATOR_AUTHORITY),
                )

    def test_the_admission_foreign_key_fires(self, seeded):
        # A constraint that exists but is not enforced is worse than none: `foreign_keys=ON`
        # is set per connection, so the FK is only real if the driver actually refuses.
        with cx.migration_session(seeded) as conn:
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                conn.execute(
                    "INSERT INTO events (event_digest, payload_digest, event_class, "
                    "event_schema_version, authority_ref, operation_id, payload, recorded_at) "
                    "VALUES (?, ?, 'NOT_AN_ADMITTED_CLASS', 1, ?, 'op-1', '{}', 't')",
                    ("4" * 64, "3" * 64, lts.OPERATOR_AUTHORITY),
                )

    def test_a_retired_class_is_refused_by_the_database(self, seeded):
        for retired in ev.RESERVED_EVENT_CLASSES:
            with cx.migration_session(seeded) as conn:
                with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                    conn.execute(
                        "INSERT INTO events (event_digest, payload_digest, event_class, "
                        "event_schema_version, authority_ref, operation_id, payload, "
                        "recorded_at) VALUES (?, ?, ?, 1, ?, 'op-1', '{}', 't')",
                        ("5" * 64, "6" * 64, retired, lts.OPERATOR_AUTHORITY),
                    )

    def test_the_admission_table_is_not_writable_from_the_append_path(self, seeded):
        with cx.append_session(seeded) as conn:
            _denied(conn, f"INSERT INTO {cx.ADMISSION_TABLE} (event_class) VALUES ('X')")
            _denied(conn, f"DELETE FROM {cx.ADMISSION_TABLE}")

    def test_the_rebuild_surface_cannot_write_the_admission_table(self, tmp_path):
        # Structural today -- the table is outside _MUTATE_ALLOWED[MODE_REBUILD] -- but a
        # rebuild that could rewrite what the ledger admits would be deriving admission from
        # the events it is meant to constrain.
        scratch = cx.scratch_db_path(tmp_path / "probe")
        scratch.parent.mkdir(parents=True, exist_ok=True)
        cx.apply_migrations(scratch)
        with cx.rebuild_session(scratch) as conn:
            _denied(conn, f"INSERT INTO {cx.ADMISSION_TABLE} (event_class) VALUES ('X')")
            _denied(conn, f"DELETE FROM {cx.ADMISSION_TABLE}")
            _denied(conn, f"UPDATE {cx.ADMISSION_TABLE} SET event_class = 'X'")
            assert conn.execute(
                f"SELECT COUNT(*) FROM {cx.ADMISSION_TABLE}"
            ).fetchone()[0] == len(ev.EVENT_CLASSES)

    def test_a_rebuild_carries_the_admitted_classes_across_unchanged(self, seeded, tmp_path):
        from Gepetto.E3.llmac.ledger import projection_rebuild
        from Gepetto.E3.llmac.ledger import projector

        def admitted(path):
            with cx.read_session(path) as conn:
                return sorted(
                    r["event_class"]
                    for r in conn.execute(f"SELECT event_class FROM {cx.ADMISSION_TABLE}")
                )

        report = projection_rebuild.rebuild(seeded, tmp_path / "rebuild")
        assert report.parity_ok
        # Preserved by the migration that built the scratch database, never replayed into it.
        assert admitted(report.scratch_path) == admitted(seeded)
        assert cx.ADMISSION_TABLE not in projector.AUTHORITATIVE_TABLES

    def test_the_admission_table_is_not_a_projection(self):
        # Ledger metadata: never rebuilt from the spine, so it is not in the parity set.
        assert cx.ADMISSION_TABLE not in cx.PROJECTION_TABLES
        assert cx.ADMISSION_TABLE not in cx.AUTHORITATIVE_TABLES
        assert cx.ADMISSION_TABLE in cx.LEDGER_TABLES

    def test_the_event_digest_is_unique_in_the_database(self, seeded):
        with cx.read_session(seeded) as conn:
            digest = conn.execute("SELECT event_digest FROM events LIMIT 1").fetchone()[0]
        with cx.migration_session(seeded) as conn:
            with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
                conn.execute(
                    "INSERT INTO events (event_digest, payload_digest, event_class, "
                    "event_schema_version, authority_ref, payload, recorded_at) "
                    "VALUES (?, ?, 'RUN_RECORDED', 1, ?, '{}', 't')",
                    (digest, "5" * 64, lts.RUN_AUTHORITY),
                )

    def test_register_only_can_never_be_evidence(self, seeded):
        with cx.read_session(seeded) as conn:
            origin = conn.execute("SELECT event_digest FROM events LIMIT 1").fetchone()[0]
        with cx.migration_session(seeded) as conn:
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                conn.execute(
                    "INSERT INTO source_artifacts (origin_event_digest, ledger_seq, "
                    "artifact_ref, artifact_kind, provenance_status, evidence_eligible, "
                    "ingest_disposition) VALUES (?, 1, 'x', 'RAW_FILE', 'RAW_REGISTERED', "
                    "1, 'REGISTER_ONLY')",
                    (origin,),
                )

    def test_supersession_must_name_an_event_that_exists(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        from Gepetto.E3.llmac.ledger import writer

        with pytest.raises(writer.WriterError, match="names no event"):
            lts.append(
                db,
                ev.CLASS_RUN_RECORDED,
                lts.run_payload(lts.new_run_id()),
                supersedes_event_ref="4" * 64,
            )

    def test_a_projection_row_cannot_name_an_absent_event(self, seeded):
        with cx.migration_session(seeded) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                conn.execute(
                    "INSERT INTO devices (origin_event_digest, ledger_seq, device_id) "
                    "VALUES (?, 1, 'ghost')",
                    ("3" * 64,),
                )

    def test_a_failed_append_leaves_nothing_behind(self, tmp_path, monkeypatch):
        db = lts.ledger_db(tmp_path)
        from Gepetto.E3.llmac.ledger import projector

        def explode(conn, rows):
            raise RuntimeError("projection failed")

        monkeypatch.setattr(projector, "insert_projections", explode)
        with pytest.raises(RuntimeError, match="projection failed"):
            lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, lts.source_fact_payload())
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 0


class TestJournalModeEnforcement:
    """WAL splits the ledger across sidecars the single-file backup cannot carry (§3.7)."""

    def flip_to_wal(self, db):
        raw = sqlite3.connect(str(db))
        try:
            assert raw.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        finally:
            raw.close()
        return db

    def test_a_fresh_ledger_is_in_the_rollback_journal(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        raw = sqlite3.connect(str(db))
        try:
            assert raw.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        finally:
            raw.close()
        assert cx.JOURNAL_MODE == "delete"

    def mode_of(self, db):
        raw = sqlite3.connect(str(db))
        try:
            return raw.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            raw.close()

    def test_a_writable_open_converts_wal_back(self, tmp_path):
        # Writable modes set the pragma, so the conversion itself is the enforcement.
        for session in (cx.append_session, cx.migration_session):
            db = self.flip_to_wal(lts.ledger_db(tmp_path, f"{session.__name__}.db"))
            with session(db):
                pass
            assert self.mode_of(db) == "delete"

    def test_a_writable_open_refuses_when_the_conversion_is_blocked(self, tmp_path):
        db = self.flip_to_wal(lts.ledger_db(tmp_path))
        holder = sqlite3.connect(str(db), isolation_level=None)
        holder.execute("BEGIN")
        holder.execute("SELECT count(*) FROM events").fetchone()
        try:
            with pytest.raises(cx.LedgerConnectionError, match="journal_mode is 'wal'"):
                with cx.append_session(db):
                    pass
        finally:
            holder.execute("COMMIT")
            holder.close()

    def test_read_only_refuses_a_wal_database(self, tmp_path):
        db = self.flip_to_wal(lts.ledger_db(tmp_path))
        with pytest.raises(cx.LedgerConnectionError, match="journal_mode is 'wal'"):
            with cx.read_session(db):
                pass

    def test_the_refusal_names_the_found_mode_and_the_path(self, tmp_path):
        db = self.flip_to_wal(lts.ledger_db(tmp_path))
        with pytest.raises(cx.LedgerConnectionError) as caught:
            with cx.read_session(db):
                pass
        assert "'wal'" in str(caught.value)
        assert "'delete'" in str(caught.value)
        assert str(db) in str(caught.value)

    def test_rebuild_converts_a_wal_scratch_database(self, tmp_path):
        scratch = self.flip_to_wal(lts.ledger_db(tmp_path, "x.scratch.db"))
        with cx.rebuild_session(scratch):
            pass
        assert self.mode_of(scratch) == "delete"

    def test_read_only_verifies_and_never_switches_back(self, tmp_path):
        db = self.flip_to_wal(lts.ledger_db(tmp_path))
        with pytest.raises(cx.LedgerConnectionError):
            with cx.read_session(db):
                pass
        raw = sqlite3.connect(str(db))
        try:
            assert raw.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        finally:
            raw.close()

    def test_a_clean_ledger_stays_at_delete_through_an_open(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with cx.append_session(db):
            pass
        assert self.mode_of(db) == "delete"

    def test_the_happy_path_is_unchanged(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        lts.append(db, ev.CLASS_SOURCE_FACT_INGESTED, lts.source_fact_payload())
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 1
