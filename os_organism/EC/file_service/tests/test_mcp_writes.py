from unittest.mock import patch

import pytest

from os_organism.EC.file_service.adapters.mcp_adapter import MCPAdapter

# target_pre_hash is bare 64 lowercase hex since BL-084 AP-1 M0 unified the
# two hash spellings; the validator is the contract-bound one, not a re-typed
# format check here.
from os_organism.EC.file_service.file_ops import is_sha256_hex

pytestmark = [
    pytest.mark.os_organism_proof("s1.mcp_projection.oracle"),
    pytest.mark.os_organism_proof("m2.poll_projection.wiring"),
    pytest.mark.os_organism_proof("m2.routing.wiring"),
]


class TestMCPWrites:
    """Write/append pending vs auto flows, target_pre_hash capture, denied paths."""

    @patch('time.sleep')  # prevent real fast-path delay
    def test_access_write_external_client_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        """Pending write: no direct write; response carries the poll anchor + meta poll-contract."""
        result = mcp_adapter.handle_write("test_write.txt", "New Content")

        assert result['status'] == 'pending_confirmation'
        assert 'meta' in result
        assert result['meta']['request_id'].startswith('req_')

        meta = result['meta']
        assert meta['request_kind'] == 'write_operation'
        assert meta['poll_tool'] == 'access_poll'
        assert meta['retry_after_seconds'] > 0
        assert meta['expires_in_minutes'] > 0

    @patch('time.sleep')  # prevent real polling delay
    def test_access_write_admin_client_also_pending(self, mock_sleep, temp_workspace):
        """Even admin via MCP gets pending (no direct execution)."""
        with patch('os_organism.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            local_adapter = MCPAdapter(
                'internal_2',
                mk_db_path=temp_workspace['governance_db'],
                data_dir=temp_workspace['data_dir'],
            )

        result = local_adapter.handle_write("test_admin.txt", "Admin Content")

        assert result['status'] == 'pending_confirmation'
        assert result['meta']['request_id'].startswith('req_')

    @patch('time.sleep')  # prevent real polling delay
    def test_access_append_external_client_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        target_file = temp_workspace['workspace'] / "append_test.txt"
        target_file.write_text("Original Content", encoding='utf-8')

        result = mcp_adapter.handle_append("append_test.txt", "\nAppended Content")

        assert result['status'] == 'pending_confirmation'
        assert result['meta']['request_id'].startswith('req_')

    def test_access_append_nonexistent_file_denied(self, mcp_adapter, temp_workspace):
        result = mcp_adapter.handle_append("nonexistent.txt", "Content")

        assert result['status'] == 'denied'
        assert ('file_not_found' in result['reason'].lower()
                or 'non-existent' in result['reason'].lower()
                or 'not found' in result['reason'].lower())

    @patch('time.sleep')  # prevent real polling delay
    def test_target_pre_hash_calculated_for_write(self, mock_sleep, mcp_adapter, temp_workspace):
        """target_pre_hash is calculated when the target file exists."""
        target_file = temp_workspace['workspace'] / "existing.txt"
        target_file.write_text("Existing Content", encoding='utf-8')

        requests_captured = []
        original_create = mcp_adapter.confirmation_hub.create_request

        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)

        mcp_adapter.confirmation_hub.create_request = capture_request

        mcp_adapter.handle_write("existing.txt", "New Content")

        assert len(requests_captured) == 1
        assert 'target_pre_hash' in requests_captured[0]
        assert requests_captured[0]['target_pre_hash'] is not None
        assert is_sha256_hex(requests_captured[0]['target_pre_hash'])
