"""Typed domain models for MK/governance.db; the frozen Client dataclass
matches the clients-table row schema.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Client:
    """Typed row representation of MK/governance.db ``clients``.

    Field set is the closed surface exposed to consumers. DB-housekeeping
    columns (``created_at``, ``updated_at``, ``updated_by``) are intentionally
    not mirrored here — they are write-internal to GovernanceTooling.
    """

    client_id: str
    display_name: Optional[str]
    client_type: str
    client_kind: str
    visible_in_ui: bool
    max_lines: Optional[int]
    max_bytes: Optional[int]
    read_auto_approve: bool
    write_auto_approve: bool
    worker_authorized: bool
    governance_authorized: bool
    registry_authorized: bool
    status: str
    description: Optional[str]
    workspace_root: Optional[str]


@dataclass(frozen=True)
class ClientBinding:
    """Typed row representation of MK/governance.db ``client_bindings``.

    A client's network/anchor binding (1:N per client). ``binding_kind`` is
    one of the two active modes (``ip_allowlist`` / ``process_anchor``);
    ``binding_value`` is store-validated at write time. ``status`` is the
    soft-delete lifecycle flag (``active`` / ``inactive``).
    """

    client_id: str
    binding_kind: str
    binding_value: str
    status: str
