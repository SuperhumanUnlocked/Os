from datetime import datetime, timedelta, timezone

import pytest

from os_organism.M2.identity.session_manager import SessionManager
from os_organism.M2.identity.stores.in_memory_store import InMemorySessionStore

pytestmark = pytest.mark.os_organism_proof("m2.sessions.oracle")


@pytest.fixture
def session_manager():
    """Fixture: SessionManager with 5 minute timeout"""
    store = InMemorySessionStore()
    return SessionManager(store, timeout_minutes=5)


def test_requires_session_external():
    """External clients require session"""
    store = InMemorySessionStore()
    manager = SessionManager(store)
    
    assert manager.requires_session("external") is True


def test_requires_session_local():
    """Local clients do not require session"""
    store = InMemorySessionStore()
    manager = SessionManager(store)
    
    assert manager.requires_session("local_remote") is False
    assert manager.requires_session("admin") is False


def test_create_session(session_manager):
    """Session creation returns valid session ID"""
    session_id = session_manager.create_session("claude_desktop", root_revision=1)
    
    assert session_id is not None
    assert session_id.startswith("sess_")
    assert len(session_id) > 10


def test_check_session_active(session_manager):
    """Active session check returns session ID"""
    session_id = session_manager.create_session("claude_desktop", root_revision=1)

    retrieved_id = session_manager.check_session("claude_desktop", current_revision=1)
    
    assert retrieved_id == session_id


def test_check_session_refuses_a_session_from_another_root_revision(session_manager):
    """A session granted for one workspace root does not carry over to the next."""
    session_manager.create_session("claude_desktop", root_revision=1)

    assert session_manager.check_session("claude_desktop", current_revision=2) is None
    # The stale session is terminated, not merely skipped.
    assert session_manager.check_session("claude_desktop", current_revision=1) is None


@pytest.mark.tier_b
def test_check_session_missing(session_manager):
    """Check session for non-existent client returns None"""
    result = session_manager.check_session("unknown_client", current_revision=1)
    
    assert result is None


def test_session_timeout(session_manager):
    """Expired session returns None on check"""
    short_manager = SessionManager(InMemorySessionStore(), timeout_minutes=0.01)
    short_manager.create_session("claude_desktop", root_revision=1)

    session = short_manager.store.get("claude_desktop")
    session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    short_manager.store.set("claude_desktop", session)

    result = short_manager.check_session("claude_desktop", current_revision=1)
    
    assert result is None


def test_refresh_session(session_manager):
    """Session refresh updates activity timestamp"""
    session_manager.create_session("claude_desktop", root_revision=1)

    session_before = session_manager.store.get("claude_desktop")
    initial_activity = session_before.last_activity
    initial_expires = session_before.expires_at

    import time
    time.sleep(0.1)

    result = session_manager.refresh_session("claude_desktop")

    assert result is True

    session_after = session_manager.store.get("claude_desktop")
    
    assert session_after.last_activity > initial_activity
    assert session_after.expires_at > initial_expires


@pytest.mark.tier_b
def test_refresh_session_missing(session_manager):
    """Refresh non-existent session returns False"""
    result = session_manager.refresh_session("unknown_client")
    
    assert result is False


def test_terminate_session(session_manager):
    """Session termination removes session"""
    session_manager.create_session("claude_desktop", root_revision=1)

    result = session_manager.terminate_session("claude_desktop")

    assert result is True

    retrieved = session_manager.check_session("claude_desktop", current_revision=1)
    assert retrieved is None


@pytest.mark.tier_b
def test_terminate_session_missing(session_manager):
    """Terminate non-existent session returns False"""
    result = session_manager.terminate_session("unknown_client")
    
    assert result is False


@pytest.mark.tier_b
def test_list_active_sessions(session_manager):
    """List active sessions returns all active sessions"""
    session_manager.create_session("claude_desktop", root_revision=1)
    session_manager.create_session("chatgpt_desktop", root_revision=1)

    sessions = session_manager.list_active_sessions()
    
    assert len(sessions) == 2
    
    client_ids = [s['client_id'] for s in sessions]
    assert "claude_desktop" in client_ids
    assert "chatgpt_desktop" in client_ids


@pytest.mark.tier_b
def test_cleanup_expired_sessions():
    """Cleanup removes expired sessions"""
    store = InMemorySessionStore()
    manager = SessionManager(store, timeout_minutes=0.01)

    manager.create_session("claude_desktop", root_revision=1)

    session = store.get("claude_desktop")
    session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    store.set("claude_desktop", session)

    count = manager.cleanup_expired_sessions()
    
    assert count == 1
    assert store.get("claude_desktop") is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
