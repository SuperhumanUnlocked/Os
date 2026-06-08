# ---
# Header_Standard: "V1.4"
# Title: "WriteExecutor Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.WriteExecutor"
# FilePath: "Gepetto/EC/file_service/tests/test_write_executor.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for WriteExecutor: workspace-stateless executor
#   that resolves the target against current_client_root (real PathResolver),
#   verifies target pre-hash, then mutates via file_ops. file_ops is mocked;
#   path resolution uses the real resolver against a real temp workspace.
#   These tests exercise the pending adapter (execute_from_event); the auto
#   adapter (execute_from_content) and the shared core are covered in AP-3.
# DocID: "b2c3d4e5f6a789012345678901234567890abcde"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
WriteExecutor Unit Tests

Tests:
1. execute write → calls file_ops.write_file with a ResolvedPath
2. execute append → calls file_ops.append_file
3. boundary-escaping path → domain error from the resolver, no mutation
4. file_ops error propagation
5. UTF-8 content handling
6. delete branch, payload-None hard error, edit, unknown action

The executor takes only file_ops; it resolves the target via
the real PathResolver against event['current_client_root']. file_ops
methods receive a ResolvedPath (not a raw path string). These tests drive
the pending adapter execute_from_event(event).
"""

import pytest
from unittest.mock import Mock

from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.EC.file_service.file_ops import FileOperations


@pytest.fixture
def temp_dir(tmp_path):
    """Create temporary workspace structure"""
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    
    # Create payload directory
    payload_dir = tmp_path / "payloads"
    payload_dir.mkdir(parents=True, exist_ok=True)
    
    return {
        "workspace_root": workspace_root,
        "payload_dir": payload_dir
    }


@pytest.fixture
def mock_file_ops(temp_dir):
    """Mock FileOperations.

    The executor resolves the target via the real PathResolver, then calls
    these stateless file_ops methods with a ResolvedPath. write_file /
    append_file just record the call; delete_file emulates the real
    semantics (operating on resolved.absolute) so the delete test can assert
    the file is actually removed.
    """
    file_ops = Mock(spec=FileOperations)

    file_ops.write_file = Mock(return_value={"status": "success"})
    file_ops.append_file = Mock(return_value={"status": "success"})

    # delete_file emulates the real delete semantics on a ResolvedPath.
    def delete_file_side_effect(resolved):
        abs_path = resolved.absolute
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {resolved.relative}")
        if abs_path.is_dir():
            raise IsADirectoryError(f"Cannot delete directory: {resolved.relative}")
        size = abs_path.stat().st_size
        abs_path.unlink()
        return {"path": resolved.relative, "bytes_deleted": size}

    file_ops.delete_file = Mock(side_effect=delete_file_side_effect)

    return file_ops


@pytest.fixture
def write_executor(mock_file_ops):
    """Create WriteExecutor instance for testing (stateless: file_ops only)."""
    return WriteExecutor(file_ops=mock_file_ops)


# ============================================================================
# Test 1: execute write → calls file_ops.write_file
# ============================================================================

def test_execute_write_calls_file_ops(write_executor, mock_file_ops, temp_dir):
    """Test that execute write operation calls file_ops.write_file"""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_test123.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    # Create request dict
    request = {
        "action": "write",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute_from_event(request)
    
    # Verify result
    assert result["status"] == "success"
    assert result["bytes_written"] == len("Test Content".encode('utf-8'))
    
    # Verify file_ops.write_file was called with a ResolvedPath + content.
    assert mock_file_ops.write_file.called
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0].relative == "test.txt"
    assert call_args[1] == "Test Content"


# ============================================================================
# Test 2: execute append → calls file_ops.append_file
# ============================================================================

def test_execute_append_calls_file_ops(write_executor, mock_file_ops, temp_dir):
    """Test that execute append operation calls file_ops.append_file"""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_test456.txt"
    payload_file.write_text("Append Content", encoding='utf-8')
    
    # Create request dict. target_pre_hash is recorded but the target does
    # not exist on disk -> pre-hash check is skipped (race-window tolerance).
    request = {
        "action": "append",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:def456",
        "target_pre_hash": "sha256:original123"
    }
    
    # Execute
    result = write_executor.execute_from_event(request)
    
    # Verify result
    assert result["status"] == "success"
    assert result["bytes_written"] == len("Append Content".encode('utf-8'))
    
    # Verify file_ops.append_file was called with a ResolvedPath + content.
    assert mock_file_ops.append_file.called
    call_args = mock_file_ops.append_file.call_args[0]
    assert call_args[0].relative == "test.txt"
    assert call_args[1] == "Append Content"


# ============================================================================
# Test 3: boundary-escaping path → domain error from resolver, no mutation
# ============================================================================

def test_path_resolution_failure_domain_error(write_executor, mock_file_ops, temp_dir):
    """A path escaping the client root is rejected by the PathResolver before
    any mutation; the executor surfaces it as a domain failure."""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_test789.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    # Request with path traversal attempt; the real resolver rejects it.
    request = {
        "action": "write",
        "path": "../../../etc/passwd",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute_from_event(request)
    
    # Verify domain failure, no mutation attempted.
    assert result["status"] == "error"
    assert result["failure_class"] == "domain"
    assert "Path validation failed" in result["error"]
    assert not mock_file_ops.write_file.called


# ============================================================================
# Test 4: file_ops error propagation
# ============================================================================

def test_file_ops_error_propagation(write_executor, mock_file_ops, temp_dir):
    """Test that errors from file_ops are propagated as a domain failure."""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_error123.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    # Create request
    request = {
        "action": "write",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Mock file_ops.write_file to raise exception
    mock_file_ops.write_file.side_effect = Exception("Disk full")
    
    # Execute
    result = write_executor.execute_from_event(request)
    
    # Verify error propagation
    assert result["status"] == "error"
    assert result["failure_class"] == "domain"
    assert "Disk full" in result["error"]


# ============================================================================
# Test 5: UTF-8 content handling
# ============================================================================

def test_utf8_content_handling(write_executor, mock_file_ops, temp_dir):
    """Test that UTF-8 content with special characters is handled correctly"""
    
    # Create payload with UTF-8 special chars
    content_utf8 = "Hello 世界 🌍 Ümläüt"
    payload_file = temp_dir["payload_dir"] / "req_utf8.txt"
    payload_file.write_text(content_utf8, encoding='utf-8')
    
    # Create request
    request = {
        "action": "write",
        "path": "utf8_test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute_from_event(request)
    
    # Verify success
    assert result["status"] == "success"
    
    # Verify correct byte count (UTF-8 encoded)
    expected_bytes = len(content_utf8.encode('utf-8'))
    assert result["bytes_written"] == expected_bytes
    
    # Verify file_ops received correct UTF-8 content
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[1] == content_utf8


# ============================================================================
# Additional Test: Unknown action type
# ============================================================================

def test_unknown_action_type(write_executor, temp_dir):
    """Test that unknown action type returns error"""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_unknown.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    # Create request with truly unknown action
    request = {
        "action": "rename",  # Not supported
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute_from_event(request)
    
    # Verify error
    assert result["status"] == "error"
    assert "Unknown action" in result["error"]


# ============================================================================
# Delete Branch + Defensive Assertion Tests
# ============================================================================

def test_execute_delete_removes_file(write_executor, temp_dir):
    """Execute with action=delete removes file and returns bytes_deleted."""
    # Create target file
    target_file = temp_dir["workspace_root"] / "to_delete.txt"
    target_file.write_text("delete me", encoding='utf-8')
    file_size = target_file.stat().st_size
    
    request = {
        "action": "delete",
        "path": "to_delete.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": None,
        "payload_hash": None
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "success"
    assert result["action"] == "delete"
    assert result["bytes_deleted"] == file_size
    assert not target_file.exists()


def test_execute_write_with_payload_none_hard_error(write_executor, temp_dir):
    """Write action with payload_file=None returns hard error."""
    request = {
        "action": "write",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": None,
        "payload_hash": None
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "error"
    assert "requires payload" in result["error"]
    assert "payload_file is None" in result["error"]


def test_execute_edit_writes_content_after(write_executor, mock_file_ops, temp_dir):
    """Edit action writes payload (== content_after) to target."""
    payload_file = temp_dir["payload_dir"] / "req_edit01.txt"
    payload_file.write_text("materialized content", encoding="utf-8")

    request = {
        "action": "edit",
        "path": "edit_target.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:cafe",
    }

    result = write_executor.execute_from_event(request)

    assert result["status"] == "success"
    assert result["bytes_written"] == len("materialized content".encode("utf-8"))
    # Edit dispatches to file_ops.write_file with the payload content.
    mock_file_ops.write_file.assert_called_once()
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0].relative == "edit_target.txt"
    assert call_args[1] == "materialized content"


# ============================================================================
# Target pre-hash check (owned by the executor)
# ============================================================================

def test_target_pre_hash_mismatch_integrity_failure(write_executor, mock_file_ops, temp_dir):
    """A recorded target_pre_hash that no longer matches the on-disk target
    yields an integrity failure BEFORE any mutation."""
    # Create the target so the pre-hash check actually runs.
    target_file = temp_dir["workspace_root"] / "drifted.txt"
    target_file.write_text("current content", encoding="utf-8")

    payload_file = temp_dir["payload_dir"] / "req_drift.txt"
    payload_file.write_text("new content", encoding="utf-8")

    # The mock reports a hash that differs from the recorded target_pre_hash.
    mock_file_ops.calculate_file_hash = Mock(return_value="sha256:actual_now")

    request = {
        "action": "write",
        "path": "drifted.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:payload",
        "target_pre_hash": "sha256:recorded_at_request",
    }

    result = write_executor.execute_from_event(request)

    assert result["status"] == "error"
    assert result["failure_class"] == "integrity"
    assert result["details"]["expected"] == "sha256:recorded_at_request"
    assert result["details"]["actual"] == "sha256:actual_now"
    # No mutation on integrity failure.
    assert not mock_file_ops.write_file.called


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
