# ---
# file: sqlite_session_request_store.py
# version: 1.0.0
# description: SQLite-based session request storage with executed log
# author: Claude (6-Eyes Workflow)
# created: 2025-01-03
# status: production
# dependencies:
#   - sqlite3
#   - stores/session_request_store.py
# interfaces:
#   provides: [SQLiteSessionRequestStore]
#   consumes: [SessionRequestStore, SessionRequestData]
# ---

import sqlite3
import json
import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from contextlib import contextmanager

from .session_request_store import SessionRequestStore, SessionRequest


class SQLiteSessionRequestStore(SessionRequestStore):
    """
    SQLite-based session request storage.
    
    Includes executed_requests table for Bug #1 status tracking.
    """
    
    def __init__(self, db_file: Path):
        self.db_file = db_file
        self._init_db()
    
    def _init_db(self):
        """Initialize database schema (idempotent)"""
        with self._connect() as conn:
            # Session requests table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_requests (
                    client_id TEXT PRIMARY KEY,
                    requested_at TEXT NOT NULL,
                    source_ip TEXT NOT NULL,
                    scopes TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending', 'approved', 'denied', 'expired'))
                )
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_requests_status 
                ON session_requests(status)
            """)
            
            # Executed requests log (for Bug #1)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS executed_requests (
                    request_id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    executed_at TEXT NOT NULL,
                    result TEXT NOT NULL
                )
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_executed_client 
                ON executed_requests(client_id)
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_executed_at 
                ON executed_requests(executed_at)
            """)
            
            conn.commit()
    
    @contextmanager
    def _connect(self):
        """Connection context manager with per-connection PRAGMAs"""
        conn = sqlite3.connect(
            self.db_file,
            check_same_thread=False,
            timeout=10.0,
            isolation_level='DEFERRED'
        )
        conn.row_factory = sqlite3.Row
        
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=10000")
            conn.execute("PRAGMA synchronous=NORMAL")
            
            yield conn
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def get(self, client_id: str) -> Optional[SessionRequest]:
        """Get pending request by client_id"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM session_requests WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            ).fetchone()
            
            if not row:
                return None
            
            return SessionRequest(
                client_id=row['client_id'],
                requested_at=datetime.fromisoformat(row['requested_at']),
                source_ip=row['source_ip'],
                scopes=json.loads(row['scopes']),
                reason=row['reason'],
                status=row['status']
            )
    
    def set(self, client_id: str, request: SessionRequest) -> None:
        """Insert or update request"""
        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO session_requests 
                (client_id, requested_at, source_ip, scopes, reason, status)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                client_id,
                request.requested_at.isoformat(),
                request.source_ip,
                json.dumps(request.scopes),
                request.reason,
                request.status
            ))
            conn.commit()
    
    def delete(self, client_id: str) -> None:
        """Delete request"""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM session_requests WHERE client_id = ?",
                (client_id,)
            )
            conn.commit()
    
    def delete_all_requests(self) -> int:
        """Delete ALL requests (called by apply_workspace_root_change)"""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM session_requests")
            conn.commit()
            return cursor.rowcount
    
    def list_pending(self) -> List[SessionRequest]:
        """Get all pending requests"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM session_requests WHERE status = 'pending'"
            ).fetchall()
            
            return [
                SessionRequest(
                    client_id=row['client_id'],
                    requested_at=datetime.fromisoformat(row['requested_at']),
                    source_ip=row['source_ip'],
                    scopes=json.loads(row['scopes']),
                    reason=row['reason'],
                    status=row['status']
                )
                for row in rows
            ]
    
    def approve(self, client_id: str) -> Optional[SessionRequest]:
        """Approve request and log execution"""
        with self._connect() as conn:
            # Get request first (before deleting)
            row = conn.execute(
                "SELECT * FROM session_requests WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            ).fetchone()
            
            if not row:
                return None
            
            # Parse request data
            request_data = SessionRequest(
                client_id=row['client_id'],
                requested_at=datetime.fromisoformat(row['requested_at']),
                source_ip=row['source_ip'],
                scopes=json.loads(row['scopes']),
                reason=row['reason'],
                status="approved"
            )
            
            # Delete request (approved = no longer pending)
            conn.execute(
                "DELETE FROM session_requests WHERE client_id = ?",
                (client_id,)
            )
            
            # Log execution (for Bug #1)
            conn.execute("""
                INSERT INTO executed_requests (request_id, client_id, action, executed_at, result)
                VALUES (?, ?, ?, ?, ?)
            """, (
                f"exec_{uuid.uuid4().hex[:16]}",
                client_id,
                "session_request",
                datetime.now().isoformat(),
                "approved"
            ))
            
            conn.commit()
            return request_data
    
    def deny(self, client_id: str) -> bool:
        """Deny request and log execution"""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE session_requests SET status = 'denied' WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            )
            
            if cursor.rowcount == 0:
                return False
            
            # Log execution
            conn.execute("""
                INSERT INTO executed_requests (request_id, client_id, action, executed_at, result)
                VALUES (?, ?, ?, ?, ?)
            """, (
                f"exec_{uuid.uuid4().hex[:16]}",
                client_id,
                "session_request",
                datetime.now().isoformat(),
                "denied"
            ))
            
            conn.commit()
            return True
    
    def check_request_status(self, client_id: str) -> Optional[dict]:
        """
        Check status of request (for Bug #1 - LLM Status Feedback).
        
        Returns:
            dict with status info or None if no request found
        """
        with self._connect() as conn:
            # Check pending first
            pending = conn.execute(
                "SELECT * FROM session_requests WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            ).fetchone()
            
            if pending:
                return {
                    "status": "pending",
                    "requested_at": pending['requested_at'],
                    "reason": pending['reason']
                }
            
            # Check executed log
            executed = conn.execute(
                "SELECT * FROM executed_requests WHERE client_id = ? ORDER BY executed_at DESC LIMIT 1",
                (client_id,)
            ).fetchone()
            
            if executed:
                return {
                    "status": executed['result'],
                    "executed_at": executed['executed_at'],
                    "action": executed['action']
                }
            
            return None
    
    def cleanup_old_executed(self, hours: int = 24) -> int:
        """Cleanup old executed log entries"""
        with self._connect() as conn:
            # SQLite date arithmetic
            cursor = conn.execute("""
                DELETE FROM executed_requests 
                WHERE datetime(executed_at) < datetime('now', ?)
            """, (f'-{hours} hours',))
            conn.commit()
            return cursor.rowcount
