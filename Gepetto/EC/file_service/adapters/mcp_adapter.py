# ---
# Header_Standard: "V1.4"
# Title: "Access Service MCP Adapter"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.MCPAdapter"
# FilePath: "Gepetto/EC/file_service/adapters/mcp_adapter.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   MCP server adapter for external LLM clients (Claude, ChatGPT).
#   Provides file operations with session and policy enforcement.
#   Uses central AccessService.check_access() for governance.
# Version: "0.3.0"
# DocID: "b2c3d4e5f6a7889012345678901234bc"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.AccessService"
#   - "Gepetto.M2.Flow.OperationRouter"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn:
#   - "pip:fastmcp@2.14.0"
# ---

"""
MCP Adapter for Access Service

Provides MCP server for external LLM clients (Claude Desktop, ChatGPT Desktop).

Read Tools:
- access_list: List directory contents
- access_read_preview: Read first N lines
- access_read_tail: Read last N lines
- access_read_range: Read line range
- access_read_multi: Read first N lines of multiple files
- access_search_content: Grep-like content search
- access_tree: Recursive directory tree

Write Tools:
- access_write: Overwrite file (requires confirmation)
- access_append: Append to file (requires confirmation)
- access_edit: Search-and-replace edits (requires confirmation)
- access_delete: Delete file (requires confirmation)

Security:
- Session-based read approval for external clients
- Path validation (CRITICAL!)
- Output limits (max_lines, max_bytes)
"""

import sys
import os
import time
from pathlib import Path
from typing import Optional

# FastMCP
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

# Same-domain imports: EC/file_service
from ..access_service import AccessService
from ..file_ops import EditOperation

# Cross-domain imports: M2 components
from Gepetto.M2.flow.operation_params import (
    DeleteParams,
    EditDryRunParams,
    EditParams,
    ListParams,
    ReadFileParams,
    ReadParams,
    ReadPreviewParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    TreeParams,
    WriteContentParams,
)
from Gepetto.M2.flow.operation_router import (
    OperationRouter,
    RoutedPollResult,
    RoutedReadResult,
)


# Per-action MCP tool annotations (BL-070 AP-C). The 8 read tools share
# one read-only instance; writes differ only in destructiveHint (append
# is non-destructive). access_poll is not a file action and keeps its
# inline annotation. edit_dry_run is the dry_run flag on access_edit,
# not a tool -> registry-only, no entry here.
_READ_ONLY_ANNOTATION = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
_MCP_ANNOTATIONS: dict[str, ToolAnnotations] = {
    "read": _READ_ONLY_ANNOTATION,
    "list": _READ_ONLY_ANNOTATION,
    "read_preview": _READ_ONLY_ANNOTATION,
    "read_tail": _READ_ONLY_ANNOTATION,
    "read_range": _READ_ONLY_ANNOTATION,
    "search_content": _READ_ONLY_ANNOTATION,
    "read_multi": _READ_ONLY_ANNOTATION,
    "tree": _READ_ONLY_ANNOTATION,
    "write": ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ),
    "append": ToolAnnotations(
        readOnlyHint=False, destructiveHint=False,
        idempotentHint=False, openWorldHint=False,
    ),
    "edit": ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ),
    "delete": ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ),
}


class MCPAdapter:
    """
    MCP Adapter for Access Service
    
    Coordinates between FastMCP and Access Service components.
    """
    
    # BL-058 AP-6.1 — Fast-Path polling configuration.
    # The adapter holds a short server-side fast-path on top of the
    # consumer-poll model: if approval lands within FAST_PATH_MAX_SECONDS
    # the response is the transparent terminal (success / denied / error);
    # otherwise the adapter returns a structured Pending response with
    # `meta.poll_tool = "access_poll"` and the consumer takes over polling.
    #
    # Read=3s / Write=5s retry_after hints reflect the typical operator
    # latency: read-session approvals are binary clicks; write approvals
    # often require content review.
    FAST_PATH_MAX_SECONDS = 5
    FAST_PATH_POLL_INTERVAL = 1
    RETRY_AFTER_READ_SECONDS = 3
    RETRY_AFTER_WRITE_SECONDS = 5
    
    def __init__(
        self,
        client_id: str,
        mk_db_path: Optional[Path] = None,
    ):
        """
        Initialize MCP Adapter.
        
        Args:
            client_id:  Client identifier from ACCESS_CLIENT_ID env var
            mk_db_path: Optional path to MK/governance.db. If None, the
                        AccessService resolves to the repo-relative
                        default. Tests pass an ephemeral governance.db
                        built by ``make_test_governance_db``.
        """
        self.client_id = client_id
        
        # Load configuration
        config_path = Path(__file__).parent.parent / "config"
        self.access_service = AccessService(config_path, mk_db_path=mk_db_path)
        
        # JIT config freshness tracking
        self._config_yaml_path = config_path / "service.yaml"
        self._last_config_sig = self._get_config_signature()
        
        # Get client via MKStore. The client snapshot is read directly
        # from governance.db.
        self.client = self.access_service.mk_store.get_client(client_id)
        if self.client is None or self.client.display_name is None:
            raise ValueError(f"Unknown or unoccupied client_id: {client_id}")
        
        self.client_type = self.client.client_type
        
        # Get client limits via central method.
        self.client_limits = self.access_service.get_client_limits(client_id)
        
        # Get components
        self.file_ops = self.access_service.file_ops
        self.confirmation_hub = self.access_service.confirmation_hub

        # Operation router (BL-058 AP-4.2): one router per adapter
        # process, sharing the three dependencies above. Rebuilt by
        # _ensure_config_freshness when file_ops is replaced.
        self.router = OperationRouter(
            access_service=self.access_service,
            file_ops=self.file_ops,
            confirmation_hub=self.confirmation_hub,
        )
    
    # ========================================================================
    # JIT Config Freshness
    # ========================================================================
    
    def _get_config_signature(self) -> tuple:
        """
        Get (mtime, size) signature of service.yaml.
        
        Uses tuple for robustness against Windows FS mtime resolution edge cases.
        """
        try:
            st = self._config_yaml_path.stat()
            return (st.st_mtime, st.st_size)
        except FileNotFoundError:
            return (0.0, 0)
    
    def _ensure_config_freshness(self):
        """
        JIT freshness check — called before every tool execution.
        
        Synchronous, thread-safe (runs in same execution flow as tool).
        os.stat() is cheap and OS-cached on local FS; overhead negligible
        compared to file ops.
        
        Fail-open: on reload error, keeps old config and logs warning.
        """
        current_sig = self._get_config_signature()
        if current_sig != self._last_config_sig:
            old_root = str(self.access_service.workspace_root)
            
            try:
                # Reload config + rebuild all components
                self.access_service.reload_config()
                
                # Refresh ALL cached references.
                # MCPAdapter caches exactly: file_ops, client_limits, client.
                # No other AccessService refs are held locally.
                self.file_ops = self.access_service.file_ops
                self.client_limits = self.access_service.get_client_limits(self.client_id)
                self.client = self.access_service.mk_store.get_client(self.client_id)

                # Rebuild the router so it points at the new file_ops
                # instance. access_service and confirmation_hub stay
                # identity-stable across reload (confirmation_hub is
                # re-wired in place, not re-instantiated).
                self.router = OperationRouter(
                    access_service=self.access_service,
                    file_ops=self.file_ops,
                    confirmation_hub=self.confirmation_hub,
                )
                
                self._last_config_sig = current_sig
                
                new_root = str(self.access_service.workspace_root)
                if old_root != new_root:
                    print(f"MCP Adapter: workspace root changed {old_root} → {new_root}",
                          file=sys.stderr, flush=True)
            except Exception as e:
                # Fail-open: keep old config, log warning, continue serving
                print(f"MCP Adapter: reload_config failed, keeping old config: {e}",
                      file=sys.stderr, flush=True)
    
    # ========================================================================
    # All governance now handled by OperationRouter.route_read / route_write
    # (BL-058). Adapter holds AccessService only for bootstrap/reload.
    # ========================================================================

    # ============================================================================
    # Approval Polling — read-only observation of pending_confirmation
    # states; never creates or modifies approvals. Session-required polling
    # now lives in _handle_session_required (read path goes through router).
    # ============================================================================

    # ============================================================================
    # BL-058 AP-6.1 — Fast-Path Polling + Consumer-Poll
    # ============================================================================
    #
    # Polling lives in two places now:
    #
    #   1. Server-side fast-path (this section) — a short, in-call loop
    #      bounded by FAST_PATH_MAX_SECONDS. Resolves transparently into
    #      success / denied / error for the typical "operator clicks
    #      within seconds" case. On timeout, the adapter returns a
    #      structured Pending response and hands control back to the
    #      consumer.
    #
    #   2. Consumer-side poll (via access_poll tool) — the LLM consumer
    #      polls explicitly using the request_id returned in the Pending
    #      response. Each poll is a single zero-state call into
    #      OperationRouter.route_poll; the router consults the existing
    #      backing stores and reports current state.
    #
    # The fast-path is a transparency-and-token-efficiency UX choice for
    # the MCP transport: small LLMs benefit from skipping a round-trip
    # when approval is fast. HTTP-Adapter (BL-070) makes its own UX
    # decision (likely no fast-path).

    def _fast_path_poll(
        self,
        request_id: str,
        retry_interval: int,
    ) -> RoutedPollResult:
        """Short server-side poll loop, bounded by FAST_PATH_MAX_SECONDS.

        Symmetric across read-session and write-pending: both anchor
        types flow through OperationRouter.route_poll, which dispatches
        on the request_id prefix internally. Returns the most recent
        RoutedPollResult; the caller distinguishes terminal vs
        still-pending and builds the wire response accordingly.

        The retry_interval parameter exists so callers can tune the poll
        cadence per anchor type if needed; the default semantics are
        "poll every retry_interval seconds for up to FAST_PATH_MAX_SECONDS".
        Today both call sites pass FAST_PATH_POLL_INTERVAL (1s), giving
        five polls before timeout.
        """
        elapsed = 0
        # Initial state: assume still pending (the caller has just
        # observed a session_required / pending_confirmation outcome).
        # Concrete outcome is rewritten on each loop iteration.
        result: RoutedPollResult = RoutedPollResult(outcome="session_required")
        while elapsed < self.FAST_PATH_MAX_SECONDS:
            time.sleep(retry_interval)
            elapsed += retry_interval

            result = self.router.route_poll(self.client_id, request_id)

            # Terminal in either direction — stop polling.
            if result.outcome not in (
                "session_required",
                "pending_confirmation",
            ):
                print(
                    f"MCP Adapter: fast-path poll resolved -> "
                    f"{result.outcome} after {elapsed}s",
                    file=sys.stderr, flush=True,
                )
                return result

        print(
            f"MCP Adapter: fast-path poll timeout after {elapsed}s "
            f"(consumer-poll handoff)",
            file=sys.stderr, flush=True,
        )
        return result

    # ============================================================================
    # Wire Mapping: RoutedReadResult → MCP Tool Response
    # ============================================================================

    def _routed_read_to_mcp_response(
        self,
        routed: RoutedReadResult,
        action: str,
        params: ReadParams,
    ) -> dict:
        """Central mapper from RoutedReadResult to MCP-tool-response shape.

        Routing-logic terminal outcomes (success/denied/error) flow to
        small build helpers. session_required triggers in-place fast-path
        polling via _handle_session_required, which itself terminates by
        building a final response — no recursion into this mapper.

        BL-058 AP-4.4. The action + params arguments enable transparent
        re-routing from the fast-path helper on approved session without
        param reconstruction (OQ-A) and let _build_success_response
        inject params.path when the underlying file_ops method does not
        include it in its data (FileOpResult-based reads: read_preview /
        read_tail / read_range).
        """
        if routed.outcome == "success":
            return self._build_success_response(routed, params=params)
        if routed.outcome == "denied":
            return self._build_denied_response(routed)
        if routed.outcome == "session_required":
            return self._handle_session_required(action, params)
        # outcome == "error"
        return self._build_error_response(routed)

    def _build_denied_response(self, routed) -> dict:
        """Compose a denied response shared by read + write paths.

        BL-058 AP-5.2. The denied wire shape is identical across read,
        write, and the session-poll terminal-denied branch: status,
        optional reason, then diagnostics flattened on top. Extracted
        from the read-inline form to remove the duplicate occurrence in
        _handle_session_required and to let write handlers share the
        same compose path.
        """
        response: dict = {"status": "denied"}
        if routed.reason is not None:
            response["reason"] = routed.reason
        response.update(routed.diagnostics or {})
        return response

    def _build_success_response(
        self,
        routed,
        params=None,
    ) -> dict:
        """Compose a success response with explicit merge order.

        Shared by read + write paths (BL-058 AP-5.2). Order: status →
        data → path-from-params (if missing) → diagnostics. On
        collisions, diagnostics keys win. Known collision set today:
        empty (data and diagnostics carry disjoint keys).

        The path injection covers FileOpResult-returning reads
        (read_preview / read_tail / read_range) whose data does not
        carry path. Write data always carries path, so the injection is
        a no-op there. Skipped when data already provides path or
        params has no path attribute (e.g. ReadMultiParams or none).
        """
        response: dict = {"status": "success"}
        response.update(routed.data or {})
        if (
            params is not None
            and "path" not in response
            and hasattr(params, "path")
        ):
            response["path"] = params.path
        response.update(routed.diagnostics or {})
        return response

    def _build_error_response(self, routed) -> dict:
        """Compose an error response with failure_class surfaced.

        Shared by read + write paths. BL-058 AP-4.4 / OQ-B: failure_class
        must be visible on the wire so the F3 smoke can assert
        s1_unavailable end-to-end. The wider response-vocabulary
        consolidation is BL-05Z work; this is debug-surfacing, not
        vocabulary design.
        """
        response: dict = {
            "status": "error",
            "message": routed.reason or routed.failure_class or "operation_failed",
            "failure_class": routed.failure_class,
        }
        response.update(routed.diagnostics or {})
        return response

    def _routed_write_to_mcp_response(self, routed) -> dict:
        """Central mapper from RoutedWriteResult to MCP-tool-response shape.

        BL-058 AP-5.2. Symmetric to _routed_read_to_mcp_response but
        without action/params: the write-side fast-path polls the Hub
        by request_id and returns terminal results to the caller
        directly — no re-routing context needed. The three-field
        contract (data/diagnostics/meta) is consumed entirely from
        `routed`.
        """
        if routed.outcome == "success":
            return self._build_success_response(routed)
        if routed.outcome == "denied":
            return self._build_denied_response(routed)
        if routed.outcome == "pending_confirmation":
            return self._handle_pending_confirmation(routed)
        # outcome == "error"
        return self._build_error_response(routed)

    def _handle_pending_confirmation(self, routed) -> dict:
        """Drive the write-side fast-path polling for pending_confirmation.

        BL-058 AP-6.1. Runs the server-side fast-path via _fast_path_poll
        and dispatches on the terminal outcome:

          - success / rejected / expired / error: build the terminal
            wire response transparently (the consumer sees the same
            shape it would on the synchronous auto-approve path).
          - still pending after FAST_PATH_MAX_SECONDS: build the
            structured Pending response and hand control to the
            consumer (access_poll).

        Asymmetric to _handle_session_required (read side): no
        re-routing of the original write call is needed — the Hub holds
        the materialized operation and executes it on approval, so the
        success outcome from route_poll already carries the executed
        OperationResult payload.
        """
        poll = self._fast_path_poll(
            routed.request_id,
            self.FAST_PATH_POLL_INTERVAL,
        )

        if poll.outcome == "success":
            # The Hub-executed OperationResult lives in poll.data.
            # Merge the original write diagnostics so the consumer
            # sees the same diagnostic surface as the synchronous
            # auto-approve path.
            response = dict(poll.data or {})
            response.update(routed.diagnostics or {})
            return response
        if poll.outcome == "rejected":
            return {
                "status": "rejected",
                "reason": poll.reason,
                **(routed.diagnostics or {}),
            }
        if poll.outcome == "expired":
            return {
                "status": "expired",
                **(routed.diagnostics or {}),
            }
        if poll.outcome == "error":
            return {
                "status": "error",
                "failure_class": poll.failure_class,
                "message": poll.reason or poll.failure_class or "operation_failed",
                **(routed.diagnostics or {}),
            }

        # Still pending after fast-path timeout — consumer takes over.
        return self._build_pending_response(routed)

    def _build_pending_response(self, routed) -> dict:
        """Compose a write-side pending_confirmation response for consumer-poll.

        BL-058 AP-6.1. The wire payload now carries the consumer-poll
        contract in meta:
          - request_id          : Hub-issued UUID, the polling anchor
          - request_kind        : 'write_operation' (explicit
                                  discriminator; consumers don't infer
                                  from request_id syntax)
          - retry_after_seconds : suggested cadence for consumer-poll
          - poll_tool           : 'access_poll' (MCP-specific; HTTP
                                  uses poll_endpoint in BL-070)

        Existing routed.data / routed.meta payloads are preserved (edit
        pending carries diff + edits_applied in data; all pending kinds
        carry expires_in_minutes in meta).
        """
        meta: dict = dict(routed.meta or {})
        meta.update({
            "request_id": routed.request_id,
            "request_kind": "write_operation",
            "retry_after_seconds": self.RETRY_AFTER_WRITE_SECONDS,
            "poll_tool": "access_poll",
        })
        return {
            "status": "pending_confirmation",
            **(routed.data or {}),
            **(routed.diagnostics or {}),
            "meta": meta,
        }

    def _handle_session_required(
        self,
        action: str,
        params: ReadParams,
    ) -> dict:
        """Drive the read-side fast-path polling for session_required.

        BL-058 AP-6.1. Runs the server-side fast-path via _fast_path_poll
        on the synthetic session anchor and dispatches on the terminal
        outcome:

          - approved: re-route the original read through route_read so
                     the now-active session resolves to the real file
                     content. This is the transparent-success path —
                     the consumer never sees the intermediate approved
                     state. (Token efficiency for both small and large
                     LLMs.)
          - denied / error: build the terminal wire response
                     transparently.
          - still pending after FAST_PATH_MAX_SECONDS: build the
                     structured Pending response and hand control to
                     the consumer (access_poll).

        The synthetic request_id 'session:<client_id>' encodes the
        polling anchor; route_poll dispatches on the prefix to the
        session-store path.
        """
        request_id = f"session:{self.client_id}"
        poll = self._fast_path_poll(
            request_id,
            self.FAST_PATH_POLL_INTERVAL,
        )

        if poll.outcome == "approved":
            # Transparent re-routing: the consumer asked to read a file;
            # the session is now active; we deliver the file content as
            # the response, exactly as if the session had been there from
            # the start. This skips a consumer-side round-trip on the
            # common fast-approval path.
            routed = self.router.route_read(self.client_id, action, params)
            return self._routed_read_to_mcp_response(routed, action, params)
        if poll.outcome == "denied":
            return {
                "status": "denied",
                "reason": poll.reason,
            }
        if poll.outcome == "error":
            return {
                "status": "error",
                "failure_class": poll.failure_class,
                "message": poll.reason or poll.failure_class or "operation_failed",
            }

        # Still pending after fast-path timeout — consumer takes over.
        return self._build_session_required_response(poll, request_id)

    def _build_session_required_response(
        self,
        poll: RoutedPollResult,
        request_id: str,
    ) -> dict:
        """Compose a read-side session_required response for consumer-poll.

        BL-058 AP-6.1. The wire payload carries the consumer-poll
        contract in meta:
          - request_id          : synthetic 'session:<client_id>' anchor
          - request_kind        : 'read_session' (explicit discriminator)
          - retry_after_seconds : suggested cadence for consumer-poll
          - poll_tool           : 'access_poll'

        Any meta payload from route_poll (e.g. requested_at, reason
        from the underlying session-request store) is preserved.
        """
        meta: dict = dict(poll.meta or {})
        meta.update({
            "request_id": request_id,
            "request_kind": "read_session",
            "retry_after_seconds": self.RETRY_AFTER_READ_SECONDS,
            "poll_tool": "access_poll",
        })
        return {
            "status": "session_required",
            "meta": meta,
        }

    # ============================================================================
    # Consumer Poll Entry — access_poll tool implementation
    # ============================================================================

    def handle_poll(self, request_id: str) -> dict:
        """Handle access_poll tool call.

        BL-058 AP-6.1. Thin wrapper over router.route_poll. The router
        is the single source of truth for poll status across both MCP
        and HTTP transports (BL-070); the adapter only translates the
        RoutedPollResult to the MCP wire shape.

        Wire mapping:
          - approved              : status='approved', meta.repeat_original_call=True
                                    (consumer repeats the original tool call
                                    — sessions are entitlement tokens, not
                                    operation caches)
          - session_required      : status='session_required', meta carries
                                    poll context
          - pending_confirmation  : status='pending_confirmation', meta carries
                                    poll context
          - denied / rejected     : status=<outcome>
          - expired               : status='expired'
          - success               : status='success', data carries the
                                    executed OperationResult payload
          - error                 : status='error', failure_class carries
                                    the structured vocabulary
                                    (ownership_violation is the typical case)
        """
        self._ensure_config_freshness()

        poll = self.router.route_poll(self.client_id, request_id)

        if poll.outcome == "approved":
            return {
                "status": "approved",
                "meta": dict(poll.meta or {}),
            }
        if poll.outcome == "session_required":
            return {
                "status": "session_required",
                "meta": {
                    **(poll.meta or {}),
                    "request_id": request_id,
                    "request_kind": "read_session",
                    "retry_after_seconds": self.RETRY_AFTER_READ_SECONDS,
                    "poll_tool": "access_poll",
                },
            }
        if poll.outcome == "pending_confirmation":
            return {
                "status": "pending_confirmation",
                "meta": {
                    **(poll.meta or {}),
                    "request_id": request_id,
                    "request_kind": "write_operation",
                    "retry_after_seconds": self.RETRY_AFTER_WRITE_SECONDS,
                    "poll_tool": "access_poll",
                },
            }
        if poll.outcome == "denied":
            return {
                "status": "denied",
                "reason": poll.reason,
            }
        if poll.outcome == "rejected":
            return {
                "status": "rejected",
                "reason": poll.reason,
            }
        if poll.outcome == "expired":
            return {
                "status": "expired",
            }
        if poll.outcome == "success":
            return {
                "status": "success",
                **(poll.data or {}),
            }
        # outcome == "error" (ownership_violation, hub_unavailable, ...)
        return {
            "status": "error",
            "failure_class": poll.failure_class,
            "message": poll.reason or poll.failure_class or "operation_failed",
        }
    
    # ============================================================================
    # Read Operations
    # ============================================================================
    
    def handle_list(self, path: str) -> dict:
        """Handle access_list tool call."""
        self._ensure_config_freshness()
        params = ListParams(path=path)
        routed = self.router.route_read(self.client_id, "list", params)
        return self._routed_read_to_mcp_response(routed, "list", params)

    def handle_read(self, path: str) -> dict:
        """Handle access_read tool call."""
        self._ensure_config_freshness()
        params = ReadFileParams(path=path)
        routed = self.router.route_read(self.client_id, "read", params)
        return self._routed_read_to_mcp_response(routed, "read", params)

    def handle_read_preview(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_preview tool call."""
        self._ensure_config_freshness()
        params = ReadPreviewParams(path=path, lines=lines)
        routed = self.router.route_read(self.client_id, "read_preview", params)
        return self._routed_read_to_mcp_response(routed, "read_preview", params)

    def handle_read_tail(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_tail tool call."""
        self._ensure_config_freshness()
        params = ReadTailParams(path=path, lines=lines)
        routed = self.router.route_read(self.client_id, "read_tail", params)
        return self._routed_read_to_mcp_response(routed, "read_tail", params)

    def handle_read_range(self, path: str, start: int, end: int) -> dict:
        """Handle access_read_range tool call."""
        self._ensure_config_freshness()
        params = ReadRangeParams(path=path, start=start, end=end)
        routed = self.router.route_read(self.client_id, "read_range", params)
        return self._routed_read_to_mcp_response(routed, "read_range", params)

    def handle_search_content(self, query: str, path: str = ".",
                              file_pattern: str = "*", max_results: int = 20,
                              context_lines: int = 2) -> dict:
        """Handle access_search_content tool call"""
        self._ensure_config_freshness()
        params = SearchContentParams(
            path=path,
            query=query,
            file_pattern=file_pattern,
            max_results=max_results,
            context_lines=context_lines,
        )
        routed = self.router.route_read(self.client_id, "search_content", params)
        return self._routed_read_to_mcp_response(routed, "search_content", params)

    def handle_read_multi(self, paths: list[str], lines: int = 80) -> dict:
        """Handle access_read_multi tool call.

        Aggregator: iterates over the requested paths and dispatches each
        single read via the router as a read_preview operation. The
        per-path governance check, dispatch, exception mapping, and
        wire-encoding all live in the router + wire mapper; this method
        only owns multi-path aggregation semantics (partial-failure,
        total counts). See BL-058 v2.0 §4.9.
        """
        self._ensure_config_freshness()

        results = []
        for p in paths:
            params = ReadPreviewParams(path=p, lines=lines)
            routed = self.router.route_read(self.client_id, "read_preview", params)
            per_path = self._routed_read_to_mcp_response(
                routed, "read_preview", params,
            )
            # Ensure each per-path entry carries its path even on
            # outcomes where the wire mapper did not set one
            # (denied/error paths leave path absent).
            per_path.setdefault("path", p)
            results.append(per_path)

        return {
            "status": "success",
            "results": results,
            "total_requested": len(paths),
            "total_success": sum(1 for r in results if r["status"] == "success"),
        }

    def handle_tree(self, path: str = ".", max_depth: int = 3,
                     exclude_patterns: list[str] = None) -> dict:
        """Handle access_tree tool call"""
        self._ensure_config_freshness()
        # Preserve the caller's intent: None means "use file_ops default
        # excludes" (__pycache__, .git, etc.), empty list means "no
        # excludes". TreeParams.exclude_patterns carries the same
        # distinction down to the router and file_ops.
        params = TreeParams(
            path=path,
            max_depth=max_depth,
            exclude_patterns=(
                tuple(exclude_patterns) if exclude_patterns is not None else None
            ),
        )
        routed = self.router.route_read(self.client_id, "tree", params)
        return self._routed_read_to_mcp_response(routed, "tree", params)
    # ============================================================================
    # Write Operations
    # ============================================================================
    
    def handle_write(self, path: str, content: str) -> dict:
        """
        Handle access_write tool call.
        
        Thin adapter: delegates all governance, file ops, and pending-
        confirmation orchestration to the OperationRouter. Wire shaping
        and pending-confirmation polling live in the wire-mapper helpers.
        """
        self._ensure_config_freshness()
        params = WriteContentParams(path=path, content=content)
        routed = self.router.route_write(self.client_id, "write", params)
        return self._routed_write_to_mcp_response(routed)
    
    def handle_append(self, path: str, content: str) -> dict:
        """
        Handle access_append tool call.
        
        Thin adapter: delegates to OperationRouter.route_write.
        """
        self._ensure_config_freshness()
        params = WriteContentParams(path=path, content=content)
        routed = self.router.route_write(self.client_id, "append", params)
        return self._routed_write_to_mcp_response(routed)
    
    # ============================================================================
    # Edit Operations
    # ============================================================================
    
    def handle_edit(self, path: str, edits: list[dict], dry_run: bool = False) -> dict:
        """
        Handle access_edit tool call.
        
        Two flows:
          dry_run=True  → read_preview governance, returns preview + diff
          dry_run=False → edit governance (write policy), pending_confirmation
        
        Validation errors are returned BEFORE creating any pending request.
        """
        self._ensure_config_freshness()
        
        # --- Input validation (adapter boundary) ---
        if not isinstance(edits, list) or len(edits) == 0:
            return {"status": "error", "message": "edits must be a non-empty list"}
        
        operations = []
        for i, edit in enumerate(edits):
            if not isinstance(edit, dict):
                return {"status": "error", "message": f"Edit {i}: must be an object"}
            if "old_text" not in edit or "new_text" not in edit:
                return {"status": "error", "message": f"Edit {i}: missing old_text or new_text"}
            if not isinstance(edit["old_text"], str) or not isinstance(edit["new_text"], str):
                return {"status": "error", "message": f"Edit {i}: old_text and new_text must be strings"}
            operations.append(EditOperation(edit["old_text"], edit["new_text"]))
        
        # --- Governance ---
        if dry_run:
            # Dry-run is a state-less read action (BL-058 AP-3.3:
            # edit_dry_run is routed via route_read). The router handles
            # session_gate, in-memory diff materialization, and exception
            # mapping; the adapter only translates wire shape.
            params = EditDryRunParams(path=path, edits=tuple(operations))
            routed = self.router.route_read(
                self.client_id, "edit_dry_run", params,
            )
            response = self._routed_read_to_mcp_response(
                routed, "edit_dry_run", params,
            )
            # Adapter-side wire shaping: dry_run replies historically
            # carry dry_run=True and the diff payload remapped to
            # edits_preview. Preserve that on success.
            if response.get("status") == "success":
                response["dry_run"] = True
                if "edits_applied" in response:
                    response["edits_preview"] = response.pop("edits_applied")
            return response

        else:
            # Write flow: thin delegation to router.route_write with
            # action='edit'. Router materializes content_after via
            # file_ops.edit_file, then auto-approves or pending-creates.
            params = EditParams(path=path, edits=tuple(operations))
            routed = self.router.route_write(self.client_id, "edit", params)
            return self._routed_write_to_mcp_response(routed)
    
    def handle_delete(self, path: str) -> dict:
        """
        Handle access_delete tool call.
        
        Thin adapter: delegates to OperationRouter.route_write.
        """
        self._ensure_config_freshness()
        params = DeleteParams(path=path)
        routed = self.router.route_write(self.client_id, "delete", params)
        return self._routed_write_to_mcp_response(routed)


def main():
    """
    Main entry point for MCP server.
    
    Requires ACCESS_CLIENT_ID environment variable.
    """
    # Check for client ID
    client_id = os.getenv("ACCESS_CLIENT_ID")
    
    if not client_id:
        print("FATAL: ACCESS_CLIENT_ID environment variable not set", file=sys.stderr)
        print("", file=sys.stderr)
        print("Configure in MCP server config:", file=sys.stderr)
        print('  "env": { "ACCESS_CLIENT_ID": "external_1" }', file=sys.stderr)
        print("", file=sys.stderr)
        print("Valid client IDs are slot IDs from MK governance:", file=sys.stderr)
        print("  external_1, external_2, external_3 (external desktop clients)", file=sys.stderr)
        print("  internal_0, internal_2, internal_3 (internal/local clients)", file=sys.stderr)
        sys.exit(1)
    
    # Initialize adapter
    try:
        adapter = MCPAdapter(client_id)
    except Exception as e:
        print(f"FATAL: Failed to initialize MCP adapter: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Create FastMCP server
    mcp = FastMCP("Gepetto Access Service")
    
    # ============================================================================
    # Read Tools
    # ============================================================================
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["list"])
    def access_list(path: str) -> dict:
        """List directory contents for a relative workspace path."""
        return adapter.handle_list(path)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["read"])
    def access_read(path: str) -> dict:
        """Read the complete contents of a file. Path is relative."""
        return adapter.handle_read(path)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["read_preview"])
    def access_read_preview(path: str, lines: int = 80) -> dict:
        """Read the first N lines of a file for a quick preview. Path is relative."""
        return adapter.handle_read_preview(path, lines)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["read_tail"])
    def access_read_tail(path: str, lines: int = 80) -> dict:
        """Read the last N lines of a file. Useful for logs and recent entries."""
        return adapter.handle_read_tail(path, lines)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["read_range"])
    def access_read_range(path: str, start: int, end: int) -> dict:
        """Read a line range from a file. Lines are 1-based and inclusive."""
        return adapter.handle_read_range(path, start, end)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["search_content"])
    def access_search_content(
        query: str,
        path: str = ".",
        file_pattern: str = "*",
        max_results: int = 20,
        context_lines: int = 2,
    ) -> dict:
        """Search for text within files (grep-like). Skips binary files."""
        return adapter.handle_search_content(
            query, path, file_pattern, max_results, context_lines
        )
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["read_multi"])
    def access_read_multi(
        paths: list[str],
        lines: int = 80,
    ) -> dict:
        """Read first N lines of multiple files. Returns partial results on per-file errors."""
        return adapter.handle_read_multi(paths, lines)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["tree"])
    def access_tree(
        path: str = ".",
        max_depth: int = 3,
        exclude_patterns: list[str] = ["__pycache__", ".git", "node_modules", "venv"],
    ) -> dict:
        """Recursive directory tree. Set max_depth to limit traversal."""
        return adapter.handle_tree(path, max_depth, exclude_patterns)
    
    # ============================================================================
    # Write Tools
    # ============================================================================
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["write"])
    def access_write(path: str, content: str) -> dict:
        """Overwrite a file completely. Requires human approval before execution."""
        return adapter.handle_write(path, content)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["append"])
    def access_append(path: str, content: str) -> dict:
        """Append content to an existing file. Requires human approval before execution."""
        return adapter.handle_append(path, content)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["edit"])
    def access_edit(
        path: str,
        edits: list[dict],
        dry_run: bool = False,
    ) -> dict:
        """Apply search-and-replace edits. Set dry_run=True to preview changes without writing."""
        return adapter.handle_edit(path, edits, dry_run)
    
    @mcp.tool(annotations=_MCP_ANNOTATIONS["delete"])
    def access_delete(path: str) -> dict:
        """Delete a file. Requires human approval. Directories not supported."""
        return adapter.handle_delete(path)
    
    # ============================================================================
    # Poll Tool (BL-058 AP-6.1)
    # ============================================================================
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def access_poll(request_id: str) -> dict:
        """Poll the status of a pending operation by request_id.
        
        Use this when a previous tool call returned status='pending_confirmation'
        or status='session_required' with a request_id in meta. Returns the
        current state of the operation.
        
        On approved (read-session): meta.repeat_original_call=True signals
        that you should repeat the original read tool call with the same
        parameters; the now-active session will deliver the file content.
        
        On success (write): the executed operation result is in data.
        On pending: meta.retry_after_seconds suggests when to poll again.
        On denied/rejected/expired/error: terminal, do not retry.
        """
        return adapter.handle_poll(request_id)
    
    # Run server
    mcp.run()


if __name__ == "__main__":
    main()
