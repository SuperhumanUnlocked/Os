# ---
# Header_Standard: "V1.4"
# Title: "Access Service In-Memory Session Store"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.InMemoryStore"
# FilePath: "Gepetto/M2/identity/stores/in_memory_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   In-memory implementation of SessionStore interface for ACCESS-1.
#   Thread-safe storage using dictionary with proper locking.
# DocID: "acc1000002e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.Stores.SessionStore"
# DependsOn: []
# ---

"""
In-Memory Session Store Implementation

Limitations:
- Sessions lost on service restart
- Not suitable for multi-instance deployments
- Memory grows unbounded without cleanup
"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import List, Optional

# Support both package import and direct execution
try:
    from .session_store import SessionStore, SessionData
except ImportError:
    from session_store import SessionStore, SessionData


class InMemorySessionStore(SessionStore):

    def __init__(self, store_file: Optional[Path] = None):
        """
        Initialize session storage with optional file persistence.
        store_file=None operates purely in-memory (no disk I/O).
        """
        self._sessions: dict[str, SessionData] = {}
        self._lock = threading.Lock()
        self.store_file = store_file
        
        if self.store_file:
            self.store_file.parent.mkdir(parents=True, exist_ok=True)
            self._load_from_file()
    
    def get(self, client_id: str) -> Optional[SessionData]:
        """
        Retrieve session for client (thread-safe).

        Reloads from file to catch changes from other processes (HTTP/MCP).
        """
        with self._lock:
            if self.store_file:
                self._load_from_file_locked()
            return self._sessions.get(client_id)
    
    def set(self, client_id: str, session: SessionData) -> None:
        """
        Store or update session (thread-safe).

        Persists to file for multi-process access.
        """
        with self._lock:
            self._sessions[client_id] = session
            if self.store_file:
                self._save_to_file_locked()
    
    def delete(self, client_id: str) -> None:
        """
        Remove session for client (thread-safe).

        Persists to file for multi-process access.
        """
        with self._lock:
            if client_id in self._sessions:
                del self._sessions[client_id]
                if self.store_file:
                    self._save_to_file_locked()
    
    def list_active(self) -> List[SessionData]:
        """
        Get all active sessions (thread-safe).

        Reloads from file to catch changes from other processes (HTTP/MCP).
        """
        with self._lock:
            if self.store_file:
                self._load_from_file_locked()
            return list(self._sessions.values())
    
    def cleanup_expired(self, current_time: datetime) -> int:
        """
        Remove expired sessions (thread-safe).

        Persists to file after cleanup.
        """
        with self._lock:
            expired_clients = [
                client_id for client_id, session in self._sessions.items()
                if session.expires_at < current_time
            ]
            
            for client_id in expired_clients:
                del self._sessions[client_id]
            
            if expired_clients and self.store_file:
                self._save_to_file_locked()
            
            return len(expired_clients)
    
    def count(self) -> int:
        with self._lock:
            return len(self._sessions)
    
    def _load_from_file(self) -> None:
        with self._lock:
            self._load_from_file_locked()
    
    def _load_from_file_locked(self) -> None:
        """
        Load sessions from JSON file (assumes lock held).

        CRITICAL: Clears memory if file doesn't exist (multi-process sync).
        """
        if not self.store_file.exists():
            # IMPORTANT: Clear memory to avoid stale data!
            self._sessions = {}
            return
        
        try:
            with open(self.store_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            for client_id, session_data in data.items():
                started_at = datetime.fromisoformat(session_data['started_at'])
                last_activity = datetime.fromisoformat(session_data['last_activity'])
                expires_at = datetime.fromisoformat(session_data['expires_at'])
                
                self._sessions[client_id] = SessionData(
                    session_id=session_data['session_id'],
                    client_id=session_data['client_id'],
                    workspace_root_revision=session_data.get('workspace_root_revision', 0),
                    started_at=started_at,
                    last_activity=last_activity,
                    expires_at=expires_at,
                )
        
        except json.JSONDecodeError as e:
            print(f"Warning: Corrupted active_sessions.json, starting fresh: {e}")
            self._sessions = {}
        
        except Exception as e:
            # Other errors (permissions, etc.) - fail loud
            raise RuntimeError(f"Failed to load sessions from {self.store_file}: {e}") from e
    
    def _save_to_file_locked(self) -> None:
        """
        Save sessions to JSON file with atomic write (assumes lock held).
        
        Uses tmp file + os.replace() for atomicity (Windows-safe).
        Syncs to disk before replace to prevent corruption.
        """
        try:
            data = {
                client_id: session.to_dict()
                for client_id, session in self._sessions.items()
            }
            
            tmp_path = self.store_file.with_suffix('.tmp')
            
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            
            os.replace(tmp_path, self.store_file)
        
        except Exception as e:
            # Log but don't crash (in-memory state is still valid)
            print(f"Warning: Failed to persist sessions to {self.store_file}: {e}")
