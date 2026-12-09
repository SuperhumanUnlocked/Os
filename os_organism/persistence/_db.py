"""
Persistence DB connection helpers.

``connect_read``: diagnostic (not read-only: SQLite may create an unmarked
file and sidecars, and folds ``-wal``), autocommit, FK enforcement OFF (must
open non-FK-clean diagnostic DBs). ``connect_write``: autocommit, FK ON,
``journal_mode=WAL``, caller owns ``BEGIN``/``COMMIT``/``ROLLBACK``. Both use
``timeout=5.0``, both fail closed below the SQLite version floor, and both
admit a path under a marked productive state root first and never create one.

Three things live here because they must have exactly one definition across
all three managed DBs:

  * ``SQLITE_MIN_VERSION`` — the floor, and ``require_sqlite_floor`` the
    fail-fast guard on every framework DB open (§ "Version floor" below).
  * ``connect_write``'s ``journal_mode=WAL`` — journal mode is a persistent
    property of the DB file, so establishing it on the shared write path is
    what makes every managed DB a WAL DB, once, without a per-domain opt-in.
  * ``checkpoint_wal`` / ``remove_wal_sidecars`` — the two operations a
    file-copy backup path needs to be correct against a WAL DB.

Version floor
-------------
The floor is 3.35.0 and three constructs force it, in two subsystems:

  1. ``UPDATE ... RETURNING`` — ``SQLitePendingStore.expire_overdue``
  2. ``DELETE ... RETURNING`` — ``SQLiteResultStore.expire_overdue``
  3. ``ALTER TABLE ... DROP COLUMN`` — MK governance migrations 004 and 005

(3) is why the guard lives in the framework rather than in M2: a migration
runs through ``connect_write`` long before any M2 store is constructed, so an
M2-local check could not have covered it. The M2 stores now delegate here so
the value has one definition.

Test fixtures in ``os_organism/persistence/tests/`` deliberately keep direct
``sqlite3.connect`` calls: they simulate non-framework DB states, and using
these helpers there would mask regressions in this module.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from os_organism.persistence.state_root import MarkedStoreMissing, admit_state_path

# ==========================================================================
# SQLite version floor
# ==========================================================================

# The single floor definition for the whole repository. Raise it only with a
# named construct that forces the raise, the way the three above do.
SQLITE_MIN_VERSION: tuple[int, int, int] = (3, 35, 0)

# Why the floor is what it is, quoted into the error so an operator hitting it
# on a strange interpreter does not have to find this file.
SQLITE_MIN_VERSION_REASON = (
    "RETURNING (M2 pending/result stores) and ALTER TABLE ... DROP COLUMN "
    "(MK governance migrations 004/005) both require SQLite 3.35.0"
)


class SQLiteVersionError(RuntimeError):
    """Runtime SQLite is below ``SQLITE_MIN_VERSION``.

    Carries the found and required versions as fields so a caller can report
    them without re-parsing the message.
    """

    def __init__(self, component: str | None = None) -> None:
        self.found = sqlite3.sqlite_version
        self.found_info = tuple(sqlite3.sqlite_version_info)
        self.required = ".".join(str(p) for p in SQLITE_MIN_VERSION)
        self.required_info = SQLITE_MIN_VERSION
        where = f" (required by {component})" if component else ""
        super().__init__(
            f"SQLite version floor not met{where}: "
            f"found {self.found}, required >= {self.required}. "
            f"{SQLITE_MIN_VERSION_REASON}."
        )


def require_sqlite_floor(component: str | None = None) -> None:
    """Fail closed if the runtime SQLite is below the floor.

    Called on every framework DB open (``connect_read`` / ``connect_write``),
    which is every managed-DB open and every migration. ``component`` names
    the caller in the message when a more specific site is worth reporting
    (the M2 stores pass their class name).

    Cheap by construction: one tuple comparison against a module constant
    that CPython fixes at import. Deliberately re-read on each call rather
    than cached in a module flag so a test can monkeypatch
    ``sqlite3.sqlite_version_info`` and exercise the failure path.
    """
    if tuple(sqlite3.sqlite_version_info) < SQLITE_MIN_VERSION:
        raise SQLiteVersionError(component)


# Spellings that name no file: nothing to classify, nothing to create.
_FILELESS = frozenset({":memory:", ""})


def _open(db_path: str | Path) -> sqlite3.Connection:
    """The one framework open: admission first, then the SQLite connection.

    A path under a marked productive state root is refused unless admitted
    (``state_root.admit_state_path``), and an admitted one opens ``mode=rw``:
    SQLite then cannot create the file, so no check-then-open race can mint
    an empty productive store. Unmarked paths keep the plain open, which
    creates -- the runner's provisioning of dev and test DBs depends on it.
    """
    require_sqlite_floor()
    marker = None if str(db_path) in _FILELESS else admit_state_path(db_path)
    if marker is None:
        return sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    path = Path(os.path.abspath(db_path))
    try:
        return sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, timeout=5.0, isolation_level=None,
        )
    except sqlite3.OperationalError:
        if not os.path.lexists(path):
            raise MarkedStoreMissing(
                path, marker,
                "productive store does not exist; an ordinary open never "
                "creates one (provision it explicitly)",
            ) from None
        raise


def connect_read(db_path: str | Path) -> sqlite3.Connection:
    """Open a diagnostic connection: autocommit, no ``PRAGMA foreign_keys``.

    Not a read-only open: a plain writable ``sqlite3.connect`` whose callers
    issue SELECT (and ``checkpoint_wal`` its checkpoint). SQLite still writes
    beside the DB: a missing unmarked file is created empty, a WAL DB gains
    ``-shm`` (and ``-wal``), and the last connection to close folds the
    ``-wal`` into the main file and deletes both sidecars. Logical content is
    unchanged; file bytes and sidecars are not. Read a byte copy when that
    matters. Marked paths: see ``_open``.

    FK omitted deliberately so diagnostic paths can open non-FK-clean DBs
    (e.g. bootstrap inspection of a pre-framework DB).

    Does NOT set ``journal_mode``: a diagnostic path must not change the
    persistent journal mode — ``connect_write`` establishes it.
    """
    return _open(db_path)


def connect_write(db_path: str | Path) -> sqlite3.Connection:
    """Open a DDL/DML connection: autocommit, ``foreign_keys=ON``, WAL.

    Caller owns explicit ``BEGIN``/``COMMIT``/``ROLLBACK`` around any write
    that must be atomic.

    ``journal_mode=WAL`` is set here, before the caller can open a
    transaction (SQLite refuses the mode change from inside one). The mode is
    a persistent property of the DB file, so this single site is what makes
    every framework-managed DB a WAL DB and keeps it one: already-WAL DBs
    (registry, access) no-op, and governance stops depending on nobody having
    documented why it was left in rollback-journal mode.

    ``:memory:`` DBs answer ``memory`` rather than ``wal`` and do not error;
    that is accepted, an in-memory DB has no durability story to protect.
    """
    conn = _open(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def connect_provision(db_path: str | Path) -> sqlite3.Connection:
    """The explicit provisioning open: ``connect_write``'s profile, creating.

    The one framework open allowed to create a store on a marked productive
    state root. A migration never creates a productive store: it is reached
    only from ``MigrationRunner`` holding a ``RecoveryAuthority``, building
    that authority's own replacement path beside a missing or corrupt store
    (``recovery`` seed rebuild). Admission still decides first: a refused
    path is never created, whatever the caller intends.
    """
    require_sqlite_floor()
    admit_state_path(db_path)
    conn = sqlite3.connect(
        Path(os.path.abspath(db_path)).as_uri() + "?mode=rwc",
        uri=True, timeout=5.0, isolation_level=None,
    )
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ==========================================================================
# WAL mechanics for file-copy paths
# ==========================================================================


def checkpoint_wal(db_path: str | Path) -> bool:
    """Fold the ``-wal`` content back into the main DB file and truncate it.

    A WAL DB is three files: ``x.db``, ``x.db-wal``, ``x.db-shm``. Committed
    transactions can live entirely in the ``-wal`` until a checkpoint, so
    copying only ``x.db`` can silently lose them. Every path that preserves or
    restores a live DB by file copy must call this on the source first.

    ``TRUNCATE`` (not ``PASSIVE``) so the ``-wal`` is emptied, not merely
    folded: the copy then has nothing left behind it.

    Returns ``True`` whenever there is nothing left to fold — the file is
    missing, is not a WAL DB, is not a readable SQLite database at all, or the
    checkpoint completed. Returns ``False`` only for the one case a caller can
    act on: the DB *is* WAL and SQLite could not finish the checkpoint (a
    concurrent reader can block it), so a copy taken now may be short.

    The unreadable-file case is not a defect to report but the normal
    corruption-recovery path: ``_safe_replace`` preserves a
    ``file_header_corruption`` DB precisely *because* it no longer opens, and a
    file that is not a database has no WAL content to lose. Warning there would
    fire on every corruption recovery and mean nothing.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        return True
    try:
        with closing(connect_read(db_path)) as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()
            if mode is None or str(mode[0]).lower() != "wal":
                return True
            # (busy, log_pages, checkpointed_pages); busy != 0 => incomplete.
            row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    except sqlite3.DatabaseError:
        return True
    return bool(row is not None and row[0] == 0)


def remove_wal_sidecars(db_path: str | Path) -> None:
    """Delete ``-wal`` / ``-shm`` next to ``db_path``, best effort.

    Needed wherever the main DB file is replaced or unlinked out from under
    SQLite: a sidecar left beside a *different* file of the same name is at
    best noise and at worst a stale-WAL hazard. Safe to call unconditionally;
    a non-WAL DB simply has no sidecars.
    """
    db_path = Path(db_path)
    for suffix in ("-wal", "-shm"):
        sidecar = db_path.with_name(db_path.name + suffix)
        try:
            sidecar.unlink()
        except OSError:
            pass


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
