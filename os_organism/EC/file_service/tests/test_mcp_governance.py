import asyncio
import logging
from unittest.mock import MagicMock, Mock, patch

import pytest
from fastmcp import FastMCP

from os_organism.EC.file_service.adapters import mcp_adapter as mcp_adapter_module
from os_organism.EC.file_service.adapters.mcp_adapter import (
    MCPAdapter,
    channel_tools,
    register_tools,
    schema_fingerprint,
)
from os_organism.EC.file_service.test_support import seed_anchor_binding
from os_organism.EC.file_service.write_executor import TARGET_GONE_REASON_PREFIX
from os_organism.M2.flow.routed_results import (
    RoutedPollResult,
    RoutedReadResult,
    RoutedWriteResult,
)
from os_organism.M2.policy import capability_gate as gate_module
from os_organism.M2.policy.capability_gate import GateDenial, GateReason
from os_organism.MK.governance.tooling import GovernanceTooling

from .conftest import approve_session_request, create_session

pytestmark = [
    pytest.mark.os_organism_proof("s1.pending_write_integrity.wiring"),
    pytest.mark.os_organism_proof("governance.session_approval_poll.oracle"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring.file_service"),
]


class TestMCPAnchorResolution:
    """An external MCP client must present a process_anchor
    (ACCESS_ADAPTER_ANCHOR) matching an active client_bindings row. Internal
    clients over stdio present no IP -> the anchor gate is external-only."""

    def _build(self, temp_workspace, client_id, anchor):
        with patch(
            'os_organism.EC.file_service.adapters.mcp_adapter.Path'
        ) as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            return MCPAdapter(
                client_id,
                mk_db_path=temp_workspace['governance_db'],
                data_dir=temp_workspace['data_dir'],
                access_adapter_anchor=anchor,
            )

    def test_matching_anchor_resolves(self, temp_workspace):
        seed_anchor_binding(
            temp_workspace['governance_db'], 'external_1', 'good-anchor')
        adapter = self._build(temp_workspace, 'external_1', 'good-anchor')
        assert adapter.client_id == 'external_1'

    @pytest.mark.parametrize(
        "anchor",
        ['bad-anchor', ''],
        ids=['wrong_anchor_denied', 'absent_anchor_denied'],
    )
    def test_wrong_anchor_denied(self, temp_workspace, anchor):
        seed_anchor_binding(
            temp_workspace['governance_db'], 'external_1', 'good-anchor')
        with pytest.raises(ValueError, match="identity resolution failed"):
            self._build(temp_workspace, 'external_1', anchor)

    def test_external_without_anchor_binding_denied(self, temp_workspace):
        # external_1 has NO binding at all -> MISSING_BINDING (not
        # BINDING_MISMATCH). The fixture provisions external_1 via
        # create_client and strips it back to unbound, so this asserts the
        # genuine unbound path -- matching the failure class guards against a
        # silent flip to BINDING_MISMATCH if a stray binding ever leaks in.
        with pytest.raises(ValueError, match="MISSING_BINDING"):
            self._build(temp_workspace, 'external_1', 'anything')

    def test_deactivation_blocks_existing_and_new_stdio(self, temp_workspace):
        adapter = self._build(temp_workspace, 'internal_2', None)
        assert adapter.projected_tools()
        GovernanceTooling(temp_workspace['governance_db']).deactivate_client('internal_2', actor='op')
        assert not adapter.projected_tools()
        assert adapter.handle_poll('session:internal_2')['status'] == 'denied'
        with pytest.raises(ValueError, match="Unknown or unoccupied"):
            self._build(temp_workspace, 'internal_2', None)

    def test_internal_client_skips_anchor_gate(self, temp_workspace):
        # internal_2 over MCP: no anchor required (spawn-trust, external-only gate).
        adapter = self._build(temp_workspace, 'internal_2', None)
        assert adapter.client_id == 'internal_2'


_MCP_READS = {
    'access_list', 'access_read', 'access_stat', 'access_read_preview',
    'access_read_tail', 'access_read_range', 'access_search_content',
    'access_read_multi', 'access_find', 'access_tree',
}


class TestMCPProjectionAtSpawn:
    """BL-165 AP-4 (D3, AC2b). The server registers the client's grant
    projection once, at spawn: a reduced grant registers fewer tools; a grant
    revoked after registration leaves the tool listed until the next spawn
    (reconnect) and is refused at call time by the gate."""

    @staticmethod
    def _spawn(adapter):
        """What `main()` does at process start: project, then register."""
        tools = register_tools(FastMCP("Os Access Service"), adapter,
                               adapter.projected_tools())
        return {t.name: t for t in tools}

    def test_full_grant_registers_the_whole_channel(self, mcp_adapter):
        assert mcp_adapter.projected_tools() == channel_tools()
        assert set(self._spawn(mcp_adapter)) == set(channel_tools())

    def test_spawn_with_a_reduced_grant_registers_fewer_tools(
        self, mcp_adapter, temp_workspace,
    ):
        GovernanceTooling(temp_workspace['governance_db']).revoke_grant(
            'external_1', 'file_access', 'write', actor='test')
        registered = set(self._spawn(mcp_adapter))
        assert registered == _MCP_READS | {'access_edit', 'access_poll'}
        assert len(registered) < len(channel_tools())

    def test_spawn_with_no_grant_registers_nothing(self, mcp_adapter, temp_workspace):
        tooling = GovernanceTooling(temp_workspace['governance_db'])
        for kind in ('read', 'write'):
            tooling.revoke_grant('external_1', 'file_access', kind, actor='test')
        assert self._spawn(mcp_adapter) == {}

    def test_registration_refuses_an_undeclared_tool(self, mcp_adapter):
        with pytest.raises(ValueError, match="not declared for the MCP channel"):
            register_tools(FastMCP("x"), mcp_adapter, ['access_list', 'shell_exec'])

    @pytest.mark.parametrize("change, reason", [
        ("revoke", "cluster_not_granted"),
        ("deactivate", "unknown_client"),
    ])
    @patch('time.sleep')
    def test_revoked_after_spawn_stays_listed_and_is_denied_at_call_time(
        self, _sleep, mcp_adapter, temp_workspace, change, reason,
    ):
        registered = self._spawn(mcp_adapter)
        assert 'access_write' in registered
        tooling = GovernanceTooling(temp_workspace['governance_db'])
        if change == "deactivate":
            tooling.deactivate_client('external_1', actor='test')
        else:
            tooling.revoke_grant('external_1', 'file_access', 'write', actor='test')
        # The listing is the spawn snapshot (refreshed at the next reconnect)...
        assert 'access_write' in registered
        # ...the call is decided now: denied, nothing written, no pending record.
        result = registered['access_write'].fn(path='after_revoke.txt', content='x')
        assert result['status'] == 'denied'
        assert result['reason'] == reason
        assert not (temp_workspace['workspace'] / 'after_revoke.txt').exists()
        assert mcp_adapter.confirmation_hub.get_pending_requests(client_id='external_1') == []
        # The next spawn no longer lists it.
        assert 'access_write' not in self._spawn(mcp_adapter)


_MISSING_CLIENT_ID_STDERR = (
    "FATAL: ACCESS_CLIENT_ID environment variable not set\n"
    "\n"
    "Configure in MCP server config:\n"
    '  "env": { "ACCESS_CLIENT_ID": "external_1" }\n'
    "\n"
    "Valid client IDs are slot IDs from MK governance:\n"
    "  external_1, external_2, external_3 (external desktop clients)\n"
    "  internal_0, internal_2, internal_3 (internal/local clients)\n"
)


class TestMCPMainEntry:
    """The stdio entry `main()` through `build_mcp_server`: the refusals keep
    their exit code and stderr text, and the server it runs serves exactly the
    client's projection with the fingerprint a direct registration yields."""

    @pytest.mark.parametrize(
        "client_id, anchor, revoke, expected",
        [
            (None, None, (), 'missing_client_id'),
            ('external_1', 'bad-anchor', (), 'anchor_refused'),
            ('external_1', 'good-anchor', (), 'full_grant'),
            ('external_1', 'good-anchor', ('write',), 'reduced_grant'),
        ],
        ids=['missing_client_id', 'anchor_refused', 'full_grant', 'reduced_grant'],
    )
    def test_main_refuses_or_runs_the_projected_server(
        self, temp_workspace, monkeypatch, capsys, caplog,
        client_id, anchor, revoke, expected,
    ):
        governance_db = temp_workspace['governance_db']
        seed_anchor_binding(governance_db, 'external_1', 'good-anchor')
        for kind in revoke:
            GovernanceTooling(governance_db).revoke_grant(
                'external_1', 'file_access', kind, actor='test')
        if client_id is None:
            monkeypatch.delenv('ACCESS_CLIENT_ID', raising=False)
        else:
            monkeypatch.setenv('ACCESS_CLIENT_ID', client_id)

        built = []
        real_init = MCPAdapter.__init__

        def _init(self, cid):
            # main() passes only the client id; the store paths are the
            # fixture's, the anchor stands in for ACCESS_ADAPTER_ANCHOR.
            built.append(self)
            real_init(self, cid, mk_db_path=governance_db,
                      data_dir=temp_workspace['data_dir'],
                      access_adapter_anchor=anchor)

        ran = []
        caplog.set_level(logging.INFO, logger=mcp_adapter_module.__name__)
        with patch.object(MCPAdapter, '__init__', _init), \
                patch.object(mcp_adapter_module, 'Path') as mock_path, \
                patch.object(FastMCP, 'run', autospec=True,
                             side_effect=lambda server, *a, **k: ran.append((server, a, k))):
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            if expected in ('missing_client_id', 'anchor_refused'):
                with pytest.raises(SystemExit) as exit_info:
                    mcp_adapter_module.main()
                assert exit_info.value.code == 1
                assert ran == []
                err = capsys.readouterr()
                assert err.out == ''
                if expected == 'missing_client_id':
                    assert err.err == _MISSING_CLIENT_ID_STDERR
                    assert built == []
                else:
                    assert err.err == (
                        "FATAL: Failed to initialize MCP adapter: identity "
                        "resolution failed for 'external_1': BINDING_MISMATCH\n")
                return
            mcp_adapter_module.main()

        messages = [r.getMessage() for r in caplog.records
                    if r.name == mcp_adapter_module.__name__]
        [(server, args, kwargs)] = ran
        assert (args, kwargs) == ((), {})
        [adapter] = built
        projected = adapter.projected_tools()
        served = asyncio.run(server.list_tools())
        assert tuple(t.name for t in served) == projected
        if expected == 'full_grant':
            assert projected == channel_tools()
        else:
            assert set(projected) == _MCP_READS | {'access_edit', 'access_poll'}
        direct = register_tools(FastMCP("Os Access Service"), adapter, projected)
        assert schema_fingerprint(served) == schema_fingerprint(direct)
        assert messages[-2:] == [
            f"MCP schema fingerprint: sha256={schema_fingerprint(direct)} "
            f"tools={len(projected)}",
            f"MCP projection for external_1: {len(projected)} of "
            f"{len(channel_tools())} channel tools",
        ]
        assert capsys.readouterr().out == ''


@pytest.mark.tier_b
@pytest.mark.os_organism_proof("cross.governance_diagnostics.non_vacuity")
class TestMCPGovernanceInit:
    """Adapter initialization and basic enforcement."""

    def test_adapter_initialization(self, mcp_adapter):
        assert mcp_adapter.client_id == 'external_1'
        assert mcp_adapter.client_type == 'external'
        assert not hasattr(mcp_adapter, 'client_limits')
        assert mcp_adapter.client.client_id == 'external_1'

    def test_adapter_has_operation_router(self, mcp_adapter):
        """Adapter composes OperationRouter over the capability gate, the
        AccessService's executor registry and the shared Hub (BL-165 AP-3)."""
        from os_organism.M2.flow.operation_router import OperationRouter
        assert isinstance(mcp_adapter.router, OperationRouter)
        # Router stores them under _-prefixed names per public-API
        # discipline; this test reaches in deliberately to guard the
        # wiring contract.
        assert mcp_adapter.router._registry is mcp_adapter.access_service.executor_registry
        assert mcp_adapter.router._confirmation_hub is mcp_adapter.confirmation_hub
        assert mcp_adapter.router._channel == "mcp"
        # Approvals re-enter the same gate the router decides with.
        assert mcp_adapter.confirmation_hub._gate is mcp_adapter.router.gate


class TestMCPSessionEnforcement:
    """Session gate enforcement for external clients."""

    @pytest.mark.parametrize(
        "call, expect_meta",
        [
            (lambda a: a.handle_list("."), True),
            (lambda a: a.handle_read_preview("test.txt", lines=5), False),
        ],
        ids=['session_enforcement_list_no_session', 'handle_read_preview_no_session'],
    )
    @patch('time.sleep')
    def test_session_enforcement_list_no_session(
        self, mock_sleep, mcp_adapter, call, expect_meta,
    ):
        """External client without session gets session_required (list, read_preview)."""
        result = call(mcp_adapter)
        assert result['status'] == 'session_required'
        if expect_meta:
            assert 'meta' in result


class TestMCPWriteAutoApprove:
    """MCP Write auto-approve respects client settings."""

    @staticmethod
    def _check_write(result, ws):
        assert result['bytes_written'] > 0
        assert (ws / "auto_write.txt").read_text() == "Auto-approved content"

    @staticmethod
    def _check_append(result, ws):
        content = (ws / "append_auto.txt").read_text()
        assert "Original" in content
        assert "Appended" in content

    @staticmethod
    def _check_edit(result, ws):
        assert result['edits_applied'] == 1
        content = (ws / "edit_auto.txt").read_text()
        assert "New Value" in content
        assert "Old Value" not in content

    @staticmethod
    def _check_delete(result, ws):
        assert result['bytes_deleted'] > 0
        assert not (ws / "delete_auto.txt").exists()

    @pytest.mark.parametrize(
        "with_session, seed, call, check",
        [
            (True, None,
             lambda a: a.handle_write("auto_write.txt", "Auto-approved content"),
             '_check_write'),
            (True, ("append_auto.txt", "Original"),
             lambda a: a.handle_append("append_auto.txt", "\nAppended"),
             '_check_append'),
            (True, ("edit_auto.txt", "Old Value\n"),
             lambda a: a.handle_edit(
                 "edit_auto.txt",
                 [{"old_text": "Old Value", "new_text": "New Value"}],
                 dry_run=False,
             ),
             '_check_edit'),
            (False, ("delete_auto.txt", "Delete me"),
             lambda a: a.handle_delete("delete_auto.txt"),
             '_check_delete'),
        ],
        ids=[
            'write_auto_approved_executes_directly',
            'append_auto_approved_executes_directly',
            'edit_auto_approved_executes_directly',
            'delete_auto_approved_executes_directly',
        ],
    )
    def test_write_auto_approved_executes_directly(
        self, mcp_adapter, temp_workspace, with_session, seed, call, check,
    ):
        """write grant auto → write/append/edit/delete execute directly, no pending request."""
        if with_session:
            create_session(mcp_adapter)
        if seed is not None:
            (temp_workspace['workspace'] / seed[0]).write_text(seed[1], encoding='utf-8')
        GovernanceTooling(temp_workspace['governance_db']).set_grant(
            "external_1", "file_access", "write", "auto", actor="test"
        )

        result = call(mcp_adapter)

        assert result['status'] == 'success'
        getattr(self, check)(result, temp_workspace['workspace'])


class TestMCPPolling:
    """Adapter-side polling behavior.

    The denial short-circuit invariant: a denied access decision MUST NOT
    trigger any polling.
    """

    @pytest.mark.tier_b
    @patch('time.sleep')
    def test_no_polling_on_denied(self, mock_sleep, mcp_adapter):
        """T8: Denied read does NOT trigger polling (DR-1)"""
        mcp_adapter.router.gate.precheck = Mock(
            return_value=GateDenial(
                GateReason.CLUSTER_NOT_GRANTED, "external_1", "external"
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

    @pytest.mark.tier_b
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
        # diagnostics suppressed on default body; functional meta stays.
        assert "client_id" not in result
        assert result["meta"] == {"request_id": "req-1"}

    @pytest.mark.tier_b
    def test_handle_poll_target_gone_reason_prefix_survives(self, mcp_adapter):
        """A target_gone integrity failure's reason-prefix marker
        survives projection to the MCP surface (reason-prefix contract, so the
        operator can tell it from a hash mismatch without an enum change)."""
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_poll.return_value = RoutedPollResult(
            outcome="error",
            failure_class="integrity",
            reason=(
                TARGET_GONE_REASON_PREFIX
                + " target existed at approval/materialization time,"
                " absent at execution"
            ),
            diagnostics={"client_id": "external_1"},
            meta={"request_id": "req-1"},
        )

        result = mcp_adapter.handle_poll("req-1")

        assert result["status"] == "error"
        assert result["failure_class"] == "integrity"
        assert result["reason"].startswith(TARGET_GONE_REASON_PREFIX)
        assert "message" not in result

    @pytest.mark.tier_b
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
        # original-read diagnostics suppressed; functional meta stays.
        assert "client_id" not in result
        assert "approval_mode" not in result
        assert result["meta"]["request_created"] is True
        assert result["meta"]["requested_at"] == "t0"
        assert result["meta"]["request_id"] == "session:external_1"
        assert result["meta"]["request_kind"] == "read_session"
        assert result["meta"]["poll_tool"] == "access_poll"

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "poll",
        [
            RoutedPollResult(outcome="denied", reason="session_denied"),
            RoutedPollResult(
                outcome="error", failure_class="operation_failed",
                reason="executor_failed",
            ),
        ],
        ids=["denied", "error"],
    )
    def test_session_required_terminal_poll_keeps_original_reason(
        self, mcp_adapter, poll,
    ):
        """A terminal poll replaces the top-level reason; the read's own reason
        survives as meta.original_reason so the consumer still sees why the
        read stopped in the first place."""
        mcp_adapter._fast_path_poll = Mock(return_value=poll)
        original = RoutedReadResult(
            outcome="session_required",
            reason="no_active_session_pending_approval",
            meta={"request_created": True},
        )

        result = mcp_adapter._handle_session_required(
            "list", MagicMock(), original,
        )

        assert result["status"] == poll.outcome
        assert result["reason"] == poll.reason
        assert result["meta"]["original_reason"] == (
            "no_active_session_pending_approval"
        )

    @pytest.mark.tier_b
    def test_session_required_handoff_emits_pending_approval_signal(
        self, mcp_adapter,
    ):
        """The fresh session-pending-approval read handoff surfaces
        the session.pending_approval Signal in the MCP response body. The still-
        pending path routes through read_to_wire(original) -> project_status_body,
        which serializes wire.signals; original.reason ==
        no_active_session_pending_approval triggers the Part C producer, so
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

        Router is mocked at both entry points: route_capability (the
        generated handlers' one entry, BL-165 AP-5) returns the
        pending RoutedWriteResult, then route_poll resolves to success on
        the first fast-path iteration. The Hub-executed payload comes from
        poll.data and is what the consumer would have gotten from the
        synchronous auto-approve path.
        """
        mcp_adapter.router = MagicMock()
        mcp_adapter.router.route_capability.return_value = RoutedWriteResult(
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
        # write diagnostics suppressed on the default body.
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
        mcp_adapter.router.route_capability.return_value = RoutedWriteResult(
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
        # write diagnostics suppressed; functional meta below stays.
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

    @pytest.mark.tier_b
    @patch('time.sleep')
    def test_fast_path_helper_handles_both_read_and_write_pending(
        self, mock_sleep, mcp_adapter,
    ):
        """_fast_path_poll is symmetric — the same helper
        serves read-session AND write-pending entry paths.

        Verified by triggering the helper from both call sites with a
        common router mock; the helper's loop is shape-stable regardless
        of which kind of pending was passed in.
        """
        mcp_adapter.router = MagicMock()

        # Read-side: handle_read_preview → route_capability returns
        # session_required → _handle_session_required → _fast_path_poll.
        mcp_adapter.router.route_capability.return_value = RoutedReadResult(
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

        # Write-side: handle_write → route_capability returns
        # pending_confirmation → _handle_pending_confirmation → _fast_path_poll.
        mcp_adapter.router.route_capability.return_value = RoutedWriteResult(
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
        """Full read-session cycle: pending → approve → poll-approved → retry."""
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
        """Full write cycle: pending → hub-approve → poll-success with executed payload."""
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
    was silently reset to pending on the next access poll, producing a
    deny -> re-pend infinite loop. The capability gate's read authorization
    respects a SESSION_REQUEST_DENY_GRACE_SECONDS window during which it returns
    denied/session_request_recently_denied; after the window the stale
    denied row is cleared and a fresh pending request is created.
    """

    @staticmethod
    def _authorize_read(mcp_adapter):
        gate = mcp_adapter.router.gate
        pre = gate.precheck("external_1", "read_preview", channel="mcp")
        return gate.authorize(pre)

    def test_read_denies_during_grace_window(self, mcp_adapter):
        """Within the grace window after a denial, the gate returns
        denied with reason 'session_request_recently_denied' and does NOT
        create a new pending request.
        """
        store = mcp_adapter.access_service.session_request_store
        
        # Establish a denied state
        store.upsert(client_id="external_1", source_ip="unknown")
        assert store.deny("external_1") is True
        assert store.count() == 0  # no pending
        
        # read authorization during grace window
        decision = self._authorize_read(mcp_adapter)

        assert decision.status == "denied"
        assert decision.reason.value == "session_request_recently_denied"
        assert "denied_at" in decision.meta
        assert "grace_seconds" in decision.meta
        assert "retry_after_seconds" in decision.meta
        
        # Crucially: NO new pending request was created
        assert store.count() == 0

    def test_read_creates_new_pending_after_grace_expires(self, mcp_adapter):
        """Once the grace window has elapsed, the stale denied row is
        cleared and a fresh pending session_request is created.
        """
        store = mcp_adapter.access_service.session_request_store
        
        # Establish a denied state
        store.upsert(client_id="external_1", source_ip="unknown")
        assert store.deny("external_1") is True
        
        # Simulate elapsed grace by patching the grace constant to 0
        with patch.object(
            gate_module,
            "SESSION_REQUEST_DENY_GRACE_SECONDS",
            0
        ):
            decision = self._authorize_read(mcp_adapter)
        
        # New pending request was created
        assert decision.status == "session_required"
        assert store.count() == 1
        
        # The pending row is fresh (status='pending', not the stale denied row)
        pending = store.get("external_1")
        assert pending is not None
        assert pending.status == "pending"

    def test_read_unaffected_when_no_prior_denial(self, mcp_adapter):
        """Regression: with no prior denial, the gate creates a pending
        session_request as before. The grace logic is invisible on the
        normal path.
        """
        store = mcp_adapter.access_service.session_request_store
        
        assert store.count() == 0
        assert store.get_latest_denial("external_1") is None
        
        decision = self._authorize_read(mcp_adapter)

        assert decision.status == "session_required"
        assert store.count() == 1


# TestMCPResponseDiagnostics
# MCP tool responses carry the 6 diagnostic fields
# (client_id, resolved_path, client_workspace_root,
# requested_path_kind, approval_mode, approval_outcome) symmetrically
# with the HTTP success path (decision_to_http + diagnostics_dict).


@pytest.mark.tier_b
@pytest.mark.os_organism_proof("cross.governance_diagnostics.oracle.file_service")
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
        """An auto-approved read on the default MCP surface (no
        OS_ORGANISM_MCP_DEBUG) keeps the file payload but omits all 6 audit
        diagnostic keys (approval_mode/outcome, client_id, resolver fields).

        Uses internal_2 (read grant auto, write grant confirmation)
        per the canonical fixture in conftest.make_test_governance_db.
        """
        env_patch = {
            'ACCESS_CLIENT_ID': 'internal_2',
        }
        with patch.dict('os.environ', env_patch):
            with patch('os_organism.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'internal_2',
                    mk_db_path=temp_workspace['governance_db'],
                    data_dir=temp_workspace['data_dir'],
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
        """With OS_ORGANISM_MCP_DEBUG set, the same read brings the audit
        diagnostics back onto the MCP body (server-ENV debug switch, read once
        at adapter init)."""
        env_patch = {
            'ACCESS_CLIENT_ID': 'internal_2',
            'OS_ORGANISM_MCP_DEBUG': '1',
        }
        with patch.dict('os.environ', env_patch):
            with patch('os_organism.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = temp_workspace['workspace']
                adapter = MCPAdapter(
                    'internal_2',
                    mk_db_path=temp_workspace['governance_db'],
                    data_dir=temp_workspace['data_dir'],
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
    """Write fast-path must follow the TERMINAL operator decision onto
    approval_outcome. routed.diagnostics carries the 202 snapshot ('pending');
    a terminal reject/approve overrides it so a consumer reading approval_outcome
    (not just status) sees the real outcome. Regression guard for the governance
    smoke finding (rejected write reported approval_outcome=pending).
    """

    @pytest.mark.parametrize(
        "poll, expected_outcome, rejected_row",
        [
            (RoutedPollResult(outcome="rejected", reason="operator_rejected"),
             "rejected", True),
            (RoutedPollResult(outcome="success", data={"status": "executed"}),
             "approved", False),
        ],
        ids=[
            'rejected_overrides_pending_approval_outcome',
            'success_overrides_pending_approval_outcome',
        ],
    )
    def test_rejected_overrides_pending_approval_outcome(
        self, mcp_adapter, poll, expected_outcome, rejected_row,
    ):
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
            return_value=poll,
        ):
            resp = mcp_adapter._handle_pending_confirmation(routed)
        # approval_outcome is set explicitly by the adapter (functional terminal
        # decision), so it survives even though audit diagnostics are suppressed.
        assert resp["approval_outcome"] == expected_outcome
        if rejected_row:
            assert resp["status"] == "rejected"
            assert resp["reason"] == "operator_rejected"
            # the 202-snapshot diagnostics are suppressed on the default body.
            assert "resolved_path" not in resp


# TestMCPWireMapping
# Wire mapping helpers translate RoutedReadResult into MCP tool response
# shape. Helpers are tested with synthetic RoutedReadResult values; full
# integration through the handlers is covered by the per-handler tests.


@pytest.mark.tier_b
class TestMCPWireMapping:
    """Wire-mapping helpers: success, error, session_required terminal."""

    def test_build_success_response_keeps_data_omits_diagnostics(self, mcp_adapter):
        """Success response carries status + data fields; audit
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
        """Debug: with include_audit set, the helper restores diagnostics."""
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
        are omitted on the default body."""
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

    @pytest.mark.parametrize(
        "routed, reason, extra_diag_key",
        [
            (RoutedReadResult(
                outcome="denied",
                reason="boundary_violation",
                diagnostics={
                    "resolved_path": "/abs/x",
                    "approval_mode": "auto",
                },
            ), "boundary_violation", "approval_mode"),
            (RoutedWriteResult(
                outcome="denied",
                reason="path_validation_error",
                diagnostics={
                    "resolved_path": "/abs/x",
                    "race_after_access_check": True,
                },
            ), "path_validation_error", "race_after_access_check"),
        ],
        ids=[
            'build_denied_response_shape_stable_for_read',
            'build_denied_response_shape_stable_for_write',
        ],
    )
    def test_build_denied_response_shape_stable_for_read(
        self, mcp_adapter, routed, reason, extra_diag_key,
    ):
        """_build_denied_response keeps the denied functional shape
        (status, reason) for read and write alike (read+write share); audit
        diagnostics omitted by default."""
        response = mcp_adapter._build_denied_response(routed)

        assert response["status"] == "denied"
        assert response["reason"] == reason
        assert "resolved_path" not in response
        assert extra_diag_key not in response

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

    @pytest.mark.parametrize(
        "routed, expected, absent",
        [
            (RoutedWriteResult(
                outcome="success",
                data={"path": "x.txt", "bytes_written": 12},
                diagnostics={"resolved_path": "/abs/x.txt"},
            ), {"status": "success", "path": "x.txt", "bytes_written": 12}, ()),
            (RoutedWriteResult(
                outcome="denied",
                reason="boundary_violation",
                diagnostics={"resolved_path": "/abs/x"},
            ), {"status": "denied", "reason": "boundary_violation"}, ()),
            (RoutedWriteResult(
                outcome="error",
                failure_class="s1_unavailable",
                diagnostics={"resolved_path": "/abs/x"},
            ), {"status": "error", "failure_class": "s1_unavailable",
                "reason": "s1_unavailable"}, ("message",)),
        ],
        ids=[
            'routed_write_to_mcp_response_dispatches_success',
            'routed_write_to_mcp_response_dispatches_denied',
            'routed_write_to_mcp_response_dispatches_error',
        ],
    )
    def test_routed_write_to_mcp_response_dispatches_success(
        self, mcp_adapter, routed, expected, absent,
    ):
        """Success/denied/error route through _build_success/denied/error_response."""
        response = mcp_adapter._routed_write_to_mcp_response(routed)

        for key, value in expected.items():
            assert response[key] == value
        for key in absent:
            assert key not in response
        assert "resolved_path" not in response  # audit omitted by default


class TestF3AccessServiceFailureSmoke:
    """F3 smoke for AccessService failure.

    End-to-end integration: when the capability gate's precheck
    raises a generic exception (Service-Outage simulation), the routed
    read path must surface failure_class=s1_unavailable on the MCP wire
    and no file operation must be attempted.

    Complements test_build_error_response_surfaces_failure_class (which
    exercises the wire mapper with a synthetic RoutedReadResult) by
    driving the full adapter -> router -> gate path from
    handle_read_preview down. The router converts the exception to an
    error RoutedReadResult with _FC_S1_UNAVAILABLE; the adapter's wire
    mapper renders it as the documented error response.
    """

    def test_gate_exception_surfaces_s1_unavailable(self, mcp_adapter):
        """gate.precheck raises -> wire response carries
        status=error, failure_class=s1_unavailable, and no file_ops call
        leaks through."""
        # Patch precheck on the live gate the router holds.
        mcp_adapter.router.gate.precheck = Mock(
            side_effect=RuntimeError("simulated S1 outage"),
        )
        # Guard against any file_ops leakage on the failure path.
        mcp_adapter.file_ops.read_preview = Mock(
            side_effect=AssertionError(
                "file_ops.read_preview must not be called when "
                "the gate fails"
            ),
        )

        result = mcp_adapter.handle_read_preview("test.txt", lines=5)

        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        # reason replaces the old MCP-only message rename.
        assert result["reason"] == "s1 unavailable"
        assert "message" not in result
        # the gate was hit exactly once; file_ops was not hit at all.
        assert mcp_adapter.router.gate.precheck.call_count == 1
        mcp_adapter.file_ops.read_preview.assert_not_called()

    @pytest.mark.parametrize("handler_name,handler_args", [
        ("handle_write", ("target.txt", "new content")),
        ("handle_append", ("target.txt", "appended")),
        ("handle_delete", ("target.txt",)),
        ("handle_edit", ("target.txt", [{"old_text": "a", "new_text": "b"}])),
    ])
    def test_gate_exception_surfaces_s1_unavailable_on_writes(
        self, mcp_adapter, handler_name, handler_args,
    ):
        """F3 smoke (write side).

        gate.precheck raises -> wire response carries
        status=error, failure_class=s1_unavailable; AND no file_ops
        mutation method is called; AND confirmation_hub.create_request
        is not called. Side-effect freedom is the second leg of the
        smoke per ChatGPT review: a pretty error wire with a chainsaw
        running behind it would still be a failure.
        """
        mcp_adapter.router.gate.precheck = Mock(
            side_effect=RuntimeError("simulated S1 outage"),
        )
        # Guard all four write-path file_ops methods. edit_file is the
        # router's pure validation/materialization step on the edit path;
        # it must also not run when the gate fails.
        for method_name in (
            "write_file", "append_file", "delete_file", "edit_file",
        ):
            setattr(
                mcp_adapter.file_ops, method_name,
                Mock(side_effect=AssertionError(
                    f"file_ops.{method_name} must not be called when "
                    f"the gate fails"
                )),
            )
        # Guard the hub: a pending request must not be created either.
        mcp_adapter.confirmation_hub.create_request = Mock(
            side_effect=AssertionError(
                "confirmation_hub.create_request must not be called "
                "when the gate fails"
            ),
        )

        handler = getattr(mcp_adapter, handler_name)
        result = handler(*handler_args)

        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert result["reason"] == "s1_unavailable"
        assert "message" not in result
        assert mcp_adapter.router.gate.precheck.call_count == 1
        mcp_adapter.file_ops.write_file.assert_not_called()
        mcp_adapter.file_ops.append_file.assert_not_called()
        mcp_adapter.file_ops.delete_file.assert_not_called()
        mcp_adapter.file_ops.edit_file.assert_not_called()
        mcp_adapter.confirmation_hub.create_request.assert_not_called()


class TestMCPWriteUnifiedPath:
    """L4 evidence: auto and pending writes share one WriteExecutor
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

        # Pending path first (external_1 default write grant: confirmation).
        pend = mcp_adapter.handle_write("eq_pending.txt", content)
        assert pend['status'] == 'pending_confirmation'
        request_id = pend['meta']['request_id']
        mcp_adapter.confirmation_hub.approve_request(
            request_id,
            approved_by="test_operator",
        )

        # Auto path: flip the same client to write auto-approve.
        GovernanceTooling(temp_workspace['governance_db']).set_grant(
            "external_1", "file_access", "write", "auto", actor="test",
        )
        auto = mcp_adapter.handle_write("eq_auto.txt", content)
        assert auto['status'] == 'success'

        pending_bytes = (temp_workspace['workspace'] / "eq_pending.txt").read_text()
        auto_bytes = (temp_workspace['workspace'] / "eq_auto.txt").read_text()
        assert pending_bytes == auto_bytes == content
