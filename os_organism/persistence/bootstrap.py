"""
Persistence Bootstrap Check.

Strict read-only verification of a system database against an expected
schema version. Implements a 6-state classification:

    DB file state         | _schema_version    | Result
    ----------------------|--------------------|-----------------------
    missing               | —                  | DB_MISSING
    exists, no tables     | —                  | DB_EMPTY
    exists, tables        | missing            | NEEDS_ADOPTION
    exists, has version   | == expected        | OK
    exists, has version   | <  expected        | NEEDS_MIGRATION
    exists, has version   | >  expected        | CODE_TOO_OLD

The ``check()`` function:
  - Never creates the DB file.
  - Never creates ``_schema_version``.
  - Never modifies any table.

On success returns ``BootstrapResult(ok=True, state=OK, ...)``. On failure
returns a result with ``ok=False`` plus a human-readable reason and, where
applicable, a ``recovery_command`` string the caller can display to the
operator. That command is the unmarked store's (``migrate up`` for missing,
empty and outdated); for a store under a productive marker the caller shows
``productive_recovery_command`` instead (``check`` reads no marker).

Errors outside the 6-state table (for example, a file that exists but is
not a valid SQLite database) propagate as ``sqlite3.DatabaseError``. The
framework does not anticipate corruption; classification is left to the
caller.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from os_organism.persistence._db import connect_read
from os_organism.persistence.state_root import (
    PRODUCTIVE_RELEASE_INSTRUCTION,
    productive_missing_command,
)

# Prefix for recovery commands embedded in the result. Kept central so
# that a CLI rename would only need to be changed here.
_CLI_PREFIX = "python -m os_organism.persistence"


class BootstrapState(StrEnum):
    """Classification of a DB's readiness relative to an expected version."""
    OK = "ok"
    DB_MISSING = "db_missing"
    DB_EMPTY = "db_empty"
    NEEDS_ADOPTION = "needs_adoption"
    NEEDS_MIGRATION = "needs_migration"
    CODE_TOO_OLD = "code_too_old"


@dataclass(frozen=True)
class BootstrapResult:
    """Outcome of a bootstrap check.

    ``ok == (state is BootstrapState.OK)``. ``recovery_command`` is ``None`` for
    ``OK`` and ``CODE_TOO_OLD``. ``current_version`` is ``None`` when the DB file
    is missing or has no ``_schema_version`` table.
    """
    ok: bool
    state: BootstrapState
    reason: str
    recovery_command: str | None
    current_version: int | None
    expected_version: int
    db_path: Path
    db_name: str


def check(
    db_path: str | Path,
    *,
    expected_version: int,
    db_name: str = "db",
) -> BootstrapResult:
    """Verify a system database against an expected schema version.

    Strictly read-only: never creates the DB file, never creates
    ``_schema_version``, never modifies any table. ``db_name`` is the CLI
    identifier (e.g. ``"registry"``) used when formatting ``recovery_command``.
    Raises ``sqlite3.DatabaseError`` if the file exists but is not a valid
    SQLite database (outside the 6-state table).
    """
    db_path = Path(db_path)

    if not db_path.exists():
        return _fail(
            state=BootstrapState.DB_MISSING,
            reason=f"Database file does not exist: {db_path}",
            recovery=f"{_CLI_PREFIX} migrate up --db {db_name}",
            current_version=None,
            expected_version=expected_version,
            db_path=db_path,
            db_name=db_name,
        )

    with closing(connect_read(db_path)) as conn:
        # Filter out SQLite's internal tables (sqlite_sequence, sqlite_stat1,
        # etc.) so an AUTOINCREMENT-created artifact in an otherwise empty
        # DB does not flip the state from DB_EMPTY to NEEDS_ADOPTION.
        user_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }

        if not user_tables:
            return _fail(
                state=BootstrapState.DB_EMPTY,
                reason=f"Database exists but contains no tables: {db_path}",
                recovery=f"{_CLI_PREFIX} migrate up --db {db_name}",
                current_version=None,
                expected_version=expected_version,
                db_path=db_path,
                db_name=db_name,
            )

        if "_schema_version" not in user_tables:
            return _fail(
                state=BootstrapState.NEEDS_ADOPTION,
                reason=(
                    "Database has tables but no _schema_version table. "
                    "This is a pre-framework database that needs adoption."
                ),
                recovery=(
                    f"{_CLI_PREFIX} adopt --db {db_name} "
                    f"--as-version {expected_version}"
                ),
                current_version=None,
                expected_version=expected_version,
                db_path=db_path,
                db_name=db_name,
            )

        row = conn.execute(
            "SELECT MAX(version) FROM _schema_version"
        ).fetchone()
        current = int(row[0]) if row and row[0] is not None else 0

    if current == expected_version:
        return BootstrapResult(
            ok=True,
            state=BootstrapState.OK,
            reason=(
                f"Schema version {current} matches expected "
                f"{expected_version}."
            ),
            recovery_command=None,
            current_version=current,
            expected_version=expected_version,
            db_path=db_path,
            db_name=db_name,
        )
    if current < expected_version:
        return _fail(
            state=BootstrapState.NEEDS_MIGRATION,
            reason=(
                f"Schema version {current} is below expected "
                f"{expected_version}. Pending migrations must be applied."
            ),
            recovery=f"{_CLI_PREFIX} migrate up --db {db_name}",
            current_version=current,
            expected_version=expected_version,
            db_path=db_path,
            db_name=db_name,
        )
    # current > expected_version
    return _fail(
        state=BootstrapState.CODE_TOO_OLD,
        reason=(
            f"Schema version {current} exceeds expected "
            f"{expected_version}. Code appears older than the database; "
            f"manual investigation required."
        ),
        recovery=None,
        current_version=current,
        expected_version=expected_version,
        db_path=db_path,
        db_name=db_name,
    )


# The states whose recovery ``check`` gives as ``migrate up``: right for an
# unmarked (lane, test) store, refused for a store under a productive marker.
MIGRATE_UP_STATES = frozenset({BootstrapState.DB_MISSING, BootstrapState.DB_EMPTY,
                               BootstrapState.NEEDS_MIGRATION})


def productive_recovery_command(state: str, db_name: str, *, recovery_arm: bool) -> str | None:
    """The shared productive instruction (``state_root``) in place of ``migrate
    up`` for a store under a productive marker; ``None`` for any other state.

    Outdated: only a release migrates it. Missing or empty: a migration never
    creates a productive store; a lost one comes back by recovery
    (``recover``, or ``restore`` of a named snapshot for a role without a
    recovery arm), a new role only by a release.
    """
    if state == BootstrapState.NEEDS_MIGRATION:
        return PRODUCTIVE_RELEASE_INSTRUCTION
    if state in (BootstrapState.DB_MISSING, BootstrapState.DB_EMPTY):
        return productive_missing_command(db_name, recovery_arm=recovery_arm)
    return None


def _fail(
    *,
    state: BootstrapState,
    reason: str,
    recovery: str | None,
    current_version: int | None,
    expected_version: int,
    db_path: Path,
    db_name: str,
) -> BootstrapResult:
    return BootstrapResult(
        ok=False,
        state=state,
        reason=reason,
        recovery_command=recovery,
        current_version=current_version,
        expected_version=expected_version,
        db_path=db_path,
        db_name=db_name,
    )
