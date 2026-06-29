# ---
# Header_Standard: "V1.4"
# Title: "Pre-Migration Snapshot Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_snapshot.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the VACUUM INTO snapshot primitive, the runner pre-migration hook, and the migrate CLI wiring (BL-054 AP-3)."
# DocID: "a1b2c3d4e5f67890123456789abc110c"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for ``Gepetto.persistence.snapshot`` + the runner pre-migration hook +
the ``migrate`` CLI wiring (BL-054 AP-3).

Covers: snapshot creates a restorable copy; missing/empty DB -> None; a
non-SQLite file -> SnapshotError (not None); name-based retention prunes to
keep-N and never touches foreign files; the runner hook fires only for a real
apply with pending work, before any mutation; a hook failure aborts the
migration (fail-closed); and the CLI snapshots an existing DB but not a fresh
one.
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pytest

from Gepetto.persistence.cli import (
    DbSpec,
    _expected_version,
    cmd_migrate_up,
    cmd_recover,
    cmd_snapshot,
)
from Gepetto.persistence.snapshot_producer import (
    produce_auto_snapshot,
    produce_validated_snapshot,
)
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import (
    SnapshotError,
    newest_snapshot_age,
    snapshot_database,
)


def _make_db(path: Path, rows: int = 3) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.executemany(
        "INSERT INTO t (v) VALUES (?)", [(f"r{i}",) for i in range(rows)]
    )
    conn.commit()
    conn.close()


def _migrations(tmp_path: Path) -> Path:
    d = tmp_path / "migrations"
    d.mkdir(exist_ok=True)
    (d / "001_create_widgets.sql").write_text(
        "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT);",
        encoding="utf-8",
    )
    (d / "002_add_color.sql").write_text(
        "ALTER TABLE widgets ADD COLUMN color TEXT;", encoding="utf-8"
    )
    return d


# ==========================================================================
# Snapshot primitive
# ==========================================================================


class TestSnapshotPrimitive:
    def test_creates_restorable_copy(self, tmp_path):
        db = tmp_path / "x.db"
        _make_db(db, rows=3)
        snap = snapshot_database(
            db, tmp_path / "snaps", tag="t", schema_version=5
        )
        assert snap is not None and snap.exists()
        conn = sqlite3.connect(str(snap))
        n = conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]
        conn.close()
        assert n == 3

    def test_missing_db_returns_none(self, tmp_path):
        assert snapshot_database(
            tmp_path / "nope.db", tmp_path / "s", tag="t"
        ) is None

    def test_empty_db_returns_none(self, tmp_path):
        empty = tmp_path / "empty.db"
        empty.touch()  # zero bytes
        assert snapshot_database(empty, tmp_path / "s", tag="t") is None

    def test_non_sqlite_file_raises(self, tmp_path):
        junk = tmp_path / "junk.db"
        junk.write_bytes(b"not a database, just vibes")
        with pytest.raises(SnapshotError):
            snapshot_database(junk, tmp_path / "s", tag="t")

    def test_retention_keeps_last_n(self, tmp_path):
        db = tmp_path / "reg.db"
        _make_db(db)
        dest = tmp_path / "snaps"
        for i in range(5):
            snapshot_database(db, dest, tag="t", schema_version=i, keep=3)
        assert len(list(dest.glob("reg.*.snapshot.db"))) == 3

    def test_retention_ignores_foreign_files(self, tmp_path):
        db = tmp_path / "reg.db"
        _make_db(db)
        dest = tmp_path / "snaps"
        dest.mkdir()
        foreign = dest / "important.txt"
        foreign.write_text("keep me", encoding="utf-8")
        snapshot_database(db, dest, tag="t", schema_version=1, keep=1)
        assert foreign.exists()

    def test_retention_is_per_tag(self, tmp_path):
        # Pruning one tag must never evict another tag's snapshots: the auto
        # rolling floor must not consume manual / pre_migration restore points.
        db = tmp_path / "reg.db"
        _make_db(db)
        dest = tmp_path / "snaps"
        snapshot_database(db, dest, tag="manual", schema_version=1, keep=5)
        snapshot_database(db, dest, tag="manual", schema_version=2, keep=5)
        for i in range(5):
            snapshot_database(db, dest, tag="auto", schema_version=i, keep=1)
        assert len(list(dest.glob("reg.*.manual.snapshot.db"))) == 2
        assert len(list(dest.glob("reg.*.auto.snapshot.db"))) == 1


# ==========================================================================
# Runner pre-migration hook
# ==========================================================================


class TestRunnerHook:
    def test_not_fired_on_dry_run(self, tmp_path):
        d = _migrations(tmp_path)
        calls: list[int] = []
        MigrationRunner(
            tmp_path / "db.db", d, pre_migration_hook=lambda: calls.append(1)
        ).migrate_up(dry_run=True)
        assert calls == []

    def test_not_fired_when_no_pending(self, tmp_path):
        d = _migrations(tmp_path)
        db = tmp_path / "db.db"
        MigrationRunner(db, d).migrate_up()  # apply all
        calls: list[int] = []
        MigrationRunner(
            db, d, pre_migration_hook=lambda: calls.append(1)
        ).migrate_up()  # nothing pending
        assert calls == []

    def test_fired_before_apply(self, tmp_path):
        d = _migrations(tmp_path)
        db = tmp_path / "db.db"
        MigrationRunner(db, d).migrate_up(target=1)  # at v1
        seen: dict[str, int] = {}

        def hook() -> None:
            seen["at_fire"] = r.current_version()

        r = MigrationRunner(db, d, pre_migration_hook=hook)
        r.migrate_up()  # apply 002
        assert seen["at_fire"] == 1   # fired before the mutation
        assert r.current_version() == 2

    def test_failure_aborts_migration(self, tmp_path):
        d = _migrations(tmp_path)
        db = tmp_path / "db.db"
        MigrationRunner(db, d).migrate_up(target=1)  # at v1

        def hook() -> None:
            raise SnapshotError("disk full")

        r = MigrationRunner(db, d, pre_migration_hook=hook)
        with pytest.raises(SnapshotError):
            r.migrate_up()  # would apply 002
        assert r.current_version() == 1  # no migration applied


# ==========================================================================
# CLI wiring
# ==========================================================================


class TestCliSnapshot:
    def test_fresh_db_no_snapshot_then_existing_db_snapshot(self, tmp_path):
        db = tmp_path / "db.db"
        spec = DbSpec(
            name="test", db_path=db, migrations_dir=_migrations(tmp_path),
            seeds_dir=None, db_role="registry", schema_owner="EC",
        )
        reg = {"test": spec}
        snaps_dir = db.parent / "snapshots"

        # 1st: fresh DB is created by the migration -> nothing to snapshot.
        rc = cmd_migrate_up(
            argparse.Namespace(db="test", target=1, dry_run=False), reg
        )
        assert rc == 0
        assert not (snaps_dir.exists()
                    and list(snaps_dir.glob("*.snapshot.db")))

        # 2nd: DB exists -> a snapshot is taken before applying 002.
        rc = cmd_migrate_up(
            argparse.Namespace(db="test", target=2, dry_run=False), reg
        )
        assert rc == 0
        assert list(snaps_dir.glob("db.*.snapshot.db"))

    def test_dry_run_takes_no_snapshot(self, tmp_path):
        db = tmp_path / "db.db"
        spec = DbSpec(
            name="test", db_path=db, migrations_dir=_migrations(tmp_path),
            seeds_dir=None, db_role="registry", schema_owner="EC",
        )
        reg = {"test": spec}
        MigrationRunner(db, spec.migrations_dir).migrate_up(target=1)  # exists at v1
        rc = cmd_migrate_up(
            argparse.Namespace(db="test", target=2, dry_run=True), reg
        )
        assert rc == 0
        snaps_dir = db.parent / "snapshots"
        assert not (snaps_dir.exists()
                    and list(snaps_dir.glob("*.snapshot.db")))


# ==========================================================================
# CLI: snapshot --db (manual current-version restore-point producer, A3)
# ==========================================================================


def _ready_db(tmp_path, name, role, owner, *, target=None):
    """A migrated + identity-stamped DbSpec whose ``classify()`` is OK.

    ``target=None`` migrates to the latest version (== expected); a lower
    target produces a deliberately schema-drifted DB for a refusal test.
    """
    mig = _migrations(tmp_path)
    db = tmp_path / f"{name}.db"
    MigrationRunner(db, mig).migrate_up(target=target)
    stamp_identity(db, db_role=role, schema_owner=owner, created_from="manual")
    return DbSpec(
        name=name, db_path=db, migrations_dir=mig, seeds_dir=None,
        db_role=role, schema_owner=owner,
    )


def _manual_snaps(spec):
    d = spec.db_path.parent / "snapshots"
    return list(d.glob(f"{spec.db_path.stem}.*.manual.snapshot.db")) if d.exists() else []


class TestCliSnapshotCommand:
    """``snapshot --db`` (BL-054 A3): the manual current-version producer.

    Distinct from ``TestCliSnapshot`` above, which covers the *migrate*-time
    pre-migration hook. These cover the on-demand producer: it snapshots only
    an OK DB, refuses everything else, and the snapshot it writes is what
    ``recover`` restores from in steady state -- proven end-to-end on
    governance, whose only recovery arm in v1 is the snapshot.
    """

    def test_healthy_db_produces_manual_snapshot(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        rc = cmd_snapshot(argparse.Namespace(db="registry"), {"registry": spec})
        assert rc == 0
        assert len(_manual_snaps(spec)) == 1

    def test_snapshot_then_recover_restores_governance(self, tmp_path):
        spec = _ready_db(tmp_path, "governance", "governance", "MK")
        reg = {"governance": spec}
        # A row, so we prove data round-trips through the snapshot.
        conn = sqlite3.connect(str(spec.db_path))
        conn.execute("INSERT INTO widgets (name, color) VALUES ('w', 'red')")
        conn.commit()
        conn.close()

        assert cmd_snapshot(argparse.Namespace(db="governance"), reg) == 0
        assert len(_manual_snaps(spec)) == 1

        # Corrupt the live DB: a non-SQLite header -> file_header_corruption.
        spec.db_path.write_bytes(b"definitely not a sqlite database")

        # governance is snapshot-only (no seed arm in v1), so the manual
        # snapshot is the ONLY source recovery can restore from. A clean
        # recover here is the proof that A3 lit the governance arm.
        rc = cmd_recover(
            argparse.Namespace(
                db="governance", dry_run=False, reset_breaker=False
            ),
            reg,
        )
        assert rc == 0

        conn = sqlite3.connect(str(spec.db_path))
        rows = conn.execute("SELECT name, color FROM widgets").fetchall()
        conn.close()
        assert rows == [("w", "red")]

    def test_refuses_corrupt_db(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        spec.db_path.write_bytes(b"not a database")
        rc = cmd_snapshot(argparse.Namespace(db="registry"), {"registry": spec})
        assert rc == 1
        assert _manual_snaps(spec) == []

    def test_refuses_schema_drift(self, tmp_path):
        # DB at v1, migrations dir defines v2 -> expected=2 -> schema_drift.
        spec = _ready_db(tmp_path, "registry", "registry", "EC", target=1)
        rc = cmd_snapshot(argparse.Namespace(db="registry"), {"registry": spec})
        assert rc == 1
        assert _manual_snaps(spec) == []

    def test_refuses_missing_db(self, tmp_path):
        mig = _migrations(tmp_path)
        spec = DbSpec(
            name="registry", db_path=tmp_path / "registry.db",
            migrations_dir=mig, seeds_dir=None,
            db_role="registry", schema_owner="EC",
        )
        rc = cmd_snapshot(argparse.Namespace(db="registry"), {"registry": spec})
        assert rc == 1
        assert _manual_snaps(spec) == []


# ==========================================================================
# produce_validated_snapshot - the shared classify-gated producer (B3-1)
# ==========================================================================


def _snaps(spec, tag):
    """Snapshots of ``spec`` carrying ``tag``, by name glob."""
    d = spec.db_path.parent / "snapshots"
    if not d.exists():
        return []
    return list(d.glob(f"{spec.db_path.stem}.*.{tag}.snapshot.db"))


class TestProduceValidatedSnapshot:
    """``produce_validated_snapshot`` (BL-054 B3-1): the shared, classify-gated
    producer that both the manual CLI (tag="manual") and the B3-3 curation-event
    hooks (tag="auto") call. Takes primitives (not a DbSpec) so the EC/MK
    write-facade hooks can call it without importing the CLI module. Returns the
    snapshot path or None; never raises.
    """

    def _produce(self, spec, *, tag="auto", keep=None):
        return produce_validated_snapshot(
            db_path=spec.db_path,
            expected_version=_expected_version(spec),
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            db_name=spec.name,
            tag=tag,
            keep=keep,
        )

    def test_healthy_db_returns_tagged_snapshot(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        snap = self._produce(spec, tag="auto")
        assert snap is not None and snap.exists()
        assert snap.name.endswith(".auto.snapshot.db")
        assert len(_snaps(spec, "auto")) == 1

    def test_tag_is_honored(self, tmp_path):
        spec = _ready_db(tmp_path, "governance", "governance", "MK")
        assert self._produce(spec, tag="manual") is not None
        assert _snaps(spec, "manual") and _snaps(spec, "auto") == []

    def test_corrupt_db_returns_none_writes_nothing(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        spec.db_path.write_bytes(b"not a database")
        assert self._produce(spec, tag="auto") is None
        assert _snaps(spec, "auto") == []

    def test_schema_drift_returns_none(self, tmp_path):
        # DB at v1 while the migration set expects v2 -> schema_drift -> refused.
        spec = _ready_db(tmp_path, "registry", "registry", "EC", target=1)
        assert self._produce(spec, tag="auto") is None
        assert _snaps(spec, "auto") == []

    def test_missing_db_returns_none(self, tmp_path):
        mig = _migrations(tmp_path)
        spec = DbSpec(
            name="registry", db_path=tmp_path / "registry.db",
            migrations_dir=mig, seeds_dir=None,
            db_role="registry", schema_owner="EC",
        )
        assert self._produce(spec, tag="auto") is None

    def test_cli_consumes_the_same_producer(self, tmp_path):
        # The manual CLI path is now a thin consumer of the producer: a healthy
        # DB still yields exactly one manual-tagged snapshot (behavior-preserved).
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        rc = cmd_snapshot(argparse.Namespace(db="registry"), {"registry": spec})
        assert rc == 0
        assert len(_snaps(spec, "manual")) == 1


# ==========================================================================
# produce_auto_snapshot + coalesce (B3-3)
# ==========================================================================


class TestProduceAutoSnapshot:
    """``produce_auto_snapshot`` (BL-054 B3-3): tag="auto" with a stateless
    leading-skip coalesce. A burst of curation writes inside the window yields
    one snapshot at the leading edge; non-OK DBs are refused (delegates to the
    classify-gated producer).
    """

    def _kw(self, spec):
        return dict(
            db_path=spec.db_path,
            expected_version=_expected_version(spec),
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            db_name=spec.name,
        )

    def test_first_call_produces_auto_snapshot(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        snap = produce_auto_snapshot(reason="add_instance", **self._kw(spec))
        assert snap is not None and snap.name.endswith(".auto.snapshot.db")
        assert len(_snaps(spec, "auto")) == 1

    def test_burst_is_coalesced_to_one(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        first = produce_auto_snapshot(reason="add_instance", **self._kw(spec))
        second = produce_auto_snapshot(reason="add_instance", **self._kw(spec))
        assert first is not None
        assert second is None  # inside the coalesce window -> skipped
        assert len(_snaps(spec, "auto")) == 1

    def test_non_ok_db_is_refused(self, tmp_path):
        spec = _ready_db(tmp_path, "registry", "registry", "EC")
        spec.db_path.write_bytes(b"not a database")
        snap = produce_auto_snapshot(reason="add_instance", **self._kw(spec))
        assert snap is None
        assert _snaps(spec, "auto") == []


class TestNewestSnapshotAge:
    """``newest_snapshot_age`` (B3-3 coalesce basis): embedded-timestamp age of
    the newest snapshot of a given tag, tag-scoped, None when absent.
    """

    def test_none_when_no_snapshots(self, tmp_path):
        assert newest_snapshot_age(tmp_path / "snaps", "reg", "auto") is None

    def test_age_after_snapshot_and_tag_scope(self, tmp_path):
        db = tmp_path / "reg.db"
        _make_db(db)
        dest = tmp_path / "snaps"
        snapshot_database(db, dest, tag="auto", schema_version=1)
        age = newest_snapshot_age(dest, "reg", "auto")
        assert age is not None and age >= 0
        # A different tag has no snapshots here -> None (tag-scoped).
        assert newest_snapshot_age(dest, "reg", "manual") is None
