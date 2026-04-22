# ---
# Header_Standard: "V1.4"
# Title: "Persistence Seed"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/seed.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Apply ordered seed files atomically to a DB at a known schema version."
# DocID: "a1b2c3d4e5f67890123456789abc0006"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Seed — apply ordered seed files to a DB at a known schema version.

Concept §3.5, §3.9: Seed files are plain ``.sql``, same format as
migrations (``NNN_<desc>.sql``). The ``NNN`` prefix is an **ordering**
convention, not a versioning scheme — seeds have no history and no
tracking table.

Defense (Concept §3.9 + AP-6 review):

  - Pre-check: DB file must exist.
  - Version check: DB must be at ``expected_version`` (``bootstrap.check``
    state ``OK``). Prevents applying a v1-schema seed to a v2 DB or vice
    versa.
  - Non-empty refusal: any non-framework table with rows triggers refusal.
    Framework tables explicitly excluded: ``sqlite_*`` (SQLite internals)
    and ``_schema_version`` (framework metadata). No blanket ``_*`` rule —
    other ``_``-prefixed tables ARE treated as domain data and count.
  - ``force=True`` overrides **only** the non-empty refusal. All other
    safeguards remain active. The seed SQL runs verbatim — no delete,
    no truncate, no replace semantics. If a seed ``INSERT`` collides
    with existing rows, it fails like any other constraint violation
    and the whole run is rolled back.

Atomicity:
  The entire set of ordered seeds runs inside a **single** transaction.
  If any statement in any file fails, the whole run is rolled back — the
  DB returns to its pre-seed state. Slice 0 has no seed history table,
  so all-or-nothing is the only honest semantic. (Concept §3.5 does not
  define incremental seed tracking.)

Format restrictions:
  Same as migrations. Transaction control (``BEGIN``, ``COMMIT``,
  ``ROLLBACK``, ``SAVEPOINT``, ``RELEASE``, ``END``) and ``CREATE
  TRIGGER`` are rejected before execution. Validation is delegated to
  the runner's helper so seeds and migrations share one rule set.

Slice 0 status:
  No real seed files exist or are exercised. The module is implemented
  and tested against synthetic seeds so Slice 1 can use it directly
  for the MK bootstrap-operator seed.

Design: ``workspace/BL-046_Slice0_Concept.md`` §3.5, §3.9.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from Gepetto.persistence.bootstrap import BootstrapState, check as _bootstrap_check
from Gepetto.persistence.runner import (
    _split_sql,
    _validate_migration_sql as _validate_sql,
)

logger = logging.getLogger(__name__)

# Same NNN_<desc>.sql convention as migrations. NNN is an ORDERING key,
# not a version number.
_SEED_FILENAME_PATTERN = re.compile(r"^(\d{3})_([A-Za-z0-9_]+)\.sql$")


class SeedError(RuntimeError):
    """Base for seed application failures."""


class SeedVersionMismatchError(SeedError):
    """DB is not at the ``expected_version`` required for seeding."""


class SeedNonEmptyError(SeedError):
    """Target DB has non-empty domain tables and ``force=False``."""


def apply_seeds(
    db_path: str | Path,
    *,
    seeds_dir: str | Path,
    expected_version: int,
    force: bool = False,
    db_name: str = "db",
) -> list[str]:
    """Apply all ordered seed files in ``seeds_dir`` to ``db_path`` atomically.

    Seed files are ``NNN_<desc>.sql``, applied in numeric order of NNN.
    All files run inside a single transaction — all seeds succeed
    together or the DB is rolled back to its pre-seed state.

    Args:
        db_path:          Target database. Must exist and be at
                          ``expected_version``.
        seeds_dir:        Directory containing ``NNN_<desc>.sql`` files.
        expected_version: Schema version the DB must be at. Required.
        force:            If ``True``, bypass the non-empty refusal only.
                          All other safeguards remain active.
        db_name:          CLI identifier for error messages.

    Returns:
        Filenames of applied seeds, in application order. Empty list if
        ``seeds_dir`` contains no ``.sql`` files.

    Raises:
        SeedError:                 DB missing, ``seeds_dir`` missing,
                                   malformed filename, duplicate order,
                                   SQL validation failure, or execution
                                   failure (all-or-nothing rollback).
        SeedVersionMismatchError:  DB is not at ``expected_version``.
        SeedNonEmptyError:         Non-empty domain tables and
                                   ``force=False``.
    """
    db_path = Path(db_path)
    seeds_dir = Path(seeds_dir)

    # Pre-check 1: DB must exist.
    if not db_path.exists():
        raise SeedError(
            f"Database file does not exist: {db_path}. "
            f"Cannot seed a non-existent DB."
        )

    # Pre-check 2: version must match.
    bs = _bootstrap_check(
        db_path, expected_version=expected_version, db_name=db_name
    )
    if bs.state is not BootstrapState.OK:
        raise SeedVersionMismatchError(
            f"Seeding {db_name!r} requires DB at schema version "
            f"{expected_version}. Bootstrap state is "
            f"{bs.state.value!r}: {bs.reason}"
        )

    # Pre-check 3: refusal on non-empty (unless force).
    if not force:
        nonempty = _find_nonempty_domain_tables(db_path)
        if nonempty:
            details = ", ".join(f"{t}({n} rows)" for t, n in nonempty)
            raise SeedNonEmptyError(
                f"Refusing to seed {db_name!r}: non-empty domain tables: "
                f"{details}. Pass force=True to override the non-empty "
                f"refusal. The seed SQL will run verbatim — no delete or "
                f"replace semantics."
            )

    # Discovery + application.
    seed_paths = _discover_seeds(seeds_dir)
    if not seed_paths:
        logger.info("No seed files found in %s; nothing to apply.", seeds_dir)
        return []

    _apply_all_atomically(db_path, seed_paths)
    return [p.name for p in seed_paths]


# ==========================================================================
# Discovery
# ==========================================================================


def _discover_seeds(seeds_dir: Path) -> list[Path]:
    """Return ``NNN_<desc>.sql`` files in ``seeds_dir`` in numeric order.

    Raises:
        SeedError: directory missing, malformed filename, order < 1, or
                   duplicate order number.
    """
    if not seeds_dir.exists():
        raise SeedError(f"Seeds directory not found: {seeds_dir}")
    if not seeds_dir.is_dir():
        raise SeedError(f"Seeds path is not a directory: {seeds_dir}")

    by_order: dict[int, Path] = {}
    for path in sorted(seeds_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() != ".sql":
            continue
        match = _SEED_FILENAME_PATTERN.match(path.name)
        if not match:
            raise SeedError(
                f"Malformed seed filename: {path.name!r} "
                f"(expected NNN_<desc>.sql)"
            )
        order = int(match.group(1))
        if order < 1:
            raise SeedError(
                f"Seed order must be >= 1: {path.name}"
            )
        if order in by_order:
            raise SeedError(
                f"Duplicate seed order {order}: "
                f"{by_order[order].name} vs. {path.name}"
            )
        by_order[order] = path
    return [by_order[n] for n in sorted(by_order)]


# ==========================================================================
# Non-empty detection
# ==========================================================================


def _find_nonempty_domain_tables(db_path: Path) -> list[tuple[str, int]]:
    """Return ``[(table_name, row_count), ...]`` for non-empty domain tables.

    Framework tables explicitly excluded: ``sqlite_*`` and
    ``_schema_version``. Other ``_``-prefixed tables (including legacy
    ``_schema_meta``) are treated as domain data and DO count.
    """
    with closing(sqlite3.connect(str(db_path))) as conn:
        all_names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table'"
            )
        ]
        domain_tables = [
            name
            for name in all_names
            if not name.startswith("sqlite_")
            and name != "_schema_version"
        ]
        result: list[tuple[str, int]] = []
        for name in domain_tables:
            # Quoted identifier is defensive; our filename pattern only
            # permits A-Za-z0-9_ in names, but domain table names come
            # from SQL and may in principle include reserved words.
            count = conn.execute(
                f'SELECT COUNT(*) FROM "{name}"'
            ).fetchone()[0]
            if count > 0:
                result.append((name, int(count)))
        return result


# ==========================================================================
# Atomic application
# ==========================================================================


def _apply_all_atomically(db_path: Path, seed_paths: list[Path]) -> None:
    """Validate and apply all seeds inside a single transaction.

    Reads and splits all files BEFORE opening the write connection so
    that parse / validation errors fail fast without ever issuing
    ``BEGIN`` against the live DB.
    """
    # 1. Read + split + validate every file up-front. Collect ordered
    #    (filename, statements) pairs for execution.
    plan: list[tuple[str, list[str]]] = []
    for path in seed_paths:
        sql = path.read_text(encoding="utf-8")
        statements = _split_sql(sql)
        try:
            _validate_sql(statements)
        except Exception as e:
            raise SeedError(
                f"Validation failed for seed {path.name!r}: {e}"
            ) from e
        plan.append((path.name, statements))

    # 2. Single transaction spanning all seeds.
    with closing(
        sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    ) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            conn.execute("BEGIN")
            for filename, statements in plan:
                for stmt in statements:
                    conn.execute(stmt)
                logger.info("Applied seed %s", filename)
            conn.execute("COMMIT")
        except Exception as e:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise SeedError(
                f"Seed run failed; all changes rolled back: {e}"
            ) from e
