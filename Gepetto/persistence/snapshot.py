# ---
# Header_Standard: "V1.4"
# Title: "Pre-Migration Snapshot"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/snapshot.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Binary VACUUM INTO full-state DB snapshot taken before a migration, verified + retention-pruned. Fail-closed."
# DocID: "a1b2c3d4e5f67890123456789abc000c"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Pre-migration database snapshots (BL-054 AP-3).

A *snapshot* is a binary, full-state copy of a DB taken via ``VACUUM INTO``
immediately before a migration sequence runs. Unlike the curated baseline
seed (seedable-public columns only, git-tracked, classified), a snapshot
carries the ENTIRE live state — local, runtime, provenance — and is neither
classified nor git-tracked. It is the rollback point for a broken migration
*sequence*: per-migration transactions protect a single migration, but a
chain (1..4 commit, 5 fails) leaves the DB partially advanced; the snapshot
restores the pre-chain state.

Read-only with respect to the source. Fail-closed: any failure to produce or
verify a snapshot of an existing DB raises ``SnapshotError`` — the caller
(the migration hook) must let it abort the migration. A missing or zero-byte
DB is not a failure; it returns ``None`` (fresh init has nothing to
snapshot). A non-empty file that is not valid SQLite is a failure, not
"fresh" — corruption must not be silently passed over.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.persistence._db import connect_read

_DEFAULT_KEEP = 10
_SNAPSHOT_SUFFIX = ".snapshot.db"


class SnapshotError(RuntimeError):
    """A snapshot of an existing DB could not be produced or verified."""


def snapshot_database(
    db_path: str | Path,
    dest_dir: str | Path,
    *,
    tag: str,
    schema_version: int | None = None,
    keep: int = _DEFAULT_KEEP,
) -> Path | None:
    """Create a verified ``VACUUM INTO`` snapshot of ``db_path``.

    Args:
        db_path:        Source DB to snapshot.
        dest_dir:       Directory for snapshots (created if absent).
        tag:            Short reason tag embedded in the name (e.g.
                        ``"pre_migration"``).
        schema_version: Version label for the name (the pre-migration
                        version), or ``None``.
        keep:           Retain at most this many snapshots of this DB; older
                        ones are pruned. ``<= 0`` disables pruning.

    Returns:
        Path to the new snapshot, or ``None`` when there is nothing to
        snapshot (source missing or zero-length — fresh initialization).

    Raises:
        SnapshotError: the source is a non-empty non-SQLite file, ``VACUUM
            INTO`` failed, or the resulting snapshot failed its integrity
            check.
    """
    db_path = Path(db_path)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    vpart = f"v{schema_version}" if schema_version is not None else "vNA"
    dest = dest_dir / f"{db_path.stem}.{ts}.{vpart}.{tag}{_SNAPSHOT_SUFFIX}"

    try:
        with closing(connect_read(db_path)) as conn:
            conn.execute("VACUUM INTO ?", (str(dest),))
    except sqlite3.Error as e:
        # Covers a non-SQLite source (file exists, non-empty, but not a DB)
        # and transient lock / IO failures. Fail-closed: do not swallow.
        raise SnapshotError(f"VACUUM INTO failed for {db_path}: {e}") from e

    _verify(dest)
    _prune(dest_dir, db_path.stem, tag, keep)
    return dest


def list_snapshots(dest_dir: str | Path, stem: str) -> list[Path]:
    """Return existing snapshots of ``stem`` in ``dest_dir``, newest-first.

    Recency is the embedded UTC timestamp via name sort (fixed-width, so
    lexically chronological) — the same basis as retention pruning, NOT
    filesystem mtime (which a copy/checkout/restore can reset). Returns ``[]``
    when the directory is absent. Read-only; the restore candidate scan
    (BL-054 AP-6) consumes this newest-first to pick the freshest valid one.
    """
    dest_dir = Path(dest_dir)
    if not dest_dir.is_dir():
        return []
    return sorted(
        dest_dir.glob(f"{stem}.*{_SNAPSHOT_SUFFIX}"), reverse=True
    )


def newest_snapshot_age(
    dest_dir: str | Path, stem: str, tag: str, *, now: datetime | None = None
) -> float | None:
    """Age in seconds of the newest ``tag`` snapshot of ``stem``, or ``None``.

    Recency is the embedded UTC timestamp in the name (not filesystem mtime,
    which a copy/checkout/restore can reset) — consistent with retention and
    ``list_snapshots`` ordering. Used by the BL-054 B3 auto-snapshot coalesce
    (leading-skip): a burst of curation writes inside the window yields one
    snapshot at its leading edge.
    """
    dest_dir = Path(dest_dir)
    if not dest_dir.is_dir():
        return None
    snaps = sorted(
        dest_dir.glob(f"{stem}.*.{tag}{_SNAPSHOT_SUFFIX}"), reverse=True
    )
    if not snaps:
        return None
    # Name scheme: {stem}.{ts}.v{n}.{tag}.snapshot.db ; ts is the field after
    # the stem (stems carry no dots, so a prefix strip isolates it).
    ts_field = snaps[0].name[len(stem) + 1 :].split(".", 1)[0]
    try:
        ts = datetime.strptime(ts_field, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - ts).total_seconds()


def _verify(snapshot_path: Path) -> None:
    """Run ``PRAGMA integrity_check`` on the snapshot; raise on any failure.

    A snapshot that does not verify is not a safety net — it is removed and
    the failure surfaced so the migration is blocked.
    """
    try:
        with closing(connect_read(snapshot_path)) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.Error as e:
        _safe_unlink(snapshot_path)
        raise SnapshotError(
            f"snapshot integrity check could not run: {e}"
        ) from e
    if not row or row[0] != "ok":
        _safe_unlink(snapshot_path)
        raise SnapshotError(f"snapshot failed integrity check: {snapshot_path}")


def _prune(dest_dir: Path, stem: str, tag: str, keep: int) -> None:
    """Keep the newest ``keep`` snapshots of ``stem`` carrying ``tag``; delete
    older ones of the same tag. Retention is per tag (BL-054 B3): pruning is
    scoped to the snapshot class just written, so a high-frequency ``auto``
    floor never evicts a ``manual`` or ``pre_migration`` restore point.

    Recency is the embedded UTC timestamp via name sort (fixed-width, so
    lexicographically chronological) — NOT filesystem mtime, which a copy,
    checkout, or restore can reset, causing the newest files to be pruned.
    Only files matching this DB's snapshot scheme are ever considered.
    """
    if keep <= 0:
        return
    snaps = sorted(dest_dir.glob(f"{stem}.*.{tag}{_SNAPSHOT_SUFFIX}"))
    for old in snaps[:-keep]:
        _safe_unlink(old)


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass
