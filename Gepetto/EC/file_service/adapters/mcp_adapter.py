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
import json
import time
from pathlib import Path
from typing import Optional

# FastMCP
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

# Same-domain imports: EC/file_service
from ..access_service import AccessService, AccessDecision
from ..file_ops import FileOperations, ClientLimits, PathValidationError, EditOperation, EditValidationError
from .http_common import diagnostics_dict

# Cross-domain imports: M2 components
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.M2.flow.operation_router import (
    OperationRouter,
    ReadParams,
    RoutedReadResult,
)


class MCPAdapter:
    """
    MCP Adapter for Access Service
    
    Coordinates between FastMCP and Access Service components.
    """
    
    # Polling configuration.
    # Session polling: binary approval, fast turnaround expected
    SESSION_POLL_INTERVAL = 3   # seconds between polls
    SESSION_POLL_MAX = 30       # max wait time
    # Write polling: human review, stay under ~60s client timeout
    WRITE_POLL_INTERVAL = 5     # seconds between polls
    WRITE_POLL_MAX = 45         # max wait time
    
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
    # All governance now handled by AccessService.check_access()
    # ========================================================================
    
    def _session_required_response(self, decision: AccessDecision) -> dict:
        """
        Build standardized session_required response.
        
        Handles both old (session_id in meta) and new (request flow) patterns.
        
        Args:
            decision: AccessDecision with status="session_required"
        
        Returns:
            MCP response dict with status, session_id, message, and meta
        """
        return {
            "status": "session_required",
            "session_id": decision.meta.get("session_id") if decision.meta else None,
            "message": f"Read session required for {self.client_id}",
            "meta": decision.meta or {}
        }
    
    def _calculate_file_hash(self, file_path: Path) -> str:
        """
        Thin wrapper around FileOperations.calculate_file_hash.

        Kept until AP-5 (adapter migration to OperationRouter), at which
        point all callers move to the router and this wrapper is removed.
        """
        return self.file_ops.calculate_file_hash(file_path)
    
    # ============================================================================
    # Approval Polling — read-only observation of session_required and
    # pending_confirmation states; never creates or modifies approvals.
    # ============================================================================
    
    def _poll_for_session(self, initial_decision, action: str, path: str):
        """
        Poll for session approval after session_required.
        
        Re-calls check_access() every SESSION_POLL_INTERVAL seconds.
        Returns as soon as status changes from session_required,
        or returns initial_decision on timeout.
        
        Args:
            initial_decision: The session_required AccessDecision
            action: Original action (read_preview, list, etc.)
            path: Original path
        
        Returns:
            AccessDecision — allow if approved, original if timeout
        """
        elapsed = 0
        while elapsed < self.SESSION_POLL_MAX:
            time.sleep(self.SESSION_POLL_INTERVAL)
            elapsed += self.SESSION_POLL_INTERVAL
            
            decision = self.access_service.check_access(
                self.client_id, action, path
            )
            
            if decision.status != "session_required":
                print(f"MCP Adapter: session poll resolved -> {decision.status} "
                      f"after {elapsed}s", file=sys.stderr, flush=True)
                return decision
        
        print(f"MCP Adapter: session poll timeout after {elapsed}s",
              file=sys.stderr, flush=True)
        return initial_decision
    
    def _poll_for_write_approval(self, request_id: str, decision: AccessDecision):
        """
        Poll for write/append request approval or rejection.
        
        Calls confirmation_hub.get_request() every WRITE_POLL_INTERVAL
        seconds. Returns the consolidated terminal response dict when the
        request reaches a terminal DB state (executed/rejected/expired/
        failed) or when the Hub reports not_found; returns None on poll
        timeout (caller produces a pending_confirmation response).
        
        Terminal response shape: {**OperationResult.as_dict(),
        **diagnostics_dict(decision)}. The OperationResult contributes the
        domain-axis fields (outcome, current_status, reason, etc.); the
        AccessDecision contributes the diagnostic-axis fields (client_id,
        resolved_path, approval_mode, approval_outcome, ...). Wire-key
        separation per BL-05Y §5.2: domain outcome lives under 'outcome',
        AccessDecision status under 'status' (Read path only).
        
        Post-BL-05X: ConfirmationHub is SQLite-backed; multi-process
        consistency is provided by SQLite WAL + busy_timeout, so no
        explicit reload step is needed before each poll read.
        
        not_found handling (BL-05Y AP-3): not_found is Hub-non-terminal
        (it is the absence of state, not a state), but is Adapter-terminal
        for polling — under atomic SQLite a request that returns not_found
        cannot later "reappear". Propagating not_found immediately gives
        the client an honest answer (false ID or cleaned-up record)
        instead of forcing a sinnloser one-minute Timeout-Wait.
        
        Args:
            request_id: The pending request ID
            decision:   The pending_confirmation AccessDecision that
                        produced this poll. Used for symmetric diagnostic
                        propagation via diagnostics_dict().
        
        Returns:
            dict with consolidated OperationResult+diagnostics when
            resolved or not_found, None on poll timeout.
        """
        elapsed = 0
        while elapsed < self.WRITE_POLL_MAX:
            time.sleep(self.WRITE_POLL_INTERVAL)
            elapsed += self.WRITE_POLL_INTERVAL
            
            result = self.confirmation_hub.get_request(request_id)
            
            if result.is_terminal() or result.outcome == "not_found":
                print(f"MCP Adapter: write poll -> {result.outcome} "
                      f"after {elapsed}s", file=sys.stderr, flush=True)
                return {**result.as_dict(), **diagnostics_dict(decision)}
        
        print(f"MCP Adapter: write poll timeout after {elapsed}s",
              file=sys.stderr, flush=True)
        return None
    
    # ============================================================================
    # Diagnostics Helper
    # ============================================================================
    
    def _response_with_diagnostics(
        self,
        decision: AccessDecision,
        response: dict,
    ) -> dict:
        """
        Build a new response dict augmented with diagnostic fields from
        the AccessDecision.
        
        Used by non-polling code paths (read-success, list-success, etc.)
        to keep diagnostic propagation symmetric with the HTTP success
        path via diagnostics_dict() from http_common. Write-polling no
        longer uses this helper — _poll_for_write_approval consumes
        OperationResult directly and spreads diagnostics inline.
        
        AccessDecision is the single source of truth for approval_mode
        and approval_outcome on this path. No overrides.
        
        Args:
            decision: AccessDecision from check_access().
            response: Base response dict (e.g. {"status": "success",
                      "path": ..., "content": ...}).
        
        Returns:
            New dict = {**response, **diagnostics_dict(decision)}. Does
            not mutate the input response dict. If both carry client_id,
            the diagnostics value wins (canonical).
        """
        return {**response, **diagnostics_dict(decision)}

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
        small build helpers. session_required triggers in-place polling
        via _handle_session_required, which itself terminates by building
        a final response — no recursion into this mapper.

        BL-058 AP-4.4. The action + params arguments enable re-routing
        from the polling helper without param reconstruction (OQ-A).
        """
        if routed.outcome == "success":
            return self._build_success_response(routed)
        if routed.outcome == "denied":
            response = {"status": "denied"}
            if routed.reason is not None:
                response["reason"] = routed.reason
            response.update(routed.diagnostics or {})
            return response
        if routed.outcome == "session_required":
            return self._handle_session_required(action, params)
        # outcome == "error"
        return self._build_error_response(routed)

    def _build_success_response(self, routed: RoutedReadResult) -> dict:
        """Compose a success response with explicit merge order.

        Order: status → data → diagnostics. On collisions, diagnostics
        keys win. This mirrors the legacy _response_with_diagnostics
        behaviour where diagnostics_dict was spread last. Known
        collision set today: empty (data and diagnostics carry disjoint
        keys). The three-update pattern is explicit so future
        extensions see the contract.
        """
        response: dict = {"status": "success"}
        response.update(routed.data or {})
        response.update(routed.diagnostics or {})
        return response

    def _build_error_response(self, routed: RoutedReadResult) -> dict:
        """Compose an error response with failure_class surfaced.

        BL-058 AP-4.4 / OQ-B: failure_class must be visible on the wire
        so the F3 smoke (Concept v0.2 §6 scenario 4) can assert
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

    def _handle_session_required(
        self,
        action: str,
        params: ReadParams,
    ) -> dict:
        """Poll for session approval by re-routing through the router.

        The helper builds the final wire response itself for every
        terminal outcome (success / denied / error) and for the timeout
        case; it never returns into _routed_read_to_mcp_response. This
        deliberately rules out a recursive Mapper-loop on persistent
        session_required states (Triangle nachschärfung).

        Polling cadence matches the legacy _poll_for_session: every
        SESSION_POLL_INTERVAL seconds, up to SESSION_POLL_MAX. The
        terminal session_required response on timeout carries the
        AccessDecision.meta payload (request_created, requested_at)
        which the router propagated into RoutedReadResult.meta.
        """
        elapsed = 0
        # Holds the most recent routed result so the timeout branch
        # can surface the final meta payload. Seeded with a placeholder
        # that is overwritten on the first iteration.
        routed: RoutedReadResult = RoutedReadResult(outcome="session_required")
        while elapsed < self.SESSION_POLL_MAX:
            time.sleep(self.SESSION_POLL_INTERVAL)
            elapsed += self.SESSION_POLL_INTERVAL

            routed = self.router.route_read(self.client_id, action, params)

            if routed.outcome == "success":
                print(
                    f"MCP Adapter: session poll resolved -> success "
                    f"after {elapsed}s",
                    file=sys.stderr, flush=True,
                )
                return self._build_success_response(routed)
            if routed.outcome == "denied":
                print(
                    f"MCP Adapter: session poll resolved -> denied "
                    f"after {elapsed}s",
                    file=sys.stderr, flush=True,
                )
                response: dict = {"status": "denied"}
                if routed.reason is not None:
                    response["reason"] = routed.reason
                response.update(routed.diagnostics or {})
                return response
            if routed.outcome == "error":
                print(
                    f"MCP Adapter: session poll resolved -> error "
                    f"after {elapsed}s",
                    file=sys.stderr, flush=True,
                )
                return self._build_error_response(routed)
            # outcome still session_required — continue polling.

        print(
            f"MCP Adapter: session poll timeout after {elapsed}s",
            file=sys.stderr, flush=True,
        )
        response = {
            "status": "session_required",
            "message": f"Read session required for {self.client_id}",
            "meta": dict(routed.meta or {}),
        }
        response.update(routed.diagnostics or {})
        return response
    
    # ============================================================================
    # Read Operations
    # ============================================================================
    
    def handle_list(self, path: str) -> dict:
        """Handle access_list tool call."""
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "list", path)
        
        # Poll for session approval if needed.
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "list", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            # Format response based on decision
            if decision.status == "session_required":
                return self._response_with_diagnostics(
                    decision,
                    self._session_required_response(decision),
                )
            else:
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": decision.status,
                        "reason": decision.reason,
                    },
                )
        
        # Execute operation (decision.status == "allow")
        try:
            result = self.file_ops.list_directory(path, self.client_limits)
            
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    **result,
                },
            )
        
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": str(e)},
            )
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_preview(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_preview tool call."""
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_preview", path)
        
        # Poll for session approval if needed.
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "read_preview", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            if decision.status == "session_required":
                return self._response_with_diagnostics(
                    decision,
                    self._session_required_response(decision),
                )
            else:
                return self._response_with_diagnostics(
                    decision,
                    {"status": decision.status, "reason": decision.reason},
                )
        
        # Execute operation (decision.status == "allow")
        try:
            result = self.file_ops.read_preview(path, lines, self.client_limits)
            
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    "path": path,
                    "content": result.content,
                    "lines_returned": result.lines_returned,
                    "total_lines": result.total_lines,
                    "truncated": result.truncated,
                    "truncation_marker": result.truncation_marker,
                },
            )
        
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": str(e)},
            )
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_tail(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_tail tool call."""
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_tail", path)
        
        # Poll for session approval if needed.
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "read_tail", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            if decision.status == "session_required":
                return self._response_with_diagnostics(
                    decision,
                    self._session_required_response(decision),
                )
            else:
                return self._response_with_diagnostics(
                    decision,
                    {"status": decision.status, "reason": decision.reason},
                )
        
        # Execute operation (decision.status == "allow")
        try:
            result = self.file_ops.read_tail(path, lines, self.client_limits)
            
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    "path": path,
                    "content": result.content,
                    "lines_returned": result.lines_returned,
                    "total_lines": result.total_lines,
                    "truncated": result.truncated,
                    "truncation_marker": result.truncation_marker,
                },
            )
        
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": str(e)},
            )
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_range(self, path: str, start: int, end: int) -> dict:
        """Handle access_read_range tool call."""
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_range", path)
        
        # Poll for session approval if needed.
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "read_range", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            if decision.status == "session_required":
                return self._response_with_diagnostics(
                    decision,
                    self._session_required_response(decision),
                )
            else:
                return self._response_with_diagnostics(
                    decision,
                    {"status": decision.status, "reason": decision.reason},
                )
        
        # Execute operation (decision.status == "allow")
        try:
            result = self.file_ops.read_range(path, start, end, self.client_limits)
            
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    "path": path,
                    "content": result.content,
                    "lines_returned": result.lines_returned,
                    "total_lines": result.total_lines,
                    "truncated": result.truncated,
                    "truncation_marker": result.truncation_marker,
                },
            )
        
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": str(e)},
            )
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_search_content(self, query: str, path: str = ".",
                              file_pattern: str = "*", max_results: int = 20,
                              context_lines: int = 2) -> dict:
        """Handle access_search_content tool call"""
        self._ensure_config_freshness()
        
        decision = self.access_service.check_access(
            self.client_id, "search_content", path
        )
        
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "search_content", path)
        
        if decision.status != "allow":
            if decision.status == "session_required":
                return self._response_with_diagnostics(
                    decision,
                    self._session_required_response(decision),
                )
            else:
                return self._response_with_diagnostics(
                    decision,
                    {"status": decision.status, "reason": decision.reason},
                )
        
        try:
            result = self.file_ops.search_content(
                query=query,
                path=path,
                file_pattern=file_pattern,
                max_results=max_results,
                context_lines=context_lines,
            )
            
            return self._response_with_diagnostics(
                decision,
                {"status": "success", **result},
            )
        
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": str(e)},
            )
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_multi(self, paths: list[str], lines: int = 80) -> dict:
        """Handle access_read_multi tool call"""
        self._ensure_config_freshness()
        
        results = []
        for p in paths:
            # Per-file governance check
            decision = self.access_service.check_access(
                self.client_id, "read_preview", p
            )
            
            if decision.status == "session_required":
                decision = self._poll_for_session(decision, "read_preview", p)
            
            if decision.status != "allow":
                results.append(
                    self._response_with_diagnostics(
                        decision,
                        {
                            "path": p,
                            "status": decision.status,
                            "reason": decision.reason,
                        },
                    )
                )
                continue
            
            try:
                result = self.file_ops.read_preview(p, lines, self.client_limits)
                results.append(
                    self._response_with_diagnostics(
                        decision,
                        {
                            "path": p,
                            "status": "success",
                            "content": result.content,
                            "lines_returned": result.lines_returned,
                            "total_lines": result.total_lines,
                            "truncated": result.truncated,
                        },
                    )
                )
            except PathValidationError as e:
                results.append(
                    self._response_with_diagnostics(
                        decision,
                        {"path": p, "status": "denied", "reason": str(e)},
                    )
                )
            except Exception as e:
                results.append({"path": p, "status": "error", "reason": str(e)})
        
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
        
        decision = self.access_service.check_access(self.client_id, "tree", path)
        
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "tree", path)
        
        if decision.status != "allow":
            if decision.status == "session_required":
                return self._response_with_diagnostics(
                    decision,
                    self._session_required_response(decision),
                )
            else:
                return self._response_with_diagnostics(
                    decision,
                    {"status": decision.status, "reason": decision.reason},
                )
        
        try:
            result = self.file_ops.directory_tree(
                path,
                max_depth=max_depth,
                exclude_patterns=exclude_patterns,
            )
            
            return self._response_with_diagnostics(
                decision,
                {"status": "success", **result},
            )
        
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": str(e)},
            )
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    # ============================================================================
    # Write Operations
    # ============================================================================
    
    def handle_write(self, path: str, content: str) -> dict:
        """
        Handle access_write tool call.
        
        Dual-path:
        - write_auto_approve=True  → execute directly → success
        - write_auto_approve=False → ConfirmationHub → pending → poll
        
        Args:
            path: Relative path to file
            content: New file content
        
        Returns:
            {"status": "success"/"pending_confirmation"/"denied", ...}
        """
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper
        decision = self.access_service.check_access(self.client_id, "write", path)
        
        # Handle access denial.
        if decision.status == "denied":
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": decision.reason},
            )
        
        # Auto-approved: execute directly.
        if decision.status == "allow":
            try:
                self.file_ops.validate_and_resolve_path(path)
            except PathValidationError as e:
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": f"Invalid path: {e}", "path": path},
                )
            
            self.file_ops.write_file(path, content)
            bytes_written = len(content.encode('utf-8'))
            return self._response_with_diagnostics(
                decision,
                {"status": "success", "path": path, "bytes_written": bytes_written},
            )
        
        # Pending confirmation: validate path and create request
        
        # Validate path (CRITICAL!)
        try:
            target_path = self.file_ops.validate_and_resolve_path(path)
        except PathValidationError as e:
            # Path validation failed
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "denied",
                    "reason": f"Invalid path: {e}",
                    "path": path,
                },
            )
        
        # Calculate target_pre_hash if file exists
        target_pre_hash = None
        if target_path.exists():
            target_pre_hash = self._calculate_file_hash(target_path)
        
        # Create Pending Request
        request_id = self.confirmation_hub.create_request(
            client_id=self.client_id,
            action="write",
            path=path,
            content=content,
            target_pre_hash=target_pre_hash
        )
        
        # Poll for write approval.
        poll_result = self._poll_for_write_approval(request_id, decision)
        if poll_result is not None:
            return poll_result
        
        # Timeout: return pending as before (backward compatible)
        return self._response_with_diagnostics(
            decision,
            {
                "status": "pending_confirmation",
                "request_id": request_id,
                "message": f"Write to {path} requires confirmation. Use access_admin to approve.",
                "path": path,
                "expires_in_minutes": self.confirmation_hub.timeout_minutes,
            },
        )
    
    def handle_append(self, path: str, content: str) -> dict:
        """
        Handle access_append tool call.
        
        Dual-path:
        - write_auto_approve=True  → execute directly → success
        - write_auto_approve=False → ConfirmationHub → pending → poll
        - Append to non-existent file → denied
        
        Args:
            path: Relative path to file
            content: Content to append
        
        Returns:
            {"status": "success"/"pending_confirmation"/"denied", ...}
        """
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper
        decision = self.access_service.check_access(self.client_id, "append", path)
        
        # Handle access denial.
        if decision.status == "denied":
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": decision.reason},
            )
        
        # Auto-approved: execute directly.
        if decision.status == "allow":
            try:
                target_path = self.file_ops.validate_and_resolve_path(path)
            except PathValidationError as e:
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": f"Invalid path: {e}", "path": path},
                )
            
            if not target_path.exists():
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": "denied",
                        "reason": f"Cannot append to non-existent file: {path}",
                        "path": path,
                    },
                )
            
            self.file_ops.append_file(path, content)
            bytes_written = len(content.encode('utf-8'))
            return self._response_with_diagnostics(
                decision,
                {"status": "success", "path": path, "bytes_written": bytes_written},
            )
        
        # Pending confirmation: validate path and create request
        
        # Validate path (CRITICAL!)
        try:
            target_path = self.file_ops.validate_and_resolve_path(path)
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "denied",
                    "reason": f"Invalid path: {e}",
                    "path": path,
                },
            )
        
        # Append requires existing file
        if not target_path.exists():
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "denied",
                    "reason": f"Cannot append to non-existent file: {path}",
                    "path": path,
                },
            )
        
        # Calculate target_pre_hash (REQUIRED for append!)
        target_pre_hash = self._calculate_file_hash(target_path)
        
        # Create Pending Request
        request_id = self.confirmation_hub.create_request(
            client_id=self.client_id,
            action="append",
            path=path,
            content=content,
            target_pre_hash=target_pre_hash
        )
        
        # Poll for write approval.
        poll_result = self._poll_for_write_approval(request_id, decision)
        if poll_result is not None:
            return poll_result
        
        # Timeout: return pending as before (backward compatible)
        return self._response_with_diagnostics(
            decision,
            {
                "status": "pending_confirmation",
                "request_id": request_id,
                "message": f"Append to {path} requires confirmation. Use access_admin to approve.",
                "path": path,
                "expires_in_minutes": self.confirmation_hub.timeout_minutes,
            },
        )
    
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
            # Dry-run: use read_preview access path (session gate, no pending)
            # Pragmatic governance reuse for the dry-run path.
            decision = self.access_service.check_access(
                self.client_id, "read_preview", path
            )
            
            if decision.status == "session_required":
                decision = self._poll_for_session(decision, "read_preview", path)
            
            if decision.status != "allow":
                if decision.status == "session_required":
                    return self._response_with_diagnostics(
                        decision,
                        self._session_required_response(decision),
                    )
                return self._response_with_diagnostics(
                    decision,
                    {"status": decision.status, "reason": decision.reason},
                )
            
            # Execute edit (pure logic, no disk write)
            try:
                result = self.file_ops.edit_file(path, operations)
            except EditValidationError as e:
                return {
                    "status": "error",
                    "error": "edit_validation_failed",
                    "message": str(e),
                    "details": e.details,
                }
            except PathValidationError as e:
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": str(e)},
                )
            except (FileNotFoundError, ValueError) as e:
                return {"status": "error", "message": str(e)}
            except Exception as e:
                return {"status": "error", "message": str(e)}
            
            # Success: return preview
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    "dry_run": True,
                    "path": result["path"],
                    "diff": result["diff"],
                    "edits_preview": result["edits_applied"],
                },
            )
        
        else:
            # Write flow: edit governance → validate → pending_confirmation
            decision = self.access_service.check_access(
                self.client_id, "edit", path
            )
            
            if decision.status == "denied":
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": decision.reason},
                )
            
            # Validate + compute content_after BEFORE creating pending request
            try:
                result = self.file_ops.edit_file(path, operations)
            except EditValidationError as e:
                return {
                    "status": "error",
                    "error": "edit_validation_failed",
                    "message": str(e),
                    "details": e.details,
                }
            except PathValidationError as e:
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": str(e)},
                )
            except (FileNotFoundError, ValueError) as e:
                return {"status": "error", "message": str(e)}
            except Exception as e:
                return {"status": "error", "message": str(e)}
            
            # Auto-approved: write content_after directly.
            if decision.status == "allow":
                self.file_ops.write_file(path, result["content_after"])
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": "success",
                        "path": result["path"],
                        "diff": result["diff"],
                        "edits_applied": result["edits_applied"],
                    },
                )
            
            # Pending confirmation: create request with content_after
            
            # Calculate target_pre_hash
            try:
                target_path = self.file_ops.validate_and_resolve_path(path)
                target_pre_hash = self._calculate_file_hash(target_path)
            except PathValidationError as e:
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": str(e)},
                )
            
            # Create pending request with computed content_after
            request_id = self.confirmation_hub.create_request(
                client_id=self.client_id,
                action="write",  # WriteExecutor knows "write" = overwrite with content
                path=path,
                content=result["content_after"],
                target_pre_hash=target_pre_hash
            )
            
            # Poll for approval
            poll_result = self._poll_for_write_approval(request_id, decision)
            if poll_result is not None:
                return poll_result
            
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "pending_confirmation",
                    "request_id": request_id,
                    "message": f"Edit to {path} requires confirmation. Use access_admin to approve.",
                    "path": path,
                    "diff": result["diff"],
                    "edits_applied": result["edits_applied"],
                    "expires_in_minutes": self.confirmation_hub.timeout_minutes,
                },
            )
    
    def handle_delete(self, path: str) -> dict:
        """
        Handle access_delete tool call.
        
        Dual-path:
        - write_auto_approve=True  → delete directly → success
        - write_auto_approve=False → ConfirmationHub → pending → poll
        - Directories not supported
        
        Args:
            path: Relative path to file
        
        Returns:
            {"status": "success"/"pending_confirmation"/"denied"/"error", ...}
        """
        self._ensure_config_freshness()
        
        # Check access via central gatekeeper
        decision = self.access_service.check_access(self.client_id, "delete", path)
        
        # Handle access denial or file-not-found (from check_access)
        if decision.status == "denied":
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": decision.reason},
            )

        # Auto-approved: delete directly via file_ops.
        if decision.status == "allow":
            try:
                result = self.file_ops.delete_file(path)
            except FileNotFoundError:
                return {
                    "status": "error", "error": "file_not_found",
                    "message": f"File not found: {path}"
                }
            except IsADirectoryError:
                return {
                    "status": "error", "error": "directory_not_supported",
                    "message": f"Cannot delete directories: {path}"
                }
            except PathValidationError as e:
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": "denied",
                        "reason": f"Invalid path: {e}",
                        "path": path,
                    },
                )
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    "path": result["path"],
                    "bytes_deleted": result["bytes_deleted"],
                },
            )

        # Pending confirmation: validate target without deleting, then hand off to Hub.
        try:
            target_path = self.file_ops.validate_and_resolve_path(path)
        except PathValidationError as e:
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "denied",
                    "reason": f"Invalid path: {e}",
                    "path": path,
                },
            )
        if not target_path.exists():
            return {
                "status": "error", "error": "file_not_found",
                "message": f"File not found: {path}"
            }
        if target_path.is_dir():
            return {
                "status": "error", "error": "directory_not_supported",
                "message": f"Cannot delete directories: {path}"
            }

        # Calculate target_pre_hash (for pending request)
        target_pre_hash = self._calculate_file_hash(target_path)

        # Create pending request (content=None for delete)
        request_id = self.confirmation_hub.create_request(
            client_id=self.client_id,
            action="delete",
            path=path,
            content=None,
            target_pre_hash=target_pre_hash
        )

        # Poll for write approval.
        poll_result = self._poll_for_write_approval(request_id, decision)
        if poll_result is not None:
            return poll_result

        # Timeout: return pending
        return self._response_with_diagnostics(
            decision,
            {
                "status": "pending_confirmation",
                "request_id": request_id,
                "message": f"Delete of {path} requires confirmation. Use access_admin to approve.",
                "path": path,
                "target_pre_hash": target_pre_hash,
                "expires_in_minutes": self.confirmation_hub.timeout_minutes,
            },
        )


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
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def access_list(path: str) -> dict:
        """List directory contents for a relative workspace path."""
        return adapter.handle_list(path)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def access_read_preview(path: str, lines: int = 80) -> dict:
        """Read the first N lines of a file for a quick preview. Path is relative."""
        return adapter.handle_read_preview(path, lines)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def access_read_tail(path: str, lines: int = 80) -> dict:
        """Read the last N lines of a file. Useful for logs and recent entries."""
        return adapter.handle_read_tail(path, lines)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def access_read_range(path: str, start: int, end: int) -> dict:
        """Read a line range from a file. Lines are 1-based and inclusive."""
        return adapter.handle_read_range(path, start, end)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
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
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def access_read_multi(
        paths: list[str],
        lines: int = 80,
    ) -> dict:
        """Read first N lines of multiple files. Returns partial results on per-file errors."""
        return adapter.handle_read_multi(paths, lines)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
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
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False))
    def access_write(path: str, content: str) -> dict:
        """Overwrite a file completely. Requires human approval before execution."""
        return adapter.handle_write(path, content)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
    def access_append(path: str, content: str) -> dict:
        """Append content to an existing file. Requires human approval before execution."""
        return adapter.handle_append(path, content)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False))
    def access_edit(
        path: str,
        edits: list[dict],
        dry_run: bool = False,
    ) -> dict:
        """Apply search-and-replace edits. Set dry_run=True to preview changes without writing."""
        return adapter.handle_edit(path, edits, dry_run)
    
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False))
    def access_delete(path: str) -> dict:
        """Delete a file. Requires human approval. Directories not supported."""
        return adapter.handle_delete(path)
    
    # Run server
    mcp.run()


if __name__ == "__main__":
    main()
