#!/usr/bin/env python3
# ---
# file: migrate_to_sqlite.py
# version: 1.0.0
# description: Migrate Access Service from JSON to SQLite
# author: Claude (6-Eyes Workflow)
# created: 2025-01-03
# status: production
# dependencies:
#   - sqlite3
#   - pyyaml
# ---

"""
Migrate Access Service from JSON to SQLite.

⚠️ WICHTIG: Der Access Service MUSS während der Migration gestoppt sein!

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
    
    workspace_root = config.get('workspace', {}).get('root')
    
    if not workspace_root:
        raise RuntimeError(
            f"Config {config_file} missing 'workspace.root' field!"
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
        print("\nExample:")
        print("  python tools/migrate_to_sqlite.py D:\\ai\\Gepetto\\Services\\Access")
        sys.exit(1)
    
    service_dir = Path(sys.argv[1])
    data_dir = service_dir / "data"
    db_file = data_dir / "access.db"
    
    print("=" * 60)
    print("Access Service Migration: JSON → SQLite")
    print("=" * 60)
    print(f"\nTarget DB: {db_file}")
    
    # Get workspace_root from config
    try:
        workspace_root = get_workspace_root_from_config(service_dir)
        print(f"Workspace root: {workspace_root}")
    except RuntimeError as e:
        print(f"\nERROR: {e}")
        sys.exit(1)
    
    # Initialize DB (creates tables)
    print("\nInitializing database schema...")
    sys.path.insert(0, str(service_dir))
    
    from stores.sqlite_session_store import SQLiteSessionStore
    from stores.sqlite_session_request_store import SQLiteSessionRequestStore
    
    SQLiteSessionStore(db_file)
    SQLiteSessionRequestStore(db_file)
    print("✓ Schema initialized")
    
    # Migrate
    print("\nMigrating data...")
    migrate_sessions(data_dir / "active_sessions.json", db_file)
    migrate_session_requests(data_dir / "session_requests.json", db_file)
    
    print("\n" + "=" * 60)
    print("✅ Migration complete!")
    print("=" * 60)
    print(f"   Database: {db_file}")
    print(f"   Backups: *.json.bak")
    print("\nYou can now start the Access Service.")
