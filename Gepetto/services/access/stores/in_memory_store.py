# ---
# Header_Standard: "V1.4"
# Title: "Access Service In-Memory Session Store"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.InMemoryStore"
# FilePath: "Gepetto/services/access/stores/in_memory_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   In-memory implementation of SessionStore interface for ACCESS-1.
#   Thread-safe storage using dictionary with proper locking.
# DocID: "acc1000002e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.SessionStore"
# DependsOn: []
# ---

"""
In-Memory Session Store Implementation

Purpose: Thread-safe in-memory session storage for ACCESS-1
Dependencies: session_store.py (abstract interface)
Storage: Python dictionary with threading.Lock
Error Handling: Thread-safe operations, no filesystem errors

Limitations:
- Sessions lost on service restart
- Not suitable for multi-instance deployments
- Memory grows unbounded without cleanup

Note: Persistent storage will be addressed in a later phase
"""

from typing import Optional, List
from datetime import datetime
import threading

# Support both package import and direct execution
try:
    from .session_store import SessionStore, SessionData
except ImportError:
    from session_store import SessionStore, SessionData


class InMemorySessionStore(SessionStore):
    """
    In-memory implementation of SessionStore
    
    Uses dictionary with Lock for thread-safety
    """
    
    def __init__(self):
        """Initialize empty session storage"""
        self._sessions: dict[str, SessionData] = {}
        self._lock = threading.Lock()
    
    def get(self, client_id: str) -> Optional[SessionData]:
        """
        Retrieve session for client (thread-safe)
        
        Args:
            client_id: Client identifier
            
        Returns:
            SessionData if exists, None otherwise
        """
        with self._lock:
            return self._sessions.get(client_id)
    
    def set(self, client_id: str, session: SessionData) -> None:
        """
        Store or update session (thread-safe)
        
        Args:
            client_id: Client identifier
            session: Session data to store
        """
        with self._lock:
            self._sessions[client_id] = session
    
    def delete(self, client_id: str) -> None:
        """
        Remove session for client (thread-safe)
        
        Args:
            client_id: Client identifier
        """
        with self._lock:
            if client_id in self._sessions:
                del self._sessions[client_id]
    
    def list_active(self) -> List[SessionData]:
        """
        Get all active sessions (thread-safe)
        
        Returns:
            List of active SessionData objects
        """
        with self._lock:
            return [
                session for session in self._sessions.values()
                if session.status == "active"
            ]
    
    def cleanup_expired(self, current_time: datetime) -> int:
        """
        Remove expired sessions (thread-safe)
        
        Args:
            current_time: Current timestamp for comparison
            
        Returns:
            Number of sessions cleaned up
        """
        with self._lock:
            expired_clients = [
                client_id for client_id, session in self._sessions.items()
                if session.expires_at < current_time
            ]
            
            for client_id in expired_clients:
                self._sessions[client_id].status = "expired"
                del self._sessions[client_id]
            
            return len(expired_clients)
    
    def count(self) -> int:
        """
        Get total number of sessions in store
        
        Returns:
            Number of sessions (for testing/debugging)
        """
        with self._lock:
            return len(self._sessions)
