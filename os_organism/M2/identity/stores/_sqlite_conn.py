"""Shared SQLite connection for every runtime store on access.db.

``connect`` is the identity stores' profile (SQLiteSessionStore,
SQLiteSessionRequestStore): DEFERRED isolation (the caller owns
commit/rollback), Row factory, and the three per-connection PRAGMAs
(journal_mode=WAL, busy_timeout, synchronous=NORMAL). ``access_connection``
is the guarded open underneath it, which the M2 flow stores (pending writes,
execution results) use with their own autocommit profile.

Deliberately NOT the persistence framework's connect_read/connect_write:
those are the migration/bootstrap profile (autocommit; connect_write adds
foreign_keys=ON and journal_mode=WAL, a persistent property of the file).
Neither sets busy_timeout or synchronous, which are per-connection and must
be set on every runtime connection, so they live here, not there.

Every open is guarded, and nothing is cached, so a marker placed or a schema
migrated while the process runs counts from the next open:

* Admission: a path under a marked productive state root is opened only when
  ``state_root.admit_state_path`` admits it, and then ``mode=rw`` -- an absent
  productive access.db is ``STORE_MISSING``, never created. Unmarked paths
  keep the plain open, which creates.
* Schema: the applied version must equal the access migrations' highest.
  Reads compare as the first statement; a write compares inside the
  ``BEGIN IMMEDIATE`` that the write itself runs in, so no migration can land
  between the check and the write. An autocommit statement gets that
  transaction locally, committed when the ``with`` block succeeds.
"""
from __future__ import annotations

import functools
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from os_organism.persistence import applied_schema_version
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.state_root import (
    PRODUCTIVE_RELEASE_INSTRUCTION,
    MarkedStoreMissing,
    admit_state_path,
    productive_marker,
    productive_missing_hint,
)

SCHEMA_VERSION_MISMATCH = "SCHEMA_VERSION_MISMATCH"

_WRITES = frozenset({"INSERT", "UPDATE", "DELETE", "REPLACE"})


class AccessSchemaMismatch(RuntimeError):
    """access.db is at another schema version than this code's migrations.

    Older: the store was not migrated for this code. Newer: newer code
    migrated it. Either way no statement of this code may touch it.
    """

    code = SCHEMA_VERSION_MISMATCH

    def __init__(self, db_path: Path, applied: int | None, expected: int) -> None:
        state = "unversioned" if applied is None else f"at schema version {applied}"
        advice = (
            PRODUCTIVE_RELEASE_INSTRUCTION if productive_marker(db_path) is not None
            else "run `python -m os_organism.persistence migrate up --db access` "
                 "with the release that carries it"
        )
        super().__init__(
            f"{self.code}: access store {db_path}: {state}, this code expects "
            f"{expected}; {advice}"
        )
        self.db_path = db_path
        self.applied = applied
        self.expected = expected


@functools.cache
def _expected() -> int:
    # Code-relative (the migrations shipped with this code), so constant for
    # the process; only the applied side is re-read per open.
    return expected_version(DEFAULT_DB_REGISTRY["access"])


class _AccessConnection(sqlite3.Connection):
    """Checks the schema at the start of every write transaction."""

    db_path: Path
    local_transaction = False

    def require_schema(self) -> None:
        applied = applied_schema_version(self)
        if applied != _expected():
            raise AccessSchemaMismatch(self.db_path, applied, _expected())

    def _before(self, sql: str) -> None:
        words = sql.split(None, 1)
        verb = words[0].upper() if words else ""
        if verb in _WRITES and not self.in_transaction:
            super().execute("BEGIN IMMEDIATE")
            self.local_transaction = self.isolation_level is None
            self.require_schema()

    def execute(self, sql: str, parameters=(), /):
        self._before(sql)
        cursor = super().execute(sql, parameters)
        if sql.lstrip()[:5].upper() == "BEGIN":
            self.require_schema()
        return cursor

    def executemany(self, sql: str, parameters, /):
        self._before(sql)
        return super().executemany(sql, parameters)


def _open(db_file: Path, **kwargs) -> _AccessConnection:
    marker = admit_state_path(db_file)
    if marker is None:
        conn = sqlite3.connect(db_file, factory=_AccessConnection, **kwargs)
    else:
        path = Path(os.path.abspath(db_file))
        try:
            conn = sqlite3.connect(
                path.as_uri() + "?mode=rw", uri=True, factory=_AccessConnection, **kwargs
            )
        except sqlite3.OperationalError:
            if not os.path.lexists(path):
                raise MarkedStoreMissing(
                    path, marker,
                    "productive access store does not exist and is never "
                    "created at runtime; " + productive_missing_hint("access", recovery_arm=False),
                ) from None
            raise
    conn.db_path = Path(db_file)
    return conn


@contextmanager
def access_connection(db_file: Path, **kwargs) -> Iterator[sqlite3.Connection]:
    """Yield a guarded connection to ``db_file``; ``kwargs`` go to ``sqlite3.connect``.

    On success a transaction this module opened for an autocommit statement
    is committed; on any exception an open transaction is rolled back. The
    connection is always closed.
    """
    conn = _open(Path(db_file), **kwargs)
    try:
        conn.row_factory = sqlite3.Row
        conn.require_schema()
        yield conn
        if conn.local_transaction and conn.in_transaction:
            conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def connect(db_file: Path):
    """Yield a store connection with the shared profile.

    DEFERRED isolation: the caller issues commit() explicitly. On any
    exception the transaction is rolled back; the connection is always
    closed.
    """
    with access_connection(
        db_file, check_same_thread=False, timeout=10.0, isolation_level="DEFERRED",
    ) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
