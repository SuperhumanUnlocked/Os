# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Backup, Docking and Integrity Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerBackupTests"
# FilePath: "tests/e3/test_ledger_backup.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The DbSpec surfaces and its three role arms, classification completeness and the
#   unclassified-column abort, snapshot consistency under a concurrent append, staged
#   publication, the strict refusal, and export -> restore -> integrity round trips.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-backup-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "Gepetto.Persistence"]
# DependsOn: ["pip:pytest"]
# ---

"""The export contract's whole claim is that the manifest describes a state that existed, so
the test that matters most appends DURING the export and proves the new event landed beyond
the watermark rather than half inside it.

Staged publication is tested by breaking it on purpose: an export that fails after writing
staging must leave the previous watermark and pointer exactly as they were.
"""

import json

import pytest

from Gepetto.E3.llmac.ledger import backup
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import integrity
from Gepetto.E3.llmac.ledger import views
from Gepetto.persistence.classification import (
    ClassificationError,
    introspect_schema,
    load_manifest,
)
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY
from Gepetto.persistence.identity import stamp_identity

from . import ledger_test_support as lts

SPEC = DEFAULT_DB_REGISTRY["llmac"]
MANIFEST_PATH = SPEC.manifest_path


def seeded_ledger(tmp_path, name="llmac.db"):
    """A stamped, migrated ledger holding a few events of several classes."""
    db = lts.ledger_db(tmp_path, name)
    stamp_identity(db, db_role="llmac_ledger", schema_owner="E3", created_from="test")
    lts.seed_multi_class_ledger(db)
    return db


@pytest.fixture
def db(tmp_path):
    return seeded_ledger(tmp_path)


@pytest.fixture
def exported(tmp_path, db):
    root = tmp_path / "backups"
    result = backup.export_snapshot(db, root, manifest_path=MANIFEST_PATH)
    return db, root, result


class TestDocking:
    def test_the_dbspec_names_the_ledger(self):
        assert SPEC.db_role == "llmac_ledger"
        assert SPEC.schema_owner == "E3"
        assert SPEC.db_path.name == "llmac.db"
        assert SPEC.migrations_dir.name == "migrations"

    def test_the_baseline_lives_in_backups_never_in_seeds(self):
        assert SPEC.baseline_path.parent.name == "backups"
        assert "seeds" not in SPEC.baseline_path.parts
        assert SPEC.seeds_dir is None

    def test_the_spec_surfaces_an_expected_version(self):
        from Gepetto.persistence.db_registry import expected_version

        # Derived, never declared: the highest version on disk, which for a contiguous set
        # is the file count. Asserting a literal here would survive a lost migration file.
        on_disk = sorted(SPEC.migrations_dir.glob("*.sql"))
        assert on_disk
        assert expected_version(SPEC) == len(on_disk)

    def test_the_registry_exposes_llmac_to_the_db_flag(self):
        assert "llmac" in DEFAULT_DB_REGISTRY

    def test_status_resolves_the_role(self, db):
        from Gepetto.persistence.identity import verify_identity, IdentityState

        identity = verify_identity(db, expected_role="llmac_ledger", expected_owner="E3")
        assert identity.state is IdentityState.OK


class TestRoleArms:
    def _context(self, db):
        from Gepetto.persistence import cli as pcli

        spec = type(SPEC)(
            name="llmac", db_path=db, migrations_dir=SPEC.migrations_dir, seeds_dir=None,
            db_role="llmac_ledger", schema_owner="E3",
            manifest_path=SPEC.manifest_path, baseline_path=SPEC.baseline_path,
        )
        return pcli._recovery_context(spec, 5)

    def test_recovery_offers_snapshot_restore(self, db):
        assert self._context(db).capability.snapshot_restore is True

    def test_the_seed_arm_is_present_rather_than_absent(self, db):
        ctx = self._context(db)
        assert ctx.capability.seed_restore is True
        assert ctx.seed_restore is not None

    def test_the_seed_arm_refuses_out_loud(self, db):
        outcome = self._context(db).seed_restore(db)
        assert outcome.ok is False
        assert "no synthetic seed" in outcome.detail
        assert "llmac restore" in outcome.detail

    def test_the_semantic_gate_is_ledger_integrity(self, db):
        from Gepetto.persistence import cli as pcli

        spec = type(SPEC)(
            name="llmac", db_path=db, migrations_dir=SPEC.migrations_dir, seeds_dir=None,
            db_role="llmac_ledger", schema_owner="E3",
            manifest_path=SPEC.manifest_path, baseline_path=SPEC.baseline_path,
        )
        checks, ctx, guards, cleanup, faults = pcli._prepare_semantic_gate(
            spec, {"tables": {}}, DEFAULT_DB_REGISTRY
        )
        cleanup()
        assert faults == ()
        assert [type(c).__name__ for c in checks] == ["LedgerIntegrityCheck"]
        assert ctx.target_db == "llmac"

    def test_the_gate_arm_passes_on_a_sound_ledger(self, db):
        from Gepetto.persistence.seed_validation import SemanticOperation, SemanticValidationContext

        check = integrity.LedgerIntegrityCheck(db)
        ctx = SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="llmac", subject={}
        )
        assert check.check(ctx) == []

    def test_the_gate_arm_reports_a_fault_on_a_damaged_ledger(self, db):
        from Gepetto.persistence.seed_validation import (
            ExportGateFault,
            SemanticOperation,
            SemanticValidationContext,
        )

        with cx.migration_session(db) as conn:
            conn.execute("UPDATE events SET payload = '{\"tampered\":1}' WHERE ledger_seq = 1")
        faults = integrity.LedgerIntegrityCheck(db).check(
            SemanticValidationContext(
                operation=SemanticOperation.EXPORT, target_db="llmac", subject={}
            )
        )
        assert faults
        assert faults[0].code is ExportGateFault.LEDGER_INTEGRITY_FAILED
        assert faults[0].forceable is False


class TestClassification:
    def test_every_live_column_is_classified(self, db):
        manifest = load_manifest(MANIFEST_PATH)
        classified = {
            (t.table, c.column) for t in manifest.tables for c in t.columns
        }
        live = {
            (table, column)
            for table, columns in introspect_schema(db).items()
            for column in columns
        }
        assert live - classified == set()

    def test_every_column_is_backup_authoritative(self):
        manifest = load_manifest(MANIFEST_PATH)
        classes = {c.column_class for t in manifest.tables for c in t.columns}
        assert classes == {"backup-authoritative"}

    def test_the_bridge_resolved_marker_is_present_verbatim(self):
        text = MANIFEST_PATH.read_text(encoding="utf-8")
        assert (
            "# BRIDGE RESOLVED 2026-07-31 — vocabulary extended, export "
            "selection generalized (S2b AP-1); every authoritative column is "
            "backup-authoritative." in text
        )

    def test_the_manifest_declares_the_ledger_role(self):
        manifest = load_manifest(MANIFEST_PATH)
        assert manifest.db_role == "llmac_ledger"
        assert manifest.schema_owner == "E3"

    def test_an_unclassified_column_hard_aborts_the_export(self, db, tmp_path):
        """The gate that makes a new migration classify itself before it can be exported."""
        with cx.migration_session(db) as conn:
            conn.execute("ALTER TABLE devices ADD COLUMN invented_column TEXT")
        with pytest.raises(ClassificationError) as caught:
            backup.export_snapshot(db, tmp_path / "backups", manifest_path=MANIFEST_PATH)
        assert "invented_column" in str(caught.value)

    def test_the_hard_abort_publishes_nothing(self, db, tmp_path):
        with cx.migration_session(db) as conn:
            conn.execute("ALTER TABLE devices ADD COLUMN invented_column TEXT")
        root = tmp_path / "backups"
        with pytest.raises(ClassificationError):
            backup.export_snapshot(db, root, manifest_path=MANIFEST_PATH)
        assert backup.read_watermark(root) is None


class TestSnapshotConsistency:
    def test_the_watermark_matches_the_ledger_head(self, exported):
        db, _, result = exported
        with views.open_ledger(db) as conn:
            head = views.ledger_head(conn)
        assert result.watermark.exported_through_seq == head.ledger_seq
        assert result.watermark.event_count == head.event_count
        assert result.watermark.head_event_digest == head.head_event_digest

    def test_the_snapshot_survives_a_contending_writer(self, db, tmp_path):
        """What actually happens, and why the watermark is still sound.

        SQLite in journal mode declines to queue a writer behind an open read snapshot --
        it refuses immediately rather than waiting. So a concurrent append does not join
        the export half-way and does not block it either: the export completes on the
        state it opened with, and the append is simply retried afterwards, where it lands
        beyond the watermark and surfaces as unexported.
        """
        import sqlite3
        import threading

        root = tmp_path / "backups"
        with views.open_ledger(db) as conn:
            head_before = views.ledger_head(conn).ledger_seq

        contended, released = {}, threading.Event()

        def writer():
            released.wait(timeout=10)
            try:
                lts.append(
                    db, ev.CLASS_SOURCE_FACT_INGESTED,
                    lts.source_fact_payload("mid-export/record.json"),
                    stamp="2026-07-30T23:00:00+00:00",
                )
                contended["outcome"] = "committed"
            except sqlite3.OperationalError as exc:
                contended["outcome"] = str(exc)

        thread = threading.Thread(target=writer)
        thread.start()

        original = backup._read_watermark_fields

        def release_writer_mid_export(conn):
            fields = original(conn)
            released.set()
            thread.join(timeout=15)  # let the writer contend while we hold the snapshot
            return fields

        backup._read_watermark_fields = release_writer_mid_export
        try:
            result = backup.export_snapshot(db, root, manifest_path=MANIFEST_PATH)
        finally:
            backup._read_watermark_fields = original
            thread.join(timeout=15)

        # The snapshot is untouched by the contention, whichever way it resolved.
        assert result.watermark.exported_through_seq == head_before
        assert result.watermark.event_count == head_before
        assert contended["outcome"] == "database is locked"

        # And the append succeeds once the snapshot is released, beyond the watermark.
        after = lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED,
            lts.source_fact_payload("mid-export/record.json"),
            stamp="2026-07-30T23:00:00+00:00",
        )
        assert after.ledger_seq > result.watermark.exported_through_seq
        assert backup.unexported_count(db, root) == 1

    def test_the_export_never_blocks_on_its_own_read(self, db, tmp_path):
        """Two exports in a row work: the read transaction is always closed."""
        root = tmp_path / "backups"
        backup.export_snapshot(
            db, root, manifest_path=MANIFEST_PATH, exported_at="2026-07-30T12:00:00+00:00"
        )
        second = backup.export_snapshot(
            db, root, manifest_path=MANIFEST_PATH, exported_at="2026-07-30T13:00:00+00:00"
        )
        assert second.watermark.exported_through_seq > 0

    def test_unexported_is_zero_right_after_an_export(self, exported):
        db, root, _ = exported
        assert backup.unexported_count(db, root) == 0

    def test_a_later_append_shows_up_as_unexported(self, exported):
        db, root, _ = exported
        lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED,
            lts.source_fact_payload("later/record.json"), stamp="later",
        )
        assert backup.unexported_count(db, root) == 1

    def test_the_export_reads_under_one_explicit_transaction(self):
        source = (backup.__file__ and open(backup.__file__, encoding="utf-8").read())
        assert "BEGIN DEFERRED" in source
        assert "isolation_level=None" in cx._open.__doc__ or "isolation_level=None" in open(
            cx.__file__, encoding="utf-8"
        ).read()


class TestPublication:
    def test_the_bundle_verifies_after_publication(self, exported):
        _, _, result = exported
        manifest = backup.verify_bundle(result.bundle_dir)
        assert manifest["manifest_digest"] == result.watermark.manifest_digest

    def test_the_manifest_binds_all_four_watermark_fields(self, exported):
        _, _, result = exported
        manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        for field in (
            "exported_through_seq", "event_count", "manifest_digest", "head_event_digest"
        ):
            assert field in manifest

    def test_the_pointer_names_the_published_bundle(self, exported):
        _, root, result = exported
        pointer = json.loads(result.pointer_path.read_text(encoding="utf-8"))
        assert pointer["bundle"] == result.bundle_dir.name
        assert pointer["manifest_digest"] == result.watermark.manifest_digest

    def test_the_dbspec_baseline_path_names_a_real_file(self, exported):
        _, root, result = exported
        assert result.baseline_path == root / backup.BASELINE_NAME
        assert result.baseline_path.is_file()

    def test_no_staging_directory_survives(self, exported):
        _, root, _ = exported
        assert not any(p.name.startswith(backup.STAGING_PREFIX) for p in root.iterdir())

    def test_a_failure_during_staging_leaves_the_previous_watermark(self, db, tmp_path):
        root = tmp_path / "backups"
        first = backup.export_snapshot(db, root, manifest_path=MANIFEST_PATH)
        before = backup.read_watermark(root)

        original = backup.verify_bundle

        def explode(bundle_dir):
            raise backup.BackupError("injected staging failure")

        backup.verify_bundle = explode
        try:
            with pytest.raises(backup.BackupError, match="injected"):
                backup.export_snapshot(
                    db, root, manifest_path=MANIFEST_PATH,
                    exported_at="2027-01-01T00:00:00+00:00",
                )
        finally:
            backup.verify_bundle = original

        after = backup.read_watermark(root)
        assert after.manifest_digest == before.manifest_digest
        assert after.bundle == first.bundle_dir.name
        assert not any(p.name.startswith(backup.STAGING_PREFIX) for p in root.iterdir())

    def test_a_tampered_bundle_is_refused_by_verification(self, exported):
        _, _, result = exported
        result.baseline_path.write_text("{}", encoding="utf-8")
        bundle_baseline = result.bundle_dir / backup.BASELINE_NAME
        bundle_baseline.write_text("{}", encoding="utf-8")
        with pytest.raises(backup.BackupError, match="does not match its recorded digest"):
            backup.verify_bundle(result.bundle_dir)

    def test_a_bundle_is_written_once(self, db, tmp_path):
        root = tmp_path / "backups"
        backup.export_snapshot(
            db, root, manifest_path=MANIFEST_PATH, exported_at="2026-07-30T12:00:00+00:00"
        )
        with pytest.raises(backup.BackupError, match="written once"):
            backup.export_snapshot(
                db, root, manifest_path=MANIFEST_PATH, exported_at="2026-07-30T12:00:00+00:00"
            )

    def test_a_pointer_disagreeing_with_its_bundle_is_refused(self, exported):
        _, root, result = exported
        pointer = json.loads(result.pointer_path.read_text(encoding="utf-8"))
        pointer["manifest_digest"] = "0" * 64
        result.pointer_path.write_text(json.dumps(pointer), encoding="utf-8")
        with pytest.raises(backup.BackupError, match="the pointer names manifest"):
            backup.read_watermark(root)


class TestIntegrity:
    def test_a_sound_ledger_passes_all_six_checks(self, db):
        report = integrity.verify_ledger(db)
        assert report.passed
        assert [o.name for o in report.outcomes] == list(integrity.CHECKS)

    def test_a_tampered_payload_fails_the_digest_check(self, db):
        with cx.migration_session(db) as conn:
            conn.execute("UPDATE events SET payload = '{\"x\":1}' WHERE ledger_seq = 2")
        report = integrity.verify_ledger(db)
        assert not report.passed
        assert integrity.CHECK_EVENT_DIGESTS in [o.name for o in report.failed]

    def test_a_sequence_gap_is_caught(self, db):
        """A removed event leaves a hole an append-only store can never produce."""
        with cx.migration_session(db) as conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            digest = conn.execute(
                "SELECT event_digest FROM events WHERE ledger_seq = 5"
            ).fetchone()[0]
            for table in cx.PROJECTION_TABLES:
                conn.execute(f"DELETE FROM {table} WHERE origin_event_digest = ?", (digest,))
            conn.execute("DELETE FROM events WHERE ledger_seq = 5")
        report = integrity.verify_ledger(db)
        assert integrity.CHECK_SEQUENCE_CONTINUITY in [o.name for o in report.failed]

    def test_a_dangling_supersession_is_caught(self, db):
        with cx.migration_session(db) as conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                "UPDATE events SET supersedes_event_ref = ? WHERE supersedes_event_ref IS NOT NULL",
                ("9" * 64,),
            )
        report = integrity.verify_ledger(db)
        assert integrity.CHECK_SUPERSEDES_CHAINS in [o.name for o in report.failed]

    def test_a_broken_projection_fails_parity(self, db):
        with cx.migration_session(db) as conn:
            conn.execute("DELETE FROM runs")
        report = integrity.verify_ledger(db)
        assert integrity.CHECK_PROJECTION_PARITY in [o.name for o in report.failed]

    def test_verification_never_writes_to_the_ledger(self, db):
        import hashlib

        before = hashlib.sha256(db.read_bytes()).hexdigest()
        integrity.verify_ledger(db)
        assert hashlib.sha256(db.read_bytes()).hexdigest() == before

    def test_the_render_names_every_check(self, db):
        text = "\n".join(integrity.render(integrity.verify_ledger(db)))
        for name in integrity.CHECKS:
            assert name in text
        assert "INTEGRITY PASS" in text


class TestRestore:
    def test_a_verified_candidate_replaces_the_target(self, db, tmp_path):
        target = tmp_path / "restored" / "llmac.db"
        result = backup.restore_ledger(db, target)
        assert result.ok
        assert target.is_file()
        assert integrity.verify_ledger(target).passed

    def test_the_restore_is_a_whole_file_replace(self, db, tmp_path):
        import hashlib

        target = tmp_path / "restored" / "llmac.db"
        backup.restore_ledger(db, target)
        assert hashlib.sha256(target.read_bytes()).hexdigest() == hashlib.sha256(
            db.read_bytes()
        ).hexdigest()

    def test_an_existing_target_is_backed_up_before_replacement(self, db, tmp_path):
        target = seeded_ledger(tmp_path / "other", "target.db")
        result = backup.restore_ledger(db, target)
        assert result.ok
        assert result.preserved is not None
        assert result.preserved.is_file()

    def test_a_failing_candidate_never_touches_the_target(self, db, tmp_path):
        import hashlib

        target = seeded_ledger(tmp_path / "other", "target.db")
        before = hashlib.sha256(target.read_bytes()).hexdigest()
        with cx.migration_session(db) as conn:
            conn.execute("UPDATE events SET payload = '{\"x\":1}' WHERE ledger_seq = 1")
        result = backup.restore_ledger(db, target)
        assert result.ok is False
        assert "the live ledger was not touched" in result.detail
        assert hashlib.sha256(target.read_bytes()).hexdigest() == before

    def test_a_missing_candidate_is_refused(self, tmp_path):
        result = backup.restore_ledger(tmp_path / "absent.db", tmp_path / "target.db")
        assert result.ok is False
        assert "not found" in result.detail

    def test_the_round_trip_ends_in_a_parity_rebuild(self, db, tmp_path):
        from Gepetto.E3.llmac.ledger import projection_rebuild

        target = tmp_path / "restored" / "llmac.db"
        backup.restore_ledger(db, target)
        report = projection_rebuild.rebuild(target, tmp_path / "scratch")
        assert report.parity_ok
        assert report.source_untouched


class TestMigrationHandover:
    def test_a_write_command_refuses_while_a_migration_is_pending(self, tmp_path):
        from Gepetto.E3.llmac import cli
        from Gepetto.E3.llmac.ledger import ingest as ing

        # An incomplete lineage: nothing applied yet, so the whole baseline is pending.
        db = tmp_path / "behind.db"
        with pytest.raises(ing.IngestError, match="migration"):
            cli._require_migrated(db, None)

    def test_a_current_ledger_passes_the_check(self, db):
        from Gepetto.E3.llmac import cli

        cli._require_migrated(db, None)

    def test_the_refusal_names_the_migration_channel(self, tmp_path):
        from Gepetto.E3.llmac import cli
        from Gepetto.E3.llmac.ledger import ingest as ing

        db = tmp_path / "behind.db"
        with pytest.raises(ing.IngestError, match="persistence migrate --db llmac"):
            cli._require_migrated(db, None)

    def test_the_cli_no_longer_auto_applies_migrations(self):
        from Gepetto.E3.llmac import cli

        source = open(cli.__file__, encoding="utf-8").read()
        assert "apply_migrations" not in source

    def test_the_db_path_comes_from_the_dbspec(self):
        from Gepetto.E3.llmac import cli

        assert cli.LEDGER_DB_PATH == SPEC.db_path
        assert cli.LEDGER_BACKUP_ROOT == SPEC.baseline_path.parent


class TestStrictRefusal:
    """The stage-close hook: a stage cannot be closed while events sit outside the backup."""

    def _status(self, db, root, strict):
        import io

        from Gepetto.E3.llmac import cli

        out = io.StringIO()
        argv = ["ledger-status", "--db", str(db), "--out", str(root)]
        if strict:
            argv.append("--strict")
        return cli.main(argv, stdout=out), out.getvalue()

    def test_status_reports_a_clean_watermark(self, exported):
        db, root, result = exported
        code, text = self._status(db, root, strict=True)
        assert code == 0
        assert "unexported     0" in text
        assert result.watermark.manifest_digest in text

    def test_strict_refuses_while_an_event_is_unexported(self, exported):
        db, root, _ = exported
        lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED,
            lts.source_fact_payload("after/record.json"), stamp="after",
        )
        code, text = self._status(db, root, strict=True)
        assert code == 4
        assert "REFUSED" in text
        assert "beyond the watermark" in text

    def test_without_strict_the_same_state_only_reports(self, exported):
        db, root, _ = exported
        lts.append(
            db, ev.CLASS_SOURCE_FACT_INGESTED,
            lts.source_fact_payload("after/record.json"), stamp="after",
        )
        code, text = self._status(db, root, strict=False)
        assert code == 0
        assert "unexported     1" in text

    def test_an_unexported_ledger_with_no_watermark_counts_everything(self, db, tmp_path):
        code, text = self._status(db, tmp_path / "empty-backups", strict=False)
        assert code == 0
        assert "watermark      none published" in text
        assert "unexported     8" in text


class TestSidecarPreflight:
    """A -wal/-shm sidecar means part of the database is outside the file being copied."""

    def sidecar(self, db, suffix="-wal"):
        path = db.with_name(db.name + suffix)
        path.write_bytes(b"")
        return path

    def test_export_refuses_when_a_wal_sidecar_is_present(self, tmp_path, db):
        wal = self.sidecar(db)
        with pytest.raises(backup.BackupError, match="WAL sidecar present"):
            backup.export_snapshot(db, tmp_path / "backups", manifest_path=MANIFEST_PATH)
        assert str(wal) in self._message(tmp_path, db)

    def _message(self, tmp_path, db):
        try:
            backup.export_snapshot(db, tmp_path / "b2", manifest_path=MANIFEST_PATH)
        except backup.BackupError as exc:
            return str(exc)
        return ""

    def test_export_refuses_on_a_shm_sidecar_too(self, tmp_path, db):
        self.sidecar(db, "-shm")
        with pytest.raises(backup.BackupError, match="WAL sidecar present"):
            backup.export_snapshot(db, tmp_path / "backups", manifest_path=MANIFEST_PATH)

    def test_export_writes_nothing_when_it_refuses(self, tmp_path, db):
        self.sidecar(db)
        root = tmp_path / "backups"
        with pytest.raises(backup.BackupError):
            backup.export_snapshot(db, root, manifest_path=MANIFEST_PATH)
        assert not root.exists()

    def test_restore_refuses_a_candidate_with_a_sidecar(self, tmp_path, db):
        target = seeded_ledger(tmp_path / "live", "llmac.db")
        before = target.read_bytes()
        self.sidecar(db)
        result = backup.restore_ledger(db, target)
        assert result.ok is False
        assert "candidate" in result.detail
        assert target.read_bytes() == before

    def test_restore_refuses_a_target_with_a_sidecar(self, tmp_path, db):
        target = seeded_ledger(tmp_path / "live", "llmac.db")
        before = target.read_bytes()
        self.sidecar(target)
        result = backup.restore_ledger(db, target)
        assert result.ok is False
        assert "target" in result.detail
        assert target.read_bytes() == before

    def test_the_refusal_names_the_sidecar_path(self, tmp_path, db):
        target = seeded_ledger(tmp_path / "live", "llmac.db")
        wal = self.sidecar(target)
        assert str(wal) in backup.restore_ledger(db, target).detail

    def test_restore_preserves_nothing_when_it_refuses(self, tmp_path, db):
        target = seeded_ledger(tmp_path / "live", "llmac.db")
        self.sidecar(target)
        backup.restore_ledger(db, target)
        assert list(target.parent.glob("*.pre_restore-*")) == []
        assert list(target.parent.glob("*.incoming")) == []

    def test_a_clean_pair_still_exports_and_restores(self, tmp_path, db):
        result = backup.export_snapshot(db, tmp_path / "backups", manifest_path=MANIFEST_PATH)
        assert result.manifest_path.is_file()
        assert result.watermark.event_count > 0
        target = seeded_ledger(tmp_path / "live", "llmac.db")
        assert backup.restore_ledger(db, target).ok is True
        assert backup.find_sidecars(db) == []


class TestRestoreLineageGate:
    """A candidate can be internally perfect and still belong to another schema. The framework
    snapshot path already gates on the version; before this, ledger restore did not, so the
    two routes held the same file to two standards."""

    EPOCH = "test-epoch-alpha"

    def target(self, tmp_path):
        return seeded_ledger(tmp_path / "live", "llmac.db")

    def fingerprint(self, path):
        import hashlib

        stat = path.stat()
        return stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()

    def residue(self, path):
        return (
            sorted(path.parent.glob("*.incoming")),
            sorted(path.parent.glob("*.pre_restore-*")),
        )

    def set_meta(self, db, key, value):
        with cx.migration_session(db) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO ledger_meta (key, value) VALUES (?, ?)", (key, value)
            )

    def bump_migration_version(self, db, version=99):
        with cx.migration_session(db) as conn:
            conn.execute(
                "INSERT INTO _schema_version (version, applied_at, description) "
                "VALUES (?, ?, ?)",
                (version, "2026-08-01T00:00:00Z", "lineage gate test"),
            )

    def tamper(self, db):
        with cx.migration_session(db) as conn:
            conn.execute("UPDATE events SET payload = '{}' WHERE ledger_seq = 1")

    def break_lineage(self, db, kind, monkeypatch):
        from Gepetto.E3.llmac.ledger import projector

        if kind == "epoch":
            monkeypatch.setattr(backup, "EXPECTED_SCHEMA_EPOCH", self.EPOCH)
        elif kind == "migration":
            self.bump_migration_version(db)
        else:
            self.set_meta(db, projector.META_KEY_PROJECTION_VERSION, "99")

    def test_the_epoch_names_the_lineage_the_baseline_writes(self, db):
        # The two arrive independently: the constant here, the row from the baseline SQL.
        assert backup.EXPECTED_SCHEMA_EPOCH
        with cx.read_session(db) as conn:
            assert (
                cx.read_meta(conn, backup.META_KEY_SCHEMA_EPOCH)
                == backup.EXPECTED_SCHEMA_EPOCH
            )

    def test_a_fresh_ledger_matches_on_all_three(self, db):
        checks = backup.read_lineage(db)
        assert [c.name for c in checks] == [
            "schema epoch",
            "migration version",
            "projection schema version",
        ]
        assert all(c.matches for c in checks)

    def test_a_pre_collapse_candidate_carries_no_epoch_and_is_refused(self, db, tmp_path):
        # What a ledger built before the collapse looks like: the key simply is not there.
        with cx.migration_session(db) as conn:
            conn.execute(
                "DELETE FROM ledger_meta WHERE key = ?", (backup.META_KEY_SCHEMA_EPOCH,)
            )
        target = self.target(tmp_path)
        before = self.fingerprint(target)
        result = backup.restore_ledger(db, target)
        assert result.ok is False
        assert "schema epoch" in result.detail
        assert "absent" in result.detail
        assert self.fingerprint(target) == before
        assert self.residue(target) == ([], [])

    def test_the_migration_check_reads_the_frameworks_own_expectation(self, db):
        from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version

        assert backup.read_lineage(db)[1].expected == expected_version(
            DEFAULT_DB_REGISTRY["llmac"]
        )

    def test_the_projection_check_reads_the_projectors_pin(self, db):
        from Gepetto.E3.llmac.ledger import projector

        assert backup.read_lineage(db)[2].expected == projector.PROJECTION_SCHEMA_VERSION

    def test_a_matching_candidate_restores(self, db, tmp_path):
        assert backup.restore_ledger(db, self.target(tmp_path)).ok is True

    def test_a_candidate_with_another_epoch_is_refused(self, db, tmp_path, monkeypatch):
        monkeypatch.setattr(backup, "EXPECTED_SCHEMA_EPOCH", self.EPOCH)
        self.set_meta(db, backup.META_KEY_SCHEMA_EPOCH, "some-other-lineage")
        result = backup.restore_ledger(db, self.target(tmp_path))
        assert result.ok is False
        assert "some-other-lineage" in result.detail

    def test_a_candidate_with_the_matching_epoch_restores(self, db, tmp_path, monkeypatch):
        monkeypatch.setattr(backup, "EXPECTED_SCHEMA_EPOCH", self.EPOCH)
        self.set_meta(db, backup.META_KEY_SCHEMA_EPOCH, self.EPOCH)
        assert backup.restore_ledger(db, self.target(tmp_path)).ok is True

    def test_a_migration_version_mismatch_is_refused(self, db, tmp_path):
        self.bump_migration_version(db)
        result = backup.restore_ledger(db, self.target(tmp_path))
        assert result.ok is False
        assert "migration version" in result.detail
        assert "99" in result.detail

    def test_a_projection_version_mismatch_is_refused(self, db, tmp_path):
        from Gepetto.E3.llmac.ledger import projector

        self.set_meta(db, projector.META_KEY_PROJECTION_VERSION, "99")
        result = backup.restore_ledger(db, self.target(tmp_path))
        assert result.ok is False
        assert "projection schema version" in result.detail
        assert "99" in result.detail

    @pytest.mark.parametrize("kind", ["epoch", "migration", "projection"])
    def test_every_refusal_names_both_values_and_the_untouched_ledger(
        self, db, tmp_path, monkeypatch, kind
    ):
        self.break_lineage(db, kind, monkeypatch)
        detail = backup.restore_ledger(db, self.target(tmp_path)).detail
        assert "candidate" in detail
        assert "this code expects" in detail
        assert "the live ledger was not touched" in detail

    @pytest.mark.parametrize("kind", ["epoch", "migration", "projection"])
    def test_a_lineage_refusal_moves_not_one_byte(self, db, tmp_path, monkeypatch, kind):
        target = self.target(tmp_path)
        self.break_lineage(db, kind, monkeypatch)
        before = self.fingerprint(target)
        assert backup.restore_ledger(db, target).ok is False
        assert self.fingerprint(target) == before

    @pytest.mark.parametrize("kind", ["epoch", "migration", "projection"])
    def test_a_lineage_refusal_leaves_no_staging_or_preserved_copy(
        self, db, tmp_path, monkeypatch, kind
    ):
        target = self.target(tmp_path)
        self.break_lineage(db, kind, monkeypatch)
        result = backup.restore_ledger(db, target)
        assert result.ok is False
        assert result.preserved is None
        assert self.residue(target) == ([], [])

    def test_lineage_is_decided_before_the_integrity_replay(self, db, tmp_path):
        # Both wrong: the cheap metadata read must be what answers, not the full rebuild.
        self.bump_migration_version(db)
        self.tamper(db)
        detail = backup.restore_ledger(db, self.target(tmp_path)).detail
        assert "migration version" in detail
        assert "integrity" not in detail

    def test_the_sidecar_check_still_comes_first(self, db, tmp_path):
        # Unchanged precedence: a sidecar is a statement about the copy, not about the schema.
        self.bump_migration_version(db)
        db.with_name(db.name + "-wal").write_bytes(b"")
        detail = backup.restore_ledger(db, self.target(tmp_path)).detail
        assert "WAL sidecar" in detail
        assert "migration version" not in detail

    def clear_migration_version(self, db):
        """An incomplete lineage: a real ledger that never recorded which baseline built it."""
        with cx.migration_session(db) as conn:
            conn.execute("DELETE FROM _schema_version")

    def test_an_incomplete_lineage_is_refused(self, db, tmp_path):
        self.clear_migration_version(db)
        result = backup.restore_ledger(db, self.target(tmp_path))
        assert result.ok is False
        assert "migration version" in result.detail
        assert "absent" in result.detail

    def test_an_incomplete_lineage_refusal_moves_not_one_byte(self, db, tmp_path):
        target = self.target(tmp_path)
        self.clear_migration_version(db)
        before = self.fingerprint(target)
        assert backup.restore_ledger(db, target).ok is False
        assert self.fingerprint(target) == before
        assert self.residue(target) == ([], [])

    def test_an_unreadable_candidate_is_still_named_as_such(self, tmp_path):
        candidate = tmp_path / "junk.db"
        candidate.write_bytes(b"not a database at all")
        result = backup.restore_ledger(candidate, self.target(tmp_path))
        assert result.ok is False
        assert "unreadable" in result.detail
