# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Search Content Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_search_content.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for access_search_content tool: grep-like text search with
#   context lines, binary skip, file pattern, truncation, and governance.
# Version: "0.1.0"
# DocID: "e1f2a3b4c5d6789012345678901234e5"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

from unittest.mock import patch

from .conftest import create_session


class TestMCPSearchContent:
    """access_search_content tool tests."""

    def test_search_basic_match(self, mcp_adapter, temp_workspace):
        """Search finds text in file and returns match with context"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("Line 2")

        assert result['status'] == 'success'
        assert result['match_count'] >= 1
        m = result['matches'][0]
        assert m['path'] == 'test.txt'
        assert m['line_number'] == 2
        assert 'Line 2' in m['line_content']
        assert isinstance(m['context_before'], list)
        assert isinstance(m['context_after'], list)

    def test_search_case_insensitive(self, mcp_adapter, temp_workspace):
        """Search is case-insensitive"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("line 1")

        assert result['match_count'] >= 1
        assert 'Line 1' in result['matches'][0]['line_content']

    def test_search_no_match(self, mcp_adapter, temp_workspace):
        """Search with no matches returns empty results"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("NONEXISTENT_STRING_xyz")

        assert result['status'] == 'success'
        assert result['match_count'] == 0
        assert result['matches'] == []

    def test_search_context_lines(self, mcp_adapter, temp_workspace):
        """Context lines are returned around match"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("Line 2", context_lines=1)

        m = result['matches'][0]
        assert len(m['context_before']) <= 1
        assert len(m['context_after']) <= 1

    def test_search_file_pattern(self, mcp_adapter, temp_workspace):
        """File pattern filters which files are searched"""
        # Create a .py file with searchable content
        (temp_workspace['workspace'] / "script.py").write_text("hello world\n")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("hello", file_pattern="*.py")

        assert result['match_count'] == 1
        assert result['matches'][0]['path'] == 'script.py'

    def test_search_skips_binary(self, mcp_adapter, temp_workspace):
        """Binary files (containing null bytes) are skipped"""
        (temp_workspace['workspace'] / "binary.dat").write_bytes(
            b"search_me\x00binary_data"
        )

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("search_me")

        # binary.dat should be skipped, no match from it
        binary_matches = [m for m in result['matches'] if 'binary.dat' in m['path']]
        assert len(binary_matches) == 0
        assert result['files_skipped'] >= 1

    def test_search_truncation(self, mcp_adapter, temp_workspace):
        """max_results limits output and sets truncated flag"""
        # Create file with many matching lines
        content = "\n".join([f"match line {i}" for i in range(50)])
        (temp_workspace['workspace'] / "many.txt").write_text(content)

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("match", max_results=3)

        assert result['match_count'] == 3
        assert result['truncated'] is True

    def test_search_subdirectory(self, mcp_adapter, temp_workspace):
        """Search in specific subdirectory only"""
        sub = temp_workspace['workspace'] / "subdir"
        (sub / "deep.txt").write_text("deep content\n")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("deep", path="subdir")

        assert result['match_count'] == 1
        assert 'subdir' in result['matches'][0]['path']

    @patch('time.sleep')
    def test_search_session_required(self, mock_sleep, mcp_adapter):
        """Search without session returns session_required"""
        result = mcp_adapter.handle_search_content("test")

        assert result['status'] == 'session_required'

    def test_search_path_escape(self, mcp_adapter):
        """Search with path escape is denied"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("test", path="../../etc")

        assert result['status'] == 'denied'
