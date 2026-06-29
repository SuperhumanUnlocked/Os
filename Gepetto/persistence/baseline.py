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
Baseline export (BL-054 AP-1c).

A *baseline seed* is the last operator-committed, curated baseline of a DB —
distinct from a *snapshot* (full live state). It is git-tracked text and
carries only seedable columns of durable-curated tables; ephemeral state
(``runtime-never-seed``) and secrets (``secret-never-seed``) are stripped.

``export_baseline`` is strictly read-only. It first runs the full
classification enforcement (identity + vocabulary + coverage + staleness)
via ``validate_manifest`` — so the export is self-protecting: an
unclassified column, a wrong-identity DB, or an out-of-vocabulary class
hard-aborts the export rather than silently leaking or dropping data. It
then emits, for each durable-curated table, only the columns whose class is
in the requested ``classes`` set (the git baseline uses
``{"seedable-public"}``).

Import (restore) is intentionally NOT here: it must go through the owning
store's validated insert path (EC invariants), so it is EC-side — AP-1d.
"""
from __future__ import annotations

from contextlib import closing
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


def export_baseline(
    db_path: str | Path,
    manifest: DbClassificationManifest,
    policy: ResiliencePolicy,
    *,
    classes: frozenset[str],
) -> dict[str, Any]:
    """Export a DB's baseline for the given column classes.

    Read-only. Validates the manifest against the live DB, policy, and L0
    identity first (hard-abort on any fault), then emits the selected
    columns of durable-curated tables.

    Args:
        db_path:  Path to the SQLite DB. Must exist + carry the L0 stamp the
                  manifest targets.
        manifest: The owner classification manifest for this DB.
        policy:   The MK resilience policy (for the class vocabulary).
        classes:  Column classes to include (e.g. ``{"seedable-public"}``).
                  Columns of any other class are omitted.

    Returns:
        A JSON-serializable dict: db identity, schema version, the included
        classes, and per durable-curated table the included columns + rows.

    Raises:
        ClassificationError:   the manifest fails enforcement (see ``.code``).
        sqlite3.DatabaseError: ``db_path`` is not a valid SQLite database.
    """
    db_path = Path(db_path)

    # Self-protecting: full enforcement before a single row is read out.
    validate_manifest(db_path, manifest, policy)

    schema = introspect_schema(db_path)
    by_table = {t.table: t for t in manifest.tables}

    tables_out: dict[str, Any] = {}
    with closing(connect_read(db_path)) as conn:
        version = _schema_version(conn)
        for table in schema:
            mt = by_table[table]  # coverage proven by validate_manifest
            if mt.table_class != _DURABLE_CURATED:
                continue
            cols = [c.column for c in mt.columns if c.column_class in classes]
            if not cols:
                continue
            quoted = ", ".join(f'"{c}"' for c in cols)
            order = ", ".join(f'"{c}"' for c in cols)
            rows = conn.execute(
                f"SELECT {quoted} FROM \"{table}\" ORDER BY {order}"
            ).fetchall()
            tables_out[table] = {
                "columns": cols,
                "rows": [dict(zip(cols, row)) for row in rows],
            }

    return {
        "db_role": manifest.db_role,
        "schema_owner": manifest.schema_owner,
        "schema_version": version,
        "classes": sorted(classes),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tables": tables_out,
    }
