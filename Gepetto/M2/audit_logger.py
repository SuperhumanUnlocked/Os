# ---
# Header_Standard: "V1.4"
# Title: "Audit Logger - Synchronous Governance Logging"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.M2.AuditLogger"
# FilePath: "Gepetto/M2/audit_logger.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Audit logger with synchronous flush for governance-critical events.
#   Ensures write-operations are logged before returning to caller.
# DocID: "e6f7a8b9c012345678901abcdef23456"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Audit Logger - Synchronous Governance Logging

Provides synchronous audit logging for governance-critical operations.
All write operations are flushed immediately to ensure atomicity.
"""

import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional


class AuditLogger:
    """
    Audit logger with synchronous flush for governance events.
    
    CRITICAL: All governance events (write approval, rejection, execution)
    are logged synchronously with immediate flush.
    """
    
    def __init__(self, log_file: Path):
        """
        Initialize AuditLogger.
        
        Args:
            log_file: Path to JSONL audit log file
        """
        self.log_file = log_file
        
        # Ensure directory exists
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
    
    def log_sync(self,
                 client_id: str,
                 action: str,
                 path: str,
                 result: str,
                 request_id: Optional[str] = None,
                 bytes_written: Optional[int] = None,
                 error: Optional[str] = None,
                 **extra) -> None:
        """
        Log governance event synchronously with immediate flush.
        
        Args:
            client_id: Client performing the operation
            action: Operation type (write, append, etc.)
            path: Target path
            result: Result (pending, approved, executed, denied, etc.)
            request_id: Optional request ID for correlation
            bytes_written: Optional bytes written (for executed operations)
            error: Optional error message
            **extra: Additional fields to include
        
        CRITICAL: This method flushes synchronously! Used for:
        - Write request creation (pending)
        - Approval events
        - Execution events
        - Rejection events
        """
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": client_id,
            "action": action,
            "path": path,
            "result": result
        }
        
        if request_id:
            entry["request_id"] = request_id
        
        if bytes_written is not None:
            entry["bytes_written"] = bytes_written
        
        if error:
            entry["error"] = error
        
        # Add any extra fields
        entry.update(extra)
        
        # Write and flush (SYNC!)
        with self.log_file.open('a', encoding='utf-8') as f:
            f.write(json.dumps(entry) + '\n')
            f.flush()  # Synchronous flush for governance integrity

    def log_worker_event(
        self,
        event_type: str,
        correlation_id: str,
        profile_alias: str,
        model_handle: str,
        result: str,
        task_id: Optional[str] = None,
        termination: Optional[str] = None,
        total_turns: Optional[int] = None,
        total_tool_calls: Optional[int] = None,
        wall_clock_ms: Optional[int] = None,
        error: Optional[str] = None,
        **extra,
    ) -> None:
        """
        Log a worker execution event synchronously.

        Event types:
          - worker_execute_start: M2 received /execute, routing to S5
          - worker_execute_complete: S5 returned WorkerResult
          - worker_execute_error: Routing or forwarding failed
          - worker_route_chat: Routed to S2 (chat-only profile)
          - worker_unavailable: S5 not reachable (AD-3.7)

        BL-032 AP-c1a: primary identity is profile_alias (S0 key, replaces
        the former model_id). model_handle is kept as a secondary analytics
        field carrying the HF-style handle used by the OpenAI-compatible
        runtime APIs. Both are emitted on every worker event.

        Args:
            event_type: One of the event types above.
            correlation_id: Request correlation ID.
            profile_alias: Primary S0 profile identifier (e.g. local2.vllm.qwen32b).
            model_handle: HF-style model handle for analytics context
                (e.g. nvidia/Qwen3-32B-NVFP4).
            result: Outcome (started, completed, failed, routed_chat, unavailable).
            task_id: Worker task ID (from S5 response).
            termination: WorkerResult termination reason.
            total_turns: Number of loop turns.
            total_tool_calls: Number of tool calls.
            wall_clock_ms: Total execution time.
            error: Error detail if failed.
            **extra: Additional fields.
        """
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "correlation_id": correlation_id,
            "profile_alias": profile_alias,
            "model_handle": model_handle,
            "result": result,
        }

        if task_id:
            entry["task_id"] = task_id
        if termination:
            entry["termination"] = termination
        if total_turns is not None:
            entry["total_turns"] = total_turns
        if total_tool_calls is not None:
            entry["total_tool_calls"] = total_tool_calls
        if wall_clock_ms is not None:
            entry["wall_clock_ms"] = wall_clock_ms
        if error:
            entry["error"] = error

        entry.update(extra)

        with self.log_file.open('a', encoding='utf-8') as f:
            f.write(json.dumps(entry) + '\n')
            f.flush()
    
    def log_with_context(self,
                        client_id: str,
                        action: str,
                        path: str,
                        result: str,
                        client_ip: Optional[str] = None,
                        correlation_id: Optional[str] = None,
                        **extra) -> None:
        """
        Log event with HTTP-specific context (IP, request_id).
        
        Args:
            client_id: Client performing the operation
            action: Operation type (read_preview, write, etc.)
            path: Target path
            result: Result (success, denied, pending, etc.)
            client_ip: Optional client IP address (for HTTP requests)
            correlation_id: Optional correlation ID (request_id)
            **extra: Additional fields to include
        
        This method is synchronous like log_sync() for consistency.
        Used by HTTP adapter for network-based requests.
        """
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "client_id": client_id,
            "action": action,
            "path": path,
            "result": result
        }
        
        if client_ip:
            entry["client_ip"] = client_ip
        
        if correlation_id:
            entry["correlation_id"] = correlation_id
        
        # Add any extra fields
        entry.update(extra)
        
        # Write and flush (SYNC!)
        with self.log_file.open('a', encoding='utf-8') as f:
            f.write(json.dumps(entry) + '\n')
            f.flush()  # Synchronous flush for governance integrity
