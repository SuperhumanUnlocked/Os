# ---
# Header_Standard: "V1.4"
# Title: "Persistence DB Connection Helpers"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/_db.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Centralized sqlite3.connect helpers with distinct read and write semantics."
# DocID: "a1b2c3d4e5f67890123456789abc0007"
# Visibility: "Internal"
# Calls: []
# DependsOn: []
# ---
"""
Persistence DB connection helpers.

``connect_read``: read-only, autocommit, FK enforcement OFF (must open
non-FK-clean diagnostic DBs). ``connect_write``: autocommit, FK ON, caller
owns ``BEGIN``/``COMMIT``/``ROLLBACK``. Both use ``timeout=5.0``.

Test fixtures in ``Gepetto/persistence/tests/`` deliberately keep direct
``sqlite3.connect`` calls: they simulate non-framework DB states, and using
these helpers there would mask regressions in this module.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path


def connect_read(db_path: str | Path) -> sqlite3.Connection:
    """Open a read-only connection: autocommit, no ``PRAGMA foreign_keys``.

    FK omitted deliberately so diagnostic paths can open non-FK-clean DBs
    (e.g. bootstrap inspection of a pre-framework DB). Caller issues SELECT
    only.
    """
    return sqlite3.connect(
        str(db_path),
        timeout=5.0,
        isolation_level=None,
    )


def connect_write(db_path: str | Path) -> sqlite3.Connection:
    """Open a DDL/DML connection: autocommit with ``PRAGMA foreign_keys=ON``.

    Caller owns explicit ``BEGIN``/``COMMIT``/``ROLLBACK`` around any write
    that must be atomic.
    """
    conn = sqlite3.connect(
        str(db_path),
        timeout=5.0,
        isolation_level=None,
    )
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def applied_schema_version(conn: sqlite3.Connection) -> int | None:
    """Highest applied schema version on ``conn``'s DB, or ``None`` if untracked.

    ``None`` when the ``_schema_version`` table is absent or carries no row
    — i.e. the DB has not been migrated. Single source for the "what version
    is this DB at?" read shared by status classification, seed-export
    validation, baseline import, and recovery revalidation. Read-only.
    """
    present = conn.execute(
        "SELECT name FROM sqlite_schema "
        "WHERE type='table' AND name='_schema_version'"
    ).fetchone()
    if present is None:
        return None
    row = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()
    return int(row[0]) if row and row[0] is not None else None
