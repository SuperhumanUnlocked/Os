"""
---
Header_Standard: "V1.4"
Title: "DB Writer Transaction Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.CORDIS.Tests"
FilePath: "Gepetto/CORDIS/tests/test_db_writer_transactions.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Unit tests for SAVEPOINT-aware transaction manager in db_writer.py. Covers top-level, nested, rollback, and reentrancy scenarios."
DocID: "test-db-writer-tx-00000000000000000000"
Visibility: "Visible"
Calls: ["Gepetto.CORDIS.Tools"]
DependsOn: ["pip:pytest@7.0+"]
---

WP-3 Transaction Tests: Validates SAVEPOINT-based nesting, rollback isolation,
and exception type preservation.
"""

import sqlite3
import pytest
from pathlib import Path
import sys

# Add CORDIS to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.db_writer import _tx


def setup_test_db():
    """Create in-memory DB with test table."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row  # Enable column access by name/index
    conn.execute("CREATE TABLE test (id INTEGER PRIMARY KEY, value TEXT)")
    return conn


def test_top_level_transaction():
    """Top-level _tx should use BEGIN IMMEDIATE / COMMIT."""
    conn = setup_test_db()
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'a')")
    
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 1, "Top-level commit failed"


def test_nested_transaction():
    """Nested _tx should use SAVEPOINT / RELEASE SAVEPOINT."""
    conn = setup_test_db()
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'a')")
        with _tx(conn):
            conn.execute("INSERT INTO test VALUES (2, 'b')")
    
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 2, "Nested transaction commit failed"


def test_nested_rollback_isolation():
    """Inner transaction rollback should NOT affect outer transaction."""
    conn = setup_test_db()
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'a')")
        try:
            with _tx(conn):
                conn.execute("INSERT INTO test VALUES (2, 'b')")
                raise ValueError("Intentional test error")
        except ValueError:
            pass
        conn.execute("INSERT INTO test VALUES (3, 'c')")
    
    # Only rows 1 and 3 should exist (row 2 rolled back)
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 2, f"Expected 2 rows, got {count}"
    
    values = [row['value'] for row in conn.execute("SELECT value FROM test ORDER BY id")]
    assert values == ['a', 'c'], f"Expected ['a', 'c'], got {values}"


def test_exception_type_preservation():
    """_tx should NOT modify exception types (e.g., IntegrityError stays IntegrityError)."""
    conn = setup_test_db()
    conn.execute("CREATE UNIQUE INDEX idx_test_id ON test(id)")
    
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        with _tx(conn):
            conn.execute("INSERT INTO test VALUES (1, 'a')")
            conn.execute("INSERT INTO test VALUES (1, 'b')")  # Duplicate key
    
    # Verify exception type unchanged
    assert isinstance(exc_info.value, sqlite3.IntegrityError)
    
    # Verify rollback happened (no rows inserted)
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 0, "Rollback failed on IntegrityError"


def test_deferred_vs_immediate_mix():
    """_tx should handle pre-existing transaction (from early write) correctly."""
    conn = setup_test_db()
    
    # Simulate early write BEFORE _tx (triggers implicit transaction)
    conn.execute("INSERT INTO test VALUES (1, 'early')")
    
    # Now use _tx (should detect in_transaction=True → use SAVEPOINT)
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (2, 'in_tx')")
        with _tx(conn):
            conn.execute("INSERT INTO test VALUES (3, 'nested')")
    
    # Commit the outer implicit transaction
    conn.commit()
    
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 3, f"Expected 3 rows, got {count}"


def test_inner_error_without_outer_loss():
    """Inner transaction error should not corrupt outer transaction data."""
    conn = setup_test_db()
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'outer_before')")
        
        try:
            with _tx(conn):
                conn.execute("INSERT INTO test VALUES (2, 'inner')")
                raise RuntimeError("Inner failure")
        except RuntimeError:
            pass
        
        conn.execute("INSERT INTO test VALUES (3, 'outer_after')")
    
    # Expected: rows 1 and 3 exist (row 2 rolled back)
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 2, f"Expected 2 rows, got {count}"
    
    ids = [row[0] for row in conn.execute("SELECT id FROM test ORDER BY id")]
    assert ids == [1, 3], f"Expected [1, 3], got {ids}"


def test_reentrancy_smoke():
    """Nested _tx calls should not cause SAVEPOINT collisions."""
    conn = setup_test_db()
    
    def inner_func(conn, value):
        with _tx(conn):
            conn.execute("INSERT INTO test VALUES (?, ?)", (value, f"inner_{value}"))
    
    def outer_func(conn):
        with _tx(conn):
            conn.execute("INSERT INTO test VALUES (1, 'outer')")
            inner_func(conn, 2)
            inner_func(conn, 3)
    
    outer_func(conn)
    
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 3, f"Expected 3 rows, got {count}"


def test_isolation_level_restoration():
    """_tx should restore original isolation_level after top-level transaction."""
    conn = setup_test_db()
    
    # Set non-default isolation level
    conn.isolation_level = "DEFERRED"
    original_level = conn.isolation_level
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'a')")
    
    # Verify isolation_level restored
    assert conn.isolation_level == original_level, \
        f"isolation_level not restored: {conn.isolation_level} != {original_level}"


def test_isolation_level_already_none():
    """_tx should handle conn.isolation_level=None gracefully (no double-set)."""
    conn = setup_test_db()
    conn.isolation_level = None  # Manual transaction mode
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'a')")
    
    # Verify no crash and data committed
    count = conn.execute("SELECT COUNT(*) FROM test").fetchone()[0]
    assert count == 1, "Transaction with isolation_level=None failed"


@pytest.mark.xfail(raises=sqlite3.OperationalError, strict=True, 
                   reason="Manual commit inside _tx is forbidden and causes 'no transaction is active' error")
def test_manual_commit_forbidden():
    """Manual conn.commit() inside _tx should fail (documents why it's bad)."""
    conn = setup_test_db()
    
    with _tx(conn):
        conn.execute("INSERT INTO test VALUES (1, 'a')")
        conn.commit()  # This is BAD - commits prematurely, breaking _tx's COMMIT


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
