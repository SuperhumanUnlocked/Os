# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Delete Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_delete.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Delete tool tests: pending flow, file-not-found, directory rejection,
#   path traversal, zone deny, approved execution, rejection, hash capture.
# Version: "0.1.0"
# DocID: "c8d9e0f1a2b3456789012345678901c3"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

import json
import yaml
from pathlib import Path
from unittest.mock import patch, Mock

from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter

from .conftest import create_session


class TestMCPDelete:
    """Delete tool pending-flow and behavior tests."""

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_delete_existing_file_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        """Delete existing file creates pending_confirmation request"""
        target = temp_workspace['workspace'] / "to_delete.txt"
        target.write_text("doomed content", encoding='utf-8')

        result = mcp_adapter.handle_delete("to_delete.txt")

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        assert result['request_id'].startswith('req_')
        assert 'expires_in_minutes' in result
        assert result['path'] == 'to_delete.txt'
        assert result['target_pre_hash'].startswith('sha256:')

        # File still exists (not yet approved)
        assert target.exists()

        # Verify audit log
        lines = temp_workspace['audit_file'].read_text(encoding='utf-8').splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'delete'
        assert last_entry['result'] == 'pending'

    def test_delete_nonexistent_file_denied(self, mcp_adapter):
        """Delete non-existent file returns denied (from check_access gate)"""
        result = mcp_adapter.handle_delete("does_not_exist.txt")

        assert result['status'] == 'denied'
        assert 'file_not_found' in result['reason'].lower()

    def test_delete_directory_denied(self, mcp_adapter, temp_workspace):
        """Delete directory returns denied (from check_access gate)"""
        subdir = temp_workspace['workspace'] / "mydir"
        subdir.mkdir(exist_ok=True)

        result = mcp_adapter.handle_delete("mydir")

        assert result['status'] == 'denied'
        assert 'not_a_file' in result['reason'].lower()

    def test_delete_path_traversal_denied(self, mcp_adapter):
        """Path traversal attempt returns denied (R8: real MCP status)"""
        result = mcp_adapter.handle_delete("../etc/passwd")

        assert result['status'] == 'denied'
        assert ('boundary' in result['reason'].lower()
                or 'outside' in result['reason'].lower())

    def test_delete_zone_deny(self, temp_workspace):
        """Delete in denied zone returns denied"""
        # Create secrets zone with deny policy
        zones_config = {
            'zones': [
                {
                    'name': 'denied_zone',
                    'path_prefix': 'secrets/',
                    'priority': 100,
                    'policies': {
                        'external': {'read': 'deny', 'write': 'deny', 'append': 'deny'},
                        'local_remote': {'read': 'deny', 'write': 'deny', 'append': 'deny'}
                    }
                },
                {
                    'name': 'default',
                    'path_prefix': '',
                    'priority': 0,
                    'policies': {
                        'external': {'read': 'allow', 'write': 'require_confirmation', 'append': 'require_confirmation'},
                        'local_remote': {'read': 'allow', 'write': 'require_confirmation'}
                    }
                }
            ]
        }
        with open(temp_workspace['policies_dir'] / 'zones.yaml', 'w') as f:
            yaml.dump(zones_config, f)

        # Create target file in denied zone
        secrets_dir = temp_workspace['workspace'] / "secrets"
        secrets_dir.mkdir(exist_ok=True)
        (secrets_dir / "key.txt").write_text("secret", encoding='utf-8')

        audit_file = temp_workspace['workspace'] / "data" / "denied_delete_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir'])}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'external_1',
                    audit_log_path=audit_file,
                    mk_db_path=temp_workspace['governance_db'],
                )

        result = adapter.handle_delete("secrets/key.txt")

        assert result['status'] == 'denied'
        assert 'policy_deny' in result.get('reason', '').lower()

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_delete_approved_executes(self, mock_sleep, mcp_adapter, temp_workspace):
        """Approved delete returns executed status"""
        target = temp_workspace['workspace'] / "approved_delete.txt"
        target.write_text("delete me please", encoding='utf-8')

        # Mock poll to return executed immediately
        mcp_adapter._poll_for_write_approval = Mock(return_value={
            "status": "executed",
            "request_id": "req_mock",
            "message": "Write operation was approved and executed."
        })

        result = mcp_adapter.handle_delete("approved_delete.txt")

        assert result['status'] == 'executed'

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_delete_rejected_keeps_file(self, mock_sleep, mcp_adapter, temp_workspace):
        """Rejected delete keeps file on disk"""
        target = temp_workspace['workspace'] / "keep_me.txt"
        target.write_text("I should survive", encoding='utf-8')

        # Mock poll to return rejected
        mcp_adapter._poll_for_write_approval = Mock(return_value={
            "status": "rejected",
            "request_id": "req_mock",
            "reason": "Operator rejected"
        })

        result = mcp_adapter.handle_delete("keep_me.txt")

        assert result['status'] == 'rejected'
        assert target.exists(), "File should still exist after rejection"

    @patch('time.sleep')  # B1: prevent real polling delay
    def test_delete_target_pre_hash_and_content_none(self, mock_sleep, mcp_adapter, temp_workspace):
        """Delete captures target_pre_hash and passes content=None to create_request"""
        target = temp_workspace['workspace'] / "hash_test.txt"
        target.write_text("hash me", encoding='utf-8')

        requests_captured = []
        original_create = mcp_adapter.confirmation_hub.create_request

        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)

        mcp_adapter.confirmation_hub.create_request = capture_request

        result = mcp_adapter.handle_delete("hash_test.txt")

        assert len(requests_captured) == 1
        captured = requests_captured[0]
        assert captured['action'] == 'delete'
        assert captured['content'] is None
        assert captured['target_pre_hash'] is not None
        assert captured['target_pre_hash'].startswith('sha256:')
