"""
---
Header_Standard: "V1.4"
Title: "CORDIS Trust Log Writer"
DocType: "Code"
System: "CORDIS"
Component: "CORDIS.Persistence.TrustLogWriter"
FilePath: "Gepetto/CORDIS/src/trust_log_writer.py"
Layer: "Data"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Idempotent trust_log writer (SQLite): UNIQUE(request_id), WAL + synchronous=NORMAL per connection"
DocID: "cordis-trustlog-writer-v1"
Visibility: "Visible"
Calls: []
DependsOn: []
---

Minimal domain writer for trust_log. One connection per write, PRAGMAs after connect.
"""
import os
import sqlite3
import logging
from typing import Optional

log = logging.getLogger("cordis.trust_writer")
DB_PATH = os.getenv("CORDIS_DB_PATH", r"D:\ai\Gepetto\CORDIS\data\cordis_v2.db")

class TrustLogWriter:
    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path

    def write(
        self, *, 
        request_id: str, 
        client_id: str, 
        trust_level: int,
        worker: str, 
        status: str, 
        duration_ms: int,
        task_id: Optional[str] = None, 
        error_code: Optional[str] = None
    ) -> bool:
        """Write audit entry to trust_log (idempotent).
        
        Returns:
            True on success (new or duplicate), False on error
        """
        try:
            con = sqlite3.connect(
                self.db_path, 
                timeout=5.0, 
                isolation_level="IMMEDIATE"
            )
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.execute("""
                INSERT OR IGNORE INTO trust_log
                (request_id, task_id, client_id, trust_level, worker, status, duration_ms, error_code)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (request_id, task_id, client_id, trust_level, worker, status, duration_ms, error_code))
            con.commit()
            con.close()
            return True
        except Exception as e:
            log.error("Trust log write failed for %s: %s", request_id, e)
            return False
