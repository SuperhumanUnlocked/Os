"""
MigrationRunner — custom minimal migration runner (stdlib sqlite3 only).

Responsibilities:
  - Discover ``NNN_<desc>.sql`` files in a migrations directory.
  - Read current schema version from ``_schema_version``
    (``MAX(version)``; empty or missing = 0).
  - Apply pending migrations in numeric order, one transaction per migration.
  - Record each applied version with ``applied_at`` + ``description``.
  - Halt on error.

Non-responsibilities:
  - No down-migrations. Downgrade is manual from backup.
  - No branch revisions. Linear history only.
  - No cross-database orchestration.

Framework vs. domain split:
  ``_schema_version`` is framework metadata, created by the runner on first
  write. It is NOT part of any migration file. Migration files contain only
  domain schema.

Read/write split:
  ``current_version()`` and ``discover_migrations()`` are strictly read-only;
  they never create ``_schema_version`` and never create the DB file. This
  lets ``bootstrap`` reuse them without violating its read-only contract.

Productive stores (a path under a productive-state-root marker):
  ``migrate_up`` reads the pending work from a byte copy
  (``migration_admission.pending_from_copy``) before it opens the live store.
  No pending work is a no-op that opens nothing. Pending work needs a
  ``MigrationAuthority`` bound to this path and these versions (issued once per
  release build by ``authorize_build_migration``), re-checked right before the
  hook; without it the runner refuses with nothing created, written,
  snapshotted or folded. An absent marked store is never created by a
  migration; the one exception is a ``RecoveryAuthority`` building its own
  not-yet-existing replacement path. Unmarked stores are unchanged.

Migration format restrictions:
  - Plain DDL/DML only. No transaction control (``BEGIN``, ``COMMIT``,
    ``ROLLBACK``, ``SAVEPOINT``, ``RELEASE``, ``END``); the runner wraps
    each migration in a single transaction.
  - No ``CREATE TRIGGER``. The simple statement splitter does not understand
    trigger body ``BEGIN...END`` semantics.
  - Other constructs — line/block comments, multi-line statements, string
    literals containing semicolons — are handled correctly by
    ``sqlite3.complete_statement()``.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from os_organism.persistence._db import (
    connect_provision,
    connect_read,
    connect_write,
    remove_wal_sidecars,
    require_sqlite_floor,
)
from os_organism.persistence.migration_admission import (
    RECOVERY_NOT_QUALIFIED,
    RELEASE_INSTRUCTION,
    RELEASE_MIGRATION_REQUIRED,
    AdmissionRefused,
    MigrationAuthority,
    Pending,
    RecoveryAuthority,
    pending_from_copy,
)
from os_organism.persistence.state_root import (
    MarkedStoreMissing,
    admit_state_path,
    productive_marker,
)

logger = logging.getLogger(__name__)

# Filename: NNN_<description>.sql  (NNN = 3-digit version, >= 001)
_FILENAME_PATTERN = re.compile(r"^(\d{3})_([A-Za-z0-9_]+)\.sql$")

# Framework-owned metadata table. Single CREATE TABLE IF NOT EXISTS so that
# conn.execute() accepts it and it can run inside an open transaction.
_SCHEMA_VERSION_DDL = """\
CREATE TABLE IF NOT EXISTS _schema_version (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT    NOT NULL,
    description TEXT    NOT NULL
)"""

# Leading "fluff" at the start of a statement: whitespace, line comments
# (--), block comments (/* ... */). Used to find the first real keyword.
_LEADING_FLUFF = r"(?:\s+|--[^\n]*(?:\n|$)|/\*.*?\*/)*"

# Forbidden transaction-control statements. The runner owns transactions;
# migrations must not issue their own.
_TX_CONTROL_RE = re.compile(
    rf"^{_LEADING_FLUFF}"
    r"(BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE|END)\b",
    re.IGNORECASE | re.DOTALL,
)

# CREATE TRIGGER is rejected because trigger bodies use BEGIN...END, which
# the naive statement splitter cannot parse.
_CREATE_TRIGGER_RE = re.compile(
    rf"^{_LEADING_FLUFF}"
    r"CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TRIGGER\b",
    re.IGNORECASE | re.DOTALL,
)


class MigrationError(RuntimeError):
    """Raised when a migration operation fails."""


@dataclass(frozen=True)
class Migration:
    """A migration file; version/description parsed from the NNN_<desc>.sql name."""
    version: int
    description: str
    path: Path

    def read_sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _split_sql(script: str) -> list[str]:
    """Split a SQL script into complete statements.

    Uses ``sqlite3.complete_statement()`` to respect string literals,
    comments, and multi-line statements. Empty fragments are filtered out.
    """
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            stmt = buffer.strip()
            if stmt:
                statements.append(stmt)
            buffer = ""
    tail = buffer.strip()
    if tail:
        # Incomplete trailing content. Let SQLite raise a clear error.
        statements.append(tail)
    return statements


def _validate_sql(
    statements: list[str], *, kind: str = "Statement"
) -> None:
    """Reject constructs that break a single-transaction caller.

    Shared by ``_apply_one`` and ``seed._apply_all_atomically``: both wrap SQL
    in one explicit transaction and use the naive splitter, so both must reject
    transaction control (BEGIN/COMMIT/ROLLBACK/SAVEPOINT/RELEASE/END) and
    CREATE TRIGGER. ``kind`` names the statement noun in error messages. Raises
    MigrationError.
    """
    for idx, stmt in enumerate(statements, start=1):
        tx = _TX_CONTROL_RE.match(stmt)
        if tx:
            keyword = tx.group(1).upper()
            raise MigrationError(
                f"{kind} #{idx} uses forbidden transaction "
                f"control '{keyword}'. The caller manages transactions; "
                f"SQL files must contain plain DDL/DML only."
            )
        if _CREATE_TRIGGER_RE.match(stmt):
            raise MigrationError(
                f"{kind} #{idx} is a CREATE TRIGGER. "
                f"The simple statement splitter does not handle "
                f"trigger body BEGIN...END semantics."
            )


def select_versions(pending: Pending, target: int | None) -> tuple[int, ...]:
    """The pending versions up to ``target``, with ``pending_migrations``' rules.

    ``target <= current`` is a no-op; ``target`` above the highest migration
    raises ``MigrationError``. A store newer than the code has nothing pending.
    """
    if target is None:
        return pending.versions
    if target <= pending.version:
        return ()
    if target > pending.highest:
        raise MigrationError(
            f"Target version {target} exceeds highest available "
            f"migration ({pending.highest})."
        )
    return tuple(v for v in pending.versions if v <= target)


def format_versions(versions: tuple[int, ...] | list[int]) -> str:
    return ", ".join(f"{v:03d}" for v in versions)


class MigrationRunner:
    """Discovers and applies SQL migrations against a SQLite database.

    Usage:
        runner = MigrationRunner(db_path, migrations_dir)
        v = runner.current_version()                   # read-only
        plan = runner.migrate_up(dry_run=True)         # inspect, no write
        applied = runner.migrate_up()                  # apply all pending
        applied = runner.migrate_up(target=3)          # apply up to v3

    Raises ``MigrationError`` on invalid state or failed execution.
    """

    def __init__(
        self,
        db_path: str | Path,
        migrations_dir: str | Path,
        *,
        pre_migration_hook: Callable[[], None] | None = None,
        authority: MigrationAuthority | RecoveryAuthority | None = None,
    ):
        """``pre_migration_hook``: optional callable fired once inside
        ``migrate_up``, after pending migrations are confirmed and before any
        migration is applied. The runner stays free of backup infrastructure —
        it only knows there is a lifecycle point. If the hook raises, no
        migration runs. Not fired on dry-run or when nothing is pending.

        ``authority``: consulted only for a marked path (see the module
        docstring). A ``MigrationAuthority`` admits migrating this existing
        store through exactly its versions; a ``RecoveryAuthority`` admits
        building its own replacement path (``connect_provision``). Unmarked
        stores ignore it and are created and migrated as before.
        """
        self._db_path = Path(db_path)
        self._migrations_dir = Path(migrations_dir)
        self._pre_migration_hook = pre_migration_hook
        self._authority = authority
        self._provision = False

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def migrations_dir(self) -> Path:
        return self._migrations_dir

    # ------------------------------------------------------------------
    # Discovery (read-only)
    # ------------------------------------------------------------------

    def discover_migrations(self) -> list[Migration]:
        """Return all well-formed migrations in the directory, sorted ascending.

        Raises:
            MigrationError: missing directory, malformed filename, duplicate
                            version, or version < 1.
        """
        if not self._migrations_dir.exists():
            raise MigrationError(
                f"Migrations directory not found: {self._migrations_dir}"
            )
        if not self._migrations_dir.is_dir():
            raise MigrationError(
                f"Migrations path is not a directory: {self._migrations_dir}"
            )

        by_version: dict[int, Migration] = {}
        for path in sorted(self._migrations_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() != ".sql":
                continue
            match = _FILENAME_PATTERN.match(path.name)
            if not match:
                raise MigrationError(
                    f"Malformed migration filename: {path.name!r} "
                    f"(expected NNN_<desc>.sql)"
                )
            version = int(match.group(1))
            if version < 1:
                raise MigrationError(
                    f"Migration version must be >= 1: {path.name}"
                )
            if version in by_version:
                raise MigrationError(
                    f"Duplicate migration version {version}: "
                    f"{by_version[version].path.name} vs. {path.name}"
                )
            by_version[version] = Migration(
                version=version,
                description=match.group(2),
                path=path,
            )
        return [by_version[v] for v in sorted(by_version)]

    # ------------------------------------------------------------------
    # Version state (read-only)
    # ------------------------------------------------------------------

    def current_version(self) -> int:
        """Return current schema version.

        Returns 0 if:
          - the DB file does not exist,
          - the DB exists but ``_schema_version`` table is missing, or
          - ``_schema_version`` exists but is empty.

        Strictly read-only: does NOT create the DB file (the existence check
        precedes any sqlite3.connect call) and does NOT create
        ``_schema_version``.
        """
        if not self._db_path.exists():
            return 0
        # Read-only inspection; use the read helper so this method is
        # usable against pre-framework DBs that may not be FK-clean.
        with closing(connect_read(self._db_path)) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_schema "
                "WHERE type='table' AND name='_schema_version'"
            ).fetchone()
            if row is None:
                return 0
            row = conn.execute(
                "SELECT MAX(version) FROM _schema_version"
            ).fetchone()
            return int(row[0]) if row and row[0] is not None else 0

    def pending_migrations(
        self, target: int | None = None
    ) -> list[Migration]:
        """Return pending migrations up to ``target`` (or all if ``None``).

        Target semantics:
          - ``target is None``     -> apply everything pending.
          - ``target <= current``  -> idempotent no-op; returns ``[]``.
                                       (No down-migrations, but not an error.)
          - ``target >  highest``  -> ``MigrationError``.

        Raises:
            MigrationError: target exceeds highest available migration, or a
                            contiguity gap exists between ``current+1`` and
                            ``target``.
        """
        all_migrations = self.discover_migrations()
        current = self.current_version()

        if target is not None and target <= current:
            return []

        highest = all_migrations[-1].version if all_migrations else current
        effective_target = highest if target is None else target

        if effective_target > highest:
            raise MigrationError(
                f"Target version {effective_target} exceeds highest available "
                f"migration ({highest})."
            )

        pending = [
            m for m in all_migrations
            if current < m.version <= effective_target
        ]

        # Strict contiguity: versions current+1 .. effective_target must all
        # be present.
        expected = list(range(current + 1, effective_target + 1))
        actual = [m.version for m in pending]
        if expected != actual:
            missing = sorted(set(expected) - set(actual))
            raise MigrationError(
                f"Non-contiguous migration versions. "
                f"Expected {expected}, got {actual}. Missing: {missing}"
            )
        return pending

    # ------------------------------------------------------------------
    # Execution (write)
    # ------------------------------------------------------------------

    def migrate_up(
        self,
        target: int | None = None,
        dry_run: bool = False,
    ) -> list[int]:
        """Apply pending migrations up to ``target`` (or latest if ``None``).

        Each migration runs in its own transaction. On error the current
        migration is rolled back and no further migrations are applied.

        Args:
            target:  Highest version to apply. ``None`` = all pending.
            dry_run: If ``True``, return the plan without applying anything
                     and without creating the DB file.

        Returns:
            List of applied version numbers (or planned, if ``dry_run``).

        Raises:
            SQLiteVersionError: runtime SQLite is below the floor. Checked
                here as well as in the connection helpers so the failure names
                the migration path — the DDL that forces the floor
                (``ALTER TABLE ... DROP COLUMN``, governance 004/005) is
                applied from exactly this method, and the guard must fire
                before the pre-migration snapshot hook, not after.
        """
        require_sqlite_floor("MigrationRunner.migrate_up")

        # Classification only (no open): a marked store's pending work is read
        # from a copy, so nothing touches it before the admission decides.
        if productive_marker(self._db_path) is not None:
            return self._migrate_marked(target, dry_run)

        pending = self.pending_migrations(target=target)
        if dry_run or not pending:
            return [m.version for m in pending]

        # A marker placed since the classification: fail closed the same way.
        if admit_state_path(self._db_path) is not None:
            return self._migrate_marked(target, dry_run)
        return self._apply_pending(pending, marker=None, created=not self._db_path.exists())

    def _migrate_marked(self, target: int | None, dry_run: bool) -> list[int]:
        """``migrate_up`` for a path under a productive-state-root marker."""
        marker = admit_state_path(self._db_path)  # dev or foreign code refuses here
        authority = self._authority
        if isinstance(authority, RecoveryAuthority):
            if not authority.permits(self._db_path):
                raise AdmissionRefused(
                    RECOVERY_NOT_QUALIFIED, self._db_path,
                    "a recovery authority admits only its own absent replacement "
                    f"{authority.replacement}", marker=marker,
                )
            pending = self.pending_migrations(target=target)  # absent file: opens nothing
            if dry_run or not pending:
                return [m.version for m in pending]
            self._provision = True
            return self._apply_pending(pending, marker=marker, created=True)
        if not self._db_path.exists():
            raise MarkedStoreMissing(
                self._db_path, marker,
                "productive store does not exist; a migration never creates it "
                "(`python -m os_organism.persistence recover --db <name>`)",
            )
        versions = select_versions(
            pending_from_copy(self._db_path, self._migrations_dir), target,
        )
        if dry_run or not versions:
            return list(versions)
        if not isinstance(authority, MigrationAuthority) or not authority.covers(self._db_path, versions):
            raise AdmissionRefused(
                RELEASE_MIGRATION_REQUIRED, self._db_path,
                f"pending migrations {format_versions(versions)}; {RELEASE_INSTRUCTION}",
                marker=marker,
            )
        authority.recheck()
        by_version = {m.version: m for m in self.discover_migrations()}
        return self._apply_pending([by_version[v] for v in versions], marker=marker, created=False)

    def _apply_pending(self, pending: list[Migration], *, marker, created: bool) -> list[int]:
        """Hook, mkdir, then one transaction per migration (admission decided)."""
        # Pre-migration lifecycle hook: fired only for a real apply with
        # pending work, before any write. A raising hook aborts the migration
        # (fail-closed: no migration without a rollback point).
        if self._pre_migration_hook is not None:
            self._pre_migration_hook()

        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        applied: list[int] = []
        for migration in pending:
            try:
                self._apply_one(migration)
            except MigrationError:
                # A freshly provisioned productive file that no migration
                # reached would read as an existing, empty store next time.
                if marker is not None and created and not applied:
                    self._db_path.unlink(missing_ok=True)
                    remove_wal_sidecars(self._db_path)
                raise
            applied.append(migration.version)
            logger.info(
                "Applied migration %03d (%s)",
                migration.version, migration.description,
            )
        return applied

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _apply_one(self, migration: Migration) -> None:
        """Execute one migration atomically.

        Splits the file into individual statements, validates them against
        the migration format restrictions, then runs version-table ensure +
        all statements + version INSERT inside a single transaction. If any
        step fails, ROLLBACK reverts ALL of the above — including creation
        of ``_schema_version`` on the very first migration against a fresh
        DB.
        """
        statements = _split_sql(migration.read_sql())
        _validate_sql(statements, kind="Migration statement")
        with closing(self._connect()) as conn:
            try:
                conn.execute("BEGIN")
                self._ensure_version_table(conn)
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO _schema_version "
                    "(version, applied_at, description) VALUES (?, ?, ?)",
                    (migration.version, _now_iso(), migration.description),
                )
                conn.execute("COMMIT")
            except Exception as e:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise MigrationError(
                    f"Migration {migration.version:03d} "
                    f"({migration.description}) failed: {e}"
                ) from e

    def _connect(self) -> sqlite3.Connection:
        """Open a write connection via the shared helper.

        Autocommit mode (so ``_apply_one`` can control
        ``BEGIN``/``COMMIT``/``ROLLBACK`` explicitly) with FK
        enforcement ON. See ``os_organism.persistence._db.connect_write``; only a
        recovery rebuild of its own replacement path uses ``connect_provision``
        (same profile, creates).
        """
        if self._provision:
            return connect_provision(self._db_path)
        return connect_write(self._db_path)

    @staticmethod
    def _ensure_version_table(conn: sqlite3.Connection) -> None:
        """Create ``_schema_version`` if missing. Framework metadata.

        Single ``CREATE TABLE IF NOT EXISTS`` executed via ``conn.execute()``
        (not ``executescript``) so it participates in the caller's open
        transaction. On ROLLBACK the table creation is reverted — no
        empty-metatable leftover from a failed first migration.
        """
        conn.execute(_SCHEMA_VERSION_DDL)
