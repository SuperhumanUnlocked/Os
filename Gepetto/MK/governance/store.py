# ---
# Header_Standard: "V1.4"
# Title: "MKStore - Read API for MK/governance.db"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Store"
# FilePath: "Gepetto/MK/governance/store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Typed, read-only access library for MK/governance.db. Single-SELECT per
#   lookup, no caching; returned Client instances are frozen dataclasses
#   treated as immutable snapshots. Per Concept v0.5.1 §3.8.
# DocID: "bca6510a030000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Models"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""MKStore - read-only access library for MK/governance.db (BL-046 Slice 1).

Implementation per Concept v0.5.1 §3.8. Fail-fast on missing DB file:
``__init__`` raises ``FileNotFoundError`` with a recovery hint pointing at
the persistence CLI bootstrap sequence.

Threading: not thread-safe beyond SQLite's own guarantees. Each call opens
a fresh connection, so concurrent callers from different threads are safe
at the connection boundary but must not share a single ``MKStore``
instance's in-flight state.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

from Gepetto.persistence._db import connect_read

from .models import Client


class MKStore:
    """Typed, read-only access to MK/governance.db.

    Consumers treat returned ``Client`` instances as immutable snapshots
    (``Client`` is ``@dataclass(frozen=True)``). No caching at this layer;
    callers that need cached values must manage their own lifetime.
    """

    def __init__(self, db_path: Path) -> None:
        path = Path(db_path)
        if not path.exists():
            raise FileNotFoundError(
                f"MK governance DB not found at {path}. "
                f"Bootstrap with: "
                f"python -m Gepetto.persistence migrate up --db governance "
                f"&& python -m Gepetto.persistence seed --db governance"
            )
        self._db_path = path

    @property
    def db_path(self) -> Path:
        return self._db_path

    # ------------------------------------------------------------------
    # Read API
    # ------------------------------------------------------------------

    def get_client(self, client_id: str) -> Optional[Client]:
        """Return the ``Client`` row for ``client_id`` or ``None`` if absent.

        Single SELECT, parameterised query (SQL-injection safe). No
        slot-ID validation at this layer — an unknown string simply
        returns ``None``. Callers that require validation should use
        ``Gepetto.MK.governance.slots.is_valid_slot`` explicitly.
        """
        with closing(connect_read(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM clients WHERE client_id = ?",
                (client_id,),
            ).fetchone()
        return _row_to_client(row) if row is not None else None

    def list_clients(self, *, visible_only: bool = False) -> list[Client]:
        """Return all 7 slots, optionally filtered to ``visible_in_ui = 1``.

        Always sorted by ``client_id`` ASC for deterministic iteration.
        Returns a ``list`` (not a generator) so callers may index or
        iterate repeatedly without re-querying.
        """
        sql = "SELECT * FROM clients"
        if visible_only:
            sql += " WHERE visible_in_ui = 1"
        sql += " ORDER BY client_id"
        with closing(connect_read(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql).fetchall()
        return [_row_to_client(row) for row in rows]


# ==========================================================================
# Row projection
# ==========================================================================


def _row_to_client(row: sqlite3.Row) -> Client:
    """Project a SQLite row to a frozen ``Client`` dataclass.

    Boolean columns stored as INTEGER 0/1 are cast to Python ``bool`` for
    type fidelity. DB-housekeeping columns (``created_at``, ``updated_at``,
    ``updated_by``) are deliberately not mirrored — the read surface is
    current-state only; audit trail lives in the DB and is consumed by
    operators, not by runtime consumers.
    """
    return Client(
        client_id=row["client_id"],
        display_name=row["display_name"],
        client_type=row["client_type"],
        policy_role=row["policy_role"],
        visible_in_ui=bool(row["visible_in_ui"]),
        active_profile_id=row["active_profile_id"],
        max_lines=row["max_lines"],
        max_bytes=row["max_bytes"],
        allow_full_file=bool(row["allow_full_file"]),
        read_auto_approve=bool(row["read_auto_approve"]),
        write_auto_approve=bool(row["write_auto_approve"]),
        ollama_authorized=bool(row["ollama_authorized"]),
        worker_authorized=bool(row["worker_authorized"]),
        governance_authorized=bool(row["governance_authorized"]),
        registry_authorized=bool(row["registry_authorized"]),
        description=row["description"],
        workspace_root=row["workspace_root"],
    )
