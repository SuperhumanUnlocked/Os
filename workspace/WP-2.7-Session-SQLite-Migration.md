# WP-2.7: Session SQLite Migration — Bug-Fix-Konzept
# ==============================================================================
# Version:      v1.2.0
# Created:      2025-01-03
# Author:       Claude (6-Eyes Workflow)
# Status:       APPROVED CONCEPT — Ready for Implementation
# Scope:        Access Service Session Management Bugfixes
# Dependencies: WP-2.4 (Access Service), WP-2.6 (UI Upgrade)
# ==============================================================================

---

## 📊 EXECUTIVE SUMMARY

**Identifizierte Bugs nach Code- UND ChatGPT-Feedback-Analyse:**

| Bug | Severity | Root Cause | Lösung |
|-----|----------|------------|--------|
| **#3: Session Revoke Broken** | **P0** | `threading.Lock` schützt nur Threads, NICHT Prozesse (HTTP ≠ MCP) | SQLite Migration |
| **#4: Root-Agnostic Sessions** | **P0** | Sessions haben KEIN `workspace_root` Feld | Root-Revision Binding |
| **#SR: Session Requests Race** | **P0** | Gleiche Multi-Process Race Condition | SQLite Migration |
| **#1: LLM Status Feedback** | P2 | MCP Tools sind synchron, kein Status-Check | `check_request_status` Tool |
| **#2: Preview Button Error** | P3 | `ops_get_pending_detail()` ohne Content | Content Preview Endpoint |

**ChatGPT Corrections Applied (Round 1 + 2):**
- ✅ Session Requests AUCH nach SQLite (nicht übersehen!)
- ✅ `WAL mode` + `busy_timeout` für Windows Multi-Process
- ✅ Executed Log für Status-Tracking (Bug #1)
- ✅ Root-Change revokes ALL Sessions + invalidiert Cache
- ✅ Root-Revision statt String-Compare (Windows-Pfad-Nightmare vermeiden)
- ✅ Import-Bug: `contextlib` nicht `contextmanager`
- ✅ PRAGMA pro Connection (nicht nur init)
- ✅ **EIN DB-File** für alles: `access.db` mit 4 Tabellen
- ✅ Migration ohne Hardcoded-Root (aus `service.yaml`)

**Aufwand Total:** 12-15 Stunden (Phase 1 kritisch)

**Gemini Supervision Applied (Round 3):**
- ✅ Cleanup beim Startup (executed_requests Log-Retention)
- ✅ Migration-Warnung: Service MUSS gestoppt sein
- ✅ Error-Handling in `apply_workspace_root_change()` mit try/except

---

## 🎯 DESIGN-PRINZIPIEN

1. **Process-Safe by Design** — SQLite ACID, nicht threading.Lock
2. **Security First** — Root-Revision Binding, Path Validation
3. **Single Source of Truth** — Keine File-Sync mit Locks
4. **Backward Compatible** — Migration + Fallback
5. **Complete Solution** — Sessions UND Requests UND Executed Log

---

## 🗄️ DATENBANK-SCHEMA (FINAL)

### access.db — Alle Tabellen in EINEM File

```sql
-- ============================================================
-- TABELLE 1: SESSIONS (Process-Safe + Root-Bound)
-- ============================================================
CREATE TABLE IF NOT EXISTS sessions (
    client_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    workspace_root_revision INTEGER NOT NULL,  -- Revision statt String!
    started_at TEXT NOT NULL,
    last_activity TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' 
        CHECK(status IN ('active', 'expired', 'terminated'))
);

CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_sessions_revision ON sessions(workspace_root_revision);

-- ============================================================
-- TABELLE 2: SESSION REQUESTS (Process-Safe)
-- ============================================================
CREATE TABLE IF NOT EXISTS session_requests (
    client_id TEXT PRIMARY KEY,
    requested_at TEXT NOT NULL,
    source_ip TEXT NOT NULL,
    scopes TEXT NOT NULL,  -- JSON array
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'approved', 'denied', 'expired'))
);

CREATE INDEX IF NOT EXISTS idx_requests_status ON session_requests(status);

-- ============================================================
-- TABELLE 3: EXECUTED REQUESTS LOG (für Bug #1 Status-Check)
-- ============================================================
CREATE TABLE IF NOT EXISTS executed_requests (
    request_id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    action TEXT NOT NULL,
    executed_at TEXT NOT NULL,
    result TEXT NOT NULL  -- 'approved', 'denied', 'expired'
);

CREATE INDEX IF NOT EXISTS idx_executed_client ON executed_requests(client_id);
CREATE INDEX IF NOT EXISTS idx_executed_at ON executed_requests(executed_at);

-- ============================================================
-- TABELLE 4: WORKSPACE CONFIG (Single Source of Truth)
-- ============================================================
CREATE TABLE IF NOT EXISTS workspace_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Initial values
INSERT OR IGNORE INTO workspace_config (key, value, updated_at) 
VALUES ('root_revision', '0', datetime('now'));
```

---

## 🐛 BUG #3 + #SR: Multi-Process Race Conditions (P0)

### Problem (IST-Zustand)

```python
# In stores/in_memory_store.py (AKTUELL)

class InMemorySessionStore(SessionStore):
    def __init__(self):
        self._sessions = {}
        self._lock = threading.Lock()  # ❌ Nur Thread-safe, NICHT Process-safe!
    
    def delete(self, client_id: str):
        with self._lock:  # ❌ Schützt NICHT zwischen HTTP ≠ MCP!
            if client_id in self._sessions:
                del self._sessions[client_id]
                self._save_to_file_locked()  # ❌ Race Condition!
```

**Race Condition Visualisierung (HTTP vs MCP):**

```
Time  HTTP Process (Revoke)      MCP Process (Read)
----  -----------------------     -------------------
T1    with self._lock:  
T2      del sessions['claude']    # MCP lock ist SEPARAT!
T3      _save_to_file_locked()    with self._lock:  
T4        tmp = open()              _load_from_file_locked()
T5        write JSON...             open(sessions.json)  ← STALE!
T6        os.replace()              parse old JSON ← ZOMBIE!
T7    ✅ Done                      Session restored 🧟
```

**ChatGPT's Diagnose:**
> "Multi-process + RAM = guaranteed weirdness. You need CROSS-PROCESS LOCKING or SQLite."

---

## 🔧 LÖSUNG: SQLiteSessionStore

**Neue Datei:** `stores/sqlite_session_store.py`

```python
# ---
# file: sqlite_session_store.py
# version: 1.0.0
# description: SQLite-based session storage with ACID guarantees
# author: Claude
# status: implementation
# dependencies:
#   - sqlite3
#   - stores/session_store.py
# interfaces:
#   provides: [SQLiteSessionStore]
#   consumes: [SessionStore, SessionData]
# ---

import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from contextlib import contextmanager  # ✅ KORRIGIERT!

from .session_store import SessionStore, SessionData


class SQLiteSessionStore(SessionStore):
    """
    SQLite-based session storage with ACID guarantees.
    
    Process-safe: SQLite handles multi-process locking
    Thread-safe: check_same_thread=False for FastAPI
    Root-safe: Uses revision tracking, not path strings
    """
    
    def __init__(self, db_file: Path):
        self.db_file = db_file
        self._init_db()
    
    def _init_db(self):
        """Initialize database schema (idempotent)"""
        with self._connect() as conn:
            # Sessions table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    client_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    workspace_root_revision INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    last_activity TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active' 
                        CHECK(status IN ('active', 'expired', 'terminated'))
                )
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_expires 
                ON sessions(expires_at)
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_status 
                ON sessions(status)
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_revision 
                ON sessions(workspace_root_revision)
            """)
            
            # Config table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS workspace_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            
            # Initialize root_revision if not exists
            conn.execute("""
                INSERT OR IGNORE INTO workspace_config (key, value, updated_at) 
                VALUES ('root_revision', '0', ?)
            """, (datetime.now().isoformat(),))
            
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
            # ✅ PRAGMA per connection (ChatGPT correction)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=10000")
            conn.execute("PRAGMA synchronous=NORMAL")  # WAL-optimized
            
            yield conn
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    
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
            """, (str(new_revision), datetime.now().isoformat()))
            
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
```

---

## 🔧 SQLiteSessionRequestStore

**Neue Datei:** `stores/sqlite_session_request_store.py`

```python
# ---
# file: sqlite_session_request_store.py
# version: 1.0.0
# description: SQLite-based session request storage with executed log
# author: Claude
# status: implementation
# dependencies:
#   - sqlite3
#   - stores/session_request_store.py
# ---

import sqlite3
import json
import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from contextlib import contextmanager

from .session_request_store import SessionRequestStore, SessionRequestData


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
    
    def get(self, client_id: str) -> Optional[SessionRequestData]:
        """Get pending request by client_id"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM session_requests WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            ).fetchone()
            
            if not row:
                return None
            
            return SessionRequestData(
                client_id=row['client_id'],
                requested_at=datetime.fromisoformat(row['requested_at']),
                source_ip=row['source_ip'],
                scopes=json.loads(row['scopes']),
                reason=row['reason'],
                status=row['status']
            )
    
    def set(self, client_id: str, request: SessionRequestData) -> None:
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
    
    def list_pending(self) -> List[SessionRequestData]:
        """Get all pending requests"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM session_requests WHERE status = 'pending'"
            ).fetchall()
            
            return [
                SessionRequestData(
                    client_id=row['client_id'],
                    requested_at=datetime.fromisoformat(row['requested_at']),
                    source_ip=row['source_ip'],
                    scopes=json.loads(row['scopes']),
                    reason=row['reason'],
                    status=row['status']
                )
                for row in rows
            ]
    
    def approve(self, client_id: str) -> bool:
        """Approve request and log execution"""
        with self._connect() as conn:
            # Update status
            cursor = conn.execute(
                "UPDATE session_requests SET status = 'approved' WHERE client_id = ? AND status = 'pending'",
                (client_id,)
            )
            
            if cursor.rowcount == 0:
                return False
            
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
            return True
    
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
            cutoff = datetime.now().isoformat()
            # SQLite date arithmetic
            cursor = conn.execute("""
                DELETE FROM executed_requests 
                WHERE datetime(executed_at) < datetime('now', ?)
            """, (f'-{hours} hours',))
            conn.commit()
            return cursor.rowcount
```

---

## 🐛 BUG #4: Sessions Not Bound to Workspace Root (P0)

### Problem

```python
# stores/session_store.py (AKTUELL)
class SessionData:
    def __init__(self, session_id, client_id, started_at, ...):
        self.session_id = session_id
        self.client_id = client_id
        # ❌ KEIN workspace_root Feld!
```

**Security Impact:**
1. Session approved for root = D:\ai
2. Admin changes root to D:\ai\Gepetto
3. Session STILL VALID ❌
4. Path Traversal via ../ möglich ❌

### Lösung: SessionData mit Revision

```python
# In stores/session_store.py

class SessionData:
    """Session data with workspace root revision binding"""
    
    def __init__(
        self,
        session_id: str,
        client_id: str,
        workspace_root_revision: int,  # ← NEU: Revision statt String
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
        self.status = status
```

---

## 🔧 ROOT-CHANGE: apply_workspace_root_change()

**Neue Methode in** `access_service.py`:

```python
def apply_workspace_root_change(self, new_root: Path) -> dict:
    """
    Change workspace root and invalidate all sessions/requests.
    
    CRITICAL INVARIANT:
    1. Increment root_revision (DB first = master)
    2. Delete ALL active sessions
    3. Delete ALL pending session requests
    4. Update workspace_root (in-memory)
    5. Log audit trail
    
    Args:
        new_root: New workspace root (must be absolute path)
    
    Returns:
        dict with change summary
    
    Raises:
        ValueError: If new_root invalid or not absolute
        RuntimeError: If critical error during state update
    """
    # Validate
    new_root = Path(new_root).resolve()
    if not new_root.is_absolute():
        raise ValueError(f"Root must be absolute path: {new_root}")
    
    if not new_root.exists():
        raise ValueError(f"Root does not exist: {new_root}")
    
    old_root = self.workspace_root
    new_revision = None
    sessions_deleted = 0
    requests_deleted = 0
    
    try:
        # DB operations first (DB is master state)
        # 1. Increment revision
        new_revision = self.session_store.increment_root_revision()
        
        # 2. Delete ALL sessions
        sessions_deleted = self.session_store.delete_all_sessions()
        
        # 3. Delete ALL session requests
        requests_deleted = self.session_request_store.delete_all_requests()
        
        # 4. Update workspace_root (in-memory)
        self.workspace_root = new_root
        
    except Exception as e:
        # CRITICAL: DB state may be inconsistent with RAM
        # Log error and re-raise - manual intervention required
        import logging
        logging.critical(
            f"CRITICAL ERROR during workspace_root_change: {e}\n"
            f"  old_root: {old_root}\n"
            f"  new_root: {new_root}\n"
            f"  revision: {new_revision}\n"
            f"  sessions_deleted: {sessions_deleted}\n"
            f"  requests_deleted: {requests_deleted}\n"
            f"  ACTION REQUIRED: Check DB state and restart service!"
        )
        raise RuntimeError(
            f"Critical error during root change: {e}. "
            f"Service restart required!"
        ) from e
    
    # 5. Audit log (non-critical, best-effort)
    try:
        self.audit_logger.log_action(
            client_id="admin",
            action="workspace_root_change",
            path=str(new_root),
            result="success",
            details={
                "old_root": str(old_root),
                "new_root": str(new_root),
                "root_revision": new_revision,
                "sessions_revoked": sessions_deleted,
                "requests_cleared": requests_deleted
            }
        )
    except Exception as audit_err:
        # Audit failure is non-critical
        import logging
        logging.warning(f"Audit log failed for root change: {audit_err}")
    
    return {
        "old_root": str(old_root),
        "new_root": str(new_root),
        "root_revision": new_revision,
        "sessions_revoked": sessions_deleted,
        "requests_cleared": requests_deleted
    }
```

---

## 🔧 SESSION-MANAGER: Revision-Check

**Update in** `session_manager.py`:

```python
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
    
    # ✅ Revision-Check (nicht String-Compare!)
    if session.workspace_root_revision != current_revision:
        print(f"[SessionManager] Session invalidated: revision mismatch")
        print(f"  Session revision: {session.workspace_root_revision}")
        print(f"  Current revision: {current_revision}")
        self.terminate_session(client_id)
        return None
    
    # Check expiration
    if session.expires_at < datetime.now():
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
    """
    session_id = f"sess_{uuid.uuid4().hex[:16]}"
    now = datetime.now()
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
```

---

## 🐛 BUG #1: check_request_status Tool (P2)

**Neues MCP Tool** für LLM Status-Feedback:

```python
# In mcp_adapter.py

@mcp_tool("access_check_request_status")
def check_request_status(client_id: str) -> dict:
    """
    Check status of a session request.
    
    Use this tool to check if a previous session request
    was approved, denied, or is still pending.
    
    Args:
        client_id: Your client identifier
    
    Returns:
        dict with status ('pending', 'approved', 'denied') and timestamps
    """
    result = access_service.session_request_store.check_request_status(client_id)
    
    if result is None:
        return {
            "status": "not_found",
            "message": "No session request found for this client"
        }
    
    return result
```

---

## 🔄 MIGRATION SCRIPT

> ⚠️ **WICHTIG: Der Access Service MUSS während der Migration gestoppt sein!**
> 
> Wenn der Service läuft und noch in JSON-Dateien schreibt während das Script läuft,
> kann es zu Datenverlust kommen. Stoppe den Service VOR der Migration.

**Neue Datei:** `tools/migrate_to_sqlite.py`

```python
#!/usr/bin/env python3
"""
Migrate Access Service from JSON to SQLite.

Usage:
    python tools/migrate_to_sqlite.py D:\\ai\\Gepetto\\Services\\Access
"""

import json
import sqlite3
import yaml
from pathlib import Path
from datetime import datetime
import sys


def get_workspace_root_from_config(service_dir: Path) -> str:
    """Get workspace_root from service.yaml (nicht hardcoded!)"""
    config_file = service_dir / "config" / "service.yaml"
    
    if not config_file.exists():
        raise RuntimeError(
            f"Config not found: {config_file}\n"
            "Cannot migrate without knowing current workspace_root!"
        )
    
    with open(config_file) as f:
        config = yaml.safe_load(f)
    
    workspace_root = config.get('workspace_root')
    
    if not workspace_root:
        raise RuntimeError(
            f"Config {config_file} missing 'workspace_root' field!"
        )
    
    return workspace_root


def migrate_sessions(json_file: Path, db_file: Path):
    """Migrate active_sessions.json → SQLite"""
    if not json_file.exists():
        print("✓ No sessions file (fresh start)")
        return
    
    with open(json_file) as f:
        data = json.load(f)
    
    conn = sqlite3.connect(db_file)
    
    # Initial root revision = 0
    root_revision = 0
    
    migrated = 0
    for client_id, session in data.items():
        conn.execute("""
            INSERT OR REPLACE INTO sessions
            (client_id, session_id, workspace_root_revision, 
             started_at, last_activity, expires_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            client_id,
            session['session_id'],
            root_revision,
            session['started_at'],
            session['last_activity'],
            session['expires_at'],
            session['status']
        ))
        migrated += 1
    
    conn.commit()
    conn.close()
    
    print(f"✓ Migrated {migrated} sessions (root_revision=0)")
    json_file.rename(json_file.with_suffix('.json.bak'))


def migrate_session_requests(json_file: Path, db_file: Path):
    """Migrate session_requests.json → SQLite"""
    if not json_file.exists():
        print("✓ No session_requests file (fresh start)")
        return
    
    with open(json_file) as f:
        data = json.load(f)
    
    conn = sqlite3.connect(db_file)
    
    migrated = 0
    for client_id, request in data.items():
        conn.execute("""
            INSERT OR REPLACE INTO session_requests
            (client_id, requested_at, source_ip, scopes, reason, status)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            client_id,
            request['requested_at'],
            request.get('source_ip', 'unknown'),
            json.dumps(request.get('scopes', ['read'])),
            request.get('reason', 'migrated'),
            request.get('status', 'pending')
        ))
        migrated += 1
    
    conn.commit()
    conn.close()
    
    print(f"✓ Migrated {migrated} session requests")
    json_file.rename(json_file.with_suffix('.json.bak'))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python migrate_to_sqlite.py <service_dir>")
        sys.exit(1)
    
    service_dir = Path(sys.argv[1])
    data_dir = service_dir / "data"
    db_file = data_dir / "access.db"
    
    print(f"Migrating to: {db_file}")
    
    # Get workspace_root from config
    try:
        workspace_root = get_workspace_root_from_config(service_dir)
        print(f"  Workspace root: {workspace_root}")
    except RuntimeError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    
    # Initialize DB (creates tables)
    from stores.sqlite_session_store import SQLiteSessionStore
    from stores.sqlite_session_request_store import SQLiteSessionRequestStore
    
    SQLiteSessionStore(db_file)
    SQLiteSessionRequestStore(db_file)
    
    # Migrate
    migrate_sessions(data_dir / "active_sessions.json", db_file)
    migrate_session_requests(data_dir / "session_requests.json", db_file)
    
    print("\n✅ Migration complete!")
    print(f"   Database: {db_file}")
    print(f"   Backups: *.json.bak")
```

---

## 🧹 STARTUP CLEANUP (Gemini Supervision)

**Problem:** Die `executed_requests` Tabelle wächst unendlich.

**Lösung:** Cleanup beim Service-Startup (einfach, keine Scheduler-Komplexität)

**Integration in** `access_service.py`:

```python
class AccessService:
    def __init__(self, config: dict, db_file: Path):
        # ... existing init code ...
        
        # Initialize SQLite stores
        self.session_store = SQLiteSessionStore(db_file)
        self.session_request_store = SQLiteSessionRequestStore(db_file)
        
        # ✅ Startup cleanup (Gemini recommendation)
        # Clean executed_requests older than 24 hours
        cleaned = self.session_request_store.cleanup_old_executed(hours=24)
        if cleaned > 0:
            print(f"[AccessService] Startup cleanup: removed {cleaned} old executed_requests entries")
        
        # Also cleanup expired sessions
        expired = self.session_store.cleanup_expired(datetime.now())
        if expired > 0:
            print(f"[AccessService] Startup cleanup: removed {expired} expired sessions")
```

**Warum Startup statt Scheduler:**
- Service startet regelmäßig neu (Deployment, Updates)
- Keine zusätzliche Thread-Komplexität
- 24h Log-Retention ist ausreichend für Bug #1 Status-Check
- Einfach zu testen und zu debuggen

---

## 📅 IMPLEMENTATION ROADMAP

### Phase 1: Core Security (P0) — 10 Stunden

| Task | Stunden | Deliverable |
|------|---------|-------------|
| SQLiteSessionStore mit Revision-Tracking | 3h | `stores/sqlite_session_store.py` |
| SQLiteSessionRequestStore + ExecutedLog | 3h | `stores/sqlite_session_request_store.py` |
| `apply_workspace_root_change()` komplett | 2h | `access_service.py` update |
| Migration Script mit Config-Read | 1h | `tools/migrate_to_sqlite.py` |
| SessionManager Revision-Checks | 1h | `session_manager.py` update |

**Deliverable:** Process-safe + Root-safe + Change-safe

### Phase 2: Integration & Testing — 3 Stunden

| Task | Stunden | Deliverable |
|------|---------|-------------|
| access_service.py Integration | 1h | Store initialization |
| End-to-End Tests | 1h | `test_sqlite_stores.py` |
| Migration Testing | 1h | Manual validation |

**Deliverable:** Production-ready

### Phase 3: Optional UX (P2/P3) — 3 Stunden

| Task | Stunden | Deliverable |
|------|---------|-------------|
| Bug #1: check_request_status MCP Tool | 2h | `mcp_adapter.py` update |
| Bug #2: Preview Content Endpoint | 1h | HTTP endpoint |

**Deliverable:** Complete solution

---

## ✅ DEFINITION OF DONE

### Functional Requirements
- [ ] Sessions in SQLite mit WAL mode (Bug #3 ✅)
- [ ] Session Requests in SQLite (Bug #SR ✅)
- [ ] Sessions an root_revision gebunden (Bug #4 ✅)
- [ ] Root-Change invalidiert Sessions + Requests (Bug #4 ✅)
- [ ] `apply_workspace_root_change()` implementiert
- [ ] check_request_status Tool + Executed Log (Bug #1 ✅)
- [ ] Preview Content Endpoint (Bug #2 ✅)

### Technical Requirements
- [ ] Alle Unit Tests grün
- [ ] Multi-Process Tests grün (HTTP + MCP parallel)
- [ ] Migration Script getestet
- [ ] WAL mode bestätigt (`PRAGMA journal_mode` = 'wal')
- [ ] V1.4 Header in allen neuen Dateien

### Documentation
- [ ] Status.md aktualisiert
- [ ] LOG.md Eintrag
- [ ] Phase2_Detailed_Spec.md Version bump

---

## 📁 FILE STRUCTURE (After Implementation)

```
Gepetto/Services/Access/
├── stores/
│   ├── session_store.py           # Updated: SessionData with revision
│   ├── session_request_store.py   # Updated: SessionRequestData
│   ├── sqlite_session_store.py    # NEW: SQLite implementation
│   ├── sqlite_session_request_store.py  # NEW: SQLite implementation
│   └── in_memory_store.py         # DEPRECATED (kept for reference)
├── access_service.py              # Updated: apply_workspace_root_change()
├── session_manager.py             # Updated: revision checks
├── adapters/
│   └── mcp_adapter.py             # Updated: check_request_status tool
├── data/
│   └── access.db                  # NEW: SQLite database
├── tools/
│   └── migrate_to_sqlite.py       # NEW: Migration script
└── tests/
    └── test_sqlite_stores.py      # NEW: SQLite tests
```

---

## 🔒 SECURITY NOTES

1. **Root Revision ist nicht Path-String** — Vermeidet Windows Pfad-Normalisierung Bugs
2. **WAL Mode** — Bessere Concurrency, aber `.db-wal` und `.db-shm` Files beachten
3. **busy_timeout=10000** — 10 Sekunden warten bei Lock-Konflikt
4. **ACID Guarantees** — Kein manuelles Locking mehr nötig
5. **Audit Trail** — Alle Root-Changes werden geloggt

---

## 📋 ROLLBACK PROCEDURE

Falls Migration fehlschlägt:

```powershell
# 1. Restore JSON backups
cd D:\ai\Gepetto\Services\Access\data
ren active_sessions.json.bak active_sessions.json
ren session_requests.json.bak session_requests.json

# 2. Delete SQLite DB
del access.db
del access.db-wal
del access.db-shm

# 3. Revert code changes
git checkout HEAD -- stores/
```

---

**Version:** v1.2.0  
**Created:** 2025-01-03  
**Status:** Ready for Implementation  
**Next Step:** Phase 1 Start nach Mirko-Approval
