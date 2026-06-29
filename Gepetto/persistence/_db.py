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

Two helpers, two intents:

  - ``connect_read(db_path)`` — for pure-read queries. Autocommit
    mode, no foreign-key PRAGMA. Omitting FK enforcement is
    intentional: diagnostic paths (e.g. bootstrap inspection of a
    pre-framework DB) must be able to open databases that are not
    FK-clean. The caller is responsible for issuing only SELECT
    statements.

  - ``connect_write(db_path)`` — for code that will issue DDL or DML.
    Autocommit mode so the caller owns ``BEGIN``/``COMMIT``/
    ``ROLLBACK`` explicitly; foreign-key enforcement ON.

Both use ``timeout=5.0`` seconds, matching the pattern set by
``runner.MigrationRunner._connect`` before this module existed.

Rationale: prior to this module, four persistence modules (runner,
bootstrap, adopt, seed) opened sqlite3 connections directly with
subtly different flag combinations. Centralization eliminates the
drift and encodes the read/write intent at the call site.

Call sites (Gepetto.persistence production code):

  - ``runner.MigrationRunner.current_version``   -> ``connect_read``
  - ``runner.MigrationRunner._connect``          -> ``connect_write``
  - ``bootstrap.check``                          -> ``connect_read``
  - ``adopt._refuse_if_already_adopted``         -> ``connect_read``
  - ``adopt._dump_domain_schema``                -> ``connect_read``
  - ``adopt._record_adoption``                   -> ``connect_write``
  - ``seed._find_nonempty_domain_tables``        -> ``connect_read``
  - ``seed._apply_all_atomically``               -> ``connect_write``

Test fixtures in ``Gepetto/persistence/tests/`` deliberately keep
direct ``sqlite3.connect`` calls: they simulate foreign, non-framework
database states (pre-framework schemas, legacy ``_schema_meta`` rows,
etc.), and using framework helpers there would mask regressions in
this very module.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path


def connect_read(db_path: str | Path) -> sqlite3.Connection:
    """Open a connection intended for read-only queries.

    Autocommit mode (``isolation_level=None``); no
    ``PRAGMA foreign_keys``. Omitting FK enforcement is deliberate:
    diagnostic paths (e.g. bootstrap inspection of a pre-framework
    DB) may need to open databases that are not FK-clean. The caller
    is responsible for issuing only SELECT statements.

    Args:
        db_path: Path to the SQLite database file.

    Returns:
        An open ``sqlite3.Connection`` in autocommit mode.
    """
    return sqlite3.connect(
        str(db_path),
        timeout=5.0,
        isolation_level=None,
    )


def connect_write(db_path: str | Path) -> sqlite3.Connection:
    """Open a connection intended for DDL or DML.

    Autocommit mode (``isolation_level=None``) with foreign-key
    enforcement ON. The caller is responsible for explicit
    ``BEGIN``/``COMMIT``/``ROLLBACK`` control around any write
    operation that must be atomic.

    Args:
        db_path: Path to the SQLite database file.

    Returns:
        An open ``sqlite3.Connection`` in autocommit mode with
        ``PRAGMA foreign_keys=ON``.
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
