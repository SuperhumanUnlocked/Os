# ---
# Header_Standard: "V1.4"
# Title: "Access Service Session Manager"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.SessionManager"
# FilePath: "Gepetto/M2/identity/session_manager.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Manages read sessions for external clients. Handles session creation,
#   validation, timeout, and activity tracking. Works with any SessionStore implementation.
# DocID: "acc1000003e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.Stores.SessionStore"
# DependsOn: []
# ---

"""
Session Manager for Access Service

Purpose: Manages read sessions for external clients (Claude, ChatGPT)
Dependencies: SessionStore interface for storage
Session Lifecycle: create → active → timeout/terminate → expired
Error Handling: Returns None on errors, logs issues

Session Flow:
1. External client requests read without session → session_required
2. Admin approves session → session becomes active
3. Subsequent reads refresh activity timestamp
4. After timeout (default 4h) → session expires
5. Next read requires new session approval
"""

from typing import Optional, Dict
from datetime import datetime, timedelta, timezone
import logging
import uuid

# Support both package import and direct execution
try:
    from .stores.session_store import SessionStore, SessionData
except ImportError:
    from stores.session_store import SessionStore, SessionData

logger = logging.getLogger(__name__)


class SessionManager:
    """
    Manages read sessions for external clients
    
    External clients (type=external) require active session for reads.
    Local clients (type=local_remote, admin) do not require sessions.
    """
    
    def __init__(self, store: SessionStore, timeout_minutes: int = 240):
        """
        Initialize session manager
        
        Args:
            store: SessionStore implementation
            timeout_minutes: Session timeout in minutes (default 4 hours)
        """
        self.store = store
        self.timeout_delta = timedelta(minutes=timeout_minutes)
    
    def requires_session(self, client_type: str) -> bool:
        """
        Check if client type requires session for reads
        
        Args:
            client_type: Client type ("external", "local_remote", "admin")
            
        Returns:
            True if client requires session, False otherwise
        """
        return client_type == "external"
    
    def check_session(self, client_id: str, current_revision: int) -> Optional[str]:
        """
        Check if client has active session for current root revision.
        
        Args:
            client_id: Client identifier
            current_revision: Current workspace root revision
            
        Returns:
            Session ID if valid, None if invalid/expired/wrong-revision
        """
        session = self.store.get(client_id)
        
        if not session:
            return None
        
        # Revision-Check (nicht String-Compare!)
        if session.workspace_root_revision != current_revision:
            logger.info(
                "Session invalidated for %s: revision mismatch (session=%s, current=%s)",
                client_id, session.workspace_root_revision, current_revision,
            )
            self.terminate_session(client_id)
            return None
        
        # Check if expired
        if session.expires_at < datetime.now(timezone.utc):
            session.status = "expired"
            self.store.delete(client_id)
            return None
        
        # Check status
        if session.status != "active":
            return None
        
        return session.session_id
    
    def create_session(self, client_id: str, root_revision: int) -> str:
        """
        Create new session bound to current root revision.
        
        Args:
            client_id: Client identifier
            root_revision: Current workspace root revision
            
        Returns:
            New session ID
        """
        session_id = f"sess_{uuid.uuid4().hex[:16]}"
        now = datetime.now(timezone.utc)
        expires_at = now + self.timeout_delta
        
        session = SessionData(
            session_id=session_id,
            client_id=client_id,
            workspace_root_revision=root_revision,
            started_at=now,
            last_activity=now,
            expires_at=expires_at,
            status="active"
        )
        
        self.store.set(client_id, session)
        return session_id
    
    def refresh_session(self, client_id: str) -> bool:
        """
        Refresh session activity timestamp
        
        Called on each read to extend session lifetime.
        
        Args:
            client_id: Client identifier
            
        Returns:
            True if session refreshed, False if session not found
        """
        session = self.store.get(client_id)
        
        if not session or session.status != "active":
            return False
        
        # Update activity and extend expiration
        now = datetime.now(timezone.utc)
        session.last_activity = now
        session.expires_at = now + self.timeout_delta
        
        self.store.set(client_id, session)
        return True
    
    def terminate_session(self, client_id: str) -> bool:
        """
        Manually terminate session
        
        Args:
            client_id: Client identifier
            
        Returns:
            True if session terminated, False if not found
        """
        session = self.store.get(client_id)
        
        if not session:
            return False
        
        session.status = "terminated"
        self.store.delete(client_id)
        return True
    
    def list_active_sessions(self) -> list[Dict]:
        """
        Get all active sessions
        
        Returns:
            List of session dictionaries
        """
        sessions = self.store.list_active()
        return [session.to_dict() for session in sessions]
    
    def cleanup_expired_sessions(self) -> int:
        """
        Remove expired sessions from store
        
        Returns:
            Number of sessions cleaned up
        """
        return self.store.cleanup_expired(datetime.now(timezone.utc))
