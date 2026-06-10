# ---
# Header_Standard: "V1.4"
# Title: "Session Manager Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.SessionManager.Tests"
# FilePath: "Gepetto/M2/identity/tests/test_session_manager.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Unit tests for SessionManager: create, timeout, refresh, terminate, list"
# DocID: "acc1100001e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.SessionManager"
#   - "Gepetto.M2.Identity.Stores.InMemoryStore"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""
Session Manager Unit Tests

Tests:
- Session creation and retrieval
- Timeout behavior
- Activity refresh
- Session termination
- Active session listing
"""

import pytest
from datetime import datetime, timedelta, timezone
import sys
import os

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from session_manager import SessionManager
from stores.in_memory_store import InMemorySessionStore


@pytest.fixture
def session_manager():
    """Fixture: SessionManager with 5 minute timeout"""
    store = InMemorySessionStore()
    return SessionManager(store, timeout_minutes=5)


def test_requires_session_external():
    """External clients require session"""
    store = InMemorySessionStore()
    manager = SessionManager(store)
    
    assert manager.requires_session("external") == True


def test_requires_session_local():
    """Local clients do not require session"""
    store = InMemorySessionStore()
    manager = SessionManager(store)
    
    assert manager.requires_session("local_remote") == False
    assert manager.requires_session("admin") == False


def test_create_session(session_manager):
    """Session creation returns valid session ID"""
    session_id = session_manager.create_session("claude_desktop", root_revision=1)
    
    assert session_id is not None
    assert session_id.startswith("sess_")
    assert len(session_id) > 10


def test_check_session_active(session_manager):
    """Active session check returns session ID"""
    # Create session
    session_id = session_manager.create_session("claude_desktop", root_revision=1)
    
    # Check session
    retrieved_id = session_manager.check_session("claude_desktop", current_revision=1)
    
    assert retrieved_id == session_id


def test_check_session_missing(session_manager):
    """Check session for non-existent client returns None"""
    result = session_manager.check_session("unknown_client", current_revision=1)
    
    assert result is None


def test_session_timeout(session_manager):
    """Expired session returns None on check"""
    # Create session with 1 second timeout
    short_manager = SessionManager(InMemorySessionStore(), timeout_minutes=0.01)
    session_id = short_manager.create_session("claude_desktop", root_revision=1)
    
    # Manually expire the session
    session = short_manager.store.get("claude_desktop")
    session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    short_manager.store.set("claude_desktop", session)
    
    # Check session (should return None)
    result = short_manager.check_session("claude_desktop", current_revision=1)
    
    assert result is None


def test_refresh_session(session_manager):
    """Session refresh updates activity timestamp"""
    # Create session
    session_manager.create_session("claude_desktop", root_revision=1)
    
    # Get initial session
    session_before = session_manager.store.get("claude_desktop")
    initial_activity = session_before.last_activity
    initial_expires = session_before.expires_at
    
    # Wait a moment
    import time
    time.sleep(0.1)
    
    # Refresh session
    result = session_manager.refresh_session("claude_desktop")
    
    assert result == True
    
    # Get updated session
    session_after = session_manager.store.get("claude_desktop")
    
    assert session_after.last_activity > initial_activity
    assert session_after.expires_at > initial_expires


def test_refresh_session_missing(session_manager):
    """Refresh non-existent session returns False"""
    result = session_manager.refresh_session("unknown_client")
    
    assert result == False


def test_terminate_session(session_manager):
    """Session termination removes session"""
    # Create session
    session_manager.create_session("claude_desktop", root_revision=1)
    
    # Terminate
    result = session_manager.terminate_session("claude_desktop")
    
    assert result == True
    
    # Check session is gone
    retrieved = session_manager.check_session("claude_desktop", current_revision=1)
    assert retrieved is None


def test_terminate_session_missing(session_manager):
    """Terminate non-existent session returns False"""
    result = session_manager.terminate_session("unknown_client")
    
    assert result == False


def test_list_active_sessions(session_manager):
    """List active sessions returns all active sessions"""
    # Create multiple sessions
    session_manager.create_session("claude_desktop", root_revision=1)
    session_manager.create_session("chatgpt_desktop", root_revision=1)
    
    # List sessions
    sessions = session_manager.list_active_sessions()
    
    assert len(sessions) == 2
    
    client_ids = [s['client_id'] for s in sessions]
    assert "claude_desktop" in client_ids
    assert "chatgpt_desktop" in client_ids


def test_cleanup_expired_sessions():
    """Cleanup removes expired sessions"""
    # Create manager with short timeout
    store = InMemorySessionStore()
    manager = SessionManager(store, timeout_minutes=0.01)
    
    # Create session
    manager.create_session("claude_desktop", root_revision=1)
    
    # Manually expire
    session = store.get("claude_desktop")
    session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    store.set("claude_desktop", session)
    
    # Cleanup
    count = manager.cleanup_expired_sessions()
    
    assert count == 1
    assert store.get("claude_desktop") is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
