# ---
# Header_Standard: "V1.4"
# Title: "Gepetto Persistence Framework"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Package init for the persistence framework (runner, bootstrap, adopt, CLI)."
# DocID: "a1b2c3d4e5f67890123456789abc0001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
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
from Gepetto.persistence._db import (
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
