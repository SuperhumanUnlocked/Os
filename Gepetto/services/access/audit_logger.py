# ---
# Header_Standard: "V1.4"
# Title: "Audit Logger - Synchronous Governance Logging"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.AuditLogger"
# FilePath: "Gepetto/services/access/audit_logger.py"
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
