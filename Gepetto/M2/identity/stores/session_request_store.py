# ---
# Header_Standard: "V1.4"
# Title: "Session Request Data Structure"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.SessionRequestStore"
# FilePath: "Gepetto/M2/identity/stores/session_request_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   SessionRequest dataclass: the pending read-session request shape
#   produced and consumed by SQLiteSessionRequestStore.
# DocID: "acc1000007e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Session Request data structure.

SessionRequest is the pending read-session request produced and consumed by
SQLiteSessionRequestStore (storage + lifecycle live in that store). This module
defines only the data shape.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List


@dataclass
class SessionRequest:
    """
    Pending session request from external client.

    Attributes:
        client_id: Client identifier (e.g., 'claude_desktop')
        requested_at: Initial request timestamp (updated on repeated requests)
        source_ip: Client IP address (for audit/security)
        scopes: Requested permissions (default: ['read'])
        reason: Human-readable reason (e.g., 'MCP read operation')
        status: Request status ('pending', 'approved', 'denied', 'expired')
    """
    client_id: str
    requested_at: datetime
    source_ip: str
    scopes: List[str] = field(default_factory=lambda: ["read"])
    reason: str = "MCP read operation"
    status: str = "pending"  # pending, approved, denied, expired

    def to_dict(self) -> Dict:
        """Convert to JSON-serializable dict"""
        data = asdict(self)
        # Convert datetime to ISO string
        data['requested_at'] = self.requested_at.isoformat()
        return data


__all__ = ['SessionRequest']
