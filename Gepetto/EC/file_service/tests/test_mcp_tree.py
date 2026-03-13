# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Tree Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_tree.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for access_tree tool: recursive directory tree with
#   depth limits, exclude patterns, truncation, and governance.
# Version: "0.1.0"
# DocID: "c9d0e1f2a3b4567890123456789012c3"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

from unittest.mock import patch

from .conftest import create_session


class TestMCPTree:
    """access_tree tool tests."""

    def test_tree_basic(self, mcp_adapter, temp_workspace):
        """Tree returns files and directories with correct structure"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        assert result['status'] == 'success'
        assert 'tree' in result
        assert result['entry_count'] > 0
        assert result['truncated'] is False

        # Verify structure: should find test.txt and subdir from fixture
        names = [n['name'] for n in result['tree']]
        assert 'test.txt' in names
        assert 'subdir' in names

    def test_tree_file_has_size(self, mcp_adapter, temp_workspace):
        """File entries in tree must have size field"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        files = [n for n in result['tree'] if n['type'] == 'file']
        assert len(files) > 0
        for f in files:
            assert 'size' in f
            assert isinstance(f['size'], int)

    def test_tree_directory_has_children(self, mcp_adapter, temp_workspace):
        """Directory entries within max_depth should have children key"""
        # Create nested structure
        sub = temp_workspace['workspace'] / "subdir" / "nested.txt"
        sub.write_text("nested content")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".", max_depth=3)

        dirs = [n for n in result['tree'] if n['type'] == 'directory']
        subdir = [d for d in dirs if d['name'] == 'subdir']
        assert len(subdir) == 1
        assert 'children' in subdir[0]

    def test_tree_max_depth_zero(self, mcp_adapter, temp_workspace):
        """max_depth=0 returns only root level, dirs without children"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".", max_depth=0)

        assert result['status'] == 'success'
        dirs = [n for n in result['tree'] if n['type'] == 'directory']
        for d in dirs:
            assert 'children' not in d

    def test_tree_exclude_patterns(self, mcp_adapter, temp_workspace):
        """Excluded directories should not appear in tree"""
        # Create __pycache__ dir (in default exclude list)
        (temp_workspace['workspace'] / "__pycache__").mkdir()
        (temp_workspace['workspace'] / "__pycache__" / "cache.pyc").write_bytes(b"\x00")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        names = [n['name'] for n in result['tree']]
        assert '__pycache__' not in names

    def test_tree_custom_exclude_overrides_default(self, mcp_adapter, temp_workspace):
        """Custom exclude_patterns replaces defaults, not appends"""
        (temp_workspace['workspace'] / "__pycache__").mkdir()

        create_session(mcp_adapter)

        # Pass empty exclude list — __pycache__ should now appear
        result = mcp_adapter.handle_tree(".", exclude_patterns=[])

        names = [n['name'] for n in result['tree']]
        assert '__pycache__' in names

    def test_tree_truncation(self, mcp_adapter, temp_workspace):
        """Tree with max_entries=2 truncates and sets flag"""
        # Create enough entries to trigger truncation
        for i in range(5):
            (temp_workspace['workspace'] / f"file_{i}.txt").write_text(f"content {i}")

        create_session(mcp_adapter)

        # Use file_ops directly to test truncation (handler passes through)
        result = mcp_adapter.file_ops.directory_tree(".", max_entries=2)

        assert result['truncated'] is True
        assert result['entry_count'] == 2

    @patch('time.sleep')
    def test_tree_session_required(self, mock_sleep, mcp_adapter):
        """Tree without session returns session_required"""
        result = mcp_adapter.handle_tree(".")

        assert result['status'] == 'session_required'

    def test_tree_path_escape(self, mcp_adapter):
        """Tree with path escape attempt is denied"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree("../../etc")

        assert result['status'] == 'denied'
