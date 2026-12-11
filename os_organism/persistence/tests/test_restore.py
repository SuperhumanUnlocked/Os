"""Tests for ``recovery.restore_from_snapshot`` and the ``restore`` CLI
(BL-165 AP-7, F165-02): the operator rollback to a named snapshot.

Real migrated + stamped DBs and real ``VACUUM INTO`` snapshots, a tmp
registry injected the way the CLI tests inject one.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.persistence._db import connect_read, connect_write
from os_organism.persistence.cli import main
from os_organism.persistence.db_registry import DbSpec
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.recovery import (
    PRE_RESTORE_TAG,
    RestoreRefused,
    restore_from_snapshot,
)
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.snapshot import snapshot_database

ACTOR = "test:restore"


def _migrations(root: Path) -> Path:
    d = root / "migrations"
    d.mkdir(exist_ok=True)
    (d / "001_create_widgets.sql").write_text(
        "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT);", encoding="utf-8")
    (d / "002_add_color.sql").write_text(
        "ALTER TABLE widgets ADD COLUMN color TEXT;", encoding="utf-8")
    return d


def _db(path: Path, mig: Path, *, target: int | None = None,
        role: str = "registry", owner: str = "EC") -> Path:
    MigrationRunner(path, mig).migrate_up(target=target)
    stamp_identity(path, db_role=role, schema_owner=owner)
    return path


def _insert(db: Path, name: str) -> None:
    with closing(connect_write(db)) as conn:
        conn.execute("INSERT INTO widgets (name) VALUES (?)", (name,))


def _names(db: Path) -> list[str]:
    with closing(connect_read(db)) as conn:
        return [r[0] for r in conn.execute("SELECT name FROM widgets ORDER BY id")]


def _version(db: Path) -> int:
    with closing(connect_read(db)) as conn:
        return conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]


def _tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


@pytest.fixture
def world(tmp_path):
    """A live DB at v2 holding 'kept', its v2 snapshot, a v1 snapshot of the
    same DB kind, and the registry naming the live DB `x`."""
    mig = _migrations(tmp_path)
    live = _db(tmp_path / "x.db", mig)
    _insert(live, "kept")
    snaps = tmp_path / "pick"
    v2 = snapshot_database(live, snaps, tag="manual", schema_version=2)
    (tmp_path / "old").mkdir()
    old = _db(tmp_path / "old" / "x.db", mig, target=1)
    v1 = snapshot_database(old, snaps, tag="manual", schema_version=1)
    registry = {"x": DbSpec(
        name="x", db_path=live, migrations_dir=mig, seeds_dir=None,
        db_role="registry", schema_owner="EC")}
    return tmp_path, live, v2, v1, registry, mig


def test_same_version_restore_replaces_preserves_and_verifies(world):
    root, live, v2, _v1, registry, _mig = world
    _insert(live, "later")
    report = restore_from_snapshot("x", v2, actor=ACTOR, registry=registry)

    assert _names(live) == ["kept"]
    assert (report.snapshot_version, report.live_version, report.final_version) == (2, 2, 2)
    assert not report.downgrade and not report.dry_run and report.actor == ACTOR
    # The live state before the restore is kept twice: a verified snapshot
    # restore points can use, and the raw .pre-recover copy.
    assert report.pre_restore_snapshot is not None
    assert f".v2.{PRE_RESTORE_TAG}." in report.pre_restore_snapshot.name
    assert report.pre_restore_snapshot.parent == live.parent / "snapshots"
    assert _names(report.pre_restore_snapshot) == ["kept", "later"]
    assert report.preserved is not None and _names(report.preserved) == ["kept", "later"]
    # A store without sidecars: one preserved file, as before the raw preserve.
    assert sorted(live.parent.glob("x.db.pre-recover.*")) == [report.preserved]
    assert {
        "snapshot SQLite header", "snapshot integrity_check ok",
        "snapshot identity registry/EC", "no process holds the database",
    } <= set(report.validations)


@pytest.mark.tier_b
def test_a_db_is_named_by_registry_name_or_by_its_path(world):
    _root, live, v2, _v1, registry, _mig = world
    report = restore_from_snapshot(live, v2, actor=ACTOR, registry=registry)
    assert report.db_name == "x"
    with pytest.raises(RestoreRefused, match="not a registered database"):
        restore_from_snapshot("nope", v2, actor=ACTOR, registry=registry)


def test_a_downgrade_is_refused_without_the_flag(world):
    root, live, _v2, v1, registry, _mig = world
    before = _tree(root)
    with pytest.raises(RestoreRefused, match="older than the live DB"):
        restore_from_snapshot("x", v1, actor=ACTOR, registry=registry)
    assert _tree(root) == before


def test_a_downgrade_is_restored_with_the_flag_and_never_migrated(world):
    _root, live, _v2, v1, registry, _mig = world
    report = restore_from_snapshot("x", v1, actor=ACTOR, registry=registry, allow_downgrade=True)
    assert report.downgrade and report.final_version == 1
    assert _version(live) == 1  # not migrated back up


def test_an_upgrade_needs_no_flag(world):
    root, live, v2, v1, registry, _mig = world
    restore_from_snapshot("x", v1, actor=ACTOR, registry=registry, allow_downgrade=True)
    report = restore_from_snapshot("x", v2, actor=ACTOR, registry=registry)
    assert (report.live_version, report.final_version, report.downgrade) == (1, 2, False)


@pytest.mark.parametrize("damage, match", [
    ("header", "no SQLite header"),
    ("pages", "not readable|integrity_check failed"),
])
def test_a_corrupt_snapshot_is_refused(world, damage, match):
    root, live, v2, _v1, registry, _mig = world
    bad = root / "bad.snapshot.db"
    raw = bytearray(v2.read_bytes())
    if damage == "header":
        raw[:16] = b"NOT A DATABASE!!"
    else:
        raw[100:len(raw)] = b"\xff" * (len(raw) - 100)
    bad.write_bytes(bytes(raw))
    before = _tree(root)
    with pytest.raises(RestoreRefused, match=match):
        restore_from_snapshot("x", bad, actor=ACTOR, registry=registry)
    assert _tree(root) == before


def test_a_snapshot_of_another_database_is_refused(world):
    root, _live, _v2, _v1, registry, mig = world
    (root / "gov").mkdir()
    other = _db(root / "gov" / "g.db", mig, role="governance", owner="MK")
    foreign = snapshot_database(other, root / "pick", tag="manual", schema_version=2)
    with pytest.raises(RestoreRefused, match="not a registry/EC database"):
        restore_from_snapshot("x", foreign, actor=ACTOR, registry=registry)


def test_a_held_database_is_refused(world):
    root, live, v2, _v1, registry, _mig = world
    holder = sqlite3.connect(str(live), isolation_level=None)
    try:
        holder.execute("BEGIN IMMEDIATE")
        before = live.read_bytes()
        with pytest.raises(RestoreRefused, match="held by a running process"):
            restore_from_snapshot("x", v2, actor=ACTOR, registry=registry)
        assert live.read_bytes() == before
    finally:
        holder.execute("ROLLBACK")
        holder.close()


@pytest.mark.skipif(os.name != "nt", reason="the open-handle probe is Windows-only")
def test_an_idle_open_handle_is_refused_on_windows(world):
    _root, live, v2, _v1, registry, _mig = world
    with closing(sqlite3.connect(str(live))) as idle:
        idle.execute("SELECT 1 FROM widgets").fetchall()
        with pytest.raises(RestoreRefused, match="held by a running process"):
            restore_from_snapshot("x", v2, actor=ACTOR, registry=registry)


def test_the_old_wal_does_not_survive_into_the_restored_file(world):
    """A committed row that lives only in the old file's -wal is part of the
    pre-restore state, never of the restored one."""
    root, live, v2, _v1, registry, _mig = world
    wal = live.with_name(live.name + "-wal")
    stash = root / "stash-wal"
    with closing(connect_write(live)) as conn:
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO widgets (name) VALUES ('wal-only')")
        shutil.copy2(wal, stash)
    shutil.copy2(stash, wal)  # the old file's WAL is back beside it
    assert wal.exists() and wal.stat().st_size > 0

    report = restore_from_snapshot("x", v2, actor=ACTOR, registry=registry)

    assert "x.db-wal" in report.sidecars_removed
    assert _names(live) == ["kept"]
    assert "wal-only" in _names(report.pre_restore_snapshot)
    assert not wal.exists()


def test_the_raw_preserve_keeps_the_unfolded_wal_as_it_was(world):
    """Before the pre_restore snapshot opens the live file (its close can
    fold the -wal), the main file and its -wal are copied byte for byte:
    the preserved set is the state before the command."""
    root, live, v2, _v1, registry, _mig = world
    wal = live.with_name(live.name + "-wal")
    stash = root / "stash-wal"
    with closing(connect_write(live)) as conn:
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO widgets (name) VALUES ('wal-only')")
        shutil.copy2(wal, stash)
    shutil.copy2(stash, wal)
    before = (live.read_bytes(), wal.read_bytes())

    report = restore_from_snapshot("x", v2, actor=ACTOR, registry=registry)

    preserved_wal = report.preserved.with_name(report.preserved.name + "-wal")
    assert (report.preserved.read_bytes(), preserved_wal.read_bytes()) == before
    assert sorted(live.parent.glob("x.db.pre-recover.*")) == [report.preserved, preserved_wal]
    assert _names(live) == ["kept"]


def test_a_dry_run_validates_and_writes_nothing(world):
    root, live, _v2, v1, registry, _mig = world
    before = _tree(root)
    report = restore_from_snapshot(
        "x", v1, actor=ACTOR, registry=registry, allow_downgrade=True, dry_run=True)
    assert report.dry_run and report.downgrade
    assert report.pre_restore_snapshot is None and report.final_version is None
    assert "no process holds the database" in report.validations
    assert _tree(root) == before
    assert _version(live) == 2


def test_a_dry_run_leaves_an_unfolded_wal_alone(world):
    """Reading the live DB through SQLite would fold its -wal into the file
    on close -- a write. The dry run (and every gate) reads a copy instead."""
    root, live, v2, _v1, registry, _mig = world
    wal = live.with_name(live.name + "-wal")
    stash = root / "stash-wal"
    with closing(connect_write(live)) as conn:
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO widgets (name) VALUES ('wal-only')")
        shutil.copy2(wal, stash)
    shutil.copy2(stash, wal)
    before = _tree(root)
    report = restore_from_snapshot("x", v2, actor=ACTOR, registry=registry, dry_run=True)
    assert report.sidecars_removed == ("x.db-wal",)
    assert _tree(root) == before


@pytest.mark.tier_b
def test_an_actor_is_required(world):
    _root, _live, v2, _v1, registry, _mig = world
    with pytest.raises(RestoreRefused, match="actor"):
        restore_from_snapshot("x", v2, actor=" ", registry=registry)


# --- CLI ---------------------------------------------------------------------


def test_cli_restore_wires_dry_run_refusal_and_downgrade(world, capsys):
    """One CLI case over the library's outcomes: the flags reach
    `restore_from_snapshot` and its result maps to exit and report."""
    root, live, v2, v1, registry, _mig = world
    before = _tree(root)

    rc = main(["restore", "--db", "x", "--snapshot", str(v2), "--dry-run"], db_registry=registry)
    out = capsys.readouterr().out
    assert rc == 0
    assert "x | restore DRY-RUN | v2 -> v2" in out and "ok: snapshot integrity_check ok" in out
    assert "actor=operator:" in out
    assert _tree(root) == before

    rc = main(["restore", "--db", "x", "--snapshot", str(v1)], db_registry=registry)
    assert rc == 1
    assert "restore REFUSED" in capsys.readouterr().err
    assert _tree(root) == before

    rc = main(["restore", "--db", "x", "--snapshot", str(v1), "--allow-downgrade",
               "--actor", ACTOR], db_registry=registry)
    out = capsys.readouterr().out
    assert rc == 0
    assert "x | restore restored | v2 -> v1 (downgrade)" in out
    assert "pre-restore snapshot:" in out and "verified: integrity ok, schema v1" in out
    assert _version(live) == 1
