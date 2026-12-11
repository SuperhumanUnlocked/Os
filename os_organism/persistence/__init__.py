"""
Gepetto Persistence Framework.

Scope: system databases only (see Charter KR-18). Not used for
knowledge databases.

The connection helpers, the SQLite version floor and the WAL mechanics are
re-exported here because they are the only parts of ``_db`` another package
legitimately needs; consumers import them from the package, not the private
module. ``SQLITE_MIN_VERSION`` is the single floor definition for the whole
repository — domain code (the M2 stores) delegates to ``require_sqlite_floor``
rather than restating a number.
"""
from os_organism.persistence._db import (
    SQLITE_MIN_VERSION,
    SQLITE_MIN_VERSION_REASON,
    SQLiteVersionError,
    applied_schema_version,
    checkpoint_wal,
    connect_read,
    connect_write,
    remove_wal_sidecars,
    require_sqlite_floor,
)

__all__ = [
    "SQLITE_MIN_VERSION",
    "SQLITE_MIN_VERSION_REASON",
    "SQLiteVersionError",
    "applied_schema_version",
    "checkpoint_wal",
    "connect_read",
    "connect_write",
    "remove_wal_sidecars",
    "require_sqlite_floor",
]
