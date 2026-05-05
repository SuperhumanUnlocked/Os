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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   MCP server adapter for external LLM clients (Claude, ChatGPT).
#   Provides file operations with session and policy enforcement.
#   Step 0 refactored to use central AccessService.check_access().
# Version: "0.3.0"
# DocID: "b2c3d4e5f6a7889012345678901234bc"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.AccessService"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn:
#   - "pip:fastmcp@2.14.0"
#   - "pip:pyyaml@6.0.1"
# ---

"""
MCP Adapter for Access Service

Provides MCP server for external LLM clients (Claude Desktop, ChatGPT Desktop).

Read Tools:
- access_list: List directory contents
- access_read_preview: Read first N lines
- access_read_tail: Read last N lines
- access_read_range: Read line range

Write Tools (ACCESS-3):
- access_write: Overwrite file (requires confirmation)
- access_append: Append to file (requires confirmation)
- access_edit: Search-and-replace edits (requires confirmation)
- access_delete: Delete file (requires confirmation)

Security:
- Session-based read approval for external clients
- Zone-based policy enforcement
- Write operations ALWAYS pending (even for admin!)
- Path validation (CRITICAL!)
- Output limits (max_lines, max_bytes)
"""

import sys
import os
import json
import time
import hashlib
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

# FastMCP
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

# Same-domain imports: EC/file_service
from ..access_service import AccessService, AccessDecision
from ..file_ops import FileOperations, ClientLimits, PathValidationError, EditOperation, EditValidationError
from .http_common import diagnostics_dict

# Cross-domain imports: M2 components
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub


class MCPAdapter:
    """
    MCP Adapter for Access Service
    
    Coordinates between FastMCP and Access Service components.
    """
    
    # B1: Polling configuration (Phase 2.20b)
    # Session polling: binary approval, fast turnaround expected
    SESSION_POLL_INTERVAL = 3   # seconds between polls
    SESSION_POLL_MAX = 30       # max wait time
    # Write polling: human review, stay under ~60s client timeout
    WRITE_POLL_INTERVAL = 5     # seconds between polls
    WRITE_POLL_MAX = 45         # max wait time
    
    def __init__(
        self,
        client_id: str,
        audit_log_path: Optional[Path] = None,
        mk_db_path: Optional[Path] = None,
    ):
        """
        Initialize MCP Adapter.
        
        Args:
            client_id:      Client identifier from ACCESS_CLIENT_ID env var
            audit_log_path: Optional path for audit log (for testing)
            mk_db_path:     Optional path to MK/governance.db. If None, the
                            AccessService resolves to the repo-relative
                            default (BL-046 Slice 1 C-2). Tests pass an
                            ephemeral governance.db built by
                            ``make_test_governance_db``.
        """
        self.client_id = client_id
        
        # Load configuration
        config_path = Path(__file__).parent.parent / "config"
        self.access_service = AccessService(config_path, mk_db_path=mk_db_path)
        
        # JIT config freshness tracking (Phase 2.10d)
        self._config_yaml_path = config_path / "service.yaml"
        self._last_config_sig = self._get_config_signature()
        
        # Get client via MKStore (BL-046 Slice 1 C-2).
        # self.access_service.config.clients was removed along with the
        # clients_config namespace hack; we read the Client snapshot
        # directly from governance.db.
        self.client = self.access_service.mk_store.get_client(client_id)
        if self.client is None or self.client.display_name is None:
            raise ValueError(f"Unknown or unoccupied client_id: {client_id}")
        
        self.client_type = self.client.client_type
        
        # Get client limits via central method (Step 0 refactor)
        self.client_limits = self.access_service.get_client_limits(client_id)
        
        # Get components
        self.file_ops = self.access_service.file_ops
        self.confirmation_hub = self.access_service.confirmation_hub
        
        # Audit log setup (injectable for tests)
        if audit_log_path is not None:
            self.audit_log_path = audit_log_path
        else:
            # Use audit_log_path from AccessService (NOT workspace_root!)
            self.audit_log_path = Path(self.access_service.audit_log_path)
        
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Check if we should store absolute paths in audit
        # BL-046 Slice 1 C-2: direct access to service_config (the
        # config.raw namespace hack was removed).
        self.audit_store_absolute = self.access_service.service_config.get(
            "logging", {}
        ).get("audit", {}).get("store_absolute_paths", False)
    
    # ========================================================================
    # JIT Config Freshness (Phase 2.10d)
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
    # Step 0 Refactor: Removed _check_session() and _check_policy()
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
    
    def _write_audit_log(self, entry: dict):
        """
        Write entry to audit log file.
        
        Args:
            entry: Audit log entry
        """
        # Write to file (authoritative)
        try:
            with open(self.audit_log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
                f.flush()  # SYNC flush for governance events
        except Exception as e:
            print(f"Warning: Failed to write audit log: {e}", file=sys.stderr, flush=True)
    
    def _calculate_file_hash(self, file_path: Path) -> str:
        """
        Calculate SHA256 hash of file content.
        
        Args:
            file_path: Path to file
        
        Returns:
            Hash string in format "sha256:<hex>"
        """
        sha256 = hashlib.sha256()
        with file_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"
    
    # ============================================================================
    # B1: Approval Polling (Phase 2.20b)
    # DR-1: ONLY for session_required and pending_confirmation
    # DR-3: Read-only polling, no side effects, no create_request()
    # DR-7: Observe-only — never changes approval mechanism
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
        
        Calls confirmation_hub.reload() + get_request() every
        WRITE_POLL_INTERVAL seconds. Returns result dict if resolved,
        None if timeout (caller returns pending_confirmation).
        
        BL-051 AP-10.5b F1: returned dicts carry diagnostic fields
        (client_id, resolved_path, client_workspace_root,
        requested_path_kind) from the original AccessDecision plus
        adapter-specific approval_mode/approval_outcome overrides:
          - executed         → workflow + approved
          - rejected         → workflow + rejected
          - other terminal   → workflow + pending
        ConfirmationHub-asynchrony makes these adapter knowledge:
        check_access() returned pending_confirmation; the resolution
        happened later, when the operator acted on the pending request.
        
        Args:
            request_id: The pending request ID
            decision:   The pending_confirmation AccessDecision that
                        produced this poll. Used by
                        _response_with_diagnostics() for symmetric
                        diagnostic propagation.
        
        Returns:
            dict with status if resolved, None on timeout
        """
        elapsed = 0
        while elapsed < self.WRITE_POLL_MAX:
            time.sleep(self.WRITE_POLL_INTERVAL)
            elapsed += self.WRITE_POLL_INTERVAL
            
            self.confirmation_hub.reload()
            request = self.confirmation_hub.get_request(request_id)
            
            if request is None:
                # NOTE: Current implementation assumption —
                # ConfirmationHub cleans up requests only after
                # successful execution. If cleanup behavior changes,
                # this inference must be revisited.
                print(f"MCP Adapter: write poll -> executed (request gone) "
                      f"after {elapsed}s", file=sys.stderr, flush=True)
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": "executed",
                        "request_id": request_id,
                        "message": "Write operation was approved and executed.",
                    },
                    override_mode="workflow",
                    override_outcome="approved",
                )
            
            if request["status"] == "executed":
                print(f"MCP Adapter: write poll -> executed after {elapsed}s",
                      file=sys.stderr, flush=True)
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": "executed",
                        "request_id": request_id,
                        "message": "Write approved and executed.",
                    },
                    override_mode="workflow",
                    override_outcome="approved",
                )
            
            if request["status"] == "rejected":
                reason = request.get("reason", "Request rejected")
                print(f"MCP Adapter: write poll -> rejected ({reason}) "
                      f"after {elapsed}s", file=sys.stderr, flush=True)
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": "rejected",
                        "request_id": request_id,
                        "reason": reason,
                    },
                    override_mode="workflow",
                    override_outcome="rejected",
                )
            
            if request["status"] not in ("pending",):
                # Any other terminal state (expired, execution_failed)
                print(f"MCP Adapter: write poll -> {request['status']} "
                      f"after {elapsed}s", file=sys.stderr, flush=True)
                return self._response_with_diagnostics(
                    decision,
                    {
                        "status": request["status"],
                        "request_id": request_id,
                    },
                    override_mode="workflow",
                    override_outcome="pending",
                )
        
        print(f"MCP Adapter: write poll timeout after {elapsed}s",
              file=sys.stderr, flush=True)
        return None
    
    # ============================================================================
    # Diagnostics Helper (BL-051 AP-10.5b F1 + F6/F7)
    # ============================================================================
    
    def _response_with_diagnostics(
        self,
        decision: AccessDecision,
        response: dict,
        *,
        override_mode: Optional[str] = None,
        override_outcome: Optional[str] = None,
    ) -> dict:
        """
        Build a new response dict augmented with diagnostic fields from
        the AccessDecision.
        
        Symmetric with the HTTP success path: uses diagnostics_dict()
        from http_common so client_id, approval_mode, approval_outcome,
        resolved_path, client_workspace_root, and requested_path_kind
        appear identically across HTTP 200 responses and MCP tool
        responses.
        
        AccessDecision is the single source of truth (Option I) for
        approval_mode and approval_outcome. The MCP adapter overrides
        these fields ONLY in the write-polling specialcase: the
        ConfirmationHub-asynchrony resolves AFTER check_access() returned,
        so executed/rejected/timeout outcomes are adapter knowledge that
        check_access could not have produced.
        
        Args:
            decision:         AccessDecision from check_access().
            response:         Base response dict (e.g. {"status": "success",
                              "path": ..., "content": ...}).
            override_mode:    If set, replaces approval_mode from decision.
            override_outcome: If set, replaces approval_outcome from decision.
        
        Returns:
            New dict = {**response, **diagnostics_dict(decision)} with
            optional overrides applied last. Does not mutate the input
            response dict. If both response and diagnostics carry
            client_id, the diagnostics value wins (canonical).
        """
        out = {**response, **diagnostics_dict(decision)}
        if override_mode is not None:
            out["approval_mode"] = override_mode
        if override_outcome is not None:
            out["approval_outcome"] = override_outcome
        return out
    
    # ============================================================================
    # Read Operations (ACCESS-2)
    # ============================================================================
    
    def handle_list(self, path: str) -> dict:
        """Handle access_list tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "list", path)
        
        # B1: Poll for session approval if needed (DR-1: ONLY session_required)
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "list", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_list",
                "action": "read",
                "path": path,
                "result": decision.status,
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
            
            # Audit log
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_list",
                "action": "read",
                "path": result["path"],
                "result": "success",
                "items_returned": result["total_items"],
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
        """Handle access_read_preview tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_preview", path)
        
        # B1: Poll for session approval if needed (DR-1: ONLY session_required)
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "read_preview", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_preview",
                "action": "read",
                "path": path,
                "result": decision.status,
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
            
            # Audit log
            audit_entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_preview",
                "action": "read",
                "path": path,
                "result": "success",
                "lines_requested": lines,
                "lines_returned": result.lines_returned,
                "bytes_returned": len(result.content.encode('utf-8')),
                "truncated": result.truncated,
                "duration_ms": int((time.time() - start_time) * 1000)
            }
            
            # Add absolute path only for non-external if configured
            if self.audit_store_absolute and self.client_type != "external":
                try:
                    abs_path = (self.access_service.workspace_root / path).resolve()
                    audit_entry["path_absolute"] = str(abs_path)
                except:
                    pass
            
            self._write_audit_log(audit_entry)
            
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
        """Handle access_read_tail tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_tail", path)
        
        # B1: Poll for session approval if needed (DR-1: ONLY session_required)
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "read_tail", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_tail",
                "action": "read",
                "path": path,
                "result": decision.status,
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
            
            # Audit log
            audit_entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_tail",
                "action": "read",
                "path": path,
                "result": "success",
                "lines_requested": lines,
                "lines_returned": result.lines_returned,
                "bytes_returned": len(result.content.encode('utf-8')),
                "truncated": result.truncated,
                "duration_ms": int((time.time() - start_time) * 1000)
            }
            
            if self.audit_store_absolute and self.client_type != "external":
                try:
                    abs_path = (self.access_service.workspace_root / path).resolve()
                    audit_entry["path_absolute"] = str(abs_path)
                except:
                    pass
            
            self._write_audit_log(audit_entry)
            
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
        """Handle access_read_range tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_range", path)
        
        # B1: Poll for session approval if needed (DR-1: ONLY session_required)
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "read_range", path)
        
        # Handle non-success decisions
        if decision.status != "allow":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_range",
                "action": "read",
                "path": path,
                "result": decision.status,
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
            
            # Audit log
            audit_entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_range",
                "action": "read",
                "path": path,
                "result": "success",
                "range_start": start,
                "range_end": end,
                "lines_returned": result.lines_returned,
                "bytes_returned": len(result.content.encode('utf-8')),
                "truncated": result.truncated,
                "duration_ms": int((time.time() - start_time) * 1000)
            }
            
            if self.audit_store_absolute and self.client_type != "external":
                try:
                    abs_path = (self.access_service.workspace_root / path).resolve()
                    audit_entry["path_absolute"] = str(abs_path)
                except:
                    pass
            
            self._write_audit_log(audit_entry)
            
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
        start_time = time.time()
        
        decision = self.access_service.check_access(
            self.client_id, "search_content", path
        )
        
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "search_content", path)
        
        if decision.status != "allow":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_search_content",
                "action": "read",
                "path": path,
                "result": decision.status,
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
            
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_search_content",
                "action": "read",
                "path": result["path"],
                "result": "success",
                "query": query,
                "match_count": result["match_count"],
                "files_searched": result["files_searched"],
                "truncated": result["truncated"],
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
        start_time = time.time()
        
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
        
        self._write_audit_log({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": self.client_id,
            "client_type": self.client_type,
            "tool": "access_read_multi",
            "action": "read",
            "paths_requested": len(paths),
            "paths_success": sum(1 for r in results if r["status"] == "success"),
            "duration_ms": int((time.time() - start_time) * 1000)
        })
        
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
        start_time = time.time()
        
        decision = self.access_service.check_access(self.client_id, "tree", path)
        
        if decision.status == "session_required":
            decision = self._poll_for_session(decision, "tree", path)
        
        if decision.status != "allow":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_tree",
                "action": "read",
                "path": path,
                "result": decision.status,
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
            
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_tree",
                "action": "read",
                "path": result["path"],
                "result": "success",
                "entry_count": result["entry_count"],
                "truncated": result["truncated"],
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
    # Write Operations (ACCESS-3)
    # ============================================================================
    
    def handle_write(self, path: str, content: str) -> dict:
        """
        Handle access_write tool call.
        
        Dual-path (WP 3.3b — INV-4 Unified Client Model):
        - write_auto_approve=True  → execute directly → success
        - write_auto_approve=False → ConfirmationHub → pending → poll
        
        Args:
            path: Relative path to file
            content: New file content
        
        Returns:
            {"status": "success"/"pending_confirmation"/"denied", ...}
        """
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper
        decision = self.access_service.check_access(self.client_id, "write", path)
        
        # Handle policy denial (zone forbidden)
        if decision.status == "denied":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_write",
                "action": "write",
                "path": path,
                "result": "denied",
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": decision.reason},
            )
        
        # Auto-approved: execute directly (WP 3.3b — INV-4)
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
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_write",
                "action": "write",
                "path": path,
                "result": "success",
                "confirmation_policy": "auto",
                "decision": "auto_approved",
                "bytes_written": bytes_written,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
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
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_write",
                "action": "write",
                "path": path,
                "result": "denied",
                "reason": f"path_validation_failed: {e}",
                "duration_ms": int((time.time() - start_time) * 1000)
            })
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
        
        # Audit (SYNC!)
        self._write_audit_log({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": self.client_id,
            "client_type": self.client_type,
            "tool": "access_write",
            "action": "write",
            "path": path,
            "result": "pending",
            "request_id": request_id,
            "duration_ms": int((time.time() - start_time) * 1000)
        })
        
        # B1: Poll for write approval (DR-1: ONLY pending_confirmation)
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
        
        Dual-path (WP 3.3b — INV-4 Unified Client Model):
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
        start_time = time.time()
        
        # Check access via central gatekeeper
        decision = self.access_service.check_access(self.client_id, "append", path)
        
        # Handle policy denial (zone forbidden)
        if decision.status == "denied":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_append",
                "action": "append",
                "path": path,
                "result": "denied",
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": decision.reason},
            )
        
        # Auto-approved: execute directly (WP 3.3b — INV-4)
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
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_append",
                "action": "append",
                "path": path,
                "result": "success",
                "confirmation_policy": "auto",
                "decision": "auto_approved",
                "bytes_written": bytes_written,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return self._response_with_diagnostics(
                decision,
                {"status": "success", "path": path, "bytes_written": bytes_written},
            )
        
        # Pending confirmation: validate path and create request
        
        # Validate path (CRITICAL!)
        try:
            target_path = self.file_ops.validate_and_resolve_path(path)
        except PathValidationError as e:
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_append",
                "action": "append",
                "path": path,
                "result": "denied",
                "reason": f"path_validation_failed: {e}",
                "duration_ms": int((time.time() - start_time) * 1000)
            })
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
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_append",
                "action": "append",
                "path": path,
                "result": "denied",
                "reason": "file_not_exists",
                "duration_ms": int((time.time() - start_time) * 1000)
            })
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
        
        # Audit (SYNC!)
        self._write_audit_log({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": self.client_id,
            "client_type": self.client_type,
            "tool": "access_append",
            "action": "append",
            "path": path,
            "result": "pending",
            "request_id": request_id,
            "duration_ms": int((time.time() - start_time) * 1000)
        })
        
        # B1: Poll for write approval (DR-1: ONLY pending_confirmation)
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
    # Edit Operations (WP-5)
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
        start_time = time.time()
        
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
            # Pragmatic governance reuse for Phase 2.20b
            decision = self.access_service.check_access(
                self.client_id, "read_preview", path
            )
            
            if decision.status == "session_required":
                decision = self._poll_for_session(decision, "read_preview", path)
            
            if decision.status != "allow":
                self._write_audit_log({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "client_id": self.client_id,
                    "client_type": self.client_type,
                    "tool": "access_edit",
                    "action": "read",
                    "path": path,
                    "dry_run": True,
                    "result": decision.status,
                    "reason": decision.reason,
                    "duration_ms": int((time.time() - start_time) * 1000)
                })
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
                self._write_audit_log({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "client_id": self.client_id,
                    "client_type": self.client_type,
                    "tool": "access_edit",
                    "action": "read",
                    "path": path,
                    "dry_run": True,
                    "result": "validation_error",
                    "duration_ms": int((time.time() - start_time) * 1000)
                })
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
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_edit",
                "action": "read",
                "path": result["path"],
                "dry_run": True,
                "result": "success",
                "edits_applied": result["edits_applied"],
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
                self._write_audit_log({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "client_id": self.client_id,
                    "client_type": self.client_type,
                    "tool": "access_edit",
                    "action": "edit",
                    "path": path,
                    "dry_run": False,
                    "result": "denied",
                    "reason": decision.reason,
                    "duration_ms": int((time.time() - start_time) * 1000)
                })
                return self._response_with_diagnostics(
                    decision,
                    {"status": "denied", "reason": decision.reason},
                )
            
            # Validate + compute content_after BEFORE creating pending request
            try:
                result = self.file_ops.edit_file(path, operations)
            except EditValidationError as e:
                self._write_audit_log({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "client_id": self.client_id,
                    "client_type": self.client_type,
                    "tool": "access_edit",
                    "action": "edit",
                    "path": path,
                    "dry_run": False,
                    "result": "validation_error",
                    "duration_ms": int((time.time() - start_time) * 1000)
                })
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
            
            # Auto-approved: write content_after directly (WP 3.3b — INV-4)
            if decision.status == "allow":
                self.file_ops.write_file(path, result["content_after"])
                self._write_audit_log({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "client_id": self.client_id,
                    "client_type": self.client_type,
                    "tool": "access_edit",
                    "action": "edit",
                    "path": result["path"],
                    "dry_run": False,
                    "result": "success",
                    "confirmation_policy": "auto",
                    "decision": "auto_approved",
                    "edits_applied": result["edits_applied"],
                    "duration_ms": int((time.time() - start_time) * 1000)
                })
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
            
            # Audit
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_edit",
                "action": "edit",
                "path": path,
                "dry_run": False,
                "result": "pending",
                "request_id": request_id,
                "edits_applied": result["edits_applied"],
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            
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
        
        Dual-path (WP 3.3b — INV-4 Unified Client Model):
        - write_auto_approve=True  → delete directly → success
        - write_auto_approve=False → ConfirmationHub → pending → poll
        - Directories not supported
        
        Args:
            path: Relative path to file
        
        Returns:
            {"status": "success"/"pending_confirmation"/"denied"/"error", ...}
        """
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper
        decision = self.access_service.check_access(self.client_id, "delete", path)
        
        # Handle policy denial or file-not-found (from check_access)
        if decision.status == "denied":
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_delete",
                "action": "delete",
                "path": path,
                "result": "denied",
                "reason": decision.reason,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return self._response_with_diagnostics(
                decision,
                {"status": "denied", "reason": decision.reason},
            )
        
        # Validate file exists and is deletable
        try:
            meta = self.file_ops.delete_file(path)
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
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_delete",
                "action": "delete",
                "path": path,
                "result": "denied",
                "reason": f"path_validation_failed: {e}",
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "denied",
                    "reason": f"Invalid path: {e}",
                    "path": path,
                },
            )
        except Exception as e:
            return {
                "status": "error", "error": "validation_failed",
                "message": str(e)
            }
        
        # Auto-approved: delete directly (WP 3.3b — INV-4)
        if decision.status == "allow":
            abs_path = meta["abs_path"]
            file_size = meta["size"]
            abs_path.unlink()
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_delete",
                "action": "delete",
                "path": path,
                "result": "success",
                "confirmation_policy": "auto",
                "decision": "auto_approved",
                "bytes_deleted": file_size,
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return self._response_with_diagnostics(
                decision,
                {
                    "status": "success",
                    "path": meta.get("path", path),
                    "bytes_deleted": file_size,
                },
            )
        
        # Pending confirmation: ConfirmationHub workflow
        
        # Calculate target_pre_hash (for pending request)
        target_pre_hash = self._calculate_file_hash(meta["abs_path"])
        
        # Create pending request (content=None for delete)
        request_id = self.confirmation_hub.create_request(
            client_id=self.client_id,
            action="delete",
            path=path,
            content=None,
            target_pre_hash=target_pre_hash
        )
        
        # Audit (SYNC!)
        self._write_audit_log({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": self.client_id,
            "client_type": self.client_type,
            "tool": "access_delete",
            "action": "delete",
            "path": path,
            "result": "pending",
            "request_id": request_id,
            "file_size": meta["size"],
            "duration_ms": int((time.time() - start_time) * 1000)
        })
        
        # B1: Poll for write approval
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
    # Write Tools (ACCESS-3)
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
