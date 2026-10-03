"""MKStore - read-only access library for MK/governance.db.

Not thread-safe beyond SQLite's own guarantees: each call opens a fresh
connection, so callers from different threads are safe at the connection
boundary but must not share one instance's in-flight state.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

from Gepetto.persistence import connect_read

from .models import (
    EMPTY_GRANTS,
    Client,
    ClientBinding,
    Grants,
    GrantsParseError,
    parse_grants,
)

logger = logging.getLogger(__name__)


class MKStore:
    """Typed, read-only access to MK/governance.db.

    No caching at this layer; callers that need cached values must manage
    their own lifetime.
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
        a lifecycle ``status`` (``'active'`` / ``'inactive'``).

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

        The read behind the Layer-1 coarse IP pre-filter (does this IP
        belong to any bound client at all?). Per-request, no cache: an
        S1-side cache would go stale on a CLI mutation in another process.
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

    def list_raw_grants(self) -> Optional[list[tuple[str, Optional[str]]]]:
        """``(client_id, grants text)`` per client exactly as stored, sorted
        by ``client_id``; ``None`` when ``clients.grants`` does not exist (a
        pre-007 schema). Only the C4 shape check reads the raw text -- every
        other reader uses the parsed :attr:`Client.grants`, which treats an
        unreadable value as "nothing granted"."""
        with closing(connect_read(self._db_path)) as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(clients)")}
            if "grants" not in columns:
                return None
            rows = conn.execute(
                "SELECT client_id, grants FROM clients ORDER BY client_id"
            ).fetchall()
        return [(row[0], row[1]) for row in rows]


def _row_to_client(row: sqlite3.Row) -> Client:
    """Project a row to a frozen ``Client``. INTEGER 0/1 cols cast to bool;
    ``grants`` parsed by ``_row_grants``;
    housekeeping cols (created_at/updated_at/updated_by) deliberately not
    mirrored — the read surface is current-state only.
    """
    return Client(
        client_id=row["client_id"],
        display_name=row["display_name"],
        client_type=row["client_type"],
        client_kind=row["client_kind"],
        visible_in_ui=bool(row["visible_in_ui"]),
        max_lines=row["max_lines"],
        max_bytes=row["max_bytes"],
        grants=_row_grants(row),
        worker_authorized=bool(row["worker_authorized"]),
        governance_authorized=bool(row["governance_authorized"]),
        registry_authorized=bool(row["registry_authorized"]),
        status=row["status"],
        description=row["description"],
        workspace_root=row["workspace_root"],
    )


def _row_grants(row: sqlite3.Row) -> Grants:
    """``clients.grants`` as a frozen view; never raises.

    Unreadable grants (absent column, non-text, malformed JSON, wrong shape,
    unknown mode) fail closed to "nothing granted" (AC7) and emit one
    structured warning per read -- the row stays readable so identity checks
    keep working.
    """
    client_id = row["client_id"]
    if "grants" not in row.keys():
        reason, detail = "grants_column_absent", "clients.grants column is missing"
    else:
        try:
            return parse_grants(row["grants"])
        except GrantsParseError as e:
            reason, detail = e.reason, str(e)
    logger.warning(
        "MKStore: grants of %s unreadable (%s); treated as not granted",
        client_id, reason,
        extra={"event": "mk_grants_unreadable", "client_id": client_id,
               "reason": reason, "detail": detail},
    )
    return EMPTY_GRANTS


def _row_to_binding(row: sqlite3.Row) -> ClientBinding:
    return ClientBinding(
        client_id=row["client_id"],
        binding_kind=row["binding_kind"],
        binding_value=row["binding_value"],
        status=row["status"],
    )
