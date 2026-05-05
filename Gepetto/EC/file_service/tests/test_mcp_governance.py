# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Governance Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_governance.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Governance tests: session enforcement, zone deny, JIT reload,
#   handler freshness enforcement, path escape, audit log, polling T1-T10.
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
from unittest.mock import Mock, patch

from Gepetto.EC.file_service.access_service import AccessDecision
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


class TestMCPSessionEnforcement:
    """Session gate enforcement for external clients."""

    @patch('time.sleep')
    def test_session_enforcement_list_no_session(self, mock_sleep, mcp_adapter):
        """External client without session gets session_required via handle_list"""
        result = mcp_adapter.handle_list(".")
        assert result['status'] == 'session_required'
        assert 'session_id' in result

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
        assert 'session_id' in result

    @patch('time.sleep')
    def test_handle_read_preview_no_session(self, mock_sleep, mcp_adapter):
        """Read without session should return session_required"""
        result = mcp_adapter.handle_read_preview("test.txt", lines=5)
        assert result['status'] == 'session_required'


class TestMCPZoneDeny:
    """Zone policy denial tests."""

    @patch('time.sleep')
    def test_access_write_denied_zone(self, mock_sleep, temp_workspace):
        """Write to denied zone must be rejected by policy (never reach pending)"""
        zones_config = {
            'zones': [
                {
                    'name': 'denied_zone',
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
                        'external': {'read': 'allow', 'write': 'deny'},
                        'local_remote': {'read': 'allow', 'write': 'require_confirmation'}
                    }
                }
            ]
        }
        with open(temp_workspace['policies_dir'] / 'zones.yaml', 'w') as f:
            yaml.dump(zones_config, f)

        audit_file = temp_workspace['workspace'] / "data" / "denied_access_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir'])}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'external_1',
                    audit_log_path=audit_file,
                    mk_db_path=temp_workspace['governance_db'],
                )

        result = adapter.handle_write("secrets/password.txt", "Secret Content")

        assert result['status'] == 'denied'
        assert ('policy_deny' in result.get('reason', '').lower()
                or 'denied' in result.get('reason', '').lower())

    @patch('time.sleep')
    def test_access_append_denied_zone(self, mock_sleep, temp_workspace):
        """Append to denied zone must be rejected by policy"""
        secrets_dir = temp_workspace['workspace'] / "secrets"
        secrets_dir.mkdir(exist_ok=True)
        (secrets_dir / "log.txt").write_text("existing content", encoding='utf-8')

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

        audit_file = temp_workspace['workspace'] / "data" / "denied_append_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir'])}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'external_1',
                    audit_log_path=audit_file,
                    mk_db_path=temp_workspace['governance_db'],
                )

        result = adapter.handle_append("secrets/log.txt", "\nappended")

        assert result['status'] == 'denied'
        assert ('policy_deny' in result.get('reason', '').lower()
                or 'denied' in result.get('reason', '').lower())


class TestMCPPathAndAudit:
    """Path escape prevention and audit log verification."""

    def test_path_escape_prevention(self, mcp_adapter):
        """Path escape attempts should be denied"""
        create_session(mcp_adapter)
        result = mcp_adapter.handle_read_preview("../etc/passwd", lines=10)
        assert result['status'] == 'denied'
        assert ('boundary' in result['reason'].lower()
                or 'escape' in result['reason'].lower())

    def test_audit_log_written(self, mcp_adapter, temp_workspace):
        """Audit log should be written to file for operations"""
        create_session(mcp_adapter)
        mcp_adapter.handle_read_preview("test.txt", lines=5)

        assert temp_workspace['audit_file'].exists(), "Audit log file should exist"
        lines = temp_workspace['audit_file'].read_text(encoding="utf-8").splitlines()
        assert lines, "At least one audit entry should exist"

        last_entry = json.loads(lines[-1])
        assert last_entry['client_id'] == 'external_1'
        assert last_entry['tool'] == 'access_read_preview'
        assert last_entry['result'] == 'success'
        assert last_entry['action'] == 'read'
        assert last_entry['path'] == 'test.txt'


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
    """AP-7b: MCP Write auto-approve respects client settings (INV-4)."""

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

    def test_write_auto_approve_audit_logged(self, mcp_adapter, temp_workspace):
        """Auto-approved write has correct audit fields."""
        create_session(mcp_adapter)
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test"
        )

        mcp_adapter.handle_write("audit_auto.txt", "Audit test")

        lines = temp_workspace['audit_file'].read_text(encoding='utf-8').splitlines()
        last_entry = __import__('json').loads(lines[-1])
        assert last_entry['tool'] == 'access_write'
        assert last_entry['result'] == 'success'
        assert last_entry['confirmation_policy'] == 'auto'
        assert last_entry['decision'] == 'auto_approved'


class TestMCPPolling:
    """B1: Approval polling tests (Phase 2.20b) — T1 through T10."""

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
        original_reload = mcp_adapter.confirmation_hub.reload

        def mock_reload():
            original_reload()

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return None  # Cleaned up after execution
            return {"status": "pending", "request_id": request_id}

        mcp_adapter.confirmation_hub.reload = mock_reload
        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_poll.txt", "Content")

        assert result['status'] == 'executed'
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
                return {
                    "status": "rejected",
                    "request_id": request_id,
                    "reason": "manually_rejected"
                }
            return {"status": "pending", "request_id": request_id}

        mcp_adapter.confirmation_hub.reload = Mock()
        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_reject.txt", "Content")

        assert result['status'] == 'rejected'
        assert result['reason'] == 'manually_rejected'

    @patch('time.sleep')
    def test_write_poll_timeout(self, mock_sleep, mcp_adapter):
        """T6: Write not approved within timeout returns pending_confirmation"""
        mcp_adapter.confirmation_hub.reload = Mock()
        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value={"status": "pending"}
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
                return {"status": "expired", "request_id": request_id}
            return {"status": "pending", "request_id": request_id}

        mcp_adapter.confirmation_hub.reload = Mock()
        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_expired.txt", "Content")

        assert result['status'] == 'expired'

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
                return None
            return {"status": "pending", "request_id": request_id}

        mcp_adapter.confirmation_hub.reload = Mock()
        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_append("append_poll.txt", "\nAppended")

        assert result['status'] == 'executed'
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(5)

    @patch('time.sleep')
    def test_write_poll_execution_failed(self, mock_sleep, mcp_adapter):
        """T10: Write execution_failed during polling returns terminal state"""
        poll_count = [0]

        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return {
                    "status": "execution_failed",
                    "request_id": request_id
                }
            return {"status": "pending", "request_id": request_id}

        mcp_adapter.confirmation_hub.reload = Mock()
        mcp_adapter.confirmation_hub.get_request = mock_get_request

        result = mcp_adapter.handle_write("test_fail.txt", "Content")

        assert result['status'] == 'execution_failed'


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
# BL-051 AP-10.5b F1 + F6/F7: MCP tool responses carry the 6 diagnostic
# fields (client_id, resolved_path, client_workspace_root,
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
            'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir']),
            'GEPETTO_WORKSPACE_ROOT': str(temp_workspace['workspace']),
        }
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'internal_2',
                    audit_log_path=temp_workspace['audit_file'],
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
            return_value={"status": "executed"}
        )
        
        result = mcp_adapter.handle_write("workflow_test.md", "hello")
        
        assert result['status'] == 'executed'
        # Override values applied by _poll_for_write_approval.
        assert result['approval_mode'] == 'workflow'
        assert result['approval_outcome'] == 'approved'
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
