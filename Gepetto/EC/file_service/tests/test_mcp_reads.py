# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Read Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_reads.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Read tool happy-path tests: list, read_preview, read_tail, read_range.
#   Response format, line limits.
# Version: "0.1.0"
# DocID: "f6a7b8c9d0e1234567890123456789f0"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
# ---

from .conftest import create_session


class TestMCPReads:
    """Read happy-paths: list/read_preview, limit enforcement, response shape."""

    def test_handle_list_with_session(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_list(".")

        assert result['status'] == 'success'
        assert 'files' in result
        assert 'directories' in result

    def test_handle_read_with_session(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read("test.txt")

        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']
        assert 'Line 3' in result['content']

    def test_handle_read_preview_with_session(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_preview("test.txt", lines=5)

        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']

    def test_limit_enforcement(self, mcp_adapter):
        """max_lines=10 caps an oversized request."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_preview("test.txt", lines=100)

        assert result['status'] == 'success'
        assert result['lines_returned'] <= 10

    def test_response_format(self, mcp_adapter):
        """Response carries the required fields; paths stay relative."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_preview("test.txt", lines=2)

        assert 'status' in result
        assert 'path' in result
        assert 'content' in result
        assert 'lines_returned' in result
        assert 'total_lines' in result
        assert 'truncated' not in result      # BL-128: legacy flag gone

        # Path should be relative (no absolute paths for external)
        assert not result['path'].startswith('D:')
        assert not result['path'].startswith('C:')

    def test_list_files_include_size(self, mcp_adapter, temp_workspace):
        """Size present on each file entry."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_list(".")

        assert result['status'] == 'success'
        file_entries = [f for f in result['files'] if f['name'] == 'test.txt']
        assert len(file_entries) == 1
        assert 'size' in file_entries[0]
        assert isinstance(file_entries[0]['size'], int)
        assert file_entries[0]['size'] > 0

    def test_list_directories_no_size(self, mcp_adapter):
        """access_list directory entries carry no size field."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_list(".")

        assert result['status'] == 'success'
        for d in result['directories']:
            assert 'size' not in d


class TestReadReductionOverMcp:
    """BL-128 AP-2 seam parity: a FileOpResult's `reduction` survives the
    router's to_dict normalization and the MCP projection."""

    def test_line_window_reaches_the_mcp_body_unchanged(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_preview("test.txt", lines=2)

        assert result['status'] == 'success'
        assert result['reduction'] == {"events": [{
            "stage": "tool", "reason": "line_window", "unit": "lines",
            "limit": 2, "delivered": 2, "available": 3,
        }]}

    def test_a_whole_read_has_no_reduction_key(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read_preview("test.txt", lines=100)

        assert result['status'] == 'success'
        assert 'reduction' not in result
