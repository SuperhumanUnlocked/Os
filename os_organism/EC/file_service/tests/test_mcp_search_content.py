from unittest.mock import patch

import pytest

from .conftest import create_session

pytestmark = pytest.mark.os_organism_proof("s1.file_io_search_resource_bounds.oracle")


class TestMCPSearchContent:
    """Grep semantics: matches, case-insensitivity, context, file pattern, binary skip, truncation, governance."""

    @pytest.mark.tier_b
    def test_search_basic_match(self, mcp_adapter, temp_workspace):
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

    @pytest.mark.tier_b
    def test_search_case_insensitive(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("line 1")

        assert result['match_count'] >= 1
        assert 'Line 1' in result['matches'][0]['line_content']

    @pytest.mark.tier_b
    def test_search_no_match(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("NONEXISTENT_STRING_xyz")

        assert result['status'] == 'success'
        assert result['match_count'] == 0
        assert result['matches'] == []

    @pytest.mark.tier_b
    def test_search_context_lines(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("Line 2", context_lines=1)

        m = result['matches'][0]
        assert len(m['context_before']) <= 1
        assert len(m['context_after']) <= 1

    @pytest.mark.tier_b
    def test_search_file_pattern(self, mcp_adapter, temp_workspace):
        (temp_workspace['workspace'] / "script.py").write_text("hello world\n")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("hello", file_pattern="*.py")

        assert result['match_count'] == 1
        assert result['matches'][0]['path'] == 'script.py'

    @pytest.mark.tier_b
    def test_search_file_pattern_is_case_insensitive(self, mcp_adapter, temp_workspace):
        """BL-128 D11 over the MCP seam: an upper-case pattern selects a
        mixed-case file, and the path comes back at its on-disk casing."""
        (temp_workspace['workspace'] / "Script.Py").write_text("hello world\n")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("HELLO", file_pattern="*.PY")

        assert result['match_count'] == 1
        assert result['matches'][0]['path'] == 'Script.Py'
        assert result['matches'][0]['line_content'] == 'hello world'

    @pytest.mark.tier_b
    def test_search_skips_binary(self, mcp_adapter, temp_workspace):
        """Files with null bytes are skipped."""
        (temp_workspace['workspace'] / "binary.dat").write_bytes(
            b"search_me\x00binary_data"
        )

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("search_me")

        binary_matches = [m for m in result['matches'] if 'binary.dat' in m['path']]
        assert len(binary_matches) == 0
        assert result['files_skipped'] >= 1

    @pytest.mark.tier_b
    def test_search_truncation(self, mcp_adapter, temp_workspace):
        """A cut search records its result_limit event."""
        content = "\n".join([f"match line {i}" for i in range(50)])
        (temp_workspace['workspace'] / "many.txt").write_text(content)

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("match", max_results=3)

        assert result['match_count'] == 3
        assert [e['reason'] for e in result['reduction']['events']] == ['result_limit']
        # BL-128 AP-2 seam parity: the producer's `reduction` crosses M2 and the
        # MCP projection unchanged, beside -- never inside or over -- the merged
        # status-body names.
        assert result['status'] == 'success'
        assert result['reduction'] == {"events": [{
            "stage": "tool", "reason": "result_limit", "unit": "matches",
            "limit": 3, "delivered": 3,
        }]}
        for merged in ("status", "signals", "meta", "reason", "failure_class")[1:]:
            assert merged not in result
            assert merged not in result['reduction']

    @pytest.mark.tier_b
    def test_search_enrichment_cut_projects(self, mcp_adapter, temp_workspace):
        """On a cut the enrichment fields project through the adapter:
        total_matches null (cost-aware), match_count unchanged; the cut itself
        is the result_limit event (BL-128 removed the duplicate flag)."""
        content = "\n".join([f"match line {i}" for i in range(50)])
        (temp_workspace['workspace'] / "many.txt").write_text(content)

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("match", max_results=3)

        assert result['match_count'] == 3
        assert 'reduction' in result
        assert result['total_matches'] is None
        assert result['total_matches_known'] is False

    @pytest.mark.tier_b
    def test_search_enrichment_exhausted_projects(self, mcp_adapter, temp_workspace):
        """When the search exhausts within the cap, total_matches is known
        for free and there is no reduction."""
        (temp_workspace['workspace'] / "few.txt").write_text(
            "alpha\nbeta alpha\ngamma\n"
        )

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("alpha", max_results=20)

        assert 'reduction' not in result
        assert result['total_matches'] == result['match_count']
        assert result['total_matches_known'] is True

    @pytest.mark.tier_b
    def test_search_subdirectory(self, mcp_adapter, temp_workspace):
        sub = temp_workspace['workspace'] / "subdir"
        (sub / "deep.txt").write_text("deep content\n")

        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("deep", path="subdir")

        assert result['match_count'] == 1
        assert 'subdir' in result['matches'][0]['path']

    @patch('time.sleep')
    def test_search_session_required(self, mock_sleep, mcp_adapter):
        result = mcp_adapter.handle_search_content("test")

        assert result['status'] == 'session_required'


@pytest.mark.tier_b
class TestSearchReductionOverMcp:
    """BL-128 AP-2 seam parity: the producer's `reduction` crosses M2 and the
    MCP projection unchanged, beside -- never inside or over -- the merged
    status-body names."""

    def test_an_unreduced_search_has_no_reduction_key(self, mcp_adapter, temp_workspace):
        (temp_workspace['workspace'] / "one.txt").write_text("match here\n")
        create_session(mcp_adapter)

        result = mcp_adapter.handle_search_content("match", max_results=10)

        assert result['status'] == 'success'
        assert 'reduction' not in result
