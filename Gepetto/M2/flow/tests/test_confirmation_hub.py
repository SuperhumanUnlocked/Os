# ---
# Header_Standard: "V1.4"
# Title: "ConfirmationHub Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ConfirmationHub.Tests"
# FilePath: "Gepetto/M2/flow/tests/test_confirmation_hub.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for ConfirmationHub: event-based state machine, JSONL persistence,
#   integrity checks, payload management.
# DocID: "a1b2c3d4e5f6789012345678901234567890abcd"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
ConfirmationHub Unit Tests

Tests:
1. create_request → JSONL event + temp file created
2. approve_request success → executes, cleans payload
3. approve_request with payload_hash mismatch → rejects, cleans payload
4. approve_request with target_pre_hash mismatch → rejects, KEEPS payload
5. reject_request → updates state, cleans payload
6. cleanup_expired → marks expired, cleans payloads
7. _load_queue → reconstructs state from events
8. _load_queue with orphan events → warnings logged, skipped
9. duplicate request_id → prevented
10. JSONL append-only (no in-place edits)
"""

import pytest
import json
import hashlib
import warnings
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, MagicMock

from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.M2.audit_logger import AuditLogger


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
def mock_write_executor():
    """Mock WriteExecutor"""
    executor = Mock(spec=WriteExecutor)
    executor.execute = Mock(return_value={"status": "success", "bytes_written": 100})
    return executor


@pytest.fixture
def mock_audit_logger():
    """Mock AuditLogger"""
    logger = Mock(spec=AuditLogger)
    logger.log_sync = Mock()
    return logger


@pytest.fixture
def confirmation_hub(temp_dir, mock_config, mock_write_executor, mock_audit_logger):
    """Create ConfirmationHub instance for testing"""
    return ConfirmationHub(
        queue_file=temp_dir["queue_file"],
        payload_dir=temp_dir["payload_dir"],
        workspace_root=temp_dir["workspace_root"],
        config=mock_config,
        write_executor=mock_write_executor,
        audit_logger=mock_audit_logger
    )


# ============================================================================
# Test 1: create_request → JSONL event + temp file created
# ============================================================================

def test_create_request_creates_event_and_payload(confirmation_hub, temp_dir):
    """Test that create_request creates JSONL event and payload file"""
    
    # Create request
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Hello World",
        target_pre_hash=None
    )
    
    # Verify request_id format
    assert request_id.startswith("req_")
    assert len(request_id) == 16  # req_ + 12 hex chars
    
    # Verify JSONL event written
    assert temp_dir["queue_file"].exists()
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    assert len(events) == 1
    
    event = json.loads(events[0])
    assert event["event"] == "created"
    assert event["request_id"] == request_id
    assert event["client_id"] == "test_client"
    assert event["action"] == "write"
    assert event["path"] == "test.txt"
    assert event["payload_bytes"] == len("Hello World".encode('utf-8'))
    assert event["preview"] == "Hello World"
    assert "payload_hash" in event
    assert event["payload_hash"].startswith("sha256:")
    
    # Verify payload file created
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert payload_file.exists()
    assert payload_file.read_text(encoding='utf-8') == "Hello World"
    
    # Verify in-memory state
    assert request_id in confirmation_hub.state
    assert confirmation_hub.state[request_id]["status"] == "pending"


# ============================================================================
# Test 2: approve_request success → executes, cleans payload
# ============================================================================

def test_approve_request_success_executes_and_cleans(confirmation_hub, temp_dir, mock_write_executor, mock_audit_logger):
    """Test that successful approval executes and cleans payload"""
    
    # Create request
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content"
    )
    
    # Mock executor to return success
    mock_write_executor.execute.return_value = {
        "status": "success",
        "bytes_written": 12
    }
    
    # Approve request
    result = confirmation_hub.approve_request(request_id, approved_by="admin")
    
    # Verify result
    assert result["status"] == "success"
    assert result["result"]["bytes_written"] == 12
    
    # Verify executor was called
    assert mock_write_executor.execute.called
    
    # Verify JSONL events (created + approved + executed)
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    assert len(events) == 3
    
    approved_event = json.loads(events[1])
    assert approved_event["event"] == "approved"
    assert approved_event["approved_by"] == "admin"
    
    executed_event = json.loads(events[2])
    assert executed_event["event"] == "executed"
    assert executed_event["result"]["status"] == "success"
    
    # Verify payload cleaned
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()
    
    # Verify audit log called
    assert mock_audit_logger.log_sync.called
    call_args = mock_audit_logger.log_sync.call_args[1]
    assert call_args["result"] == "executed"
    
    # Verify state updated
    assert confirmation_hub.state[request_id]["status"] == "executed"


# ============================================================================
# Test 3: approve_request with payload_hash mismatch → rejects, cleans payload
# ============================================================================

def test_approve_request_payload_hash_mismatch_rejects(confirmation_hub, temp_dir):
    """Test that payload hash mismatch causes rejection and cleanup"""
    
    # Create request
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Original Content"
    )
    
    # Modify payload file (break hash)
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    payload_file.write_text("Modified Content", encoding='utf-8')
    
    # Approve request
    result = confirmation_hub.approve_request(request_id)
    
    # Verify rejection
    assert result["status"] == "error"
    assert "hash mismatch" in result["reason"].lower()
    
    # Verify rejected event written
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    assert len(events) == 2  # created + rejected
    
    rejected_event = json.loads(events[1])
    assert rejected_event["event"] == "rejected"
    assert rejected_event["reason"] == "payload_modified"
    
    # Verify payload cleaned (on hash mismatch)
    assert not payload_file.exists()
    
    # Verify state updated
    assert confirmation_hub.state[request_id]["status"] == "rejected"


# ============================================================================
# Test 4: approve_request with target_pre_hash mismatch → rejects, KEEPS payload
# ============================================================================

def test_approve_request_target_hash_mismatch_keeps_payload(confirmation_hub, temp_dir):
    """Test that target hash mismatch rejects but KEEPS payload for retry"""
    
    # Create target file
    target_file = temp_dir["workspace_root"] / "test.txt"
    target_file.write_text("Original Target", encoding='utf-8')
    
    # Calculate pre-hash
    sha256 = hashlib.sha256()
    with target_file.open('rb') as f:
        sha256.update(f.read())
    target_pre_hash = f"sha256:{sha256.hexdigest()}"
    
    # Create request with target_pre_hash
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="append",
        path="test.txt",
        content="Append Content",
        target_pre_hash=target_pre_hash
    )
    
    # Modify target file (break pre-hash)
    target_file.write_text("Modified Target", encoding='utf-8')
    
    # Approve request
    result = confirmation_hub.approve_request(request_id)
    
    # Verify rejection
    assert result["status"] == "error"
    assert "target file changed" in result["reason"].lower()
    
    # Verify rejected event
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    rejected_event = json.loads(events[-1])
    assert rejected_event["event"] == "rejected"
    assert rejected_event["reason"] == "target_modified"
    
    # CRITICAL: Verify payload NOT cleaned (for retry)
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert payload_file.exists()
    assert payload_file.read_text(encoding='utf-8') == "Append Content"


# ============================================================================
# Test 5: reject_request → updates state, cleans payload
# ============================================================================

def test_reject_request_updates_state_and_cleans(confirmation_hub, temp_dir):
    """Test that reject_request updates state and cleans payload"""
    
    # Create request
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content"
    )
    
    # Reject request
    result = confirmation_hub.reject_request(request_id, reason="manual rejection")
    
    # Verify result
    assert result["status"] == "success"
    
    # Verify rejected event
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    assert len(events) == 2  # created + rejected
    
    rejected_event = json.loads(events[1])
    assert rejected_event["event"] == "rejected"
    assert rejected_event["reason"] == "manual rejection"
    assert rejected_event["rejected_by"] == "admin"
    
    # Verify payload cleaned
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()
    
    # Verify state updated
    assert confirmation_hub.state[request_id]["status"] == "rejected"
    assert confirmation_hub.state[request_id]["reason"] == "manual rejection"


# ============================================================================
# Test 6: cleanup_expired → marks expired, cleans payloads
# ============================================================================

def test_cleanup_expired_marks_and_cleans(confirmation_hub, temp_dir):
    """Test that cleanup_expired marks expired requests and cleans payloads"""
    
    # Create request
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content"
    )
    
    # Manually set expiry to past
    confirmation_hub.state[request_id]["created_event"]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    ).isoformat()
    
    # Run cleanup
    count = confirmation_hub.cleanup_expired_requests()
    
    # Verify count
    assert count == 1
    
    # Verify expired event
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    expired_event = json.loads(events[-1])
    assert expired_event["event"] == "expired"
    
    # Verify payload cleaned
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()
    
    # Verify state updated
    assert confirmation_hub.state[request_id]["status"] == "expired"


# ============================================================================
# Test 7: _load_queue → reconstructs state from events
# ============================================================================

def test_load_queue_reconstructs_state(temp_dir, mock_config, mock_write_executor, mock_audit_logger):
    """Test that _load_queue correctly reconstructs state from JSONL"""
    
    # Create JSONL with event sequence
    events = [
        {
            "event": "created",
            "request_id": "req_abc123",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": "test_client",
            "action": "write",
            "path": "test.txt",
            "payload_file": "payloads/req_abc123.txt",
            "payload_hash": "sha256:abc123",
            "payload_bytes": 100,
            "preview": "Test",
            "target_pre_hash": None,
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        },
        {
            "event": "approved",
            "request_id": "req_abc123",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "approved_by": "admin"
        },
        {
            "event": "executed",
            "request_id": "req_abc123",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "result": {"status": "success"}
        }
    ]
    
    # Write JSONL
    with temp_dir["queue_file"].open('w', encoding='utf-8') as f:
        for event in events:
            f.write(json.dumps(event) + '\n')
    
    # Create new ConfirmationHub (triggers _load_queue)
    hub = ConfirmationHub(
        queue_file=temp_dir["queue_file"],
        payload_dir=temp_dir["payload_dir"],
        workspace_root=temp_dir["workspace_root"],
        config=mock_config,
        write_executor=mock_write_executor,
        audit_logger=mock_audit_logger
    )
    
    # Verify state reconstructed
    assert "req_abc123" in hub.state
    assert hub.state["req_abc123"]["status"] == "executed"
    assert hub.state["req_abc123"]["created_event"]["action"] == "write"


# ============================================================================
# Test 8: _load_queue with orphan events → warnings logged, skipped
# ============================================================================

def test_load_queue_handles_orphan_events(temp_dir, mock_config, mock_write_executor, mock_audit_logger):
    """Test that orphan events trigger warnings and are skipped"""
    
    # Create JSONL with orphan event (approved without created)
    events = [
        {
            "event": "approved",
            "request_id": "req_orphan",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "approved_by": "admin"
        }
    ]
    
    with temp_dir["queue_file"].open('w', encoding='utf-8') as f:
        for event in events:
            f.write(json.dumps(event) + '\n')
    
    # Capture warnings
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        
        hub = ConfirmationHub(
            queue_file=temp_dir["queue_file"],
            payload_dir=temp_dir["payload_dir"],
            workspace_root=temp_dir["workspace_root"],
            config=mock_config,
            write_executor=mock_write_executor,
            audit_logger=mock_audit_logger
        )
        
        # Verify warning was raised
        assert len(w) == 1
        assert "Orphan 'approved' event" in str(w[0].message)
    
    # Verify orphan event not in state
    assert "req_orphan" not in hub.state


# ============================================================================
# Test 9: duplicate request_id → prevented
# ============================================================================

def test_load_queue_prevents_duplicate_created(temp_dir, mock_config, mock_write_executor, mock_audit_logger):
    """Test that duplicate created events are detected and skipped"""
    
    # Create JSONL with duplicate created events
    event = {
        "event": "created",
        "request_id": "req_duplicate",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "client_id": "test_client",
        "action": "write",
        "path": "test.txt",
        "payload_file": "payloads/req_duplicate.txt",
        "payload_hash": "sha256:abc123",
        "payload_bytes": 100,
        "preview": "Test",
        "target_pre_hash": None,
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    }
    
    with temp_dir["queue_file"].open('w', encoding='utf-8') as f:
        f.write(json.dumps(event) + '\n')
        f.write(json.dumps(event) + '\n')  # Duplicate!
    
    # Capture warnings
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        
        hub = ConfirmationHub(
            queue_file=temp_dir["queue_file"],
            payload_dir=temp_dir["payload_dir"],
            workspace_root=temp_dir["workspace_root"],
            config=mock_config,
            write_executor=mock_write_executor,
            audit_logger=mock_audit_logger
        )
        
        # Verify warning
        assert len(w) == 1
        assert "Duplicate 'created' event" in str(w[0].message)
    
    # Verify only one entry in state
    assert "req_duplicate" in hub.state
    assert len(hub.state) == 1


# ============================================================================
# Test 10: JSONL append-only (no in-place edits)
# ============================================================================

def test_jsonl_append_only_no_edits(confirmation_hub, temp_dir):
    """Test that JSONL is append-only and never edited in-place"""
    
    # Create request
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content"
    )
    
    # Get initial file size
    initial_size = temp_dir["queue_file"].stat().st_size
    
    # Approve request (should append events, not modify)
    confirmation_hub.approve_request(request_id)
    
    # Verify file size increased (appended)
    final_size = temp_dir["queue_file"].stat().st_size
    assert final_size > initial_size
    
    # Verify all events are still present (not overwritten)
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    assert len(events) == 3  # created + approved + executed
    
    # Verify first event unchanged
    first_event = json.loads(events[0])
    assert first_event["event"] == "created"
    assert first_event["request_id"] == request_id


# ============================================================================
# WP-6a: content=None Infrastructure Tests
# ============================================================================

def test_create_request_content_none_no_payload_file(confirmation_hub, temp_dir):
    """WP-6a: create_request with content=None creates no payload file on disk"""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="delete",
        path="doomed.txt",
        content=None,
        target_pre_hash="sha256:abc123"
    )
    
    # No payload file should exist
    payload_files = list(temp_dir["payload_dir"].iterdir())
    assert len(payload_files) == 0
    
    # Event should have None fields
    created = confirmation_hub.state[request_id]["created_event"]
    assert created["payload_file"] is None
    assert created["payload_hash"] is None
    assert created["preview"] is None
    assert created["payload_bytes"] == 0
    assert created["action"] == "delete"
    assert created["target_pre_hash"] == "sha256:abc123"
    
    # JSONL should still have the event
    events = temp_dir["queue_file"].read_text(encoding='utf-8').strip().split('\n')
    assert len(events) == 1
    event = json.loads(events[0])
    assert event["payload_file"] is None


def test_create_request_with_content_still_works(confirmation_hub, temp_dir):
    """WP-6a: create_request with content still creates payload (regression guard)"""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Hello World"
    )
    
    # Payload file should exist
    payload_files = list(temp_dir["payload_dir"].iterdir())
    assert len(payload_files) == 1
    
    # Event should have populated fields
    created = confirmation_hub.state[request_id]["created_event"]
    assert created["payload_file"] is not None
    assert created["payload_hash"] is not None
    assert created["preview"] == "Hello World"
    assert created["payload_bytes"] == len("Hello World".encode('utf-8'))


def test_approve_request_content_none_skips_payload_hash(confirmation_hub, temp_dir):
    """WP-6a: approve_request for content=None skips payload hash verification"""
    # Create a test file in workspace for target_pre_hash validation
    target_file = temp_dir["workspace_root"] / "doomed.txt"
    target_file.write_text("delete me", encoding='utf-8')
    
    # Mock executor to return delete success
    confirmation_hub.write_executor.execute = Mock(
        return_value={"status": "success", "action": "delete", "bytes_deleted": 9}
    )
    
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="delete",
        path="doomed.txt",
        content=None
    )
    
    # Approve — should NOT crash on payload hash check
    result = confirmation_hub.approve_request(request_id)
    
    assert result["status"] == "success"
    assert result["result"]["bytes_deleted"] == 9
    assert confirmation_hub.state[request_id]["status"] == "executed"


# ============================================================================
# get_pending_requests() — shape, pending filter, client_id filter
# (migrated from M2/tests/test_admin_cli.py during BL-067)
# ============================================================================

def test_get_pending_requests_shape_and_pending_filter(confirmation_hub):
    """get_pending_requests() returns required fields and filters non-pending out."""
    # Create two pending requests
    confirmation_hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1"
    )
    confirmation_hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2"
    )

    pending = confirmation_hub.get_pending_requests()
    assert len(pending) == 2

    # Verify required field set on every pending entry
    for req in pending:
        assert req["status"] == "pending"
        assert "request_id" in req
        assert "client_id" in req
        assert "action" in req
        assert "path" in req
        assert "created_at" in req
        assert "expires_at" in req
        assert "preview" in req

    # Approving one removes it from the pending list
    request_id = pending[0]["request_id"]
    confirmation_hub.approve_request(request_id)

    pending_after = confirmation_hub.get_pending_requests()
    assert len(pending_after) == 1
    assert pending_after[0]["request_id"] != request_id


def test_get_pending_requests_client_id_filter(confirmation_hub):
    """get_pending_requests(client_id=...) returns only that client's pending requests."""
    confirmation_hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1"
    )
    confirmation_hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2"
    )

    all_pending = confirmation_hub.get_pending_requests()
    assert len(all_pending) == 2

    claude_pending = confirmation_hub.get_pending_requests(client_id="claude_desktop")
    assert len(claude_pending) == 1
    assert claude_pending[0]["client_id"] == "claude_desktop"

    chatgpt_pending = confirmation_hub.get_pending_requests(client_id="chatgpt_desktop")
    assert len(chatgpt_pending) == 1
    assert chatgpt_pending[0]["client_id"] == "chatgpt_desktop"
