"""
CORDIS v2.0 → v2.1 Migration Script (Python Version)
Pure Python implementation - no sqlite3 CLI required
"""

import sqlite3
import shutil
from pathlib import Path
from datetime import datetime


DB_PATH = Path("D:/ai/Gepetto/CORDIS/data/cordis.db")
SCHEMA_PATH = Path("D:/ai/Gepetto/CORDIS/schema_v2_1.sql")


def main():
    print("=" * 60)
    print("CORDIS v2.1 Migration - Fresh Start (Python)")
    print("=" * 60)
    print()
    
    # Step 0: Check schema file exists
    print("[0/5] Checking prerequisites...")
    if not SCHEMA_PATH.exists():
        print(f"      ERROR: Schema file not found: {SCHEMA_PATH}")
        return 1
    print(f"      ✓ Schema file found: {SCHEMA_PATH}")
    print()
    
    # Step 1: Backup
    print("[1/5] Backing up current database...")
    if DB_PATH.exists():
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = DB_PATH.parent / f"cordis_v2.0_backup_{timestamp}.db"
        shutil.copy2(DB_PATH, backup_path)
        print(f"      Backup saved: {backup_path}")
    else:
        print("      No existing database found (fresh install)")
    print()
    
    # Step 2: Remove old database
    print("[2/5] Removing old database...")
    if DB_PATH.exists():
        DB_PATH.unlink()
        print("      Old database removed")
    else:
        print("      Skipped (no database to remove)")
    print()
    
    # Step 3: Create new database with v2.1 schema
    print("[3/5] Creating v2.1 schema...")
    try:
        schema_sql = SCHEMA_PATH.read_text(encoding='utf-8')
        
        conn = sqlite3.connect(str(DB_PATH))
        conn.executescript(schema_sql)
        conn.close()
        
        print("      Schema v2.1 created successfully")
    except Exception as e:
        print(f"      ERROR: Schema creation failed: {e}")
        return 1
    print()
    
    # Step 4: Verify schema
    print("[4/5] Verifying schema...")
    conn = sqlite3.connect(str(DB_PATH))
    
    # Check version
    version = conn.execute("PRAGMA user_version;").fetchone()[0]
    print(f"      Schema version: {version}")
    if version != 3:
        print(f"      ✗ Expected version 3, got {version}")
        conn.close()
        return 1
    
    # Check indexes
    indexes = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='sources';"
    ).fetchall()
    print("      Indexes on sources table:")
    for (idx_name,) in indexes:
        print(f"        - {idx_name}")
    
    # Check UNIQUE constraint
    sources_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='sources';"
    ).fetchone()[0]
    
    if "UNIQUE(node_id, file_path)" in sources_sql:
        print("      ✓ UNIQUE(node_id, file_path) constraint present")
    else:
        print("      ✗ UNIQUE constraint MISSING!")
        conn.close()
        return 1
    
    # Check metadata_json column
    if "metadata_json" in sources_sql:
        print("      ✓ metadata_json column present")
    else:
        print("      ✗ metadata_json column MISSING!")
        conn.close()
        return 1
    
    # Check FTS linkage
    fts_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='fts_docs';"
    ).fetchone()[0]
    
    if "content_rowid='sdoc'" in fts_sql:
        print("      ✓ FTS5 content_rowid='sdoc' correct")
    else:
        print("      ✗ FTS5 linkage incorrect!")
        conn.close()
        return 1
    
    # Check node trigger
    node_trigger = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name='trg_nodes_au';"
    ).fetchone()
    
    if node_trigger:
        print("      ✓ Node title/summary FTS trigger present")
    else:
        print("      ⚠ Node FTS trigger missing (optional)")
    
    conn.close()
    print()
    
    # Step 5: Success
    print("[5/5] Migration completed successfully!")
    print()
    print("=" * 60)
    print("Next Steps:")
    print("  1. Run trigger smoke test:")
    print("     python tools/ingest_gepetto.py --validate-db")
    print()
    print("  2. Test dry-run ingestion:")
    print("     python tools/ingest_gepetto.py --root D:/ai/workspace --dry-run")
    print("=" * 60)
    print()
    
    return 0


if __name__ == "__main__":
    exit(main())
