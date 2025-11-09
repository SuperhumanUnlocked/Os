"""
Database helpers for CORDIS v2.1
Implements ChatGPT's surgical tweaks for production safety.
"""

import json
import re
import sqlite3
import sys
from contextlib import contextmanager
from typing import Any


# Tweak #5: Metadata size guard
MAX_METADATA_SIZE = 32 * 1024  # 32 KB


def normalize_file_path(path: str) -> str:
    """
    Canonical form for database lookups.
    Implements ChatGPT's path normalization rules.
    
    Rules:
    1. Forward slashes only
    2. Collapse duplicate separators
    3. Windows: Lowercase (preserve drive letter pattern C:)
    """
    # Forward slashes only
    path = path.replace('\\', '/')
    
    # Collapse duplicate separators
    path = re.sub(r'/+', '/', path)
    
    # Windows: Lowercase for consistency
    if sys.platform == 'win32':
        parts = path.split('/', 1)
        if len(parts) == 2 and len(parts[0]) == 2 and parts[0][1] == ':':
            # Drive letter: C: (uppercase), rest lowercase
            path = parts[0].upper() + '/' + parts[1].lower()
        else:
            path = path.lower()
    
    return path


def validate_metadata(metadata: dict) -> str:
    """
    Validate and serialize metadata JSON.
    Enforces 32 KB size limit (Tweak #5).
    
    Raises:
        ValueError: If metadata exceeds size limit
    """
    metadata_json = json.dumps(metadata, separators=(',', ':'))  # Compact
    
    size_bytes = len(metadata_json.encode('utf-8'))
    if size_bytes > MAX_METADATA_SIZE:
        raise ValueError(
            f"metadata_json exceeds {MAX_METADATA_SIZE} bytes: "
            f"{size_bytes} bytes"
        )
    
    return metadata_json


@contextmanager
def db_transaction(conn: sqlite3.Connection):
    """
    Transaction context manager with BEGIN IMMEDIATE.
    Ensures atomic operations with proper rollback on error.
    
    Usage:
        with db_transaction(conn) as cur:
            cur.execute("INSERT ...")
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db_connection(db_path: str) -> sqlite3.Connection:
    """
    Initialize database connection with production PRAGMAs.
    Tweak #2: Per-connection PRAGMA enforcement.
    
    Critical: SQLite PRAGMAs are connection-scoped!
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # Dict-like row access
    
    # Tweak #2: Set PRAGMAs per connection
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    
    return conn


def validate_sha1(sha1: str) -> bool:
    """
    Validate SHA1 format (40 lowercase hex chars).
    Python-side validation (ChatGPT's recommendation over DB CHECK).
    """
    return bool(re.match(r'^[0-9a-f]{40}$', sha1))


def validate_mtime_utc(mtime: str) -> bool:
    """
    Validate ISO 8601 UTC timestamp format.
    Python-side validation (more flexible than DB CHECK).
    
    Expected: YYYY-MM-DDTHH:MM:SSZ
    """
    return bool(re.match(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$', mtime))
