# ---
# Header_Standard: "V1.4"
# Title: "SQLite Connection Helper for M2 Identity Stores"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity"
# FilePath: "Gepetto/M2/identity/stores/_sqlite_conn.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Shared sqlite3 connection context manager for the two SQLite identity stores."
# DocID: "b2c3d4e5f6a78901234567890abcde01"
# Visibility: "Internal"
# Calls: []
# DependsOn: []
# ---
"""Shared SQLite connection context manager for the M2 identity stores.

Single definition of the connection profile that SQLiteSessionStore and
SQLiteSessionRequestStore share: DEFERRED isolation (the caller owns
commit/rollback), Row factory, and the three per-connection PRAGMAs
(journal_mode=WAL, busy_timeout, synchronous=NORMAL).

Deliberately NOT the persistence framework's connect_read/connect_write:
those are a different profile (autocommit, foreign_keys=ON, no
WAL/busy_timeout) for migration/bootstrap. busy_timeout and synchronous
are per-connection and must be set on every runtime connection, so they
live here, not there.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def connect(db_file: Path):
    """Yield a store connection with the shared profile.

    DEFERRED isolation: the caller issues commit() explicitly. On any
    exception the transaction is rolled back; the connection is always
    closed.
    """
    conn = sqlite3.connect(
        db_file,
        check_same_thread=False,
        timeout=10.0,
        isolation_level='DEFERRED',
    )
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
