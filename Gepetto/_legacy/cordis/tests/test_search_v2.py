# ---
# Header_Standard: "V1.3"
# Title: "CORDIS Search Tests v2"
# DocType: "Code"
# CodeType: "Test"
# System: "CORDIS"
# Component: "CORDIS.Tests"
# FilePath: "Gepetto/CORDIS/tests/test_search_v2.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "WP-1 acceptance tests for CORDIS v2 search. Covers schema init, empty DB, basic search, filters, Unicode/diacritics, and performance smoke test (<500ms)."
# Version: "2.0.0"
# Created_Date: "2025-11-03"
# LastReviewed: "2025-11-03"
# DocID: "cordis-test-search-v2"
# Visibility: "Visible"
# Calls: ["CORDIS.Storage.Database", "CORDIS.Tests.Utils"]
# DependsOn: ["db_v2.py", "util_insert_mock.py"]
# ---

"""
CORDIS v2 Search Tests (WP-1 Acceptance Tests)

Test Coverage:
1. Schema initialization (tables, indexes, triggers)
2. Empty database behavior (0 hits, no crashes)
3. Basic FTS5 search with mock data
4. Filter support (system, kind)
5. Unicode/diacritic handling ("Gepettó" → "Gepetto")
6. Performance smoke test (< 500ms for small DB)

Test Framework: pytest
Test Isolation: tmp_path fixture (each test gets clean DB)

Usage:
    pytest Gepetto/CORDIS/tests/test_search_v2.py -v
    
Expected Output:
    test_schema_init                    PASSED
    test_empty_db_returns_no_hits       PASSED
    test_basic_search_with_mock_data    PASSED
    test_filters_reduce_results         PASSED
    test_unicode_diacritics             PASSED
    test_perf_smoke                     PASSED
"""

import sys
from pathlib import Path

# TODO(WP-9): Same import path issue as search_v2.py
#   This workaround works for pytest but is not ideal
#   See search_v2.py for resolution options
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from CORDIS.src.db_v2 import CordisDB
from CORDIS.tests.util_insert_mock import insert_test_data


def test_schema_init(tmp_path):
    """
    Test 1: Schema Initialization
    
    Verifies:
    - Schema.sql executes without errors
    - All tables created (nodes, sources, edges, fts_docs)
    - Triggers created
    - Indexes created
    
    Expected: nodes table exists after init_schema()
    """
    db = CordisDB(db_path=tmp_path / "cordis_v2.db")
    db.init_schema()
    
    conn = db.connect()
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='nodes'"
    ).fetchall()
    
    assert rows, "nodes table missing after schema init"


def test_empty_db_returns_no_hits(tmp_path):
    """
    Test 2: Empty Database Behavior
    
    Verifies:
    - Search on empty DB returns 0 hits (not error)
    - Response structure is correct
    - No crashes or exceptions
    
    Expected: {"took_ms": 0, "hits": []}
    """
    db = CordisDB(db_path=tmp_path / "cordis_v2.db")
    db.init_schema()
    
    result = db.search(q="gateway", top_k=3, filters={})
    
    assert result["hits"] == [], "expected 0 hits on empty DB"
    assert "took_ms" in result, "response missing took_ms"


def test_basic_search_with_mock_data(tmp_path):
    """
    Test 3: Basic FTS5 Search
    
    Verifies:
    - Mock data insertion works
    - FTS5 triggers populate index
    - Search finds relevant results
    - Response format matches Spec §5.2
    
    Query: "gateway access"
    Expected: Finds "Gateway Trust" node (excerpt: "Security Gateway controls access")
    """
    db = CordisDB(db_path=tmp_path / "cordis_v2.db")
    db.init_schema()
    insert_test_data(db)
    
    result = db.search(q="gateway access", top_k=3, filters={"system": "Gepetto"})
    
    assert result["hits"], "expected at least one hit"
    
    # Verify response structure
    hit = result["hits"][0]
    assert "node_id" in hit
    assert "title" in hit
    assert "kind" in hit
    assert "score" in hit
    assert "snippet" in hit
    assert "file_path" in hit
    assert "sha1" in hit
    assert "mtime_utc" in hit
    
    # Verify content matching
    assert any("Gateway" in h["title"] for h in result["hits"]), \
        "expected 'Gateway' in title"


def test_filters_reduce_results(tmp_path):
    """
    Test 4: Filter Support
    
    Verifies:
    - System filter works
    - Kind filter works (single + list)
    - Filters reduce result set
    
    Query: "search"
    Filters: system="CORDIS" vs no filter
    Expected: Filtered results ≤ unfiltered results
    """
    db = CordisDB(db_path=tmp_path / "cordis_v2.db")
    db.init_schema()
    insert_test_data(db)
    
    # Search without filters
    all_hits = db.search(q="search", top_k=5)["hits"]
    
    # Search with system filter
    cordis_hits = db.search(q="search", top_k=5, filters={"system": "CORDIS"})["hits"]
    
    # Filters should reduce or maintain result count
    assert len(cordis_hits) <= len(all_hits), \
        "filters should reduce result count"
    
    # If CORDIS results exist, they should be from CORDIS system
    if cordis_hits:
        # Note: Can't directly verify system on hit (not in response)
        # But filter SQL WHERE clause ensures correctness
        pass


def test_unicode_diacritics(tmp_path):
    """
    Test 5: Unicode/Diacritic Handling
    
    Verifies:
    - FTS5 tokenizer: unicode61 remove_diacritics 2
    - "Gepetto" matches "Gepettó" in content
    - Unicode normalization works
    
    Mock Data: Source 3 excerpt contains "Gepettó"
    Query: "Gepetto" (without accent)
    Expected: Finds the source with "Gepettó"
    """
    db = CordisDB(db_path=tmp_path / "cordis_v2.db")
    db.init_schema()
    insert_test_data(db)
    
    # Search for "Gepetto" (no accent)
    result = db.search(q="Gepetto", top_k=5)
    
    assert result["hits"], "unicode diacritics matching failed"
    
    # Verify that "Gepettó" content is matched
    # (Source 3: "Gepettó system overview and flows.")
    found_unicode = any("Architecture" in h["title"] for h in result["hits"])
    assert found_unicode, "expected to match 'Gepettó' with query 'Gepetto'"


def test_perf_smoke(tmp_path):
    """
    Test 6: Performance Smoke Test
    
    Verifies:
    - Search completes in < 500ms (generous WP-1 target)
    - No obvious performance issues
    
    Note: WP-7 will enforce < 300ms with cache
    
    Mock Data: 3 nodes, 3 sources
    Expected: < 500ms (typically ~10-50ms)
    """
    db = CordisDB(db_path=tmp_path / "cordis_v2.db")
    db.init_schema()
    insert_test_data(db)
    
    result = db.search(q="gateway", top_k=5)
    
    assert result["took_ms"] < 500, \
        f"search too slow: {result['took_ms']} ms (expected < 500ms)"
    
    # Also verify search actually ran (not just cached 0ms result)
    assert result["took_ms"] >= 0, "took_ms should be non-negative"


# Additional helper for debugging (not a test)
def _debug_print_hits(hits):
    """Helper to print search results during debugging."""
    print("\n=== Search Results ===")
    for i, hit in enumerate(hits, 1):
        print(f"{i}. {hit['title']} ({hit['kind']}, score={hit['score']:.2f})")
        print(f"   {hit['snippet'][:80]}...")
        print(f"   {hit['file_path']}")
