"""
db_writer.py
WP-2: Source upsert with dual-key identity and trigger smoke-test.

Identity:
  - Primary lookup: (node_id, file_path) UNIQUE
  - Rename detection: secondary lookup by (node_id, sha1)

Actions:
  - created
  - updated_full  (content changed)
  - updated_meta  (metadata changed, content same OR rename detected)
  - skipped       (nothing changed)

Notes:
  - FTS5 is external-content. Triggers listen on INSERT/DELETE and UPDATE OF excerpt,node_id.
  - Updating sha1 or metadata_json alone does not touch FTS (by design).
"""

from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timedelta
from typing import Literal, Tuple, Dict

# Type safety (Claude's addition)
Action = Literal["created", "updated_full", "updated_meta", "skipped"]

MAX_METADATA_SIZE = 32 * 1024  # bytes


@contextmanager
def db_transaction(conn: sqlite3.Connection):
    """Transaction context with BEGIN IMMEDIATE."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _now_utc() -> str:
    """Current UTC timestamp in ISO 8601 format."""
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_file_path(path: str) -> str:
    """
    Canonicalize file path for database lookups.
    
    Rules:
    - Forward slashes only
    - Collapse duplicate separators
    - Windows: Drive letter uppercase, rest lowercase
    """
    import re, sys
    p = path.replace("\\", "/")
    p = re.sub(r"/+", "/", p)
    if sys.platform.startswith("win"):
        parts = p.split("/", 1)
        if len(parts) == 2 and len(parts[0]) == 2 and parts[0][1] == ":":
            p = parts[0].upper() + "/" + parts[1].lower()
        else:
            p = p.lower()
    return p


def _serialize_metadata(metadata: dict) -> str:
    """
    Serialize metadata to compact JSON with size guard.
    
    Raises:
        ValueError: If metadata exceeds 32 KB
    """
    data = json.dumps(metadata, separators=(",", ":"))
    if len(data.encode("utf-8")) > MAX_METADATA_SIZE:
        raise ValueError(
            f"metadata_json exceeds {MAX_METADATA_SIZE} bytes "
            f"(got {len(data.encode('utf-8'))})"
        )
    return data


def validate_db_triggers(db_path: str, cache_ttl_hours: int = 24) -> bool:
    """
    Smoke test for FTS5 triggers. Cached in a sidecar file for TTL hours.
    
    Tests:
    1. INSERT → FTS entry created
    2. UPDATE excerpt → FTS updated
    3. DELETE → FTS entry removed
    
    Returns:
        True if all triggers work correctly
    
    Raises:
        RuntimeError: If any trigger fails (with explicit expected/actual counts)
    """
    cache_file = Path(db_path).with_suffix(".triggers.ok.txt")
    if cache_file.exists():
        try:
            ts = datetime.fromisoformat(cache_file.read_text().strip())
            if datetime.utcnow() - ts < timedelta(hours=cache_ttl_hours):
                return True
        except Exception:
            pass  # ignore stale or broken cache

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    
    try:
        with db_transaction(conn):
            # Create unique test node (Claude's fix: proper cleanup)
            test_node = f"TEST-NODE-{uuid.uuid4()}"
            conn.execute(
                "INSERT INTO nodes(id, kind, system, title) "
                "VALUES(?, 'doc', 'TEST', 'Trigger Test Node')",
                (test_node,),
            )

            # Test 1: INSERT → FTS entry created
            test_source = f"TEST-SOURCE-{uuid.uuid4()}"
            cur = conn.execute(
                "INSERT INTO sources(id, node_id, file_path, sha1, mtime_utc, excerpt, full_text, metadata_json, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)",
                (
                    test_source,
                    test_node,
                    "__trigger_test__.md",
                    "0" * 40,
                    _now_utc(),
                    "hello world",
                    None,
                    "{}",
                ),
            )
            sdoc = cur.lastrowid

            # Verify FTS row exists (Claude's fix: explicit count in error)
            cnt = conn.execute(
                "SELECT count(*) AS c FROM fts_docs WHERE rowid = ?", (sdoc,)
            ).fetchone()["c"]
            
            if cnt != 1:
                raise RuntimeError(
                    f"fts_docs insert trigger failed: expected 1, got {cnt}"
                )

            # Test 2: UPDATE excerpt → FTS refreshed
            conn.execute(
                "UPDATE sources SET excerpt = 'updated' WHERE sdoc = ?", (sdoc,)
            )
            
            row = conn.execute(
                "SELECT excerpt FROM fts_docs WHERE rowid = ?", (sdoc,)
            ).fetchone()
            
            # Claude's fix: explicit expected/actual in error
            got = None if not row else row["excerpt"]
            if got != "updated":
                raise RuntimeError(
                    f"fts_docs update trigger failed: expected 'updated', got {got!r}"
                )

            # Test 3: DELETE → FTS tombstone
            conn.execute("DELETE FROM sources WHERE sdoc = ?", (sdoc,))
            
            cnt2 = conn.execute(
                "SELECT count(*) AS c FROM fts_docs WHERE rowid = ?", (sdoc,)
            ).fetchone()["c"]
            
            if cnt2 != 0:
                raise RuntimeError(
                    f"fts_docs delete trigger failed: expected 0, got {cnt2}"
                )

            # Claude's fix: Explicit cleanup (CASCADE handles sources)
            conn.execute("DELETE FROM nodes WHERE id = ?", (test_node,))

        # Success: Write cache
        cache_file.write_text(datetime.utcnow().isoformat())
        return True
        
    finally:
        conn.close()


def upsert_source(
    conn: sqlite3.Connection,
    *,  # ChatGPT's fix: keyword-only arguments
    node_id: str,
    file_path: str,
    sha1_normalized: str,
    sha1_raw: str,
    mtime_utc: str,
    excerpt: str,
    full_text: str | None,
    metadata: dict,
) -> Tuple[Action, Dict]:  # Claude's fix: Type hint with Literal
    """
    Upsert a source for (node_id, file_path). Returns (action, details).
    
    Actions:
        - created: New source inserted
        - updated_full: Content changed (sha1 differs)
        - updated_meta: Metadata changed OR file renamed
        - skipped: No changes detected
    
    Decision Tree:
        1. Primary lookup (node_id, file_path):
           - If sha1 changed → updated_full
           - If metadata changed → updated_meta
           - Else → skipped
        2. Secondary lookup (node_id, sha1):
           - If found with different path → updated_meta (rename detected)
        3. No match → created
    
    Args:
        conn: Database connection (caller-managed)
        node_id: UUID of parent node
        file_path: File path (will be normalized)
        sha1_normalized: Content hash (40 hex chars, lowercase)
        sha1_raw: Raw file hash (for metadata only)
        mtime_utc: ISO 8601 UTC timestamp
        excerpt: Extracted snippets for FTS
        full_text: Complete content (only for fulltext exceptions)
        metadata: Audit trail dict (caller provides complete metadata)
    
    Returns:
        (action, details) where details includes sdoc, id, and reason
    """
    fp_norm = normalize_file_path(file_path)
    meta_json = _serialize_metadata(metadata)

    conn.row_factory = sqlite3.Row

    with db_transaction(conn):
        # 1) Primary lookup: (node_id, file_path)
        existing = conn.execute(
            "SELECT sdoc, id, sha1, metadata_json FROM sources "
            "WHERE node_id = ? AND file_path = ?",
            (node_id, fp_norm),
        ).fetchone()

        if existing:
            old_sha = existing["sha1"]
            old_meta = existing["metadata_json"] or "{}"  # ChatGPT's fix: NULL-safe

            # Content changed?
            if old_sha != sha1_normalized:
                conn.execute(
                    "UPDATE sources SET sha1 = ?, mtime_utc = ?, excerpt = ?, "
                    "full_text = ?, metadata_json = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE sdoc = ?",
                    (sha1_normalized, mtime_utc, excerpt, full_text, meta_json, existing["sdoc"]),
                )
                return "updated_full", {
                    "sdoc": existing["sdoc"],
                    "id": existing["id"],
                    "reason": "content_changed"
                }

            # Metadata changed?
            if json.loads(old_meta) != json.loads(meta_json):
                conn.execute(
                    "UPDATE sources SET mtime_utc = ?, metadata_json = ?, "
                    "updated_at = CURRENT_TIMESTAMP WHERE sdoc = ?",
                    (mtime_utc, meta_json, existing["sdoc"]),
                )
                return "updated_meta", {
                    "sdoc": existing["sdoc"],
                    "id": existing["id"],
                    "reason": "metadata_changed"
                }

            # No changes
            return "skipped", {
                "sdoc": existing["sdoc"],
                "id": existing["id"]
            }

        # 2) Secondary lookup: rename detection by (node_id, sha1)
        renamed = conn.execute(
            "SELECT sdoc, id, file_path FROM sources "
            "WHERE node_id = ? AND sha1 = ?",
            (node_id, sha1_normalized),
        ).fetchone()

        if renamed:
            # Same content, same node, moved path
            conn.execute(
                "UPDATE sources SET file_path = ?, mtime_utc = ?, metadata_json = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE sdoc = ?",
                (fp_norm, mtime_utc, meta_json, renamed["sdoc"]),
            )
            return "updated_meta", {
                "sdoc": renamed["sdoc"],
                "id": renamed["id"],
                "reason": "rename_detected",
                "old_path": renamed["file_path"],
                "new_path": fp_norm,
            }

        # 3) New source (Claude's fix: UUID instead of timestamp)
        new_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO sources(id, node_id, file_path, sha1, mtime_utc, excerpt, "
            "full_text, metadata_json, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)",
            (new_id, node_id, fp_norm, sha1_normalized, mtime_utc, excerpt, full_text, meta_json),
        )
        sdoc = conn.execute("SELECT last_insert_rowid() AS r").fetchone()["r"]
        
        return "created", {
            "id": new_id,
            "sdoc": sdoc,
            "file_path": fp_norm
        }
