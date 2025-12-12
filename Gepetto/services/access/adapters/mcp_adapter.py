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
# Version: "0.1.0"
# DocID: "b2c3d4e5f6a7889012345678901234bc"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access"
# DependsOn:
#   - "pip:fastmcp@2.14.0"
#   - "pip:pyyaml@6.0.1"
# ---

"""
MCP Adapter for Access Service

Provides MCP server for external LLM clients (Claude Desktop, ChatGPT Desktop).

Tools:
- access_list: List directory contents
- access_read_preview: Read first N lines
- access_read_tail: Read last N lines
- access_read_range: Read line range

Security:
- Session-based read approval for external clients
- Zone-based policy enforcement
- Path redaction (only relative paths)
- Output limits (max_lines, max_bytes)
"""

import sys
import os
import json
import time
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

# FastMCP
from mcp.server.fastmcp import FastMCP

# Import with flexible package/script handling
try:
    from ..access_service import AccessService
    from ..file_ops import FileOperations, ClientLimits, PathValidationError
    from ..session_manager import SessionManager
    from ..policy_engine import PolicyEngine
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from access_service import AccessService
    from file_ops import FileOperations, ClientLimits, PathValidationError
    from session_manager import SessionManager
    from policy_engine import PolicyEngine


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
        
        # Get client configuration
        self.client_config = self.access_service.config.clients.get(client_id)
        if not self.client_config:
            raise ValueError(f"Unknown client_id: {client_id}")
        
        self.client_type = self.client_config.get("type", "external")
        
        # Setup limits
        limits_config = self.client_config.get("limits", {})
        self.client_limits = ClientLimits(
            max_lines=limits_config.get("max_lines", 150),
            max_bytes=limits_config.get("max_bytes", 15000),
            allow_full_file=limits_config.get("allow_full_file", False)
        )
        
        # Get components
        self.file_ops = self.access_service.file_ops
        self.session_manager = self.access_service.session_manager
        self.policy_engine = self.access_service.policy_engine
        
        # Audit log setup (injectable for tests)
        if audit_log_path is not None:
            self.audit_log_path = audit_log_path
        else:
            self.audit_log_path = (
                Path(self.access_service.workspace_root) / 
                "Gepetto/services/access/data/access_log.jsonl"
            )
        
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Check if we should store absolute paths in audit
        self.audit_store_absolute = self.access_service.config.raw.get("logging", {}).get("audit", {}).get("store_absolute_paths", False)
    
    def _check_session(self) -> Optional[dict]:
        """
        Check if external client has active session.
        
        Returns:
            None if session valid, error dict otherwise
        """
        if self.client_type != "external":
            return None  # Local clients don't need sessions
        
        session_id = self.session_manager.check_session(self.client_id)
        if not session_id:
            # Create new active session
            new_session_id = self.session_manager.create_session(self.client_id)
            return {
                "status": "session_required",
                "session_id": new_session_id,
                "message": f"Read session created and activated for {self.client_id}.",
                "client_id": self.client_id
            }
        
        # Refresh session activity
        self.session_manager.refresh_session(self.client_id)
        return None
    
    def _check_policy(self, action: str, path: str) -> Optional[dict]:
        """
        Check policy for action on path.
        
        Args:
            action: Operation (read, write, append)
            path: Relative path
        
        Returns:
            None if allowed, error dict otherwise
        """
        decision = self.policy_engine.evaluate(self.client_id, action, path)
        
        if decision == "deny":
            return {
                "status": "denied",
                "reason": f"Policy denied {action} on {path} for {self.client_id}",
                "action": action,
                "path": path
            }
        
        if decision == "require_confirmation":
            # Write operations need confirmation (ACCESS-3)
            # For now, deny writes in ACCESS-2
            return {
                "status": "denied",
                "reason": "Write operations require confirmation (not yet implemented)",
                "action": action,
                "path": path
            }
        
        return None
    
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
        except Exception as e:
            print(f"Warning: Failed to write audit log: {e}", file=sys.stderr, flush=True)
        
        # TODO: Add file locking for atomic writes (tech debt for parallel requests)
    
    def handle_list(self, path: str) -> dict:
        """Handle access_list tool call"""
        start_time = time.time()
        
        # Session check (external only)
        session_error = self._check_session()
        if session_error:
            return session_error
        
        # Policy check
        policy_error = self._check_policy("read", path)
        if policy_error:
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_list",
                "action": "read",
                "path": path,
                "result": "denied",
                "reason": policy_error.get("reason"),
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return policy_error
        
        # Execute operation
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
        """Handle access_read_preview tool call"""
        start_time = time.time()
        
        # Session check
        session_error = self._check_session()
        if session_error:
            return session_error
        
        # Policy check
        policy_error = self._check_policy("read", path)
        if policy_error:
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_preview",
                "action": "read",
                "path": path,
                "result": "denied",
                "reason": policy_error.get("reason"),
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return policy_error
        
        # Execute operation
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
        """Handle access_read_tail tool call"""
        start_time = time.time()
        
        # Session check
        session_error = self._check_session()
        if session_error:
            return session_error
        
        # Policy check
        policy_error = self._check_policy("read", path)
        if policy_error:
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_tail",
                "action": "read",
                "path": path,
                "result": "denied",
                "reason": policy_error.get("reason"),
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return policy_error
        
        # Execute operation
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
        """Handle access_read_range tool call"""
        start_time = time.time()
        
        # Session check
        session_error = self._check_session()
        if session_error:
            return session_error
        
        # Policy check
        policy_error = self._check_policy("read", path)
        if policy_error:
            self._write_audit_log({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client_id": self.client_id,
                "client_type": self.client_type,
                "tool": "access_read_range",
                "action": "read",
                "path": path,
                "result": "denied",
                "reason": policy_error.get("reason"),
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            return policy_error
        
        # Execute operation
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
    
    # Register tools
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
    
    # Run server
    mcp.run()


if __name__ == "__main__":
    main()
