# ---
# Header_Standard: "V1.4"
# Title: "Access Service Session Store Interface"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.SessionStore"
# FilePath: "Gepetto/M2/identity/stores/session_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Abstract interface for session storage. Enables future replacement of
#   in-memory store with persistent storage without changing business logic.
# DocID: "acc1000001e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Session Store Interface for Access Service

Purpose: Abstract interface for session storage implementations
Dependencies: None (pure Python ABC)
Storage: Interface only - implementations provide storage mechanism
Error Handling: Implementations must handle storage errors

Note: Persistent session storage is intentionally out of scope for Phase 2.4
and will be addressed as a dedicated subsystem in a later phase.
"""

from abc import ABC, abstractmethod
from typing import Optional, Dict, List
from datetime import datetime


class SessionData:
    """Session data structure with workspace root revision binding"""
    
    def __init__(
        self,
        session_id: str,
        client_id: str,
        workspace_root_revision: int,
        started_at: datetime,
        last_activity: datetime,
        expires_at: datetime,
        status: str = "active"
    ):
        self.session_id = session_id
        self.client_id = client_id
        self.workspace_root_revision = workspace_root_revision
        self.started_at = started_at
        self.last_activity = last_activity
        self.expires_at = expires_at
        self.status = status  # "active", "expired", "terminated"
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for serialization"""
        return {
            "session_id": self.session_id,
            "client_id": self.client_id,
            "workspace_root_revision": self.workspace_root_revision,
            "started_at": self.started_at.isoformat(),
            "last_activity": self.last_activity.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "status": self.status
        }


class SessionStore(ABC):
    """
    Abstract interface for session storage
    
    Implementations must provide:
    - get: Retrieve session by client_id
    - set: Store or update session
    - delete: Remove session
    - list_active: Get all active sessions
    """
    
    @abstractmethod
    def get(self, client_id: str) -> Optional[SessionData]:
        """
        Retrieve session for client
        
        Args:
            client_id: Client identifier
            
        Returns:
            SessionData if exists, None otherwise
        """
        pass
    
    @abstractmethod
    def set(self, client_id: str, session: SessionData) -> None:
        """
        Store or update session
        
        Args:
            client_id: Client identifier
            session: Session data to store
        """
        pass
    
    @abstractmethod
    def delete(self, client_id: str) -> None:
        """
        Remove session for client
        
        Args:
            client_id: Client identifier
        """
        pass
    
    @abstractmethod
    def list_active(self) -> List[SessionData]:
        """
        Get all active sessions
        
        Returns:
            List of active SessionData objects
        """
        pass
    
    @abstractmethod
    def cleanup_expired(self, current_time: datetime) -> int:
        """
        Remove expired sessions
        
        Args:
            current_time: Current timestamp for comparison
            
        Returns:
            Number of sessions cleaned up
        """
        pass
