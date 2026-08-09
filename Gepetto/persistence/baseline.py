# ---
# Header_Standard: "V1.4"
# Title: "Baseline Export"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/baseline.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Manifest-validated, read-only baseline export of a DB's curated seedable columns to a JSON-serializable dict."
# DocID: "a1b2c3d4e5f67890123456789abc000b"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Baseline export.

A baseline seed is the last operator-committed curated baseline of a DB
(git-tracked, seedable columns of durable-curated tables only); ephemeral
``runtime-never-seed`` state and ``secret-never-seed`` secrets are stripped.
Distinct from a snapshot (full live state).

``export_baseline`` is read-only and self-protecting: it runs full
``validate_manifest`` enforcement (identity + vocabulary + coverage +
staleness) before reading a row, then emits the requested ``classes``.

Import (restore) is intentionally EC-side, not here: it must go through the
owning store's validated insert path (EC invariants).
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from Gepetto.persistence._db import connect_read
from Gepetto.persistence.classification import (
    DbClassificationManifest,
    introspect_schema,
    validate_manifest,
)
from Gepetto.persistence.resilience_policy import ResiliencePolicy

# Only tables of this class carry a curated baseline; transient-runtime
# tables are never seeded.
_DURABLE_CURATED = "durable-curated"


def _schema_version(conn) -> int | None:
    """Return the highest applied schema version, or None if untracked."""
    table = conn.execute(
        "SELECT 1 FROM sqlite_schema "
        "WHERE type='table' AND name='_schema_version'"
    ).fetchone()
    if table is None:
        return None
    row = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()
    return row[0] if row else None


@contextmanager
def _reader(db_path, conn):
    """Yield a read connection: the caller's if given, otherwise a scoped one.

    A borrowed connection is never closed here -- its snapshot belongs to whoever
    opened it.
    """
    if conn is not None:
        yield conn
        return
    own = connect_read(db_path)
    try:
        yield own
    finally:
        own.close()


def export_baseline(
    db_path: str | Path,
    manifest: DbClassificationManifest,
    policy: ResiliencePolicy,
    *,
    classes: frozenset[str],
    conn=None,
) -> dict[str, Any]:
    """Export a DB's baseline for the given column classes.

    Read-only. Validates manifest against live DB + policy + L0 identity
    first (hard-abort on any fault), then emits selected columns of
    durable-curated tables. ``classes`` filters columns; others are omitted.

    Returns a JSON-serializable dict of db identity, schema version, included
    classes, and per-table columns + rows. Raises ``ClassificationError`` on
    enforcement fault, ``sqlite3.DatabaseError`` on an invalid DB.
    """
    db_path = Path(db_path)

    # Enforce before any row is read.
    validate_manifest(db_path, manifest, policy)

    if conn is None:
        with closing(connect_read(db_path)) as own:
            version = _schema_version(own)
    else:
        version = _schema_version(conn)
    tables_out = project_curated(db_path, manifest, classes=classes, conn=conn)

    return {
        "db_role": manifest.db_role,
        "schema_owner": manifest.schema_owner,
        "schema_version": version,
        "classes": sorted(classes),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tables": tables_out,
    }


def project_curated(
    db_path: str | Path,
    manifest: DbClassificationManifest,
    *,
    classes: frozenset[str],
    conn=None,
) -> dict[str, Any]:
    """Project durable-curated tables to the given column classes.

    The single column-selection truth shared by baseline export and
    reconstruction-drift comparison. Read-only; no identity/manifest enforcement
    (callers needing it validate first). Tables absent from the manifest are
    skipped rather than raising.
    """
    db_path = Path(db_path)
    by_table = {t.table: t for t in manifest.tables}
    tables_out: dict[str, Any] = {}
    schema = introspect_schema(db_path)
    # A caller that already holds an open read snapshot passes it in, so every row
    # of an export comes from one transaction rather than from several opens.
    with _reader(db_path, conn) as conn:
        for table in schema:
            mt = by_table.get(table)
            if mt is None or mt.table_class != _DURABLE_CURATED:
                continue
            cols = [c.column for c in mt.columns if c.column_class in classes]
            if not cols:
                continue
            quoted = ", ".join(f'"{c}"' for c in cols)
            rows = conn.execute(
                f"SELECT {quoted} FROM \"{table}\" ORDER BY {quoted}"
            ).fetchall()
            tables_out[table] = {
                "columns": cols,
                "rows": [dict(zip(cols, row, strict=True)) for row in rows],
            }
    return tables_out
