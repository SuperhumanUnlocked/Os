# ---
# Header_Standard: "V1.4"
# Title: "Access Service SQLite Session Request Store"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.SqliteSessionRequestStore"
# FilePath: "Gepetto/M2/identity/stores/sqlite_session_request_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   SQLite-backed store for pending per-client session requests (status-scoped),
#   used by the M2 identity/session-approval flow.
# DocID: "6d2b3c4d5e6f70819a2b3c4d5e6f7081"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Identity.Stores.SessionRequestStore"
#   - "Gepetto.M2.Identity"
# DependsOn: []
# ---

import json
import uuid
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, List

from .session_request_store import SessionRequest
from ._sqlite_conn import connect as _sqlite_connect


class SQLiteSessionRequestStore:

    def __init__(self, db_file: Path):
        self.db_file = db_file
    
    def _connect(self):
        """Open a store connection (shared profile; see _sqlite_conn)."""
        return _sqlite_connect(self.db_file)
    
    def get(self, client_id: str) -> Optional[SessionRequest]:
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
        with self._connect() as conn:
            # Get request first (before deleting)
            row = conn.execute(
                "SELECT * FROM session_requests WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            ).fetchone()
            
            if not row:
                return None
            
            request_data = SessionRequest(
                client_id=row['client_id'],
                requested_at=datetime.fromisoformat(row['requested_at']),
                source_ip=row['source_ip'],
                scopes=json.loads(row['scopes']),
                reason=row['reason'],
                status="approved"
            )
            
            # approved => no longer pending
            conn.execute(
                "DELETE FROM session_requests WHERE client_id = ?",
                (client_id,)
            )
            
            conn.execute("""
                INSERT INTO executed_requests (request_id, client_id, action, executed_at, result)
                VALUES (?, ?, ?, ?, ?)
            """, (
                f"exec_{uuid.uuid4().hex[:16]}",
                client_id,
                "session_request",
                datetime.now(timezone.utc).isoformat(),
                "approved"
            ))
            
            conn.commit()
            return request_data
    
    def deny(self, client_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE session_requests SET status = 'denied' WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            )
            
            if cursor.rowcount == 0:
                return False

            conn.execute("""
                INSERT INTO executed_requests (request_id, client_id, action, executed_at, result)
                VALUES (?, ?, ?, ?, ?)
            """, (
                f"exec_{uuid.uuid4().hex[:16]}",
                client_id,
                "session_request",
                datetime.now(timezone.utc).isoformat(),
                "denied"
            ))
            
            conn.commit()
            return True
    
    def get_latest_denial(self, client_id: str) -> Optional[datetime]:
        """
        Timestamp of the most recent denied session_request, or None.

        Used by AccessService to enforce a deny grace period before
        allowing a new pending request.
        """
        with self._connect() as conn:
            row = conn.execute("""
                SELECT executed_at FROM executed_requests
                WHERE client_id = ?
                  AND action = 'session_request'
                  AND result = 'denied'
                ORDER BY executed_at DESC
                LIMIT 1
            """, (client_id,)).fetchone()
            
            if not row:
                return None
            
            return datetime.fromisoformat(row['executed_at'])
    
    def check_request_status(self, client_id: str) -> Optional[dict]:
        with self._connect() as conn:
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
    
    def upsert(
        self,
        client_id: str,
        source_ip: str,
        scopes: Optional[List[str]] = None,
        reason: Optional[str] = None
    ) -> SessionRequest:
        """
        Create or update session request (idempotent).

        Atomic SQLite UPSERT; existing request resets to pending.
        """
        now = datetime.now(timezone.utc)
        scopes_final = scopes or ["read"]
        reason_final = reason or "MCP read operation"
        
        with self._connect() as conn:
            # NOTE: WHERE status != 'denied' protects denied requests from being
            # silently re-pended by repeated check_access polling. The grace
            # period and cleanup of denied rows is enforced in AccessService.
            conn.execute("""
                INSERT INTO session_requests 
                (client_id, requested_at, source_ip, scopes, reason, status)
                VALUES (?, ?, ?, ?, ?, 'pending')
                ON CONFLICT(client_id) DO UPDATE SET
                    requested_at = excluded.requested_at,
                    source_ip = excluded.source_ip,
                    status = 'pending'
                WHERE session_requests.status != 'denied'
            """, (
                client_id,
                now.isoformat(),
                source_ip,
                json.dumps(scopes_final),
                reason_final
            ))
            conn.commit()
        
        return SessionRequest(
            client_id=client_id,
            requested_at=now,
            source_ip=source_ip,
            scopes=scopes_final,
            reason=reason_final,
            status="pending"
        )
    
    def cleanup_expired(self, max_age_minutes: int = 60) -> int:
        """
        Remove expired pending requests.
        """
        with self._connect() as conn:
            # Timestamps are written UTC-aware (datetime.now(timezone.utc));
            # compare against UTC now(). The modifier string is built in Python
            # and bound as a parameter so the SQL itself is static.
            modifier = f"-{int(max_age_minutes)} minutes"
            cursor = conn.execute("""
                DELETE FROM session_requests 
                WHERE status = 'pending' 
                AND datetime(requested_at) < datetime('now', ?)
            """, (modifier,))
            conn.commit()
            return cursor.rowcount
    
    def clear(self) -> int:
        """
        Clear all pending requests.

        Note: Does NOT clear executed_requests log.
        """
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM session_requests")
            conn.commit()
            return cursor.rowcount
    
    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM session_requests WHERE status = 'pending'"
            ).fetchone()
            return row['cnt'] if row else 0
    
    def cleanup_old_executed(self, hours: int = 24) -> int:
        with self._connect() as conn:
            # Timestamps are written UTC-aware; compare against UTC now().
            # The modifier string is built in Python and bound as a parameter
            # so the SQL itself is static.
            modifier = f"-{int(hours)} hours"
            cursor = conn.execute("""
                DELETE FROM executed_requests 
                WHERE datetime(executed_at) < datetime('now', ?)
            """, (modifier,))
            conn.commit()
            return cursor.rowcount
