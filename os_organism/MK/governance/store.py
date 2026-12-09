"""MKStore - read-only access library for MK/governance.db.

Not thread-safe beyond SQLite's own guarantees: each call opens a fresh
connection, so callers from different threads are safe at the connection
boundary but must not share one instance's in-flight state.

``open_governance`` is the one governance.db open for MK (store, tooling,
CLI). It is the persistence framework open -- admitted per call, never
creating on a marked root -- plus the schema check: the applied version
must equal this code's highest governance migration. A reader checks as the
first statement; a writer checks again with ``require_governance_schema``
inside its own ``BEGIN IMMEDIATE``, so no migration lands between check and
write. Nothing is cached but the code-relative expected version.
"""
from __future__ import annotations

import functools
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

from os_organism.persistence import applied_schema_version, connect_read, connect_write
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.state_root import (
    PRODUCTIVE_RELEASE_INSTRUCTION,
    MarkedStateError,
    MarkedStoreMissing,
    admit_state_path,
    productive_marker,
    productive_missing_hint,
)

from .models import (
    EMPTY_GRANTS,
    Client,
    ClientBinding,
    Grants,
    GrantsParseError,
    parse_grants,
)
from .system_permissions import SYSTEM_PERMISSIONS, SystemPermission

logger = logging.getLogger(__name__)

SCHEMA_VERSION_MISMATCH = "SCHEMA_VERSION_MISMATCH"

_MISSING_STORE_HINT = (
    "productive governance store does not exist and is never created by an "
    "ordinary open; " + productive_missing_hint("governance", recovery_arm=True)
)


class GovernanceSchemaMismatch(RuntimeError):
    """governance.db is at another schema version than this code's migrations.

    Older: not migrated for this code. Newer: migrated by newer code. Either
    way no statement of this code may touch it.
    """

    code = SCHEMA_VERSION_MISMATCH

    def __init__(self, db_path: Path, applied: Optional[int], expected: int) -> None:
        state = "unversioned" if applied is None else f"at schema version {applied}"
        self.path = db_path
        self.applied = applied
        self.expected = expected
        advice = (
            PRODUCTIVE_RELEASE_INSTRUCTION if productive_marker(db_path) is not None
            else "run `python -m os_organism.persistence migrate up --db governance` with "
                 "the release that carries it"
        )
        self.detail = f"{state}, this code expects {expected}; {advice}"
        super().__init__(f"{self.code}: governance store {db_path}: {self.detail}")


#: Every refusal a governance open raises before any statement runs. Each
#: carries ``.code``, ``.path`` and ``.detail``.
GOVERNANCE_REFUSALS = (MarkedStateError, GovernanceSchemaMismatch)


@functools.cache
def _expected() -> int:
    return expected_version(DEFAULT_DB_REGISTRY["governance"])


def require_governance_schema(conn: sqlite3.Connection, db_path: Path) -> None:
    """Raise `GovernanceSchemaMismatch` unless ``conn``'s DB is at this code's version."""
    applied = applied_schema_version(conn)
    if applied != _expected():
        raise GovernanceSchemaMismatch(Path(db_path), applied, _expected())


def open_governance(db_path: Path, *, write: bool = False) -> sqlite3.Connection:
    """Open governance.db (``connect_write``'s profile when ``write``), schema-checked.

    Raises ``MarkedStateRefused`` for a path admission refuses,
    ``MarkedStoreMissing`` for an absent admitted productive store and
    `GovernanceSchemaMismatch`; the connection is closed on any refusal.
    """
    try:
        conn = (connect_write if write else connect_read)(db_path)
    except MarkedStoreMissing as missing:
        raise MarkedStoreMissing(missing.path, missing.marker, _MISSING_STORE_HINT) from None
    try:
        require_governance_schema(conn, db_path)
    except BaseException:
        conn.close()
        raise
    return conn


def require_existing_governance(path: Path) -> None:
    """Refuse a governance path before a handle is built on it.

    Admission first, so a refused path is refused whether or not it exists;
    an absent productive store is ``STORE_MISSING``, an absent dev store the
    historical bootstrap hint.
    """
    marker = admit_state_path(path)
    if path.exists():
        return
    if marker is not None:
        raise MarkedStoreMissing(path, marker, _MISSING_STORE_HINT)
    raise FileNotFoundError(
        f"MK governance DB not found at {path}. "
        f"Bootstrap with: "
        f"python -m os_organism.persistence migrate up --db governance "
        f"&& python -m os_organism.persistence seed --db governance"
    )


class MKStore:
    """Typed, read-only access to MK/governance.db.

    No caching at this layer; callers that need cached values must manage
    their own lifetime.
    """

    def __init__(self, db_path: Path) -> None:
        path = Path(db_path)
        require_existing_governance(path)
        self._db_path = path

    @property
    def db_path(self) -> Path:
        return self._db_path

    def get_client(self, client_id: str) -> Optional[Client]:
        """Return the ``Client`` row for ``client_id`` or ``None`` if absent.

        Single SELECT, parameterised query (SQL-injection safe). No
        client-ID validation at this layer — an unknown string simply
        returns ``None``. Callers that require validation should use
        ``os_organism.MK.governance.identity.validate_client_id_format`` plus an
        existence check explicitly.
        """
        with closing(open_governance(self._db_path)) as conn:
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
        with closing(open_governance(self._db_path)) as conn:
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
        with closing(open_governance(self._db_path)) as conn:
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
        with closing(open_governance(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT client_id, binding_kind, binding_value, status "
                "FROM client_bindings WHERE status = 'active' "
                "ORDER BY client_id, binding_kind, binding_value"
            ).fetchall()
        return [_row_to_binding(row) for row in rows]

    def code_declared_system_permissions(self) -> tuple[SystemPermission, ...]:
        """The system permissions as CODE declares them
        (``system_permissions.SYSTEM_PERMISSIONS``), never stored data: no
        database read, the same value for every store. ``system_permissions``
        stays their only source; this accessor only hands the declaration to
        a reader that holds a store (the M2 capability gate), so no
        consumer outside MK imports it. Deeply immutable: a tuple of frozen
        ``SystemPermission`` whose ``kinds`` are read-only mappings of
        strings."""
        return SYSTEM_PERMISSIONS

    def list_raw_grants(self) -> Optional[list[tuple[str, Optional[str]]]]:
        """``(client_id, grants text)`` per client exactly as stored, sorted
        by ``client_id``; ``None`` when ``clients.grants`` does not exist (a
        pre-007 schema). Only the C4 shape check reads the raw text -- every
        other reader uses the parsed :attr:`Client.grants`, which treats an
        unreadable value as "nothing granted"."""
        with closing(open_governance(self._db_path)) as conn:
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
