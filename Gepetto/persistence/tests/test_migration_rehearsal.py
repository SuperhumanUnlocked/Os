"""Regression: a snapshot-copy rehearsal never yields an unearned or unbound PASS.

Failure mechanisms guarded: the rehearsal runs on bytes other than the named
snapshot, on a damaged or foreign store, or in productive scratch; it reports
PASS over a failed or undeclared migration; it touches the source snapshot;
or its record digest does not move with the migration bytes it vouches for --
each lets a later productive migration rely on a record that proves nothing.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence import migration_rehearsal as mr
from Gepetto.persistence.db_registry import DbSpec
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.state_root import PRODUCTIVE_MARKER_NAME
from Gepetto.persistence.store_compare import BLOCK, PASS

_INIT = "CREATE TABLE items (item_id TEXT PRIMARY KEY NOT NULL, label TEXT NOT NULL, weight INTEGER);"
_ADD = "ALTER TABLE items ADD COLUMN extra TEXT NOT NULL DEFAULT 'x';"
_FAIL = "INSERT INTO no_such_table VALUES (1);"
_DECLARATIONS = '''
from Gepetto.persistence.store_compare import DeclaredChange

_KEPT = "SELECT item_id, label, weight FROM items ORDER BY item_id"


def _extra_added(before, after):
    violations = []
    if before.execute(_KEPT).fetchall() != after.execute(_KEPT).fetchall():
        violations.append("existing items changed")
    if {r[0] for r in after.execute("SELECT extra FROM items")} != {"x"}:
        violations.append("extra is not 'x' everywhere")
    return violations


DECLARATIONS = {2: DeclaredChange(frozenset({"items"}), _extra_added, "add items.extra")}
'''
_MARKER = '{"kind": "gepetto.productive-state-root", "schema_version": 1}'

ADDITIVE = {"002_add_extra.sql": _ADD, mr.DECLARATIONS_FILE: _DECLARATIONS}


def _spec(migrations: Path) -> DbSpec:
    return DbSpec(name="registry", db_path=migrations / "unused.db", migrations_dir=migrations,
                  seeds_dir=None, db_role="registry", schema_owner="EC")


def _snapshot(tmp_path: Path, *, role: str = "registry", owner: str = "EC",
              under_marker: bool = False) -> tuple[Path, Path]:
    """A v1 store snapshot (VACUUM INTO) plus its migrations directory."""
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_init.sql").write_text(_INIT, encoding="utf-8")
    live = tmp_path / "live" / "registry.db"
    MigrationRunner(live, migrations).migrate_up()
    with closing(sqlite3.connect(live)) as conn:
        conn.executemany("INSERT INTO items VALUES (?, ?, ?)", [("a", "A", 1), ("b", "B", None)])
        conn.commit()
    stamp_identity(live, db_role=role, schema_owner=owner)
    holder = tmp_path / ("state" if under_marker else "snapshots")
    holder.mkdir()
    if under_marker:
        (holder / PRODUCTIVE_MARKER_NAME).write_text(_MARKER, encoding="utf-8")
    snapshot = holder / "registry.20261116T000000Z.v1.manual.snapshot.db"
    with closing(sqlite3.connect(live)) as conn:
        conn.execute("VACUUM INTO ?", (str(snapshot),))
    return snapshot, migrations


def _add(migrations: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (migrations / name).write_text(text, encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rehearse(snapshot: Path, migrations: Path, scratch: Path) -> dict:
    record = mr.rehearse_store(_spec(migrations), snapshot, _sha(snapshot), scratch)
    assert json.loads(json.dumps(record)) == record
    assert record["record_digest"] == mr.record_digest(record)
    assert not (scratch / "rehearsal-registry").exists()  # scratch cleaned up
    return record


@pytest.mark.parametrize("files, under_marker, applied", [
    (ADDITIVE, False, [2]),
    ({}, False, []),
    (ADDITIVE, True, [2]),
], ids=["declared_additive_assertion_holds", "no_pending_migration",
        "snapshot_under_productive_marker_read_as_bytes"])
def test_rehearsal_passes_and_leaves_the_source_untouched(tmp_path, files, under_marker, applied):
    snapshot, migrations = _snapshot(tmp_path, under_marker=under_marker)
    _add(migrations, files)
    before = (_sha(snapshot), snapshot.stat().st_mtime_ns)
    record = _rehearse(snapshot, migrations, tmp_path / "scratch")
    assert record["verdict"] == PASS, record
    assert [m["version"] for m in record["migrations"] if m["status"] == "applied"] == applied
    assert record["to_version"] == (applied[-1] if applied else 1)
    assert record["source"]["sha256"] == before[0]
    assert (_sha(snapshot), snapshot.stat().st_mtime_ns) == before
    assert sorted(p.name for p in snapshot.parent.iterdir() if p.name.endswith((".db-wal", ".db-shm"))) == []


@pytest.mark.parametrize("files, reason, statuses", [
    ({**ADDITIVE, "003_broken.sql": _FAIL}, mr.MIGRATION_FAILED, ["applied", "failed"]),
    ({"002_add_extra.sql": _ADD}, mr.COMPARISON_BLOCK, ["applied"]),
], ids=["migration_fails_midway", "undeclared_change"])
def test_failed_or_undeclared_migration_blocks(tmp_path, files, reason, statuses):
    snapshot, migrations = _snapshot(tmp_path)
    _add(migrations, files)
    record = _rehearse(snapshot, migrations, tmp_path / "scratch")
    assert record["verdict"] == BLOCK
    assert reason in record["reasons"]
    assert [m["status"] for m in record["migrations"]] == statuses
    assert record["to_version"] == 2


@pytest.mark.parametrize("case, code", [
    ("hash_mismatch", mr.SOURCE_HASH_MISMATCH),
    ("corrupt_snapshot", mr.COPY_DAMAGED),
    ("foreign_role", mr.COPY_IDENTITY),
    ("scratch_under_marker", mr.SCRATCH_PRODUCTIVE),
])
def test_refuses_before_any_migration(tmp_path, case, code):
    role, owner = ("governance", "MK") if case == "foreign_role" else ("registry", "EC")
    snapshot, migrations = _snapshot(tmp_path, role=role, owner=owner)
    _add(migrations, ADDITIVE)
    scratch = tmp_path / "scratch"
    if case == "corrupt_snapshot":
        snapshot.write_bytes(b"not a database " * 300)
    if case == "scratch_under_marker":
        scratch.mkdir()
        (scratch / PRODUCTIVE_MARKER_NAME).write_text(_MARKER, encoding="utf-8")
    expected = "0" * 64 if case == "hash_mismatch" else _sha(snapshot)
    with pytest.raises(mr.RehearsalRefused) as refused:
        mr.rehearse_store(_spec(migrations), snapshot, expected, scratch)
    assert refused.value.code == code
    assert not (scratch / "rehearsal-registry").exists()


def test_record_digest_binds_the_migration_bytes(tmp_path):
    snapshot, migrations = _snapshot(tmp_path)
    _add(migrations, ADDITIVE)
    first = _rehearse(snapshot, migrations, tmp_path / "scratch")
    again = _rehearse(snapshot, migrations, tmp_path / "scratch")
    _add(migrations, {"002_add_extra.sql": _ADD + "\n-- reworded\n"})
    changed = _rehearse(snapshot, migrations, tmp_path / "scratch")
    assert first["verdict"] == changed["verdict"] == PASS
    assert again["record_digest"] == first["record_digest"]
    assert changed["record_digest"] != first["record_digest"]
