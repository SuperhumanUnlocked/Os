# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Tree Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_tree.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Tests for access_tree tool: recursive directory tree with
#   depth limits, exclude patterns, truncation, and governance.
# Version: "0.1.0"
# DocID: "c9d0e1f2a3b4567890123456789012c3"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
# ---

from unittest.mock import patch

from ..path_resolver import resolve as resolve_path
from .conftest import create_session


class TestMCPTree:
    """Recursive tree: structure, sizes, depth/exclude/truncation knobs, governance."""

    def test_tree_basic(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        assert result['status'] == 'success'
        assert 'tree' in result
        assert result['entry_count'] > 0
        assert 'reduction' not in result

        names = [n['name'] for n in result['tree']]
        assert 'test.txt' in names
        assert 'subdir' in names

    def test_tree_file_has_size(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        files = [n for n in result['tree'] if n['type'] == 'file']
        assert len(files) > 0
        for f in files:
            assert 'size' in f
            assert isinstance(f['size'], int)

    def test_tree_directory_has_children(self, mcp_adapter, temp_workspace):
        sub = temp_workspace['workspace'] / "subdir" / "nested.txt"
        sub.write_text("nested content")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".", max_depth=3)

        dirs = [n for n in result['tree'] if n['type'] == 'directory']
        subdir = [d for d in dirs if d['name'] == 'subdir']
        assert len(subdir) == 1
        assert 'children' in subdir[0]

    def test_tree_max_depth_zero(self, mcp_adapter, temp_workspace):
        """max_depth=0 returns only root level; dirs carry no children."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".", max_depth=0)

        assert result['status'] == 'success'
        dirs = [n for n in result['tree'] if n['type'] == 'directory']
        for d in dirs:
            assert 'children' not in d

    def test_tree_exclude_patterns(self, mcp_adapter, temp_workspace):
        """__pycache__ is in the default exclude list and should not appear."""
        (temp_workspace['workspace'] / "__pycache__").mkdir()
        (temp_workspace['workspace'] / "__pycache__" / "cache.pyc").write_bytes(b"\x00")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        names = [n['name'] for n in result['tree']]
        assert '__pycache__' not in names

    def test_tree_skips_venv_by_default(self, mcp_adapter, temp_workspace):
        """BL-128 AP-7: `.venv` joined the default exclusions on the MCP channel."""
        (temp_workspace['workspace'] / ".venv").mkdir()
        (temp_workspace['workspace'] / ".venv" / "pyvenv.cfg").write_text("x")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".")

        names = [n['name'] for n in result['tree']]
        assert '.venv' not in names

    def test_tree_custom_exclude_overrides_default(self, mcp_adapter, temp_workspace):
        """Custom exclude_patterns replaces defaults, not appends."""
        (temp_workspace['workspace'] / "__pycache__").mkdir()

        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(".", exclude_patterns=[])

        names = [n['name'] for n in result['tree']]
        assert '__pycache__' in names

    def test_tree_truncation(self, mcp_adapter, temp_workspace):
        """A capped tree records its entry_limit event."""
        for i in range(5):
            (temp_workspace['workspace'] / f"file_{i}.txt").write_text(f"content {i}")

        create_session(mcp_adapter)

        # file_ops.directory_tree called directly to exercise the max_entries
        # knob handle_tree doesn't expose. file_ops is stateless,
        # so resolve the boundary first and hand it the ResolvedPath.
        resolved = resolve_path(temp_workspace['workspace'], ".")
        result = mcp_adapter.file_ops.directory_tree(resolved, max_entries=2)

        assert [e['reason'] for e in result['reduction']['events']] == ['entry_limit']
        assert result['entry_count'] == 2

    @patch('time.sleep')
    def test_tree_session_required(self, mock_sleep, mcp_adapter):
        result = mcp_adapter.handle_tree(".")

        assert result['status'] == 'session_required'


class TestTreeReductionOverMcp:
    """BL-128 AP-2 seam parity: the D9 depth event reaches the MCP body."""

    def test_depth_event_reaches_the_mcp_body_unchanged(self, mcp_adapter, temp_workspace):
        (temp_workspace['workspace'] / "subdir" / "deep.txt").write_text("x")
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(max_depth=0)

        assert result['status'] == 'success'
        assert result['reduction'] == {"events": [{
            "stage": "tool", "reason": "depth_limit", "unit": "depth", "limit": 0,
        }]}

    def test_an_unreduced_tree_has_no_reduction_key(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_tree(max_depth=5)

        assert result['status'] == 'success'
        assert 'reduction' not in result
