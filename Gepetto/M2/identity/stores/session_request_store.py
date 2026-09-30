"""The pending read-session request shape produced and consumed by
SQLiteSessionRequestStore.
"""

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
