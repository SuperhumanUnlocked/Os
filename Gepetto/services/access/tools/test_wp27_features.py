#!/usr/bin/env python3
# ---
# file: test_wp27_features.py
# version: 1.0.0
# description: Test WP-2.7 SQLite Migration Features
# author: Claude (6-Eyes Workflow)
# created: 2025-01-03
# status: testing
# ---

"""
WP-2.7 Feature Tests

Tests:
1. Session Creation with Revision Binding
2. Root-Change with Session Invalidation
3. Revision Mismatch Detection
4. Multi-Session Cleanup
5. DB State Validation
"""

import sys
import sqlite3
from pathlib import Path
from datetime import datetime

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from access_service import AccessService


class Colors:
    """ANSI color codes for terminal output"""
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    BOLD = '\033[1m'
    END = '\033[0m'


def print_test_header(test_name: str):
    """Print test section header"""
    print(f"\n{Colors.BOLD}{Colors.BLUE}{'=' * 60}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}{test_name}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}{'=' * 60}{Colors.END}\n")


def print_success(msg: str):
    """Print success message"""
    print(f"{Colors.GREEN}✓ {msg}{Colors.END}")


def print_error(msg: str):
    """Print error message"""
    print(f"{Colors.RED}✗ {msg}{Colors.END}")


def print_info(msg: str):
    """Print info message"""
    print(f"{Colors.YELLOW}ℹ {msg}{Colors.END}")


def check_db_state(db_file: Path, test_name: str):
    """Check and print current DB state"""
    print_info(f"DB State after {test_name}:")
    
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    
    # Root revision
    row = conn.execute("SELECT value FROM workspace_config WHERE key = 'root_revision'").fetchone()
    revision = int(row['value']) if row else 0
    print(f"  root_revision: {revision}")
    
    # Sessions
    sessions = conn.execute("SELECT COUNT(*) as count FROM sessions").fetchone()['count']
    print(f"  sessions: {sessions}")
    
    # Requests
    requests = conn.execute("SELECT COUNT(*) as count FROM session_requests").fetchone()['count']
    print(f"  session_requests: {requests}")
    
    # Executed log
    executed = conn.execute("SELECT COUNT(*) as count FROM executed_requests").fetchone()['count']
    print(f"  executed_requests: {executed}")
    
    conn.close()
    return revision, sessions, requests, executed


def test_1_session_creation_with_revision():
    """Test 1: Session Creation with Revision Binding"""
    print_test_header("TEST 1: Session Creation with Revision Binding")
    
    try:
        service = AccessService()
        db_file = Path(service.config_dir).parent / "data" / "access.db"
        
        # Get current revision
        current_revision = service.session_store.get_current_root_revision()
        print_info(f"Current root_revision: {current_revision}")
        assert current_revision == 0, "Expected initial revision to be 0"
        print_success("Initial revision is 0")
        
        # Create session
        client_id = "test_client_1"
        session_id = service.session_manager.create_session(client_id, current_revision)
        print_success(f"Created session: {session_id}")
        
        # Verify session exists with correct revision
        session = service.session_store.get(client_id)
        assert session is not None, "Session should exist"
        assert session.workspace_root_revision == current_revision, "Session should have correct revision"
        print_success(f"Session bound to revision {session.workspace_root_revision}")
        
        # Check session validity
        check_result = service.session_manager.check_session(client_id, current_revision)
        assert check_result == session_id, "Session should be valid for current revision"
        print_success("Session validated successfully")
        
        # Check DB state
        check_db_state(db_file, "session creation")
        
        print_success("TEST 1 PASSED")
        return True
        
    except Exception as e:
        print_error(f"TEST 1 FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_2_root_change_invalidation():
    """Test 2: Root-Change with Session Invalidation"""
    print_test_header("TEST 2: Root-Change with Session Invalidation")
    
    try:
        service = AccessService()
        db_file = Path(service.config_dir).parent / "data" / "access.db"
        
        # Setup: Create multiple sessions
        current_revision = service.session_store.get_current_root_revision()
        print_info(f"Current revision before change: {current_revision}")
        
        session_ids = []
        for i in range(3):
            client_id = f"test_client_{i+2}"
            sid = service.session_manager.create_session(client_id, current_revision)
            session_ids.append((client_id, sid))
            print_info(f"Created session {i+1}: {client_id} -> {sid}")
        
        # Verify all sessions exist
        active_before = service.session_manager.list_active_sessions()
        print_info(f"Active sessions before root change: {len(active_before)}")
        
        # Execute root change
        old_root = service.get_workspace_root()
        new_root = str(Path(old_root) / "workspace")  # Change to subdirectory
        
        # Create test directory if not exists
        Path(new_root).mkdir(exist_ok=True)
        
        print_info(f"Changing root: {old_root} -> {new_root}")
        result = service.apply_workspace_root_change(new_root)
        
        # Verify result
        assert result['status'] == 'ok', "Root change should succeed"
        assert result['root_revision'] == current_revision + 1, "Revision should increment"
        assert result['sessions_revoked'] >= 3, f"Should revoke at least 3 sessions, got {result['sessions_revoked']}"
        
        print_success(f"Root changed successfully")
        print_success(f"  Old root: {result['old_root']}")
        print_success(f"  New root: {result['new_root']}")
        print_success(f"  New revision: {result['root_revision']}")
        print_success(f"  Sessions revoked: {result['sessions_revoked']}")
        print_success(f"  Requests cleared: {result['requests_cleared']}")
        
        # Verify all sessions invalidated
        active_after = service.session_manager.list_active_sessions()
        print_info(f"Active sessions after root change: {len(active_after)}")
        assert len(active_after) == 0, "All sessions should be invalidated"
        print_success("All sessions successfully invalidated")
        
        # Verify revision incremented in DB
        new_revision = service.session_store.get_current_root_revision()
        assert new_revision == current_revision + 1, "DB revision should increment"
        print_success(f"DB revision incremented: {current_revision} -> {new_revision}")
        
        # Check DB state
        check_db_state(db_file, "root change")
        
        # Cleanup: Restore old root
        print_info("Restoring original root...")
        service.apply_workspace_root_change(old_root)
        
        print_success("TEST 2 PASSED")
        return True
        
    except Exception as e:
        print_error(f"TEST 2 FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_3_revision_mismatch_detection():
    """Test 3: Revision Mismatch Detection"""
    print_test_header("TEST 3: Revision Mismatch Detection")
    
    try:
        service = AccessService()
        db_file = Path(service.config_dir).parent / "data" / "access.db"
        
        # Get current revision
        current_revision = service.session_store.get_current_root_revision()
        print_info(f"Current revision: {current_revision}")
        
        # Create session with current revision
        client_id = "test_client_mismatch"
        session_id = service.session_manager.create_session(client_id, current_revision)
        print_success(f"Created session with revision {current_revision}")
        
        # Verify session valid with correct revision
        check_ok = service.session_manager.check_session(client_id, current_revision)
        assert check_ok == session_id, "Session should be valid with correct revision"
        print_success("Session valid with correct revision")
        
        # Check with wrong revision (simulating root change)
        wrong_revision = current_revision + 999
        check_fail = service.session_manager.check_session(client_id, wrong_revision)
        assert check_fail is None, "Session should be invalid with wrong revision"
        print_success(f"Session correctly invalidated with wrong revision ({wrong_revision})")
        
        # Verify session was terminated
        session_after = service.session_store.get(client_id)
        assert session_after is None, "Session should be deleted after revision mismatch"
        print_success("Session terminated and deleted")
        
        # Check DB state
        check_db_state(db_file, "revision mismatch")
        
        print_success("TEST 3 PASSED")
        return True
        
    except Exception as e:
        print_error(f"TEST 3 FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_4_cleanup_operations():
    """Test 4: Cleanup Operations"""
    print_test_header("TEST 4: Cleanup Operations")
    
    try:
        service = AccessService()
        db_file = Path(service.config_dir).parent / "data" / "access.db"
        
        # Test executed_requests cleanup
        print_info("Testing executed_requests cleanup...")
        
        # Insert some old executed requests directly (simulate old entries)
        conn = sqlite3.connect(db_file)
        old_timestamp = "2025-01-01T00:00:00"
        
        for i in range(5):
            conn.execute("""
                INSERT INTO executed_requests (request_id, client_id, action, executed_at, result)
                VALUES (?, ?, ?, ?, ?)
            """, (f"old_req_{i}", f"client_{i}", "test", old_timestamp, "approved"))
        
        conn.commit()
        conn.close()
        
        # Check count before cleanup
        conn = sqlite3.connect(db_file)
        before = conn.execute("SELECT COUNT(*) FROM executed_requests").fetchone()[0]
        conn.close()
        print_info(f"Executed requests before cleanup: {before}")
        
        # Run cleanup
        cleaned = service.session_request_store.cleanup_old_executed(hours=24)
        print_success(f"Cleaned {cleaned} old executed_requests")
        
        # Check count after cleanup
        conn = sqlite3.connect(db_file)
        after = conn.execute("SELECT COUNT(*) FROM executed_requests").fetchone()[0]
        conn.close()
        print_info(f"Executed requests after cleanup: {after}")
        
        assert cleaned >= 5, f"Should clean at least 5 old entries, cleaned {cleaned}"
        print_success("Cleanup operation successful")
        
        # Check DB state
        check_db_state(db_file, "cleanup")
        
        print_success("TEST 4 PASSED")
        return True
        
    except Exception as e:
        print_error(f"TEST 4 FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    """Run all tests"""
    print(f"\n{Colors.BOLD}WP-2.7 SQLite Migration Feature Tests{Colors.END}")
    print(f"{Colors.BOLD}Started: {datetime.now().isoformat()}{Colors.END}\n")
    
    tests = [
        ("Session Creation with Revision", test_1_session_creation_with_revision),
        ("Root-Change Invalidation", test_2_root_change_invalidation),
        ("Revision Mismatch Detection", test_3_revision_mismatch_detection),
        ("Cleanup Operations", test_4_cleanup_operations),
    ]
    
    results = []
    
    for test_name, test_func in tests:
        try:
            passed = test_func()
            results.append((test_name, passed))
        except Exception as e:
            print_error(f"Critical error in {test_name}: {e}")
            results.append((test_name, False))
    
    # Summary
    print_test_header("TEST SUMMARY")
    
    passed_count = sum(1 for _, passed in results if passed)
    total_count = len(results)
    
    for test_name, passed in results:
        status = f"{Colors.GREEN}PASSED{Colors.END}" if passed else f"{Colors.RED}FAILED{Colors.END}"
        print(f"  {test_name}: {status}")
    
    print(f"\n{Colors.BOLD}Total: {passed_count}/{total_count} tests passed{Colors.END}")
    
    if passed_count == total_count:
        print(f"\n{Colors.GREEN}{Colors.BOLD}🎉 ALL TESTS PASSED!{Colors.END}\n")
        return 0
    else:
        print(f"\n{Colors.RED}{Colors.BOLD}❌ SOME TESTS FAILED{Colors.END}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
