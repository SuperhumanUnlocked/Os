# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Connection Factory"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/connection.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The one private connection factory and its per-mode SQLite authorizer. Five enumerated
#   surfaces (append, rebuild, migration, restore, ro); every writable connection is
#   authorizer-bound and scoped to a context manager, and nothing else opens the ledger.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-connection-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Append-only as a convention is a comment; append-only as an authorizer is a property. The
factory below is the only way this package reaches SQLite, and each of the five modes installs
a deny-by-default authorizer that permits exactly the actions its surface needs -- so an UPDATE
written by mistake in the append path fails at the driver, not at review.

Two consequences worth stating because they look like limitations:

Nothing is pooled. Every mode opens a fresh connection and closes it, because a reused handle
would carry the previous mode's authorizer into the next caller's assumptions.

Rebuild refuses any database whose filename does not end in `.scratch.db`. The live ledger is
never rebuilt in place, and a naming rule is a guard a caller cannot forget to pass.

TABLE OWNERSHIP: the table tuples here are the enforcement contract -- a table absent from them
is a table nothing may write. The projector reads them rather than keeping a second list, for
the same reason the test estate has exactly one gate mapping.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from Gepetto.persistence.runner import MigrationRunner

# connection.py -> ledger -> llmac
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

EVENTS_TABLE = "events"
META_TABLE = "ledger_meta"
# Ledger metadata the baseline owns: `events.event_class` references it, and no surface
# below MODE_MIGRATION may write it.
ADMISSION_TABLE = "ledger_admitted_event_classes"
SCHEMA_VERSION_TABLE = "_schema_version"

PROJECTION_TABLES = (
    "subjects",
    "subject_snapshots",
    "campaigns",
    "runs",
    "run_observations",
    "source_artifacts",
    "devices",
    "overlay_records",
    "campaign_columns",
    "campaign_candidate_decisions",
    "campaign_cells",
    "campaign_hypotheses",
    "campaign_hypothesis_authorizations",
    "campaign_attempts",
    "campaign_handoffs",
    "campaign_launch_admissions",
    "campaign_commands_accepted",
    "campaign_commands_terminated",
)

AUTHORITATIVE_TABLES = (EVENTS_TABLE,) + PROJECTION_TABLES
LEDGER_TABLES = AUTHORITATIVE_TABLES + (META_TABLE, ADMISSION_TABLE)

MODE_APPEND = "append"
MODE_REBUILD = "rebuild"
MODE_MIGRATION = "migration"
MODE_RESTORE = "restore"
MODE_RO = "ro"

MODES = (MODE_APPEND, MODE_REBUILD, MODE_MIGRATION, MODE_RESTORE, MODE_RO)

# A rebuild target must say so in its own name; the live ledger cannot end up here.
SCRATCH_SUFFIX = ".scratch.db"

# The rollback journal, not WAL: the backup contract exports and restores a single file.
JOURNAL_MODE = "delete"

_TIMEOUT_SECONDS = 5.0

# SQLite implements DDL as INSERT/UPDATE against its own schema catalog, so the DDL
# surface has to permit those writes -- and only the DDL surface does.
_SCHEMA_CATALOG_TABLES = frozenset(
    {"sqlite_master", "sqlite_schema", "sqlite_temp_master", "sqlite_sequence"}
)

_ALL_WRITABLE = (
    frozenset(LEDGER_TABLES) | {SCHEMA_VERSION_TABLE} | _SCHEMA_CATALOG_TABLES
)

# Per mode: which tables may be inserted into, and which may be mutated in place.
_INSERT_ALLOWED: dict[str, frozenset[str]] = {
    MODE_APPEND: frozenset(AUTHORITATIVE_TABLES),
    MODE_REBUILD: frozenset(AUTHORITATIVE_TABLES),
    MODE_MIGRATION: _ALL_WRITABLE,
    MODE_RO: frozenset(),
}

# Only the rebuild surface mutates rows at all, and only projections: the scratch
# database is a derivation, while `events` is INSERT-only on every surface.
_MUTATE_ALLOWED: dict[str, frozenset[str]] = {
    MODE_APPEND: frozenset(),
    MODE_REBUILD: frozenset(PROJECTION_TABLES),
    MODE_MIGRATION: _ALL_WRITABLE,
    MODE_RO: frozenset(),
}

_DDL_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_CREATE_TABLE,
        sqlite3.SQLITE_CREATE_INDEX,
        sqlite3.SQLITE_CREATE_VIEW,
        sqlite3.SQLITE_DROP_TABLE,
        sqlite3.SQLITE_DROP_INDEX,
        sqlite3.SQLITE_DROP_VIEW,
        sqlite3.SQLITE_ALTER_TABLE,
        sqlite3.SQLITE_REINDEX,
        sqlite3.SQLITE_ANALYZE,
    }
)

# Reading, computing and opening a transaction are never how a ledger loses a row.
_ALWAYS_ALLOWED = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
        sqlite3.SQLITE_TRANSACTION,
        sqlite3.SQLITE_SAVEPOINT,
    }
)


class LedgerConnectionError(RuntimeError):
    """A ledger connection was requested for a surface that may not have it."""


def _authorizer(mode: str):
    """Deny-by-default: an action this table does not name is refused."""
    insertable = _INSERT_ALLOWED[mode]
    mutable = _MUTATE_ALLOWED[mode]
    ddl_allowed = mode == MODE_MIGRATION
    pragma_allowed = mode in (MODE_MIGRATION, MODE_RO)

    def authorize(action, arg1, arg2, db_name, trigger_or_view):
        if action in _ALWAYS_ALLOWED:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_INSERT:
            return sqlite3.SQLITE_OK if arg1 in insertable else sqlite3.SQLITE_DENY
        if action in (sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
            return sqlite3.SQLITE_OK if arg1 in mutable else sqlite3.SQLITE_DENY
        if action in _DDL_ACTIONS:
            return sqlite3.SQLITE_OK if ddl_allowed else sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_PRAGMA:
            return sqlite3.SQLITE_OK if pragma_allowed else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY

    return authorize


def _read_journal_mode(conn: sqlite3.Connection) -> str:
    try:
        row = conn.execute("PRAGMA journal_mode").fetchone()
    except sqlite3.Error:
        return "unreadable"
    return (row[0] if row else "").lower()


def _enforce_journal_mode(conn: sqlite3.Connection, path: Path, mode: str) -> None:
    """WAL would split the ledger across -wal/-shm, which the single-file backup cannot carry.

    A read-only connection cannot set the mode, so it verifies instead of switching back.
    """
    try:
        if mode == MODE_RO:
            row = conn.execute("PRAGMA journal_mode").fetchone()
        else:
            row = conn.execute(f"PRAGMA journal_mode={JOURNAL_MODE}").fetchone()
        found = (row[0] if row else "").lower()
    except sqlite3.Error:
        # A conversion another connection is blocking must not surface as a raw driver
        # error from inside the factory; report the mode the database is actually in.
        found = _read_journal_mode(conn)
    if found != JOURNAL_MODE:
        conn.close()
        raise LedgerConnectionError(
            f"ledger journal_mode is {found!r}, expected {JOURNAL_MODE!r}: {path}. "
            f"The backup contract exports one file; WAL splits the database across "
            f"-wal/-shm sidecars that no export or restore carries."
        )


def _open(db_path: str | Path, mode: str) -> sqlite3.Connection:
    """The private factory. Pragmas are applied before the authorizer is installed, so no
    mode has to permit the pragma that configured it."""
    if mode not in MODES:
        raise LedgerConnectionError(f"unknown ledger connection mode {mode!r}")
    if mode == MODE_RESTORE:
        raise NotImplementedError(
            "the restore surface is a full-database atomic replace after fail-closed "
            "pre-verification; it lands with the backup contract, not with the ledger core"
        )

    path = Path(db_path)
    if mode == MODE_REBUILD and not path.name.endswith(SCRATCH_SUFFIX):
        raise LedgerConnectionError(
            f"rebuild opens scratch databases only: {path.name!r} does not end in "
            f"{SCRATCH_SUFFIX!r}. The live ledger is never rebuilt in place."
        )
    if mode == MODE_RO:
        if not path.is_file():
            raise LedgerConnectionError(f"ledger database not found: {path}")
        conn = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro",
            uri=True,
            timeout=_TIMEOUT_SECONDS,
            isolation_level=None,
        )
    else:
        conn = sqlite3.connect(
            str(path), timeout=_TIMEOUT_SECONDS, isolation_level=None
        )
        conn.execute("PRAGMA foreign_keys=ON")

    _enforce_journal_mode(conn, path, mode)
    conn.row_factory = sqlite3.Row
    conn.set_authorizer(_authorizer(mode))
    return conn


@contextmanager
def _session(db_path: str | Path, mode: str) -> Iterator[sqlite3.Connection]:
    conn = _open(db_path, mode)
    try:
        yield conn
    except BaseException:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


@contextmanager
def append_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """INSERT-only on the authoritative tables. The sole production write surface."""
    with _session(db_path, MODE_APPEND) as conn:
        yield conn


@contextmanager
def rebuild_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Scratch databases only; projections mutable, `events` still INSERT-only."""
    with _session(db_path, MODE_REBUILD) as conn:
        yield conn


@contextmanager
def migration_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Schema-additive DDL. Historical events are never reinterpreted here."""
    with _session(db_path, MODE_MIGRATION) as conn:
        yield conn


@contextmanager
def read_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Read-only twice over: the OS-level `mode=ro` open and the authorizer."""
    with _session(db_path, MODE_RO) as conn:
        yield conn


@contextmanager
def restore_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Declared surface, not yet built: raises."""
    with _session(db_path, MODE_RESTORE) as conn:
        yield conn


def apply_migrations(
    db_path: str | Path,
    *,
    migrations_dir: str | Path | None = None,
    target: int | None = None,
) -> list[int]:
    """Bring a ledger database to `target` (latest when None) with the framework runner.

    The runner is used as a library and owns its own write connection, so this is the one
    place the ledger's DDL leaves the authorizer -- the framework's migration format checks
    (linear NNN, no transaction control, no triggers) are what guard it there.
    """
    runner = MigrationRunner(
        Path(db_path), Path(migrations_dir) if migrations_dir else MIGRATIONS_DIR
    )
    return runner.migrate_up(target=target)


def schema_version(db_path: str | Path, *, migrations_dir: str | Path | None = None) -> int:
    """Applied migration version, 0 for an absent or unmigrated database."""
    runner = MigrationRunner(
        Path(db_path), Path(migrations_dir) if migrations_dir else MIGRATIONS_DIR
    )
    return runner.current_version()


def scratch_db_path(directory: str | Path, stem: str = "rebuild") -> Path:
    """The only name shape `rebuild_session` accepts."""
    return Path(directory) / f"{stem}{SCRATCH_SUFFIX}"


def read_meta(conn: sqlite3.Connection, key: str) -> str | None:
    """A ledger-meta value, or None when the database carries no such key."""
    row = conn.execute(
        f"SELECT value FROM {META_TABLE} WHERE key = ?", (key,)
    ).fetchone()
    return None if row is None else str(row[0])
