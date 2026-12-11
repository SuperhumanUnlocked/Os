import pytest

from .conftest import create_session

pytestmark = pytest.mark.os_organism_proof("s1.mcp_projection.oracle")


@pytest.mark.os_organism_proof("cross.adapter_parity.oracle")
class TestMCPReads:
    """Read happy-paths: list/read_preview, limit enforcement, response shape."""

    @pytest.mark.tier_b
    def test_handle_list_with_session(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_list(".")

        assert result['status'] == 'success'
        assert 'files' in result
        assert 'directories' in result

    @pytest.mark.tier_b
    def test_handle_read_with_session(self, mcp_adapter):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_read("test.txt")

        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']
        assert 'Line 3' in result['content']

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
    def test_list_directories_no_size(self, mcp_adapter):
        """access_list directory entries carry no size field."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_list(".")

        assert result['status'] == 'success'
        for d in result['directories']:
            assert 'size' not in d


@pytest.mark.tier_b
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
