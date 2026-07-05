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
#   - "pip:mcp@1.28.1"
# ---

"""MCP server adapter for external LLM clients (Claude/ChatGPT Desktop).

Read tools (list, read, preview, tail, range, multi, search, tree) and
write tools (write, append, edit, delete — all require confirmation).
External-client reads are session-gated; path validation and output
limits (max_lines / max_bytes) apply throughout.
"""

import sys
import os
import time
import inspect
from pathlib import Path
from typing import Optional

# FastMCP
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

# Same-domain imports: EC/file_service
from .. import bounds as BOUNDS
from ..access_service import AccessService
from ..file_ops import EditOperation
from ..identity_resolver import resolve_identity
from Gepetto.MK.governance.identity import Outcome, ResolvedFrom

# Tool catalog leaf (BL-026): single source for MCP tool text + hints.
from Gepetto.EC.contracts.tool_catalog import mcp_docstring, mcp_hint
# Capability manifest (BL-090): Axis-A declaration source. AP-3a pilot drives
# one tool's MCP param signature from here instead of a hand-written signature.
from Gepetto.EC.contracts.capability_manifest import MANIFEST

# Cross-domain imports: M2 components
from Gepetto.M2.flow.operation_params import (
    DeleteParams,
    EditDryRunParams,
    EditParams,
    FindParams,
    ListParams,
    ReadFileParams,
    ReadParams,
    ReadPreviewParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    StatParams,
    TreeParams,
    WriteContentParams,
)
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.M2.flow.routed_results import (
    RoutedPollResult,
    RoutedReadResult,
    batch_preflight_body,
)
from Gepetto.EC.contracts.governance_vocab import ApprovalOutcome
from Gepetto.M2.flow.surface_projection import filter_diagnostics, project_status_body
from Gepetto.M2.flow.wire_renderers import poll_to_wire, read_to_wire


# MCP tool metadata projects from the tool catalog -- the single source
# shared with the worker schema (BL-026 AP-B1). The catalog stays
# stdlib-only, so the hint -> ToolAnnotations mapping (an mcp.types concern)
# lives here, not in the leaf. access_poll also projects from the catalog.
_READ_ONLY_ANNOTATION = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
_WRITE_ANNOTATION = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False,
    idempotentHint=False, openWorldHint=False,
)
_DESTRUCTIVE_ANNOTATION = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True,
    idempotentHint=False, openWorldHint=False,
)


def _bound_error(name: str, value: int, bounds: tuple[int, int]) -> dict:
    low, high = bounds
    return {
        "status": "error",
        "message": f"{name} must be between {low} and {high}; got {value}",
    }


def _len_bound_error(name: str, value: int, bounds: tuple[int, int]) -> dict:
    low, high = bounds
    return {
        "status": "error",
        "message": f"{name} length must be between {low} and {high}; got {value}",
    }


def _env_truthy(value: Optional[str]) -> bool:
    """True for the common truthy ENV spellings. Used to read the net-new
    GEPETTO_MCP_DEBUG server-ENV (AP-7) — never an inbound tool parameter."""
    return value is not None and value.strip().lower() in {"1", "true", "yes", "on"}


def _annotations_for(hint: str) -> ToolAnnotations:
    """Project a catalog mcp_hint into MCP ToolAnnotations."""
    if hint == "read_only":
        return _READ_ONLY_ANNOTATION
    if hint == "write":
        return _WRITE_ANNOTATION
    return _DESTRUCTIVE_ANNOTATION  # "destructive"


def _catalog_meta(name: str) -> dict:
    """description + annotations for one tool, both from the catalog."""
    return {
        "description": mcp_docstring(name),
        "annotations": _annotations_for(mcp_hint(name)),
    }


class MCPAdapter:
    """MCP adapter — coordinates FastMCP with the Access Service / OperationRouter."""
    
    # Fast-path polling configuration. The adapter holds a short
    # server-side fast-path on top of the consumer-poll model: if approval
    # lands within FAST_PATH_MAX_SECONDS the response is the transparent
    # terminal (success / denied / error); otherwise it returns a
    # structured Pending response (meta.poll_tool = "access_poll") and the
    # consumer takes over polling. Read=3s / Write=5s retry_after hints
    # reflect operator latency: read approvals are binary clicks, write
    # approvals often need content review.
    FAST_PATH_MAX_SECONDS = 5
    FAST_PATH_POLL_INTERVAL = 1
    RETRY_AFTER_READ_SECONDS = 3
    RETRY_AFTER_WRITE_SECONDS = 5
    
    def __init__(
        self,
        client_id: str,
        mk_db_path: Optional[Path] = None,
        access_adapter_anchor: Optional[str] = None,
    ):
        """Initialize the adapter for client_id (from ACCESS_CLIENT_ID).

        mk_db_path: if None, AccessService resolves the repo-relative
        default; tests pass an ephemeral governance.db (make_test_governance_db).

        access_adapter_anchor: the process_anchor an EXTERNAL client presents
        (from ACCESS_ADAPTER_ANCHOR); if None it is read from the env at init.
        Internal clients ignore it (BL-062 AP-4, see below).
        """
        self.client_id = client_id

        # AP-7 audit suppression: the default MCP requester body omits
        # `diagnostics`. A net-new server-ENV (GEPETTO_MCP_DEBUG) brings them
        # back, read once at init like ACCESS_CLIENT_ID — never an inbound tool
        # parameter (no per-call token tax; the cloud AI's interface stays
        # clean). `meta` is functional and is never gated.
        self._include_audit = _env_truthy(os.getenv("GEPETTO_MCP_DEBUG"))

        # Load configuration
        config_path = Path(__file__).parent.parent / "config"
        self.access_service = AccessService(config_path, mk_db_path=mk_db_path)
        
        # Get client via MKStore. The client snapshot is read directly
        # from governance.db.
        self.client = self.access_service.mk_store.get_client(client_id)
        if self.client is None or self.client.display_name is None:
            raise ValueError(f"Unknown or unoccupied client_id: {client_id}")

        self.client_type = self.client.client_type

        # BL-062 AP-4: an EXTERNAL MCP client must present a process_anchor
        # matching an active client_bindings row (ACCESS_ADAPTER_ANCHOR, read
        # once at init like ACCESS_CLIENT_ID). Instance binding, not auth proof
        # (concept 3.3). Internal clients over stdio present no IP, so the
        # anchor gate is external-only -- they keep spawn-trust (get_client +
        # occupancy above). Fail-closed: an external with no/wrong anchor raises.
        if self.client.client_kind == "external":
            anchor = (
                access_adapter_anchor
                if access_adapter_anchor is not None
                else os.getenv("ACCESS_ADAPTER_ANCHOR", "")
            )
            resolution = resolve_identity(
                self.access_service.mk_store,
                client_id=client_id,
                presented_value=anchor,
                resolved_from=ResolvedFrom.PROCESS_ENV,
            )
            if resolution.outcome is not Outcome.RESOLVED:
                raise ValueError(
                    f"identity resolution failed for {client_id!r}: "
                    f"{resolution.failure.value}"
                )
        
        # Get client limits via central method.
        self.client_limits = self.access_service.get_client_limits(client_id)
        
        # Get components
        self.file_ops = self.access_service.file_ops
        self.confirmation_hub = self.access_service.confirmation_hub

        # One OperationRouter per adapter process, sharing the three
        # dependencies above. Built once at init — static (symmetric to
        # the HTTP adapter); changing operations/handlers needs a restart.
        self.router = OperationRouter(
            access_service=self.access_service,
            file_ops=self.file_ops,
            confirmation_hub=self.confirmation_hub,
            write_executor=self.access_service.write_executor,
        )
    
    # All governance via OperationRouter.route_read / route_write; the adapter
    # holds AccessService only for bootstrap.

    def _project_status(self, wire) -> dict:
        """project_status_body with this adapter's audit flag (AP-7). The read
        and poll-into-status paths route through here so diagnostics suppression
        is uniform; the write/pending branches gate routed.diagnostics on the
        same self._include_audit flag inline."""
        return project_status_body(wire, include_audit=self._include_audit)

    # Fast-Path Polling + Consumer-Poll. Polling lives in two places:
    #   1. Server-side fast-path (this section): short in-call loop bounded by
    #      FAST_PATH_MAX_SECONDS, resolves transparently to success/denied/error;
    #      on timeout returns a structured Pending response and hands off.
    #   2. Consumer-side poll (access_poll): consumer polls with the request_id,
    #      each a single zero-state OperationRouter.route_poll call.
    # The fast-path is a transparency/token-efficiency UX choice for MCP (small
    # LLMs skip a round-trip when approval is fast); HTTP decides its own UX.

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

    # Wire Mapping: RoutedReadResult → MCP Tool Response.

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

        The action + params arguments enable transparent
        re-routing from the fast-path helper on approved session without
        param reconstruction and let _build_success_response
        inject params.path when the underlying file_ops method does not
        include it in its data (FileOpResult-based reads: read_preview /
        read_tail / read_range).
        """
        if routed.outcome == "success":
            return self._build_success_response(routed, params=params)
        if routed.outcome == "denied":
            return self._build_denied_response(routed)
        if routed.outcome == "session_required":
            return self._handle_session_required(action, params, routed)
        # outcome == "error"
        return self._build_error_response(routed)

    def _build_denied_response(self, routed) -> dict:
        """Compose a denied response shared by read + write paths.

        The denied wire shape is identical across read, write, and the
        session-poll terminal-denied branch: status, optional reason, then
        diagnostics flattened on top.
        """
        if isinstance(routed, RoutedReadResult):
            return self._project_status(read_to_wire(routed))
        response: dict = {"status": "denied"}
        failure_class = getattr(routed, "failure_class", None)
        if failure_class is not None:
            response["failure_class"] = failure_class
        if routed.reason is not None:
            response["reason"] = routed.reason
        response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
        return response

    def _build_success_response(
        self,
        routed,
        params=None,
    ) -> dict:
        """Compose a success response with explicit merge order.

        Shared by read + write paths. Order: status →
        data → path-from-params (if missing) → diagnostics. On
        collisions, diagnostics keys win. Known collision set today:
        empty (data and diagnostics carry disjoint keys).

        The path injection covers FileOpResult-returning reads
        (read_preview / read_tail / read_range) whose data does not
        carry path. Write data always carries path, so the injection is
        a no-op there. Skipped when data already provides path or
        params has no path attribute (e.g. ReadMultiParams or none).
        """
        if isinstance(routed, RoutedReadResult):
            response: dict = self._project_status(read_to_wire(routed))
        else:
            response = {"status": "success"}
            response.update(routed.data or {})
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
        if (
            params is not None
            and "path" not in response
            and hasattr(params, "path")
        ):
            response["path"] = params.path
        return response

    def _build_error_response(self, routed) -> dict:
        """Compose an error response with failure_class surfaced.

        Shared by read + write paths. failure_class is surfaced on the wire
        for debugging (e.g. s1_unavailable end-to-end).
        """
        if isinstance(routed, RoutedReadResult):
            return self._project_status(read_to_wire(routed))
        response: dict = {"status": "error"}
        if routed.failure_class is not None:
            response["failure_class"] = routed.failure_class
        response["reason"] = (
            routed.reason or routed.failure_class or "operation_failed"
        )
        response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
        return response

    def _routed_write_to_mcp_response(self, routed) -> dict:
        """Central mapper from RoutedWriteResult to MCP-tool-response shape.

        Symmetric to _routed_read_to_mcp_response but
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

        Runs the server-side fast-path via _fast_path_poll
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
            # auto-approve path. approval_outcome reflects the TERMINAL
            # operator decision: routed.diagnostics carries the 202
            # snapshot ('pending'); an executed write means approved.
            response = dict(poll.data or {})
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
            # Terminal wire-writer behind the DTO chokepoint: raw string on the
            # wire, but sourced from the enum (BL-086 D5) so the literal is not
            # hardcoded. This is NOT a second projection site.
            response["approval_outcome"] = ApprovalOutcome.APPROVED.value
            return response
        if poll.outcome == "rejected":
            # approval_outcome reflects the TERMINAL operator decision, not
            # the 202 snapshot in routed.diagnostics ('pending'). 'rejected'
            # is ConfirmationHub-only (see AccessDecision docstring) -- the
            # adapter sets it here once the poll resolves to rejected.
            response = {
                "status": "rejected",
                "reason": poll.reason,
            }
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
            # approval_outcome reflects the TERMINAL operator decision, set
            # after the (audit-only) diagnostics merge so it always wins over
            # the 202-snapshot 'pending'. Terminal wire-writer sourced from the
            # enum (BL-086 D5) — raw string on the wire, literal not hardcoded.
            response["approval_outcome"] = ApprovalOutcome.REJECTED.value
            return response
        if poll.outcome == "expired":
            response = {"status": "expired"}
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
            return response
        if poll.outcome == "error":
            response = self._project_status(poll_to_wire(poll))
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
            return response

        # Still pending after fast-path timeout — consumer takes over.
        return self._build_pending_response(routed)

    def _build_pending_response(self, routed) -> dict:
        """Compose a write-side pending_confirmation response for consumer-poll.

        The wire payload now carries the consumer-poll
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
        response: dict = {
            "status": "pending_confirmation",
            **(routed.data or {}),
        }
        response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
        response["meta"] = meta
        return response

    def _handle_session_required(
        self,
        action: str,
        params: ReadParams,
        original: RoutedReadResult,
    ) -> dict:
        """Drive the read-side fast-path polling for session_required.

        Runs the server-side fast-path via _fast_path_poll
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
            response = self._project_status(poll_to_wire(poll))
            self._merge_original_read_context(response, original)
            return response
        if poll.outcome == "error":
            response = self._project_status(poll_to_wire(poll))
            self._merge_original_read_context(response, original)
            return response

        # Still pending after fast-path timeout — consumer takes over.
        return self._build_session_required_response(poll, request_id, original)

    def _build_session_required_response(
        self,
        poll: RoutedPollResult,
        request_id: str,
        original: RoutedReadResult | None = None,
    ) -> dict:
        """Compose a read-side session_required response for consumer-poll.

        The wire payload carries the consumer-poll
        contract in meta:
          - request_id          : synthetic 'session:<client_id>' anchor
          - request_kind        : 'read_session' (explicit discriminator)
          - retry_after_seconds : suggested cadence for consumer-poll
          - poll_tool           : 'access_poll'

        Any meta payload from route_poll (e.g. requested_at, reason
        from the underlying session-request store) is preserved.
        """
        if original is not None:
            body = self._project_status(read_to_wire(original))
            meta: dict = dict(body.get("meta") or {})
        else:
            body = {"status": "session_required"}
            meta = {}
        meta.update(poll.meta or {})
        meta.update({
            "request_id": request_id,
            "request_kind": "read_session",
            "retry_after_seconds": self.RETRY_AFTER_READ_SECONDS,
            "poll_tool": "access_poll",
        })
        body["meta"] = meta
        return body

    def _merge_original_read_context(
        self,
        response: dict,
        original: RoutedReadResult,
    ) -> None:
        # AP-7: audit diagnostics from the original read are dropped on the
        # default body (functional keys survive); meta.original_reason
        # (functional context) always stays.
        response.update(filter_diagnostics(original.diagnostics, self._include_audit))
        if original.reason is not None and response.get("reason") != original.reason:
            meta = dict(response.get("meta") or {})
            meta["original_reason"] = original.reason
            response["meta"] = meta

    # Consumer Poll Entry — access_poll tool implementation.

    def handle_poll(self, request_id: str) -> dict:
        """Handle access_poll tool call.

        Thin wrapper over router.route_poll. The router
        is the single source of truth for poll status across both MCP
        and HTTP transports; the adapter only translates the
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
        poll = self.router.route_poll(self.client_id, request_id)
        response = self._project_status(poll_to_wire(poll))

        if poll.outcome == "session_required":
            meta = dict(response.get("meta") or {})
            meta.update({
                "request_id": request_id,
                "request_kind": "read_session",
                "retry_after_seconds": self.RETRY_AFTER_READ_SECONDS,
                "poll_tool": "access_poll",
            })
            response["meta"] = meta
        elif poll.outcome == "pending_confirmation":
            meta = dict(response.get("meta") or {})
            meta.update({
                "request_id": request_id,
                "request_kind": "write_operation",
                "retry_after_seconds": self.RETRY_AFTER_WRITE_SECONDS,
                "poll_tool": "access_poll",
            })
            response["meta"] = meta

        return response
    
    # Read Operations.
    
    def handle_list(self, path: str) -> dict:
        """Handle access_list tool call."""
        params = ListParams(path=path)
        routed = self.router.route_read(self.client_id, "list", params)
        return self._routed_read_to_mcp_response(routed, "list", params)

    def handle_read(self, path: str) -> dict:
        """Handle access_read tool call."""
        params = ReadFileParams(path=path)
        routed = self.router.route_read(self.client_id, "read", params)
        return self._routed_read_to_mcp_response(routed, "read", params)

    def handle_stat(self, path: str) -> dict:
        """Handle access_stat tool call."""
        params = StatParams(path=path)
        routed = self.router.route_read(self.client_id, "stat", params)
        return self._routed_read_to_mcp_response(routed, "stat", params)

    def handle_read_preview(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_preview tool call."""
        low, high = BOUNDS.LINES
        if lines < low or lines > high:
            return _bound_error("lines", lines, BOUNDS.LINES)
        params = ReadPreviewParams(path=path, lines=lines)
        routed = self.router.route_read(self.client_id, "read_preview", params)
        return self._routed_read_to_mcp_response(routed, "read_preview", params)

    def handle_read_tail(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_tail tool call."""
        low, high = BOUNDS.LINES
        if lines < low or lines > high:
            return _bound_error("lines", lines, BOUNDS.LINES)
        params = ReadTailParams(path=path, lines=lines)
        routed = self.router.route_read(self.client_id, "read_tail", params)
        return self._routed_read_to_mcp_response(routed, "read_tail", params)

    def handle_read_range(self, path: str, start: int, end: int) -> dict:
        """Handle access_read_range tool call."""
        params = ReadRangeParams(path=path, start=start, end=end)
        routed = self.router.route_read(self.client_id, "read_range", params)
        return self._routed_read_to_mcp_response(routed, "read_range", params)

    def handle_search_content(self, query: str, path: str = ".",
                              file_pattern: str = "*", max_results: int = 20,
                              context_lines: int = 2) -> dict:
        """Handle access_search_content tool call"""
        mr_low, mr_high = BOUNDS.MAX_RESULTS
        if max_results < mr_low or max_results > mr_high:
            return _bound_error("max_results", max_results, BOUNDS.MAX_RESULTS)
        cl_low, cl_high = BOUNDS.CONTEXT_LINES
        if context_lines < cl_low or context_lines > cl_high:
            return _bound_error("context_lines", context_lines, BOUNDS.CONTEXT_LINES)
        params = SearchContentParams(
            path=path,
            query=query,
            file_pattern=file_pattern,
            max_results=max_results,
            context_lines=context_lines,
        )
        routed = self.router.route_read(self.client_id, "search_content", params)
        return self._routed_read_to_mcp_response(routed, "search_content", params)

    def handle_read_multi(self, paths: list[str], lines: int = 80,
                          full: bool = False) -> dict:
        """Handle access_read_multi tool call.

        Aggregator: iterates over the requested paths and dispatches each
        single read via the router. Preview mode (default) routes each as a
        read_preview; whole-file mode (full=True) applies a fail-fast batch
        pre-flight (BATCH_BYTE_CEILING) and then routes each as a whole-file
        read. The per-path governance check, dispatch,
        exception mapping, and wire-encoding all live in the router + wire
        mapper; this method only owns multi-path aggregation semantics
        (partial-failure, total counts).
        """
        pl_low, pl_high = BOUNDS.PATHS_LEN
        if len(paths) < pl_low or len(paths) > pl_high:
            return _len_bound_error("paths", len(paths), BOUNDS.PATHS_LEN)
        if full:
            return self._handle_read_multi_full(paths)
        ln_low, ln_high = BOUNDS.LINES
        if lines < ln_low or lines > ln_high:
            return _bound_error("lines", lines, BOUNDS.LINES)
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

    def _handle_read_multi_full(self, paths: list[str]) -> dict:
        """Whole-file multi-read: fail-fast batch pre-flight, then read each
        file whole. A batch-ceiling rejection is atomic (the
        whole call); a single missing/denied file stays a per-file failure in
        the relational shape (distinct from the batch rejection)."""
        pre = self.router.preflight_whole_read_multi(self.client_id, paths)
        rejection = batch_preflight_body(pre)
        if rejection is not None:
            return rejection

        results = []
        for p in paths:
            params = ReadFileParams(path=p)
            routed = self.router.route_read(self.client_id, "read", params)
            per_path = self._routed_read_to_mcp_response(routed, "read", params)
            per_path.setdefault("path", p)
            results.append(per_path)

        return {
            "status": "success",
            "results": results,
            "total_requested": len(paths),
            "total_success": sum(1 for r in results if r["status"] == "success"),
        }

    def handle_find(self, path: str = ".", pattern: str = "*",
                    type: str = "any", max_results: int = 20) -> dict:
        """Handle access_find tool call (name/glob search)."""
        mr_low, mr_high = BOUNDS.MAX_RESULTS
        if max_results < mr_low or max_results > mr_high:
            return _bound_error("max_results", max_results, BOUNDS.MAX_RESULTS)
        if type not in ("any", "file", "directory"):
            return {
                "status": "error",
                "message": "type must be one of: any, file, directory",
            }
        params = FindParams(
            path=path, pattern=pattern, type=type, max_results=max_results,
        )
        routed = self.router.route_read(self.client_id, "find", params)
        return self._routed_read_to_mcp_response(routed, "find", params)

    def handle_tree(self, path: str = ".", max_depth: int = 3,
                     exclude_patterns: list[str] = None) -> dict:
        """Handle access_tree tool call"""
        md_low, md_high = BOUNDS.MAX_DEPTH
        if max_depth < md_low or max_depth > md_high:
            return _bound_error("max_depth", max_depth, BOUNDS.MAX_DEPTH)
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
    # Write Operations.
    
    def handle_write(self, path: str, content: str) -> dict:
        """Handle access_write: delegate to OperationRouter.route_write (wire shaping in helpers)."""
        params = WriteContentParams(path=path, content=content)
        routed = self.router.route_write(self.client_id, "write", params)
        return self._routed_write_to_mcp_response(routed)
    
    def handle_append(self, path: str, content: str) -> dict:
        """Handle access_append: delegate to OperationRouter.route_write."""
        params = WriteContentParams(path=path, content=content)
        routed = self.router.route_write(self.client_id, "append", params)
        return self._routed_write_to_mcp_response(routed)
    
    # Edit Operations.
    
    def handle_edit(self, path: str, edits: list[dict], dry_run: bool = False) -> dict:
        """Handle access_edit. dry_run=True routes via read_preview (preview+diff);
        dry_run=False uses write policy (pending_confirmation). Input validation
        runs before any pending request is created.
        """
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
            # Dry-run is a state-less read action (edit_dry_run is routed
            # via route_read). The router handles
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
        """Handle access_delete: delegate to OperationRouter.route_write."""
        params = DeleteParams(path=path)
        routed = self.router.route_write(self.client_id, "delete", params)
        return self._routed_write_to_mcp_response(routed)


# BL-090 AP-3a: manifest-driven MCP tool registration (mechanism A).
#
# Bundled mcp 1.x derives a tool's inputSchema from its Python function
# signature (via pydantic func_metadata) -- there is no explicit-inputSchema
# API. So "manifest-driven" means: regenerate the signature (param names, type
# annotations) from the capability manifest, then let FastMCP produce the schema
# it always would. A synthetic inspect.Signature + __annotations__ is honored by
# func_metadata (no exec needed), giving a byte-identical inputSchema.
#
# Pilot scope: required scalar params only (access_read). Optional-param DEFAULT
# VALUES are not manifest data yet -> the helper refuses non-required params so
# the AP-3b prerequisite (source defaults + full signature contract) cannot be
# silently bypassed.
_MANIFEST_TYPE_TO_PY: dict[str, type] = {
    "string": str,
    "integer": int,
    "boolean": bool,
    "array": list,
}


def _manifest_tool_fn(name: str, dispatch) -> "callable":
    """Build a FastMCP tool fn with a manifest-regenerated signature.

    `dispatch` is a trusted keyword-arg callable (the adapter handler). Only
    manifest-owned parameter-name identifiers enter the signature; each is
    validated as a strict Python identifier. Default values are never sourced
    here (pilot: required params only).
    """
    cap = MANIFEST[name]
    required = set(cap.required)
    sig_params: list[inspect.Parameter] = []
    annotations: dict[str, type] = {}
    for pname, schema in cap.parameters.items():
        if not pname.isidentifier():
            raise ValueError(f"{name}: non-identifier param name {pname!r}")
        if pname not in required:
            raise NotImplementedError(
                f"{name}.{pname}: optional params need a manifest default value "
                "(AP-3b prerequisite); AP-3a pilot handles required params only"
            )
        pytype = _MANIFEST_TYPE_TO_PY[schema["type"]]
        annotations[pname] = pytype
        sig_params.append(
            inspect.Parameter(
                pname, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=pytype
            )
        )
    annotations["return"] = dict

    def _tool(**kwargs) -> dict:
        return dispatch(**kwargs)

    _tool.__name__ = name
    _tool.__qualname__ = name
    _tool.__signature__ = inspect.Signature(sig_params, return_annotation=dict)
    _tool.__annotations__ = annotations
    return _tool


# BL-090 AP-3b: the complete manifest-driven builder -- the AP-3c registration
# seam. Builds a tool fn whose synthetic signature is regenerated from
# cap.mcp_signature (annotation kind incl. list[str]/list[dict] + sourced
# defaults). It is NOT wired to the 13 hand-written tools this AP (AP-3c does
# that); it is exercised now by the regeneration-parity guard test, which proves
# the manifest carries every field needed to reproduce each MCP signature
# byte-identically. access_read stays on _manifest_tool_fn (AP-3a).
_KIND_TO_ANNOTATION: dict[str, object] = {
    "str": str,
    "int": int,
    "bool": bool,
    "list[str]": list[str],
    "list[dict]": list[dict],
}


def _mcp_signature_tool_fn(cap, dispatch) -> "callable":
    """Build a FastMCP tool fn with a signature regenerated from cap.mcp_signature.

    `dispatch` is a trusted keyword-arg callable. Only manifest-owned identifiers
    enter the signature (each validated); defaults are bound as trusted Python
    objects, never interpolated into source (no exec).
    """
    sig_params: list[inspect.Parameter] = []
    annotations: dict[str, object] = {}
    for mp in cap.mcp_signature:
        if not mp.name.isidentifier():
            raise ValueError(f"{cap.name}: non-identifier param name {mp.name!r}")
        pytype = _KIND_TO_ANNOTATION[mp.kind]
        annotations[mp.name] = pytype
        kw = {"kind": inspect.Parameter.POSITIONAL_OR_KEYWORD, "annotation": pytype}
        if not mp.required:
            kw["default"] = mp.default
        sig_params.append(inspect.Parameter(mp.name, **kw))
    annotations["return"] = dict

    def _tool(**kwargs) -> dict:
        return dispatch(**kwargs)

    _tool.__name__ = cap.name
    _tool.__qualname__ = cap.name
    _tool.__signature__ = inspect.Signature(sig_params, return_annotation=dict)
    _tool.__annotations__ = annotations
    return _tool


def register_tools(mcp: FastMCP, adapter: MCPAdapter) -> None:
    """Register Gepetto access tools on an existing FastMCP server."""

    @mcp.tool(**_catalog_meta("access_list"))
    def access_list(path: str) -> dict:
        return adapter.handle_list(path)

    # AP-3a pilot: access_read registers manifest-driven (signature regenerated
    # from MANIFEST); byte-identical to the former hand-written `def access_read
    # (path: str)`. The other 14 stay hand-written until AP-3b.
    mcp.tool(**_catalog_meta("access_read"))(
        _manifest_tool_fn("access_read", lambda **kw: adapter.handle_read(**kw))
    )

    @mcp.tool(**_catalog_meta("access_stat"))
    def access_stat(path: str) -> dict:
        return adapter.handle_stat(path)

    @mcp.tool(**_catalog_meta("access_read_preview"))
    def access_read_preview(path: str, lines: int = 80) -> dict:
        return adapter.handle_read_preview(path, lines)

    @mcp.tool(**_catalog_meta("access_read_tail"))
    def access_read_tail(path: str, lines: int = 80) -> dict:
        return adapter.handle_read_tail(path, lines)

    @mcp.tool(**_catalog_meta("access_read_range"))
    def access_read_range(path: str, start: int, end: int) -> dict:
        return adapter.handle_read_range(path, start, end)

    @mcp.tool(**_catalog_meta("access_search_content"))
    def access_search_content(
        query: str,
        path: str = ".",
        file_pattern: str = "*",
        max_results: int = 20,
        context_lines: int = 2,
    ) -> dict:
        return adapter.handle_search_content(
            query, path, file_pattern, max_results, context_lines
        )

    @mcp.tool(**_catalog_meta("access_read_multi"))
    def access_read_multi(
        paths: list[str],
        lines: int = 80,
        full: bool = False,
    ) -> dict:
        return adapter.handle_read_multi(paths, lines, full)

    @mcp.tool(**_catalog_meta("access_find"))
    def access_find(
        path: str = ".",
        pattern: str = "*",
        type: str = "any",
        max_results: int = 20,
    ) -> dict:
        return adapter.handle_find(path, pattern, type, max_results)

    @mcp.tool(**_catalog_meta("access_tree"))
    def access_tree(
        path: str = ".",
        max_depth: int = 3,
        exclude_patterns: list[str] = ["__pycache__", ".git", "node_modules", "venv"],
    ) -> dict:
        return adapter.handle_tree(path, max_depth, exclude_patterns)

    @mcp.tool(**_catalog_meta("access_write"))
    def access_write(path: str, content: str) -> dict:
        return adapter.handle_write(path, content)

    @mcp.tool(**_catalog_meta("access_append"))
    def access_append(path: str, content: str) -> dict:
        return adapter.handle_append(path, content)

    @mcp.tool(**_catalog_meta("access_edit"))
    def access_edit(
        path: str,
        edits: list[dict],
        dry_run: bool = False,
    ) -> dict:
        return adapter.handle_edit(path, edits, dry_run)

    @mcp.tool(**_catalog_meta("access_delete"))
    def access_delete(path: str) -> dict:
        return adapter.handle_delete(path)

    @mcp.tool(**_catalog_meta("access_poll"))
    def access_poll(request_id: str) -> dict:
        return adapter.handle_poll(request_id)


def main():
    """MCP server entry point. Requires ACCESS_CLIENT_ID env var."""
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
    register_tools(mcp, adapter)

    # Run server
    mcp.run()


if __name__ == "__main__":
    main()
