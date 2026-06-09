# ---
# file: sqlite_session_store.py
# version: 1.0.0
# description: SQLite-based session storage with ACID guarantees
# author: Claude (6-Eyes Workflow)
# created: 2025-01-03
# status: production
# dependencies:
#   - sqlite3
#   - stores/session_store.py
# interfaces:
#   provides: [SQLiteSessionStore]
#   consumes: [SessionStore, SessionData]
# ---

from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, List

from .session_store import SessionStore, SessionData
from ._sqlite_conn import connect as _sqlite_connect


class SQLiteSessionStore(SessionStore):
    """
    SQLite-based session storage with ACID guarantees.
    
    Process-safe: SQLite handles multi-process locking
    Thread-safe: check_same_thread=False for FastAPI
    Root-safe: Uses revision tracking, not path strings
    """
    
    def __init__(self, db_file: Path):
        self.db_file = db_file
    
    def _connect(self):
        """Open a store connection (shared profile; see _sqlite_conn)."""
        return _sqlite_connect(self.db_file)
    
    def get_current_root_revision(self) -> int:
        """Get current workspace root revision"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM workspace_config WHERE key = 'root_revision'"
            ).fetchone()
            
            return int(row['value']) if row else 0
    
    def increment_root_revision(self) -> int:
        """
        Increment root revision (called by apply_workspace_root_change).
        
        Returns:
            New revision number
        """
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
        """Get session by client_id"""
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
                status=row['status']
            )
    
    def set(self, client_id: str, session: SessionData) -> None:
        """Insert or update session (ATOMIC)"""
        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO sessions 
                (client_id, session_id, workspace_root_revision, 
                 started_at, last_activity, expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                client_id,
                session.session_id,
                session.workspace_root_revision,
                session.started_at.isoformat(),
                session.last_activity.isoformat(),
                session.expires_at.isoformat(),
                session.status
            ))
            conn.commit()
    
    def delete(self, client_id: str) -> None:
        """Delete session (ATOMIC)"""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE client_id = ?",
                (client_id,)
            )
            conn.commit()
    
    def delete_all_sessions(self) -> int:
        """
        Delete ALL sessions (called by apply_workspace_root_change).
        
        Returns:
            Number of sessions deleted
        """
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM sessions")
            conn.commit()
            return cursor.rowcount
    
    def list_active(self) -> List[SessionData]:
        """Get all active sessions"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE status = 'active'"
            ).fetchall()
            
            return [
                SessionData(
                    session_id=row['session_id'],
                    client_id=row['client_id'],
                    workspace_root_revision=row['workspace_root_revision'],
                    started_at=datetime.fromisoformat(row['started_at']),
                    last_activity=datetime.fromisoformat(row['last_activity']),
                    expires_at=datetime.fromisoformat(row['expires_at']),
                    status=row['status']
                )
                for row in rows
            ]
    
    def cleanup_expired(self, current_time: datetime) -> int:
        """Remove expired sessions"""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM sessions WHERE expires_at < ?",
                (current_time.isoformat(),)
            )
            conn.commit()
            return cursor.rowcount
