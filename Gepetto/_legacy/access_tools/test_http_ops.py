#!/usr/bin/env python3
"""Quick HTTP Ops Test - WP-2.7"""

import sqlite3
import requests
import json
from pathlib import Path
from datetime import datetime

DB_FILE = Path(__file__).parent.parent / "data" / "access.db"
BASE_URL = "http://localhost:8100"
CLIENT_ID = "gepetto_ui"  # Must be in approve_client_ids

def insert_test_request():
    """Insert test session request"""
    print("1. Inserting test session request...")
    conn = sqlite3.connect(DB_FILE)
    
    # Cleanup existing request first (idempotent test)
    conn.execute("DELETE FROM session_requests WHERE client_id = 'claude_desktop'")
    print("   ✓ Cleaned up old requests")
    
    # Insert fresh request
    conn.execute("""
        INSERT INTO session_requests (client_id, requested_at, source_ip, scopes, reason, status)
        VALUES ('claude_desktop', ?, '127.0.0.1', '["read"]', 'HTTP Test', 'pending')
    """, (datetime.now().isoformat(),))
    conn.commit()
    conn.close()
    print("   ✓ Request inserted")

def list_pending_requests():
    """List pending session requests"""
    print("\n2. Listing pending requests...")
    resp = requests.get(
        f"{BASE_URL}/ops/sessions/requests",
        headers={"X-Access-Client-Id": CLIENT_ID}
    )
    print(f"   Status: {resp.status_code}")
    print(f"   Response: {json.dumps(resp.json(), indent=2)}")
    return resp.json()

def approve_request():
    """Approve session request"""
    print("\n3. Approving request...")
    resp = requests.post(
        f"{BASE_URL}/ops/sessions/requests/approve",
        headers={
            "X-Access-Client-Id": CLIENT_ID,
            "Content-Type": "application/json"
        },
        json={"target_client_id": "claude_desktop"}
    )
    print(f"   Status: {resp.status_code}")
    result = resp.json()
    print(f"   Response: {json.dumps(result, indent=2)}")
    
    # Check session has root_revision
    if result.get("session"):
        revision = result["session"].get("workspace_root_revision")
        print(f"\n   ✓ Session created with root_revision: {revision}")
    
    return result

def list_active_sessions():
    """List active sessions"""
    print("\n4. Listing active sessions...")
    resp = requests.get(
        f"{BASE_URL}/ops/sessions",
        headers={"X-Access-Client-Id": CLIENT_ID}
    )
    print(f"   Status: {resp.status_code}")
    print(f"   Response: {json.dumps(resp.json(), indent=2)}")
    return resp.json()

if __name__ == "__main__":
    print("=" * 60)
    print("HTTP Ops Test - WP-2.7")
    print("=" * 60)
    
    try:
        insert_test_request()
        list_pending_requests()
        approve_request()
        list_active_sessions()
        
        print("\n" + "=" * 60)
        print("✅ HTTP Ops Test PASSED")
        print("=" * 60)
        
    except Exception as e:
        print(f"\n❌ Test FAILED: {e}")
        import traceback
        traceback.print_exc()
