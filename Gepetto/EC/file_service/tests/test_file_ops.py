# ---
# Header_Standard: "V1.4"
# Title: "File Operations Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.FileOps"
# FilePath: "Gepetto/EC/file_service/tests/test_file_ops.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for file_ops.py including path validation, truncation,
#   and all read operations with limit enforcement.
# Version: "0.1.0"
# DocID: "a2b3c4d5e6f7889012345678901234ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.FileOps"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""
Unit Tests for File Operations

Tests cover:
- Path validation and escape prevention
- UTF-8 safe truncation
- List directory
- Read preview/tail/range with limits
"""

import pytest
import tempfile
import shutil
import os
from pathlib import Path

# Import with flexible package/script handling
try:
    from ..file_ops import (
        FileOperations,
        ClientLimits,
        FileOpResult,
        resolve_and_validate_path,
        truncate_to_bytes_safe,
        PathValidationError
    )
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from file_ops import (
        FileOperations,
        ClientLimits,
        FileOpResult,
        resolve_and_validate_path,
        truncate_to_bytes_safe,
        PathValidationError
    )


class TestPathValidation:
    """Test path validation and escape prevention"""
    
    def setup_method(self):
        """Create temporary workspace"""
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        
        # Create test structure
        (self.workspace / "subdir").mkdir()
        (self.workspace / "file.txt").write_text("test")
    
    def teardown_method(self):
        """Cleanup temporary workspace"""
        shutil.rmtree(self.temp_dir)
    
    def test_valid_path(self):
        """Valid paths should resolve correctly"""
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace, "file.txt"
        )
        
        assert abs_path.exists()
        assert rel_path == "file.txt"
    
    def test_valid_subdirectory_path(self):
        """Paths in subdirectories should work"""
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace, "subdir"
        )
        
        assert abs_path.is_dir()
        assert rel_path == "subdir"
    
    def test_parent_escape_attempt(self):
        """Parent directory escape should be blocked"""
        with pytest.raises(PathValidationError):
            resolve_and_validate_path(self.workspace, "../etc/passwd")
    
    def test_absolute_path_attempt(self):
        """Absolute paths should be blocked"""
        with pytest.raises(PathValidationError):
            resolve_and_validate_path(self.workspace, "/etc/passwd")
    
    @pytest.mark.skipif(
        not hasattr(os, 'symlink'),
        reason="Symlinks not supported"
    )
    def test_symlink_escape_attempt(self):
        """Symlinks escaping workspace should be blocked"""
        # Create symlink to outside workspace
        outside_file = Path(tempfile.gettempdir()) / "outside.txt"
        outside_file.write_text("outside")
        
        symlink = self.workspace / "escape_link"
        try:
            try:
                symlink.symlink_to(outside_file)
            except OSError as e:
                # Windows requires admin rights for symlinks
                if "required privilege" in str(e).lower() or "1314" in str(e):
                    pytest.skip("Symlink creation requires admin rights on Windows")
                raise
            
            with pytest.raises(PathValidationError):
                resolve_and_validate_path(self.workspace, "escape_link")
        finally:
            if symlink.exists():
                symlink.unlink()
            if outside_file.exists():
                outside_file.unlink()
    
    def test_normalized_slashes(self):
        """Relative path should use forward slashes"""
        (self.workspace / "a").mkdir()
        (self.workspace / "a" / "b").mkdir()
        
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace, "a/b"
        )
        
        assert "\\" not in rel_path
        assert rel_path == "a/b"


class TestTruncation:
    """Test UTF-8 safe byte truncation"""
    
    def test_no_truncation_needed(self):
        """Content under limit should not be truncated"""
        content = "Hello World"
        result, truncated = truncate_to_bytes_safe(content, 100)
        
        assert result == content
        assert truncated is False
    
    def test_ascii_truncation(self):
        """ASCII content should truncate cleanly"""
        content = "Hello World" * 10
        result, truncated = truncate_to_bytes_safe(content, 50)
        
        assert len(result.encode('utf-8')) <= 50
        assert truncated is True
        assert result.startswith("Hello")
    
    def test_utf8_safe_truncation(self):
        """Truncation should not break UTF-8 encoding"""
        # Use multi-byte UTF-8 characters
        content = "🔒" * 100  # Each emoji is 4 bytes
        result, truncated = truncate_to_bytes_safe(content, 50)
        
        # Should not raise encoding errors
        result.encode('utf-8')
        
        assert len(result.encode('utf-8')) <= 50
        assert truncated is True
    
    def test_mixed_utf8_truncation(self):
        """Mixed ASCII and UTF-8 should truncate safely"""
        content = "Hello 🌍 World 🚀" * 20
        result, truncated = truncate_to_bytes_safe(content, 100)
        
        # Should decode without errors
        result.encode('utf-8')
        
        assert len(result.encode('utf-8')) <= 100
        assert truncated is True


class TestFileOperations:
    """Test FileOperations class"""
    
    def setup_method(self):
        """Create temporary workspace with test files"""
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations(self.workspace)
        
        # Create test files
        self.test_file = self.workspace / "test.txt"
        self.test_file.write_text("Line 1\nLine 2\nLine 3\nLine 4\nLine 5\n")
        
        self.large_file = self.workspace / "large.txt"
        self.large_file.write_text("".join(f"Line {i}\n" for i in range(1, 101)))
        
        # Create subdirectory
        (self.workspace / "subdir").mkdir()
        (self.workspace / "subdir" / "nested.txt").write_text("Nested content")
    
    def teardown_method(self):
        """Cleanup temporary workspace"""
        shutil.rmtree(self.temp_dir)
    
    def test_list_directory_root(self):
        """List root directory"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        result = self.file_ops.list_directory(".", limits)
        
        assert result["path"] == "."
        assert result["total_items"] == 3  # test.txt, large.txt, subdir
        assert len(result["files"]) == 2
        assert len(result["directories"]) == 1
    
    def test_list_directory_subdirectory(self):
        """List subdirectory"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        result = self.file_ops.list_directory("subdir", limits)
        
        assert result["path"] == "subdir"
        assert len(result["files"]) == 1
        assert result["files"][0]["name"] == "nested.txt"
    
    def test_list_nonexistent_directory(self):
        """List nonexistent directory should raise error"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        
        with pytest.raises(FileNotFoundError):
            self.file_ops.list_directory("nonexistent", limits)
    
    def test_read_preview_no_limit(self):
        """Read preview without limits"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        result = self.file_ops.read_preview("test.txt", lines=3, limits=limits)
        
        assert result.lines_returned == 3
        assert result.total_lines == 5
        assert result.truncated is True
        assert "Line 1" in result.content
        assert "Line 3" in result.content
        assert "Line 4" not in result.content
    
    def test_read_preview_with_line_limit(self):
        """Read preview with max_lines limit"""
        limits = ClientLimits(max_lines=2, max_bytes=0, allow_full_file=False)
        result = self.file_ops.read_preview("test.txt", lines=10, limits=limits)
        
        # Should enforce max_lines=2
        assert result.lines_returned == 2
        assert result.truncated is True
        assert "Line 1" in result.content
        assert "Line 2" in result.content
        assert "Line 3" not in result.content
    
    def test_read_preview_with_byte_limit(self):
        """Read preview with max_bytes limit"""
        limits = ClientLimits(max_lines=100, max_bytes=20, allow_full_file=False)
        result = self.file_ops.read_preview("test.txt", lines=10, limits=limits)
        
        # Should enforce max_bytes=20
        assert len(result.content.encode('utf-8')) <= 20
        assert result.truncated is True
    
    def test_read_file_no_limit(self):
        """read_file returns the whole file without limits"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        result = self.file_ops.read_file("test.txt", limits=limits)

        assert result.lines_returned == 5
        assert result.total_lines == 5
        assert result.truncated is False
        assert "Line 1" in result.content
        assert "Line 5" in result.content

    def test_read_file_ignores_max_lines(self):
        """read_file returns all lines even when max_lines is set"""
        limits = ClientLimits(max_lines=2, max_bytes=0, allow_full_file=False)
        result = self.file_ops.read_file("test.txt", limits=limits)

        assert result.lines_returned == 5
        assert result.truncated is False
        assert "Line 5" in result.content

    def test_read_file_with_byte_limit(self):
        """read_file enforces max_bytes as the hard cap"""
        limits = ClientLimits(max_lines=0, max_bytes=20, allow_full_file=False)
        result = self.file_ops.read_file("test.txt", limits=limits)

        assert len(result.content.encode('utf-8')) <= 20
        assert result.truncated is True

    def test_read_tail_no_limit(self):
        """Read tail without limits"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        result = self.file_ops.read_tail("test.txt", lines=2, limits=limits)
        
        assert result.lines_returned == 2
        assert result.total_lines == 5
        assert result.truncated is True
        assert "Line 4" in result.content
        assert "Line 5" in result.content
        assert "Line 1" not in result.content
    
    def test_read_tail_with_line_limit(self):
        """Read tail with max_lines limit"""
        limits = ClientLimits(max_lines=1, max_bytes=0, allow_full_file=False)
        result = self.file_ops.read_tail("test.txt", lines=10, limits=limits)
        
        # Should enforce max_lines=1
        assert result.lines_returned == 1
        assert result.truncated is True
        assert "Line 5" in result.content
    
    def test_read_range_valid(self):
        """Read valid line range"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        result = self.file_ops.read_range("test.txt", start=2, end=4, limits=limits)
        
        assert result.lines_returned == 3  # Lines 2, 3, 4
        assert "Line 2" in result.content
        assert "Line 4" in result.content
        assert "Line 1" not in result.content
        assert "Line 5" not in result.content
    
    def test_read_range_with_limit(self):
        """Read range with max_lines limit"""
        limits = ClientLimits(max_lines=2, max_bytes=0, allow_full_file=False)
        result = self.file_ops.read_range("test.txt", start=1, end=10, limits=limits)
        
        # Should enforce max_lines=2
        assert result.lines_returned == 2
        assert result.truncated is True
    
    def test_read_range_invalid(self):
        """Invalid line range should raise error"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        
        with pytest.raises(ValueError):
            self.file_ops.read_range("test.txt", start=0, end=5, limits=limits)
        
        with pytest.raises(ValueError):
            self.file_ops.read_range("test.txt", start=5, end=2, limits=limits)
    
    def test_read_nonexistent_file(self):
        """Reading nonexistent file should raise error"""
        limits = ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True)
        
        with pytest.raises(FileNotFoundError):
            self.file_ops.read_preview("nonexistent.txt", lines=10, limits=limits)
    
    def test_truncation_marker(self):
        """Truncation marker should be generated correctly"""
        limits = ClientLimits(max_lines=2, max_bytes=0, allow_full_file=False)
        result = self.file_ops.read_preview("large.txt", lines=10, limits=limits)
        
        assert result.truncated is True
        assert result.truncation_marker is not None
        assert "more lines" in result.truncation_marker


class TestCalculateFileHash:
    """Test FileOperations.calculate_file_hash (BL-058 AP-3.4a)."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_hash_known_content(self):
        """Hash of known content matches precomputed SHA256."""
        target = self.workspace / "hello.txt"
        target.write_text("hello", encoding="utf-8")
        # SHA256(b"hello") = 2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824
        result = FileOperations.calculate_file_hash(target)
        assert result == "sha256:2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

    def test_hash_empty_file(self):
        """Empty file hashes to SHA256 of empty bytes."""
        target = self.workspace / "empty.txt"
        target.write_bytes(b"")
        # SHA256(b"") = e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        result = FileOperations.calculate_file_hash(target)
        assert result == "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

    def test_hash_missing_file_raises(self):
        """Hash of missing file raises FileNotFoundError."""
        target = self.workspace / "nonexistent.txt"
        with pytest.raises(FileNotFoundError):
            FileOperations.calculate_file_hash(target)


class TestDeleteFile:
    """Test FileOperations.delete_file (BL-058 AP-3.4c: actually deletes)."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations(self.workspace)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_delete_existing_file_removes_target(self):
        """delete_file removes the file from disk and returns metadata."""
        target = self.workspace / "victim.txt"
        target.write_text("goodbye", encoding="utf-8")
        assert target.exists()

        result = self.file_ops.delete_file("victim.txt")

        assert not target.exists()
        assert result["path"] == "victim.txt"
        assert result["bytes_deleted"] == len(b"goodbye")

    def test_delete_returns_path_and_bytes_deleted_only(self):
        """Return dict contains exactly path and bytes_deleted (no abs_path)."""
        target = self.workspace / "small.txt"
        target.write_text("x", encoding="utf-8")

        result = self.file_ops.delete_file("small.txt")

        assert set(result.keys()) == {"path", "bytes_deleted"}

    def test_delete_missing_file_raises_and_no_side_effect(self):
        """Missing file raises FileNotFoundError without touching anything."""
        (self.workspace / "sibling.txt").write_text("untouched", encoding="utf-8")
        with pytest.raises(FileNotFoundError):
            self.file_ops.delete_file("nonexistent.txt")
        # Sibling must remain untouched.
        assert (self.workspace / "sibling.txt").exists()

    def test_delete_directory_raises(self):
        """Directory path raises IsADirectoryError, directory is preserved."""
        target_dir = self.workspace / "mydir"
        target_dir.mkdir()
        (target_dir / "keep.txt").write_text("keep", encoding="utf-8")

        with pytest.raises(IsADirectoryError):
            self.file_ops.delete_file("mydir")

        assert target_dir.is_dir()
        assert (target_dir / "keep.txt").exists()

    def test_delete_boundary_violation_raises(self):
        """Path outside workspace raises PathValidationError."""
        with pytest.raises(PathValidationError):
            self.file_ops.delete_file("../etc/passwd")

    def test_delete_empty_file(self):
        """Empty file deletes cleanly with bytes_deleted=0."""
        target = self.workspace / "empty.txt"
        target.write_bytes(b"")

        result = self.file_ops.delete_file("empty.txt")

        assert not target.exists()
        assert result["bytes_deleted"] == 0


class TestEditFilePurity:
    """Regression guard: edit_file must NOT mutate disk (BL-058 AP-3.3 Gemini guard).

    The router calls edit_file before branching auto-approve vs pending.
    If edit_file ever writes the target, a pending edit would silently
    materialize before approval. This test pins the in-memory semantics.
    """

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations(self.workspace)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_edit_file_does_not_mutate_disk(self):
        """After successful edit_file, the target file still contains the original."""
        from Gepetto.EC.file_service.file_ops import EditOperation

        target = self.workspace / "sample.txt"
        original_content = "hello world"
        target.write_text(original_content, encoding="utf-8")
        original_mtime = target.stat().st_mtime_ns

        result = self.file_ops.edit_file(
            "sample.txt",
            [EditOperation("world", "there")],
        )

        # Result reflects the post-edit content.
        assert result["content_after"] == "hello there"
        # Disk is untouched.
        on_disk = target.read_text(encoding="utf-8")
        assert on_disk == original_content
        # mtime unchanged (no write occurred).
        assert target.stat().st_mtime_ns == original_mtime


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
