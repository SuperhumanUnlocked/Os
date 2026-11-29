"""Strictly read-only acquisition of one inventoried database (BL-194 AP B1-2).

``acquire(inventory, role, reader)`` opens the store the inventory names for
``role`` -- only a subject of an inventory ``take_inventory`` issued in this
process, classified ``expected_present``; never a caller-supplied path -- and
hands ``reader`` the connection inside one bounded read transaction:

* the open is SQLite URI ``mode=ro`` with ``PRAGMA query_only=ON``; on top,
  an authorizer admits only reads (SELECT, table reads, functions, recursive
  CTEs, BEGIN/ROLLBACK and the read form of the pragmas in ``READ_PRAGMAS``)
  and the attached-database limit is 0, because ``query_only`` alone lets
  ``ATTACH`` create a file and ``PRAGMA query_only=OFF`` through;
* one deferred transaction: ``BEGIN``, the reader, ``ROLLBACK``; then close.
  No hold, no retry, no checkpoint, no journal-mode change, no copy, no
  ``immutable``/``nolock``, no writable fallback, no sidecar touched by this
  code. SQLite itself may create or update ``-shm`` and, on a WAL database
  whose ``-wal`` is absent, an empty ``-wal`` (measured, SQLite 3.53.1);
* the file identity (volume serial, file index) is checked against the
  inventory before the open and against that check after the close; a
  mismatch discards the facts;
* every bound in ``Bounds`` is enforced: the busy wait by SQLite's busy
  timeout, the query and total deadlines and cancellation by a progress
  handler that interrupts the statement, the total once more after the
  close, the result size after the reader returns.

Every failure is an ``AcquisitionFailed`` with a ``FailureCode``; none of them
carries facts, so none can read as conformity. The handle is closed on every
path. The only reader in this package is ``snapshot_probe``: committed
metadata, no operational rows.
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
from typing import Any, Callable, Optional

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
#: The reader's result: rows (a list or tuple counts its items; anything else is one row) ...
MAX_RESULT_ROWS = 1000
#: ... and its size as canonical JSON.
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

#: Pragmas a reader may issue, and only in their read form (no argument).
READ_PRAGMAS: frozenset[str] = frozenset({
    "application_id", "encoding", "freelist_count", "journal_mode",
    "page_count", "page_size", "schema_version", "user_version",
})


class FailureCode(StrEnum):
    NOT_ACQUIRABLE = "not_acquirable"        # not an issued inventory's expected_present subject
    MISSING = "missing"
    UNREADABLE = "unreadable"                # cannot be opened or is not a database
    BUSY = "busy"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    CANCELLED = "cancelled"
    IDENTITY_CHANGED = "identity_changed"
    STATEMENT_REFUSED = "statement_refused"  # a write, or a statement the authorizer does not admit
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
    result_rows: int
    result_bytes: int
    duration_s: float                       # open through close
    bounds: Bounds


Reader = Callable[[sqlite3.Connection], Any]


# --------------------------------------------------------------------------
# The seam
# --------------------------------------------------------------------------


def acquire(inventory: _inventory.Inventory, role: str, reader: Reader, *,
            bounds: Bounds = BOUNDS, cancel: Optional[threading.Event] = None) -> Acquisition:
    """Run ``reader`` on ``role``'s store in one bounded read-only transaction.

    ``bounds`` may only be tighter than ``BOUNDS``. ``cancel``, when set,
    stops the acquisition before the open or at the next progress check.
    """
    _check_bounds(bounds)
    subject = _target(inventory, role)
    path = subject.canonical_path
    if cancel is not None and cancel.is_set():
        raise AcquisitionFailed(FailureCode.CANCELLED, "cancelled before the open")
    before = _identity(path)
    if (before.volume, before.file_id) != (subject.physical.volume, subject.physical.file_id):
        raise AcquisitionFailed(FailureCode.IDENTITY_CHANGED,
                                f"{path} is no longer the file the inventory named")

    start = time.monotonic()
    watch = _Watch(cancel, start + bounds.total_deadline_s)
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
        connection.set_authorizer(_authorize)
        connection.set_progress_handler(watch.check, bounds.progress_steps)
        watch.narrow(time.monotonic() + bounds.query_deadline_s)
        connection.execute("BEGIN")
        try:
            result = reader(connection)
        finally:
            # The rollback must not itself be interrupted (and mask the cause).
            connection.set_progress_handler(None, 0)
            if connection.in_transaction:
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
    if failure is not None:
        raise AcquisitionFailed(failure.code, failure.detail, duration) from failure

    after = _identity(path, missing=FailureCode.IDENTITY_CHANGED)
    if (after.volume, after.file_id) != (before.volume, before.file_id):
        raise AcquisitionFailed(FailureCode.IDENTITY_CHANGED,
                                f"{path} changed identity while it was read; the facts are discarded", duration)
    if duration > bounds.total_deadline_s:
        raise AcquisitionFailed(FailureCode.DEADLINE_EXCEEDED,
                                f"open through close took {duration:.3f} s > {bounds.total_deadline_s} s", duration)
    rows, size = _measure(result)
    if rows > bounds.max_result_rows or size > bounds.max_result_bytes:
        raise AcquisitionFailed(
            FailureCode.RESULT_TOO_LARGE,
            f"{rows} rows / {size} bytes > {bounds.max_result_rows} / {bounds.max_result_bytes}", duration)
    return Acquisition(role=role, path=path, identity=before, result=result, result_rows=rows,
                       result_bytes=size, duration_s=duration, bounds=bounds)


def snapshot_probe(connection: sqlite3.Connection) -> dict[str, Any]:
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


def _pragma(connection: sqlite3.Connection, name: str) -> Any:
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


_ALLOWED_ACTIONS = frozenset({
    sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE, sqlite3.SQLITE_TRANSACTION,
})


def _authorize(action: int, arg1: Optional[str], arg2: Optional[str],
               database: Optional[str], source: Optional[str]) -> int:
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and arg2 is None and (arg1 or "").lower() in READ_PRAGMAS:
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


def _measure(result: Any) -> tuple[int, int]:
    rows = len(result) if isinstance(result, (list, tuple)) else 1
    size = len(json.dumps(result, sort_keys=True, default=str).encode("utf-8"))
    return rows, size
