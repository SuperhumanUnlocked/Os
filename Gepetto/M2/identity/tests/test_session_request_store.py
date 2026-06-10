# ---
# Header_Standard: "V1.4"
# Title: "Session Request Store Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.SessionRequestStore.Tests"
# FilePath: "Gepetto/M2/identity/tests/test_session_request_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Unit tests for SQLiteSessionRequestStore: upsert, cleanup, count, approve/deny"
# Version: "1.0.0"
# DocID: "acc1100002e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.Stores.SQLiteSessionRequestStore"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""
Session Request Store Unit Tests

Tests:
- upsert() - idempotent create/update
- cleanup_expired() - remove old requests
- clear() - remove all requests
- count() - pending request count
- approve/deny workflow
"""

import pytest
from pathlib import Path
import tempfile
import os
from datetime import datetime, timedelta, timezone

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from stores.sqlite_session_request_store import SQLiteSessionRequestStore
from Gepetto.EC.file_service.test_support import apply_access_migrations


@pytest.fixture
def store():
    """Fixture: SQLiteSessionRequestStore with temp DB (schema via MigrationRunner)."""
    with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as tmp:
        db_path = Path(tmp.name)
    
    # BL-05X AP-2: stores no longer create schema in _init_db().
    # Tests must apply the access migrations against the tmp DB
    # before constructing the store.
    apply_access_migrations(db_path)
    
    store = SQLiteSessionRequestStore(db_path)
    yield store
    
    # Cleanup
    if db_path.exists():
        db_path.unlink()


def test_upsert_creates_new_request(store):
    """upsert() creates new request if not exists"""
    req = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.100",
        scopes=["read", "write"],
        reason="Integration test"
    )
    
    assert req.client_id == "test_client"
    assert req.source_ip == "192.168.1.100"
    assert req.scopes == ["read", "write"]
    assert req.reason == "Integration test"
    assert req.status == "pending"


def test_upsert_updates_existing_request(store):
    """upsert() updates timestamp on existing request (idempotent)"""
    # First upsert
    req1 = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.100"
    )
    
    # Wait a bit
    import time
    time.sleep(0.1)
    
    # Second upsert - should update timestamp
    req2 = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.101"  # Different IP
    )
    
    # Same client_id
    assert req2.client_id == req1.client_id
    
    # Updated IP
    assert req2.source_ip == "192.168.1.101"
    
    # Timestamp should be newer
    assert req2.requested_at > req1.requested_at
    
    # Should only be one request in DB
    pending = store.list_pending()
    assert len(pending) == 1


def test_upsert_defaults(store):
    """upsert() uses default values for scopes and reason"""
    req = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.100"
    )
    
    assert req.scopes == ["read"]
    assert req.reason == "MCP read operation"


def test_count_pending_requests(store):
    """count() returns number of pending requests"""
    assert store.count() == 0
    
    store.upsert("client1", "192.168.1.1")
    assert store.count() == 1
    
    store.upsert("client2", "192.168.1.2")
    assert store.count() == 2
    
    # Approve one - should decrease count
    store.approve("client1")
    assert store.count() == 1


def test_clear_removes_all(store):
    """clear() removes all pending requests"""
    store.upsert("client1", "192.168.1.1")
    store.upsert("client2", "192.168.1.2")
    
    assert store.count() == 2
    
    cleared = store.clear()
    assert cleared == 2
    assert store.count() == 0


def test_cleanup_expired_removes_old(store):
    """cleanup_expired() removes requests older than max_age"""
    # Create old request (simulate by manual SQL insert)
    old_time = (datetime.now(timezone.utc) - timedelta(minutes=65)).isoformat()
    
    with store._connect() as conn:
        conn.execute("""
            INSERT INTO session_requests 
            (client_id, requested_at, source_ip, scopes, reason, status)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            "old_client",
            old_time,
            "192.168.1.1",
            '["read"]',
            "Old request",
            "pending"
        ))
        conn.commit()
    
    # Create recent request
    store.upsert("new_client", "192.168.1.2")
    
    # Should have 2 requests
    assert store.count() == 2
    
    # Cleanup with 60min threshold
    cleaned = store.cleanup_expired(max_age_minutes=60)
    
    # Should remove 1 old request
    assert cleaned == 1
    assert store.count() == 1
    
    # Verify only new request remains
    pending = store.list_pending()
    assert len(pending) == 1
    assert pending[0].client_id == "new_client"


def test_approve_removes_and_returns_request(store):
    """approve() removes request and returns it"""
    store.upsert("test_client", "192.168.1.100")
    
    assert store.count() == 1
    
    req = store.approve("test_client")
    
    assert req is not None
    assert req.client_id == "test_client"
    assert req.status == "approved"
    
    # Should be removed from pending
    assert store.count() == 0


def test_deny_removes_request(store):
    """deny() removes request"""
    store.upsert("test_client", "192.168.1.100")
    
    assert store.count() == 1
    
    result = store.deny("test_client")
    
    assert result == True
    assert store.count() == 0


def test_upsert_does_not_reset_denied_to_pending(store):
    """upsert() must NOT silently reset a denied request back to pending.
    
    Regression test for F2 (deny -> re-pend infinite loop). The SQL upsert
    in SQLiteSessionRequestStore.upsert is guarded by
    `WHERE session_requests.status != 'denied'` so a repeated check_access
    polling cannot overwrite an explicit operator denial. The grace period
    and eventual cleanup of stale denied rows is the responsibility of
    AccessService.check_access, not this store method.
    """
    # Create and deny request
    store.upsert("test_client", "192.168.1.100")
    assert store.deny("test_client") is True
    
    # Re-upsert must NOT reset to pending
    store.upsert("test_client", "192.168.1.100")
    
    # Pending count remains 0; the denied row is untouched
    assert store.count() == 0
    
    # The denied row is still in the table with status='denied'
    with store._connect() as conn:
        row = conn.execute(
            "SELECT status FROM session_requests WHERE client_id = ?",
            ("test_client",)
        ).fetchone()
    assert row is not None
    assert row['status'] == 'denied'


def test_get_latest_denial_returns_executed_at(store):
    """get_latest_denial() returns the executed_at timestamp of the most
    recent denied session_request from the executed_requests log.
    Returns None if no denial exists.
    """
    # No denial yet
    assert store.get_latest_denial("test_client") is None
    
    # Create + deny
    store.upsert("test_client", "192.168.1.100")
    before = datetime.now(timezone.utc)
    assert store.deny("test_client") is True
    after = datetime.now(timezone.utc)
    
    # get_latest_denial returns a timestamp within [before, after]
    denial_time = store.get_latest_denial("test_client")
    assert denial_time is not None
    assert before <= denial_time <= after
    
    # Other clients are unaffected
    assert store.get_latest_denial("other_client") is None


def test_list_pending_returns_all(store):
    """list_pending() returns all pending requests"""
    store.upsert("client1", "192.168.1.1")
    store.upsert("client2", "192.168.1.2")
    store.upsert("client3", "192.168.1.3")
    
    pending = store.list_pending()
    
    assert len(pending) == 3
    assert {req.client_id for req in pending} == {"client1", "client2", "client3"}


def test_get_returns_specific_request(store):
    """get() returns specific pending request"""
    store.upsert("client1", "192.168.1.1")
    store.upsert("client2", "192.168.1.2")
    
    req = store.get("client1")
    
    assert req is not None
    assert req.client_id == "client1"
    assert req.source_ip == "192.168.1.1"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
