"""Strictly read-only acquisition of one inventoried database (BL-194 AP B1-2).

``acquire(inventory, role, reader)`` opens the store the inventory names for
``role`` -- only a subject of an inventory ``take_inventory`` issued in this
process, classified ``expected_present``; never a caller-supplied path -- and
hands ``reader`` a ``ReadConnection`` inside one bounded read transaction:

* the binding is re-applied before the open and after the close through the
  inventory's own checks (``inventory.verify_binding``: own root, state root,
  active release and generation, freeze, COMPLETE record, declared paths);
  so is the file identity (volume serial, file index). Any change discards
  the facts. The general operating admission (``admit_state_path``) is not
  consulted (PM decision 2026-11-29);
* the open is SQLite URI ``mode=ro`` with ``PRAGMA query_only=ON``; on top,
  an authorizer admits only reads (SELECT, table reads, functions, recursive
  CTEs and exactly the pragmas in ``READ_PRAGMAS`` / ``SCHEMA_PRAGMAS`` in
  their read form) and the attached-database limit is 0, because
  ``query_only`` alone lets ``ATTACH`` create a file and ``PRAGMA
  query_only=OFF`` through. ``tables`` narrows the table reads further, and
  ``columns`` the column reads of a listed table;
* transaction control stays here: ``BEGIN`` and ``ROLLBACK`` are this
  module's; while the reader runs the authorizer refuses every transaction
  statement and savepoint, and afterwards the connection must still be inside
  that transaction. The reader never sees the ``sqlite3.Connection``: a
  ``ReadConnection`` offers ``execute`` and cursors that fetch, nothing else;
* no hold, no retry, no checkpoint, no journal-mode change, no copy, no
  ``immutable``/``nolock``, no writable fallback, no sidecar touched by this
  code. SQLite itself may create or update ``-shm`` and, on a WAL database
  whose ``-wal`` is absent, an empty ``-wal`` (measured, SQLite 3.53.1);
* every bound in ``Bounds`` is enforced: the busy wait by SQLite's busy
  timeout; the query and total deadlines and cancellation by a progress
  handler that interrupts the statement, the total once more after the close;
  the extraction by the cursors, which count every fetched row and its cell
  payload and stop at the bound; the reader's result once more by its
  canonical JSON size.

Every failure is an ``AcquisitionFailed`` with a ``FailureCode``; none of them
carries facts, so none can read as conformity. The handle is closed on every
path. Readers in this package: ``snapshot_probe`` (committed metadata) and
``conformity``'s store reader (schema and reference projection); neither reads
any other row or column.
"""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import threading
import time
from dataclasses import dataclass, fields
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional

from . import inventory as _inventory

# --------------------------------------------------------------------------
# Bounds (provisional: PL has accepted no numeric limits yet, B1-2c)
# --------------------------------------------------------------------------

#: SQLite busy timeout: how long one statement may wait on a lock.
BUSY_WAIT_S = 0.25
#: From BEGIN to the end of the reader.
QUERY_DEADLINE_S = 2.0
#: From the open to the close, everything included.
TOTAL_DEADLINE_S = 3.0
#: Rows the reader may fetch, all statements together ...
MAX_RESULT_ROWS = 1000
#: ... and their cell payload in bytes (``_payload``); also the ceiling of
#: the reader's result as canonical JSON.
MAX_RESULT_BYTES = 64 * 1024
#: Virtual-machine steps between two deadline/cancellation checks.
PROGRESS_STEPS = 1000


@dataclass(frozen=True)
class Bounds:
    busy_wait_s: float = BUSY_WAIT_S
    query_deadline_s: float = QUERY_DEADLINE_S
    total_deadline_s: float = TOTAL_DEADLINE_S
    max_result_rows: int = MAX_RESULT_ROWS
    max_result_bytes: int = MAX_RESULT_BYTES
    progress_steps: int = PROGRESS_STEPS


BOUNDS = Bounds()

#: Pragmas a reader may issue without an argument (``PRAGMA name``) -- each
#: one used by a reader of this package; the write form (``name=value``) is
#: refused.
READ_PRAGMAS: frozenset[str] = frozenset({
    "application_id", "encoding", "freelist_count", "journal_mode",
    "page_count", "page_size", "schema_version", "user_version",
})
#: Pragmas a reader may issue only with exactly one argument, a schema object
#: name: the table-valued ``pragma_<name>(?)`` reads of the schema reader.
SCHEMA_PRAGMAS: frozenset[str] = frozenset({
    "foreign_key_list", "index_list", "index_xinfo", "table_xinfo",
})


class FailureCode(StrEnum):
    NOT_ACQUIRABLE = "not_acquirable"        # not an issued inventory's expected_present subject
    BINDING_CHANGED = "binding_changed"      # verify_binding refuses before the open or after the close
    MISSING = "missing"
    UNREADABLE = "unreadable"                # cannot be opened or is not a database
    BUSY = "busy"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    CANCELLED = "cancelled"
    IDENTITY_CHANGED = "identity_changed"
    STATEMENT_REFUSED = "statement_refused"  # a write, transaction control, or a statement the authorizer refuses
    TRANSACTION_LOST = "transaction_lost"    # the reader returned outside the seam's own transaction
    RESULT_TOO_LARGE = "result_too_large"
    READER_FAILED = "reader_failed"


class AcquisitionFailed(RuntimeError):
    """No facts: the store was not read, or what was read is discarded."""

    def __init__(self, code: FailureCode, detail: str, duration_s: Optional[float] = None) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail
        self.duration_s = duration_s


@dataclass(frozen=True)
class Acquisition:
    role: str
    path: Path
    identity: _inventory.PhysicalIdentity   # lstat before the open
    result: Any
    fetched_rows: int                       # rows the reader fetched, all statements
    fetched_bytes: int                      # their cell payload
    result_bytes: int                       # the result as canonical JSON
    duration_s: float                       # open through close
    bounds: Bounds


class ReadCursor:
    """The rows of one statement, fetched incrementally against the budget."""

    __slots__ = ("_cursor", "_budget")

    def __init__(self, cursor: sqlite3.Cursor, budget: "_Budget") -> None:
        self._cursor, self._budget = cursor, budget

    def fetchone(self) -> Optional[tuple]:
        row = self._cursor.fetchone()
        if row is not None:
            self._budget.take(row)
        return row

    def fetchmany(self, size: int = 1) -> list[tuple]:
        rows = []
        for _ in range(size):
            row = self.fetchone()
            if row is None:
                break
            rows.append(row)
        return rows

    def fetchall(self) -> list[tuple]:
        return list(self)

    def __iter__(self) -> Iterator[tuple]:
        while (row := self.fetchone()) is not None:
            yield row


class ReadConnection:
    """What a reader is given: ``execute`` and nothing else.

    No commit, rollback, close, script, authorizer, progress handler or
    connection attribute: transaction control and the guards stay with
    ``acquire``.
    """

    __slots__ = ("_connection", "_budget")

    def __init__(self, connection: sqlite3.Connection, budget: "_Budget") -> None:
        self._connection, self._budget = connection, budget

    def execute(self, sql: str, parameters: Any = ()) -> ReadCursor:
        self._budget.check()
        return ReadCursor(self._connection.execute(sql, parameters), self._budget)


Reader = Callable[[ReadConnection], Any]


# --------------------------------------------------------------------------
# The seam
# --------------------------------------------------------------------------


def acquire(inventory: _inventory.Inventory, role: str, reader: Reader, *,
            bounds: Bounds = BOUNDS, cancel: Optional[threading.Event] = None,
            tables: Optional[frozenset[str]] = None,
            columns: Optional[Mapping[str, frozenset[str]]] = None) -> Acquisition:
    """Run ``reader`` on ``role``'s store in one bounded read-only transaction.

    ``bounds`` may only be tighter than ``BOUNDS``. ``cancel``, when set,
    stops the acquisition before the open or at the next progress check.
    ``tables``, when given, are the only tables (case-insensitive; the
    ``pragma_*`` table-valued functions count as tables) whose columns the
    reader may read; ``columns`` maps a table to the only columns of it the
    reader may read (any other column, ``*`` included, is refused).
    """
    _check_bounds(bounds)
    subject = _target(inventory, role)
    path = subject.canonical_path
    if cancel is not None and cancel.is_set():
        raise AcquisitionFailed(FailureCode.CANCELLED, "cancelled before the open")
    _binding(inventory, "before the open")
    before = _identity(path)
    if (before.volume, before.file_id) != (subject.physical.volume, subject.physical.file_id):
        raise AcquisitionFailed(FailureCode.IDENTITY_CHANGED,
                                f"{path} is no longer the file the inventory named")

    start = time.monotonic()
    watch = _Watch(cancel, start + bounds.total_deadline_s)
    budget = _Budget(bounds)
    guard = _Authorizer(None if tables is None else frozenset(t.lower() for t in tables),
                        {t.lower(): frozenset(c.lower() for c in cs) for t, cs in (columns or {}).items()})
    connection: Optional[sqlite3.Connection] = None
    failure: Optional[AcquisitionFailed] = None
    result: Any = None
    try:
        connection = sqlite3.connect(
            path.as_uri() + "?mode=ro", uri=True, timeout=bounds.busy_wait_s,
            isolation_level=None, check_same_thread=True,
        )
        connection.execute("PRAGMA query_only=ON")
        connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        connection.set_authorizer(guard)
        connection.set_progress_handler(watch.check, bounds.progress_steps)
        watch.narrow(time.monotonic() + bounds.query_deadline_s)
        with guard.control():
            connection.execute("BEGIN")
        try:
            result = reader(ReadConnection(connection, budget))
            if not connection.in_transaction:
                raise AcquisitionFailed(FailureCode.TRANSACTION_LOST,
                                        "the reader returned outside the seam's read transaction")
        finally:
            # The rollback must not itself be interrupted (and mask the cause).
            connection.set_progress_handler(None, 0)
            if connection.in_transaction:
                with guard.control():
                    connection.execute("ROLLBACK")
    except sqlite3.Error as error:
        failure = _classify(error, path, watch)
    except AcquisitionFailed as error:
        failure = error
    except Exception as error:
        failure = AcquisitionFailed(FailureCode.READER_FAILED, f"{type(error).__name__}: {error}")
    finally:
        if connection is not None:
            connection.close()
    duration = time.monotonic() - start
    if budget.exceeded is not None:
        # Stands even when the reader swallowed the cursor's exception.
        failure = AcquisitionFailed(FailureCode.RESULT_TOO_LARGE, budget.exceeded)
    if failure is not None:
        raise AcquisitionFailed(failure.code, failure.detail, duration) from failure

    after = _identity(path, missing=FailureCode.IDENTITY_CHANGED)
    if (after.volume, after.file_id) != (before.volume, before.file_id):
        raise AcquisitionFailed(FailureCode.IDENTITY_CHANGED,
                                f"{path} changed identity while it was read; the facts are discarded", duration)
    _binding(inventory, "after the close", duration)
    if duration > bounds.total_deadline_s:
        raise AcquisitionFailed(FailureCode.DEADLINE_EXCEEDED,
                                f"open through close took {duration:.3f} s > {bounds.total_deadline_s} s", duration)
    size = len(json.dumps(result, sort_keys=True, default=str).encode("utf-8"))
    if size > bounds.max_result_bytes:
        raise AcquisitionFailed(FailureCode.RESULT_TOO_LARGE,
                                f"the result is {size} bytes > {bounds.max_result_bytes}", duration)
    return Acquisition(role=role, path=path, identity=before, result=result, fetched_rows=budget.rows,
                       fetched_bytes=budget.bytes, result_bytes=size, duration_s=duration, bounds=bounds)


def snapshot_probe(connection: ReadConnection) -> dict[str, Any]:
    """Committed metadata, read inside the seam's one transaction; no operational rows.

    ``schema_version`` and ``page_count`` are read twice around the schema
    count: one snapshot answers both reads alike.
    """
    first = (_pragma(connection, "schema_version"), _pragma(connection, "page_count"))
    objects = connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0]
    second = (_pragma(connection, "schema_version"), _pragma(connection, "page_count"))
    return {
        "journal_mode": _pragma(connection, "journal_mode"),
        "page_size": _pragma(connection, "page_size"),
        "page_count": first[1],
        "freelist_count": _pragma(connection, "freelist_count"),
        "schema_version": first[0],
        "user_version": _pragma(connection, "user_version"),
        "application_id": _pragma(connection, "application_id"),
        "schema_objects": objects,
        "snapshot_stable": first == second,
    }


# --------------------------------------------------------------------------
# Internals
# --------------------------------------------------------------------------


def _pragma(connection: ReadConnection, name: str) -> Any:
    return connection.execute(f"PRAGMA {name}").fetchone()[0]


def _check_bounds(bounds: Bounds) -> None:
    for field in fields(Bounds):
        value, ceiling = getattr(bounds, field.name), getattr(BOUNDS, field.name)
        if not (0 < value <= ceiling):
            raise ValueError(f"bound {field.name}={value!r} must lie in (0, {ceiling}]")


def _target(inventory: Any, role: str) -> Any:
    if not _inventory.issued(inventory):
        raise AcquisitionFailed(FailureCode.NOT_ACQUIRABLE, "not an inventory take_inventory issued")
    matches = [s for s in inventory.subjects if s.role == role]
    if len(matches) != 1:
        raise AcquisitionFailed(FailureCode.NOT_ACQUIRABLE, f"the inventory has no single subject {role!r}")
    subject = matches[0]
    if subject.classification is not _inventory.Classification.EXPECTED_PRESENT or subject.physical is None:
        raise AcquisitionFailed(FailureCode.NOT_ACQUIRABLE,
                                f"{role!r} is {subject.classification.value}, not expected_present")
    return subject


def _binding(inventory: _inventory.Inventory, when: str, duration: Optional[float] = None) -> None:
    try:
        _inventory.verify_binding(inventory)
    except (_inventory.InventoryRefused, _inventory.InventoryFailure) as error:
        raise AcquisitionFailed(FailureCode.BINDING_CHANGED, f"{when}: {error}", duration) from error


def _identity(path: Path, *, missing: FailureCode = FailureCode.MISSING) -> _inventory.PhysicalIdentity:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise AcquisitionFailed(missing, f"{path} does not exist") from None
    except OSError as error:
        raise AcquisitionFailed(FailureCode.UNREADABLE, f"{path} is not inspectable ({error})") from error
    if (getattr(info, "st_file_attributes", 0) & 0x400) or not stat.S_ISREG(info.st_mode):
        raise AcquisitionFailed(FailureCode.IDENTITY_CHANGED, f"{path} is no longer a regular file")
    return _inventory.PhysicalIdentity(volume=info.st_dev, file_id=info.st_ino, size=info.st_size,
                                       modified_ns=info.st_mtime_ns, links=info.st_nlink)


class _Watch:
    """The progress handler: interrupts at the deadline or on cancellation."""

    def __init__(self, cancel: Optional[threading.Event], deadline: float) -> None:
        self.cancel, self.deadline, self.reason = cancel, deadline, None

    def narrow(self, deadline: float) -> None:
        self.deadline = min(self.deadline, deadline)

    def check(self) -> int:
        if self.cancel is not None and self.cancel.is_set():
            self.reason = FailureCode.CANCELLED
            return 1
        if time.monotonic() > self.deadline:
            self.reason = FailureCode.DEADLINE_EXCEEDED
            return 1
        return 0


def _payload(row: tuple) -> int:
    """Cell payload of a fetched row: text as UTF-8, blob as is, a number 8, NULL 0."""
    size = 0
    for cell in row:
        if isinstance(cell, str):
            size += len(cell.encode("utf-8", "surrogatepass"))
        elif isinstance(cell, (bytes, bytearray, memoryview)):
            size += len(cell)
        elif cell is not None:
            size += 8
    return size


class _Budget:
    """Every row a reader fetches, whatever it builds from them; stops at the bound."""

    def __init__(self, bounds: Bounds) -> None:
        self.bounds, self.rows, self.bytes, self.exceeded = bounds, 0, 0, None

    def check(self) -> None:
        if self.exceeded is not None:
            raise AcquisitionFailed(FailureCode.RESULT_TOO_LARGE, self.exceeded)

    def take(self, row: tuple) -> None:
        self.check()
        self.rows += 1
        self.bytes += _payload(row)
        if self.rows > self.bounds.max_result_rows or self.bytes > self.bounds.max_result_bytes:
            self.exceeded = (f"the extraction passed {self.bounds.max_result_rows} rows / "
                             f"{self.bounds.max_result_bytes} bytes and was stopped")
            self.check()


class _Authorizer:
    """Reads only; transaction statements only while ``acquire`` holds ``control``."""

    _READS = frozenset({sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE})

    def __init__(self, tables: Optional[frozenset[str]], columns: Mapping[str, frozenset[str]]) -> None:
        self.tables, self.columns, self.in_control = tables, columns, False

    def control(self) -> "_Authorizer":
        return self

    def __enter__(self) -> None:
        self.in_control = True

    def __exit__(self, *exc: object) -> None:
        self.in_control = False

    def __call__(self, action: int, arg1: Optional[str], arg2: Optional[str],
                 database: Optional[str], source: Optional[str]) -> int:
        if action in self._READS:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            if self.tables is not None and table not in self.tables:
                return sqlite3.SQLITE_DENY
            allowed = self.columns.get(table)
            if allowed is not None and (arg2 or "").lower() not in allowed:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_TRANSACTION:
            return sqlite3.SQLITE_OK if self.in_control else sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_PRAGMA:
            name = (arg1 or "").lower()
            if arg2 is None and name in READ_PRAGMAS:
                return sqlite3.SQLITE_OK
            if arg2 is not None and name in SCHEMA_PRAGMAS:
                return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY


# Primary result codes (sqlite3.h).
_BUSY, _LOCKED, _READONLY, _INTERRUPT, _CANTOPEN, _AUTH = 5, 6, 8, 9, 14, 23


def _classify(error: sqlite3.Error, path: Path, watch: _Watch) -> AcquisitionFailed:
    code = getattr(error, "sqlite_errorcode", None)
    primary = code & 0xFF if isinstance(code, int) else None
    name = getattr(error, "sqlite_errorname", None) or type(error).__name__
    detail = f"{name}: {error}"
    if primary == _INTERRUPT:
        return AcquisitionFailed(watch.reason or FailureCode.DEADLINE_EXCEEDED, detail)
    if primary in (_BUSY, _LOCKED):
        return AcquisitionFailed(FailureCode.BUSY, detail)
    if primary in (_READONLY, _AUTH):
        return AcquisitionFailed(FailureCode.STATEMENT_REFUSED, detail)
    if primary == _CANTOPEN and not os.path.lexists(path):
        return AcquisitionFailed(FailureCode.MISSING, detail)
    if primary is None:
        return AcquisitionFailed(FailureCode.READER_FAILED, detail)
    if primary == 1:                                   # SQLITE_ERROR: the reader's SQL
        return AcquisitionFailed(FailureCode.READER_FAILED, detail)
    return AcquisitionFailed(FailureCode.UNREADABLE, detail)
