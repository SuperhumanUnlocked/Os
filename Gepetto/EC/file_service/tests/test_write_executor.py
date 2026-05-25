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
#   Unit tests for WriteExecutor: clean execution layer with path validation,
#   file operations delegation, and error handling.
# DocID: "b2c3d4e5f6a789012345678901234567890abcde"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
WriteExecutor Unit Tests

Tests:
1. execute write → calls file_ops.write_file
2. execute append → calls file_ops.append_file
3. path validation via file_ops
4. file_ops error propagation
5. UTF-8 content handling
"""

import pytest
from pathlib import Path
from unittest.mock import Mock, MagicMock

from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.EC.file_service.file_ops import FileOperations, PathValidationError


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
    """Mock FileOperations"""
    file_ops = Mock(spec=FileOperations)
    
    # Mock validate_and_resolve_path
    def validate_path(path):
        # Simple validation: just resolve to workspace_root / path
        resolved = temp_dir["workspace_root"] / path
        if ".." in str(path):
            raise PathValidationError("Path traversal not allowed")
        return resolved
    
    file_ops.validate_and_resolve_path = Mock(side_effect=validate_path)
    
    # Mock write_file and append_file
    file_ops.write_file = Mock(return_value={"status": "success"})
    file_ops.append_file = Mock(return_value={"status": "success"})

    # Mock delete_file: emulate the real semantics (BL-058 AP-3.4c).
    # delete_file now validates + deletes, returning {path, bytes_deleted}.
    def delete_file_side_effect(path):
        resolved = temp_dir["workspace_root"] / path
        if ".." in str(path):
            raise PathValidationError("Path traversal not allowed")
        if not resolved.exists():
            raise FileNotFoundError(f"File not found: {path}")
        if resolved.is_dir():
            raise IsADirectoryError(f"Cannot delete directory: {path}")
        size = resolved.stat().st_size
        resolved.unlink()
        return {"path": path, "bytes_deleted": size}

    file_ops.delete_file = Mock(side_effect=delete_file_side_effect)
    
    return file_ops


@pytest.fixture
def write_executor(temp_dir, mock_file_ops):
    """Create WriteExecutor instance for testing"""
    return WriteExecutor(
        workspace_root=temp_dir["workspace_root"],
        file_ops=mock_file_ops,
    )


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
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute(request)
    
    # Verify result
    assert result["status"] == "success"
    assert result["bytes_written"] == len("Test Content".encode('utf-8'))
    
    # Verify file_ops.write_file was called
    assert mock_file_ops.write_file.called
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0] == "test.txt"
    assert call_args[1] == "Test Content"


# ============================================================================
# Test 2: execute append → calls file_ops.append_file
# ============================================================================

def test_execute_append_calls_file_ops(write_executor, mock_file_ops, temp_dir):
    """Test that execute append operation calls file_ops.append_file"""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_test456.txt"
    payload_file.write_text("Append Content", encoding='utf-8')
    
    # Create request dict
    request = {
        "action": "append",
        "path": "test.txt",
        "payload_file": str(payload_file),
        "payload_hash": "sha256:def456",
        "target_pre_hash": "sha256:original123"
    }
    
    # Execute
    result = write_executor.execute(request)
    
    # Verify result
    assert result["status"] == "success"
    assert result["bytes_written"] == len("Append Content".encode('utf-8'))
    
    # Verify file_ops.append_file was called
    assert mock_file_ops.append_file.called
    call_args = mock_file_ops.append_file.call_args[0]
    assert call_args[0] == "test.txt"
    assert call_args[1] == "Append Content"


# ============================================================================
# Test 3: path validation via file_ops
# ============================================================================

def test_path_validation_via_file_ops(write_executor, mock_file_ops, temp_dir):
    """Test that path validation happens via file_ops"""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_test789.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    # Create request with path traversal attempt
    request = {
        "action": "write",
        "path": "../../../etc/passwd",
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Mock file_ops to raise PathValidationError
    mock_file_ops.validate_and_resolve_path.side_effect = PathValidationError("Path traversal not allowed")
    
    # Execute
    result = write_executor.execute(request)
    
    # Verify error
    assert result["status"] == "error"
    assert "Path traversal" in result["error"]
    
    # Verify validate_and_resolve_path was called
    assert mock_file_ops.validate_and_resolve_path.called


# ============================================================================
# Test 4: file_ops error propagation
# ============================================================================

def test_file_ops_error_propagation(write_executor, mock_file_ops, temp_dir):
    """Test that errors from file_ops are propagated correctly"""
    
    # Create payload file
    payload_file = temp_dir["payload_dir"] / "req_error123.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    # Create request
    request = {
        "action": "write",
        "path": "test.txt",
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Mock file_ops.write_file to raise exception
    mock_file_ops.write_file.side_effect = Exception("Disk full")
    
    # Execute
    result = write_executor.execute(request)
    
    # Verify error propagation
    assert result["status"] == "error"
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
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute(request)
    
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
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    # Execute
    result = write_executor.execute(request)
    
    # Verify error
    assert result["status"] == "error"
    assert "Unknown action" in result["error"]


# ============================================================================
# WP-6a: Delete Branch + Defensive Assertion Tests
# ============================================================================

def test_execute_delete_removes_file(write_executor, temp_dir):
    """WP-6a: execute with action=delete removes file and returns bytes_deleted"""
    # Create target file
    target_file = temp_dir["workspace_root"] / "to_delete.txt"
    target_file.write_text("delete me", encoding='utf-8')
    file_size = target_file.stat().st_size
    
    request = {
        "action": "delete",
        "path": "to_delete.txt",
        "payload_file": None,
        "payload_hash": None
    }
    
    result = write_executor.execute(request)
    
    assert result["status"] == "success"
    assert result["action"] == "delete"
    assert result["bytes_deleted"] == file_size
    assert not target_file.exists()


def test_execute_write_with_payload_none_hard_error(write_executor, temp_dir):
    """WP-6a R4: write action with payload_file=None returns hard error"""
    request = {
        "action": "write",
        "path": "test.txt",
        "payload_file": None,
        "payload_hash": None
    }
    
    result = write_executor.execute(request)
    
    assert result["status"] == "error"
    assert "requires payload" in result["error"]
    assert "payload_file is None" in result["error"]


def test_execute_edit_writes_content_after(write_executor, mock_file_ops, temp_dir):
    """BL-058 AP-3.3: edit action writes payload (== content_after) to target."""
    payload_file = temp_dir["payload_dir"] / "req_edit01.txt"
    payload_file.write_text("materialized content", encoding="utf-8")

    request = {
        "action": "edit",
        "path": "edit_target.txt",
        "payload_file": str(payload_file),
        "payload_hash": "sha256:cafe",
    }

    result = write_executor.execute(request)

    assert result["status"] == "success"
    assert result["bytes_written"] == len("materialized content".encode("utf-8"))
    # Edit dispatches to file_ops.write_file with the payload content.
    mock_file_ops.write_file.assert_called_once()
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0] == "edit_target.txt"
    assert call_args[1] == "materialized content"
