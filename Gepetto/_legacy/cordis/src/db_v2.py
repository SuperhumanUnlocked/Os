# ---
# Header_Standard: "V1.4"
# Title: "CORDIS Database v2"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.Storage.Database.V2"
# FilePath: "Gepetto/CORDIS/src/db_v2.py"
# Layer: "Storage"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Phase 2B database layer with SQLite/FTS5. Hybrid ID strategy: UUID (TEXT) for logical IDs, INTEGER sdoc for FTS5 rowid. Implements schema initialization and BM25-based search with filters."
# Version: "2.0.0"
# Created_Date: "2025-11-03"
# LastReviewed: "2025-11-03"
# DocID: "cordis-db-v2"
# Visibility: "Visible"
# Calls: ["CORDIS.Storage.Schema"]
# DependsOn: ["schema.sql"]
# ---

"""
CORDIS Database v2 - SQLite + FTS5 Storage Layer

This module provides:
- Schema initialization from schema.sql
- FTS5-based full-text search with BM25 ranking
- Filter support (system, kind, status)
- Connection management with WAL mode
- Context manager support

Design Decisions:
- UUID (TEXT) for logical IDs - future-proof for distributed ingestion
- INTEGER sdoc for FTS5 rowid - SQLite AUTOINCREMENT requirement
- PRAGMAs enforced: foreign_keys, WAL, synchronous=NORMAL
- Row factory for dict-like access

Performance:
- Target: < 300ms (WP-8 acceptance test)
- Current: ~10-50ms for small DBs (measured in tests)
- Cache optimization deferred to WP-7

Usage:
    db = CordisDB()
    db.init_schema()
    results = db.search(q="gateway trust", top_k=3, filters={"system": "Gepetto"})
"""

import sqlite3
from pathlib import Path
import time
from typing import Any, Dict, List, Optional

# Path resolution: Navigate up from src/ to CORDIS/
REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "data"
SCHEMA_FILE = REPO / "schema.sql"


class CordisDB:
    """
    CORDIS v2 Database Interface
    
    Manages SQLite connection, schema initialization, and search operations.
    Implements context manager protocol for safe connection handling.
    
    Attributes:
        db_path: Path to SQLite database file
        _conn: Active SQLite connection (lazy-initialized)
    """
    
    def __init__(self, db_path: Optional[Path] = None) -> None:
        """
        Initialize database interface.
        
        Args:
            db_path: Optional custom database path (default: data/cordis_v2.db)
        """
        self.db_path = db_path or (DATA_DIR / "cordis_v2.db")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self) -> sqlite3.Connection:
        """
        Establish database connection with optimized PRAGMAs.
        
        PRAGMAs enforced:
        - foreign_keys=ON: Referential integrity
        - journal_mode=WAL: Concurrent reads during writes
        - synchronous=NORMAL: Balanced safety/performance
        
        Returns:
            Active SQLite connection with row_factory configured
        """
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row  # Dict-like column access
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
        return self._conn

    def init_schema(self) -> None:
        """
        Initialize database schema from schema.sql.
        
        Safe to call multiple times - CREATE TABLE IF NOT EXISTS.
        Executes all PRAGMAs, creates tables, indexes, triggers.
        
        Raises:
            FileNotFoundError: If schema.sql not found
            sqlite3.Error: On SQL execution failure
        """
        conn = self.connect()
        sql = SCHEMA_FILE.read_text(encoding="utf-8")
        with conn:
            conn.executescript(sql)

    def search(
        self,
        q: str,
        top_k: int = 3,
        filters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Full-text search with FTS5 BM25 ranking.
        
        Query Syntax:
        - Simple terms: "gateway trust"
        - Phrases: '"security policy"'
        - Boolean: "gateway AND trust"
        - Prefix: "gate*"
        
        Args:
            q: Search query (FTS5 MATCH syntax)
            top_k: Max results (1-10, default 3)
            filters: Optional dict with keys:
                - system: str (e.g., "Gepetto")
                - kind: str or list (e.g., ["Doc", "Component"])
                - status: str (e.g., "active")
        
        Returns:
            Dict with:
                - took_ms: Query duration in milliseconds
                - hits: List of matching sources with metadata
                
        Example:
            >>> db.search("gateway trust", top_k=5, filters={"system": "Gepetto"})
            {
                "took_ms": 42,
                "hits": [
                    {
                        "node_id": "e3a97bfa-...",
                        "title": "Security Gateway",
                        "kind": "Component",
                        "score": -2.34,  # BM25 (lower = better)
                        "snippet": "The Security Gateway controls...",
                        "file_path": "Gepetto/System/gateway/security_gateway.py",
                        "sha1": "b6adf12c...",
                        "mtime_utc": "2025-11-02T10:44:44Z"
                    }
                ]
            }
        """
        # Validation
        if not q or not q.strip():
            return {"took_ms": 0, "hits": []}
        if top_k <= 0 or top_k > 10:
            top_k = 3

        t0 = time.perf_counter()
        conn = self.connect()
        filters = filters or {}

        params: List[Any] = [q]
        where_parts: List[str] = []

        # Base query: FTS5 search with BM25 ranking
        # JOIN chain: fts_docs -> sources (via sdoc) -> nodes (via node_id)
        sql = """
        SELECT
          n.id           AS node_id,
          n.title        AS title,
          n.kind         AS kind,
          s.file_path    AS file_path,
          s.sha1         AS sha1,
          s.mtime_utc    AS mtime_utc,
          s.excerpt      AS snippet,
          bm25(fts_docs) AS score
        FROM fts_docs
        JOIN sources s ON s.sdoc = fts_docs.rowid
        JOIN nodes   n ON n.id   = s.node_id
        WHERE fts_docs MATCH ?
        """

        # Apply optional filters
        if "system" in filters:
            where_parts.append("n.system = ?")
            params.append(filters["system"])

        if "kind" in filters:
            kinds = filters["kind"]
            if isinstance(kinds, list) and kinds:
                placeholders = ",".join(["?"] * len(kinds))
                where_parts.append(f"n.kind IN ({placeholders})")
                params.extend(kinds)
            elif isinstance(kinds, str):
                where_parts.append("n.kind = ?")
                params.append(kinds)

        if "status" in filters:
            where_parts.append("n.status = ?")
            params.append(filters["status"])

        if where_parts:
            sql += " AND " + " AND ".join(where_parts)

        # Ranking: BM25 only (lower score = better match)
        # TODO(WP-7): Add freshness tie-break for equal scores
        #   Current: ORDER BY score DESC
        #   WP-7:    ORDER BY score DESC, s.mtime_utc DESC
        #   Rationale: When BM25 scores are equal, prefer newer files
        sql += " ORDER BY score DESC LIMIT ?"
        params.append(top_k)

        # Execute query
        rows = conn.execute(sql, params).fetchall()
        took_ms = int((time.perf_counter() - t0) * 1000)

        # Build response
        hits = [{
            "node_id": r["node_id"],
            "title": r["title"],
            "kind": r["kind"],
            "score": float(r["score"]),
            "snippet": r["snippet"] or "",
            "file_path": r["file_path"],
            "sha1": r["sha1"],
            "mtime_utc": r["mtime_utc"],
        } for r in rows]

        return {"took_ms": took_ms, "hits": hits}

    def __enter__(self):
        """Context manager entry - connect to database."""
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - close connection."""
        if self._conn:
            self._conn.close()
            self._conn = None
