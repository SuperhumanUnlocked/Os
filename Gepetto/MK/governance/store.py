# ---
# Header_Standard: "V1.4"
# Title: "MKStore — Read API for MK/governance.db"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Store"
# FilePath: "Gepetto/MK/governance/store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Concept"
# Status: "Draft"
# Summary: >
#   Typed, read-only access library for MK/governance.db. Single-SELECT per
#   lookup, no caching (Concept §2.2). STUB — full implementation in AP A-3.
# DocID: "bca6510a030000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Models"
# DependsOn: []
# ---

"""MKStore — read-only access library for MK/governance.db (BL-046 Slice 1).

STUB: signatures per Concept §3.8. Full implementation in AP A-3.
"""

from pathlib import Path
from typing import Optional

from .models import Client


class MKStore:
    """Typed, read-only access to MK/governance.db.

    Not thread-safe beyond SQLite's own guarantees. Consumers treat
    ``Client`` instances as immutable snapshots; no caching at this layer.
    """

    def __init__(self, db_path: Path) -> None:
        raise NotImplementedError("A-3")

    def get_client(self, client_id: str) -> Optional[Client]:
        raise NotImplementedError("A-3")

    def list_clients(self, *, visible_only: bool = False) -> list[Client]:
        raise NotImplementedError("A-3")
