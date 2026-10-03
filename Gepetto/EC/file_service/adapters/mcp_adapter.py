"""MCP server adapter for external LLM clients (Claude/ChatGPT Desktop).

Read tools (list, read, preview, tail, range, multi, search, tree) and
write tools (write, append, edit, delete — all require confirmation).
External-client reads are session-gated; path validation and output
limits (max_lines / max_bytes) apply throughout.
"""

import hashlib
import inspect
import json
import logging
import os
import sys
import time
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Annotated, Literal, Optional

# FastMCP -- the standalone framework, not the MCP SDK's bundled copy. The SDK
# stays a transitive dependency of FastMCP; nothing here imports it directly.
from fastmcp import FastMCP
from fastmcp.tools import Tool
from pydantic import Field, WithJsonSchema

# Tool text+hints from shared catalog (single source with worker schema).
from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts import tool_failure_contract as _failure

# Capability manifest: source for regenerated MCP param signatures.
from Gepetto.EC.contracts.capability_manifest import MANIFEST
from Gepetto.EC.contracts.domains import fileops
from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.governance_vocab import ApprovalOutcome
from Gepetto.EC.contracts.tool_catalog import MCP, mcp_docstring, mcp_hint
from Gepetto.M2.flow.operation_params import (
    DeleteParams,
    EditDryRunParams,
    EditParams,
    EditRangeParams,
    FindParams,
    ListParams,
    MoveParams,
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
from Gepetto.M2.flow.surface_projection import filter_diagnostics, project_status_body
from Gepetto.M2.flow.wire_renderers import poll_to_wire, read_to_wire
from Gepetto.MK.governance.identity import Outcome, ResolvedFrom

from .. import bounds as BOUNDS
from ..access_service import AccessService
from ..file_ops import EditOperation
from ..identity_resolver import resolve_identity

_logger = logging.getLogger(__name__)


# hint->annotations mapping lives here (not the catalog leaf) to keep the leaf
# stdlib-only. Declared as plain dicts: FastMCP accepts the mapping form on its
# public registration API and builds the ToolAnnotations model itself, so the
# MCP SDK's type is never imported here. Wire-equivalent -- the emitted
# annotations block is byte-identical either way.
_READ_ONLY_ANNOTATION = {"readOnlyHint": True, "openWorldHint": False}
_WRITE_ANNOTATION = {
    "readOnlyHint": False, "destructiveHint": False,
    "idempotentHint": False, "openWorldHint": False,
}
_DESTRUCTIVE_ANNOTATION = {
    "readOnlyHint": False, "destructiveHint": True,
    "idempotentHint": False, "openWorldHint": False,
}


# --- canonical declarations consumed by the handlers (BL-122 AP-5, C=P=R) ---
#
# Handler signature defaults are DEAD on the MCP path: register_tools builds a
# synthetic signature from cap.mcp_signature, which carries the catalog default
# and shadows these. They stay live for direct in-process calls (tests, the
# operator surface), so they are sourced rather than deleted -- and sourcing
# means the two can never disagree. Same for the bound/enum checks below: the
# values are the objects the catalog declares, not local copies.
_DEF_PREVIEW_LINES = tool_catalog.param_default("access_read_preview", "lines")
_DEF_TAIL_LINES = tool_catalog.param_default("access_read_tail", "lines")
_DEF_MULTI_LINES = tool_catalog.param_default("access_read_multi", "lines")
_DEF_MULTI_FULL = tool_catalog.param_default("access_read_multi", "full")
_DEF_SEARCH_PATH = tool_catalog.param_default("access_search_content", "path")
_DEF_SEARCH_PATTERN = tool_catalog.param_default("access_search_content", "file_pattern")
_DEF_SEARCH_MAX_RESULTS = tool_catalog.param_default("access_search_content", "max_results")
_DEF_CONTEXT_LINES = tool_catalog.param_default("access_search_content", "context_lines")
_DEF_FIND_PATH = tool_catalog.param_default("access_find", "path")
_DEF_FIND_PATTERN = tool_catalog.param_default("access_find", "pattern")
_DEF_FIND_TYPE = tool_catalog.param_default("access_find", "type")
_DEF_FIND_MAX_RESULTS = tool_catalog.param_default("access_find", "max_results")
_DEF_TREE_PATH = tool_catalog.param_default("access_tree", "path")
_DEF_TREE_MAX_DEPTH = tool_catalog.param_default("access_tree", "max_depth")

# Closed value set for access_find.type -- the same object the catalog emits
# as the `enum` facet, so the wire declaration and this check cannot diverge.
_FIND_TYPE_VALUES = fileops.FIND_TYPE.values
_QUERY_MIN_LEN = fileops.constraint("QUERY_LEN").minimum


def _bound_error(name: str, value: int, bounds: tuple[int, int]) -> dict:
    low, high = bounds
    return {
        "status": "error",
        "message": f"{name} must be between {low} and {high}; got {value}",
    }


def _len_bound_error(name: str, value: int, bounds: tuple[int, int | None]) -> dict:
    low, high = bounds
    # An open-ended constraint (QUERY_LEN has no ceiling) must not report a
    # fabricated upper bound.
    span = f"between {low} and {high}" if high is not None else f"at least {low}"
    return {
        "status": "error",
        "message": f"{name} length must be {span}; got {value}",
    }


def _env_truthy(value: Optional[str]) -> bool:
    """Truthy test for GEPETTO_MCP_DEBUG (server-ENV only, never a tool param)."""
    return value is not None and value.strip().lower() in {"1", "true", "yes", "on"}


def _annotations_for(hint: str) -> dict:
    """Project a catalog mcp_hint into MCP ToolAnnotations."""
    if hint == "read_only":
        return _READ_ONLY_ANNOTATION
    if hint == "write":
        return _WRITE_ANNOTATION
    return _DESTRUCTIVE_ANNOTATION  # "destructive"


# FastMCP registration settings this server pins for EVERY tool, independent of
# any catalog text. Sourced from one object so the production seam and any
# probe that registers through it cannot disagree.
#
#   output_schema=None   The `-> dict` return annotation is a Python-side
#                        declaration, not a wire contract. Left to FastMCP it
#                        derives an `outputSchema` no catalog entry declares.
#   run_in_thread=False  FastMCP dispatches a sync tool on an anyio worker
#                        thread by default. Access handlers reach SQLite-backed
#                        governance state through one process-static
#                        OperationRouter, so they stay on the caller thread and
#                        the serial execution model is unchanged.
_REGISTRATION_SETTINGS: dict[str, object] = {
    "output_schema": None,
    "run_in_thread": False,
}


def _declared_reason_token(reason) -> str | None:
    """The declared refusal token a denied-branch reason names, or None.

    Reasons arrive either bare (`destination_exists`) or prefixed with detail
    (`symlink_endpoint: ...`), so the token is the part before the first colon
    -- the same normalisation the failure contract's own `reason_key` applies.
    Anything not declared returns None and the body is left exactly as it was.
    """
    if not reason:
        return None
    token = _failure.reason_key(reason)
    return token if token in _fileops.FAILURE_REASON_BY_NAME else None


def _catalog_meta(name: str) -> dict:
    """Registration kwargs for one tool: catalog text + the pinned settings."""
    return {
        "description": mcp_docstring(name),
        "annotations": _annotations_for(mcp_hint(name)),
        **_REGISTRATION_SETTINGS,
    }


class MCPAdapter:
    """MCP adapter — coordinates FastMCP with the Access Service / OperationRouter."""
    
    # Fast-path: poll up to FAST_PATH_MAX_SECONDS for a transparent terminal
    # (success/denied/error); else return a Pending response and hand off to
    # consumer-poll (access_poll). Read/write retry hints differ (read=click,
    # write=content review).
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

        mk_db_path: None -> AccessService resolves the repo-relative default.
        access_adapter_anchor: process_anchor an EXTERNAL client presents (from
        ACCESS_ADAPTER_ANCHOR); None -> read from env. Internal clients ignore it.
        """
        self.client_id = client_id

        # Default body omits audit diagnostics; GEPETTO_MCP_DEBUG (server-ENV,
        # read once) restores them. meta is functional, never gated.
        self._include_audit = _env_truthy(os.getenv("GEPETTO_MCP_DEBUG"))

        config_path = Path(__file__).parent.parent / "config"
        self.access_service = AccessService(config_path, mk_db_path=mk_db_path)
        self.file_ops = self.access_service.file_ops
        self.confirmation_hub = self.access_service.confirmation_hub

        # One static OperationRouter per process (like the HTTP adapter),
        # composed over the capability gate (BL-165 AP-3); handler changes
        # need a restart.
        self.router = OperationRouter.compose(self.access_service, channel="mcp")

        # Identity through the capability gate: an unknown or unoccupied slot
        # refuses the process start.
        self.client = self.router.identity(client_id)
        if getattr(self.client, "status", None) == "denied":
            raise ValueError(f"Unknown or unoccupied client_id: {client_id}")

        self.client_type = self.client.client_type

        # External MCP clients must present a process_anchor matching a
        # client_bindings row (instance binding, not auth). Internal/stdio
        # clients skip it (spawn-trust). Fail-closed: no/wrong anchor raises.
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

    def projected_tools(self) -> tuple[str, ...]:
        """This client's MCP projection, read from its grants now (BL-165 D3).

        Taken once, at spawn: the server registers it for the process lifetime
        and a grant change reaches the tool list at the next adapter start
        (reconnect). A revocation in between is enforced at call time by the
        gate (`cluster_not_granted`), whether or not the tool is listed.
        """
        return tuple(
            cap.capability_id
            for cap in self.router.gate.resolve_capabilities(self.client_id, MCP)
        )

    # All governance via OperationRouter.route_read / route_write; the adapter
    # holds AccessService only for bootstrap.

    def _project_status(self, wire) -> dict:
        """project_status_body with this adapter's audit flag; read+poll paths
        route through here for uniform diagnostics suppression.

        Also the single MCP-local seam where the AP-6 failure emission policy
        is applied. Deliberately here and not in project_status_body: that is
        an M2 renderer shared with the HTTP surface (and therefore with the
        worker's input), so enriching it would change every channel rather
        than this one.
        """
        body = project_status_body(wire, include_audit=self._include_audit)
        return self._apply_failure_policy(body, getattr(wire, "issue", None))

    def _apply_failure_policy(self, body: dict, issue=None, reason_token=None) -> dict:
        """Add the fields the MCP emission policy declares, in place.

        `issue` is the wire Issue when one exists -- its `code` is already the
        taxonomy projection, so it is reused rather than recomputed. Bodies
        without an issue (write/poll paths build their dict directly) fall back
        to projecting the raw failure_class token.

        `reason_token` is a denied-branch reason that is itself a declared
        refusal. It stands in for the absent failure_class as the projection
        key, and ONLY as the projection key -- the wire keeps `reason` where it
        was and gains no failure_class, because the token is not a member of
        the closed taxonomy and must not start looking like one.
        """
        failure_class = body.get("failure_class")
        projection_key = failure_class or reason_token
        token = projection_key or (issue.code if issue is not None else None)
        if token is None:
            return body
        code = (
            issue.code
            if issue is not None
            else _failure.issue_code_for(_failure.MCP_PROJECTION, str(token))
        )
        if code is not None and _failure.failure_emission_policy(
            _failure.MCP_PROJECTION
        ).emit_issue_code:
            body["issue_code"] = code
        if projection_key is not None:
            remediation = _failure.remediation_for(
                _failure.MCP_PROJECTION, str(projection_key)
            )
            if remediation is not None:
                body["remediation"] = remediation
        return body

    # Polling in two places: (1) server-side fast-path (in-call, bounded by
    # FAST_PATH_MAX_SECONDS, resolves transparently or hands off on timeout);
    # (2) consumer-poll (access_poll): one zero-state route_poll per call.

    def _fast_path_poll(
        self,
        request_id: str,
        retry_interval: int,
    ) -> RoutedPollResult:
        """Short server-side poll loop, bounded by FAST_PATH_MAX_SECONDS.

        Symmetric across read-session and write-pending: both flow through
        route_poll (dispatches on request_id prefix). Returns the most recent
        RoutedPollResult; caller distinguishes terminal vs still-pending.
        """
        elapsed = 0
        # Assume pending until the first poll rewrites it.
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

        Terminal outcomes (success/denied/error) go to build helpers.
        session_required triggers in-place fast-path polling (no recursion).
        action+params let the fast-path re-route on approval without param
        reconstruction, and let _build_success_response inject params.path
        for FileOpResult reads (read_preview/read_tail/read_range).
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
        """Denied response, shared read/write/poll-denied: status, optional
        reason+failure_class, diagnostics flattened on top.

        A denial usually carries no failure_class -- the denied-branch reason
        IS the typed signal. When that reason is a DECLARED refusal (the
        stale-safe edit and governed Move vocabularies), its own remediation
        and issue code are projected from the token, so a model told
        `destination_exists` is also told what to change. Without this the
        emission policy had nothing to key on and the refusal arrived as a
        bare word (BL-084 AP-3).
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
        return self._apply_failure_policy(
            response, reason_token=_declared_reason_token(routed.reason)
        )

    def _build_success_response(
        self,
        routed,
        params=None,
    ) -> dict:
        """Success response, shared read/write. Merge order: status -> data ->
        path-from-params (if missing) -> diagnostics (diagnostics win on
        collision). path injection covers FileOpResult reads (read_preview/
        read_tail/read_range) whose data omits path; no-op for writes.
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
        """Error response, shared read/write; failure_class surfaced on the
        wire for debugging (e.g. s1_unavailable)."""
        if isinstance(routed, RoutedReadResult):
            return self._project_status(read_to_wire(routed))
        response: dict = {"status": "error"}
        if routed.failure_class is not None:
            response["failure_class"] = routed.failure_class
        response["reason"] = (
            routed.reason or routed.failure_class or "operation_failed"
        )
        response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
        return self._apply_failure_policy(response)

    def _routed_write_to_mcp_response(self, routed) -> dict:
        """Central mapper from RoutedWriteResult to MCP-tool-response shape.

        Symmetric to the read mapper but without action/params: the write
        fast-path polls the Hub by request_id, no re-routing context needed.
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
        """Write-side fast-path for pending_confirmation.

        Runs _fast_path_poll and dispatches on the terminal outcome; on
        timeout builds the Pending response for consumer-poll. Unlike the
        read side, no re-routing is needed — the Hub holds and executes the
        operation on approval, so route_poll's success carries the payload.
        """
        poll = self._fast_path_poll(
            routed.request_id,
            self.FAST_PATH_POLL_INTERVAL,
        )

        if poll.outcome == "success":
            # poll.data holds the Hub-executed result; merge original write
            # diagnostics; set terminal approval_outcome=APPROVED (from enum).
            response = dict(poll.data or {})
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
            response["approval_outcome"] = ApprovalOutcome.APPROVED.value
            return response
        if poll.outcome == "rejected":
            # Terminal operator decision overrides the 202-snapshot 'pending'.
            response = {
                "status": "rejected",
                "reason": poll.reason,
            }
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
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
        """Write-side pending_confirmation response for consumer-poll.

        meta carries the consumer-poll contract: request_id (Hub UUID),
        request_kind='write_operation', retry_after_seconds, poll_tool=
        'access_poll'. Existing routed.data/meta preserved (diff, edits_applied,
        expires_in_minutes).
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
        """Read-side fast-path for session_required.

        Runs _fast_path_poll on the synthetic 'session:<client_id>' anchor:
          - approved: re-route the original read through route_read so the
            now-active session delivers content (transparent-success path).
          - denied/error: build the terminal wire response.
          - still pending after timeout: build the Pending response, hand off.
        """
        request_id = f"session:{self.client_id}"
        poll = self._fast_path_poll(
            request_id,
            self.FAST_PATH_POLL_INTERVAL,
        )

        if poll.outcome == "approved":
            # Transparent re-route: session now active, deliver content as if
            # it had been there from the start (skips a consumer round-trip).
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
        """Read-side session_required response for consumer-poll.

        meta carries: request_id ('session:<client_id>'), request_kind=
        'read_session', retry_after_seconds, poll_tool='access_poll'. Any
        route_poll meta (requested_at, reason) is preserved.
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
        # Drop audit diagnostics from the original read (functional keys +
        # meta.original_reason survive).
        response.update(filter_diagnostics(original.diagnostics, self._include_audit))
        if original.reason is not None and response.get("reason") != original.reason:
            meta = dict(response.get("meta") or {})
            meta["original_reason"] = original.reason
            response["meta"] = meta

    # Consumer Poll Entry — access_poll tool implementation.

    def handle_poll(self, request_id: str) -> dict:
        """Handle access_poll: thin wrapper over router.route_poll (the single
        source of truth for poll status); translates RoutedPollResult to the
        MCP wire shape. On approved, meta.repeat_original_call=True signals the
        consumer to repeat the original call (sessions are entitlements, not
        operation caches).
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
        params = ListParams(path=path)
        routed = self.router.route_read(self.client_id, "list", params)
        return self._routed_read_to_mcp_response(routed, "list", params)

    def handle_read(self, path: str) -> dict:
        params = ReadFileParams(path=path)
        routed = self.router.route_read(self.client_id, "read", params)
        return self._routed_read_to_mcp_response(routed, "read", params)

    def handle_stat(self, path: str) -> dict:
        params = StatParams(path=path)
        routed = self.router.route_read(self.client_id, "stat", params)
        return self._routed_read_to_mcp_response(routed, "stat", params)

    def handle_read_preview(self, path: str, lines: int = _DEF_PREVIEW_LINES) -> dict:
        low, high = BOUNDS.LINES
        if lines < low or lines > high:
            return _bound_error("lines", lines, BOUNDS.LINES)
        params = ReadPreviewParams(path=path, lines=lines)
        routed = self.router.route_read(self.client_id, "read_preview", params)
        return self._routed_read_to_mcp_response(routed, "read_preview", params)

    def handle_read_tail(self, path: str, lines: int = _DEF_TAIL_LINES) -> dict:
        low, high = BOUNDS.LINES
        if lines < low or lines > high:
            return _bound_error("lines", lines, BOUNDS.LINES)
        params = ReadTailParams(path=path, lines=lines)
        routed = self.router.route_read(self.client_id, "read_tail", params)
        return self._routed_read_to_mcp_response(routed, "read_tail", params)

    def handle_read_range(self, path: str, start: int, end: int) -> dict:
        params = ReadRangeParams(path=path, start=start, end=end)
        routed = self.router.route_read(self.client_id, "read_range", params)
        return self._routed_read_to_mcp_response(routed, "read_range", params)

    def handle_search_content(self, query: str, path: str = _DEF_SEARCH_PATH,
                              file_pattern: str = _DEF_SEARCH_PATTERN,
                              max_results: int = _DEF_SEARCH_MAX_RESULTS,
                              context_lines: int = _DEF_CONTEXT_LINES) -> dict:
        # AP-5/T3: the min-length rule HTTP already enforced is contract truth
        # (QUERY_LEN). Same failure_class as every other bound rejection, so
        # the two transports answer an empty query identically.
        if len(query) < _QUERY_MIN_LEN:
            return _len_bound_error("query", len(query), (_QUERY_MIN_LEN, None))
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

    def handle_read_multi(self, paths: list[str], lines: int = _DEF_MULTI_LINES,
                          full: bool = _DEF_MULTI_FULL) -> dict:
        """Handle access_read_multi: aggregator over paths.

        Preview mode routes each as read_preview; full=True applies a fail-fast
        batch pre-flight (BATCH_BYTE_CEILING) then routes each whole-file read.
        Per-path governance/dispatch/wire-encoding live in the router+mapper;
        this method owns only aggregation (partial-failure, total counts).
        """
        pl_low, pl_high = BOUNDS.PATHS_LEN
        if len(paths) < pl_low or len(paths) > pl_high:
            return _len_bound_error("paths", len(paths), BOUNDS.PATHS_LEN)
        if full:
            return self._handle_read_multi_full(paths)
        ln_low, ln_high = BOUNDS.LINES
        if lines < ln_low or lines > ln_high:
            return _bound_error("lines", lines, BOUNDS.LINES)
        params_list = [ReadPreviewParams(path=p, lines=lines) for p in paths]
        routed_list = self.router.route_read_multi(
            self.client_id, "read_preview", params_list,
        )
        results = []
        for p, params, routed in zip(paths, params_list, routed_list):
            per_path = self._routed_read_to_mcp_response(
                routed, "read_preview", params,
            )
            # denied/error paths omit path; fill it in per entry.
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
        whole. Batch-ceiling rejection is atomic; a missing/denied file stays a
        per-file failure (distinct from the batch rejection)."""
        pre = self.router.preflight_whole_read_multi(self.client_id, paths)
        rejection = batch_preflight_body(pre)
        if rejection is not None:
            return rejection

        params_list = [ReadFileParams(path=p) for p in paths]
        routed_list = self.router.route_read_multi(self.client_id, "read", params_list)
        results = []
        for p, params, routed in zip(paths, params_list, routed_list):
            per_path = self._routed_read_to_mcp_response(routed, "read", params)
            per_path.setdefault("path", p)
            results.append(per_path)

        return {
            "status": "success",
            "results": results,
            "total_requested": len(paths),
            "total_success": sum(1 for r in results if r["status"] == "success"),
        }

    def handle_find(self, path: str = _DEF_FIND_PATH, pattern: str = _DEF_FIND_PATTERN,
                    type: str = _DEF_FIND_TYPE,
                    max_results: int = _DEF_FIND_MAX_RESULTS) -> dict:
        mr_low, mr_high = BOUNDS.MAX_RESULTS
        if max_results < mr_low or max_results > mr_high:
            return _bound_error("max_results", max_results, BOUNDS.MAX_RESULTS)
        if type not in _FIND_TYPE_VALUES:
            return {
                "status": "error",
                "message": f"type must be one of: {', '.join(_FIND_TYPE_VALUES)}",
            }
        params = FindParams(
            path=path, pattern=pattern, type=type, max_results=max_results,
        )
        routed = self.router.route_read(self.client_id, "find", params)
        return self._routed_read_to_mcp_response(routed, "find", params)

    def handle_tree(self, path: str = _DEF_TREE_PATH,
                     max_depth: int = _DEF_TREE_MAX_DEPTH,
                     exclude_patterns: list[str] | None = None) -> dict:
        md_low, md_high = BOUNDS.MAX_DEPTH
        if max_depth < md_low or max_depth > md_high:
            return _bound_error("max_depth", max_depth, BOUNDS.MAX_DEPTH)
        # None = file_ops default excludes; [] = no excludes (distinction
        # preserved downstream in TreeParams).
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
        params = WriteContentParams(path=path, content=content)
        routed = self.router.route_write(self.client_id, "write", params)
        return self._routed_write_to_mcp_response(routed)
    
    def handle_append(self, path: str, content: str) -> dict:
        params = WriteContentParams(path=path, content=content)
        routed = self.router.route_write(self.client_id, "append", params)
        return self._routed_write_to_mcp_response(routed)
    
    # Edit Operations.
    
    def handle_edit(self, path: str, edits: list[dict], dry_run: bool = False) -> dict:
        """Handle access_edit. dry_run=True routes via read_preview (preview+
        diff); dry_run=False uses write policy. Input validation runs before any
        pending request is created."""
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
        
        if dry_run:
            # Dry-run is a stateless read (edit_dry_run via route_read): router
            # owns session-gate, diff materialization, and exception mapping.
            params = EditDryRunParams(path=path, edits=tuple(operations))
            routed = self.router.route_read(
                self.client_id, "edit_dry_run", params,
            )
            response = self._routed_read_to_mcp_response(
                routed, "edit_dry_run", params,
            )
            # Dry-run wire shaping: flag dry_run, rename edits_applied ->
            # edits_preview.
            if response.get("status") == "success":
                response["dry_run"] = True
                if "edits_applied" in response:
                    response["edits_preview"] = response.pop("edits_applied")
            return response

        else:
            # Write flow: route_write action='edit'; router materializes
            # content_after via file_ops.edit_file, then auto/pending.
            params = EditParams(path=path, edits=tuple(operations))
            routed = self.router.route_write(self.client_id, "edit", params)
            return self._routed_write_to_mcp_response(routed)
    
    def handle_edit_range(
        self,
        path: str,
        start: int,
        end: int,
        replacement: str,
        base_sha256: str,
        dry_run: bool = False,
    ) -> dict:
        """Handle access_edit_range (BL-084 AP-1).

        Unlike access_edit, dry_run does NOT fork to a separate read action:
        a range preview has to validate base_sha256 against the live file, so
        it is the same governed write path returning before it mutates. The
        router owns the base check, the typed refusals and the fork.
        """
        params = EditRangeParams(
            path=path,
            start=start,
            end=end,
            replacement=replacement,
            base_sha256=base_sha256,
            dry_run=dry_run,
        )
        routed = self.router.route_write(self.client_id, "edit_range", params)
        return self._routed_write_to_mcp_response(routed)

    def handle_move(
        self,
        source_path: str,
        destination_path: str,
        overwrite: bool = False,
        dry_run: bool = False,
    ) -> dict:
        """Handle access_move (BL-084 AP-3).

        Structurally identical to handle_edit_range and for the same reason:
        dry_run does NOT fork to a read action, because a Move preview has to
        answer against both live endpoints. The Router owns the two-path
        authorization, the typed refusals and the auto/pending fork; this
        builds the params and projects the result, and does nothing else.
        """
        params = MoveParams(
            source_path=source_path,
            destination_path=destination_path,
            overwrite=overwrite,
            dry_run=dry_run,
        )
        routed = self.router.route_write(self.client_id, "move", params)
        return self._routed_write_to_mcp_response(routed)

    def handle_delete(self, path: str) -> dict:
        params = DeleteParams(path=path)
        routed = self.router.route_write(self.client_id, "delete", params)
        return self._routed_write_to_mcp_response(routed)


# Manifest-driven MCP tool registration. Bundled mcp derives inputSchema from
# the function signature (no explicit-inputSchema API), so we regenerate the
# signature from cap.mcp_signature (param names, kinds, sourced defaults) and
# let FastMCP produce the schema. A synthetic inspect.Signature is honored by
# func_metadata (no exec), giving a byte-identical schema. A list[object] param
# declares its item schema inline via WithJsonSchema; validation stays
# list[dict], so execution is unchanged.
_KIND_TO_ANNOTATION: dict[str, object] = {
    "str": str,
    "int": int,
    "bool": bool,
    "list[str]": list[str],
}

# D6: pydantic injects a `title` on every property and on the schema root
# ("access_readArguments"). Neither is declared truth -- both are generated
# from identifier spelling -- so they are suppressed from the inputSchema.
# SCOPE: inputSchema only. FastMCP 4 also emits a top-level `title` on the tool
# itself; that one is a different field, framework-owned, and accepted on the
# wire by ruling D14 -- this flag neither reaches nor governs it.
# REVERSIBLE: flip this one flag to False to restore pydantic's titles if
# AP-8 finds a client (MCP Desktop) whose rendering degrades without them.
_SUPPRESS_TITLES = True

# Constraint keyword -> pydantic Field kwarg, per annotated type. pydantic
# spells COLLECTION length with the same min_length/max_length kwargs it uses
# for strings, and picks minItems/maxItems vs minLength/maxLength in the
# emitted JSON Schema from the annotated type -- so the mapping is by kind.
_NUMERIC_FIELD_KWARGS = {"minimum": "ge", "maximum": "le"}
_LENGTH_FIELD_KWARGS = {
    "minLength": "min_length",
    "maxLength": "max_length",
    "minItems": "min_length",
    "maxItems": "max_length",
}


def _field_kwargs(mp) -> dict:
    """pydantic Field kwargs expressing one param's description + constraints."""
    kwargs: dict = {}
    if mp.description:
        kwargs["description"] = mp.description
    for keyword, value in mp.constraints.items():
        if keyword == "enum":
            continue  # carried by the Literal annotation, not by Field
        target = _NUMERIC_FIELD_KWARGS.get(keyword) or _LENGTH_FIELD_KWARGS.get(keyword)
        if target is None:
            raise ValueError(f"{mp.name}: no Field mapping for constraint {keyword!r}")
        kwargs[target] = value
    return kwargs


def _base_annotation(mp) -> object:
    """The un-annotated Python type for a param, honouring a declared enum."""
    enum_values = mp.constraints.get("enum")
    if enum_values is not None:
        # Literal[...] is how pydantic emits `enum`; the tuple spreads into
        # multiple Literal args.
        return Literal[tuple(enum_values)]
    return _KIND_TO_ANNOTATION[mp.kind]


def _annotation_for(mp) -> object:
    """Python annotation for one manifest param (drives pydantic's schema).

    Facets ride on the annotation: Field(...) for description and the bounds
    facets, Literal[...] for enum. WithJsonSchema is used ONLY for the object
    array, where Field cannot express per-element properties.
    """
    if mp.kind == "list[object]":
        field_schema: dict = {"type": "array", "items": mp.item_schema}
        if mp.description:
            field_schema["description"] = mp.description
        # Array-length bounds are plain JSON Schema keywords; carry them
        # through the explicit schema since Field is bypassed here.
        for keyword in ("minItems", "maxItems"):
            if keyword in mp.constraints:
                field_schema[keyword] = mp.constraints[keyword]
        if not _SUPPRESS_TITLES:
            field_schema["title"] = mp.name.replace("_", " ").title()
        return Annotated[list[dict], WithJsonSchema(field_schema)]

    base = _base_annotation(mp)
    kwargs = _field_kwargs(mp)
    return Annotated[base, Field(**kwargs)] if kwargs else base


def _strip_titles(node: object) -> None:
    """Recursively drop generated `title` keys from a JSON-Schema node.

    Recurses the same shape the contract profile allows (`properties` values
    and `items`). No catalog schema can declare a title -- `title` is not a
    profile keyword -- so nothing declared is ever removed.

    Reaches the inputSchema and nothing else. The tool's own top-level `title`
    (FastMCP 4, accepted by D14) is not a JSON-Schema node and never passes
    through here.
    """
    if not isinstance(node, dict):
        return
    node.pop("title", None)
    props = node.get("properties")
    if isinstance(props, dict):
        for prop_node in props.values():
            _strip_titles(prop_node)
    _strip_titles(node.get("items"))


def apply_schema_policy(tools: Sequence[Tool]) -> None:
    """Apply wire-shaping policy to every registered tool's inputSchema.

    The single site where the emitted schema is shaped after pydantic builds
    it. Today that is D6 title suppression; it runs post-registration because
    the root title comes from the generated arg model, which neither Field nor
    WithJsonSchema can reach.

    Takes the Tool handles registration returned, not the server: FastMCP's own
    tool inventory is reachable only through an async accessor, and the handle
    IS the object the server serves -- mutating `tool.parameters` here is what
    reaches the wire.

    The root `additionalProperties: false` FastMCP emits is NOT stripped. It is
    a true statement about this server: the generated arg model rejects an
    undeclared argument, so the wire and the runtime agree.
    """
    if not _SUPPRESS_TITLES:
        return
    for tool in tools:
        _strip_titles(tool.parameters)


def _mcp_signature_tool_fn(cap, dispatch) -> "callable":
    """Build a FastMCP tool fn with a signature regenerated from cap.mcp_signature.

    `dispatch` is a trusted kwarg callable. Only validated manifest-owned
    identifiers enter the signature; defaults bound as objects, no exec.
    """
    sig_params: list[inspect.Parameter] = []
    annotations: dict[str, object] = {}
    for mp in cap.mcp_signature:
        if not mp.name.isidentifier():
            raise ValueError(f"{cap.name}: non-identifier param name {mp.name!r}")
        pytype = _annotation_for(mp)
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


# tool name -> MCPAdapter handler method; the hand-maintained manifest<->handler
# link. Guarded bidirectionally against the manifest in the tests.
_DISPATCH: dict[str, str] = {
    "access_list": "handle_list",
    "access_read": "handle_read",
    "access_stat": "handle_stat",
    "access_read_preview": "handle_read_preview",
    "access_read_tail": "handle_read_tail",
    "access_read_range": "handle_read_range",
    "access_search_content": "handle_search_content",
    "access_read_multi": "handle_read_multi",
    "access_find": "handle_find",
    "access_tree": "handle_tree",
    "access_write": "handle_write",
    "access_append": "handle_append",
    "access_edit": "handle_edit",
    "access_edit_range": "handle_edit_range",
    "access_move": "handle_move",
    "access_delete": "handle_delete",
    "access_poll": "handle_poll",
}


def _make_dispatch(handler):
    """Kwarg dispatch to a bound handler. Factory (not inline lambda) so each
    iteration binds its own handler. Handler param names == mcp_signature names,
    so **kwargs dispatch is exact."""
    return lambda **kwargs: handler(**kwargs)


def tools_list_projection(tools: Sequence[Tool]) -> list[dict]:
    """The registered tools as a canonically ordered, JSON-ready structure.

    Tool order and every mapping are sorted, and nothing time- or
    environment-dependent is included, so two builds of the same declared
    state produce byte-identical output.

    `tools` is what registration returned -- see `apply_schema_policy`.
    """
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.parameters,
        }
        for tool in sorted(tools, key=lambda t: t.name)
    ]


def schema_fingerprint(tools: Sequence[Tool]) -> str:
    """sha256 over the canonically serialized tools/list projection.

    Identifies WHICH projection this server build is serving -- a stable
    handle for "the schema I am exposing" in logs and incident triage
    (concept section 3). It is a server build/projection identity ONLY: it
    makes no claim about client caching, carries no freshness semantics, and
    nothing may treat it as a cache key or an invalidation signal.
    """
    blob = json.dumps(
        tools_list_projection(tools), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def register_capability(mcp: FastMCP, cap, dispatch, meta: dict) -> Tool:
    """Register ONE capability on `mcp` and hand back its Tool handle.

    The single registration seam. `Tool.from_function` + `add_tool` are
    FastMCP's supported public registration path and the only one that yields
    the Tool synchronously -- the decorator form returns the undecorated
    function, and the server's own inventory is async-only. Everything that
    has to read or shape the emitted schema works from the returned handle.
    """
    return mcp.add_tool(Tool.from_function(_mcp_signature_tool_fn(cap, dispatch), **meta))


def channel_tools() -> tuple[str, ...]:
    """Every tool the catalog declares for the MCP channel, in catalog order:
    the maximal MCP projection. A client sees a subset of it
    (`MCPAdapter.projected_tools`); the budget harness and the declaration
    baselines measure all of it."""
    return tuple(name for name, cap in MANIFEST.items() if MCP in cap.channels)


def register_tools(
    mcp: FastMCP, adapter: MCPAdapter, tool_names: Collection[str]
) -> list[Tool]:
    """Register `tool_names` -- MCP-channel access tools -- on a FastMCP server
    and return the Tool handles, in catalog order. All tools register through
    the one manifest-driven seam (_mcp_signature_tool_fn); text/annotations
    stay catalog-fed via _catalog_meta.

    Which tools is the caller's to say and has no default (BL-165 AP-4): the
    server registers the client's projection at spawn
    (`MCPAdapter.projected_tools`), the budget harness and the declaration
    baselines the whole channel (`channel_tools`). A name the catalog does not
    declare for MCP is refused rather than skipped -- registering it would
    expose a tool on a channel nobody declared.

    The channel filter is load-bearing, not defensive (BL-084 AP-3 M1). Until
    that AP the loop walked the whole manifest, so `channels` was a declaration
    nothing enforced and catalog membership WAS exposure: a tool declared for
    HTTP and the worker but not MCP was registered anyway, and one declared for
    no channel at all raised KeyError out of _DISPATCH instead of being left
    alone.
    """
    wanted = set(tool_names)
    undeclared = sorted(wanted - set(channel_tools()))
    if undeclared:
        raise ValueError(f"not declared for the MCP channel: {undeclared}")
    tools = [
        register_capability(
            mcp, cap, _make_dispatch(getattr(adapter, _DISPATCH[name])),
            _catalog_meta(name),
        )
        for name, cap in MANIFEST.items()
        if MCP in cap.channels and name in wanted
    ]
    apply_schema_policy(tools)
    # One line, at the point the projection is complete: which schema this
    # build serves. Never a cache key -- see schema_fingerprint.
    _logger.info(
        "MCP schema fingerprint: sha256=%s tools=%d",
        schema_fingerprint(tools),
        len(tools),
    )
    return tools


def main():
    """MCP server entry point. Requires ACCESS_CLIENT_ID env var."""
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
    
    try:
        adapter = MCPAdapter(client_id)
    except Exception as e:
        print(f"FATAL: Failed to initialize MCP adapter: {e}", file=sys.stderr)
        sys.exit(1)
    
    mcp = FastMCP("Gepetto Access Service")
    projected = adapter.projected_tools()
    register_tools(mcp, adapter, projected)
    _logger.info(
        "MCP projection for %s: %d of %d channel tools",
        client_id, len(projected), len(channel_tools()),
    )

    mcp.run()


if __name__ == "__main__":
    main()
