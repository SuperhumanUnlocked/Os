# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Write Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_writes.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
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
    """Write/append tool pending-flow and behavior tests."""

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_external_client_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        """Test that access_write with external client creates pending request"""
        result = mcp_adapter.handle_write("test_write.txt", "New Content")

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        assert result['request_id'].startswith('req_')
        assert 'expires_in_minutes' in result

        # Verify audit log
        lines = temp_workspace['audit_file'].read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'write'
        assert last_entry['result'] == 'pending'

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_admin_client_also_pending(self, mock_sleep, temp_workspace):
        """Test that even admin via MCP gets pending (no direct execution!)"""
        audit_file = temp_workspace['workspace'] / "data" / "local_access_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir'])}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                local_adapter = MCPAdapter(
                    'internal_2',
                    audit_log_path=audit_file,
                    mk_db_path=temp_workspace['governance_db'],
                )

        result = local_adapter.handle_write("test_admin.txt", "Admin Content")

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_allowed_zone_still_pending(self, mock_sleep, mcp_adapter):
        """Write in allowed zone must still go through pending_confirmation"""
        result = mcp_adapter.handle_write("test_allowed.txt", "Content")

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_append_external_client_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        """Test that access_append with external client creates pending request"""
        target_file = temp_workspace['workspace'] / "append_test.txt"
        target_file.write_text("Original Content", encoding='utf-8')

        result = mcp_adapter.handle_append("append_test.txt", "\nAppended Content")

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result

        # Verify audit log
        lines = temp_workspace['audit_file'].read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'append'
        assert last_entry['result'] == 'pending'

    def test_access_append_nonexistent_file_denied(self, mcp_adapter, temp_workspace):
        """Test that append to non-existent file is denied"""
        result = mcp_adapter.handle_append("nonexistent.txt", "Content")

        assert result['status'] == 'denied'
        assert ('file_not_found' in result['reason'].lower()
                or 'non-existent' in result['reason'].lower()
                or 'not found' in result['reason'].lower())

        # Verify audit log
        lines = temp_workspace['audit_file'].read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'append'
        assert last_entry['result'] == 'denied'

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_target_pre_hash_calculated_for_write(self, mock_sleep, mcp_adapter, temp_workspace):
        """Test that target_pre_hash is calculated when file exists for write"""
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
