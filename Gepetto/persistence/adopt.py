"""
Adopt — bring a pre-existing database under framework control.

Two-layer defense:

  1. Refusal layer
     Reject if ``_schema_version`` already exists and is non-empty.
     Prevents double adoption and prevents accidental adoption of a
     DB that the framework is already tracking.

  2. Fingerprint layer
     Construct the *expected* schema by applying migrations 1..as_version
     to a throwaway temporary database via ``MigrationRunner``. Dump
     the domain schema (tables and indexes, excluding any framework or
     SQLite-internal tables) from both the expected and the live DB.
     Normalize whitespace and trailing semicolons. Reject with a diff
     on any mismatch.

On success: insert exactly one row into ``_schema_version``
(``version=as_version``, ``applied_at=now``, ``description=<migration
description>``). No other tables are touched. No data is moved,
reconstructed, seeded, or transformed.
"""
from __future__ import annotations

import difflib
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.persistence._db import connect_read, connect_write
from Gepetto.persistence.runner import (
    _SCHEMA_VERSION_DDL,
    Migration,
    MigrationRunner,
)
from Gepetto.persistence.state_root import productive_marker


class AdoptError(RuntimeError):
    """Base for adoption failures."""


class AdoptAlreadyError(AdoptError):
    """The target DB already carries a populated ``_schema_version`` table."""


class AdoptFingerprintError(AdoptError):
    """The live schema does not match the expected schema for ``as_version``.

    Attributes:
        diff: Unified diff between expected and actual domain schema.
    """

    def __init__(self, message: str, diff: str):
        super().__init__(message)
        self.diff = diff


@dataclass(frozen=True)
class AdoptResult:
    """Outcome of a successful adoption."""
    db_path: Path
    adopted_version: int
    description: str


def adopt(
    db_path: str | Path,
    *,
    as_version: int,
    migrations_dir: str | Path,
    db_name: str = "db",
) -> AdoptResult:
    """Bring an existing database under framework control at a known version.

    Args:
        db_path:        Path to the live SQLite database. Must exist.
        as_version:     Schema version to mark the DB as. A migration file
                        matching this version must exist in
                        ``migrations_dir``.
        migrations_dir: Directory containing ``NNN_<desc>.sql`` files.
        db_name:        CLI identifier used in error messages.

    Returns:
        ``AdoptResult`` describing the operation.

    Raises:
        AdoptError:             DB missing or target version has no
                                migration file.
        AdoptAlreadyError:      ``_schema_version`` already has rows.
        AdoptFingerprintError:  domain schema of the live DB does not
                                match what migrations 1..as_version
                                would produce.
    """
    db_path = Path(db_path)
    migrations_dir = Path(migrations_dir)

    # Adoption cannot create a DB — must pre-exist.
    if not db_path.exists():
        if productive_marker(db_path) is not None:
            # A migration never creates a productive store: it is recovered.
            advice = (
                f"A missing productive store is never created by a migration; "
                f"recover it: `python -m Gepetto.persistence recover --db {db_name}` "
                f"(a role without a recovery arm: `python -m Gepetto.persistence "
                f"restore --db {db_name} --snapshot <path>`)."
            )
        else:
            advice = (
                f"Run `python -m Gepetto.persistence migrate up --db {db_name}` "
                f"to create a fresh DB instead."
            )
        raise AdoptError(
            f"Database file does not exist: {db_path}. "
            f"Adoption requires a pre-existing database. {advice}"
        )

    runner = MigrationRunner(db_path, migrations_dir)
    available = runner.discover_migrations()
    target = _find_migration(available, as_version, db_name)

    _refuse_if_already_adopted(db_path, db_name)

    _verify_fingerprint(db_path, migrations_dir, as_version, db_name)

    _record_adoption(db_path, target)

    return AdoptResult(
        db_path=db_path,
        adopted_version=as_version,
        description=target.description,
    )


def _find_migration(
    available: list[Migration], as_version: int, db_name: str
) -> Migration:
    """Return the migration matching ``as_version`` or raise ``AdoptError``."""
    for m in available:
        if m.version == as_version:
            return m
    versions = [m.version for m in available]
    raise AdoptError(
        f"No migration found for version {as_version} in migrations_dir "
        f"(db_name={db_name!r}). Available versions: {versions}"
    )


def _refuse_if_already_adopted(db_path: Path, db_name: str) -> None:
    """Refuse adoption if ``_schema_version`` exists and is non-empty."""
    with closing(connect_read(db_path)) as conn:
        row = conn.execute(
            "SELECT 1 FROM sqlite_schema "
            "WHERE type='table' AND name='_schema_version'"
        ).fetchone()
        if row is None:
            return
        count = conn.execute(
            "SELECT COUNT(*) FROM _schema_version"
        ).fetchone()[0]
        if count > 0:
            current = conn.execute(
                "SELECT MAX(version) FROM _schema_version"
            ).fetchone()[0]
            raise AdoptAlreadyError(
                f"Database {db_name!r} at {db_path} is already under "
                f"framework control (current version={current}, "
                f"{count} rows in _schema_version). Adoption is a one-shot "
                f"operation and will not overwrite existing state."
            )


def _verify_fingerprint(
    db_path: Path,
    migrations_dir: Path,
    as_version: int,
    db_name: str,
) -> None:
    """Compare the live DB's domain schema against the expected schema.

    Raises ``AdoptFingerprintError`` with a unified diff on mismatch.
    """
    expected = _compute_expected_schema(migrations_dir, as_version)
    actual = _dump_domain_schema(db_path)

    exp_norm = [_normalize_sql(s) for s in expected]
    act_norm = [_normalize_sql(s) for s in actual]

    if exp_norm == act_norm:
        return

    diff = _render_diff(expected, actual)
    raise AdoptFingerprintError(
        f"Domain schema of {db_name!r} at {db_path} does not match the "
        f"expected schema for version {as_version}. The database may have "
        f"been modified outside the migration framework. See .diff for "
        f"details.",
        diff=diff,
    )


def _record_adoption(db_path: Path, migration: Migration) -> None:
    """Insert the adoption marker row into ``_schema_version``, atomically.

    ``CREATE TABLE IF NOT EXISTS`` and the INSERT run inside a single
    explicit transaction. If the INSERT fails (e.g. a primary-key
    collision from a race), the framework-metadata table creation is
    rolled back with it — no empty ``_schema_version`` table is left
    behind. Mirrors the atomicity pattern of ``runner._apply_one``.
    """
    with closing(connect_write(db_path)) as conn:
        try:
            conn.execute("BEGIN")
            conn.execute(_SCHEMA_VERSION_DDL)
            conn.execute(
                "INSERT INTO _schema_version "
                "(version, applied_at, description) VALUES (?, ?, ?)",
                (migration.version, _now_iso(), migration.description),
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise


def _dump_domain_schema(db_path: Path) -> list[str]:
    """Return the list of CREATE statements for domain tables and indexes.

    Excludes:
      - SQLite internals (names starting with ``sqlite_``)
      - Framework-managed / legacy metadata (names starting with ``_``)

    The result is ordered deterministically by (type, name).
    """
    with closing(connect_read(db_path)) as conn:
        rows = conn.execute(
            "SELECT type, name, sql FROM sqlite_schema "
            "WHERE sql IS NOT NULL "
            "ORDER BY type, name"
        ).fetchall()
    return [
        sql
        for (typ, name, sql) in rows
        if not name.startswith("sqlite_") and not name.startswith("_")
    ]


def _compute_expected_schema(
    migrations_dir: Path, as_version: int
) -> list[str]:
    """Return the domain schema that migrations 1..as_version would produce.

    Internally creates a temp SQLite DB, runs the migrations against it
    via ``MigrationRunner``, dumps the domain schema, then cleans up.
    """
    tmp_root = tempfile.mkdtemp(prefix="gepetto_adopt_")
    try:
        expected_db = Path(tmp_root) / "expected.db"
        runner = MigrationRunner(expected_db, migrations_dir)
        runner.migrate_up(target=as_version)
        return _dump_domain_schema(expected_db)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _normalize_sql(sql: str) -> str:
    """Canonical form for fingerprint comparison.

    - Collapses runs of whitespace to a single space.
    - Strips leading/trailing whitespace and trailing semicolons.
    - Removes whitespace adjacent to structural punctuation ``(``, ``)``,
      and ``,`` so that multi-line and single-line DDL compare equal.

    Preserves identifier case and quoting (SQLite stores SQL verbatim;
    for migration files extracted verbatim from source, no deeper
    canonicalization is needed).

    Caveat: the punctuation-adjacency rule does not distinguish
    whitespace outside string literals from whitespace inside them.
    Migration DDL should not contain semantically significant whitespace
    or punctuation characters inside string literals.
    """
    s = re.sub(r"\s+", " ", sql).strip()
    s = s.rstrip(";").strip()
    s = re.sub(r"\s*([(),])\s*", r"\1", s)
    return s


def _render_diff(expected: list[str], actual: list[str]) -> str:
    exp_text = "\n".join(expected) + "\n"
    act_text = "\n".join(actual) + "\n"
    return "".join(
        difflib.unified_diff(
            exp_text.splitlines(keepends=True),
            act_text.splitlines(keepends=True),
            fromfile="expected",
            tofile="actual",
            n=3,
        )
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
