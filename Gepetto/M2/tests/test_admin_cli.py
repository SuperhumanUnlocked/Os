# ---
# Header_Standard: "V1.4"
# Title: "Admin CLI Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.AdminCLI"
# FilePath: "Gepetto/services/access/tests/test_admin_cli.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for Admin CLI: list, show, approve, reject commands.
# DocID: "c3d4e5f6a7b8901234567890abcdef34"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
Admin CLI Unit Tests

Minimum tests:
1. list command → parses JSONL, shows pending only
2. show command → displays created fields correctly
3. approve command → changes state + triggers execution
4. reject command → changes state, no execution
"""

import pytest
import json
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch
from io import StringIO
import sys

# sys.path removed (Phase 2.20 — use absolute imports)

# Note: We test the underlying logic, not subprocess calls to the CLI script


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
        "workspace_root": workspace_root,
        "tmp_path": tmp_path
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
def mock_write_executor():
    """Mock WriteExecutor"""
    executor = Mock()
    executor.execute = Mock(return_value={"status": "success", "bytes_written": 100})
    return executor


@pytest.fixture
def mock_audit_logger():
    """Mock AuditLogger"""
    logger = Mock()
    logger.log_sync = Mock()
    return logger


@pytest.fixture
def confirmation_hub_with_requests(temp_dir, mock_config, mock_write_executor, mock_audit_logger):
    """Create ConfirmationHub with sample pending requests"""
    from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
    
    hub = ConfirmationHub(
        queue_file=temp_dir["queue_file"],
        payload_dir=temp_dir["payload_dir"],
        workspace_root=temp_dir["workspace_root"],
        config=mock_config,
        write_executor=mock_write_executor,
        audit_logger=mock_audit_logger
    )
    
    # Create sample pending requests
    hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1"
    )
    
    hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2"
    )
    
    return hub


# ============================================================================
# Test 1: list command → parses JSONL, shows pending only
# ============================================================================

def test_list_command_shows_pending_only(confirmation_hub_with_requests):
    """Test that list command shows only pending requests"""
    hub = confirmation_hub_with_requests
    
    # Get pending requests (what list command would show)
    pending = hub.get_pending_requests()
    
    # Verify we get pending requests
    assert len(pending) == 2
    
    # Verify structure
    for req in pending:
        assert req["status"] == "pending"
        assert "request_id" in req
        assert "client_id" in req
        assert "action" in req
        assert "path" in req
        assert "created_at" in req
        assert "expires_at" in req
        assert "preview" in req
    
    # Approve one request (should disappear from list)
    request_id = pending[0]["request_id"]
    hub.approve_request(request_id)
    
    # Get pending again
    pending_after = hub.get_pending_requests()
    
    # Should only have 1 pending now
    assert len(pending_after) == 1
    assert pending_after[0]["request_id"] != request_id


# ============================================================================
# Test 2: show command → displays created fields correctly
# ============================================================================

def test_show_command_displays_fields(confirmation_hub_with_requests):
    """Test that show command gets all created event fields"""
    hub = confirmation_hub_with_requests
    
    # Get a request
    pending = hub.get_pending_requests()
    request_id = pending[0]["request_id"]
    
    # Get request state (what show command would display)
    request_state = hub.state[request_id]
    created_event = request_state["created_event"]
    
    # Verify all required fields present
    assert created_event["event"] == "created"
    assert created_event["request_id"] == request_id
    assert "timestamp" in created_event
    assert created_event["client_id"] in ["claude_desktop", "chatgpt_desktop"]
    assert created_event["action"] in ["write", "append"]
    assert "path" in created_event
    assert "payload_file" in created_event
    assert "payload_hash" in created_event
    assert created_event["payload_hash"].startswith("sha256:")
    assert "payload_bytes" in created_event
    assert "preview" in created_event
    assert "expires_at" in created_event


# ============================================================================
# Test 3: approve command → changes state + triggers execution
# ============================================================================

def test_approve_command_executes_request(confirmation_hub_with_requests, mock_write_executor):
    """Test that approve command changes state and triggers execution"""
    hub = confirmation_hub_with_requests
    
    # Get a request
    pending = hub.get_pending_requests()
    request_id = pending[0]["request_id"]
    
    # Verify initial state
    assert hub.state[request_id]["status"] == "pending"
    
    # Mock executor for success
    mock_write_executor.execute.return_value = {
        "status": "success",
        "bytes_written": 100
    }
    
    # Approve (what CLI approve command does)
    result = hub.approve_request(request_id, approved_by="admin")
    
    # Verify result
    assert result["status"] == "success"
    assert result["result"]["bytes_written"] == 100
    
    # Verify state changed
    assert hub.state[request_id]["status"] == "executed"
    
    # Verify executor was called
    assert mock_write_executor.execute.called
    
    # Verify JSONL events written (created + approved + executed)
    events = hub.queue_file.read_text(encoding='utf-8').strip().split('\n')
    # We have 2 creates + 1 approve + 1 execute = 4 events
    assert len(events) >= 3  # At least created + approved + executed for this request
    
    # Find the approved and executed events for this request
    approved_found = False
    executed_found = False
    for event_line in events:
        event = json.loads(event_line)
        if event.get("request_id") == request_id:
            if event.get("event") == "approved":
                approved_found = True
                assert event["approved_by"] == "admin"
            if event.get("event") == "executed":
                executed_found = True
    
    assert approved_found, "Approved event should be in JSONL"
    assert executed_found, "Executed event should be in JSONL"


# ============================================================================
# Test 4: reject command → changes state, no execution
# ============================================================================

def test_reject_command_no_execution(confirmation_hub_with_requests, mock_write_executor):
    """Test that reject command changes state but does NOT execute"""
    hub = confirmation_hub_with_requests
    
    # Get a request
    pending = hub.get_pending_requests()
    request_id = pending[0]["request_id"]
    
    # Verify initial state
    assert hub.state[request_id]["status"] == "pending"
    
    # Reset executor call count
    mock_write_executor.execute.reset_mock()
    
    # Reject (what CLI reject command does)
    result = hub.reject_request(request_id, reason="Manual rejection for testing")
    
    # Verify result
    assert result["status"] == "success"
    
    # Verify state changed
    assert hub.state[request_id]["status"] == "rejected"
    assert hub.state[request_id]["reason"] == "Manual rejection for testing"
    
    # Verify executor was NOT called
    assert not mock_write_executor.execute.called
    
    # Verify rejected event in JSONL
    events = hub.queue_file.read_text(encoding='utf-8').strip().split('\n')
    
    rejected_found = False
    for event_line in events:
        event = json.loads(event_line)
        if event.get("request_id") == request_id and event.get("event") == "rejected":
            rejected_found = True
            assert event["reason"] == "Manual rejection for testing"
    
    assert rejected_found, "Rejected event should be in JSONL"


# ============================================================================
# Bonus Test 5: cleanup command
# ============================================================================

def test_cleanup_command_removes_expired(confirmation_hub_with_requests):
    """Test that cleanup command removes expired requests"""
    hub = confirmation_hub_with_requests
    
    # Get pending requests
    pending = hub.get_pending_requests()
    assert len(pending) == 2
    
    # Manually expire one request
    request_id = pending[0]["request_id"]
    hub.state[request_id]["created_event"]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    ).isoformat()
    
    # Run cleanup (what CLI cleanup command does)
    count = hub.cleanup_expired_requests()
    
    # Verify count
    assert count == 1
    
    # Verify state changed
    assert hub.state[request_id]["status"] == "expired"
    
    # Verify only 1 pending left
    pending_after = hub.get_pending_requests()
    assert len(pending_after) == 1


# ============================================================================
# Bonus Test 6: list with client filter
# ============================================================================

def test_list_command_client_filter(confirmation_hub_with_requests):
    """Test that list command can filter by client_id"""
    hub = confirmation_hub_with_requests
    
    # Get all pending
    all_pending = hub.get_pending_requests()
    assert len(all_pending) == 2
    
    # Filter by client (what CLI list --client does)
    claude_pending = hub.get_pending_requests(client_id="claude_desktop")
    
    # Should only have 1
    assert len(claude_pending) == 1
    assert claude_pending[0]["client_id"] == "claude_desktop"
    
    # Filter by other client
    chatgpt_pending = hub.get_pending_requests(client_id="chatgpt_desktop")
    
    assert len(chatgpt_pending) == 1
    assert chatgpt_pending[0]["client_id"] == "chatgpt_desktop"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
