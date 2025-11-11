"""
---
Header_Standard: "V1.4"
Title: "CORDIS Trust Log Schema Migration"
DocType: "Code"
CodeType: "Script"
System: "CORDIS"
Component: "CORDIS.Schema.TrustLog"
FilePath: "tools/migrate_trust_log.py"
Layer: "Data"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Adds trust_log table and indexes to CORDIS database with env-configurable path"
DocID: "cordis-trustlog-migration-v1"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

import sqlite3
import sys
import os

DB_PATH = os.getenv("CORDIS_DB_PATH", "D:/ai/Gepetto/CORDIS/data/cordis.db")

def migrate():
    """Add trust_log table and indexes."""
    if not os.path.exists(DB_PATH):
        print(f"Error: Database not found at {DB_PATH}")
        sys.exit(1)
    
    print(f"Migrating database: {DB_PATH}")
    
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS trust_log (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              task_id TEXT,
              request_id TEXT NOT NULL,
              client_id TEXT NOT NULL,
              trust_level INTEGER NOT NULL,
              worker TEXT NOT NULL,
              status TEXT NOT NULL,
              duration_ms INTEGER NOT NULL,
              error_code TEXT,
              created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            );
            
            CREATE UNIQUE INDEX IF NOT EXISTS idx_trust_log_request 
              ON trust_log(request_id);
            
            CREATE INDEX IF NOT EXISTS idx_trust_log_task 
              ON trust_log(task_id);
            
            CREATE INDEX IF NOT EXISTS idx_trust_log_client_time 
              ON trust_log(client_id, created_at);
        """)
        conn.commit()
        print("✓ trust_log table and indexes created")
        
        # Verify
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='trust_log'"
        )
        if cursor.fetchone():
            print("✓ Migration successful")
            
            # Show indexes
            cursor = conn.execute("PRAGMA index_list('trust_log')")
            indexes = cursor.fetchall()
            print(f"✓ Created {len(indexes)} indexes")
            for idx in indexes:
                print(f"  - {idx[1]}")
        else:
            print("✗ Migration failed")
            sys.exit(1)
            
    except Exception as e:
        print(f"✗ Migration error: {e}")
        sys.exit(1)
    finally:
        conn.close()

if __name__ == "__main__":
    migrate()
