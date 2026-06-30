# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Read Multi Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_read_multi.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Tests for access_read_multi tool: batch-read with partial results,
#   session enforcement, and per-file error handling.
# Version: "0.1.0"
# DocID: "d0e1f2a3b4c5678901234567890123d4"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

from unittest.mock import patch

from .conftest import create_session


class TestMCPReadMulti:
    """Batch read: aggregated success counts, per-file errors, line limit, empty/session/path-escape edges."""

    def test_read_multi_basic(self, mcp_adapter, temp_workspace):
        (temp_workspace['workspace'] / "second.txt").write_text("Alpha\nBeta\n")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_multi(["test.txt", "second.txt"])

        assert result['status'] == 'success'
        assert result['total_requested'] == 2
        assert result['total_success'] == 2
        assert len(result['results']) == 2

        r0 = result['results'][0]
        assert r0['path'] == 'test.txt'
        assert r0['status'] == 'success'
        assert 'Line 1' in r0['content']

        r1 = result['results'][1]
        assert r1['path'] == 'second.txt'
        assert r1['status'] == 'success'
        assert 'Alpha' in r1['content']

    def test_read_multi_partial_error(self, mcp_adapter, temp_workspace):
        """Missing file produces a per-file error; sibling reads still succeed."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_multi(["test.txt", "nonexistent.txt"])

        assert result['total_requested'] == 2
        assert result['total_success'] == 1

        success = [r for r in result['results'] if r['status'] == 'success']
        errors = [r for r in result['results'] if r['status'] != 'success']

        assert len(success) == 1
        assert success[0]['path'] == 'test.txt'
        assert len(errors) == 1
        assert errors[0]['path'] == 'nonexistent.txt'
        assert errors[0]['failure_class'] == 'file_not_found'
        assert errors[0]['reason'] == 'file_not_found'
        # AP-7: resolved_path is audit-only, suppressed on the default body.
        assert 'resolved_path' not in errors[0]

    def test_read_multi_lines_limit(self, mcp_adapter, temp_workspace):
        """lines parameter caps returned content per file."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_multi(["test.txt"], lines=1)

        assert result['total_success'] == 1
        r = result['results'][0]
        assert r['lines_returned'] == 1

    def test_read_multi_empty_list(self, mcp_adapter):
        """Empty paths list is rejected by the per-call paths bound (PATHS_LEN
        lower bound is 1), symmetric with the HTTP ReadMultiRequest min_length.
        Rejection happens at the adapter boundary, before any routing.
        """
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_multi([])

        assert result['status'] == 'error'
        assert 'paths' in result['message']

    @patch('time.sleep')
    def test_read_multi_session_required(self, mock_sleep, mcp_adapter):
        """Without session, every file in the batch yields session_required."""
        result = mcp_adapter.handle_read_multi(["test.txt"])

        assert result['total_requested'] == 1
        assert result['total_success'] == 0
        assert result['results'][0]['status'] == 'session_required'

    def test_read_multi_path_escape(self, mcp_adapter, temp_workspace):
        """Path escape is denied per-file; sibling reads still succeed."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_multi(["test.txt", "../../etc/passwd"])

        assert result['total_success'] == 1
        escape_result = [r for r in result['results'] if r['path'] == '../../etc/passwd']
        assert len(escape_result) == 1
        assert escape_result[0]['status'] == 'denied'
        assert escape_result[0]['failure_class'] == 'workspace_boundary_violation'
        assert escape_result[0]['reason'].startswith('workspace_boundary_violation:')
