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

import yaml
import inspect
from unittest.mock import Mock, patch

import pytest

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
    """Adapter-side polling behavior.

    BL-058 AP-6.1 (Pending-Surface-Korrektur) re-shaped the polling model:
    blocking adapter-side loops were replaced by a 5s fast-path + consumer
    poll handoff. The legacy T1-T10 polling tests were deleted in AP-6.1
    step 3b because their substance moved to:
      * router-level `route_poll` tests (Gepetto/M2/flow/tests/...)
      * fast-path tests (this file, AP-6.1 step 4)
      * consumer-loop integration tests (AP-6.1 step 4)

    What remains in this class is the denial short-circuit invariant:
    a denied access decision MUST NOT trigger any polling. That assertion
    is shape-stable across the old and new models and stays here.
    """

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
