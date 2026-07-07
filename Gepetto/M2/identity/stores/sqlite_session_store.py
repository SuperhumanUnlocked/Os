# ---
# Header_Standard: "V1.4"
# Title: "Access Service SQLite Session Store"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.SqliteSessionStore"
# FilePath: "Gepetto/M2/identity/stores/sqlite_session_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   SQLite-backed SessionStore: process-safe (SQLite locking), thread-safe
#   (check_same_thread=False for FastAPI), root-safe (revision tracking).
# DocID: "5c1a2b3d4e5f60718293a4b5c6d7e8f9"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.Stores.SessionStore"
#   - "Gepetto.M2.Identity"
# DependsOn: []
# ---

from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, List

from .session_store import SessionStore, SessionData
from ._sqlite_conn import connect as _sqlite_connect


class SQLiteSessionStore(SessionStore):
    """
    Process-safe (SQLite locking), thread-safe (check_same_thread=False
    for FastAPI), root-safe (revision tracking, not path strings).
    """
    
    def __init__(self, db_file: Path):
        self.db_file = db_file
    
    def _connect(self):
        """Open a store connection (shared profile; see _sqlite_conn)."""
        return _sqlite_connect(self.db_file)
    
    def get_current_root_revision(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM workspace_config WHERE key = 'root_revision'"
            ).fetchone()
            
            return int(row['value']) if row else 0
    
    def increment_root_revision(self) -> int:
        """Increment root revision (called by apply_workspace_root_change)."""
        with self._connect() as conn:
            current = self.get_current_root_revision()
            new_revision = current + 1
            
            conn.execute("""
                UPDATE workspace_config 
                SET value = ?, updated_at = ?
                WHERE key = 'root_revision'
            """, (str(new_revision), datetime.now(timezone.utc).isoformat()))
            
            conn.commit()
            return new_revision
    
    def get(self, client_id: str) -> Optional[SessionData]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE client_id = ?",
                (client_id,)
            ).fetchone()
            
            if not row:
                return None
            
            return SessionData(
                session_id=row['session_id'],
                client_id=row['client_id'],
                workspace_root_revision=row['workspace_root_revision'],
                started_at=datetime.fromisoformat(row['started_at']),
                last_activity=datetime.fromisoformat(row['last_activity']),
                expires_at=datetime.fromisoformat(row['expires_at']),
            )
    
    def set(self, client_id: str, session: SessionData) -> None:
        """Upsert session (atomic)."""
        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO sessions 
                (client_id, session_id, workspace_root_revision, 
                 started_at, last_activity, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                client_id,
                session.session_id,
                session.workspace_root_revision,
                session.started_at.isoformat(),
                session.last_activity.isoformat(),
                session.expires_at.isoformat(),
            ))
            conn.commit()
    
    def delete(self, client_id: str) -> None:
        """Delete session (atomic)."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE client_id = ?",
                (client_id,)
            )
            conn.commit()
    
    def delete_all_sessions(self) -> int:
        """Delete ALL sessions (called by apply_workspace_root_change)."""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM sessions")
            conn.commit()
            return cursor.rowcount
    
    def list_active(self) -> List[SessionData]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions"
            ).fetchall()
            
            return [
                SessionData(
                    session_id=row['session_id'],
                    client_id=row['client_id'],
                    workspace_root_revision=row['workspace_root_revision'],
                    started_at=datetime.fromisoformat(row['started_at']),
                    last_activity=datetime.fromisoformat(row['last_activity']),
                    expires_at=datetime.fromisoformat(row['expires_at']),
                )
                for row in rows
            ]
    
    def cleanup_expired(self, current_time: datetime) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM sessions WHERE expires_at < ?",
                (current_time.isoformat(),)
            )
            conn.commit()
            return cursor.rowcount
