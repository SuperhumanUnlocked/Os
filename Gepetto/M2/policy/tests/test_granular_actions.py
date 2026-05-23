# ---
# Header_Standard: "V1.4"
# Title: "Granular Actions Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.GranularActions.Tests"
# FilePath: "Gepetto/M2/policy/tests/test_granular_actions.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Unit tests for granular actions (list, read_preview, read_tail, read_range) with existence/type checks"
# Version: "1.0.0"
# DocID: "acc1100003e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.AccessService"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""
Granular Actions Unit Tests

Tests the 6 critical cases for granular action handling:
1. list on missing path -> denied (no session request)
2. list on file -> denied (not a directory)
3. read_preview missing file -> denied (no session request)
4. read_preview dir -> denied (not a file)
5. read_preview existing file, no session -> session_required + request created
6. read_preview with valid session -> allowed

Bug Fix: Prevents session requests for non-existent paths
Root Cause: check_access() didn't verify file existence before session gate
Fix: Added existence/type checks BEFORE session gate
"""

import pytest
from pathlib import Path
import tempfile
import os

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


@pytest.fixture
def temp_workspace():
    """Fixture: Temporary workspace with test files"""
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)
        
        # Create test structure
        (workspace / "test_file.txt").write_text("Test content")
        (workspace / "test_dir").mkdir()
        
        yield workspace


@pytest.fixture
def access_service(temp_workspace):
    """Fixture: AccessService with temp config"""
    # Create minimal config
    config_dir = temp_workspace / "config"
    config_dir.mkdir()
    
    # service.yaml
    (config_dir / "service.yaml").write_text(f"""
workspace:
  root: {str(temp_workspace).replace(chr(92), '/')}

sessions:
  timeout_minutes: 30

http:
  host: 0.0.0.0
  port: 8100
  allowed_ips: ["127.0.0.1"]

logging:
  level: INFO
""")
    
    # clients.yaml replaced by ephemeral governance.db.
    # Legacy-ID test_external -> external_1 (kanonisch, external semantics).
    governance_db = make_test_governance_db(
        temp_workspace,
        default_workspace_root=temp_workspace,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="test_external",
                read_auto_approve=False,
                write_auto_approve=False,
            ),
        ],
    )
    
    # BL-05X AP-2: prepare access.db schema via persistence framework
    # before AccessService instantiates the M² stores (which no longer
    # create their schema in _init_db()). AccessService.__init__ creates
    # data/ implicitly; we must materialise it here so the migration
    # runner has a parent directory to write to.
    data_dir = temp_workspace / "data"
    data_dir.mkdir(exist_ok=True)
    apply_access_migrations(data_dir / "access.db")

    service = AccessService(config_dir, mk_db_path=governance_db)
    yield service


def test_list_missing_path_denied_no_session_request(access_service):
    """Case 1: list on missing path -> denied (no session request)"""
    
    # BEFORE: Count pending requests
    before_count = access_service.session_request_store.count()
    
    # Call check_access with list on non-existent path
    decision = access_service.check_access(
        client_id="external_1",
        action="list",
        path="non_existent_dir"
    )
    
    # AFTER: Count pending requests
    after_count = access_service.session_request_store.count()
    
    # Assertions
    assert decision.status == "denied", "Should deny list on missing path"
    assert decision.reason == "path_not_found", "Reason should be path_not_found"
    assert after_count == before_count, "Should NOT create session request for missing path"


def test_list_on_file_denied(access_service):
    """Case 2: list on file -> denied (not a directory)"""
    
    # BEFORE: Count pending requests
    before_count = access_service.session_request_store.count()
    
    # Call check_access with list on a FILE
    decision = access_service.check_access(
        client_id="external_1",
        action="list",
        path="test_file.txt"
    )
    
    # AFTER: Count pending requests
    after_count = access_service.session_request_store.count()
    
    # Assertions
    assert decision.status == "denied", "Should deny list on file"
    assert decision.reason == "not_a_directory", "Reason should be not_a_directory"
    assert after_count == before_count, "Should NOT create session request for type mismatch"


def test_read_preview_missing_file_denied_no_session_request(access_service):
    """Case 3: read_preview missing file -> denied (no session request)"""
    
    # BEFORE: Count pending requests
    before_count = access_service.session_request_store.count()
    
    # Call check_access with read_preview on non-existent file
    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="non_existent.txt"
    )
    
    # AFTER: Count pending requests
    after_count = access_service.session_request_store.count()
    
    # Assertions
    assert decision.status == "denied", "Should deny read_preview on missing file"
    assert decision.reason == "file_not_found", "Reason should be file_not_found"
    assert after_count == before_count, "Should NOT create session request for missing file"


def test_read_preview_on_dir_denied(access_service):
    """Case 4: read_preview dir -> denied (not a file)"""
    
    # BEFORE: Count pending requests
    before_count = access_service.session_request_store.count()
    
    # Call check_access with read_preview on a DIRECTORY
    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_dir"
    )
    
    # AFTER: Count pending requests
    after_count = access_service.session_request_store.count()
    
    # Assertions
    assert decision.status == "denied", "Should deny read_preview on directory"
    assert decision.reason == "not_a_file", "Reason should be not_a_file"
    assert after_count == before_count, "Should NOT create session request for type mismatch"


def test_read_preview_no_session_creates_request(access_service):
    """Case 5: read_preview existing file, no session -> session_required + request created"""
    
    # BEFORE: Count pending requests
    before_count = access_service.session_request_store.count()
    
    # Call check_access with read_preview on EXISTING file, NO session
    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_file.txt"
    )
    
    # AFTER: Count pending requests
    after_count = access_service.session_request_store.count()
    
    # Assertions
    assert decision.status == "session_required", "Should require session for external client"
    assert decision.meta.get("request_created") == True, "Should create session request"
    assert after_count == before_count + 1, "Should increment pending request count"


def test_read_preview_with_session_allowed(access_service):
    """Case 6: read_preview with valid session -> allowed"""
    
    # Workflow: Create session request -> Approve -> Session created
    # Step 1: Trigger session request creation
    decision_before = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_file.txt"
    )
    assert decision_before.status == "session_required", "Should create session request"
    
    # Step 2: Approve the session request (simulates admin approval)
    approved_request = access_service.session_request_store.approve("external_1")
    assert approved_request is not None, "Session request should be approved"
    
    # Step 3: Create active session (simulates what admin CLI does)
    current_revision = access_service.session_store.get_current_root_revision()
    session_id = access_service.session_manager.create_session("external_1", current_revision)
    
    # Step 4: Set session to active (bypass pending state for test)
    session = access_service.session_store.get("external_1")
    assert session is not None, "Session should exist"
    
    # Mark as active by updating status in DB directly
    with access_service.session_store._connect() as conn:
        conn.execute(
            "UPDATE sessions SET status = 'active' WHERE client_id = ?",
            ("external_1",)
        )
        conn.commit()
    
    # Step 5: Now check_access should allow
    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_file.txt"
    )
    
    # Assertions
    assert decision.status == "allow", "Should allow read_preview with valid session"
    assert decision.client_type == "external"
    assert decision.action == "read_preview"


def test_append_requires_existing_file(access_service):
    """Bonus: append on non-existent file -> denied"""
    
    # Call check_access with append on non-existent file
    decision = access_service.check_access(
        client_id="external_1",
        action="append",
        path="non_existent.txt"
    )
    
    # Assertions
    assert decision.status == "denied", "Should deny append on missing file"
    assert "file_not_found" in decision.reason, "Reason should mention file_not_found"


def test_unknown_action_denied(access_service):
    """Defense-in-depth: unknown action -> denied (action whitelist)."""
    
    # Call check_access with unknown action
    decision = access_service.check_access(
        client_id="external_1",
        action="unknown_action",
        path="test_file.txt"
    )
    
    # Should be denied by VALID_ACTIONS whitelist (defense-in-depth)
    assert decision.status == "denied", "Unknown action should be denied"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
