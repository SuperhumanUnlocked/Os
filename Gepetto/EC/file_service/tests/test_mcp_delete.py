# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Delete Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_delete.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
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

from unittest.mock import patch, Mock


class TestMCPDelete:
    """Delete tool: pending vs approved vs rejected flows, denied edges, hash capture."""

    @patch('time.sleep')  # prevent real fast-path delay
    def test_delete_existing_file_pending(self, mock_sleep, mcp_adapter, temp_workspace):
        """Existing file: pending_confirmation with consumer-poll wire contract.

        BL-058 AP-6.1: pending_confirmation responses carry the
        consumer-poll contract in `meta` (request_id, request_kind,
        retry_after_seconds, poll_tool) plus the pending companion fields
        (expires_in_minutes, target_pre_hash for delete). The file must
        remain untouched until an operator decision lands.
        """
        target = temp_workspace['workspace'] / "to_delete.txt"
        target.write_text("doomed content", encoding='utf-8')

        result = mcp_adapter.handle_delete("to_delete.txt")

        # Wire status + approval axis (AccessDecision-sourced).
        assert result['status'] == 'pending_confirmation'
        assert result['approval_mode'] == 'workflow'
        assert result['approval_outcome'] == 'pending'

        # Polling anchor.
        assert 'request_id' in result
        assert result['request_id'].startswith('req_')

        # Diagnostics (resolved_path canonical path; consumer already
        # knows its own input path).
        assert 'resolved_path' in result

        # Consumer-poll contract (BL-058 AP-6.1 wire fields).
        meta = result['meta']
        assert meta['request_id'] == result['request_id']
        assert meta['request_kind'] == 'write_operation'
        assert meta['retry_after_seconds'] > 0
        assert meta['poll_tool'] == 'access_poll'

        # Pending companion fields (expires_in_minutes for all pending
        # kinds; target_pre_hash only for delete).
        assert meta['expires_in_minutes'] > 0
        assert meta['target_pre_hash'].startswith('sha256:')

        # File still exists (not yet approved).
        assert target.exists()

    def test_delete_nonexistent_file_denied(self, mcp_adapter):
        """Non-existent file: denied at check_access gate (file_not_found)."""
        result = mcp_adapter.handle_delete("does_not_exist.txt")

        assert result['status'] == 'denied'
        assert 'file_not_found' in result['reason'].lower()

    def test_delete_directory_denied(self, mcp_adapter, temp_workspace):
        """Directory target: denied at check_access gate (not_a_file)."""
        subdir = temp_workspace['workspace'] / "mydir"
        subdir.mkdir(exist_ok=True)

        result = mcp_adapter.handle_delete("mydir")

        assert result['status'] == 'denied'
        assert 'not_a_file' in result['reason'].lower()

    def test_delete_path_traversal_denied(self, mcp_adapter):
        """Path traversal: denied with boundary/outside reason."""
        result = mcp_adapter.handle_delete("../etc/passwd")

        assert result['status'] == 'denied'
        assert ('boundary' in result['reason'].lower()
                or 'outside' in result['reason'].lower())

    @patch('time.sleep')  # prevent real fast-path delay
    def test_delete_approved_executes(self, mock_sleep, mcp_adapter, temp_workspace):
        """Fast-path poll resolves to executed: handler returns executed outcome.

        BL-058 AP-6.1: confirmation_hub.get_request is mocked so the
        router's `_route_poll_hub` sees a terminal executed state on
        the first fast-path iteration. The OperationResult mock carries
        details[client_id] so the router's anti-IDOR owner check passes.
        """
        from Gepetto.M2.flow.operation_result import OperationResult

        target = temp_workspace['workspace'] / "approved_delete.txt"
        target.write_text("delete me please", encoding='utf-8')

        # Replace get_request so route_poll observes a terminal executed
        # OperationResult on its first call. The real request_id issued
        # by create_request is not consulted here — the mock returns the
        # same OperationResult regardless.
        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value=OperationResult(
                operation="get",
                outcome="executed",
                request_id="req_mock_approved",
                current_status="executed",
                details={"client_id": "external_1"},
            )
        )

        result = mcp_adapter.handle_delete("approved_delete.txt")

        # Fast-path resolved transparently: consumer sees the terminal
        # OperationResult payload as the wire response.
        assert result['outcome'] == 'executed'

    @patch('time.sleep')  # prevent real fast-path delay
    def test_delete_rejected_keeps_file(self, mock_sleep, mcp_adapter, temp_workspace):
        """Fast-path poll resolves to rejected: handler returns rejected and
        the target file survives on disk (no hub-side execution).

        BL-058 AP-6.1: rejected outcome carries reason verbatim from the
        Hub's OperationResult. details[client_id] satisfies the router's
        anti-IDOR owner check.
        """
        from Gepetto.M2.flow.operation_result import OperationResult

        target = temp_workspace['workspace'] / "keep_me.txt"
        target.write_text("I should survive", encoding='utf-8')

        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value=OperationResult(
                operation="get",
                outcome="rejected",
                request_id="req_mock_rejected",
                current_status="rejected",
                reason="Operator rejected",
                details={"client_id": "external_1"},
            )
        )

        result = mcp_adapter.handle_delete("keep_me.txt")

        assert result['status'] == 'rejected'
        assert result['reason'] == 'Operator rejected'
        assert target.exists(), "File should still exist after rejection"

    @patch('time.sleep')  # prevent real polling delay
    def test_delete_target_pre_hash_and_content_none(self, mock_sleep, mcp_adapter, temp_workspace):
        """Delete request carries target_pre_hash and content=None into create_request."""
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
