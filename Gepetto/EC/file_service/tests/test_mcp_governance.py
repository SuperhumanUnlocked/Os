# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Governance Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_governance.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Governance tests: adapter init, session enforcement, path escape,
#   JIT config freshness, write auto-approve, polling T1-T10,
#   session-request deny grace, response diagnostics.
# Version: "0.1.0"
# DocID: "b8c9d0e1f2a3456789012345678901b2"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

import json
import yaml
import inspect
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from Gepetto.EC.file_service.access_service import AccessDecision
from Gepetto.M2.flow.operation_result import OperationResult
from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter
from Gepetto.EC.file_service.file_ops import ClientLimits
from Gepetto.MK.governance.tooling import GovernanceTooling

from .conftest import create_session


class TestMCPGovernanceInit:
    """Adapter initialization and basic enforcement."""

    def test_adapter_initialization(self, mcp_adapter):
        """Adapter should initialize with valid client_id"""
        assert mcp_adapter.client_id == 'external_1'
        assert mcp_adapter.client_type == 'external'
        assert isinstance(mcp_adapter.client_limits, ClientLimits)

    def test_adapter_has_operation_router(self, mcp_adapter):
        """BL-058 AP-4.2: adapter constructs OperationRouter wired to
        access_service, file_ops, and confirmation_hub."""
        from Gepetto.M2.flow.operation_router import OperationRouter
        assert isinstance(mcp_adapter.router, OperationRouter)
        # Verify all three deps point at the adapter's component cache.
        # Router stores them under _-prefixed names per public-API
        # discipline; this test reaches in deliberately to guard the
        # wiring contract.
        assert mcp_adapter.router._access_service is mcp_adapter.access_service
        assert mcp_adapter.router._file_ops is mcp_adapter.file_ops
        assert mcp_adapter.router._confirmation_hub is mcp_adapter.confirmation_hub

    def test_router_rebuilt_on_config_reload(self, mcp_adapter):
        """BL-058 AP-4.2 / Z6: when _ensure_config_freshness detects a
        config change and reload_config replaces file_ops with a new
        instance, the router must be rebuilt so it no longer holds the
        stale file_ops reference."""
        old_router = mcp_adapter.router
        old_file_ops = mcp_adapter.file_ops

        # Force the freshness check to trigger by invalidating the
        # cached signature; the actual yaml mtime/size does not need to
        # change for this test — the divergence is what matters.
        mcp_adapter._last_config_sig = (0.0, -1)
        mcp_adapter._ensure_config_freshness()

        # reload_config re-instantiates file_ops (verified against
        # access_service.reload_config Z582), so adapter.file_ops must
        # have moved to a new object and the router must point at the
        # new one.
        assert mcp_adapter.file_ops is not old_file_ops
        assert mcp_adapter.router is not old_router
        assert mcp_adapter.router._file_ops is mcp_adapter.file_ops


class TestMCPSessionEnforcement:
    """Session gate enforcement for external clients."""

    @patch('time.sleep')
    def test_session_enforcement_list_no_session(self, mock_sleep, mcp_adapter):
        """External client without session gets session_required via handle_list"""
        result = mcp_adapter.handle_list(".")
        assert result['status'] == 'session_required'
        assert 'meta' in result

    def test_session_enforcement_read_preview_with_session(self, mcp_adapter):
        """External client with active session can use handle_read_preview"""
        create_session(mcp_adapter)
        result = mcp_adapter.handle_read_preview("test.txt", lines=5)
        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']

    @patch('time.sleep')
    def test_handle_list_no_session(self, mock_sleep, mcp_adapter):
        """List without session should return session_required"""
        result = mcp_adapter.handle_list(".")
        assert result['status'] == 'session_required'
        assert 'meta' in result

    @patch('time.sleep')
    def test_handle_read_preview_no_session(self, mock_sleep, mcp_adapter):
        """Read without session should return session_required"""
        result = mcp_adapter.handle_read_preview("test.txt", lines=5)
        assert result['status'] == 'session_required'


class TestMCPJITReload:
    """JIT config freshness tests (Phase 2.10d)."""

    def test_jit_reload_on_workspace_root_change(self, mcp_adapter, temp_workspace):
        """Config change in service.yaml triggers reload on next tool call"""
        create_session(mcp_adapter)

        original_root = str(mcp_adapter.access_service.workspace_root)
        assert original_root == str(temp_workspace['workspace'])

        new_workspace = temp_workspace['workspace'].parent / "new_root"
        new_workspace.mkdir()
        (new_workspace / "marker.txt").write_text("I am new root")

        service_yaml = temp_workspace['config_dir'] / "service.yaml"
        with open(service_yaml, 'r') as f:
            config = yaml.safe_load(f)
        config['workspace']['root'] = str(new_workspace)
        with open(service_yaml, 'w') as f:
            yaml.dump(config, f)

        result = mcp_adapter.handle_list(".")

        assert str(mcp_adapter.access_service.workspace_root) == str(new_workspace)
        assert str(mcp_adapter.file_ops.workspace_root) == str(new_workspace)

    def test_jit_no_reload_when_config_unchanged(self, mcp_adapter):
        """No reload triggered when service.yaml has not changed"""
        initial_sig = mcp_adapter._last_config_sig
        mcp_adapter._ensure_config_freshness()
        assert mcp_adapter._last_config_sig == initial_sig

    def test_jit_fail_open_on_bad_config(self, mcp_adapter, temp_workspace):
        """Bad config file should not crash adapter (fail-open)"""
        service_yaml = temp_workspace['config_dir'] / "service.yaml"
        service_yaml.write_text("{{{{ invalid yaml !@#$", encoding='utf-8')

        old_root = str(mcp_adapter.access_service.workspace_root)
        mcp_adapter._ensure_config_freshness()
        assert str(mcp_adapter.access_service.workspace_root) == old_root

    def test_all_handlers_call_ensure_config_freshness(self, mcp_adapter):
        """Every handle_* method must call _ensure_config_freshness as first action."""
        handler_methods = [
            name for name in dir(mcp_adapter)
            if name.startswith('handle_') and callable(getattr(mcp_adapter, name))
        ]

        assert len(handler_methods) >= 6, (
            f"Expected at least 6 handle_* methods, found {len(handler_methods)}: {handler_methods}"
        )

        for method_name in handler_methods:
            method = getattr(mcp_adapter, method_name)
            source = inspect.getsource(method)
            assert '_ensure_config_freshness()' in source, (
                f"{method_name} does not call _ensure_config_freshness()! "
                f"All handlers must check config freshness before execution."
            )


class TestMCPWriteAutoApprove:
    """MCP Write auto-approve respects client settings (INV-4)."""

    def test_write_auto_approved_executes_directly(self, mcp_adapter, temp_workspace):
        """write_auto_approve=True → write executes directly, no pending request."""
        create_session(mcp_adapter)
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test"
        )

        result = mcp_adapter.handle_write("auto_write.txt", "Auto-approved content")

        assert result['status'] == 'success'
        assert result['bytes_written'] > 0
        assert (temp_workspace['workspace'] / "auto_write.txt").read_text() == "Auto-approved content"

    def test_append_auto_approved_executes_directly(self, mcp_adapter, temp_workspace):
        """write_auto_approve=True → append executes directly."""
        create_session(mcp_adapter)
        (temp_workspace['workspace'] / "append_auto.txt").write_text("Original", encoding='utf-8')
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test"
        )

        result = mcp_adapter.handle_append("append_auto.txt", "\nAppended")

        assert result['status'] == 'success'
        content = (temp_workspace['workspace'] / "append_auto.txt").read_text()
        assert "Original" in content
        assert "Appended" in content

    def test_edit_auto_approved_executes_directly(self, mcp_adapter, temp_workspace):
        """write_auto_approve=True → edit (dry_run=False) writes directly."""
        create_session(mcp_adapter)
        (temp_workspace['workspace'] / "edit_auto.txt").write_text("Old Value\n", encoding='utf-8')
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test"
        )

        result = mcp_adapter.handle_edit(
            "edit_auto.txt",
            [{"old_text": "Old Value", "new_text": "New Value"}],
            dry_run=False,
        )

        assert result['status'] == 'success'
        assert result['edits_applied'] == 1
        content = (temp_workspace['workspace'] / "edit_auto.txt").read_text()
        assert "New Value" in content
        assert "Old Value" not in content

    def test_delete_auto_approved_executes_directly(self, mcp_adapter, temp_workspace):
        """write_auto_approve=True → delete executes directly."""
        target = temp_workspace['workspace'] / "delete_auto.txt"
        target.write_text("Delete me", encoding='utf-8')
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test"
        )

        result = mcp_adapter.handle_delete("delete_auto.txt")

        assert result['status'] == 'success'
        assert result['bytes_deleted'] > 0
        assert not target.exists()

    @patch('time.sleep')
    def test_write_pending_still_works(self, mock_sleep, mcp_adapter, temp_workspace):
        """write_auto_approve=False → pending path unchanged (regression)."""
        create_session(mcp_adapter)
        # Default is write_auto_approve=False for external_1

        result = mcp_adapter.handle_write("pending_write.txt", "Pending content")

        assert result['status'] in ('pending_confirmation', 'executed', 'rejected')
        # File should NOT exist yet (unless polled and approved)
        if result['status'] == 'pending_confirmation':
            assert not (temp_workspace['workspace'] / "pending_write.txt").exists()

    def test_write_auto_approve_persists_immediately(self, mcp_adapter, temp_workspace):
        """Auto-approved write executes directly (no pending)."""
        create_session(mcp_adapter)
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test"
        )

        result = mcp_adapter.handle_write("audit_auto.txt", "Audit test")

        assert result['status'] == 'success'


class TestMCPPolling:
    """Approval polling tests — T1 through T10."""

    @patch('time.sleep')
    def test_session_poll_approved(self, mock_sleep, mcp_adapter):
        """T1: Session approved within polling timeout returns file content"""
        create_session(mcp_adapter)

        call_count = [0]
        original_check = mcp_adapter.access_service.check_access

        def mock_check_access(client_id, action, path):
            call_count[0] += 1
            if call_count[0] <= 2:
                return AccessDecision(
                    status="session_required",
                    client_id=client_id,
                    client_type="external",
                    action=action,
                    path=path,
                    reason="no_active_session",
                    meta={"request_created": True}
                )
            return original_check(client_id, action, path)

        mcp_adapter.access_service.check_access = mock_check_access

        result = mcp_adapter.handle_read_preview("test.txt")

        assert result['status'] == 'success'
        assert 'content' in result
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(3)

    @patch('time.sleep')
    def test_session_poll_timeout(self, mock_sleep, mcp_adapter):
        """T2: Session not approved within timeout returns session_required"""
        mcp_adapter.access_service.check_access = Mock(
            return_value=AccessDecision(
                status="session_required",
                client_id="external_1",
                client_type="external",
                action="read_preview",
                path="test.txt",
                reason="no_active_session",
                meta={"request_created": True}
            )
        )

        result = mcp_adapter.handle_read_preview("test.txt")

        assert result['status'] == 'session_required'
        expected_polls = mcp_adapter.SESSION_POLL_MAX // mcp_adapter.SESSION_POLL_INTERVAL
        assert mock_sleep.call_count == expected_polls

    @patch('time.sleep')
    def test_session_poll_denied_during_poll(self, mock_sleep, mcp_adapter):
        """T3: Session check returns denied during poll (not infinite loop)"""
        call_count = [0]

        def mock_check_access(client_id, action, path):
            call_count[0] += 1
            if call_count[0] <= 1:
                return AccessDecision(
                    status="session_required",
                    client_id=client_id,
                    client_type="external",
                    action=action,
                    path=path,
                    reason="no_active_session",
                    meta={"request_created": True}
                )
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type="external",
                action=action,
                path=path,
                reason="policy_deny"
            )

        mcp_adapter.access_service.check_access = mock_check_access

        result = mcp_adapter.handle_read_preview("test.txt")

        assert result['status'] == 'denied'
        assert mock_sleep.call_count == 1

    @patch('time.sleep')
    def test_write_poll_approved(self, mock_sleep, mcp_adapter):
        """T4: Write approved during polling returns executed"""
        poll_count = [0]

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return OperationResult(
                    operation="get", outcome="executed", request_id=request_id,
                    current_status="executed",
                )
            return OperationResult(
                operation="get", outcome="pending", request_id=request_id,
                current_status="pending",
            )

        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_poll.txt", "Content")

        assert result['outcome'] == 'executed'
        assert 'request_id' in result
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(5)

    @patch('time.sleep')
    def test_write_poll_rejected(self, mock_sleep, mcp_adapter):
        """T5: Write rejected during polling returns rejected with reason"""
        poll_count = [0]

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return OperationResult(
                    operation="get", outcome="rejected", request_id=request_id,
                    current_status="rejected", reason="manually_rejected",
                )
            return OperationResult(
                operation="get", outcome="pending", request_id=request_id,
                current_status="pending",
            )

        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_reject.txt", "Content")

        assert result['outcome'] == 'rejected'
        assert result['reason'] == 'manually_rejected'

    @patch('time.sleep')
    def test_write_poll_timeout(self, mock_sleep, mcp_adapter):
        """T6: Write not approved within timeout returns pending_confirmation"""
        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value=OperationResult(
                operation="get", outcome="pending", request_id="req-timeout",
                current_status="pending",
            )
        )

        result = mcp_adapter.handle_write("test_timeout.txt", "Content")

        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        expected_polls = mcp_adapter.WRITE_POLL_MAX // mcp_adapter.WRITE_POLL_INTERVAL
        assert mock_sleep.call_count == expected_polls

    @patch('time.sleep')
    def test_write_poll_expired(self, mock_sleep, mcp_adapter):
        """T7: Write request expired during polling returns expired"""
        poll_count = [0]

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return OperationResult(
                    operation="get", outcome="expired", request_id=request_id,
                    current_status="expired",
                )
            return OperationResult(
                operation="get", outcome="pending", request_id=request_id,
                current_status="pending",
            )

        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_expired.txt", "Content")

        assert result['outcome'] == 'expired'

    @patch('time.sleep')
    def test_no_polling_on_denied(self, mock_sleep, mcp_adapter):
        """T8: Denied read does NOT trigger polling (DR-1)"""
        mcp_adapter.access_service.check_access = Mock(
            return_value=AccessDecision(
                status="denied",
                client_id="external_1",
                client_type="external",
                action="read_preview",
                path="test.txt",
                reason="policy_deny"
            )
        )

        result = mcp_adapter.handle_read_preview("test.txt")

        assert result['status'] == 'denied'
        mock_sleep.assert_not_called()

    @patch('time.sleep')
    def test_append_poll_approved(self, mock_sleep, mcp_adapter, temp_workspace):
        """T9: Append approved during polling returns executed"""
        (temp_workspace['workspace'] / "append_poll.txt").write_text(
            "Original", encoding='utf-8'
        )

        poll_count = [0]

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return OperationResult(
                    operation="get", outcome="executed", request_id=request_id,
                    current_status="executed",
                )
            return OperationResult(
                operation="get", outcome="pending", request_id=request_id,
                current_status="pending",
            )

        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_append("append_poll.txt", "\nAppended")

        assert result['outcome'] == 'executed'
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(5)

    @patch('time.sleep')
    def test_write_poll_execution_failed(self, mock_sleep, mcp_adapter):
        """T10: Write execution_failed during polling returns terminal state.

        BL-05Y AP-2b: terminal state is now reported as 'failed' (BL-05X TQ-3
        ordering). The MCP adapter propagates current_status as-is, so the
        outer assertion now expects 'failed', not legacy 'execution_failed'.
        """
        poll_count = [0]

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return OperationResult(
                    operation="get", outcome="failed", request_id=request_id,
                    current_status="failed", failure_class="domain",
                )
            return OperationResult(
                operation="get", outcome="pending", request_id=request_id,
                current_status="pending",
            )

        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_fail.txt", "Content")

        assert result['outcome'] == 'failed'

    @patch('time.sleep')
    def test_write_poll_not_found_terminates_immediately(self, mock_sleep, mcp_adapter):
        """BL-05Y AP-3: not_found is Adapter-terminal for polling.

        Under atomic SQLite (post-BL-05X) a request that returns not_found
        cannot later "reappear". The MCP adapter therefore treats not_found
        as a polling abort condition — even though OperationResult.is_terminal()
        is False for not_found (no DB state at all). This test pins that
        design decision: removing the `or result.outcome == "not_found"`
        guard in _poll_for_write_approval would cause the loop to run to
        WRITE_POLL_MAX before returning, wasting client wall-clock time on
        information that was already known after the first poll.
        """
        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value=OperationResult(
                operation="get", outcome="not_found", request_id="req-missing",
            )
        )

        result = mcp_adapter.handle_write("test_missing.txt", "Content")

        assert result['outcome'] == 'not_found'
        # Exactly one poll iteration — not_found terminates immediately, no
        # second sleep occurs.
        assert mock_sleep.call_count == 1


class TestSessionRequestDenyGrace:
    """Grace-window enforcement after a session_request was denied.
    
    Regression coverage for F2: prior to the fix, a denied session request
    was silently reset to pending on the next check_access poll, producing
    a deny -> re-pend infinite loop. AccessService.check_access now respects
    a SESSION_REQUEST_DENY_GRACE_SECONDS window during which it returns
    denied/session_request_recently_denied; after the window the stale
    denied row is cleared and a fresh pending request is created.
    """

    def test_check_access_denies_during_grace_window(self, mcp_adapter):
        """Within the grace window after a denial, check_access returns
        denied with reason 'session_request_recently_denied' and does NOT
        create a new pending request.
        """
        store = mcp_adapter.access_service.session_request_store
        
        # Establish a denied state
        store.upsert(client_id="external_1", source_ip="unknown")
        assert store.deny("external_1") is True
        assert store.count() == 0  # no pending
        
        # check_access during grace window
        decision = mcp_adapter.access_service.check_access(
            "external_1", "read_preview", "test.txt"
        )
        
        assert decision.status == "denied"
        assert decision.reason == "session_request_recently_denied"
        assert "denied_at" in decision.meta
        assert "grace_seconds" in decision.meta
        assert "retry_after_seconds" in decision.meta
        
        # Crucially: NO new pending request was created
        assert store.count() == 0

    def test_check_access_creates_new_pending_after_grace_expires(self, mcp_adapter):
        """Once the grace window has elapsed, the stale denied row is
        cleared and a fresh pending session_request is created.
        """
        from Gepetto.EC.file_service import access_service as access_service_module
        
        store = mcp_adapter.access_service.session_request_store
        
        # Establish a denied state
        store.upsert(client_id="external_1", source_ip="unknown")
        assert store.deny("external_1") is True
        
        # Simulate elapsed grace by patching the grace constant to 0
        with patch.object(
            access_service_module,
            "SESSION_REQUEST_DENY_GRACE_SECONDS",
            0
        ):
            decision = mcp_adapter.access_service.check_access(
                "external_1", "read_preview", "test.txt"
            )
        
        # New pending request was created
        assert decision.status == "session_required"
        assert store.count() == 1
        
        # The pending row is fresh (status='pending', not the stale denied row)
        pending = store.get("external_1")
        assert pending is not None
        assert pending.status == "pending"

    def test_check_access_unaffected_when_no_prior_denial(self, mcp_adapter):
        """Regression: with no prior denial, check_access creates a pending
        session_request as before. The grace logic is invisible on the
        normal path.
        """
        store = mcp_adapter.access_service.session_request_store
        
        assert store.count() == 0
        assert store.get_latest_denial("external_1") is None
        
        decision = mcp_adapter.access_service.check_access(
            "external_1", "read_preview", "test.txt"
        )
        
        assert decision.status == "session_required"
        assert store.count() == 1


# ============================================
# TestMCPResponseDiagnostics
# MCP tool responses carry the 6 diagnostic fields
# (client_id, resolved_path, client_workspace_root,
# requested_path_kind, approval_mode, approval_outcome) symmetrically
# with the HTTP success path (decision_to_http + diagnostics_dict).
# ============================================


class TestMCPResponseDiagnostics:
    """Verify MCP tool responses carry the diagnostic fields.
    
    Two representative paths are exercised:
      - Auto-approved read (mode=auto, outcome=approved) — built
        directly by the read handler via _response_with_diagnostics.
      - Workflow write polled to executed (mode=workflow,
        outcome=approved via override) — built by
        _poll_for_write_approval. confirmation_hub.get_request is
        patched so the real polling method runs and emits the override.
    """

    @patch('time.sleep')
    def test_mcp_response_includes_mode_outcome_auto(
        self, mock_sleep, temp_workspace
    ):
        """Auto-approved read: response carries mode=auto, outcome=approved
        plus the resolver diagnostic fields.
        
        Uses internal_2 (read_auto_approve=True, write_auto_approve=False)
        per the canonical fixture in conftest.make_test_governance_db.
        """
        env_patch = {
            'ACCESS_CLIENT_ID': 'internal_2',
            'GEPETTO_WORKSPACE_ROOT': str(temp_workspace['workspace']),
        }
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'internal_2',
                    mk_db_path=temp_workspace['governance_db'],
                )
        
        result = adapter.handle_read_preview("test.txt", lines=5)
        
        assert result['status'] == 'success'
        # Approval-axis fields (F1, AccessDecision is single source of truth).
        assert result['approval_mode'] == 'auto'
        assert result['approval_outcome'] == 'approved'
        # Identity field (mandatory on AccessDecision).
        assert result['client_id'] == 'internal_2'
        # Resolver diagnostic fields (F6/F7).
        assert 'resolved_path' in result
        assert 'test.txt' in result['resolved_path']
        assert result['client_workspace_root'] == str(temp_workspace['workspace'])
        assert result['requested_path_kind'] == 'relative'

    @patch('time.sleep')
    def test_mcp_response_includes_mode_outcome_workflow_executed(
        self, mock_sleep, mcp_adapter
    ):
        """Pending write that polls to executed: response carries
        mode=workflow, outcome=approved (override applied by
        _poll_for_write_approval) plus diagnostic fields propagated from
        the original pending_confirmation AccessDecision.
        
        confirmation_hub.get_request is patched directly so the real
        polling method runs and emits the override via the helper.
        Mocking _poll_for_write_approval would bypass exactly the code
        under test.
        
        Uses external_1 (write_auto_approve=False) from the standard
        mcp_adapter fixture.
        """
        # Patch confirmation_hub.get_request so the real polling loop
        # observes 'executed' on its first iteration.
        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value=OperationResult(
                operation="get", outcome="executed", request_id="req-workflow",
                current_status="executed",
            )
        )
        
        result = mcp_adapter.handle_write("workflow_test.md", "hello")
        
        assert result['outcome'] == 'executed'
        # AccessDecision is single source of truth for the approval-axis
        # fields (BL-05Y §5.2 wire-key separation). pending_confirmation
        # decisions set approval_mode='workflow', approval_outcome='pending';
        # the later positive outcome lives in the new 'outcome' wire-key,
        # not as an override on the AccessDecision-axis fields.
        assert result['approval_mode'] == 'workflow'
        assert result['approval_outcome'] == 'pending'
        # Identity propagates from the original pending decision.
        assert result['client_id'] == 'external_1'
        # Resolver diagnostic fields propagated from the original
        # pending_confirmation AccessDecision.
        assert 'resolved_path' in result
        assert 'workflow_test.md' in result['resolved_path']
        assert result['client_workspace_root'] == str(
            mcp_adapter.access_service.workspace_root
        )
        assert result['requested_path_kind'] == 'relative'


# ============================================
# TestMCPWireMapping
# BL-058 AP-4.4: wire mapping helpers translate RoutedReadResult into
# MCP tool response shape. Helpers are tested with synthetic
# RoutedReadResult values; full integration through the handlers is
# covered by the existing per-handler tests once AP-4.5 wires them up.
# ============================================


class TestMCPWireMapping:
    """Wire-mapping helpers: success, error, session_required terminal."""

    def test_build_success_response_merges_data_and_diagnostics(self, mcp_adapter):
        """Success response carries status, data fields, and diagnostics; on
        key collisions, diagnostics wins (mirrors legacy
        _response_with_diagnostics order)."""
        from Gepetto.M2.flow.operation_router import RoutedReadResult

        routed = RoutedReadResult(
            outcome="success",
            data={"content": "abc", "lines_returned": 3, "path": "x.txt"},
            diagnostics={
                "resolved_path": "/abs/x.txt",
                "approval_mode": "session",
                "approval_outcome": "approved",
            },
        )
        response = mcp_adapter._build_success_response(routed)

        assert response["status"] == "success"
        assert response["content"] == "abc"
        assert response["lines_returned"] == 3
        assert response["path"] == "x.txt"
        assert response["resolved_path"] == "/abs/x.txt"
        assert response["approval_mode"] == "session"
        assert response["approval_outcome"] == "approved"

    def test_build_error_response_surfaces_failure_class(self, mcp_adapter):
        """BL-058 AP-4.4 / OQ-B: failure_class is visible on the wire.
        Used by the F3 smoke (Concept v0.2 §6 scenario 4) to assert
        s1_unavailable end-to-end."""
        from Gepetto.M2.flow.operation_router import RoutedReadResult

        routed = RoutedReadResult(
            outcome="error",
            failure_class="s1_unavailable",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._build_error_response(routed)

        assert response["status"] == "error"
        assert response["failure_class"] == "s1_unavailable"
        # Message falls back to failure_class when no reason is set.
        assert response["message"] == "s1_unavailable"
        assert response["resolved_path"] == "/abs/x"

    def test_build_denied_response_shape_stable_for_read(self, mcp_adapter):
        """BL-058 AP-5.2: extracted _build_denied_response keeps the
        read-side denied wire shape 1:1 (status, reason, diagnostics)."""
        from Gepetto.M2.flow.operation_router import RoutedReadResult

        routed = RoutedReadResult(
            outcome="denied",
            reason="boundary_violation",
            diagnostics={
                "resolved_path": "/abs/x",
                "approval_mode": "auto",
            },
        )
        response = mcp_adapter._build_denied_response(routed)

        assert response["status"] == "denied"
        assert response["reason"] == "boundary_violation"
        assert response["resolved_path"] == "/abs/x"
        assert response["approval_mode"] == "auto"

    def test_build_denied_response_shape_stable_for_write(self, mcp_adapter):
        """BL-058 AP-5.2: same helper composes the write-side denied wire
        identically (drives the read+write share)."""
        from Gepetto.M2.flow.operation_router import RoutedWriteResult

        routed = RoutedWriteResult(
            outcome="denied",
            reason="path_validation_error",
            diagnostics={
                "resolved_path": "/abs/x",
                "race_after_access_check": True,
            },
        )
        response = mcp_adapter._build_denied_response(routed)

        assert response["status"] == "denied"
        assert response["reason"] == "path_validation_error"
        assert response["resolved_path"] == "/abs/x"
        assert response["race_after_access_check"] is True

    def test_build_pending_timeout_response_merges_three_fields(self, mcp_adapter):
        """BL-058 AP-5.2: pending-timeout response merges status →
        request_id → data → diagnostics → meta. No path, no message."""
        from Gepetto.M2.flow.operation_router import RoutedWriteResult

        routed = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_xyz",
            data={"diff": "-a\n+b", "edits_applied": 1},
            diagnostics={"resolved_path": "/abs/x"},
            meta={"expires_in_minutes": 45},
        )
        response = mcp_adapter._build_pending_timeout_response(routed)

        assert response["status"] == "pending_confirmation"
        assert response["request_id"] == "req_xyz"
        assert response["diff"] == "-a\n+b"
        assert response["edits_applied"] == 1
        assert response["resolved_path"] == "/abs/x"
        assert response["expires_in_minutes"] == 45
        # γ wire-shape cleanup: no path, no message.
        assert "path" not in response
        assert "message" not in response

    def test_build_pending_timeout_response_defensive_unpacking(self, mcp_adapter):
        """BL-058 AP-5.2: data=None on non-edit pending must not raise."""
        from Gepetto.M2.flow.operation_router import RoutedWriteResult

        routed = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_abc",
            data=None,  # write/append/delete pending: data is None
            diagnostics={"resolved_path": "/abs/y"},
            meta={"expires_in_minutes": 60, "target_pre_hash": "sha256:cafe"},
        )
        response = mcp_adapter._build_pending_timeout_response(routed)

        assert response["status"] == "pending_confirmation"
        assert response["request_id"] == "req_abc"
        assert response["resolved_path"] == "/abs/y"
        assert response["expires_in_minutes"] == 60
        assert response["target_pre_hash"] == "sha256:cafe"

    def test_routed_write_to_mcp_response_dispatches_success(self, mcp_adapter):
        """BL-058 AP-5.2: success routes through _build_success_response."""
        from Gepetto.M2.flow.operation_router import RoutedWriteResult

        routed = RoutedWriteResult(
            outcome="success",
            data={"path": "x.txt", "bytes_written": 12},
            diagnostics={"resolved_path": "/abs/x.txt"},
        )
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        assert response["status"] == "success"
        assert response["path"] == "x.txt"
        assert response["bytes_written"] == 12
        assert response["resolved_path"] == "/abs/x.txt"

    def test_routed_write_to_mcp_response_dispatches_denied(self, mcp_adapter):
        """BL-058 AP-5.2: denied routes through _build_denied_response."""
        from Gepetto.M2.flow.operation_router import RoutedWriteResult

        routed = RoutedWriteResult(
            outcome="denied",
            reason="boundary_violation",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        assert response["status"] == "denied"
        assert response["reason"] == "boundary_violation"
        assert response["resolved_path"] == "/abs/x"

    def test_routed_write_to_mcp_response_dispatches_error(self, mcp_adapter):
        """BL-058 AP-5.2: error routes through _build_error_response."""
        from Gepetto.M2.flow.operation_router import RoutedWriteResult

        routed = RoutedWriteResult(
            outcome="error",
            failure_class="s1_unavailable",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        assert response["status"] == "error"
        assert response["failure_class"] == "s1_unavailable"
        assert response["message"] == "s1_unavailable"
        assert response["resolved_path"] == "/abs/x"

    @patch('time.sleep')
    def test_session_polling_resolves_to_success(self, mock_sleep, mcp_adapter):
        """BL-058 AP-4.4: when re-routing during session polling returns
        success, the helper builds a success wire response itself — no
        recursion into _routed_read_to_mcp_response."""
        from Gepetto.M2.flow.operation_router import (
            ReadPreviewParams, RoutedReadResult,
        )

        # Stub the router so the first poll hit returns success.
        success_routed = RoutedReadResult(
            outcome="success",
            data={"content": "hello", "lines_returned": 1, "path": "x.txt"},
            diagnostics={"resolved_path": "/abs/x.txt"},
        )
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_read.return_value = success_routed

        params = ReadPreviewParams(path="x.txt", lines=10)
        response = mcp_adapter._handle_session_required("read_preview", params)

        assert response["status"] == "success"
        assert response["content"] == "hello"
        assert response["resolved_path"] == "/abs/x.txt"
        mcp_adapter.router.route_read.assert_called_once_with(
            mcp_adapter.client_id, "read_preview", params,
        )

    @patch('time.sleep')
    def test_session_polling_timeout_surfaces_meta(self, mock_sleep, mcp_adapter):
        """BL-058 AP-4.4: persistent session_required across the polling
        window terminates with a session_required wire response that
        carries the latest RoutedReadResult.meta payload (the AccessDecision
        meta the router propagated, e.g. request_created/requested_at).
        No recursion, no infinite loop."""
        from Gepetto.M2.flow.operation_router import (
            ReadPreviewParams, RoutedReadResult,
        )

        # Stub the router so every poll hit stays session_required.
        pending_routed = RoutedReadResult(
            outcome="session_required",
            reason="no_active_session_pending_approval",
            diagnostics={"resolved_path": "/abs/x.txt"},
            meta={
                "request_created": True,
                "requested_at": "2026-05-26T12:00:00",
            },
        )
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_read.return_value = pending_routed

        params = ReadPreviewParams(path="x.txt", lines=10)
        response = mcp_adapter._handle_session_required("read_preview", params)

        assert response["status"] == "session_required"
        assert response["meta"] == {
            "request_created": True,
            "requested_at": "2026-05-26T12:00:00",
        }
        assert response["resolved_path"] == "/abs/x.txt"
        # Router was hit SESSION_POLL_MAX // SESSION_POLL_INTERVAL times.
        expected_calls = mcp_adapter.SESSION_POLL_MAX // mcp_adapter.SESSION_POLL_INTERVAL
        assert mcp_adapter.router.route_read.call_count == expected_calls


class TestF3AccessServiceFailureSmoke:
    """BL-058 AP-4.6 F3 smoke (Concept v0.2 §6 scenario 4).

    End-to-end integration: when the underlying AccessService.check_access
    raises a generic exception (Service-Outage simulation), the routed
    read path must surface failure_class=s1_unavailable on the MCP wire
    and no file operation must be attempted.

    Complements test_build_error_response_surfaces_failure_class (which
    exercises the wire mapper with a synthetic RoutedReadResult) by
    driving the full adapter -> router -> access_service path from
    handle_read_preview down. The router converts the exception to an
    error RoutedReadResult with _FC_S1_UNAVAILABLE; the adapter's wire
    mapper renders it as the documented error response.
    """

    def test_check_access_exception_surfaces_s1_unavailable(self, mcp_adapter):
        """AccessService.check_access raises -> wire response carries
        status=error, failure_class=s1_unavailable, and no file_ops call
        leaks through."""
        # Patch check_access on the live AccessService instance the
        # adapter holds. The router has a reference to the same object,
        # so the patched method is what the router will hit.
        mcp_adapter.access_service.check_access = Mock(
            side_effect=RuntimeError("simulated S1 outage"),
        )
        # Guard against any file_ops leakage on the failure path.
        mcp_adapter.file_ops.read_preview = Mock(
            side_effect=AssertionError(
                "file_ops.read_preview must not be called when "
                "check_access fails"
            ),
        )

        result = mcp_adapter.handle_read_preview("test.txt", lines=5)

        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        # Message falls back to failure_class when the router supplies
        # no reason (matches _build_error_response behaviour).
        assert result["message"] == "s1_unavailable"
        # check_access was hit exactly once; file_ops was not hit at all.
        assert mcp_adapter.access_service.check_access.call_count == 1
        mcp_adapter.file_ops.read_preview.assert_not_called()

    @pytest.mark.parametrize("handler_name,handler_args", [
        ("handle_write", ("target.txt", "new content")),
        ("handle_append", ("target.txt", "appended")),
        ("handle_delete", ("target.txt",)),
        ("handle_edit", ("target.txt", [{"old_text": "a", "new_text": "b"}])),
    ])
    def test_check_access_exception_surfaces_s1_unavailable_on_writes(
        self, mcp_adapter, handler_name, handler_args,
    ):
        """BL-058 AP-5.5 F3 smoke (write side, Concept v2.0 §10 scenario 4).

        AccessService.check_access raises -> wire response carries
        status=error, failure_class=s1_unavailable; AND no file_ops
        mutation method is called; AND confirmation_hub.create_request
        is not called. Side-effect freedom is the second leg of the
        smoke per ChatGPT review: a pretty error wire with a chainsaw
        running behind it would still be a failure.
        """
        mcp_adapter.access_service.check_access = Mock(
            side_effect=RuntimeError("simulated S1 outage"),
        )
        # Guard all four write-path file_ops methods. edit_file is the
        # router's pure validation/materialization step on the edit path;
        # it must also not run when check_access fails.
        for method_name in (
            "write_file", "append_file", "delete_file", "edit_file",
        ):
            setattr(
                mcp_adapter.file_ops, method_name,
                Mock(side_effect=AssertionError(
                    f"file_ops.{method_name} must not be called when "
                    f"check_access fails"
                )),
            )
        # Guard the hub: a pending request must not be created either.
        mcp_adapter.confirmation_hub.create_request = Mock(
            side_effect=AssertionError(
                "confirmation_hub.create_request must not be called "
                "when check_access fails"
            ),
        )

        handler = getattr(mcp_adapter, handler_name)
        result = handler(*handler_args)

        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert result["message"] == "s1_unavailable"
        assert mcp_adapter.access_service.check_access.call_count == 1
        mcp_adapter.file_ops.write_file.assert_not_called()
        mcp_adapter.file_ops.append_file.assert_not_called()
        mcp_adapter.file_ops.delete_file.assert_not_called()
        mcp_adapter.file_ops.edit_file.assert_not_called()
        mcp_adapter.confirmation_hub.create_request.assert_not_called()
