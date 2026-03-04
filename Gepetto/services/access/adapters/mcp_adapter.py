# ---
# Header_Standard: "V1.4"
# Title: "Access Service MCP Adapter"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.Services.Access"
# FilePath: "Gepetto/services/access/adapters/mcp_adapter.py"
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
#   - "Gepetto.Services.Access"
#   - "Gepetto.Services.Access.ConfirmationHub"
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

# Import with flexible package/script handling
try:
    from ..access_service import AccessService, AccessDecision
    from ..file_ops import FileOperations, ClientLimits, PathValidationError
    from ..confirmation_hub import ConfirmationHub
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from access_service import AccessService, AccessDecision
    from file_ops import FileOperations, ClientLimits, PathValidationError
    from confirmation_hub import ConfirmationHub


class MCPAdapter:
    """
    MCP Adapter for Access Service
    
    Coordinates between FastMCP and Access Service components.
    """
    
    def __init__(self, client_id: str, audit_log_path: Optional[Path] = None):
        """
        Initialize MCP Adapter.
        
        Args:
            client_id: Client identifier from ACCESS_CLIENT_ID env var
            audit_log_path: Optional path for audit log (for testing)
        """
        self.client_id = client_id
        
        # Load configuration
        config_path = Path(__file__).parent.parent / "config"
        self.access_service = AccessService(config_path)
        
        # JIT config freshness tracking (Phase 2.10d)
        self._config_yaml_path = config_path / "service.yaml"
        self._last_config_sig = self._get_config_signature()
        
        # Get client configuration
        self.client_config = self.access_service.config.clients.get(client_id)
        if not self.client_config:
            raise ValueError(f"Unknown client_id: {client_id}")
        
        self.client_type = self.client_config.get("type", "external")
        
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
        self.audit_store_absolute = self.access_service.config.raw.get("logging", {}).get("audit", {}).get("store_absolute_paths", False)
    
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
                # MCPAdapter caches exactly: file_ops, client_limits, client_config.
                # No other AccessService refs are held locally.
                self.file_ops = self.access_service.file_ops
                self.client_limits = self.access_service.get_client_limits(self.client_id)
                self.client_config = self.access_service.config.clients.get(self.client_id)
                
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
    # Read Operations (ACCESS-2)
    # ============================================================================
    
    def handle_list(self, path: str) -> dict:
        """Handle access_list tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "list", path)
        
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
                return self._session_required_response(decision)
            else:
                return {
                    "status": decision.status,
                    "reason": decision.reason
                }
        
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
            
            return {
                "status": "success",
                **result
            }
        
        except PathValidationError as e:
            return {"status": "denied", "reason": str(e)}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_preview(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_preview tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_preview", path)
        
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
                return self._session_required_response(decision)
            else:
                return {"status": decision.status, "reason": decision.reason}
        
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
            
            return {
                "status": "success",
                "path": path,
                "content": result.content,
                "lines_returned": result.lines_returned,
                "total_lines": result.total_lines,
                "truncated": result.truncated,
                "truncation_marker": result.truncation_marker
            }
        
        except PathValidationError as e:
            return {"status": "denied", "reason": str(e)}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_tail(self, path: str, lines: int = 80) -> dict:
        """Handle access_read_tail tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_tail", path)
        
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
                return self._session_required_response(decision)
            else:
                return {"status": decision.status, "reason": decision.reason}
        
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
            
            return {
                "status": "success",
                "path": path,
                "content": result.content,
                "lines_returned": result.lines_returned,
                "total_lines": result.total_lines,
                "truncated": result.truncated,
                "truncation_marker": result.truncation_marker
            }
        
        except PathValidationError as e:
            return {"status": "denied", "reason": str(e)}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    def handle_read_range(self, path: str, start: int, end: int) -> dict:
        """Handle access_read_range tool call (Step 0 refactored)"""
        self._ensure_config_freshness()
        start_time = time.time()
        
        # Check access via central gatekeeper (granular action!)
        decision = self.access_service.check_access(self.client_id, "read_range", path)
        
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
                return self._session_required_response(decision)
            else:
                return {"status": decision.status, "reason": decision.reason}
        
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
            
            return {
                "status": "success",
                "path": path,
                "content": result.content,
                "lines_returned": result.lines_returned,
                "total_lines": result.total_lines,
                "truncated": result.truncated,
                "truncation_marker": result.truncation_marker
            }
        
        except PathValidationError as e:
            return {"status": "denied", "reason": str(e)}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    # ============================================================================
    # Write Operations (ACCESS-3)
    # ============================================================================
    
    def handle_write(self, path: str, content: str) -> dict:
        """
        Handle access_write tool call (Step 0 refactored).
        
        CRITICAL SECURITY:
        - ALWAYS creates pending request
        - NEVER executes directly (even for admin!)
        - Approval only via local CLI (access_admin.py)
        
        Args:
            path: Relative path to file
            content: New file content
        
        Returns:
            {"status": "pending_confirmation"/"denied", ...}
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
            return {"status": "denied", "reason": decision.reason}
        
        # decision.status should be "pending_confirmation" for writes
        # Now validate path and create request
        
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
            return {
                "status": "denied",
                "reason": f"Invalid path: {e}",
                "path": path
            }
        
        # Calculate target_pre_hash if file exists
        target_pre_hash = None
        if target_path.exists():
            target_pre_hash = self._calculate_file_hash(target_path)
        
        # Create Pending Request
        # CRITICAL: NEVER direct execution, even for admin!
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
        
        return {
            "status": "pending_confirmation",
            "request_id": request_id,
            "message": f"Write to {path} requires confirmation. Use access_admin to approve.",
            "path": path,
            "expires_in_minutes": self.confirmation_hub.timeout_minutes
        }
    
    def handle_append(self, path: str, content: str) -> dict:
        """
        Handle access_append tool call (Step 0 refactored).
        
        CRITICAL SECURITY:
        - ALWAYS creates pending request
        - NEVER executes directly (even for admin!)
        - target_pre_hash REQUIRED (append must know basis!)
        - Append to non-existent file → denied
        
        Args:
            path: Relative path to file
            content: Content to append
        
        Returns:
            {"status": "pending_confirmation"/"denied", ...}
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
            return {"status": "denied", "reason": decision.reason}
        
        # decision.status should be "pending_confirmation" for appends
        # Now validate path and create request
        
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
            return {
                "status": "denied",
                "reason": f"Invalid path: {e}",
                "path": path
            }
        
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
            return {
                "status": "denied",
                "reason": f"Cannot append to non-existent file: {path}",
                "path": path
            }
        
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
        
        return {
            "status": "pending_confirmation",
            "request_id": request_id,
            "message": f"Append to {path} requires confirmation. Use access_admin to approve.",
            "path": path,
            "expires_in_minutes": self.confirmation_hub.timeout_minutes
        }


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
        print('  "env": { "ACCESS_CLIENT_ID": "claude_desktop" }', file=sys.stderr)
        print("", file=sys.stderr)
        print("Valid client IDs: claude_desktop, chatgpt_desktop", file=sys.stderr)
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
    
    @mcp.tool()
    def access_list(path: str) -> dict:
        """
        List directory contents.
        
        Args:
            path: Relative path to directory (e.g., "workspace" or "Gepetto/services")
        
        Returns:
            Dictionary with 'files' and 'directories' lists
        """
        return adapter.handle_list(path)
    
    @mcp.tool()
    def access_read_preview(path: str, lines: int = 80) -> dict:
        """
        Read first N lines from a file.
        
        Args:
            path: Relative path to file (e.g., "workspace/Status.md")
            lines: Number of lines to read (default: 80)
        
        Returns:
            Dictionary with 'content' and metadata
        """
        return adapter.handle_read_preview(path, lines)
    
    @mcp.tool()
    def access_read_tail(path: str, lines: int = 80) -> dict:
        """
        Read last N lines from a file.
        
        Args:
            path: Relative path to file (e.g., "workspace/LOG.md")
            lines: Number of lines to read (default: 80)
        
        Returns:
            Dictionary with 'content' and metadata
        """
        return adapter.handle_read_tail(path, lines)
    
    @mcp.tool()
    def access_read_range(path: str, start: int, end: int) -> dict:
        """
        Read a specific line range from a file.
        
        Line numbers are 1-based (like text editors).
        
        Args:
            path: Relative path to file
            start: Start line number (1-based, inclusive)
            end: End line number (1-based, inclusive)
        
        Returns:
            Dictionary with 'content' and metadata
        """
        return adapter.handle_read_range(path, start, end)
    
    # ============================================================================
    # Write Tools (ACCESS-3)
    # ============================================================================
    
    @mcp.tool()
    def access_write(path: str, content: str) -> dict:
        """
        Overwrite a file completely (requires confirmation).
        
        SECURITY:
        - ALWAYS creates pending request
        - NEVER executes directly (even for admin via MCP!)
        - Approval only via local CLI: access_admin.py
        
        Args:
            path: Relative path to file (e.g., "workspace/test.md")
            content: New file content
        
        Returns:
            {
                "status": "pending_confirmation" | "denied",
                "request_id": "req_...",  (only if pending)
                "message": "...",
                "expires_in_minutes": 60
            }
        
        Integrity:
            - target_pre_hash is set if file exists
            - Prevents race conditions on approval
        """
        return adapter.handle_write(path, content)
    
    @mcp.tool()
    def access_append(path: str, content: str) -> dict:
        """
        Append content to a file (requires confirmation).
        
        SECURITY:
        - ALWAYS creates pending request
        - NEVER executes directly (even for admin via MCP!)
        - Approval only via local CLI: access_admin.py
        
        Args:
            path: Relative path to file (e.g., "workspace/LOG.md")
            content: Content to append
        
        Returns:
            Like access_write
        
        Integrity:
            - target_pre_hash is ALWAYS set (append MUST know basis!)
            - Append to non-existent file → denied
        """
        return adapter.handle_append(path, content)
    
    # Run server
    mcp.run()


if __name__ == "__main__":
    main()
