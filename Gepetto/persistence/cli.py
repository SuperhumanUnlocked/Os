# ---
# Header_Standard: "V1.4"
# Title: "Persistence CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/cli.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "CLI entry point: python -m Gepetto.persistence (status, migrate, adopt, seed)."
# DocID: "a1b2c3d4e5f67890123456789abc0005"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Persistence CLI — ``python -m Gepetto.persistence <command> [options]``.

Subcommands (Concept §3.9):
  status                         Show schema version of known DBs vs. expected.
  migrate up --db <n>            Apply pending migrations. [--dry-run] [--target N]
  adopt --db <n> --as-version N  One-shot adoption with fingerprint check.
  seed --db <n>                  Apply seed files. Refuses on non-empty target.
                                 [--force]

Design decisions (Handoff §3.1):
  - DB registry is a small in-module dict of ``DbSpec`` dataclasses.
    Slice 0 carries one entry (``registry``); Slice 1 will add
    ``governance``. No YAML config for a two-entry table.
  - Paths resolved relative to ``Path(__file__).resolve()`` to the repo
    root, so the CLI works regardless of cwd.
  - Expected schema version is dynamic, computed via
    ``MigrationRunner.discover_migrations()``. Single source of truth
    is the migration files on disk; ``discover_migrations`` also
    validates contiguity, duplicate versions, and version >= 1, so
    the CLI never re-implements those checks.
  - ``seeds_dir`` is optional per DB (``Path | None``). The EC registry
    has no seeds in Slice 0; ``seed --db registry`` prints
    "seeds not configured" and exits 1.
  - ``main(argv=None, *, db_registry=None) -> int`` uses dependency
    injection: production gets the default registry, tests construct
    their own against ``tmp_path``. No monkey-patches, no global
    state leaks.
  - Exit codes: ``0`` success, ``1`` operational failure, ``2``
    argparse usage error. AP-9's PowerShell preflight keys on this
    contract.
  - Output is simple line-based, one block per DB, format:
    ``name | state | current=N | expected=N``, recovery command on
    failure only. No ASCII tables (whitespace alignment would be
    fragile against tests).
  - All command handlers catch the known operational errors
    (``MigrationError``, ``AdoptError`` and subclasses incl. ``.diff``,
    ``SeedError`` and subclasses, ``sqlite3.DatabaseError``) and emit
    a clean stderr message + exit 1. Genuine programming bugs still
    traceback.

AP-7 transition state (between AP-7 and AP-8 commits):
  ``_DEFAULT_DB_REGISTRY[registry].migrations_dir`` points at
  ``Gepetto/EC/registry/migrations/``. AP-7 creates the directory
  (``.gitkeep`` only); AP-8 fills it with ``001_initial_schema.sql``.
  Between AP-7 and AP-8, ``status --db registry`` reports
  ``registry | ERROR | No migrations configured ...``. This is
  correctly a development-state error (configuration incomplete),
  not a runtime DB-state error. ``TestEmptyMigrationsDir`` regression
  -guards the behavior for future empty-dir scenarios.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from Gepetto.persistence.adopt import (
    AdoptError,
    AdoptFingerprintError,
    adopt,
)
from Gepetto.persistence.bootstrap import check
from Gepetto.persistence.runner import MigrationError, MigrationRunner
from Gepetto.persistence.seed import SeedError, apply_seeds

# Repo root resolution: cli.py is at D:\Lab\Gepetto\persistence\cli.py;
# parents go persistence -> Gepetto -> D:\Lab (= repo root).
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


# ==========================================================================
# DB registry
# ==========================================================================


@dataclass(frozen=True)
class DbSpec:
    """Static description of one managed database.

    Attributes:
        name:           CLI identifier (``--db <name>``). Also used in
                        status output and recovery commands.
        db_path:        Absolute path to the SQLite file. The file
                        need not exist at CLI-build time; ``status``
                        reports ``DB_MISSING`` in that case.
        migrations_dir: Directory holding ``NNN_<desc>.sql`` migrations.
                        Must exist at CLI-build time (may be empty,
                        in which case ``status`` reports a
                        configuration error).
        seeds_dir:      Directory holding ``NNN_<desc>.sql`` seed files,
                        or ``None`` if the DB has no seeds.
    """

    name: str
    db_path: Path
    migrations_dir: Path
    seeds_dir: Path | None


_DEFAULT_DB_REGISTRY: dict[str, DbSpec] = {
    "registry": DbSpec(
        name="registry",
        db_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry"
            / "data" / "registry.db"
        ),
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry" / "migrations"
        ),
        seeds_dir=None,
    ),
    "governance": DbSpec(
        name="governance",
        db_path=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance"
            / "data" / "governance.db"
        ),
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance" / "migrations"
        ),
        seeds_dir=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance" / "seeds"
        ),
    ),
}


# Public re-exports for test-fixture and tooling consumers (BL-051 AP-1).
# Tests must not duplicate hardcoded ``expected_version`` literals — they
# read the value from this single source via ``DEFAULT_DB_REGISTRY[name]``
# combined with ``expected_version(spec)``. The underscore-prefixed
# originals remain in place to avoid touching this module's own call
# sites; the public names are thin aliases.
DEFAULT_DB_REGISTRY = _DEFAULT_DB_REGISTRY


# ==========================================================================
# Shared helpers
# ==========================================================================


def _expected_version(spec: DbSpec) -> int:
    """Return the highest migration version on disk for ``spec``.

    Reuses ``MigrationRunner.discover_migrations`` so that all the
    runner's validations (filename format, contiguity, duplicates,
    version >= 1) apply uniformly to CLI and to migration execution.

    Raises:
        MigrationError: ``migrations_dir`` is missing, empty, or
            contains a malformed filename. An empty directory is
            reported with a clean message — the intended signal for
            the AP-7 -> AP-8 transition state.
    """
    runner = MigrationRunner(spec.db_path, spec.migrations_dir)
    migrations = runner.discover_migrations()
    if not migrations:
        raise MigrationError(
            f"No migrations configured (migrations_dir is empty): "
            f"{spec.migrations_dir}"
        )
    return migrations[-1].version


# Public alias for test-fixture consumers (BL-051 AP-1). Same signature
# and semantics as the underscore original; introduced so tests can read
# the canonical schema version per DB without re-implementing or
# hardcoding it. Internal call sites in this module continue to use the
# underscore name.
expected_version = _expected_version


def _format_status_line(name: str, state: str, current: str, expected: str) -> str:
    """Render one status line in the canonical pipe-separated form."""
    return f"{name} | {state} | current={current} | expected={expected}"


# ==========================================================================
# Command: status
# ==========================================================================


def cmd_status(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Iterate configured DBs, print a status line each, exit 0 iff all OK."""
    if args.db is not None:
        specs = [db_registry[args.db]]
    else:
        specs = [db_registry[name] for name in sorted(db_registry)]

    all_ok = True
    for spec in specs:
        if not _status_one(spec):
            all_ok = False
    return 0 if all_ok else 1


def _status_one(spec: DbSpec) -> bool:
    """Print one status line for ``spec``. Return ``True`` iff OK."""
    # Phase 1: discover expected version. A missing or empty migrations
    # directory is a development-state error; report and continue.
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name} | ERROR | {e}")
        return False

    # Phase 2: bootstrap check. Corrupt DB files surface as
    # sqlite3.DatabaseError; treat as operational failure.
    try:
        result = check(
            spec.db_path,
            expected_version=expected,
            db_name=spec.name,
        )
    except sqlite3.DatabaseError as e:
        print(f"{spec.name} | ERROR | {e}")
        return False

    # Phase 3: render the line + optional recovery suggestion.
    current_str = (
        str(result.current_version)
        if result.current_version is not None
        else "-"
    )
    print(
        _format_status_line(
            spec.name,
            result.state.value,
            current_str,
            str(result.expected_version),
        )
    )
    if not result.ok and result.recovery_command:
        print(f"  recovery: {result.recovery_command}")
    return result.ok


# ==========================================================================
# Command: migrate up
# ==========================================================================


def cmd_migrate_up(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Apply pending migrations up to ``--target`` (or all if unset)."""
    spec = db_registry[args.db]
    runner = MigrationRunner(spec.db_path, spec.migrations_dir)

    try:
        applied = runner.migrate_up(target=args.target, dry_run=args.dry_run)
    except (MigrationError, sqlite3.DatabaseError) as e:
        print(f"{spec.name}: migration failed: {e}", file=sys.stderr)
        return 1

    label = "would apply" if args.dry_run else "applied"
    if applied:
        versions_str = ", ".join(f"{v:03d}" for v in applied)
        print(f"{spec.name}: {label} {versions_str}")
    else:
        print(f"{spec.name}: no pending migrations")
    return 0


# ==========================================================================
# Command: adopt
# ==========================================================================


def cmd_adopt(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Adopt an existing DB at ``--as-version``, verifying fingerprint."""
    spec = db_registry[args.db]

    try:
        result = adopt(
            spec.db_path,
            as_version=args.as_version,
            migrations_dir=spec.migrations_dir,
            db_name=spec.name,
        )
    except AdoptFingerprintError as e:
        # Fingerprint mismatch ships the unified diff to stderr so
        # operators see what drifted.
        print(f"{spec.name}: adoption failed: {e}", file=sys.stderr)
        if e.diff:
            print(e.diff, file=sys.stderr)
        return 1
    except AdoptError as e:
        print(f"{spec.name}: adoption failed: {e}", file=sys.stderr)
        return 1
    except (MigrationError, sqlite3.DatabaseError) as e:
        print(f"{spec.name}: adoption failed: {e}", file=sys.stderr)
        return 1

    print(
        f"{spec.name}: adopted at version {result.adopted_version} "
        f"({result.description})"
    )
    return 0


# ==========================================================================
# Command: seed
# ==========================================================================


def cmd_seed(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Apply seed files to a DB at the expected schema version."""
    spec = db_registry[args.db]

    if spec.seeds_dir is None:
        print(
            f"{spec.name}: seeds not configured (seeds_dir is None)",
            file=sys.stderr,
        )
        return 1

    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name}: seed failed: {e}", file=sys.stderr)
        return 1

    try:
        applied = apply_seeds(
            spec.db_path,
            seeds_dir=spec.seeds_dir,
            expected_version=expected,
            force=args.force,
            db_name=spec.name,
        )
    except (SeedError, sqlite3.DatabaseError) as e:
        # SeedVersionMismatchError and SeedNonEmptyError are SeedError
        # subclasses, covered by this single except.
        print(f"{spec.name}: seed failed: {e}", file=sys.stderr)
        return 1

    if applied:
        print(
            f"{spec.name}: applied {len(applied)} seed file(s): "
            f"{', '.join(applied)}"
        )
    else:
        print(f"{spec.name}: no seed files to apply")
    return 0


# ==========================================================================
# Argparse
# ==========================================================================


def _build_parser(db_registry: dict[str, DbSpec]) -> argparse.ArgumentParser:
    """Construct the argparse tree, with ``--db`` choices derived from the registry.

    Building the parser from ``db_registry`` (rather than from the
    default) lets tests inject a tmp-path registry and have argparse
    reject unknown ``--db`` values automatically.
    """
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.persistence",
        description=(
            "Gepetto persistence CLI: status, migrate, adopt, seed. "
            "Operates on system databases (Charter KR-18)."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    db_choices = sorted(db_registry.keys())

    # --- status -----------------------------------------------------------
    p_status = subparsers.add_parser(
        "status",
        help="Show schema version of known DBs vs. expected.",
        description=(
            "Report per-DB schema version and readiness. "
            "Exit 0 if all checked DBs are OK, 1 otherwise."
        ),
    )
    p_status.add_argument(
        "--db",
        choices=db_choices,
        default=None,
        help="Check a single DB (default: all configured DBs).",
    )

    # --- migrate ----------------------------------------------------------
    p_migrate = subparsers.add_parser(
        "migrate",
        help="Migration management.",
        description="Migration management subcommands.",
    )
    migrate_subs = p_migrate.add_subparsers(
        dest="migrate_command", required=True
    )

    p_up = migrate_subs.add_parser(
        "up",
        help="Apply pending migrations.",
        description=(
            "Apply all pending migrations up to the latest available "
            "version, or up to --target. With --dry-run, print the "
            "plan without applying anything."
        ),
    )
    p_up.add_argument("--db", choices=db_choices, required=True)
    p_up.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the plan without applying any migration.",
    )
    p_up.add_argument(
        "--target",
        type=int,
        default=None,
        metavar="N",
        help="Apply migrations up to (and including) version N.",
    )

    # --- adopt ------------------------------------------------------------
    p_adopt = subparsers.add_parser(
        "adopt",
        help="One-shot adoption of a pre-existing database.",
        description=(
            "Adopt a pre-existing database at a known schema version. "
            "Verifies the live schema against what migrations 1..N "
            "would produce (fingerprint check) before recording the "
            "adoption. Rejects if the DB is already under framework "
            "control."
        ),
    )
    p_adopt.add_argument("--db", choices=db_choices, required=True)
    p_adopt.add_argument(
        "--as-version",
        type=int,
        required=True,
        metavar="N",
        help="Schema version to mark the DB as.",
    )

    # --- seed -------------------------------------------------------------
    p_seed = subparsers.add_parser(
        "seed",
        help="Apply seed files to a DB at the expected schema version.",
        description=(
            "Apply ordered seed files to a DB that is already at the "
            "expected schema version. Refuses on non-empty domain "
            "tables unless --force is given; --force overrides ONLY "
            "the non-empty refusal."
        ),
    )
    p_seed.add_argument("--db", choices=db_choices, required=True)
    p_seed.add_argument(
        "--force",
        action="store_true",
        help="Override the non-empty-target refusal. Other safeguards remain.",
    )

    return parser


# ==========================================================================
# Entry point
# ==========================================================================


def main(
    argv: list[str] | None = None,
    *,
    db_registry: dict[str, DbSpec] | None = None,
) -> int:
    """CLI entry point.

    Args:
        argv:        Argument list (default: ``sys.argv[1:]``).
        db_registry: DB registry to operate on. Default is the
                     module-level ``_DEFAULT_DB_REGISTRY`` (production).
                     Tests inject a ``tmp_path``-based registry.

    Returns:
        Exit code: ``0`` success, ``1`` operational failure, ``2``
        argparse usage error.
    """
    if db_registry is None:
        db_registry = _DEFAULT_DB_REGISTRY

    parser = _build_parser(db_registry)
    args = parser.parse_args(argv)

    if args.command == "status":
        return cmd_status(args, db_registry)
    if args.command == "migrate":
        if args.migrate_command == "up":
            return cmd_migrate_up(args, db_registry)
        # Unreachable: migrate_subs is required=True.
        parser.error(f"unknown migrate subcommand: {args.migrate_command}")
    if args.command == "adopt":
        return cmd_adopt(args, db_registry)
    if args.command == "seed":
        return cmd_seed(args, db_registry)

    # Unreachable: subparsers is required=True.
    parser.print_help(sys.stderr)
    return 2
