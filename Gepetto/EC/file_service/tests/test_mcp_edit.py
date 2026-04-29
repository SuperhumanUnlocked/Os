# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Edit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_edit.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for access_edit tool: dry_run preview, write flow, atomicity,
#   validation errors, size/binary guards, governance (session, zone deny,
#   path escape, pending_confirmation, target_pre_hash).
# Version: "0.1.0"
# DocID: "c9d0e1f2a3b4567890123456789012c3"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

import json
import yaml
from pathlib import Path
from unittest.mock import Mock, patch

from Gepetto.EC.file_service.access_service import AccessDecision
from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter
from Gepetto.EC.file_service.file_ops import EditOperation, EditValidationError

from .conftest import create_session


class TestEditDryRun:
    """dry_run=True: preview flow (read governance)."""

    def test_single_edit_dry_run_returns_preview(self, mcp_adapter, temp_workspace):
        """T1: Single edit dry_run returns preview with diff"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "edit_test.txt"
        target.write_text("Hello World\nLine 2\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "edit_test.txt",
            [{"old_text": "Hello World", "new_text": "Hello Gepetto"}],
            dry_run=True,
        )

        assert result['status'] == 'success'
        assert result['dry_run'] is True
        assert result['edits_preview'] == 1
        assert 'diff' in result
        assert '-Hello World' in result['diff']
        assert '+Hello Gepetto' in result['diff']

    def test_multiple_edits_dry_run(self, mcp_adapter, temp_workspace):
        """T2: Multiple edits in dry_run all reflected in diff"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "multi_edit.txt"
        target.write_text("AAA\nBBB\nCCC\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "multi_edit.txt",
            [
                {"old_text": "AAA", "new_text": "XXX"},
                {"old_text": "CCC", "new_text": "ZZZ"},
            ],
            dry_run=True,
        )

        assert result['status'] == 'success'
        assert result['edits_preview'] == 2
        assert '-AAA' in result['diff']
        assert '+XXX' in result['diff']
        assert '-CCC' in result['diff']
        assert '+ZZZ' in result['diff']

    @patch('time.sleep')
    def test_dry_run_no_session_returns_session_required(self, mock_sleep, mcp_adapter, temp_workspace):
        """T13: dry_run without session → session_required"""
        target = temp_workspace['workspace'] / "no_session.txt"
        target.write_text("content", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "no_session.txt",
            [{"old_text": "content", "new_text": "new"}],
            dry_run=True,
        )

        assert result['status'] == 'session_required'


class TestEditWriteFlow:
    """dry_run=False: write governance → pending_confirmation."""

    @patch('time.sleep')
    def test_single_edit_pending_confirmation(self, mock_sleep, mcp_adapter, temp_workspace):
        """T2b: Single edit (dry_run=False) → pending_confirmation"""
        target = temp_workspace['workspace'] / "write_edit.txt"
        target.write_text("Old Value\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "write_edit.txt",
            [{"old_text": "Old Value", "new_text": "New Value"}],
            dry_run=False,
        )

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        assert result['request_id'].startswith('req_')
        assert result['edits_applied'] == 1
        assert 'diff' in result

    @patch('time.sleep')
    def test_edit_pending_confirmation_audit(self, mock_sleep, mcp_adapter, temp_workspace):
        """T14: Edit pending flow writes correct audit entry"""
        target = temp_workspace['workspace'] / "audit_edit.txt"
        target.write_text("before\n", encoding='utf-8')

        mcp_adapter.handle_edit(
            "audit_edit.txt",
            [{"old_text": "before", "new_text": "after"}],
            dry_run=False,
        )

        lines = temp_workspace['audit_file'].read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['tool'] == 'access_edit'
        assert last_entry['action'] == 'edit'
        assert last_entry['result'] == 'pending'
        assert last_entry['dry_run'] is False

    @patch('time.sleep')
    def test_target_pre_hash_calculated_for_edit(self, mock_sleep, mcp_adapter, temp_workspace):
        """T16: target_pre_hash is calculated and passed to create_request"""
        target = temp_workspace['workspace'] / "hash_edit.txt"
        target.write_text("hash me\n", encoding='utf-8')

        requests_captured = []
        original_create = mcp_adapter.confirmation_hub.create_request

        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)

        mcp_adapter.confirmation_hub.create_request = capture_request

        mcp_adapter.handle_edit(
            "hash_edit.txt",
            [{"old_text": "hash me", "new_text": "hashed"}],
            dry_run=False,
        )

        assert len(requests_captured) == 1
        assert requests_captured[0]['target_pre_hash'] is not None
        assert requests_captured[0]['target_pre_hash'].startswith('sha256:')
        # Verify content_after is the edited content, not the original
        assert 'hashed' in requests_captured[0]['content']
        assert 'hash me' not in requests_captured[0]['content']


class TestEditContentIntegrity:
    """Content correctness and surrounding content preservation."""

    def test_edits_preserve_surrounding_content(self, mcp_adapter, temp_workspace):
        """T4: Edits only change targeted text, surrounding content unchanged"""
        create_session(mcp_adapter)
        original = "Line 1: keep\nLine 2: change_me\nLine 3: keep\n"
        target = temp_workspace['workspace'] / "preserve.txt"
        target.write_text(original, encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "preserve.txt",
            [{"old_text": "change_me", "new_text": "changed"}],
            dry_run=True,
        )

        assert result['status'] == 'success'
        # Verify via diff that only the targeted line changed
        assert '-Line 2: change_me' in result['diff']
        assert '+Line 2: changed' in result['diff']
        # Lines 1 and 3 should not appear in diff (unchanged)
        assert '-Line 1: keep' not in result['diff']
        assert '-Line 3: keep' not in result['diff']

    def test_multiple_edits_applied_atomically(self, mcp_adapter, temp_workspace):
        """T3: Multiple edits all applied in sequence"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "atomic.txt"
        target.write_text("first\nsecond\nthird\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "atomic.txt",
            [
                {"old_text": "first", "new_text": "1st"},
                {"old_text": "second", "new_text": "2nd"},
                {"old_text": "third", "new_text": "3rd"},
            ],
            dry_run=True,
        )

        assert result['status'] == 'success'
        assert result['edits_preview'] == 3
        assert '+1st' in result['diff']
        assert '+2nd' in result['diff']
        assert '+3rd' in result['diff']


class TestEditValidation:
    """Validation error cases."""

    def test_old_text_not_found(self, mcp_adapter, temp_workspace):
        """T5: old_text not in file → validation error"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "notfound.txt"
        target.write_text("actual content\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "notfound.txt",
            [{"old_text": "nonexistent text", "new_text": "replacement"}],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert result['error'] == 'edit_validation_failed'
        assert len(result['details']) == 1
        assert result['details'][0]['error'] == 'not_found'
        assert result['details'][0]['matches_found'] == 0

    def test_old_text_multiple_matches(self, mcp_adapter, temp_workspace):
        """T6: old_text with multiple matches → error with count"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "dupes.txt"
        target.write_text("word\nword\nword\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "dupes.txt",
            [{"old_text": "word", "new_text": "replaced"}],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert result['error'] == 'edit_validation_failed'
        assert len(result['details']) == 1
        assert result['details'][0]['error'] == 'multiple_matches'
        assert result['details'][0]['matches_found'] == 3

    def test_empty_edits_list(self, mcp_adapter, temp_workspace):
        """T7: Empty edits list → error"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_edit("test.txt", [], dry_run=True)

        assert result['status'] == 'error'

    def test_mixed_valid_invalid_edits_all_rejected(self, mcp_adapter, temp_workspace):
        """T8: Mixed valid/invalid edits → ALL rejected (atomicity)"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "mixed.txt"
        target.write_text("valid_target\nother_line\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "mixed.txt",
            [
                {"old_text": "valid_target", "new_text": "replaced"},  # valid
                {"old_text": "does_not_exist", "new_text": "nope"},    # invalid
            ],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert result['error'] == 'edit_validation_failed'
        # Only the invalid edit appears in details
        assert len(result['details']) == 1
        assert result['details'][0]['index'] == 1
        assert result['details'][0]['error'] == 'not_found'

    def test_edit_nonexistent_file(self, mcp_adapter, temp_workspace):
        """T9: Edit on non-existent file → denied (governance rejects before edit logic)"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_edit(
            "does_not_exist.txt",
            [{"old_text": "x", "new_text": "y"}],
            dry_run=True,
        )

        assert result['status'] == 'denied'
        assert 'not_found' in result.get('reason', '').lower() or 'not found' in result.get('reason', '').lower()

    def test_edit_file_over_1mb(self, mcp_adapter, temp_workspace):
        """T10: Edit on file > 1MB → error"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "large.txt"
        target.write_text("x" * (1_048_577), encoding='utf-8')  # 1MB + 1 byte

        result = mcp_adapter.handle_edit(
            "large.txt",
            [{"old_text": "x", "new_text": "y"}],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert 'too large' in result['message'].lower()

    def test_edit_binary_file(self, mcp_adapter, temp_workspace):
        """T11: Edit on binary file → error"""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "binary.bin"
        target.write_bytes(b"Some text\x00with null bytes")

        result = mcp_adapter.handle_edit(
            "binary.bin",
            [{"old_text": "Some text", "new_text": "replaced"}],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert 'binary' in result['message'].lower()


class TestEditGovernance:
    """Governance: path escape, zone deny, session, pending flow."""

    def test_edit_path_escape_denied(self, mcp_adapter, temp_workspace):
        """T12: Path escape → denied"""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_edit(
            "../../etc/passwd",
            [{"old_text": "root", "new_text": "hacked"}],
            dry_run=True,
        )

        assert result['status'] == 'denied'

    @patch('time.sleep')
    def test_edit_zone_deny(self, mock_sleep, temp_workspace):
        """T15: Edit in denied zone → denied"""
        # Create zone config with denied zone
        zones_config = {
            'zones': [
                {
                    'name': 'secrets',
                    'path_prefix': 'secrets/',
                    'priority': 100,
                    'policies': {
                        'external': {'read': 'deny', 'write': 'deny'},
                        'local_remote': {'read': 'deny', 'write': 'deny'}
                    }
                },
                {
                    'name': 'default',
                    'path_prefix': '',
                    'priority': 0,
                    'policies': {
                        'external': {
                            'read': 'allow',
                            'write': 'require_confirmation',
                            'append': 'require_confirmation'
                        },
                        'local_remote': {
                            'read': 'allow',
                            'write': 'require_confirmation'
                        }
                    }
                }
            ]
        }
        with open(temp_workspace['policies_dir'] / 'zones.yaml', 'w') as f:
            yaml.dump(zones_config, f)

        # Create the secrets directory and file
        secrets_dir = temp_workspace['workspace'] / "secrets"
        secrets_dir.mkdir()
        (secrets_dir / "password.txt").write_text("secret123\n", encoding='utf-8')

        audit_file = temp_workspace['workspace'] / "data" / "zone_edit_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir'])}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'external_1',
                    audit_log_path=audit_file,
                    mk_db_path=temp_workspace['governance_db'],
                )

        result = adapter.handle_edit(
            "secrets/password.txt",
            [{"old_text": "secret123", "new_text": "hacked"}],
            dry_run=False,
        )

        assert result['status'] == 'denied'

    @patch('time.sleep')
    def test_validation_error_does_not_create_pending_request(self, mock_sleep, mcp_adapter, temp_workspace):
        """Validation errors must NOT create a pending request"""
        target = temp_workspace['workspace'] / "no_pending.txt"
        target.write_text("content\n", encoding='utf-8')

        requests_captured = []
        original_create = mcp_adapter.confirmation_hub.create_request

        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)

        mcp_adapter.confirmation_hub.create_request = capture_request

        result = mcp_adapter.handle_edit(
            "no_pending.txt",
            [{"old_text": "nonexistent", "new_text": "replaced"}],
            dry_run=False,
        )

        assert result['status'] == 'error'
        assert result['error'] == 'edit_validation_failed'
        assert len(requests_captured) == 0  # No pending request created!
