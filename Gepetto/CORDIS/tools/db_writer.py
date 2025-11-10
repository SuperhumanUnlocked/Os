"""
---
Header_Standard: "V1.3"
Title: "CORDIS Database Writer"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.CORDIS.Tools.DBWriter"
FilePath: "Gepetto/CORDIS/tools/db_writer.py"
Layer: "Data"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Upserts sources into CORDIS v2.1 with rename detection, change classification, and metadata validation."
DocID: "b2e4d9a1c6f3b8e2d1a7c4f9b3e6d2a8"
Visibility: "Visible"
Calls: []
DependsOn: ["pip:sqlite3"]
---

WP-2: DB writer for CORDIS v2.1

Responsibilities:
- Upsert into sources with primary identity (node_id, file_path)
- Rename detection via secondary lookup (node_id, sha1)
- Correctly classify actions: created | updated_full | updated_meta | skipped
- Store full metadata JSON (caller-controlled)
- Be explicit, keyword-only, and NULL-safe
"""

from __future__ import annotations

import json
import sqlite3
import uuid
import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Dict, Tuple, Literal, Optional, Any

log = logging.getLogger(__name__)

ActionType = Literal["created", "updated_full", "updated_meta", "skipped"]

# Hard guards
MAX_METADATA_BYTES = 32 * 1024  # 32 KB


def _now_utc_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def _serialize_metadata(metadata: Dict[str, Any]) -> str:
    """
    Caller provides the full metadata dict. We only serialize and size-check.
    No hidden auto-enrichment here.
    """
    data = json.dumps(metadata or {}, separators=(",", ":"), ensure_ascii=False)
    if len(data.encode("utf-8")) > MAX_METADATA_BYTES:
        raise ValueError(
            f"metadata_json exceeds {MAX_METADATA_BYTES} bytes "
            f"({len(data.encode('utf-8'))} bytes)"
        )
    return data


@contextmanager
def _tx(conn: sqlite3.Connection, name: str | None = None):
    """
    SAVEPOINT-aware transaction helper for nested calls.
    
    Design:
        - Top-level: BEGIN IMMEDIATE / COMMIT / ROLLBACK
        - Nested: SAVEPOINT / RELEASE SAVEPOINT / ROLLBACK TO SAVEPOINT
        - Fallback: Yield without bracketing (SQLite < 3.6.8, rare)
    
    Args:
        conn: SQLite connection
        name: Optional SAVEPOINT name. If None, auto-generates UUID.
              WARNING: If provided, caller must ensure uniqueness to avoid collisions.
    
    Raises:
        Exception: Re-raises any exception after rollback WITHOUT modifying type.
                   E.g., IntegrityError remains IntegrityError.
    
    Note:
        This context manager does NOT alter exception types. All exceptions
        are re-raised as-is after appropriate rollback.
    """
    top_level = not conn.in_transaction
    
    if top_level:
        # Top-level transaction: Use BEGIN IMMEDIATE
        old_iso = conn.isolation_level
        
        # Guard: Only modify isolation_level if it's not already None
        if old_iso is not None:
            conn.isolation_level = None  # Manual transaction control
        
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise  # Re-raise WITHOUT modifying exception type
        finally:
            # Restore original isolation_level (if we changed it)
            if old_iso is not None:
                conn.isolation_level = old_iso
    else:
        # Nested call: Use SAVEPOINT
        sp = name or f"sp_{uuid.uuid4().hex[:8]}"
        
        try:
            conn.execute(f"SAVEPOINT {sp}")
            try:
                yield
                conn.execute(f"RELEASE SAVEPOINT {sp}")
            except Exception:
                # Critical: ROLLBACK TO before RELEASE
                conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                conn.execute(f"RELEASE SAVEPOINT {sp}")
                raise  # Re-raise WITHOUT modifying exception type
        except sqlite3.OperationalError:
            # Fallback: SAVEPOINT not supported (SQLite < 3.6.8, extremely rare)
            log.warning("SAVEPOINT unsupported; proceeding without bracketed tx")
            yield


def _fetch_one(conn: sqlite3.Connection, sql: str, args: tuple) -> Optional[sqlite3.Row]:
    cur = conn.execute(sql, args)
    row = cur.fetchone()
    cur.close()
    return row


def _json_equal(a: Optional[str], b: Optional[str]) -> bool:
    """
    Compare JSON dicts in TEXT columns safely, treating NULL as {}.
    """
    try:
        da = json.loads(a or "{}")
        db = json.loads(b or "{}")
        return da == db
    except Exception:
        # If either side is malformed, treat as different so we overwrite with valid JSON.
        return False


def _ensure_row_factory(conn: sqlite3.Connection):
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def upsert_source(
    conn: sqlite3.Connection,
    *,
    node_id: str,
    file_path: str,
    sha1_normalized: str,
    sha1_raw: str,
    mtime_utc: str,
    excerpt: Optional[str],
    full_text: Optional[str],
    metadata: Dict[str, Any],
) -> Tuple[ActionType, Dict]:
    """
    Inserts or updates a source row under the agreed WP-2 rules.

    Returns (action, details):
      action in {"created", "updated_full", "updated_meta", "skipped"}

    Note:
        - `sha1_normalized` wird in der Spalte `sha1` gespeichert.
        - `sha1_raw` bleibt Teil des `metadata_json` (zur Nachvollziehbarkeit).
        - Foreign key requires nodes(id)=node_id to exist.
        - Primary identity: UNIQUE(node_id, file_path)
        - Rename detection: lookup on (node_id, sha1)
        - updated_full: sha1 changed -> content fields and meta replaced
        - updated_meta: sha1 same but metadata changed OR rename detected
        - skipped: sha1 and metadata unchanged
    """
    _ensure_row_factory(conn)
    meta_json = _serialize_metadata(metadata)

    with _tx(conn):
        # 1) Primary lookup by identity (node_id, file_path)
        existing = _fetch_one(
            conn,
            """
            SELECT sdoc, id, sha1, metadata_json
            FROM sources
            WHERE node_id = ? AND file_path = ?
            """,
            (node_id, file_path),
        )

        if existing:
            # Content changed?
            if existing["sha1"] != sha1_normalized:
                conn.execute(
                    """
                    UPDATE sources
                    SET sha1 = ?, mtime_utc = ?, excerpt = ?, full_text = ?, metadata_json = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE sdoc = ?
                    """,
                    (sha1_normalized, mtime_utc, excerpt, full_text, meta_json, existing["sdoc"]),
                )
                return ("updated_full", {"sdoc": existing["sdoc"], "path": file_path})

            # Metadata only changed?
            if not _json_equal(existing["metadata_json"], meta_json):
                conn.execute(
                    """
                    UPDATE sources
                    SET mtime_utc = ?, metadata_json = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE sdoc = ?
                    """,
                    (mtime_utc, meta_json, existing["sdoc"]),
                )
                return ("updated_meta", {"sdoc": existing["sdoc"], "path": file_path})

            # Nothing changed
            return ("skipped", {"sdoc": existing["sdoc"], "path": file_path})

        # 2) Secondary lookup: rename detection (same node, same content)
        renamed = _fetch_one(
            conn,
            """
            SELECT sdoc, id, file_path, metadata_json
            FROM sources
            WHERE node_id = ? AND sha1 = ?
            """,
            (node_id, sha1_normalized),
        )

        if renamed:
            # Treat as rename: update file_path and metadata/mtime only
            # Note: we do not touch excerpt/full_text here because content hash is identical.
            if (renamed["file_path"] != file_path) or (not _json_equal(renamed["metadata_json"], meta_json)):
                conn.execute(
                    """
                    UPDATE sources
                    SET file_path = ?, mtime_utc = ?, metadata_json = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE sdoc = ?
                    """,
                    (file_path, mtime_utc, meta_json, renamed["sdoc"]),
                )
                return (
                    "updated_meta",
                    {
                        "sdoc": renamed["sdoc"],
                        "old_path": renamed["file_path"],
                        "new_path": file_path,
                        "reason": "rename_detected",
                    },
                )
            # If path and metadata already match, it is effectively a skip
            return ("skipped", {"sdoc": renamed["sdoc"], "path": file_path, "reason": "rename_already_applied"})

        # 3) Insert new row
        source_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO sources
                (id, node_id, file_path, line_start, line_end, sha1, mtime_utc, excerpt, full_text, metadata_json, updated_at)
            VALUES
                (?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (source_id, node_id, file_path, sha1_normalized, mtime_utc, excerpt, full_text, meta_json),
        )

        sdoc = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        return ("created", {"id": source_id, "sdoc": sdoc, "path": file_path})


# Optional: tiny CLI for smoke usage, intentionally minimal.
if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Ad hoc upsert for a single file into CORDIS sources.")
    parser.add_argument("--db", required=True, help="Path to cordis.db")
    parser.add_argument("--node", required=True, help="nodes.id to attach this source to (must exist)")
    parser.add_argument("--path", required=True, help="file_path to store (normalized upstream)")
    parser.add_argument("--sha1", required=True, help="sha1_normalized (40 hex)")
    parser.add_argument("--mtime", required=True, help="ISO 8601 UTC, e.g. 2025-11-03T20:00:00Z")
    parser.add_argument("--excerpt", default=None)
    parser.add_argument("--fulltext", default=None)
    parser.add_argument("--metadata", default="{}", help="JSON object string")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    try:
        result = upsert_source(
            conn,
            node_id=args.node,
            file_path=args.path,
            sha1_normalized=args.sha1,
            sha1_raw=args.sha1,  # stored only in metadata by caller if desired
            mtime_utc=args.mtime,
            excerpt=args.excerpt,
            full_text=args.fulltext,
            metadata=json.loads(args.metadata),
        )
        print(result)
    finally:
        conn.close()
