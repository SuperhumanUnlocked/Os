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

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Dict, List


@dataclass
class SessionRequest:
    """
    Pending session request from external client.

    requested_at updated on repeat; source_ip for audit;
    status in {pending, approved, denied, expired}.
    """
    client_id: str
    requested_at: datetime
    source_ip: str
    scopes: List[str] = field(default_factory=lambda: ["read"])
    reason: str = "MCP read operation"
    status: str = "pending"

    def to_dict(self) -> Dict:
        data = asdict(self)
        data['requested_at'] = self.requested_at.isoformat()
        return data


__all__ = ['SessionRequest']
