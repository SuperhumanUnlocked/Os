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

from abc import ABC, abstractmethod
from typing import Optional, Dict, List
from datetime import datetime


class SessionData:
    def __init__(
        self,
        session_id: str,
        client_id: str,
        workspace_root_revision: int,
        started_at: datetime,
        last_activity: datetime,
        expires_at: datetime,
    ):
        self.session_id = session_id
        self.client_id = client_id
        self.workspace_root_revision = workspace_root_revision
        self.started_at = started_at
        self.last_activity = last_activity
        self.expires_at = expires_at
    
    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "client_id": self.client_id,
            "workspace_root_revision": self.workspace_root_revision,
            "started_at": self.started_at.isoformat(),
            "last_activity": self.last_activity.isoformat(),
            "expires_at": self.expires_at.isoformat(),
        }


class SessionStore(ABC):
    """Abstract interface for session storage."""
    
    @abstractmethod
    def get(self, client_id: str) -> Optional[SessionData]:
        """Retrieve session for client; None if absent."""
        pass
    
    @abstractmethod
    def set(self, client_id: str, session: SessionData) -> None:
        """Store or update session for client."""
        pass
    
    @abstractmethod
    def delete(self, client_id: str) -> None:
        """Remove session for client."""
        pass
    
    @abstractmethod
    def list_active(self) -> List[SessionData]:
        """Return all active sessions."""
        pass
    
    @abstractmethod
    def cleanup_expired(self, current_time: datetime) -> int:
        """Remove sessions expired at current_time; return count."""
        pass
