# ---
# Header_Standard: "V1.3"
# Title: "CORDIS Test Mock Data"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.Tests.Utils"
# FilePath: "Gepetto/CORDIS/tests/util_insert_mock.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Test helper for inserting mock data into CORDIS v2. Creates 3 nodes + 3 sources with diverse content for testing FTS5 search, filters, and Unicode handling."
# Version: "2.0.0"
# Created_Date: "2025-11-03"
# LastReviewed: "2025-11-03"
# DocID: "cordis-test-mock-data"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
CORDIS Test Mock Data Helper

Provides test data insertion for WP-1 unit tests.
Creates representative nodes and sources covering:
- Multiple systems (Gepetto, CORDIS)
- Multiple kinds (Doc, Code, Spec)
- Unicode content (diacritic testing)
- Various statuses (active, draft)

Mock Data:
    Node 1: Gateway Trust (Doc, Gepetto, active)
    Node 2: Search Engine (Code, CORDIS, active)
    Node 3: Architecture (Spec, Gepetto, draft) - with "Gepettó" for Unicode test
    
Usage:
    from CORDIS.tests.util_insert_mock import insert_test_data
    
    db = CordisDB(db_path=tmp_path / "test.db")
    db.init_schema()
    insert_test_data(db)
    
    # Now database has 3 searchable nodes
"""

import uuid
from datetime import datetime, timezone


def uuid4() -> str:
    """Generate UUID v4 as string."""
    return str(uuid.uuid4())


def insert_test_data(db) -> None:
    """
    Insert mock test data into CORDIS database.
    
    Creates 3 nodes with 3 sources covering different scenarios:
    - System filtering (Gepetto vs CORDIS)
    - Kind filtering (Doc, Code, Spec)
    - Unicode/diacritics ("Gepettó" vs "Gepetto")
    - Status filtering (active, draft)
    
    Args:
        db: CordisDB instance (must be initialized)
        
    Inserts:
        - 3 nodes (Gateway Trust, Search Engine, Architecture)
        - 3 sources (Status.md, db_v2.py, Architecture.md)
        - FTS5 index automatically populated via triggers
    """
    conn = db.connect()
    
    # Generate UUIDs for nodes
    n1 = uuid4()  # Gateway Trust
    n2 = uuid4()  # Search Engine
    n3 = uuid4()  # Architecture
    
    # Insert nodes
    conn.execute(
        "INSERT INTO nodes(id, kind, system, title, summary, status) VALUES(?,?,?,?,?,?)",
        (n1, "Doc", "Gepetto", "Gateway Trust", "policy doc", "active")
    )
    conn.execute(
        "INSERT INTO nodes(id, kind, system, title, summary, status) VALUES(?,?,?,?,?,?)",
        (n2, "Code", "CORDIS", "Search Engine", "fts5 index", "active")
    )
    conn.execute(
        "INSERT INTO nodes(id, kind, system, title, summary, status) VALUES(?,?,?,?,?,?)",
        (n3, "Spec", "Gepetto", "Architecture", "overview", "draft")
    )
    
    # Current timestamp in ISO8601 format
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    
    # Insert sources with excerpts
    # Note: sdoc (INTEGER AUTOINCREMENT) is generated automatically
    
    # Source 1: Gateway Trust doc
    s1 = uuid4()
    conn.execute(
        "INSERT INTO sources(id, node_id, file_path, sha1, mtime_utc, excerpt) VALUES(?,?,?,?,?,?)",
        (
            s1,
            n1,
            "workspace/Status.md",
            "deadbeef1",
            now,
            "The Security Gateway controls access levels."
        )
    )
    
    # Source 2: Search Engine code
    s2 = uuid4()
    conn.execute(
        "INSERT INTO sources(id, node_id, file_path, sha1, mtime_utc, excerpt) VALUES(?,?,?,?,?,?)",
        (
            s2,
            n2,
            "Gepetto/CORDIS/src/db_v2.py",
            "deadbeef2",
            now,
            "FTS5 powers full-text search across documents."
        )
    )
    
    # Source 3: Architecture spec (with Unicode "Gepettó" for diacritic test)
    s3 = uuid4()
    conn.execute(
        "INSERT INTO sources(id, node_id, file_path, sha1, mtime_utc, excerpt) VALUES(?,?,?,?,?,?)",
        (
            s3,
            n3,
            "workspace/Architecture.md",
            "deadbeef3",
            now,
            "Gepettó system overview and flows."  # Unicode test case
        )
    )
    
    conn.commit()
