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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "CLI entry point: python -m Gepetto.persistence (status, migrate, adopt, seed, stamp, resilience-policy-check, export-baseline, recover, preflight, snapshot)."
# DocID: "a1b2c3d4e5f67890123456789abc0005"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Persistence CLI — ``python -m Gepetto.persistence <command> [options]``.

Subcommands:
  status                         Show schema version of known DBs vs. expected.
  migrate up --db <n>            Apply pending migrations. [--dry-run] [--target N]
  adopt --db <n> --as-version N  One-shot adoption with fingerprint check.
  seed --db <n>                  Apply seed files. Refuses on non-empty target.
                                 [--force]
  stamp                          Stamp DB identity (db_role + schema_owner).
  resilience-policy-check        Load + validate the MK resilience policy.
  export-baseline --db <n>       Export the curated seedable-public baseline.
  recover --db <n>               Classify a DB and attempt bounded recovery.
                                 [--dry-run] [--reset-breaker]
  preflight                      Boot automat: classify + recover ALL DBs,
                                 aggregated. Refuses on policy fallback
                                 (exit 3); never resets the breaker.
                                 [--dry-run]
  snapshot --db <n>              Write a verified current-version snapshot
                                 (steady-state restore point). Refuses unless
                                 the DB is healthy + at the expected version.

Design decisions:
  - DB registry is a small in-module dict of ``DbSpec`` dataclasses.
    Three entries (``registry``, ``governance``, ``access``); no YAML
    config for a short table.
  - Paths resolved relative to ``Path(__file__).resolve()`` to the repo
    root, so the CLI works regardless of cwd.
  - Expected schema version is dynamic, computed via
    ``MigrationRunner.discover_migrations()``. Single source of truth
    is the migration files on disk; ``discover_migrations`` also
    validates contiguity, duplicate versions, and version >= 1, so
    the CLI never re-implements those checks.
  - ``seeds_dir`` is optional per DB (``Path | None``). DBs without
    seeds print "seeds not configured" and exit 1 on ``seed --db``.
  - ``main(argv=None, *, db_registry=None) -> int`` uses dependency
    injection: production gets the default registry, tests construct
    their own against ``tmp_path``. No monkey-patches, no global
    state leaks.
  - Exit codes: ``0`` success, ``1`` operational failure, ``2``
    argparse usage error, ``3`` resilience-policy-check fallback
    engaged (policy file missing/invalid; safe fail-closed default in
    use). The startup PowerShell preflight keys on this contract.
  - Output is simple line-based, one block per DB, format:
    ``name | state | current=N | expected=N``, recovery command on
    failure only. No ASCII tables (whitespace alignment would be
    fragile against tests).
  - All command handlers catch the known operational errors
    (``MigrationError``, ``AdoptError`` and subclasses incl. ``.diff``,
    ``SeedError`` and subclasses, ``sqlite3.DatabaseError``) and emit
    a clean stderr message + exit 1. Genuine programming bugs still
    traceback.

Empty migrations directory:
  ``_expected_version`` reports a clean ``MigrationError`` (not a
  crash) when ``migrations_dir`` is empty. ``status`` renders this as
  ``<name> | ERROR | No migrations configured ...``. This is a
  development-state error (configuration incomplete), not a runtime
  DB-state error. ``TestEmptyMigrationsDir`` regression-guards the
  behavior for synthetic DbSpecs with empty migration directories.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from Gepetto.persistence.adopt import (
    AdoptError,
    AdoptFingerprintError,
    adopt,
)
from Gepetto.persistence.baseline import export_baseline
from Gepetto.persistence.classification import (
    ClassificationError,
    ManifestParseError,
    load_manifest,
)
from Gepetto.persistence.identity import (
    IdentityError,
    IdentityStampRefused,
    stamp_identity,
)
from Gepetto.persistence.runner import MigrationError, MigrationRunner
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify
from Gepetto.persistence.resilience_policy import (
    ResiliencePolicy,
    load_resilience_policy,
)
from Gepetto.persistence.seed import SeedError, apply_seeds
from Gepetto.persistence.seed_validation import ExportGateFault, validate_export
from Gepetto.persistence.recovery import (
    RecoveryCapability,
    RecoveryContext,
    RecoveryResult,
    SeedRestore,
    SeedRestoreOutcome,
    plan_recovery,
    recover_database,
)
from Gepetto.persistence.snapshot import SnapshotError, snapshot_database
from Gepetto.persistence.snapshot_producer import (
    produce_auto_snapshot,
    produce_validated_snapshot,
)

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
        db_role:        Authoritative role this DB carries in its identity
                        stamp (e.g. ``"registry"``). BL-054 L0.
        schema_owner:   Owning domain in the identity stamp (``"MK"``,
                        ``"EC"``). BL-054 L0.
        manifest_path:  Owner classification manifest path, or ``None`` if
                        the DB has no baseline yet. BL-054 AP-1c.
        baseline_path:  Git-tracked baseline seed output path, or ``None``.
    """

    name: str
    db_path: Path
    migrations_dir: Path
    seeds_dir: Path | None
    db_role: str
    schema_owner: str
    manifest_path: Path | None = None
    baseline_path: Path | None = None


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
        db_role="registry",
        schema_owner="EC",
        manifest_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry"
            / "classification_manifest.yaml"
        ),
        baseline_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry" / "seeds"
            / "registry_baseline.json"
        ),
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
        db_role="governance",
        schema_owner="MK",
        manifest_path=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance"
            / "classification_manifest.yaml"
        ),
        baseline_path=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance" / "seeds"
            / "governance_baseline.json"
        ),
    ),
    "access": DbSpec(
        name="access",
        db_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "file_service"
            / "data" / "access.db"
        ),
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "EC" / "file_service" / "migrations"
        ),
        seeds_dir=None,
        db_role="access",
        schema_owner="EC",
    ),
}


# Public re-exports for test-fixture and tooling consumers.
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
            reported with a clean message.
    """
    runner = MigrationRunner(spec.db_path, spec.migrations_dir)
    migrations = runner.discover_migrations()
    if not migrations:
        raise MigrationError(
            f"No migrations configured (migrations_dir is empty): "
            f"{spec.migrations_dir}"
        )
    return migrations[-1].version


# Public alias for test-fixture consumers. Same signature and semantics
# as the underscore original; introduced so tests can read the canonical
# schema version per DB without re-implementing or hardcoding it.
# Internal call sites in this module continue to use the underscore name.
expected_version = _expected_version


def make_auto_snapshot_hook(role: str, db_path: Path) -> Callable[[str], None]:
    """Build a best-effort ``tag="auto"`` curation snapshot hook for ``role``'s
    DB at ``db_path``, bound to that role's production schema version + L0
    identity. Returns a ``Callable[[str], None]`` a write-facade calls
    post-success with the operation name (e.g. ``"add_instance"``).

    Spec resolution lives here at the composition site so the EC/MK domain
    facades never import ``persistence.cli`` — they only receive the hook. The
    hook is a no-op when the role has no migrations configured.

    Watchpoint: if ``DEFAULT_DB_REGISTRY`` gets consumed widely outside the
    CLIs, move it to a neutral ``persistence`` module rather than importing the
    CLI from a domain layer.
    """
    db_path = Path(db_path)
    spec = _DEFAULT_DB_REGISTRY[role]
    try:
        expected = _expected_version(spec)
    except MigrationError:
        return lambda operation: None

    def _hook(operation: str) -> None:
        produce_auto_snapshot(
            db_path=db_path,
            expected_version=expected,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            db_name=spec.name,
            reason=operation,
        )

    return _hook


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
    """Print one status line for ``spec``. Return ``True`` iff OK.

    Phase 1 (expected version) stays here; the integrity classification —
    corruption, schema drift, identity, and the policy severity grade — lives in
    startup_integrity.classify so AP-6 service-boot can reuse the same path.
    """
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name} | ERROR | {e}")
        return False

    result = classify(
        spec.db_path,
        expected_version=expected,
        db_role=spec.db_role,
        schema_owner=spec.schema_owner,
        policy=load_resilience_policy().policy,
        db_name=spec.name,
    )

    label = result.raw_state or result.failure_class or result.setup_state
    current_str = (
        str(result.current_version)
        if result.current_version is not None
        else "-"
    )
    print(
        _format_status_line(
            spec.name, label, current_str, str(result.expected_version)
        )
    )
    if result.category is IntegrityCategory.INTEGRITY_FAULT:
        print(
            f"  failure_class: {result.failure_class} "
            f"| boot: {result.rule.boot.value}"
        )
        if result.detail:
            print(f"  detail: {result.detail}")
    if result.recovery_command:
        print(f"  recovery: {result.recovery_command}")

    return result.category is IntegrityCategory.OK


# ==========================================================================
# Command: migrate up
# ==========================================================================


def cmd_migrate_up(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Apply pending migrations up to ``--target`` (or all if unset).

    Before the first migration is applied, a verified pre-migration snapshot
    of the existing DB is taken (BL-054 AP-3); a snapshot failure aborts the
    migration. Dry-runs and fresh DBs take no snapshot.
    """
    spec = db_registry[args.db]
    snapshot_dir = spec.db_path.parent / "snapshots"

    def _pre_migration_snapshot() -> None:
        snap = snapshot_database(
            spec.db_path,
            snapshot_dir,
            tag="pre_migration",
            schema_version=runner.current_version(),
        )
        if snap is not None:
            print(f"{spec.name}: pre-migration snapshot -> {snap}")

    runner = MigrationRunner(
        spec.db_path,
        spec.migrations_dir,
        pre_migration_hook=_pre_migration_snapshot,
    )

    try:
        applied = runner.migrate_up(target=args.target, dry_run=args.dry_run)
    except SnapshotError as e:
        print(
            f"{spec.name}: pre-migration snapshot failed, migration aborted: {e}",
            file=sys.stderr,
        )
        return 1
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

    # BL-054 L0: stamp identity at the adoption moment (created_from=adopt).
    # Idempotent for the same identity; a refusal here means the freshly
    # adopted DB already carries a conflicting role — surface it as failure.
    try:
        stamp_identity(
            spec.db_path,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            created_from="adopt",
        )
    except (IdentityError, sqlite3.DatabaseError) as e:
        print(
            f"{spec.name}: adopted but identity stamp failed: {e}",
            file=sys.stderr,
        )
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
# Command: stamp
# ==========================================================================


def cmd_stamp(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Stamp DB identity (db_role + schema_owner) into known-good DBs.

    One-shot operator action for the existing live DBs. Idempotent for an
    identical identity; refuses to overwrite a differing stamp (a swapped /
    wrong-role DB). ``--db`` stamps one DB; default stamps all configured.
    Exit 0 iff every targeted DB stamped (or was already identically
    stamped), 1 otherwise.
    """
    if args.db is not None:
        specs = [db_registry[args.db]]
    else:
        specs = [db_registry[name] for name in sorted(db_registry)]

    all_ok = True
    for spec in specs:
        if not _stamp_one(spec):
            all_ok = False
    return 0 if all_ok else 1


def _stamp_one(spec: DbSpec) -> bool:
    """Stamp one DB. Return ``True`` on success or idempotent no-op."""
    try:
        stamp_identity(
            spec.db_path,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            created_from="manual",
        )
    except IdentityStampRefused as e:
        print(f"{spec.name} | REFUSED | {e}", file=sys.stderr)
        return False
    except (IdentityError, sqlite3.DatabaseError) as e:
        print(f"{spec.name} | ERROR | {e}", file=sys.stderr)
        return False
    print(
        f"{spec.name} | stamped | "
        f"role={spec.db_role} owner={spec.schema_owner}"
    )
    return True


# ==========================================================================
# Command: resilience-policy-check
# ==========================================================================


def cmd_resilience_policy_check(args: argparse.Namespace) -> int:
    """Load + validate the MK resilience policy; report source and faults.

    Reads the policy directly from the MK file (pre-M2) — the same path
    persistence will use at boot. Exit 0 if the file loaded and validated;
    exit 3 if the hardcoded fail-closed fallback engaged (safe, but not
    green).
    """
    path = Path(args.policy_path) if args.policy_path else None
    result = load_resilience_policy(path)

    fallback = result.source == "fallback"
    version = (
        "builtin-safe-default" if fallback
        else str(result.policy.policy_version)
    )
    print("policy: resilience")
    print(f"source: {result.source}")
    print(f"path: {result.path}")
    print(f"version: {version}")
    print(f"fallback: {str(fallback).lower()}")
    if result.faults:
        print("faults:")
        for fault in result.faults:
            print(f"- {fault.value}")
    else:
        print("faults: 0")

    return 3 if fallback else 0


# ==========================================================================
# Command: export-baseline
# ==========================================================================


def cmd_export_baseline(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Export a DB's curated seedable-public baseline to its git seed file.

    Manifest-validated, then gated by the structural validate-before-overwrite
    checks (integrity / internal FK / schema version / min-row-shrink) so a
    broken or shrunk DB cannot overwrite a good seed. Exit 0 on success; 1 if
    no manifest is configured, the manifest is malformed, the classification
    engine rejects it, or the export gate blocks (min-row-shrink is overridable
    via --force-min-row-shrink; structural faults are not).
    """
    spec = db_registry[args.db]
    if spec.manifest_path is None or spec.baseline_path is None:
        print(
            f"{spec.name}: no baseline manifest configured for this DB",
            file=sys.stderr,
        )
        return 1

    policy = load_resilience_policy().policy
    try:
        manifest = load_manifest(spec.manifest_path)
        data = export_baseline(
            spec.db_path,
            manifest,
            policy,
            classes=frozenset({"seedable-public"}),
        )
    except ManifestParseError as e:
        print(f"{spec.name}: invalid manifest: {e}", file=sys.stderr)
        return 1
    except ClassificationError as e:
        print(f"{spec.name}: {e.code.value}: {e}", file=sys.stderr)
        return 1

    # Validate-before-overwrite: never let a broken or massively shrunk DB
    # overwrite the committed seed (seed-poisoning). Structural floor only;
    # the min-row guard compares the *exported data* against the last seed.
    # Cross-DB / owner-semantic invariants are AP-5/6 and re-hook here later.
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name}: {e}", file=sys.stderr)
        return 1

    last_seed = None
    if spec.baseline_path.exists():
        try:
            last_seed = json.loads(
                spec.baseline_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as e:
            print(
                f"{spec.name}: cannot read existing seed for validation: {e}",
                file=sys.stderr,
            )
            return 1

    allow_shrink = getattr(args, "force_min_row_shrink", False)
    faults = validate_export(
        spec.db_path,
        data,
        last_seed,
        expected_version=expected,
        min_row_fraction=policy.validation.min_row_fraction_default,
    )
    # --force-min-row-shrink clears ONLY the min-row fault; physical /
    # structural faults stay blocking regardless of the flag.
    blocking = [f for f in faults if not (f.forceable and allow_shrink)]
    if blocking:
        for f in blocking:
            print(
                f"{spec.name}: export blocked [{f.code.value}]: {f.detail}",
                file=sys.stderr,
            )
        if any(
            f.code is ExportGateFault.MIN_ROW_SHRINK and not allow_shrink
            for f in blocking
        ):
            print(
                "  override the min-row guard with --force-min-row-shrink",
                file=sys.stderr,
            )
        return 1

    spec.baseline_path.parent.mkdir(parents=True, exist_ok=True)
    spec.baseline_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    n_tables = len(data["tables"])
    n_rows = sum(len(t["rows"]) for t in data["tables"].values())
    print(
        f"{spec.name}: baseline exported -> {spec.baseline_path} "
        f"({n_tables} table(s), {n_rows} row(s); structural gate only \u2014 "
        f"cross-DB/owner invariants not validated)"
    )
    return 0


def _registry_seed_restore(baseline_path: Path) -> SeedRestore:
    """Bind the EC registry baseline import as a persistence SeedRestore callback.

    Lazy EC import: keeps the persistence CLI import-light and EC-free until a
    registry recovery actually needs the seed arm. recovery.py itself never
    imports EC \u2014 this CLI layer is the only seam between the two.
    """
    from Gepetto.EC.registry.cli import restore_baseline_into

    def _restore(db_path: Path) -> SeedRestoreOutcome:
        res = restore_baseline_into(db_path, baseline_path)
        return SeedRestoreOutcome(ok=res.ok, detail=res.detail)

    return _restore


def _recovery_context(spec: DbSpec, expected: int) -> RecoveryContext:
    """Resolve a DbSpec into a RecoveryContext with its v1 capability arms.

    The capability matrix (BL-054 v1) is keyed on the authoritative ``db_role``,
    not the CLI name, and defaults fail-closed (no arms) for any unknown role:
      registry   -> snapshot + seed   (EC baseline callback, if baseline_path)
      governance -> snapshot only      (no seed in v1; awaits BL-062)
      access /…  -> neither            (identity stamp only -> fail-closed)
    The snapshot directory is the ``snapshots`` sibling of the DB file.
    """
    snapshot_dir = spec.db_path.parent / "snapshots"
    if spec.db_role == "registry":
        has_seed = spec.baseline_path is not None
        cap = RecoveryCapability(
            spec.name, snapshot_restore=True, seed_restore=has_seed
        )
        seed = (
            _registry_seed_restore(spec.baseline_path) if has_seed else None
        )
    elif spec.db_role == "governance":
        cap = RecoveryCapability(
            spec.name, snapshot_restore=True, seed_restore=False
        )
        seed = None
    else:
        cap = RecoveryCapability(
            spec.name, snapshot_restore=False, seed_restore=False
        )
        seed = None
    return RecoveryContext(
        db_path=spec.db_path,
        db_name=spec.name,
        db_role=spec.db_role,
        schema_owner=spec.schema_owner,
        expected_version=expected,
        snapshot_dir=snapshot_dir,
        migrations_dir=spec.migrations_dir,
        capability=cap,
        seed_restore=seed,
    )


def _render_recovery_result(name: str, result: RecoveryResult) -> int:
    """Print a recovery outcome block; return the exit code (0 bootable / 1 not)."""
    print(
        f"{name} | recovery {result.action_taken.value} "
        f"| success={result.success}"
    )
    if result.detail:
        print(f"  detail: {result.detail}")
    if result.source is not None:
        print(f"  restored from: {result.source}")
    if result.preserved is not None:
        print(f"  preserved live file: {result.preserved}")
    if result.breaker is not None:
        print(
            f"  breaker: attempts={result.breaker.attempts} "
            f"tripped={result.breaker.tripped}"
        )
    if result.panic_marker is not None:
        print(
            f"  PANIC marker written: {result.panic_marker}", file=sys.stderr
        )
    if result.recovery_command:
        print(f"  recovery: {result.recovery_command}", file=sys.stderr)
    return 0 if result.success else 1


def cmd_recover(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Classify one DB and attempt bounded automatic recovery.

    ``--dry-run`` renders the plan (classify + plan_recovery) and mutates
    nothing. A live run executes it: snapshot-first restore precedence, seed
    fallback where the capability allows, else fail-closed + panic. The damaged
    file is always preserved before any overwrite; a circuit breaker caps
    repeated attempts (clearable with ``--reset-breaker``). Exit 0 iff the DB
    is bootable afterwards (restored + verified, or already OK); 1 on any
    non-bootable outcome (fail-closed, breaker trip, panic, nothing valid to
    restore from).
    """
    spec = db_registry[args.db]
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name}: {e}", file=sys.stderr)
        return 1

    policy = load_resilience_policy().policy
    context = _recovery_context(spec, expected)

    if args.dry_run:
        result = classify(
            spec.db_path,
            expected_version=expected,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            policy=policy,
            db_name=spec.name,
        )
        plan = plan_recovery(result, context.capability)
        print(
            f"{spec.name} | DRY-RUN | action={plan.action.value} "
            f"| boots={plan.boots}"
        )
        print(f"  reason: {plan.reason}")
        if plan.recovery_command:
            print(f"  recovery: {plan.recovery_command}")
        return 0

    result = recover_database(
        context, policy, reset_breaker=args.reset_breaker
    )
    return _render_recovery_result(spec.name, result)


# ==========================================================================
# Command: preflight (boot-time auto-recovery automat)
# ==========================================================================


def cmd_preflight(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Boot-time auto-recovery over every managed DB (the launcher entry).

    The unattended counterpart to ``recover --db``: the Workbench launcher runs
    this once, before any service starts. It is a boot *safety automat*, not the
    operator toolbox \u2014 deliberately a separate command so the two never blur.

    The MK resilience policy is loaded a single time. If only the hardcoded
    fail-closed fallback is available (the policy file is missing/invalid),
    preflight REFUSES to auto-repair \u2014 acting without the authoritative breaker
    thresholds and boot disposition would be repairing without the constitution
    \u2014 and exits ``3`` without touching any DB. Otherwise it runs the bounded,
    capability-gated, fail-closed recovery for each DB in turn and aggregates:
    exit ``0`` iff every DB is bootable afterwards, ``1`` if any is not.

    It NEVER resets the circuit breaker (no ``--reset-breaker`` here): a tripped
    breaker means repeated boot-time failure, which *must* be an explicit
    operator action via ``recover --db <n> --reset-breaker`` after the root
    cause is fixed. ``--dry-run`` classifies and plans all DBs, mutating nothing.

    Per-class disposition is inherited verbatim from ``plan_recovery`` \u2014
    preflight only loops and aggregates, it adds no new repair logic:

      ok                       -> continue
      missing_empty            -> restore (snapshot->seed) if the DB has an arm,
                                  else fail-closed
      file_header_corruption   -> preserve, then restore if an arm exists, else
                                  fail-closed
      schema_drift             -> fail-closed + migrate command; NO auto-migrate
                                  at boot in v1 (operator-gated \u2014 B2 decision A)
      non_authoritative_db     -> fail-closed (never restore the wrong DB)
      cross_db_fk / data_drift -> not emitted yet (split to BL-079); disposition
                                  is policy-driven once their detectors land
      policy fallback          -> refuse all repair, exit 3
      breaker exhausted/panic  -> fail-closed (panic marker present)

    DBs with no restore arm (access in v1) fail closed on any fault, including a
    missing/empty file on first install \u2014 the operator prepares them via
    ``migrate up`` (B2 decision B: no auto-create at boot in v1).
    """
    policy_result = load_resilience_policy()
    fallback = policy_result.source == "fallback"

    if fallback and not args.dry_run:
        print(
            "preflight | REFUSED | resilience policy unavailable "
            "(hardcoded fallback active) \u2014 auto-recovery needs the "
            "authoritative MK policy; not repairing. Fix the policy file, "
            "then retry.",
            file=sys.stderr,
        )
        for fault in policy_result.faults:
            print(f"  policy fault: {fault.value}", file=sys.stderr)
        return 3

    policy = policy_result.policy
    if fallback:
        print(
            "preflight | WARNING | policy fallback active \u2014 a live run would "
            "refuse (exit 3); the plans below use the fallback policy."
        )

    specs = [db_registry[name] for name in sorted(db_registry)]
    worst = 0
    for spec in specs:
        worst = max(worst, _preflight_one(spec, policy, dry_run=args.dry_run))

    mode = "DRY-RUN" if args.dry_run else "preflight"
    print(f"{mode} | {len(specs)} DB(s) checked | exit={worst}")
    return worst


def _preflight_one(
    spec: DbSpec, policy: ResiliencePolicy, *, dry_run: bool
) -> int:
    """Recover (or, in dry-run, plan) one DB. Print its block; return 0/1.

    ``0`` = the DB is (dry-run: would be) bootable; ``1`` = not. Mirrors the
    single-DB ``cmd_recover`` body but is driven by the all-DB preflight loop
    and never resets the breaker. In dry-run the exit reflects the *plan*
    disposition (``plan.boots``); execute-time source availability is only
    discovered on a live run.
    """
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name} | ERROR | {e}", file=sys.stderr)
        return 1

    context = _recovery_context(spec, expected)

    if dry_run:
        result = classify(
            spec.db_path, expected_version=expected,
            db_role=spec.db_role, schema_owner=spec.schema_owner,
            policy=policy, db_name=spec.name,
        )
        plan = plan_recovery(result, context.capability)
        print(
            f"{spec.name} | DRY-RUN | action={plan.action.value} "
            f"| boots={plan.boots}"
        )
        print(f"  reason: {plan.reason}")
        if plan.recovery_command:
            print(f"  recovery: {plan.recovery_command}")
        return 0 if plan.boots else 1

    result = recover_database(context, policy)
    return _render_recovery_result(spec.name, result)


# ==========================================================================
# Command: snapshot (manual current-version restore-point producer)
# ==========================================================================


def cmd_snapshot(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Write a verified current-version snapshot of one DB on demand (A3).

    The steady-state snapshot producer (BL-054 A3). It fills the snapshot-
    restore arm that ``recover``/``preflight`` consume but the pre-migration
    hook structurally cannot supply in steady state: a pre-migration snapshot
    carries the *previous* schema version, so it is never a current-version
    restore point (the temporal paradox). For governance \u2014 snapshot-only, no
    seed arm in v1 \u2014 this command is the *only* way to give recovery something
    to restore from.

    It snapshots ONLY a healthy, current-version, correctly-stamped DB
    (``classify`` == OK) and refuses otherwise: snapshotting a damaged, drifted,
    or wrong-identity DB would mint a poisoned restore point, against the frozen
    principle (never snapshot an unexpected state). Because the source is OK,
    the snapshot is restore-eligible by construction \u2014 ``VACUUM INTO`` carries
    the current schema version and the L0 identity stamp, and the primitive
    integrity-verifies and retention-prunes it. Exit 0 on success; 1 if the DB
    is not OK or the snapshot could not be produced.
    """
    spec = db_registry[args.db]
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name}: {e}", file=sys.stderr)
        return 1

    snap = produce_validated_snapshot(
        db_path=spec.db_path,
        expected_version=expected,
        db_role=spec.db_role,
        schema_owner=spec.schema_owner,
        db_name=spec.name,
        tag="manual",
        reason="cli snapshot",
    )
    if snap is None:
        print(
            f"{spec.name}: snapshot not produced \u2014 the DB is not a known-good "
            "current-version restore point (see 'status' / 'recover').",
            file=sys.stderr,
        )
        return 1

    print(f"{spec.name}: snapshot -> {snap} (v{expected}, restore-eligible)")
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
            "Gepetto persistence CLI: status, migrate, adopt, seed, stamp, "
            "resilience-policy-check, export-baseline, recover, preflight, "
            "snapshot. "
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

    # --- stamp ------------------------------------------------------------
    p_stamp = subparsers.add_parser(
        "stamp",
        help="Stamp DB identity (db_role + schema_owner) into known-good DBs.",
        description=(
            "Write the identity stamp into a known-good DB. Idempotent for "
            "an identical identity; refuses to overwrite a differing stamp "
            "(a swapped or wrong-role DB). Exit 0 if all stamped, 1 otherwise."
        ),
    )
    p_stamp.add_argument(
        "--db",
        choices=db_choices,
        default=None,
        help="Stamp a single DB (default: all configured DBs).",
    )

    # --- resilience-policy-check ------------------------------------------
    p_rpc = subparsers.add_parser(
        "resilience-policy-check",
        help="Load + validate the MK resilience policy; report source/faults.",
        description=(
            "Load the MK resilience policy directly (pre-M2) and report its "
            "source and faults. Exit 0 if the file loaded and validated; "
            "exit 3 if the hardcoded fail-closed fallback engaged."
        ),
    )
    p_rpc.add_argument(
        "--policy-path",
        default=None,
        metavar="PATH",
        help="Validate an alternate policy file (default: canonical MK path).",
    )

    # --- export-baseline --------------------------------------------------
    p_export = subparsers.add_parser(
        "export-baseline",
        help="Export the curated seedable-public baseline to the git seed file.",
        description=(
            "Manifest-validated, read-only export of a DB's durable-curated "
            "seedable-public columns to its git-tracked baseline seed. "
            "Exit 0 on success; 1 if no manifest is configured or the "
            "classification engine rejects the manifest."
        ),
    )
    p_export.add_argument(
        "--db",
        choices=db_choices,
        required=True,
        help="Which configured DB to export.",
    )
    p_export.add_argument(
        "--force-min-row-shrink",
        action="store_true",
        help=(
            "Allow the export even if rows shrank below the policy threshold "
            "vs the last seed (legitimate mass-delete / cleanup). Does NOT "
            "bypass integrity, FK, schema-version or identity faults."
        ),
    )

    # --- recover ----------------------------------------------------------
    p_recover = subparsers.add_parser(
        "recover",
        help="Classify a DB and attempt bounded automatic recovery.",
        description=(
            "Classify one database and attempt bounded automatic recovery: "
            "snapshot-first restore precedence, seed fallback where the v1 "
            "capability allows, else fail-closed with a panic marker. The "
            "damaged file is always preserved before any overwrite, and a "
            "circuit breaker caps repeated attempts. Exit 0 iff the DB is "
            "bootable afterwards; 1 on any non-bootable outcome."
        ),
    )
    p_recover.add_argument(
        "--db",
        choices=db_choices,
        required=True,
        help="Which configured DB to recover.",
    )
    p_recover.add_argument(
        "--dry-run",
        action="store_true",
        help="Classify and print the recovery plan only; mutate nothing.",
    )
    p_recover.add_argument(
        "--reset-breaker",
        action="store_true",
        help=(
            "Clear the recovery circuit breaker for this DB before running "
            "(operator override after addressing the root cause)."
        ),
    )

    # --- preflight --------------------------------------------------------
    p_preflight = subparsers.add_parser(
        "preflight",
        help="Boot automat: classify + recover ALL managed DBs, aggregated.",
        description=(
            "Boot-time auto-recovery over every managed DB \u2014 the unattended "
            "automat the Workbench launcher runs before starting services. "
            "Loads the MK resilience policy once and REFUSES to repair (exit "
            "3) if only the hardcoded fallback is available. Runs bounded, "
            "capability-gated, fail-closed recovery per DB; schema drift and "
            "arm-less DBs fail closed with an operator command (no auto-"
            "migrate, no auto-create in v1). NEVER resets the circuit breaker. "
            "Exit 0 iff every DB is bootable, 1 if any is not, 3 on policy "
            "fallback."
        ),
    )
    p_preflight.add_argument(
        "--dry-run",
        action="store_true",
        help="Classify and print the recovery plan for all DBs; mutate nothing.",
    )

    # --- snapshot ---------------------------------------------------------
    p_snapshot = subparsers.add_parser(
        "snapshot",
        help="Write a verified current-version snapshot of a DB on demand.",
        description=(
            "Create an on-demand current-version snapshot restore point for "
            "a DB (BL-054 A3, the steady-state producer). Refuses unless the "
            "DB is healthy and at the expected schema version (classify OK), "
            "so a damaged or drifted state can never become a restore point. "
            "The snapshot is integrity-verified and retention-pruned, and is "
            "what recover/preflight restore from in steady state. Exit 0 on "
            "success; 1 if the DB is not OK or the snapshot could not be taken."
        ),
    )
    p_snapshot.add_argument(
        "--db",
        choices=db_choices,
        required=True,
        help="Which configured DB to snapshot.",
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
    if args.command == "stamp":
        return cmd_stamp(args, db_registry)
    if args.command == "resilience-policy-check":
        return cmd_resilience_policy_check(args)
    if args.command == "export-baseline":
        return cmd_export_baseline(args, db_registry)
    if args.command == "recover":
        return cmd_recover(args, db_registry)
    if args.command == "preflight":
        return cmd_preflight(args, db_registry)
    if args.command == "snapshot":
        return cmd_snapshot(args, db_registry)

    # Unreachable: subparsers is required=True.
    parser.print_help(sys.stderr)
    return 2
