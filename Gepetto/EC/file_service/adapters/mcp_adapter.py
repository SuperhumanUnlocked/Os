"""MCP server adapter for external LLM clients (Claude/ChatGPT Desktop).

Read tools (list, read, preview, tail, range, multi, search, tree) and
write tools (write, append, edit, delete — all require confirmation).
External-client reads are session-gated; path validation and output
limits (max_lines / max_bytes) apply throughout.

Dispatch (BL-165 AP-5): every MCP-channel tool is exactly once either
GENERATED -- a ``handle_<action>`` callable built from its manifest record
that routes through ``OperationRouter.route_capability`` -- or EXPLICIT
(``EXPLICIT_HANDLERS``), a hand-written handler for a tool whose adapter
logic a standard route cannot carry. Both validate their arguments through
the same synthetic signature FastMCP validates with, so a direct call answers
exactly as a wire call would.
"""

import hashlib
import inspect
import json
import logging
import os
import sys
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

# FastMCP -- the standalone framework, not the MCP SDK's bundled copy. The SDK
# stays a transitive dependency of FastMCP; nothing here imports it directly.
from fastmcp import FastMCP
from fastmcp.tools import Tool
from pydantic import Field, TypeAdapter, WithJsonSchema

from Gepetto.EC.contracts import tool_failure_contract as _failure

# Capability manifest: source for regenerated MCP param signatures.
from Gepetto.EC.contracts.capability_manifest import MANIFEST
from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.governance_vocab import ApprovalOutcome
from Gepetto.EC.contracts.tool_catalog import MCP
from Gepetto.M2.flow.operation_params import (
    EditDryRunParams,
    EditParams,
    ReadFileParams,
    ReadPreviewParams,
)
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.M2.flow.routed_results import (
    RoutedCapabilityResult,
    RoutedPollResult,
    RoutedReadResult,
    batch_preflight_body,
)
from Gepetto.M2.flow.surface_projection import filter_diagnostics, project_status_body
from Gepetto.M2.flow.wire_renderers import poll_to_wire, read_to_wire
from Gepetto.MK.governance.identity import Outcome, ResolvedFrom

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


def _catalog_meta(cap) -> dict:
    """Registration kwargs for one tool: its manifest record's catalog text +
    the pinned settings. Read from the record, not the catalog module, so a
    test manifest registers exactly what it declares."""
    return {
        "description": cap.mcp_docstring,
        "annotations": _annotations_for(cap.mcp_hint),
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
        *,
        data_dir: Optional[Path] = None,
        run_startup_maintenance: bool = False,
    ):
        """Initialize the adapter for client_id (from ACCESS_CLIENT_ID).

        mk_db_path: None -> AccessService resolves the governance DbSpec default.
        data_dir: None -> AccessService resolves the access DbSpec's directory
        (access.db + pending_payloads); tests pass their tmp data dir.
        access_adapter_anchor: process_anchor an EXTERNAL client presents (from
        ACCESS_ADAPTER_ANCHOR); None -> read from env. Internal clients ignore it.
        run_startup_maintenance: forwarded to AccessService; every MCP origin
        keeps the default False (the REST service owns startup maintenance).
        """
        self.client_id = client_id

        # Default body omits audit diagnostics; GEPETTO_MCP_DEBUG (server-ENV,
        # read once) restores them. meta is functional, never gated.
        self._include_audit = _env_truthy(os.getenv("GEPETTO_MCP_DEBUG"))

        config_path = Path(__file__).parent.parent / "config"
        self.access_service = AccessService(
            config_path,
            mk_db_path=mk_db_path,
            data_dir=data_dir,
            run_startup_maintenance=run_startup_maintenance,
        )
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
                else process_anchor_from_env()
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
        params: Any,
    ) -> dict:
        """Central mapper from RoutedReadResult to MCP-tool-response shape.

        Terminal outcomes (success/denied/error) go to build helpers.
        session_required triggers in-place fast-path polling (no recursion).
        action+params (typed params or the call's argument mapping) let the
        fast-path re-route on approval without param reconstruction.
        """
        if routed.outcome == "success":
            return self._build_success_response(routed)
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

    def _build_success_response(self, routed) -> dict:
        """Success response, shared read/write. Merge order: status -> data ->
        diagnostics (diagnostics win on collision). A single read's `path`
        is already in its data: the router sets it for every channel (R22).
        """
        if isinstance(routed, RoutedReadResult):
            return self._project_status(read_to_wire(routed))
        response: dict = {"status": "success"}
        response.update(routed.data or {})
        response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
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
        params: Any,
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
            routed = self.router.route_capability(self.client_id, action, params, MCP)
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

    # Consumer Poll Entry — access_poll tool implementation (explicit).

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

    # Generated tools: one route, rendered by the routed result's shape.

    def _route_standard(self, action: str, arguments: Mapping[str, Any]) -> dict:
        """Body of every GENERATED handler: the validated arguments go to
        ``route_capability`` unchanged; the answer is rendered by its shape."""
        routed = self.router.route_capability(self.client_id, action, arguments, MCP)
        if isinstance(routed, RoutedReadResult):
            return self._routed_read_to_mcp_response(routed, action, arguments)
        if isinstance(routed, RoutedCapabilityResult):
            return self._routed_capability_to_mcp_response(routed)
        return self._routed_write_to_mcp_response(routed)

    def _routed_capability_to_mcp_response(self, routed: RoutedCapabilityResult) -> dict:
        """A generic-route answer: the executor's payload on success, the
        shared denied/error shapes otherwise (a typed refusal keeps its
        payload fields)."""
        if routed.outcome == "success":
            response: dict = {"status": "success", **routed.payload}
            response.update(filter_diagnostics(routed.diagnostics, self._include_audit))
            return response
        if routed.outcome == "denied":
            return self._build_denied_response(routed)
        response = self._build_error_response(routed)
        response.update(routed.payload)
        return response

    # Explicit handlers: adapter logic a standard route cannot carry.

    def handle_read_multi(self, paths: list[str], lines: int, full: bool) -> dict:
        """Handle access_read_multi: aggregator over paths.

        Preview mode routes each as read_preview; full=True applies a fail-fast
        batch pre-flight (BATCH_BYTE_CEILING) then routes each whole-file read.
        Per-path governance/dispatch/wire-encoding live in the router+mapper;
        this method owns only aggregation (partial-failure, total counts).
        Arguments arrive validated (bounds included) by the synthetic signature.
        """
        if full:
            return self._handle_read_multi_full(paths)
        params_list = [ReadPreviewParams(path=p, lines=lines) for p in paths]
        routed_list = self.router.route_read_multi(
            self.client_id, "read_preview", params_list,
        )
        results = []
        for p, params, routed in zip(paths, params_list, routed_list, strict=False):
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
        for p, params, routed in zip(paths, params_list, routed_list, strict=False):
            per_path = self._routed_read_to_mcp_response(routed, "read", params)
            per_path.setdefault("path", p)
            results.append(per_path)

        return {
            "status": "success",
            "results": results,
            "total_requested": len(paths),
            "total_success": sum(1 for r in results if r["status"] == "success"),
        }

    def handle_edit(self, path: str, edits: list[dict], dry_run: bool) -> dict:
        """Handle access_edit. dry_run=True routes via read_preview (preview+
        diff); dry_run=False uses write policy. Input validation runs before any
        pending request is created: the signature validates `edits` as a list
        of objects only, so the per-edit shape is checked here."""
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

        # Write flow: route_write action='edit'; router materializes
        # content_after via file_ops.edit_file, then auto/pending.
        params = EditParams(path=path, edits=tuple(operations))
        routed = self.router.route_write(self.client_id, "edit", params)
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


# --- dispatch: generated or explicit, derived from the manifest (BL-165 AP-5) --

# MCP tools whose handler is written by hand, because the adapter itself does
# what no standard route can: access_edit forks dry_run onto another action
# and reshapes its answer, access_read_multi pre-flights and aggregates a
# batch, access_poll is the consumer-poll protocol (catalog `special`, no
# action). Adapter-local by ruling (PL E1): this is NOT the catalog's
# `special` flag. Every other MCP-channel tool is generated.
EXPLICIT_HANDLERS: frozenset[str] = frozenset(
    {"access_edit", "access_read_multi", "access_poll"}
)


def channel_tools(manifest: Optional[Mapping[str, Any]] = None) -> tuple[str, ...]:
    """Every tool the manifest (default: the production one) declares for
    the MCP channel, in catalog order: the maximal MCP projection. A client
    sees a subset of it (`MCPAdapter.projected_tools`); the budget harness
    and the declaration baselines measure all of it."""
    manifest = MANIFEST if manifest is None else manifest
    return tuple(name for name, cap in manifest.items() if MCP in cap.channels)


def dispatch_plan(manifest: Optional[Mapping[str, Any]] = None) -> dict[str, str]:
    """Tool name -> MCPAdapter handler name for every MCP-channel tool.

    Each tool is exactly once explicit or generated. An explicit tool binds
    ``handle_<tool without access_>``; a generated one ``handle_<action>``
    and must realize exactly one action. An EXPLICIT_HANDLERS id that is not
    an MCP-channel tool of the manifest fails, as does a generated tool
    without exactly one action.
    """
    manifest = MANIFEST if manifest is None else manifest
    tools = channel_tools(manifest)
    unknown = sorted(EXPLICIT_HANDLERS - set(tools))
    if unknown:
        raise ValueError(f"EXPLICIT_HANDLERS names no MCP-channel tool: {unknown}")
    plan: dict[str, str] = {}
    for name in tools:
        if name in EXPLICIT_HANDLERS:
            plan[name] = "handle_" + name.removeprefix("access_")
            continue
        actions = manifest[name].actions
        if len(actions) != 1:
            raise ValueError(
                f"{name}: a generated handler realizes exactly one action, got {actions!r}"
            )
        plan[name] = "handle_" + actions[0]
    return plan


def handler_name(tool: str, manifest: Optional[Mapping[str, Any]] = None) -> str:
    """The MCPAdapter handler that serves ``tool`` (see ``dispatch_plan``)."""
    return dispatch_plan(manifest)[tool]


def _validating(cap, name: str, impl: Callable[..., dict]) -> Callable[..., dict]:
    """``impl`` behind the tool's synthetic signature: arguments (positional
    in signature order, or keyword) are validated by the same pydantic call
    model FastMCP builds for the wire, defaults applied, then handed to
    ``impl(self, **validated)``. A bad argument raises pydantic's
    ValidationError -- what FastMCP turns into the tool-call error."""
    validator = TypeAdapter(_mcp_signature_tool_fn(cap, lambda **kwargs: kwargs))
    names = [mp.name for mp in cap.mcp_signature]
    tool_sig = inspect.signature(_mcp_signature_tool_fn(cap, lambda **kwargs: kwargs))

    def handler(self, *args, **kwargs) -> dict:
        if len(args) > len(names):
            raise TypeError(f"{name}() takes {len(names)} positional arguments, got {len(args)}")
        arguments = dict(zip(names, args, strict=False))
        repeated = sorted(arguments.keys() & kwargs.keys())
        if repeated:
            raise TypeError(f"{name}() got multiple values for {repeated}")
        arguments.update(kwargs)
        return impl(self, **validator.validate_python(arguments))

    self_param = inspect.Parameter("self", inspect.Parameter.POSITIONAL_OR_KEYWORD)
    handler.__name__ = name
    handler.__qualname__ = f"MCPAdapter.{name}"
    handler.__doc__ = impl.__doc__ or f"Generated handler for {cap.name}."
    handler.__signature__ = tool_sig.replace(  # type: ignore[attr-defined]
        parameters=[self_param, *tool_sig.parameters.values()]
    )
    handler.__wrapped_impl__ = impl  # type: ignore[attr-defined]
    return handler


def _standard_impl(cap) -> Callable[..., dict]:
    """The body of a GENERATED handler: route the validated arguments."""
    (action,) = cap.actions

    def impl(self, **arguments) -> dict:
        return self._route_standard(action, arguments)

    impl.__doc__ = f"Generated handler for {cap.name}: route_capability({action!r})."
    return impl


def _handler_for(cap, tool: str, hname: str) -> Callable[..., dict]:
    """The validating handler for one tool, unbound."""
    if tool in EXPLICIT_HANDLERS:
        written = MCPAdapter.__dict__[hname]
        impl = getattr(written, "__wrapped_impl__", written)
    else:
        impl = _standard_impl(cap)
    return _validating(cap, hname, impl)


def _install_handlers(manifest: Mapping[str, Any]) -> None:
    """Bind ``handle_*`` on MCPAdapter for every production MCP tool: the
    public direct-call API, and what registration binds."""
    for tool, hname in dispatch_plan(manifest).items():
        setattr(MCPAdapter, hname, _handler_for(manifest[tool], tool, hname))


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


def _bound_handler(adapter, tool: str, cap, hname: str) -> Callable[..., dict]:
    """The handler registration binds for ``tool``: the adapter's own
    ``handle_*`` attribute when it has one (MCPAdapter's installed handlers,
    or a probe's stand-ins); for a tool an injected manifest adds, a
    generated handler built from that manifest's record."""
    handler = getattr(adapter, hname, None)
    if handler is not None:
        return handler
    if tool in EXPLICIT_HANDLERS:
        raise ValueError(f"{tool}: explicit handler {hname} missing on {adapter!r}")
    return _validating(cap, hname, _standard_impl(cap)).__get__(adapter)


def register_tools(
    mcp: FastMCP,
    adapter: MCPAdapter,
    tool_names: Collection[str],
    *,
    manifest: Optional[Mapping[str, Any]] = None,
) -> list[Tool]:
    """Register `tool_names` -- MCP-channel tools of ``manifest`` (default:
    the production manifest) -- on a FastMCP server and return the Tool
    handles, in catalog order. All tools register through the one
    manifest-driven seam (_mcp_signature_tool_fn); text/annotations come from
    each tool's manifest record via _catalog_meta; the handler is the one
    ``dispatch_plan`` names (generated or explicit).

    Which tools is the caller's to say and has no default (BL-165 AP-4): the
    server registers the client's projection at spawn
    (`MCPAdapter.projected_tools`), the budget harness and the declaration
    baselines the whole channel (`channel_tools`). A name the manifest does
    not declare for MCP is refused rather than skipped -- registering it would
    expose a tool on a channel nobody declared. For a real MCPAdapter a
    generated tool must also be served by its router's executor registry.

    The channel filter is load-bearing, not defensive (BL-084 AP-3 M1). Until
    that AP the loop walked the whole manifest, so `channels` was a declaration
    nothing enforced and catalog membership WAS exposure: a tool declared for
    HTTP and the worker but not MCP was registered anyway.
    """
    manifest = MANIFEST if manifest is None else manifest
    plan = dispatch_plan(manifest)
    wanted = set(tool_names)
    undeclared = sorted(wanted - set(plan))
    if undeclared:
        raise ValueError(f"not declared for the MCP channel: {undeclared}")
    if isinstance(adapter, MCPAdapter):
        unserved = sorted(
            name for name in wanted
            if name not in EXPLICIT_HANDLERS
            and not adapter.router.serves(manifest[name].actions[0])
        )
        if unserved:
            raise ValueError(f"no executor serves the generated tool(s): {unserved}")
    tools = [
        register_capability(
            mcp, cap, _make_dispatch(_bound_handler(adapter, name, cap, plan[name])),
            _catalog_meta(cap),
        )
        for name, cap in manifest.items()
        if name in plan and name in wanted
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


_install_handlers(MANIFEST)


def build_mcp_server(adapter: MCPAdapter) -> FastMCP:
    """The FastMCP server for one adapter, serving its grant projection.

    The single construction path: every transport serves the server this
    returns, so the registered tools and their schema cannot differ between
    transports.
    """
    mcp = FastMCP("Gepetto Access Service")
    projected = adapter.projected_tools()
    register_tools(mcp, adapter, projected)
    _logger.info(
        "MCP projection for %s: %d of %d channel tools",
        adapter.client_id, len(projected), len(channel_tools()),
    )
    return mcp


def process_anchor_from_env() -> str:
    """The process anchor an external client presents (``ACCESS_ADAPTER_ANCHOR``).

    The one read of the variable: the stdio adapter and the ``--http`` origin
    both take it from here, so the ENV registry entry for this file covers both.
    """
    return os.getenv("ACCESS_ADAPTER_ANCHOR", "")


def main(argv: Optional[Sequence[str]] = None):
    """MCP server entry point. Requires ACCESS_CLIENT_ID env var.

    ``--http`` starts the loopback MCP HTTP origin instead (BL-184 AP-3b); its
    modules load only in that branch, so a stdio start never imports them.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if "--http" in args:
        from .mcp_http_entry import main as http_main

        sys.exit(
            http_main(
                args,
                anchor=process_anchor_from_env(),
                client_id=os.getenv("ACCESS_CLIENT_ID"),
            )
        )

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

    build_mcp_server(adapter).run()


if __name__ == "__main__":
    main()
