# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Write Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_writes.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Write tool tests: write/append pending flows, nonexistent file,
#   target_pre_hash, allowed-zone behavior.
# Version: "0.1.0"
# DocID: "a7b8c9d0e1f2345678901234567890a1"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

import json
from pathlib import Path
from unittest.mock import patch

from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter


class TestMCPWrites:
    """Write/append pending vs auto flows, target_pre_hash capture, denied paths."""

    @patch('time.sleep')  # prevent real fast-path delay
    def test_access_write_external_client_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        """Pending write surfaces the consumer-poll wire contract.

        BL-058 AP-6.1: pending_confirmation responses carry the polling
        anchor (request_id) plus the consumer-poll contract in `meta`
        (request_kind, retry_after_seconds, poll_tool) and the pending
        companion field expires_in_minutes.
        """
        result = mcp_adapter.handle_write("test_write.txt", "New Content")

        assert result['status'] == 'pending_confirmation'
        assert 'meta' in result
        assert result['meta']['request_id'].startswith('req_')

        # Consumer-poll contract.
        meta = result['meta']
        assert meta['request_kind'] == 'write_operation'
        assert meta['poll_tool'] == 'access_poll'
        assert meta['retry_after_seconds'] > 0
        assert meta['expires_in_minutes'] > 0

    @patch('time.sleep')  # prevent real polling delay
    def test_access_write_admin_client_also_pending(self, mock_sleep, temp_workspace):
        """Even admin via MCP gets pending (no direct execution)."""
        with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            local_adapter = MCPAdapter(
                'internal_2',
                mk_db_path=temp_workspace['governance_db'],
            )

        result = local_adapter.handle_write("test_admin.txt", "Admin Content")

        assert result['status'] == 'pending_confirmation'
        assert result['meta']['request_id'].startswith('req_')

    @patch('time.sleep')  # prevent real polling delay
    def test_access_write_allowed_zone_still_pending(self, mock_sleep, mcp_adapter):
        """Even in an allowed zone the write still goes through pending_confirmation."""
        result = mcp_adapter.handle_write("test_allowed.txt", "Content")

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

        result = mcp_adapter.handle_write("existing.txt", "New Content")

        assert len(requests_captured) == 1
        assert 'target_pre_hash' in requests_captured[0]
        assert requests_captured[0]['target_pre_hash'] is not None
        assert requests_captured[0]['target_pre_hash'].startswith('sha256:')
