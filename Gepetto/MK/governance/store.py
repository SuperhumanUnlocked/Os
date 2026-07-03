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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Typed, read-only access library for MK/governance.db. Single-SELECT per
#   lookup, no caching; returned Client instances are frozen dataclasses
#   treated as immutable snapshots.
# DocID: "bca6510a030000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Models"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""MKStore - read-only access library for MK/governance.db.

Fail-fast on missing DB file: ``__init__`` raises ``FileNotFoundError``
with a recovery hint pointing at the persistence CLI bootstrap sequence.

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

from .models import Client, ClientBinding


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
        client-ID validation at this layer — an unknown string simply
        returns ``None``. Callers that require validation should use
        ``Gepetto.MK.governance.identity.validate_client_id_format`` plus an
        existence check explicitly.
        """
        with closing(connect_read(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM clients WHERE client_id = ?",
                (client_id,),
            ).fetchone()
        return _row_to_client(row) if row is not None else None

    def list_clients(
        self, *, visible_only: bool = False, status: Optional[str] = None
    ) -> list[Client]:
        """Return clients, optionally filtered to ``visible_in_ui = 1`` and/or
        a lifecycle ``status`` (``'active'`` / ``'inactive'``, BL-062).

        Always sorted by ``client_id`` ASC for deterministic iteration.
        Returns a ``list`` (not a generator) so callers may index or
        iterate repeatedly without re-querying.
        """
        conditions: list[str] = []
        params: list[object] = []
        if visible_only:
            conditions.append("visible_in_ui = 1")
        if status is not None:
            conditions.append("status = ?")
            params.append(status)
        sql = "SELECT * FROM clients"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY client_id"
        with closing(connect_read(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [_row_to_client(row) for row in rows]

    def list_bindings(
        self, client_id: str, *, active_only: bool = False
    ) -> list[ClientBinding]:
        """Return the ``client_bindings`` rows for ``client_id``.

        Sorted by ``(binding_kind, binding_value)`` for deterministic
        iteration. ``active_only`` filters to ``status = 'active'``.
        Returns an empty list for an unknown client or one with no
        bindings (no validation at this layer).
        """
        sql = (
            "SELECT client_id, binding_kind, binding_value, status "
            "FROM client_bindings WHERE client_id = ?"
        )
        if active_only:
            sql += " AND status = 'active'"
        sql += " ORDER BY binding_kind, binding_value"
        with closing(connect_read(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, (client_id,)).fetchall()
        return [_row_to_binding(row) for row in rows]

    def list_all_active_bindings(self) -> list[ClientBinding]:
        """Return every ``status='active'`` binding across ALL clients.

        The read behind the AP-4 Layer-1 coarse IP pre-filter (does this IP
        belong to any bound client at all?). Per-request, no cache (BL-062 §4:
        an S1-side cache would go stale on a CLI mutation in another process).
        Sorted for deterministic iteration; empty list when nothing is bound.
        """
        with closing(connect_read(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT client_id, binding_kind, binding_value, status "
                "FROM client_bindings WHERE status = 'active' "
                "ORDER BY client_id, binding_kind, binding_value"
            ).fetchall()
        return [_row_to_binding(row) for row in rows]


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
        client_kind=row["client_kind"],
        visible_in_ui=bool(row["visible_in_ui"]),
        max_lines=row["max_lines"],
        max_bytes=row["max_bytes"],
        read_auto_approve=bool(row["read_auto_approve"]),
        write_auto_approve=bool(row["write_auto_approve"]),
        worker_authorized=bool(row["worker_authorized"]),
        governance_authorized=bool(row["governance_authorized"]),
        registry_authorized=bool(row["registry_authorized"]),
        status=row["status"],
        description=row["description"],
        workspace_root=row["workspace_root"],
    )


def _row_to_binding(row: sqlite3.Row) -> ClientBinding:
    """Project a ``client_bindings`` row to a frozen ``ClientBinding``."""
    return ClientBinding(
        client_id=row["client_id"],
        binding_kind=row["binding_kind"],
        binding_value=row["binding_value"],
        status=row["status"],
    )
