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

from unittest.mock import MagicMock, Mock, patch

import pytest

from Gepetto.EC.file_service.access_service import AccessDecision
from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter
from Gepetto.EC.file_service.file_ops import ClientLimits
from Gepetto.EC.file_service.test_support import seed_anchor_binding
from Gepetto.M2.flow.routed_results import (
    RoutedPollResult,
    RoutedReadResult,
    RoutedWriteResult,
)
from Gepetto.MK.governance.tooling import GovernanceTooling

from .conftest import approve_session_request, create_session


class TestMCPAnchorResolution:
    """BL-062 AP-4: an external MCP client must present a process_anchor
    (ACCESS_ADAPTER_ANCHOR) matching an active client_bindings row. Internal
    clients over stdio present no IP -> the anchor gate is external-only."""

    def _build(self, temp_workspace, client_id, anchor):
        with patch(
            'Gepetto.EC.file_service.adapters.mcp_adapter.Path'
        ) as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            return MCPAdapter(
                client_id,
                mk_db_path=temp_workspace['governance_db'],
                access_adapter_anchor=anchor,
            )

    def test_matching_anchor_resolves(self, temp_workspace):
        seed_anchor_binding(
            temp_workspace['governance_db'], 'external_1', 'good-anchor')
        adapter = self._build(temp_workspace, 'external_1', 'good-anchor')
        assert adapter.client_id == 'external_1'

    def test_wrong_anchor_denied(self, temp_workspace):
        seed_anchor_binding(
            temp_workspace['governance_db'], 'external_1', 'good-anchor')
        with pytest.raises(ValueError, match="identity resolution failed"):
            self._build(temp_workspace, 'external_1', 'bad-anchor')

    def test_absent_anchor_denied(self, temp_workspace):
        seed_anchor_binding(
            temp_workspace['governance_db'], 'external_1', 'good-anchor')
        with pytest.raises(ValueError, match="identity resolution failed"):
            self._build(temp_workspace, 'external_1', '')

    def test_external_without_anchor_binding_denied(self, temp_workspace):
        # external_1 has NO binding at all -> MISSING_BINDING (not
        # BINDING_MISMATCH). BL-088 AP-2a: the fixture provisions external_1 via
        # create_client and strips it back to unbound, so this asserts the
        # genuine unbound path -- matching the failure class guards against a
        # silent flip to BINDING_MISMATCH if a stray binding ever leaks in.
        with pytest.raises(ValueError, match="MISSING_BINDING"):
            self._build(temp_workspace, 'external_1', 'anything')

    def test_internal_client_skips_anchor_gate(self, temp_workspace):
        # internal_2 over MCP: no anchor required (spawn-trust, external-only gate).
        adapter = self._build(temp_workspace, 'internal_2', None)
        assert adapter.client_id == 'internal_2'


class TestMCPGovernanceInit:
    """Adapter initialization and basic enforcement."""

    def test_adapter_initialization(self, mcp_adapter):
        """Adapter should initialize with valid client_id"""
        assert mcp_adapter.client_id == 'external_1'
        assert mcp_adapter.client_type == 'external'
        assert isinstance(mcp_adapter.client_limits, ClientLimits)

    def test_adapter_has_operation_router(self, mcp_adapter):
        """Adapter constructs OperationRouter wired to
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


class TestMCPWriteAutoApprove:
    """MCP Write auto-approve respects client settings."""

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

    The denial short-circuit invariant: a denied access decision MUST NOT
    trigger any polling.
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

    def test_handle_poll_maps_routed_result_to_mcp_response(self, mcp_adapter):
        """handle_poll maps each RoutedPollResult outcome to
        the documented MCP wire shape.

        Pure wire-mapping test — the router is mocked to control the
        outcome stream. Covers the seven productive outcomes plus the
        error fallback. Each branch returns a different wire shape:

          - approved             : status + meta.repeat_original_call
          - session_required     : status + consumer-poll meta
          - pending_confirmation : status + consumer-poll meta
          - denied               : status + reason
          - rejected             : status + reason
          - expired              : status
          - success              : status + flattened OperationResult data
          - error                : status + failure_class + reason
        """
        mcp_adapter.router = MagicMock()

        # approved → read-session active, consumer must repeat call
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="approved",
            meta={"repeat_original_call": True, "approved_at": "2026-05-26T12:00:00"},
        )
        result = mcp_adapter.handle_poll("session:external_1")
        assert result['status'] == 'approved'
        assert result['meta']['repeat_original_call'] is True

        # session_required → consumer-poll context added by adapter
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="session_required",
        )
        result = mcp_adapter.handle_poll("session:external_1")
        assert result['status'] == 'session_required'
        assert result['meta']['request_id'] == 'session:external_1'
        assert result['meta']['request_kind'] == 'read_session'
        assert result['meta']['retry_after_seconds'] > 0
        assert result['meta']['poll_tool'] == 'access_poll'

        # pending_confirmation → same shape, different request_kind
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="pending_confirmation",
        )
        result = mcp_adapter.handle_poll("req_abc")
        assert result['status'] == 'pending_confirmation'
        assert result['meta']['request_id'] == 'req_abc'
        assert result['meta']['request_kind'] == 'write_operation'
        assert result['meta']['retry_after_seconds'] > 0
        assert result['meta']['poll_tool'] == 'access_poll'

        # denied / rejected → status + reason
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="denied",
        )
        result = mcp_adapter.handle_poll("session:external_1")
        assert result['status'] == 'denied'

        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="rejected",
            reason="manually_rejected",
        )
        result = mcp_adapter.handle_poll("req_xyz")
        assert result['status'] == 'rejected'
        assert result['reason'] == 'manually_rejected'

        # expired → status only
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="expired",
        )
        result = mcp_adapter.handle_poll("req_old")
        assert result['status'] == 'expired'

        # success → status + flattened data payload
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="success",
            data={
                "operation": "get",
                "outcome": "executed",
                "request_id": "req_done",
                "current_status": "executed",
            },
        )
        result = mcp_adapter.handle_poll("req_done")
        assert result['status'] == 'success'
        # Data payload is flattened into the top-level response.
        assert result['outcome'] == 'executed'
        assert result['request_id'] == 'req_done'

        # error → status + failure_class + reason fallback
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="error",
            failure_class="ownership_violation",
        )
        result = mcp_adapter.handle_poll("req_foreign")
        assert result['status'] == 'error'
        assert result['failure_class'] == 'ownership_violation'
        # reason falls back to failure_class when no reason is set.
        assert result['reason'] == 'ownership violation'
        assert 'message' not in result

    def test_handle_poll_error_carries_reason_without_message(self, mcp_adapter):
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="error",
            failure_class="operation_failed",
            reason="executor_failed",
            diagnostics={"client_id": "external_1"},
            meta={"request_id": "req-1"},
        )

        result = mcp_adapter.handle_poll("req-1")

        assert result["status"] == "error"
        assert result["failure_class"] == "operation_failed"
        assert result["reason"] == "executor_failed"
        # AP-7: diagnostics suppressed on default body; functional meta stays.
        assert "client_id" not in result
        assert result["meta"] == {"request_id": "req-1"}
        assert "message" not in result

    def test_session_required_handoff_preserves_original_read_context(
        self, mcp_adapter,
    ):
        mcp_adapter._fast_path_poll = Mock(return_value=RoutedPollResult(
            outcome="session_required",
            meta={"requested_at": "t0"},
        ))
        original = RoutedReadResult(
            outcome="session_required",
            reason="no_active_session_pending_approval",
            diagnostics={"client_id": "external_1", "approval_mode": "session"},
            meta={"request_created": True},
        )

        result = mcp_adapter._handle_session_required(
            "list", MagicMock(), original,
        )

        assert result["status"] == "session_required"
        assert result["reason"] == "no_active_session_pending_approval"
        # AP-7: original-read diagnostics suppressed; functional meta stays.
        assert "client_id" not in result
        assert "approval_mode" not in result
        assert result["meta"]["request_created"] is True
        assert result["meta"]["requested_at"] == "t0"
        assert result["meta"]["request_id"] == "session:external_1"
        assert result["meta"]["request_kind"] == "read_session"
        assert result["meta"]["poll_tool"] == "access_poll"

    def test_session_required_handoff_emits_pending_approval_signal(
        self, mcp_adapter,
    ):
        """BL-083 AP-6: the fresh session-pending-approval read handoff surfaces
        the session.pending_approval Signal in the MCP response body. The still-
        pending path routes through read_to_wire(original) -> project_status_body,
        which serializes wire.signals; original.reason ==
        no_active_session_pending_approval triggers the AP-4 Part C producer, so
        the Signal reaches the consumer, not just the renderer."""
        mcp_adapter._fast_path_poll = Mock(return_value=RoutedPollResult(
            outcome="session_required",
            meta={"requested_at": "t0"},
        ))
        original = RoutedReadResult(
            outcome="session_required",
            reason="no_active_session_pending_approval",
            meta={"request_created": True},
        )

        result = mcp_adapter._handle_session_required(
            "list", MagicMock(), original,
        )

        assert result["status"] == "session_required"
        assert result["signals"] == [
            {
                "code": "session.pending_approval",
                "message": (
                    "A session request was created and is awaiting operator "
                    "approval."
                ),
                "continuation": (
                    "Poll access_poll with this request_id until approved or "
                    "denied."
                ),
            },
        ]

    @patch('time.sleep')
    def test_fast_path_resolves_within_window_returns_success(
        self, mock_sleep, mcp_adapter, temp_workspace,
    ):
        """When route_poll returns terminal success inside the
        5s fast-path window, the consumer sees the synchronous wire shape
        (executed OperationResult payload merged with write diagnostics) —
        no Pending-Response, no consumer-poll handoff.

        Router is mocked at both entry points: route_write returns the
        pending RoutedWriteResult, then route_poll resolves to success on
        the first fast-path iteration. The Hub-executed payload comes from
        poll.data and is what the consumer would have gotten from the
        synchronous auto-approve path.
        """
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_write.return_value = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_fast_success",
            diagnostics={"resolved_path": "/abs/x.txt"},
            meta={"expires_in_minutes": 60},
        )
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="success",
            data={
                "operation": "get",
                "outcome": "executed",
                "request_id": "req_fast_success",
                "current_status": "executed",
            },
        )

        result = mcp_adapter.handle_write("x.txt", "content")

        # Consumer sees the executed OperationResult payload + write
        # diagnostics. No status='pending_confirmation', no meta.poll_tool.
        assert result['outcome'] == 'executed'
        assert result['request_id'] == 'req_fast_success'
        # AP-7: write diagnostics suppressed on the default body.
        assert 'resolved_path' not in result
        assert 'poll_tool' not in result.get('meta', {})
        # Fast-path slept at least once (one iteration to resolve).
        assert mock_sleep.call_count >= 1

    @patch('time.sleep')
    def test_fast_path_timeout_returns_pending_with_request_kind(
        self, mock_sleep, mcp_adapter, temp_workspace,
    ):
        """When the 5s fast-path elapses without a terminal
        outcome, the adapter builds the consumer-poll Pending-Response.

        Wire contract pinned by this test:
          - status='pending_confirmation' (for write) / 'session_required' (for read)
          - meta.request_id, meta.request_kind, meta.retry_after_seconds, meta.poll_tool
          - existing routed.meta (expires_in_minutes, target_pre_hash) preserved

        Router is mocked so route_poll always returns pending. Fast-path
        runs to timeout (5 iterations × 1s = 5s elapsed under mock-sleep).
        """
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_write.return_value = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_stuck",
            diagnostics={"resolved_path": "/abs/y.txt"},
            meta={"expires_in_minutes": 60, "target_pre_hash": "sha256:deadbeef"},
        )
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="pending_confirmation",
        )

        result = mcp_adapter.handle_delete("y.txt")

        # Consumer-poll Pending-Response surface.
        assert result['status'] == 'pending_confirmation'
        # AP-7: write diagnostics suppressed; functional meta below stays.
        assert 'resolved_path' not in result

        # Consumer-poll contract in meta.
        meta = result['meta']
        assert meta['request_id'] == 'req_stuck'
        assert meta['request_kind'] == 'write_operation'
        assert meta['retry_after_seconds'] > 0
        assert meta['poll_tool'] == 'access_poll'

        # Existing routed.meta preserved (γ wire-shape cleanup did not
        # drop the pending companion fields).
        assert meta['expires_in_minutes'] == 60
        assert meta['target_pre_hash'] == 'sha256:deadbeef'

        # Fast-path ran the full window before handoff. With
        # FAST_PATH_MAX_SECONDS=5 and FAST_PATH_POLL_INTERVAL=1, that's
        # exactly 5 sleep calls.
        assert mock_sleep.call_count == 5

    @patch('time.sleep')
    def test_fast_path_helper_handles_both_read_and_write_pending(
        self, mock_sleep, mcp_adapter,
    ):
        """_fast_path_poll is symmetric — the same helper
        bedient read-session AND write-pending entry paths.

        Verified by triggering the helper from both call sites with a
        common router mock; the helper's loop is shape-stable regardless
        of which kind of pending was passed in.
        """
        mcp_adapter.router = MagicMock()

        # Read-side: handle_read_preview → route_read returns
        # session_required → _handle_session_required → _fast_path_poll.
        mcp_adapter.router.route_read.return_value = RoutedReadResult(
            outcome="session_required",
            diagnostics={"resolved_path": "/abs/r.txt"},
            meta={"request_created": True},
        )
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="session_required",
        )

        result_read = mcp_adapter.handle_read_preview("r.txt")
        assert result_read['status'] == 'session_required'
        assert result_read['meta']['request_kind'] == 'read_session'
        read_polls = mcp_adapter.router.route_poll.call_count
        assert read_polls == 5  # full fast-path window

        # Reset call counter for the write half.
        mcp_adapter.router.route_poll.reset_mock()

        # Write-side: handle_write → route_write returns
        # pending_confirmation → _handle_pending_confirmation → _fast_path_poll.
        mcp_adapter.router.route_write.return_value = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_sym",
            diagnostics={"resolved_path": "/abs/w.txt"},
            meta={"expires_in_minutes": 60},
        )
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="pending_confirmation",
        )

        result_write = mcp_adapter.handle_write("w.txt", "content")
        assert result_write['status'] == 'pending_confirmation'
        assert result_write['meta']['request_kind'] == 'write_operation'
        write_polls = mcp_adapter.router.route_poll.call_count
        assert write_polls == 5  # identical fast-path window

        # Symmetry: both halves ran the same number of poll iterations.
        assert read_polls == write_polls


class TestConsumerPollLoop:
    """End-to-end consumer-poll cycles.

    Integration tests that exercise the full Pending-Surface contract:
    initial tool call → fast-path timeout → consumer receives Pending-
    Response → operator/hub approves → consumer polls via access_poll →
    consumer repeats the original call (read) or sees executed payload
    (write).

    Mock strategy: only time.sleep is mocked. The Router, AccessService,
    ConfirmationHub, FileOperations all run real. Approval is simulated
    via the conftest create_session helper (read) and
    confirmation_hub.approve_request (write).
    """

    @patch('time.sleep')
    def test_consumer_loop_read_session_full_cycle(
        self, mock_sleep, mcp_adapter, temp_workspace,
    ):
        """Full read-session cycle: pending → approve → poll-approved → retry.

        Steps:
          1. access_read_preview without session → session_required
             (Pending-Response with meta.request_id='session:<cid>').
          2. create_session simulates operator approval.
          3. access_poll(request_id) returns approved with
             meta.repeat_original_call=True.
          4. access_read_preview again → success with content.
        """
        # Step 1: initial read without session → Pending-Response.
        result1 = mcp_adapter.handle_read_preview("test.txt")
        assert result1['status'] == 'session_required'
        meta1 = result1['meta']
        assert meta1['request_kind'] == 'read_session'
        assert meta1['poll_tool'] == 'access_poll'
        request_id = meta1['request_id']
        assert request_id.startswith('session:')

        # Step 2: operator approves — simulated via the full workflow
        # (session_request_store.approve + session_manager.create_session).
        # The store side-effect is what makes route_poll see 'approved'.
        approve_session_request(mcp_adapter)

        # Step 3: consumer polls via access_poll → approved.
        result2 = mcp_adapter.handle_poll(request_id)
        assert result2['status'] == 'approved'
        assert result2['meta']['repeat_original_call'] is True

        # Step 4: consumer repeats the original read → success.
        result3 = mcp_adapter.handle_read_preview("test.txt")
        assert result3['status'] == 'success'
        assert 'content' in result3

    @patch('time.sleep')
    def test_consumer_loop_write_full_cycle(
        self, mock_sleep, mcp_adapter, temp_workspace,
    ):
        """Full write cycle: pending → hub-approve → poll-success with data.

        Steps:
          1. Establish session (write_auto_approve=False; pending path).
          2. access_write → pending_confirmation (Pending-Response with
             meta.request_id=<hub-uuid>, meta.request_kind='write_operation').
          3. confirmation_hub.approve_request simulates operator approval;
             the Hub executes the write synchronously.
          4. access_poll(request_id) returns success with the executed
             OperationResult payload in data.
        """
        # Step 1: session prerequisite.
        create_session(mcp_adapter)

        # Step 2: write → Pending-Response after fast-path timeout.
        result1 = mcp_adapter.handle_write("new_file.txt", "hello")
        assert result1['status'] == 'pending_confirmation'
        meta1 = result1['meta']
        assert meta1['request_kind'] == 'write_operation'
        assert meta1['poll_tool'] == 'access_poll'
        request_id = meta1['request_id']
        assert request_id.startswith('req_')

        # Step 3: operator approves via the hub. The hub executes the
        # write synchronously inside approve_request.
        record = mcp_adapter.confirmation_hub.store.get(request_id)
        assert record.client_root_at_request  # router persisted the snapshot
        mcp_adapter.confirmation_hub.approve_request(
            request_id,
            approved_by="test_operator",
            current_client_root=record.client_root_at_request,
        )

        # Step 4: consumer polls → success with executed payload.
        result2 = mcp_adapter.handle_poll(request_id)
        assert result2['status'] == 'success'
        # The Hub-executed OperationResult payload is flattened into
        # the response (see handle_poll wire mapping).
        assert result2['outcome'] == 'executed'
        assert result2['request_id'] == request_id

        # File was actually written.
        written = (temp_workspace['workspace'] / "new_file.txt").read_text()
        assert written == "hello"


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


# TestMCPResponseDiagnostics
# MCP tool responses carry the 6 diagnostic fields
# (client_id, resolved_path, client_workspace_root,
# requested_path_kind, approval_mode, approval_outcome) symmetrically
# with the HTTP success path (decision_to_http + diagnostics_dict).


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
    def test_mcp_response_default_omits_diagnostics(
        self, mock_sleep, temp_workspace
    ):
        """AP-7: an auto-approved read on the default MCP surface (no
        GEPETTO_MCP_DEBUG) keeps the file payload but omits all 6 audit
        diagnostic keys (approval_mode/outcome, client_id, resolver fields).

        Uses internal_2 (read_auto_approve=True, write_auto_approve=False)
        per the canonical fixture in conftest.make_test_governance_db.
        """
        env_patch = {
            'ACCESS_CLIENT_ID': 'internal_2',
        }
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'internal_2',
                    mk_db_path=temp_workspace['governance_db'],
                )

        assert adapter._include_audit is False  # default: no debug ENV
        result = adapter.handle_read_preview("test.txt", lines=5)

        assert result['status'] == 'success'
        assert 'content' in result  # functional payload retained
        for key in (
            "resolved_path", "client_workspace_root", "requested_path_kind",
            "approval_mode", "approval_outcome", "client_id",
        ):
            assert key not in result, f"{key} must be suppressed by default"

    @patch('time.sleep')
    def test_mcp_response_debug_env_includes_diagnostics(
        self, mock_sleep, temp_workspace
    ):
        """AP-7: with GEPETTO_MCP_DEBUG set, the same read brings the audit
        diagnostics back onto the MCP body (server-ENV debug switch, read once
        at adapter init)."""
        env_patch = {
            'ACCESS_CLIENT_ID': 'internal_2',
            'GEPETTO_MCP_DEBUG': '1',
        }
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'internal_2',
                    mk_db_path=temp_workspace['governance_db'],
                )

        assert adapter._include_audit is True  # debug ENV honored
        result = adapter.handle_read_preview("test.txt", lines=5)

        assert result['status'] == 'success'
        assert result['approval_mode'] == 'auto'
        assert result['approval_outcome'] == 'approved'
        assert result['client_id'] == 'internal_2'
        assert 'test.txt' in result['resolved_path']
        assert result['client_workspace_root'] == str(temp_workspace['workspace'])
        assert result['requested_path_kind'] == 'relative'


class TestFastPathTerminalApprovalOutcome:
    """Write fast-path must nachziehen the TERMINAL operator decision onto
    approval_outcome. routed.diagnostics carries the 202 snapshot ('pending');
    a terminal reject/approve overrides it so a consumer reading approval_outcome
    (not just status) sees the real outcome. Regression guard for the governance
    smoke finding (rejected write reported approval_outcome=pending).
    """

    def test_rejected_overrides_pending_approval_outcome(self, mcp_adapter):
        routed = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_x",
            diagnostics={
                "approval_mode": "workflow",
                "approval_outcome": "pending",
                "resolved_path": "/abs/w.txt",
            },
            meta={},
        )
        with patch.object(
            mcp_adapter, "_fast_path_poll",
            return_value=RoutedPollResult(outcome="rejected", reason="operator_rejected"),
        ):
            resp = mcp_adapter._handle_pending_confirmation(routed)
        assert resp["status"] == "rejected"
        assert resp["reason"] == "operator_rejected"
        # approval_outcome is set explicitly by the adapter (functional terminal
        # decision), so it survives even though audit diagnostics are suppressed.
        assert resp["approval_outcome"] == "rejected"
        # AP-7: the 202-snapshot diagnostics are suppressed on the default body.
        assert "resolved_path" not in resp

    def test_success_overrides_pending_approval_outcome(self, mcp_adapter):
        routed = RoutedWriteResult(
            outcome="pending_confirmation",
            request_id="req_x",
            diagnostics={
                "approval_mode": "workflow",
                "approval_outcome": "pending",
                "resolved_path": "/abs/w.txt",
            },
            meta={},
        )
        with patch.object(
            mcp_adapter, "_fast_path_poll",
            return_value=RoutedPollResult(outcome="success", data={"status": "executed"}),
        ):
            resp = mcp_adapter._handle_pending_confirmation(routed)
        assert resp["approval_outcome"] == "approved"


# TestMCPWireMapping
# Wire mapping helpers translate RoutedReadResult into MCP tool response
# shape. Helpers are tested with synthetic RoutedReadResult values; full
# integration through the handlers is covered by the per-handler tests.


class TestMCPWireMapping:
    """Wire-mapping helpers: success, error, session_required terminal."""

    def test_build_success_response_keeps_data_omits_diagnostics(self, mcp_adapter):
        """AP-7: success response carries status + data fields; audit
        diagnostics are omitted on the default (non-debug) body."""
        assert mcp_adapter._include_audit is False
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
        assert "resolved_path" not in response
        assert "approval_mode" not in response
        assert "approval_outcome" not in response

    def test_build_success_response_includes_diagnostics_in_debug(self, mcp_adapter):
        """AP-7 debug: with include_audit set, the helper restores diagnostics."""
        mcp_adapter._include_audit = True
        routed = RoutedReadResult(
            outcome="success",
            data={"content": "abc", "path": "x.txt"},
            diagnostics={"resolved_path": "/abs/x.txt", "approval_mode": "session"},
        )
        response = mcp_adapter._build_success_response(routed)

        assert response["status"] == "success"
        assert response["resolved_path"] == "/abs/x.txt"
        assert response["approval_mode"] == "session"

    def test_build_error_response_surfaces_failure_class(self, mcp_adapter):
        """failure_class is visible on the wire (functional). Audit diagnostics
        are omitted on the default body (AP-7)."""
        routed = RoutedReadResult(
            outcome="error",
            failure_class="s1_unavailable",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._build_error_response(routed)

        assert response["status"] == "error"
        assert response["failure_class"] == "s1_unavailable"
        # reason replaces the old MCP-only message rename.
        assert response["reason"] == "s1 unavailable"
        assert "message" not in response
        assert "resolved_path" not in response

    def test_build_denied_response_shape_stable_for_read(self, mcp_adapter):
        """_build_denied_response keeps the read-side denied functional shape
        (status, reason); audit diagnostics omitted by default (AP-7)."""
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
        assert "resolved_path" not in response
        assert "approval_mode" not in response

    def test_build_denied_response_shape_stable_for_write(self, mcp_adapter):
        """The same helper composes the write-side denied wire identically
        (read+write share); audit diagnostics omitted by default (AP-7)."""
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
        assert "resolved_path" not in response
        assert "race_after_access_check" not in response

    def test_build_denied_response_forwards_failure_class_for_read(self, mcp_adapter):
        """A mapped denied read result carries failure_class; an unmapped one
        omits it (the is-not-None guard keeps the field read-scoped)."""
        mapped = RoutedReadResult(
            outcome="denied",
            failure_class="file_not_found",
            reason="file_not_found",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._build_denied_response(mapped)
        assert response["failure_class"] == "file_not_found"
        assert response["status"] == "denied"

        unmapped = RoutedReadResult(outcome="denied", reason="unknown_action")
        response = mcp_adapter._build_denied_response(unmapped)
        assert "failure_class" not in response

    def test_routed_write_to_mcp_response_dispatches_success(self, mcp_adapter):
        """Success routes through _build_success_response."""
        routed = RoutedWriteResult(
            outcome="success",
            data={"path": "x.txt", "bytes_written": 12},
            diagnostics={"resolved_path": "/abs/x.txt"},
        )
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        assert response["status"] == "success"
        assert response["path"] == "x.txt"
        assert response["bytes_written"] == 12
        assert "resolved_path" not in response  # AP-7: audit omitted by default

    def test_routed_write_to_mcp_response_dispatches_denied(self, mcp_adapter):
        """Denied routes through _build_denied_response."""
        routed = RoutedWriteResult(
            outcome="denied",
            reason="boundary_violation",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        assert response["status"] == "denied"
        assert response["reason"] == "boundary_violation"
        assert "resolved_path" not in response  # AP-7: audit omitted by default

    def test_routed_write_to_mcp_response_dispatches_error(self, mcp_adapter):
        """Error routes through _build_error_response."""
        routed = RoutedWriteResult(
            outcome="error",
            failure_class="s1_unavailable",
            diagnostics={"resolved_path": "/abs/x"},
        )
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        assert response["status"] == "error"
        assert response["failure_class"] == "s1_unavailable"
        assert response["reason"] == "s1_unavailable"
        assert "message" not in response
        assert "resolved_path" not in response  # AP-7: audit omitted by default


class TestF3AccessServiceFailureSmoke:
    """F3 smoke for AccessService failure.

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
        # reason replaces the old MCP-only message rename.
        assert result["reason"] == "s1 unavailable"
        assert "message" not in result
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
        """F3 smoke (write side).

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
        assert result["reason"] == "s1_unavailable"
        assert "message" not in result
        assert mcp_adapter.access_service.check_access.call_count == 1
        mcp_adapter.file_ops.write_file.assert_not_called()
        mcp_adapter.file_ops.append_file.assert_not_called()
        mcp_adapter.file_ops.delete_file.assert_not_called()
        mcp_adapter.file_ops.edit_file.assert_not_called()
        mcp_adapter.confirmation_hub.create_request.assert_not_called()


class TestMCPWriteUnifiedPath:
    """BL-071 L4 evidence: auto and pending writes share one WriteExecutor
    core. These full-stack tests (real AccessService / router / hub /
    file_ops, real disk) complement the L3 router units and the L-EC
    executor units.
    """

    @patch('time.sleep')
    def test_pending_write_new_stages_no_pre_hash(
        self, mock_sleep, mcp_adapter, temp_workspace,
    ):
        """write-new pending stages target_pre_hash=None (L4 companion to the
        L3 router unit); a write onto an existing file stages a hash."""
        create_session(mcp_adapter)

        # New file: no drift window, so no pre-hash staged.
        new = mcp_adapter.handle_write("brand_new.txt", "x")
        assert new['status'] == 'pending_confirmation'
        rec_new = mcp_adapter.confirmation_hub.store.get(new['meta']['request_id'])
        assert rec_new.target_pre_hash is None

        # Existing file: pre-hash staged so the Hub can detect target drift.
        (temp_workspace['workspace'] / "already.txt").write_text("old", encoding='utf-8')
        existing = mcp_adapter.handle_write("already.txt", "y")
        assert existing['status'] == 'pending_confirmation'
        rec_exist = mcp_adapter.confirmation_hub.store.get(existing['meta']['request_id'])
        assert rec_exist.target_pre_hash is not None

    @patch('time.sleep')
    def test_auto_and_pending_same_content_same_final_file(
        self, mock_sleep, mcp_adapter, temp_workspace,
    ):
        """Identical content via the auto path and via the pending path lands
        identical bytes on disk — both flow through the one execution core."""
        create_session(mcp_adapter)
        content = "identical bytes\n"

        # Pending path first (external_1 default write_auto_approve=False).
        pend = mcp_adapter.handle_write("eq_pending.txt", content)
        assert pend['status'] == 'pending_confirmation'
        request_id = pend['meta']['request_id']
        record = mcp_adapter.confirmation_hub.store.get(request_id)
        mcp_adapter.confirmation_hub.approve_request(
            request_id,
            approved_by="test_operator",
            current_client_root=record.client_root_at_request,
        )

        # Auto path: flip the same client to write auto-approve.
        GovernanceTooling(temp_workspace['governance_db']).set_approval(
            "external_1", write=True, actor="test",
        )
        auto = mcp_adapter.handle_write("eq_auto.txt", content)
        assert auto['status'] == 'success'

        pending_bytes = (temp_workspace['workspace'] / "eq_pending.txt").read_text()
        auto_bytes = (temp_workspace['workspace'] / "eq_auto.txt").read_text()
        assert pending_bytes == auto_bytes == content
