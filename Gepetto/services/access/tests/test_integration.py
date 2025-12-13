# ---
# Header_Standard: "V1.4"
# Title: "ACCESS-3 Integration Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access"
# FilePath: "Gepetto/services/access/tests/test_integration.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Integration tests for ACCESS-3: End-to-End confirmation flow testing.
# DocID: "d4e5f6a7b8c90123456789012abcdef4"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
ACCESS-3 Integration Tests

End-to-End flows:
1. MCP write → Pending → Approve → File exists, content correct
2. MCP write → Pending → Reject → File not exists
3. MCP write → Pending → Timeout → Auto-rejected
4. Payload modified before approve → Reject with payload_modified reason
5. Target modified before append approve → Reject with target_modified reason, payload kept
"""

import pytest
import json
import hashlib
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from confirmation_hub import ConfirmationHub
from write_executor import WriteExecutor
from audit_logger import AuditLogger
from file_ops import FileOperations


@pytest.fixture
def temp_dir(tmp_path):
    """Create temporary directory structure for tests"""
    queue_file = tmp_path / "pending_queue.jsonl"
    payload_dir = tmp_path / "payloads"
    workspace_root = tmp_path / "workspace"
    
    payload_dir.mkdir(parents=True, exist_ok=True)
    workspace_root.mkdir(parents=True, exist_ok=True)
    
    return {
        "queue_file": queue_file,
        "payload_dir": payload_dir,
        "workspace_root": workspace_root
    }


@pytest.fixture
def mock_config():
    """Mock configuration"""
    return {
        "confirmations": {
            "default_timeout_minutes": 60
        }
    }


@pytest.fixture
def integrated_components(temp_dir, mock_config):
    """Create fully integrated components (no mocks)"""
    
    # Real AuditLogger
    audit_log = temp_dir["workspace_root"] / "access_log.jsonl"
    audit_logger = AuditLogger(audit_log)
    
    # Real FileOperations
    file_ops = FileOperations(temp_dir["workspace_root"])
    
    # Real WriteExecutor
    write_executor = WriteExecutor(
        workspace_root=temp_dir["workspace_root"],
        file_ops=file_ops,
        audit_logger=audit_logger
    )
    
    # Real ConfirmationHub
    confirmation_hub = ConfirmationHub(
        queue_file=temp_dir["queue_file"],
        payload_dir=temp_dir["payload_dir"],
        workspace_root=temp_dir["workspace_root"],
        config=mock_config,
        write_executor=write_executor,
        audit_logger=audit_logger
    )
    
    return {
        "hub": confirmation_hub,
        "executor": write_executor,
        "file_ops": file_ops,
        "audit": audit_logger,
        "temp_dir": temp_dir
    }


# ============================================================================
# Test 1: End-to-End: MCP write → Pending → Approve → File exists
# ============================================================================

def test_e2e_write_approve_success(integrated_components):
    """Test complete write flow: create → approve → file exists with correct content"""
    hub = integrated_components["hub"]
    temp_dir = integrated_components["temp_dir"]
    
    # Step 1: Create write request (simulates MCP write call)
    content = "# Test File\nThis is test content."
    request_id = hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test_file.md",
        content=content
    )
    
    # Verify request is pending
    pending = hub.get_pending_requests()
    assert len(pending) == 1
    assert pending[0]["request_id"] == request_id
    
    # Step 2: Approve request (simulates CLI approve)
    result = hub.approve_request(request_id, approved_by="admin")
    
    # Verify approval succeeded
    assert result["status"] == "success"
    assert result["result"]["bytes_written"] == len(content.encode('utf-8'))
    
    # Step 3: Verify file exists with correct content
    target_file = temp_dir["workspace_root"] / "test_file.md"
    assert target_file.exists()
    assert target_file.read_text(encoding='utf-8') == content
    
    # Step 4: Verify payload cleaned up
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()
    
    # Step 5: Verify state is executed
    assert hub.state[request_id]["status"] == "executed"


# ============================================================================
# Test 2: End-to-End: MCP write → Pending → Reject → File not exists
# ============================================================================

def test_e2e_write_reject_no_file(integrated_components):
    """Test complete reject flow: create → reject → file NOT created"""
    hub = integrated_components["hub"]
    temp_dir = integrated_components["temp_dir"]
    
    # Step 1: Create write request
    content = "This content should NOT be written"
    request_id = hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="rejected_file.txt",
        content=content
    )
    
    # Step 2: Reject request
    result = hub.reject_request(request_id, reason="Manual rejection")
    
    # Verify rejection succeeded
    assert result["status"] == "success"
    
    # Step 3: Verify file does NOT exist
    target_file = temp_dir["workspace_root"] / "rejected_file.txt"
    assert not target_file.exists()
    
    # Step 4: Verify payload cleaned up
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()
    
    # Step 5: Verify state is rejected
    assert hub.state[request_id]["status"] == "rejected"


# ============================================================================
# Test 3: End-to-End: MCP write → Pending → Timeout → Auto-rejected
# ============================================================================

def test_e2e_write_timeout_auto_reject(integrated_components):
    """Test timeout flow: create → expire → auto-cleanup"""
    hub = integrated_components["hub"]
    temp_dir = integrated_components["temp_dir"]
    
    # Step 1: Create write request
    content = "This content will timeout"
    request_id = hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="timeout_file.txt",
        content=content
    )
    
    # Step 2: Manually expire the request
    hub.state[request_id]["created_event"]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    ).isoformat()
    
    # Step 3: Run cleanup
    count = hub.cleanup_expired_requests()
    
    # Verify cleanup processed the request
    assert count == 1
    
    # Step 4: Verify file does NOT exist
    target_file = temp_dir["workspace_root"] / "timeout_file.txt"
    assert not target_file.exists()
    
    # Step 5: Verify payload cleaned up
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()
    
    # Step 6: Verify state is expired
    assert hub.state[request_id]["status"] == "expired"


# ============================================================================
# Test 4: Payload modified before approve → Reject with payload_modified
# ============================================================================

def test_e2e_payload_modified_rejection(integrated_components):
    """Test payload integrity check: modify payload → approve fails"""
    hub = integrated_components["hub"]
    temp_dir = integrated_components["temp_dir"]
    
    # Step 1: Create write request
    original_content = "Original Content"
    request_id = hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="integrity_test.txt",
        content=original_content
    )
    
    # Step 2: Maliciously modify payload file
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    payload_file.write_text("HACKED CONTENT", encoding='utf-8')
    
    # Step 3: Attempt to approve
    result = hub.approve_request(request_id)
    
    # Verify approval failed with hash mismatch
    assert result["status"] == "error"
    assert "hash mismatch" in result["reason"].lower()
    
    # Step 4: Verify file was NOT created
    target_file = temp_dir["workspace_root"] / "integrity_test.txt"
    assert not target_file.exists()
    
    # Step 5: Verify state is rejected
    assert hub.state[request_id]["status"] == "rejected"
    assert hub.state[request_id]["reason"] == "payload_modified"


# ============================================================================
# Test 5: Target modified before append → Reject, payload KEPT
# ============================================================================

def test_e2e_target_modified_keeps_payload(integrated_components):
    """Test target integrity check: modify target → approve fails, payload kept"""
    hub = integrated_components["hub"]
    temp_dir = integrated_components["temp_dir"]
    
    # Step 1: Create target file
    target_file = temp_dir["workspace_root"] / "append_target.txt"
    original_target = "Original Target Content"
    target_file.write_text(original_target, encoding='utf-8')
    
    # Calculate pre-hash
    sha256 = hashlib.sha256()
    with target_file.open('rb') as f:
        sha256.update(f.read())
    target_pre_hash = f"sha256:{sha256.hexdigest()}"
    
    # Step 2: Create append request with pre-hash
    append_content = "\nAppended Content"
    request_id = hub.create_request(
        client_id="claude_desktop",
        action="append",
        path="append_target.txt",
        content=append_content,
        target_pre_hash=target_pre_hash
    )
    
    # Step 3: Modify target file (race condition simulation)
    target_file.write_text("MODIFIED TARGET", encoding='utf-8')
    
    # Step 4: Attempt to approve
    result = hub.approve_request(request_id)
    
    # Verify approval failed
    assert result["status"] == "error"
    assert "target file changed" in result["reason"].lower()
    
    # Step 5: Verify payload was NOT cleaned (kept for retry)
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert payload_file.exists()
    assert payload_file.read_text(encoding='utf-8') == append_content
    
    # Step 6: Verify state is rejected
    assert hub.state[request_id]["status"] == "rejected"
    assert hub.state[request_id]["reason"] == "target_modified"
    
    # Step 7: Verify target was NOT appended to
    final_target = target_file.read_text(encoding='utf-8')
    assert final_target == "MODIFIED TARGET"  # Unchanged from modification


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
