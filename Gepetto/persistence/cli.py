"""
Persistence CLI — ``python -m Gepetto.persistence <command> [options]``.
(Per-command help lives in the argparse tree.)

Exit-code contract (the startup PowerShell preflight keys on this):
  ``0`` success, ``1`` operational failure, ``2`` argparse usage error,
  ``3`` resilience-policy fallback engaged (policy file missing/invalid;
  safe fail-closed default in use). A store path the command may open that
  ``state_root.admit_state_path`` refuses is refused before dispatch with
  exit ``1`` and a ``NOT_PRODUCTION_ROOT`` line; an admitted productive store
  that is absent ends a handler with exit ``1`` and a ``STORE_MISSING`` line.

  - Expected schema version is dynamic, computed via
    ``MigrationRunner.discover_migrations()`` — the migration files on
    disk are the single source of truth, and its contiguity/duplicate/
    version>=1 checks apply, so the CLI never re-implements them. An
    empty ``migrations_dir`` yields a clean ``MigrationError`` (not a
    crash), rendered by ``status`` as ``<name> | ERROR | ...``.
  - ``main(argv=None, *, db_registry=None)`` uses dependency injection:
    production gets the default registry, tests inject a ``tmp_path`` one.
"""
from __future__ import annotations

import argparse
import dataclasses
import getpass
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from Gepetto.persistence._db import connect_read
from Gepetto.persistence.adopt import (
    AdoptError,
    AdoptFingerprintError,
    adopt,
)
from Gepetto.persistence.baseline import export_baseline
from Gepetto.persistence.bootstrap import MIGRATE_UP_STATES, productive_recovery_command
from Gepetto.persistence.classification import (
    ClassificationError,
    ManifestParseError,
    load_manifest,
)
from Gepetto.persistence.db_registry import (
    _DEFAULT_DB_REGISTRY,
    DbSpec,
    _expected_version,
)
from Gepetto.persistence.identity import (
    IdentityError,
    IdentityStampRefused,
    stamp_identity,
)
from Gepetto.persistence.migration_admission import (
    RELEASE_INSTRUCTION,
    RELEASE_MIGRATION_REQUIRED,
    AdmissionRefused,
    authorize_release_migration,
    pending_from_copy,
)
from Gepetto.persistence.recovery import (
    RecoveryAction,
    RecoveryCapability,
    RecoveryContext,
    RecoveryMechanicError,
    RecoveryResult,
    RestoreRefused,
    SeedRestore,
    SeedRestoreOutcome,
    execute_recovery_plan,
    plan_recovery,
    qualify_restore_source,
    recover_database,
    refuse_under_release_lock,
    restore_from_snapshot,
)
from Gepetto.persistence.resilience_policy import (
    ResiliencePolicy,
    load_resilience_policy,
)
from Gepetto.persistence.runner import (
    MigrationError,
    MigrationRunner,
    format_versions,
    select_versions,
)
from Gepetto.persistence.seed import SeedError, apply_seeds
from Gepetto.persistence.seed_validation import (
    ExportGateFault,
    GateFault,
    SemanticOperation,
    SemanticValidationContext,
    validate_export,
)
from Gepetto.persistence.snapshot import SnapshotError, snapshot_database
from Gepetto.persistence.snapshot_producer import produce_validated_snapshot
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify
from Gepetto.persistence.state_root import (
    MarkedStateError,
    MarkedStateRefused,
    ReleaseManifestError,
    admit_state_path,
    dev_checkout_refusal,
    is_production_root,
    productive_marker,
    release_identity,
    release_manifest_path,
)

# ==========================================================================
# Shared helpers
# ==========================================================================


def _format_status_line(name: str, state: str, current: str, expected: str) -> str:
    """Render one status line in the canonical pipe-separated form."""
    return f"{name} | {state} | current={current} | expected={expected}"


def _status_label(result) -> str:
    """The truthful one-word state of a classify result.

    Priority: a fault class, then the operator-axis setup state
    (``unstamped`` / ``needs_adoption``), then the raw bootstrap state. The raw
    state alone reads ``ok`` for a stamp-divergent or unstamped DB, which is
    how a ``non_authoritative_db`` store once printed as ``ok`` (PM2 F1).
    ``failure_class == "ok"`` is the absence of a fault, not a fault class.
    """
    fault = result.failure_class if result.failure_class != "ok" else None
    return (fault or result.setup_state or result.raw_state
            or result.failure_class or "-")


# ==========================================================================
# Command: status
# ==========================================================================


def cmd_status(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Iterate configured DBs, print a status line each, exit 0 iff all OK.

    ``status`` is the operator's integrity check, not a boot gate: every
    listed DB counts, ``boot_gate=False`` ones included (their line still
    carries ``NOT_BOOT_GATED``). Only ``preflight`` keeps those exit-neutral.
    """
    if args.db is not None:
        specs = [db_registry[args.db]]
    else:
        specs = [db_registry[name] for name in sorted(db_registry)]

    all_ok = True
    policy = None
    for spec in specs:
        if not spec.boot_gate:
            if policy is None:
                policy = load_resilience_policy().policy
            ok = _observe_one(spec, policy)
        else:
            ok = _status_one(spec)
        if not ok:
            all_ok = False
    return 0 if all_ok else 1


def _observe_one(spec: DbSpec, policy: ResiliencePolicy) -> bool:
    """Print the observed state of a ``boot_gate=False`` DB; ``True`` iff OK.

    Read-only classification, no recovery and no migration: the line carries
    the token ``NOT_BOOT_GATED`` and the observed label, and no ``recovery:``
    hint (the persistence remedy is not necessarily the owning domain's). Any
    failure to observe is printed, never raised, and reads as not OK. Whether
    the answer moves an exit code is the caller's call: ``status`` counts it,
    ``preflight`` never does.
    """
    try:
        expected = _expected_version(spec)
        result = classify(
            spec.db_path,
            expected_version=expected,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            policy=policy,
            db_name=spec.name,
        )
    except Exception as e:  # noqa: BLE001 - observation must never fail the caller
        print(f"{spec.name} | NOT_BOOT_GATED | observed=ERROR | {e}")
        return False
    label = _status_label(result)
    current_str = (
        str(result.current_version)
        if result.current_version is not None
        else "-"
    )
    print(
        f"{spec.name} | NOT_BOOT_GATED | observed={label} "
        f"| current={current_str} | expected={result.expected_version}"
    )
    return result.category is IntegrityCategory.OK


def _status_one(spec: DbSpec) -> bool:
    """Print one status line for ``spec``. Return ``True`` iff OK.

    Integrity classification (corruption, schema drift, identity, policy
    severity grade) lives in startup_integrity.classify so service-boot
    reuses the same path.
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

    label = _status_label(result)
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
    recovery = result.recovery_command
    if (recovery and result.raw_state in MIGRATE_UP_STATES
            and productive_marker(spec.db_path) is not None):
        # `migrate up` is refused for a productive store: the shared productive
        # instruction instead, with the role's recovery arm for a missing one.
        capability = _recovery_context(spec, expected).capability
        recovery = productive_recovery_command(
            result.raw_state, spec.name,
            recovery_arm=capability.snapshot_restore or capability.seed_restore)
    if recovery:
        print(f"  recovery: {recovery}")

    return result.category is IntegrityCategory.OK


# ==========================================================================
# Command: migrate up
# ==========================================================================


def _pre_migration_snapshot(spec: DbSpec) -> Callable[[], None]:
    """The verified ``pre_migration`` snapshot a real apply takes first."""

    def _hook() -> None:
        snap = snapshot_database(
            spec.db_path,
            spec.db_path.parent / "snapshots",
            tag="pre_migration",
            schema_version=MigrationRunner(spec.db_path, spec.migrations_dir).current_version(),
        )
        if snap is not None:
            print(f"{spec.name}: pre-migration snapshot -> {snap}")

    return _hook


def _migrate_up_marked(spec: DbSpec, args: argparse.Namespace) -> int:
    """``migrate up`` on a productive store: judged from a byte copy, never applied.

    Version, ``CODE_TOO_OLD`` and ``--dry-run`` come from
    ``pending_from_copy``; the live store is not opened. Pending work refuses
    with the release instruction (only ``release-migrate`` migrates a
    productive store). An absent store refuses ``STORE_MISSING`` through the
    copy read, which ``main`` prints as a refusal line.
    """
    pending = pending_from_copy(spec.db_path, spec.migrations_dir)
    if pending.version > pending.highest:
        print(
            f"{spec.name} | REFUSED | CODE_TOO_OLD | schema version "
            f"{pending.version} exceeds this code's highest migration "
            f"{pending.highest}; run a release that carries it",
            file=sys.stderr,
        )
        return 1
    try:
        versions = select_versions(pending, args.target)
    except MigrationError as e:
        print(f"{spec.name}: migration failed: {e}", file=sys.stderr)
        return 1
    if not versions:
        print(f"{spec.name}: no pending migrations")
        return 0
    if args.dry_run:
        print(f"{spec.name}: would apply {format_versions(versions)}")
        return 0
    print(
        f"migrate up | REFUSED | {RELEASE_MIGRATION_REQUIRED} | {spec.db_path} "
        f"pending migrations {format_versions(versions)} (v{pending.version} -> "
        f"v{versions[-1]}); {RELEASE_INSTRUCTION}",
        file=sys.stderr,
    )
    return 1


def cmd_migrate_up(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Apply pending migrations up to ``--target`` (or all if unset).

    A verified pre-migration snapshot is taken before the first apply;
    snapshot failure aborts the migration. Dry-runs and fresh DBs take none.
    A productive (marked) store is never migrated here: see
    ``_migrate_up_marked``.
    """
    spec = db_registry[args.db]
    if productive_marker(spec.db_path) is not None:
        return _migrate_up_marked(spec, args)

    runner = MigrationRunner(
        spec.db_path,
        spec.migrations_dir,
        pre_migration_hook=_pre_migration_snapshot(spec),
    )

    try:
        # A schema beyond every migration this code has is newer code's
        # store: "nothing pending" would read as success on the wrong code.
        current = runner.current_version()
        migrations = runner.discover_migrations()
        highest = migrations[-1].version if migrations else 0
        if current > highest:
            print(
                f"{spec.name} | REFUSED | CODE_TOO_OLD | schema version "
                f"{current} exceeds this code's highest migration {highest}; "
                "run a release that carries it",
                file=sys.stderr,
            )
            return 1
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

    # Stamp identity at adoption (created_from=adopt). Idempotent; a refusal
    # here means the adopted DB already carries a conflicting role -> fail.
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

    Idempotent for an identical identity; refuses to overwrite a differing
    stamp (swapped/wrong-role DB). ``--db`` one, default all boot-gated DBs (a
    ``boot_gate=False`` DB is owned by its own CLI and is stamped only when
    named). Exit 0 iff every targeted DB stamped or was already identically
    stamped, 1 otherwise.
    """
    if args.db is not None:
        specs = [db_registry[args.db]]
    else:
        specs = [
            db_registry[name] for name in sorted(db_registry)
            if db_registry[name].boot_gate
        ]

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

    Reads the policy from the MK file (pre-M2) — the same path used at boot.
    Exit 0 if loaded and validated; exit 3 if the hardcoded fail-closed
    fallback engaged (safe, but not green).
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


def _unavailable(detail: str) -> GateFault:
    return GateFault(ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE, detail)


class _QuiescenceGuard:
    """Detect concurrent external commits to live DBs across the scan window.

    data_version on a held read connection is stable for that connection's own
    reads and moves only on OTHER connections' commits, so one held connection
    per live DB catches concurrent mutation of a counterpart during the scan.
    """

    def __init__(self, paths):
        self._conns = {Path(p): connect_read(Path(p)) for p in paths}
        self._before = self._snapshot()

    def _snapshot(self):
        return {p: c.execute("PRAGMA data_version").fetchone()[0]
                for p, c in self._conns.items()}

    def changed(self) -> bool:
        after = self._snapshot()
        return any(self._before[p] != after[p] for p in self._conns)

    def close(self):
        for c in self._conns.values():
            c.close()


def _prepare_semantic_gate(spec: DbSpec, data, db_registry: dict[str, DbSpec]):
    """Bind the activation matrix's semantic checks for ``spec.db_role``.

    governance -> C1 (live registry refs vs governance candidate) + C2;
    registry -> C1 (registry candidate vs governance reconstruction oracle);
    others -> none. Returns (checks, ctx, guard_paths, cleanup, extra_faults);
    an unreadable counterpart / failed oracle yields no checks + a blocking
    ``semantic_validation_unavailable`` (fail-closed). Lazy owner imports only.
    """
    def noop():
        return None

    role = spec.db_role
    if role == "governance":
        registry_path = db_registry["registry"].db_path
        if not registry_path.exists():
            return (), None, (), noop, (
                _unavailable(f"live registry DB not readable at {registry_path}"),)
        from Gepetto.MK.governance.reconstruction_oracle import (
            build_reconstruction_oracle,
        )
        workdir = Path(tempfile.mkdtemp(prefix="bl079-oracle-"))
        def cleanup():
            shutil.rmtree(workdir, ignore_errors=True)

        try:
            oracle = build_reconstruction_oracle(workdir)
        except Exception as e:
            cleanup()
            return (), None, (), noop, (
                _unavailable(f"governance reconstruction oracle failed: {e}"),)
        from Gepetto.EC.registry.consistency_scan import CrossDbReferenceCheck
        from Gepetto.MK.governance.consistency_checks import (
            ReconstructionDriftCheck,
            RequiredRowCheck,
        )
        ctx = SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="governance",
            subject=data, counterparts={"registry": registry_path}, oracle=oracle,
        )
        return ([CrossDbReferenceCheck(), RequiredRowCheck(), ReconstructionDriftCheck()],
                ctx, (registry_path, spec.db_path), cleanup, ())
    if role == "registry":
        from Gepetto.MK.governance.reconstruction_oracle import (
            build_reconstruction_oracle,
        )
        workdir = Path(tempfile.mkdtemp(prefix="bl079-oracle-"))
        def cleanup():
            shutil.rmtree(workdir, ignore_errors=True)

        try:
            oracle = build_reconstruction_oracle(workdir)
        except Exception as e:
            cleanup()
            return (), None, (), noop, (
                _unavailable(f"governance reconstruction oracle failed: {e}"),)
        from Gepetto.EC.registry.consistency_scan import CrossDbReferenceCheck
        ctx = SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="registry",
            subject=data, oracle=oracle,
        )
        return ([CrossDbReferenceCheck()], ctx, (spec.db_path,), cleanup, ())
    return (), None, (), noop, ()


def _baseline_content_equal(new: dict, existing: dict | None) -> bool:
    """True iff the two baselines match on everything except ``exported_at`` (the
    last-content-change marker) -- so an identical re-export is a no-op write."""
    if existing is None:
        return False
    def drop(data):
        return {k: v for k, v in data.items() if k != "exported_at"}

    return drop(new) == drop(existing)


def _is_nonempty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


@dataclasses.dataclass(frozen=True)
class _StartupSemanticBinder:
    """The governance STARTUP context, bound by ``classify`` to the governance
    file it reads: the live store, or its byte copy when the store is at rest
    with sidecars (``startup_integrity``, case C). The projection is built
    there, so nothing opens the live governance store before the diagnosis
    decides where to read."""
    manifest: object
    governance_path: Path
    registry_path: Path | None
    oracle: object
    operation: SemanticOperation = SemanticOperation.STARTUP

    def counterparts_for(self, db_path: Path) -> dict[str, Path]:
        return {**({"registry": self.registry_path} if self.registry_path is not None else {}),
                "governance": db_path}

    @property
    def counterparts(self) -> dict[str, Path]:
        """The counterparts of a live diagnosis (case A or B)."""
        return self.counterparts_for(self.governance_path)

    def bind(self, db_path: Path) -> SemanticValidationContext:
        from Gepetto.persistence.baseline import project_curated

        subject = {"tables": project_curated(
            db_path, self.manifest, classes=frozenset({"seedable-public"}))}
        return SemanticValidationContext(
            operation=self.operation, target_db="governance", subject=subject,
            counterparts=self.counterparts_for(db_path), oracle=self.oracle,
        )


def _startup_semantic(spec: DbSpec, db_registry: dict[str, DbSpec]):
    """Build the STARTUP semantic run for the governance leg: C1+C2+C3 over the
    governance projection vs live registry + reconstruction oracle, plus C4
    (grants shape) over the governance DB itself, passed as the ``governance``
    counterpart because ``grants`` is outside the projection. The governance
    side is the file ``classify`` reads (``_StartupSemanticBinder``). Boot is
    quiescent (pre-service) -> no quiescence guard. A missing counterpart / failed
    oracle surfaces as a raising check -> semantic_validation_unavailable.
    Returns (checks, binder, cleanup).
    """
    from Gepetto.EC.registry.consistency_scan import CrossDbReferenceCheck
    from Gepetto.MK.governance.consistency_checks import (
        GrantsShapeCheck,
        ReconstructionDriftCheck,
        RequiredRowCheck,
    )
    from Gepetto.MK.governance.reconstruction_oracle import (
        build_reconstruction_oracle,
    )

    # Projection and counterpart opens are ordinary SQLite opens, which create
    # an absent file: an absent or empty governance DB is classified without
    # them (classify never runs semantics on it), and an absent registry is
    # left out of the counterparts so the cross-DB check fails as unavailable
    # instead of minting an empty registry.
    if not _is_nonempty_file(spec.db_path):
        return (), None, lambda: None
    manifest = load_manifest(spec.manifest_path)
    workdir = Path(tempfile.mkdtemp(prefix="bl079-boot-"))
    def cleanup():
        shutil.rmtree(workdir, ignore_errors=True)

    try:
        oracle = build_reconstruction_oracle(workdir)
    except Exception:
        oracle = None
    registry_path = db_registry["registry"].db_path
    binder = _StartupSemanticBinder(
        manifest=manifest, governance_path=spec.db_path,
        registry_path=registry_path if registry_path.exists() else None, oracle=oracle,
    )
    checks = [
        CrossDbReferenceCheck(), RequiredRowCheck(), ReconstructionDriftCheck(),
        GrantsShapeCheck(),
    ]
    return checks, binder, cleanup


def cmd_export_baseline(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Export a DB's curated seedable-public baseline to its git seed file.

    Manifest-validated then structurally gated (integrity / internal FK /
    schema version / min-row-shrink) so a broken or shrunk DB cannot overwrite
    a good seed. min-row-shrink is overridable via --force-min-row-shrink;
    structural faults are not. Exit 0 on success; 1 on any block.
    """
    spec = db_registry[args.db]
    # F162-10/F162-25: the seed is a git-tracked file beside the code, so only
    # a provable development checkout may write it. Asked as its own question
    # -- "not production" grants nothing -- and before anything is read.
    refusal = dev_checkout_refusal()
    if refusal is not None:
        print(
            f"{spec.name}: export-baseline refused: NOT_DEV_CHECKOUT -- "
            f"{refusal}; export the baseline from a development checkout",
            file=sys.stderr,
        )
        return 1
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

    # A DB whose columns carry none of the generic classes is not this command's
    # to export; refuse before the gate rather than write an empty seed.
    if not data["tables"]:
        print(
            f"{spec.name}: export selects zero tables under classes "
            f"{data['classes']}; use the DB-specific export tool",
            file=sys.stderr,
        )
        return 1

    # Validate-before-overwrite: a broken or massively-shrunk DB must not
    # overwrite the committed seed (seed-poisoning). Structural floor only;
    # the min-row guard compares the *exported data* against the last seed.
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
    sem_checks, sem_ctx, guard_paths, cleanup, extra = _prepare_semantic_gate(
        spec, data, db_registry
    )
    guard = _QuiescenceGuard(guard_paths)
    try:
        faults = validate_export(
            spec.db_path,
            data,
            last_seed,
            expected_version=expected,
            min_row_fraction=policy.validation.min_row_fraction_default,
            semantic_checks=sem_checks,
            semantic_context=sem_ctx,
        )
        extra = tuple(extra)
        if guard.changed():
            extra += (_unavailable(
                "a live DB was modified during the semantic scan"),)
        faults = faults + extra
    finally:
        guard.close()
        cleanup()
    # --force-min-row-shrink clears ONLY the min-row fault; structural and
    # semantic faults stay blocking regardless of the flag.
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

    n_tables = len(data["tables"])
    n_rows = sum(len(t["rows"]) for t in data["tables"].values())
    if spec.db_role == "governance":
        note = ("structural + semantic (C1 cross-DB refs, C2 required rows, "
                "C3 reconstruction drift) gate passed")
    elif spec.db_role == "registry":
        note = "structural + semantic (C1 cross-DB refs vs governance oracle) gate passed"
    else:
        note = "structural gate only \u2014 cross-DB/owner invariants not validated"

    # Skip the rewrite when only ``exported_at`` would move: keeps git quiet and
    # makes ``exported_at`` mean "last content change", not "last run".
    if _baseline_content_equal(data, last_seed):
        print(
            f"{spec.name}: baseline unchanged -> {spec.baseline_path} "
            f"({n_tables} table(s), {n_rows} row(s); {note}; content identical, "
            f"not rewritten)"
        )
        return 0

    # LF on every platform: the baseline is tracked as `eol=lf`, and text-mode
    # newline translation would write CRLF on Windows.
    spec.baseline_path.parent.mkdir(parents=True, exist_ok=True)
    spec.baseline_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(
        f"{spec.name}: baseline exported -> {spec.baseline_path} "
        f"({n_tables} table(s), {n_rows} row(s); {note})"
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


def _recovery_context(spec: DbSpec, expected: int, *, operator: bool = False) -> RecoveryContext:
    """Resolve a DbSpec into a RecoveryContext with its v1 capability arms.

    The capability matrix is keyed on the authoritative ``db_role`` (not the
    CLI name) and defaults fail-closed (no arms) for any unknown role:
      registry   -> snapshot + seed   (EC baseline callback, if baseline_path)
      governance -> snapshot only      (no seed in v1)
      access /…  -> neither            (identity stamp only -> fail-closed)
    The snapshot directory is the ``snapshots`` sibling of the DB file. A DB
    under a marked productive state root carries ``productive_state``: at
    boot its missing store fails closed with the ``recover`` command; the
    operator's ``recover`` (``operator=True``) plans it onto the role's arms,
    which run only under a qualified-recovery authority.
    """
    snapshot_dir = spec.db_path.parent / "snapshots"
    productive = productive_marker(spec.db_path) is not None
    if spec.db_role == "registry":
        has_seed = spec.baseline_path is not None
        cap = RecoveryCapability(
            spec.name, snapshot_restore=True, seed_restore=has_seed,
            productive_state=productive, operator=operator,
        )
        seed = (
            _registry_seed_restore(spec.baseline_path) if has_seed else None
        )
    elif spec.db_role == "governance":
        cap = RecoveryCapability(
            spec.name, snapshot_restore=True, seed_restore=False,
            productive_state=productive, operator=operator,
        )
        seed = None
    else:
        cap = RecoveryCapability(
            spec.name, snapshot_restore=False, seed_restore=False,
            productive_state=productive, operator=operator,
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

    Snapshot-first restore precedence, seed fallback where the capability
    allows, else fail-closed + panic. The damaged file is always preserved
    before any overwrite; a circuit breaker caps repeated attempts (clearable
    with ``--reset-breaker``). ``--dry-run`` renders the plan, mutating nothing.
    Exit 0 iff the DB is bootable afterwards; 1 on any non-bootable outcome.
    A productive store: refused while a release holds the lock (dry run
    included, before anything is read); a missing one is planned onto the
    role's arms; any arm runs only under ``authorize_qualified_recovery``.
    """
    spec = db_registry[args.db]
    refuse_under_release_lock(spec.db_path)
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name}: {e}", file=sys.stderr)
        return 1

    policy_result = load_resilience_policy()
    policy = policy_result.policy
    context = _recovery_context(spec, expected, operator=True)

    checks, ctx, cleanup = (), None, lambda: None
    if (spec.db_role == "governance" and policy_result.source != "fallback"
            and spec.manifest_path is not None):
        checks, ctx, cleanup = _startup_semantic(spec, db_registry)
    try:
        if args.dry_run:
            result = classify(
                spec.db_path,
                expected_version=expected,
                db_role=spec.db_role,
                schema_owner=spec.schema_owner,
                policy=policy,
                db_name=spec.name,
                semantic_checks=checks,
                semantic_context=ctx,
            )
            plan = plan_recovery(result, context.capability)
            boots, reason = _dry_run_verdict(plan, context)
            print(
                f"{spec.name} | DRY-RUN | action={plan.action.value} "
                f"| boots={boots}"
            )
            print(f"  reason: {reason}")
            if plan.recovery_command:
                print(f"  recovery: {plan.recovery_command}")
            return 0

        result = recover_database(
            context, policy, reset_breaker=args.reset_breaker,
            semantic_checks=checks, semantic_context=ctx,
        )
        return _render_recovery_result(spec.name, result)
    finally:
        cleanup()


# ==========================================================================
# Command: release-migrate (the release flow's one productive migration)
# ==========================================================================

RELEASE_MIGRATE_LABEL = "release-migrate"


def _reached(spec: DbSpec) -> str:
    try:
        return f"v{pending_from_copy(spec.db_path, spec.migrations_dir).version}"
    except AdmissionRefused:
        return "v?"


def cmd_release_migrate(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Authorize once for the whole release, then migrate, then add references.

    ``authorize_release_migration`` decides for all registered stores at once
    (lock, receipt, rehearsal records, targeted live re-checks, inputs,
    live-vs-snapshot equivalence of the roles it writes); a refusal is raised
    before any store is touched and ``main`` prints it. Only then are writable
    toolings composed. Order: the migrations of every authorized role in
    registry order (a role without versions skips the runner), then the
    Governance ADDs, then the Registry ADDs (``reference_intake.run_reference_adds``,
    production toolings, each ID guarded by its authority). The first failure
    stops the run; every later migration and ID is reported UNTOUCHED. No
    equivalence check runs after the first mutation. One stdout line per
    role and per ID; exit 0 only when nothing failed.

    A capable release (store generations, BL-195; ``_capable_tree``) never
    reaches this handler: ``main`` refuses it first with
    ``RELEASE_BUILD_REQUIRED``. A development checkout runs it.
    """
    label = RELEASE_MIGRATE_LABEL
    authorities = authorize_release_migration(db_registry, args.release_lock)
    if not authorities:
        print(f"{label} | NO-OP | no productive store has pending migrations or reference ADDs")
        return 0
    return 1 if _apply_authorities(label, db_registry, authorities, print) else 0


def _apply_authorities(label: str, db_registry: Mapping[str, DbSpec],
                       authorities: Mapping[str, object], emit: Callable[[str], None]) -> bool:
    """Run the authorized migrations, then the reference ADDs; whether anything
    failed. Shared by ``release-migrate`` and the build's step 4 (on the
    generation's target stores); ``emit`` receives each line."""
    failed = False
    for name in db_registry:
        spec = db_registry[name]
        authority = authorities.get(name)
        if authority is None:
            emit(f"{label} | {name} | NO-OP | no pending migrations and no reference ADDs")
            continue
        if not authority.versions:
            continue  # its change is ADDs only: they follow the migrations
        start = f"v{authority.versions[0] - 1}"
        planned = format_versions(authority.versions)
        if failed:
            emit(f"{label} | {name} | UNTOUCHED | {start} | pending {planned} not started")
            continue
        runner = MigrationRunner(
            spec.db_path, spec.migrations_dir,
            pre_migration_hook=_pre_migration_snapshot(spec), authority=authority,
        )
        try:
            applied = runner.migrate_up()
        except (MigrationError, SnapshotError, MarkedStateError, sqlite3.DatabaseError) as error:
            failed = True
            emit(f"{label} | {name} | FAILED | {start} -> {_reached(spec)} reached | "
                 f"{type(error).__name__}: {error}")
            continue
        emit(f"{label} | {name} | APPLIED | {start} -> v{applied[-1]} | {format_versions(applied)}")
    return _release_adds(label, db_registry, authorities, failed, emit)


def _release_adds(label: str, db_registry: Mapping[str, DbSpec],
                  authorities: Mapping[str, object], failed: bool,
                  emit: Callable[[str], None] = print) -> bool:
    """Governance ADDs, then Registry ADDs; returns whether anything failed."""
    from Gepetto.persistence.reference_intake import (
        PRODUCTION_TOOLINGS,
        UNTOUCHED,
        run_reference_adds,
    )

    for role in ("governance", "registry"):
        authority = authorities.get(role)
        added = getattr(authority, "added_ids", ())
        if not added:
            continue
        if failed:
            for item in added:
                emit(f"{label} | {role} | ADD | {item} | {UNTOUCHED}")
            continue
        step = run_reference_adds(
            authority, added, governance_db=db_registry["governance"].db_path,
            registry_db=db_registry["registry"].db_path, toolings=PRODUCTION_TOOLINGS,
        )
        for outcome in step.outcomes:
            tail = f" | {outcome.code}: {outcome.text}" if outcome.code else ""
            emit(f"{label} | {role} | ADD | {outcome.id} | {outcome.status}{tail}")
        if step.failed:
            failed = True
            if all(o.code is None for o in step.outcomes):  # every ID added, the check after failed
                emit(f"{label} | {role} | FAILED | {step.failure}")
    return failed


# ==========================================================================
# Command: release-build (a capable candidate's store generation, before SWITCH)
# ==========================================================================
#
# The candidate builds its own generation under the release lock, as a direct
# child of the lock holder (``generation_build``): five checks open the
# context, then the eight steps run. Steps 4-6 are the existing owners' code,
# exactly as release-migrate, the start preflight and the snapshot command
# call it, on the TARGET stores. The candidate is not the active release, so
# the pre-dispatch admission guard does not run for it: its only admission is
# build admission while its context is open.

RELEASE_BUILD_LABEL = "release-build"
RELEASE_BUILD_REQUIRED = "RELEASE_BUILD_REQUIRED"
_BUILD_SNAPSHOT_TAG = "generation"


def _build_specs(context, db_registry: Mapping[str, DbSpec]) -> dict[str, DbSpec]:
    """The generation roles' specs, each store inside ``context.target`` (an
    original is never an argument of the runner)."""
    from Gepetto.persistence.generation_build import BUILD_MIGRATION_FAILED, BuildFailed
    from Gepetto.persistence.store_generation import GENERATION_ROLES

    target = os.path.normcase(str(Path(context.target).resolve()))
    specs = {}
    for name in db_registry:
        spec = db_registry[name]
        if spec.db_role not in GENERATION_ROLES:
            continue
        path = os.path.normcase(str(Path(spec.db_path).resolve()))
        if not path.startswith(target + os.sep):
            raise BuildFailed(BUILD_MIGRATION_FAILED, 4, Path(spec.db_path),
                              f"the {name} store is not inside the target {context.target}")
        specs[name] = spec
    return specs


def build_steps(db_registry: Mapping[str, DbSpec] | None = None):
    """Steps 4-6 of ``generation_build.build_generation`` over ``db_registry``
    (default: the production registry, which resolves the candidate's
    generation roles into its own generation)."""
    from Gepetto.persistence.generation_build import BuildSteps
    from Gepetto.persistence.migration_admission import authorize_build_migration

    registry = _DEFAULT_DB_REGISTRY if db_registry is None else db_registry
    label = "4 migrate"

    def migrate(context, say) -> bool:
        specs = _build_specs(context, registry)
        authorities = authorize_build_migration(specs, context.lock_token, context.identity)
        if not authorities:
            say(f"{label} | NO-OP | no target store has pending migrations or reference ADDs")
            return False
        return _apply_authorities(label, specs, authorities, say)

    def conform(context, say) -> list[str]:
        specs = _build_specs(context, registry)
        policy_result = load_resilience_policy()
        if policy_result.source == "fallback":
            return ["the resilience policy is unavailable (hardcoded fallback active)"]
        findings = []
        for name in sorted(specs):
            spec = specs[name]
            checks, ctx, cleanup = (), None, lambda: None
            if spec.db_role == "governance" and spec.manifest_path is not None:
                checks, ctx, cleanup = _startup_semantic(spec, specs)
            try:
                result = classify(
                    spec.db_path, expected_version=_expected_version(spec),
                    db_role=spec.db_role, schema_owner=spec.schema_owner,
                    policy=policy_result.policy, db_name=spec.name,
                    semantic_checks=checks, semantic_context=ctx,
                )
            finally:
                cleanup()
            say(f"5 conformity | {name} | {result.category.value}")
            if result.category is not IntegrityCategory.OK:
                findings.append(f"{name}: {result.failure_class or result.setup_state}: {result.detail}")
        return findings

    def snapshot(context, say) -> list[str]:
        specs = _build_specs(context, registry)
        missing = []
        for name in sorted(specs):
            spec = specs[name]
            snap = produce_validated_snapshot(
                db_path=spec.db_path, expected_version=_expected_version(spec),
                db_role=spec.db_role, schema_owner=spec.schema_owner, db_name=spec.name,
                tag=_BUILD_SNAPSHOT_TAG, reason=RELEASE_BUILD_LABEL,
            )
            if snap is None:
                missing.append(name)
            else:
                say(f"6 snapshot | {name} | {snap.name}")
        return missing

    return BuildSteps(migrate=migrate, conform=conform, snapshot=snapshot)


def cmd_release_build(args: argparse.Namespace, db_registry: Mapping[str, DbSpec]) -> int:
    """Build this capable candidate's store generation (``generation_build``).

    Opens the build context (its five checks refuse through ``main`` as a
    ``REFUSED`` line, exit 1), runs the eight steps with one line each, closes
    the context. A fault is one ``FAILED`` line naming its code and step, exit
    1; the target then stays BUILDING. Exit 0 with a ``COMPLETE`` line. No
    active-release requirement; a tree that is not capable is refused by the
    context (``BUILD_IDENTITY_INVALID``).
    """
    from Gepetto.persistence.generation_build import (
        build_generation,
        open_build_context,
    )

    label = RELEASE_BUILD_LABEL
    context = open_build_context(args.release_lock)
    try:
        record = build_generation(context, steps=build_steps(db_registry),
                                  report=lambda line: print(f"{label} | {line}"))
    except AdmissionRefused as error:
        print(f"{label} | FAILED | {error.code} | {error.path} {error.detail}", file=sys.stderr)
        return 1
    finally:
        context.close()
    print(f"{label} | COMPLETE | {record.directory} | {len(record.files)} file(s) | "
          f"built from {record.built_from}")
    return 0


def _capable_tree() -> bool:
    """Whether the executing code is a release capable of store generations.

    Only a valid, non-rehearsal release identity counts (as
    ``state_root.generation_id``): a development checkout carries the
    committed capability file too, and still runs release-migrate.
    """
    from Gepetto.persistence.store_generation import tree_is_capable

    try:
        ident = release_identity()
    except ReleaseManifestError:
        return False
    if ident is None or ident.rehearsal:
        return False
    return tree_is_capable(ident.root)


# ==========================================================================
# Commands: release-preview / release-rehearse (the candidate, before SWITCH)
# ==========================================================================
#
# Both run on the candidate's code while production still runs on the
# outgoing release, so neither opens a live store: the preview reads only
# the two release trees and the instance files; the rehearsal reads the
# receipt's snapshots as files and works on copies in scratch. The last
# stdout line is the machine result (one JSON object); every other line is
# operator text: IDs, keys, portable and placement values, never a binding.
# `release-receipt-check` (the candidate, before SWITCH) and
# `release-store-check` (the way back), further below, share the exit codes.

RELEASE_PREVIEW_LABEL = "release-preview"
RELEASE_REHEARSE_LABEL = "release-rehearse"
# Exit codes of the release-preview, -rehearse, -receipt-check and -store-check commands.
RELEASE_CLEAN = 0      # nothing blocks (preview: WARN/INFO only; rehearse: PASS, APPROVAL_REQUIRED, NO-CHANGE)
RELEASE_BLOCK = 1      # a definite block (preview) or a BLOCK record (rehearse)
RELEASE_REFUSED = 3    # the command itself refused (bad input); no result but the refusal
NO_CHANGE = "NO-CHANGE"


def _emit_result(document: dict) -> None:
    print(_canonical(document))


def _release_refusal(label: str, code: str, detail: str) -> int:
    print(f"{label} | REFUSED | {code} | {detail}", file=sys.stderr)
    _emit_result({"command": label, "refused": code, "detail": detail})
    return RELEASE_REFUSED


def _executing_tree() -> Path:
    """The candidate: the release tree the executing code is (``release.json``'s directory)."""
    return release_manifest_path().parent.resolve()


def _outgoing_tree(value: str) -> Path | None:
    path = Path(value)
    if not path.is_absolute() or not path.is_dir():
        return None
    return path.resolve()


def _expected_migrations(spec: DbSpec, candidate: Path, outgoing: Path) -> tuple[int, int]:
    """(outgoing highest, candidate highest) migration version of ``spec``'s
    role, read from the migration files of both trees (production runs at the
    outgoing version: every open checks the schema)."""
    candidate_dir = Path(spec.migrations_dir).resolve()
    relative = candidate_dir.relative_to(candidate)  # ValueError: not in the candidate tree
    outgoing_dir = outgoing / relative
    old = _expected_version(dataclasses.replace(spec, migrations_dir=outgoing_dir)) if outgoing_dir.is_dir() else 0
    return old, _expected_version(spec)


def cmd_release_preview(args: argparse.Namespace, db_registry: Mapping[str, DbSpec]) -> int:
    """What a release would change, before STOP, from files alone.

    Lines ``release-preview | BLOCK|WARN|INFO | <role> | <text>``:
    BLOCK -- an invalid reference artifact, a contract change without an
    expected migration, an expected migration without an owner declaration
    (or code older than production); WARN -- a missing or invalid topology or
    placement entry of an introduced ID, or an introduced client without
    authz role (each needed only if production needs the ADD; the rehearsal
    blocks then), a changed existing ID (a possible CONFLICT), a declared
    intentional loss (asked after the rehearsal), an accepted shipped
    outgoing artifact whose version label was waived; INFO -- introduced,
    changed and omitted IDs, the expected
    migrations per role, the device deployment of new profiles at the start.
    Opens no store, writes nothing. Exit 0 / 1 (a BLOCK) / 3 (refused).
    """
    from Gepetto.config.loader import resolve_instance_dir
    from Gepetto.persistence import reference_intake as ri
    from Gepetto.persistence.migration_rehearsal import (
        DECLARATIONS_FILE,
        REFERENCE_ROLES,
        RehearsalRefused,
        load_declarations,
    )

    label = RELEASE_PREVIEW_LABEL
    counts = {"BLOCK": 0, "WARN": 0, "INFO": 0}
    seen: set[str] = set()

    def emit(cls: str, role: str, text: str) -> None:
        line = f"{label} | {cls} | {role} | {text}"
        if line in seen:
            return
        seen.add(line)
        counts[cls] += 1
        print(line)

    try:
        candidate = _executing_tree()
    except ReleaseManifestError as error:
        return _release_refusal(label, "CANDIDATE_UNREADABLE", str(error))
    outgoing = _outgoing_tree(args.outgoing_root)
    if outgoing is None:
        return _release_refusal(label, "OUTGOING_ROOT_INVALID",
                                f"{args.outgoing_root} is not an absolute release directory")
    instance = Path(args.instance_dir) if args.instance_dir else resolve_instance_dir()

    expected: dict[str, list[int]] = {}
    for name in db_registry:
        spec = db_registry[name]
        try:
            old, new = _expected_migrations(spec, candidate, outgoing)
        except ValueError:
            return _release_refusal(label, "MIGRATIONS_OUTSIDE_CANDIDATE",
                                    f"{name}: {spec.migrations_dir} is not in the candidate tree {candidate}")
        except MigrationError as error:
            emit("BLOCK", name, f"MIGRATIONS_UNREADABLE: {error}")
            continue
        if new < old:
            emit("BLOCK", name, f"CODE_OLDER_THAN_PRODUCTION: candidate v{new}, outgoing v{old}")
            continue
        versions = list(range(old + 1, new + 1))
        expected[name] = versions
        emit("INFO", name, f"expected migrations: {format_versions(tuple(versions)) if versions else 'none'} "
                           f"(v{old} -> v{new})")
        if not versions:
            continue
        try:
            declarations = load_declarations(spec.migrations_dir)
        except RehearsalRefused as refused:
            emit("BLOCK", name, f"{refused.code}: {refused.detail}")
            continue
        for version in versions:
            changes = declarations.by_version.get(version, ())
            if not changes:
                emit("BLOCK", name, f"MIGRATION_UNDECLARED: {version:03d} has no owner declaration "
                                    f"in {DECLARATIONS_FILE}")
            elif any(change.intentional_loss for change in changes):
                objects = sorted({o for change in changes if change.intentional_loss for o in change.objects})
                emit("WARN", name, f"INTENTIONAL_LOSS: {version:03d} declares an intentional loss of "
                                   f"{', '.join(objects)}; its approval is asked after the rehearsal")

    references: dict[str, dict] = {}
    for role in REFERENCE_ROLES:
        spec_name = next((n for n, s in db_registry.items() if s.db_role == role), role)
        try:
            diff = ri.diff_reference(role, outgoing, candidate)
        except ri.ReferenceRefused as refused:
            emit("BLOCK", role, f"{refused.code.value}: {refused.subject}: {refused.detail}")
            continue
        references[role] = {"introduced": list(diff.introduced), "changed": sorted(diff.changed),
                            "omitted": list(diff.omitted), "unchanged": diff.unchanged}
        for kind, ids in (("introduced", diff.introduced), ("changed", tuple(diff.changed)),
                          ("omitted", diff.omitted)):
            if ids:
                emit("INFO", role, f"{kind}: {', '.join(ids)}")
        accepted = diff.outgoing_label_accepted
        if accepted is not None:
            emit("WARN", role, f"OUTGOING_VERSION_LABEL_ACCEPTED: the shipped {accepted.label} artifact "
                               f"declares schema_version {accepted.declared_version}, its tree's migration "
                               f"head is {accepted.tree_head} (sha256 {accepted.sha256}); only the version "
                               "label is waived")
        def described(changes) -> str:
            return ", ".join(f"{c.column} ({c.kind}: {c.outgoing_class} -> {c.candidate_class})" for c in changes)

        if diff.columns and expected.get(spec_name):
            emit("INFO", role, f"contract changes with the expected migrations: {described(diff.columns)}")
        elif diff.columns:
            # PL ruling 2026-11-17: a column only reclassified between two
            # classes is a WARN (the rehearsal judges its data per ID); a
            # column new or gone on one side without a migration blocks.
            shape = [c for c in diff.columns if c.kind != "reclassified"]
            if shape:
                emit("BLOCK", role, f"CONTRACT_UNEXPLAINED: column changes without an expected migration: "
                                    f"{described(shape)}")
            for change in diff.columns:
                if change.kind == "reclassified":
                    emit("WARN", role, f"COLUMN_RECLASSIFIED: {described([change])} without an expected "
                                       "migration; the rehearsal judges its data per ID")
        for item, fields in diff.changed.items():
            emit("WARN", role, f"POSSIBLE_CONFLICT: {item} changed ({', '.join(fields)}); a CONFLICT "
                               "if production differs from the candidate, judged by the rehearsal")
        if role == "governance":
            try:
                missing = ri.introduced_without_role(diff, candidate)
            except ri.ReferenceRefused as refused:
                emit("BLOCK", role, f"{refused.code.value}: {refused.subject}: {refused.detail}")
                missing = ()
            for item in missing:
                emit("WARN", role, f"AUTHZ_ROLE_MISSING: introduced client {item} has no entry in "
                                   "the candidate authz manifest (BLOCK in the rehearsal if production "
                                   "needs the ADD)")
            readers = [(item, lambda i: ri.read_topology_inputs(diff.restricted_to([i]), instance))
                       for item in diff.introduced]
        else:
            readers = [(item, lambda i: ri.read_placement_inputs(diff, instance, ids=[i]))
                       for item in diff.introduced]
            if diff.introduced:
                emit("INFO", role, f"DEVICE: {', '.join(diff.introduced)}, once added, is deployed to its "
                                   "device by the start after the release")
        for item, read in readers:
            try:
                read(item)
            except ri.ReferenceRefused as refused:
                emit("WARN", role, f"{refused.code.value}: {refused.subject}: {refused.detail} "
                                   "(needed only if production needs the ADD)")

    changes_expected = (any(expected.values())
                        or any(not r["unchanged"] for r in references.values())
                        or len(references) < len(REFERENCE_ROLES))
    _emit_result({"command": label, "counts": counts, "changes_expected": changes_expected,
                  "expected_migrations": expected, "reference": references})
    return RELEASE_BLOCK if counts["BLOCK"] else RELEASE_CLEAN


def _approval_text(required: Mapping, verdicts: Mapping[tuple[str, str], object]) -> list[str]:
    """The plain text the flow shows before its y/n question for one approval."""
    from Gepetto.persistence import reference_intake as ri
    from Gepetto.persistence.migration_rehearsal import CONFLICT_EXCEPTION

    if required.get("kind") == CONFLICT_EXCEPTION:
        lines = [f"CONFLICT_EXCEPTION {required['db']} {required['id']}"]
        verdict = verdicts.get((required["db"], required["id"]))
        for difference in getattr(verdict, "differences", ()):
            lines.append(f"  {difference.field}: production={ri.render_value(difference.store)} "
                         f"candidate={ri.render_value(difference.candidate)}")
        lines.append("  production keeps its row as stored; the candidate's reference row is not written")
        proof = required.get("proof") or {}
        check = proof.get("check") or ", ".join(proof.get("checks") or [])
        lines.append(f"  owner proof: {proof.get('owner')} {check}: {proof.get('verdict')}")
        return lines
    loss = required.get("loss") or {}
    return [
        f"INTENTIONAL_LOSS {required['db']} migration {int(required['version']):03d}",
        f"  objects: {', '.join(required.get('objects') or [])}",
        "  measured loss: " + ", ".join(f"{k}={v}" for k, v in sorted(loss.items())),
    ]


def cmd_release_rehearse(args: argparse.Namespace, db_registry: Mapping[str, DbSpec]) -> int:
    """The final rehearsal over the receipt's snapshots, on scratch copies.

    Refuses a receipt of another tag or commit than the executing release.
    NO-CHANGE (no record) when both reference artifacts are unchanged and no
    snapshot has a pending migration; otherwise ``rehearse_release`` with
    ``REHEARSAL_TOOLINGS``: per role ``release-rehearse | <role> | <verdict> |
    state=<state> | reasons=<…>``, per judged ID its ``IdVerdict.line()``; for
    a role that is BLOCK or APPROVAL_REQUIRED each comparison finding
    (``FINDING | migration <NNN>|reference ADD | <code> | <table>[.<column>] |
    count=<n>``) and its capped examples (``EXAMPLE | <json>``, a value shown
    only where the role's value rule allows, else ``<withheld>``); per required
    approval its text block and its ready receipt entry. Last line:
    the JSON result (``verdict``, ``rehearsals`` exactly as the receipt
    carries them, ``approvals``). Exit 0 / 1 (a BLOCK record) / 3 (refused).
    No scratch is left behind.
    """
    import uuid

    from Gepetto.config.loader import resolve_instance_dir
    from Gepetto.persistence import reference_intake as ri
    from Gepetto.persistence.migration_admission import approval_entry
    from Gepetto.persistence.migration_rehearsal import (
        APPROVAL_REQUIRED,
        BLOCK,
        REFERENCE_ROLES,
        RehearsalRefused,
        prepare_rehearsal,
        rehearse_release,
    )

    label = RELEASE_REHEARSE_LABEL
    try:
        receipt = json.loads(Path(args.receipt).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return _release_refusal(label, "RECEIPT_UNREADABLE", f"{args.receipt}: {error}")
    if not isinstance(receipt, dict):
        return _release_refusal(label, "RECEIPT_UNREADABLE", f"{args.receipt}: not a JSON object")
    try:
        identity = release_identity()
    except ReleaseManifestError as error:
        return _release_refusal(label, "CANDIDATE_UNREADABLE", str(error))
    if identity is None:
        return _release_refusal(label, "CANDIDATE_UNREADABLE", "the executing code is not a release")
    if (receipt.get("tag"), receipt.get("commit")) != (identity.tag, identity.commit):
        return _release_refusal(
            label, "RECEIPT_OF_ANOTHER_RELEASE",
            f"the receipt names {receipt.get('tag')!r} @ {receipt.get('commit')!r}, "
            f"this release is {identity.tag!r} @ {identity.commit!r}")
    snapshots: dict[str, tuple[Path, str]] = {}
    for entry in receipt.get("snapshots") or []:
        name = entry.get("db") if isinstance(entry, dict) else None
        if name not in db_registry or not isinstance(entry.get("path"), str) \
                or not isinstance(entry.get("sha256"), str) or name in snapshots:
            return _release_refusal(label, "RECEIPT_SNAPSHOTS_INVALID", f"snapshot entry {entry!r}")
        snapshots[name] = (Path(entry["path"]), entry["sha256"])
    outgoing = _outgoing_tree(args.outgoing_root)
    if outgoing is None:
        return _release_refusal(label, "OUTGOING_ROOT_INVALID",
                                f"{args.outgoing_root} is not an absolute release directory")
    candidate = Path(identity.root).resolve()
    instance = Path(args.instance_dir) if args.instance_dir else resolve_instance_dir()
    scratch = Path(args.scratch_dir)
    if not scratch.is_absolute():
        return _release_refusal(label, "SCRATCH_INVALID", f"{scratch} is not absolute")
    work = scratch / f"release-rehearse-{uuid.uuid4().hex[:12]}"
    if productive_marker(work) is not None:
        return _release_refusal(label, "SCRATCH_PRODUCTIVE", f"{scratch} lies under a productive state root")

    try:
        unchanged = True
        for role in REFERENCE_ROLES:
            try:
                unchanged = unchanged and ri.diff_reference(role, outgoing, candidate).unchanged
            except ri.ReferenceRefused:
                unchanged = False
        pending = not unchanged
        for name, (snapshot, sha256) in snapshots.items():
            if pending:
                break
            prepared = prepare_rehearsal(db_registry[name], snapshot, sha256, work / "probe")
            try:
                pending = prepared.source["schema_version"] != _expected_version(db_registry[name])
            finally:
                shutil.rmtree(prepared.directory, ignore_errors=True)
        if not pending:
            print(f"{label} | {NO_CHANGE} | no snapshot has a pending migration and both reference "
                  "artifacts are unchanged; nothing to rehearse")
            _emit_result({"command": label, "verdict": NO_CHANGE, "rehearsals": [], "approvals": []})
            return RELEASE_CLEAN
        result = rehearse_release(
            snapshots, work / "rehearsal", outgoing_root=outgoing, candidate_root=candidate,
            instance_dir=instance, governance_tooling=ri.REHEARSAL_TOOLINGS.governance,
            registry_tooling=ri.REHEARSAL_TOOLINGS.registry, specs=db_registry,
        )
    except RehearsalRefused as refused:
        return _release_refusal(label, refused.code, refused.detail)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    verdicts = {(role, v.id): v for role, items in result.verdicts.items() for v in items}
    approvals = []
    for name, record in result.records.items():
        reasons = ",".join(record["reasons"]) or "-"
        print(f"{label} | {name} | {record['verdict']} | state={record['state']} | reasons={reasons}")
        for verdict in result.verdicts.get(name, ()):
            print(f"{label} | {name} | {verdict.line()}")
        if record["verdict"] in (BLOCK, APPROVAL_REQUIRED):
            # The operator's own data at a block or an approval: the comparison
            # findings with their capped examples, each value shown only under
            # the role's value rule (migration_rehearsal.operator_findings).
            for finding in result.findings.get(name, ()):
                where = f"{finding['object']}.{finding['column']}" if finding["column"] else finding["object"]
                step = (f"migration {int(finding['version']):03d}" if finding["version"] is not None
                        else "reference ADD")
                print(f"{label} | {name} | FINDING | {step} | {finding['code']} | {where} | "
                      f"count={finding['count']}")
                for example in finding["examples"]:
                    print(f"{label} | {name} | EXAMPLE | "
                          f"{json.dumps(example, sort_keys=True, ensure_ascii=False)}")
        for required in record["approvals_required"]:
            text = _approval_text(required, verdicts)
            number = len(approvals) + 1
            for line in text:
                print(f"{label} | APPROVAL {number} | {line}")
            approvals.append({"kind": required["kind"], "db": required["db"], "text": text,
                              "entry": approval_entry(required, record, attempt_id=receipt.get("attempt_id"),
                                                      tag=identity.tag, commit=identity.commit)})
    _emit_result({
        "command": label, "verdict": result.verdict,
        "rehearsals": [{"db": name, "record": record} for name, record in result.records.items()],
        "approvals": approvals,
    })
    return RELEASE_BLOCK if result.verdict == BLOCK else RELEASE_CLEAN


RELEASE_RECEIPT_CHECK_LABEL = "release-receipt-check"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def cmd_release_receipt_check(args: argparse.Namespace, db_registry: Mapping[str, DbSpec]) -> int:
    """The receipt the flow wrote still carries what the rehearsal returned.

    Reads the receipt (``--receipt``) and the rehearsal's own JSON result
    (``--rehearsal-result``, the last line ``release-rehearse`` printed, kept
    by the flow). Every record must still match its ``record_digest``; the
    receipt's ``rehearsals`` must equal the result's, and its ``approvals``
    the result's approval entries, as canonical JSON (a value changed on the
    way -- a type, a date, a float -- is a difference). Lines
    ``release-receipt-check | OK|MISMATCH | <what>``, then one JSON line.
    Opens no store, writes nothing. Exit 0 equal, 1 a mismatch, 3 refused.
    """
    from Gepetto.persistence.migration_rehearsal import record_digest

    label = RELEASE_RECEIPT_CHECK_LABEL
    documents = {}
    for name, value in (("receipt", args.receipt), ("rehearsal result", args.rehearsal_result)):
        try:
            documents[name] = json.loads(Path(value).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as error:
            return _release_refusal(label, "RECEIPT_CHECK_INPUT_UNREADABLE", f"{name} {value}: {error}")
        if not isinstance(documents[name], dict):
            return _release_refusal(label, "RECEIPT_CHECK_INPUT_UNREADABLE", f"{name} {value}: not a JSON object")
    receipt, result = documents["receipt"], documents["rehearsal result"]
    try:
        identity = release_identity()
    except ReleaseManifestError as error:
        return _release_refusal(label, "CANDIDATE_UNREADABLE", str(error))
    if identity is None or (receipt.get("tag"), receipt.get("commit")) != (identity.tag, identity.commit):
        return _release_refusal(label, "RECEIPT_OF_ANOTHER_RELEASE",
                                f"the receipt names {receipt.get('tag')!r} @ {receipt.get('commit')!r}")
    if result.get("command") != RELEASE_REHEARSE_LABEL or "refused" in result:
        return _release_refusal(label, "RECEIPT_CHECK_INPUT_UNREADABLE", "not a release-rehearse result")

    mismatches: list[str] = []
    rehearsals = receipt.get("rehearsals")
    for entry in rehearsals if isinstance(rehearsals, list) else []:
        record = entry.get("record") if isinstance(entry, dict) else None
        name = entry.get("db") if isinstance(entry, dict) else None
        if not isinstance(record, dict) or record_digest(record) != record.get("record_digest"):
            mismatches.append(f"RECORD_DIGEST: the {name} record does not match its record_digest")
    if _canonical(rehearsals) != _canonical(result.get("rehearsals")):
        mismatches.append("REHEARSALS_DIFFER: the receipt's rehearsals are not the ones the rehearsal returned")
    returned = [a.get("entry") for a in result.get("approvals") or [] if isinstance(a, dict)]
    if _canonical(receipt.get("approvals")) != _canonical(returned):
        mismatches.append("APPROVALS_DIFFER: the receipt's approvals are not the entries the rehearsal returned")
    for item in mismatches:
        print(f"{label} | MISMATCH | {item}")
    if not mismatches:
        print(f"{label} | OK | {len(rehearsals or [])} record(s) and {len(receipt.get('approvals') or [])} "
              "approval(s) as the rehearsal returned them")
    _emit_result({"command": label, "ok": not mismatches, "mismatches": mismatches})
    return RELEASE_BLOCK if mismatches else RELEASE_CLEAN


RELEASE_STORE_CHECK_LABEL = "release-store-check"


def _file_sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_source_problem(spec: DbSpec, snapshot: Path, sha256: str) -> str | None:
    """Why ``snapshot`` cannot be the restore source of ``spec``, or ``None``:
    present, the receipt's sha256, ``integrity_check`` and the role's identity
    stamp -- the last two on a byte copy outside the state root, so the
    snapshot itself is never opened with SQLite."""
    from contextlib import closing

    from Gepetto.persistence.identity import verify_identity

    if not snapshot.is_file():
        return f"snapshot {snapshot} is missing"
    actual = _file_sha256(snapshot)
    if actual != sha256:
        return f"snapshot {snapshot.name} has sha256 {actual}, the receipt names {sha256}"
    with tempfile.TemporaryDirectory(prefix="gepetto-store-check-") as tmp:
        copy = Path(tmp) / snapshot.name
        shutil.copyfile(snapshot, copy)
        try:
            with closing(connect_read(copy)) as conn:
                integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        except sqlite3.DatabaseError as error:
            return f"snapshot {snapshot.name} is not readable: {error}"
        if integrity != ["ok"]:
            return f"snapshot {snapshot.name} fails integrity_check: {'; '.join(integrity[:3])}"
        identity = verify_identity(copy, expected_role=spec.db_role, expected_owner=spec.schema_owner)
        if not identity.ok:
            return (f"snapshot {snapshot.name} is not a {spec.db_role}/{spec.schema_owner} store "
                    f"({identity.state.value}: {identity.reason})")
    return None


def _restored_store_problem(spec: DbSpec, sha256: str) -> str | None:
    """Why the live store of ``spec`` is not its snapshot's bytes, or ``None``.
    Reads the file's bytes only: no SQLite open, and a WAL beside it means the
    file alone is not the store's content."""
    db = Path(spec.db_path)
    if not db.is_file():
        return f"{db} is missing"
    for suffix in ("-wal", "-journal"):
        if db.with_name(db.name + suffix).exists():
            return f"{db.name}{suffix} exists beside the store; its file bytes are not its content"
    actual = _file_sha256(db)
    if actual != sha256:
        return f"{db.name} has sha256 {actual}, its snapshot {sha256}"
    return None


def cmd_release_store_check(args: argparse.Namespace, db_registry: Mapping[str, DbSpec]) -> int:
    """The way back's two proofs over a release receipt's stop-state snapshots.

    ``--sources`` (before the first restore): every registered role has one
    snapshot in the receipt, present, with the receipt's sha256, passing
    ``integrity_check`` and carrying the role's identity stamp (both on a byte
    copy). ``--restored`` (after the restores): every live store file equals
    its snapshot's sha256, with no ``-wal``/``-journal`` beside it. Opens no
    live store with SQLite, writes nothing. One line
    ``release-store-check | <db> | OK|FAIL | <detail>`` per role, a verdict
    line, then one JSON line. Exit 0 every role passes, 1 one fails, 3 refused.
    """
    label = RELEASE_STORE_CHECK_LABEL
    phase = "sources" if args.sources else "restored"
    try:
        receipt = json.loads(Path(args.receipt).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return _release_refusal(label, "RECEIPT_UNREADABLE", f"{args.receipt}: {error}")
    entries = receipt.get("snapshots") if isinstance(receipt, dict) else None
    if not isinstance(entries, list):
        return _release_refusal(label, "RECEIPT_UNREADABLE", f"{args.receipt}: no snapshots list")
    by_db: dict[str, list[dict]] = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("db"), str):
            by_db.setdefault(entry["db"], []).append(entry)
    roles = []
    for name in db_registry:
        found = by_db.get(name, [])
        entry = found[0] if len(found) == 1 else None
        if entry is None or not isinstance(entry.get("path"), str) or not isinstance(entry.get("sha256"), str):
            problem = f"the receipt names {len(found)} usable snapshot(s) for {name}, expected one"
        elif phase == "sources":
            problem = _snapshot_source_problem(db_registry[name], Path(entry["path"]), entry["sha256"])
        else:
            problem = _restored_store_problem(db_registry[name], entry["sha256"])
        ok = problem is None
        detail = (f"{entry['path']} sha256 {entry['sha256']}" if ok else problem)
        print(f"{label} | {name} | {'OK' if ok else 'FAIL'} | {detail}")
        roles.append({"db": name, "ok": ok, "detail": detail})
    passed = all(r["ok"] for r in roles)
    print(f"{label} | VERDICT | {'PASS' if passed else 'FAIL'} | {phase}")
    _emit_result({"command": label, "phase": phase, "passed": passed, "roles": roles})
    return RELEASE_CLEAN if passed else RELEASE_BLOCK


# ==========================================================================
# Command: release-identity (R-3 boot check)
# ==========================================================================

# The probe protocol a caller across a process boundary (the bootstrap) reads.
# A release root boots only on exit 0 WITH the OK line; exit 1 with the
# INVALID line is the readable R-3 stop; anything else is a failed probe.
RELEASE_OK_MARKER = "release | OK |"
RELEASE_INVALID_MARKER = "release | INVALID |"
RELEASE_DEV_MARKER = "release | DEV |"


def _report_release_identity(*, announce_dev: bool = False) -> int:
    """Print what the executing code is; ``1`` iff its manifest is invalid.

    A dev checkout (no manifest) prints nothing unless ``announce_dev``: in a
    boot report it is the ordinary case and not worth a line. The OK line ends
    with ``production=`` (``is_production_root``), which the bootstrap reads
    for its pane-title label across the process boundary (F162-29).
    """
    try:
        ident = release_identity()
    except ReleaseManifestError as error:
        print(f"{RELEASE_INVALID_MARKER} {error}", file=sys.stderr)
        print(
            "  this release root cannot be booted; re-materialize it or "
            "restore its release.json (R-3)",
            file=sys.stderr,
        )
        return 1
    if ident is not None:
        print(
            f"{RELEASE_OK_MARKER} tag={ident.tag} | commit={ident.commit} "
            f"| rehearsal={ident.rehearsal} | root={ident.root} "
            f"| production={is_production_root()}"
        )
    elif announce_dev:
        print(f"{RELEASE_DEV_MARKER} no release.json beside the executing code")
    return 0


def cmd_release_identity(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Read the release manifest beside the executing code (R-3).

    Exit 0 with the OK line on a release root, exit 0 with the DEV line on a
    checkout (no manifest), exit 1 with the INVALID line when a manifest
    exists and is not manifest v1.
    Reads one file; touches no database and no state root.
    """
    return _report_release_identity(announce_dev=True)


# ==========================================================================
# Command: lane-provision
# ==========================================================================

LANE_PROVISION_LABEL = "lane-provision"


def cmd_lane_provision(
    args: argparse.Namespace, db_registry: dict[str, DbSpec]
) -> int:
    """Build or resume this dev lane's state from its tracked sources.

    The lane is the executing code root (the directory ``release-identity``
    reads). Load the lane reference, plan, then print (``--dry-run``) or
    apply; with ``--reset-state`` preview the reset, read the typed
    confirmation and reset. Every rule is the lane modules' own: this handler
    only renders and reads the one confirmation line. Exit 0 for a COMPLETE
    result or a refusal-free dry run; 1 for any refusal or failed step.
    """
    from Gepetto.persistence.lane_provision import (
        LaneApplyRefused,
        LaneClass,
        LaneStateRefused,
        apply_lane_state,
        plan_lane_state,
    )
    from Gepetto.persistence.lane_reference import (
        LaneReferenceRefused,
        load_lane_reference,
    )
    from Gepetto.persistence.lane_reset import LaneResetRefused

    label = LANE_PROVISION_LABEL
    lane = release_manifest_path().parent
    try:
        reference = load_lane_reference(lane, Path(args.machine_config), lane)
        if args.reset_state:
            return _lane_reset(args, lane, reference)
        plan = plan_lane_state(lane, reference)
        print(f"{label} | PLAN | {plan.lane_class.value} | lane={plan.lane_root}")
        for step in plan.steps:
            print(f"{label} | STEP | {step.kind.value} | {', '.join(step.targets)}")
        if args.dry_run:
            print(f"{label} | DRY-RUN | nothing written")
            return 0
        result = apply_lane_state(plan, reference)
    except (LaneReferenceRefused, LaneStateRefused, LaneApplyRefused,
            LaneResetRefused) as refused:
        _print_lane_refusal(refused)
        return 1
    outcome = ("noop" if result.noop
               else "built" if result.initial_class is LaneClass.EMPTY else "resumed")
    print(f"{label} | APPLIED | {outcome} | {result.final.lane_class.value}")
    return 0


def _print_lane_refusal(refused) -> None:
    label = LANE_PROVISION_LABEL
    step = getattr(refused, "step", None)
    where = f" | step={step.value}" if step is not None else ""
    print(
        f"{label} | REFUSED | {refused.code.value}{where} | "
        f"{refused.subject} | {refused.detail}",
        file=sys.stderr,
    )
    for point in getattr(refused, "restore_points", ()):
        print(f"{label} | RESTORE-POINT | {point}", file=sys.stderr)


def _lane_reset(args, lane: Path, reference) -> int:
    """``lane-provision --reset-state``: preview, refusals, the typed line, reset.

    Raises the lane modules' refusals to the caller, which renders them.
    """
    from Gepetto.persistence.lane_reset import plan_lane_reset, reset_lane_state

    label = LANE_PROVISION_LABEL
    plan = plan_lane_reset(lane, reference)
    print(f"{label} | RESET-PLAN | lane={plan.lane_root}")
    for store in plan.replaced:
        state = "present" if store.present else "absent"
        print(f"{label} | REPLACE | {store.role} | {store.db_path} | {state}")
    topology = ("moved aside as .pre-reset.<UTC time>" if plan.topology_present
                else "absent")
    print(f"{label} | REPLACE | topology | {plan.topology_target} | {topology}")
    print(f"{label} | KEEP | {', '.join(plan.kept)}")
    print(f"{label} | DROPPED | clients | "
          f"{', '.join(plan.dropped_client_ids) or 'none'}")
    print(f"{label} | DROPPED | profiles | "
          f"{', '.join(plan.dropped_profile_ids) or 'none'}")
    for step in plan.rebuild_steps:
        print(f"{label} | STEP | {step.kind.value} | {', '.join(step.targets)}")
    print(f"{label} | NOTE | stop this lane first (gepetto stop)")
    if plan.refusals:
        for refused in plan.refusals:
            _print_lane_refusal(refused)
        return 1
    if args.dry_run:
        print(f"{label} | DRY-RUN | nothing written")
        return 0
    try:
        line = input(f"{label} | CONFIRM | type '{plan.confirmation}' to replace "
                     f"Registry and Governance: ")
    except (EOFError, OSError):
        line = ""
    result = reset_lane_state(plan, reference, confirmation=line.rstrip("\r\n"))
    for point in result.pre_reset:
        print(f"{label} | SNAPSHOT | pre_reset | {point}")
    if result.topology_aside is not None:
        print(f"{label} | MOVED | topology | {result.topology_aside}")
    print(f"{label} | APPLIED | reset | {result.applied.final.lane_class.value}")
    for point in result.post_reset:
        print(f"{label} | SNAPSHOT | post_reset | {point}")
    return 0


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

    The MK resilience policy is loaded once. If only the hardcoded fail-closed
    fallback is available (policy file missing/invalid), preflight REFUSES to
    auto-repair \u2014 acting without the authoritative breaker thresholds and boot
    disposition would be repairing without the constitution \u2014 and exits ``3``
    without touching any DB. Otherwise it runs bounded, capability-gated,
    fail-closed recovery per DB and aggregates: exit ``0`` iff every DB is
    bootable afterwards, ``1`` if any is not.

    It NEVER resets the circuit breaker (no ``--reset-breaker`` here): a tripped
    breaker means repeated boot-time failure, which *must* be an explicit
    operator action via ``recover --db <n> --reset-breaker`` after the root
    cause is fixed. ``--dry-run`` classifies and plans all DBs, mutating nothing.

    Per-class disposition is inherited verbatim from ``plan_recovery``;
    preflight only loops and aggregates, adding no repair logic. No auto-migrate
    and no auto-create at boot in v1 \u2014 schema drift and arm-less DBs (e.g.
    access) fail closed with an operator ``migrate up`` command.

    A ``boot_gate=False`` DB (assessment) is only observed: one
    ``NOT_BOOT_GATED`` line, no recovery or migration, never in the exit code;
    the summary counts it apart from the checked ones.

    ``--release`` (the release-mode start) never restores unattended: a DB
    whose plan is a restore is reported with its ``recover`` command and
    counts as not bootable, nothing written. Every other action is unchanged.
    """
    release = getattr(args, "release", False)
    # R-3, first and before any DB is touched: a release root whose manifest
    # cannot be read is not a host to boot. A dev checkout has no manifest and
    # carries on unchanged.
    if _report_release_identity() != 0:
        return 1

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

    all_specs = [db_registry[name] for name in sorted(db_registry)]
    specs = [spec for spec in all_specs if spec.boot_gate]
    observed = [spec for spec in all_specs if not spec.boot_gate]
    worst = 0
    for spec in specs:
        # Semantic family runs once per boot, on the governance leg only (never
        # the registry leg -> no double-execute). Skipped under policy fallback.
        checks, ctx, cleanup = (), None, lambda: None
        if (spec.db_role == "governance" and not fallback
                and spec.manifest_path is not None):
            checks, ctx, cleanup = _startup_semantic(spec, db_registry)
        try:
            worst = max(worst, _preflight_one(
                spec, policy, dry_run=args.dry_run, release=release,
                semantic_checks=checks, semantic_context=ctx))
        finally:
            cleanup()

    # Not-boot-gated DBs: observed after the gated ones, no recovery, no
    # migration, no say in ``worst``.
    for spec in observed:
        _observe_one(spec, policy)

    mode = "DRY-RUN" if args.dry_run else "preflight"
    print(
        f"{mode} | {len(specs)} DB(s) checked, {len(observed)} observed "
        f"| exit={worst}"
    )
    return worst


_RESTORE_ACTIONS = frozenset(
    {RecoveryAction.RESTORE_SNAPSHOT, RecoveryAction.RESTORE_SEED}
)


def _dry_run_verdict(plan, context: RecoveryContext) -> tuple[bool, str]:
    """What a dry run prints for ``plan``: a RESTORE_SNAPSHOT plan boots only
    with a source the live run would find (``qualify_restore_source``, read
    only); every other plan as planned."""
    if plan.action is RecoveryAction.RESTORE_SNAPSHOT:
        return qualify_restore_source(context)
    return plan.boots, plan.reason


def _preflight_one(
    spec: DbSpec, policy: ResiliencePolicy, *, dry_run: bool,
    release: bool = False, semantic_checks=(), semantic_context=None,
) -> int:
    """Recover (or, in dry-run, plan) one DB. Print its block; return 0/1.

    ``0`` = (dry-run: would be) bootable; ``1`` = not. Driven by the all-DB
    preflight loop and never resets the breaker. In dry-run the exit reflects
    the *plan* disposition (``plan.boots``); execute-time source availability
    is only discovered on a live run. Semantic checks (governance leg only) are
    forwarded to classify.

    ``release`` executes the very plan it vetted (``execute_recovery_plan``),
    so a restore cannot slip in through a second classification.
    """
    try:
        expected = _expected_version(spec)
    except MigrationError as e:
        print(f"{spec.name} | ERROR | {e}", file=sys.stderr)
        return 1

    context = _recovery_context(spec, expected)

    if not (dry_run or release):
        return _render_recovery_result(spec.name, recover_database(
            context, policy,
            semantic_checks=semantic_checks, semantic_context=semantic_context,
        ))

    result = classify(
        spec.db_path, expected_version=expected,
        db_role=spec.db_role, schema_owner=spec.schema_owner,
        policy=policy, db_name=spec.name,
        semantic_checks=semantic_checks, semantic_context=semantic_context,
    )
    plan = plan_recovery(result, context.capability)
    if release and plan.action in _RESTORE_ACTIONS:
        # stderr: the campaign shows the tail of the report, and the operator
        # needs the command, not the summary line.
        print(
            f"{spec.name} | REFUSED | action={plan.action.value} "
            "| a release start never restores unattended",
            file=sys.stderr,
        )
        print(f"  reason: {plan.reason}", file=sys.stderr)
        print(
            f"  recovery: python -m Gepetto.persistence recover --db {spec.name}",
            file=sys.stderr,
        )
        return 1
    if dry_run:
        boots, reason = _dry_run_verdict(plan, context)
        print(
            f"{spec.name} | DRY-RUN | action={plan.action.value} "
            f"| boots={boots}"
        )
        print(f"  reason: {reason}")
        if plan.recovery_command:
            print(f"  recovery: {plan.recovery_command}")
        return 0 if boots else 1
    return _render_recovery_result(
        spec.name, execute_recovery_plan(plan, context, policy)
    )


# ==========================================================================
# Command: snapshot (manual current-version restore-point producer)
# ==========================================================================


def cmd_snapshot(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Write a verified current-version snapshot of one DB on demand.

    The steady-state snapshot producer. It fills the snapshot-restore arm that
    ``recover``/``preflight`` consume but the pre-migration hook structurally
    cannot supply in steady state: a pre-migration snapshot carries the
    *previous* schema version, so it is never a current-version restore point
    (the temporal paradox). For governance \u2014 snapshot-only, no seed arm in v1 \u2014
    this command is the *only* way to give recovery something to restore from.

    Snapshots ONLY a healthy, current-version, correctly-stamped DB (``classify``
    == OK) and refuses otherwise: snapshotting a damaged/drifted/wrong-identity
    DB would mint a poisoned restore point (never snapshot an unexpected state).
    Exit 0 on success; 1 if the DB is not OK or the snapshot could not be taken.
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
# Command: restore (operator rollback to a named snapshot)
# ==========================================================================


def _os_user() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return "unknown"


def cmd_restore(args: argparse.Namespace, db_registry: dict[str, DbSpec]) -> int:
    """Put a named snapshot in place of one DB (``restore_from_snapshot``).

    The operator rollback ``recover`` deliberately is not: any direction, a
    healthy DB, an explicit snapshot. Every gate runs before any write; a
    downgrade needs ``--allow-downgrade``; never migrates. ``--dry-run``
    prints the validations and the plan and writes nothing. Exit 0 on success
    (or a dry run whose gates all pass); 1 when refused or a write step failed.
    """
    actor = args.actor or f"operator:{_os_user()}"
    try:
        report = restore_from_snapshot(
            args.db, args.snapshot, actor=actor, registry=db_registry,
            allow_downgrade=args.allow_downgrade, dry_run=args.dry_run,
        )
    except RestoreRefused as e:
        print(f"{args.db} | restore REFUSED | {e}", file=sys.stderr)
        return 1
    except RecoveryMechanicError as e:
        print(f"{args.db} | restore FAILED | {e} (the live state was saved first)",
              file=sys.stderr)
        return 1

    mode = "DRY-RUN" if report.dry_run else "restored"
    print(
        f"{report.db_name} | restore {mode} | v{report.live_version} -> "
        f"v{report.snapshot_version}" + (" (downgrade)" if report.downgrade else "")
        + f" | actor={report.actor}"
    )
    for check in report.validations:
        print(f"  ok: {check}")
    if report.sidecars_removed:
        verb = "would remove" if report.dry_run else "removed"
        print(f"  sidecars {verb}: {', '.join(report.sidecars_removed)}")
    if report.dry_run:
        print("  would: pre_restore snapshot -> fold+remove sidecars -> replace -> verify")
        return 0
    print(f"  source: {report.snapshot}")
    if report.pre_restore_snapshot is not None:
        print(f"  pre-restore snapshot: {report.pre_restore_snapshot}")
    if report.preserved is not None:
        print(f"  preserved live file: {report.preserved}")
    print(f"  verified: integrity ok, schema v{report.final_version}")
    return 0


# ==========================================================================
# Argparse
# ==========================================================================


def _build_parser(db_registry: Mapping[str, DbSpec]) -> argparse.ArgumentParser:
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
            "release-identity, release-migrate, release-build, release-preview, release-rehearse, "
            "release-receipt-check, release-store-check, lane-provision, "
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
    p_preflight.add_argument(
        "--release",
        action="store_true",
        help=(
            "Release-mode start: a planned snapshot/seed restore is never "
            "executed; the DB is reported with its recover command and does "
            "not boot."
        ),
    )

    # --- release-identity -------------------------------------------------
    p_release = subparsers.add_parser(
        "release-identity",
        help="Read the release manifest beside the executing code (R-3).",
        description=(
            "Print the release identity of the executing code, or a DEV line "
            "on a checkout without release.json. Exit 0 either way; exit 1 "
            "when a release.json exists and is not a valid manifest v1 -- the "
            "boot stops on that (R-3). Reads one file, touches no DB."
        ),
    )

    # --- release-migrate --------------------------------------------------
    p_release_migrate = subparsers.add_parser(
        RELEASE_MIGRATE_LABEL,
        help="Migrate the productive stores of this release and add its "
             "reference IDs (release flow only).",
        description=(
            "Authorize once against the release lock, its receipt and the "
            "rehearsal records, re-check what the release depends on and "
            "prove every store it writes equals its snapshot; then migrate "
            "every pending store in registry order with a pre-migration "
            "snapshot, then add the release's Governance clients, then its "
            "Registry profiles. Stops at the first failure; one line per "
            "store and per added ID. Exit 0 when nothing failed."
        ),
    )
    p_release_migrate.add_argument(
        "--release-lock", required=True, metavar="TOKEN",
        help="The token of the release lock this run belongs to.",
    )

    # --- release-build ----------------------------------------------------
    p_release_build = subparsers.add_parser(
        RELEASE_BUILD_LABEL,
        help="Build this capable candidate's store generation (release flow only).",
        description=(
            "Before SWITCH, under the release lock: copy the frozen source "
            "into this release's own generation, migrate and add references "
            "there, check conformity, take one snapshot per role, and record "
            "it COMPLETE. One line per step; exit 0 COMPLETE, 1 refused or "
            "failed (the generation then stays BUILDING)."
        ),
    )
    p_release_build.add_argument(
        "--release-lock", required=True, metavar="TOKEN",
        help="The token of the release lock this run belongs to.",
    )

    # --- release-preview / -rehearse / -receipt-check / -store-check -------
    p_preview = subparsers.add_parser(
        RELEASE_PREVIEW_LABEL,
        help="What this release would change, from the two release trees and the instance files.",
        description=(
            "Store-free preview before STOP: BLOCK / WARN / INFO lines per role, "
            "then one JSON line. Opens no store, writes nothing. Exit 0 nothing "
            "blocks, 1 a definite block, 3 refused."
        ),
    )
    p_preview.add_argument("--outgoing-root", required=True, metavar="DIR",
                           help="The outgoing release tree (<ProdRoot>\\releases\\<id>), absolute.")
    p_preview.add_argument("--instance-dir", metavar="DIR",
                           help="The instance directory (default: resolve_instance_dir()).")
    p_rehearse = subparsers.add_parser(
        RELEASE_REHEARSE_LABEL,
        help="The final rehearsal over the receipt's snapshots, on scratch copies.",
        description=(
            "Rehearse migrations and reference ADDs of every role on copies of the "
            "receipt's snapshots; per role and per ID one line, per required "
            "approval its text and receipt entry, then one JSON line. Opens no live "
            "store. Exit 0 PASS / APPROVAL_REQUIRED / NO-CHANGE, 1 BLOCK, 3 refused."
        ),
    )
    p_rehearse.add_argument("--receipt", required=True, metavar="FILE", help="The release receipt.")
    p_rehearse.add_argument("--outgoing-root", required=True, metavar="DIR",
                            help="The outgoing release tree, absolute.")
    p_rehearse.add_argument("--scratch-dir", required=True, metavar="DIR",
                            help="Absolute scratch directory outside the code root and any productive state root.")
    p_rehearse.add_argument("--instance-dir", metavar="DIR",
                            help="The instance directory (default: resolve_instance_dir()).")
    p_receipt_check = subparsers.add_parser(
        RELEASE_RECEIPT_CHECK_LABEL,
        help="Prove the receipt carries the rehearsal's records and approvals unchanged.",
        description=(
            "Every record in the receipt matches its record_digest, and the receipt's "
            "rehearsals and approvals equal the rehearsal's own result; one line per "
            "mismatch, then one JSON line. Opens no store. Exit 0 equal, 1 mismatch, 3 refused."
        ),
    )
    p_receipt_check.add_argument("--receipt", required=True, metavar="FILE", help="The release receipt.")
    p_receipt_check.add_argument("--rehearsal-result", required=True, metavar="FILE",
                                 help="The JSON line release-rehearse printed last.")
    p_store_check = subparsers.add_parser(
        RELEASE_STORE_CHECK_LABEL,
        help="The way back's proofs over a release receipt's stop-state snapshots.",
        description=(
            "--sources: every registered role's snapshot in the receipt is present, has "
            "the receipt's sha256, passes integrity_check and carries the role's stamp. "
            "--restored: every live store file equals its snapshot's sha256. Opens no "
            "live store with SQLite, writes nothing. Exit 0 pass, 1 fail, 3 refused."
        ),
    )
    p_store_check.add_argument("--receipt", required=True, metavar="FILE", help="The release receipt.")
    phase = p_store_check.add_mutually_exclusive_group(required=True)
    phase.add_argument("--sources", action="store_true", help="Prove the snapshots before the first restore.")
    phase.add_argument("--restored", action="store_true", help="Prove each live store equals its snapshot.")

    # --- lane-provision ---------------------------------------------------
    p_lane = subparsers.add_parser(
        LANE_PROVISION_LABEL,
        help="Build or resume this dev lane's four stores.",
        description=(
            "Compose the lane reference from the tracked sources and "
            "--machine-config, plan the lane of the executing code root, then "
            "apply the plan (or only print it with --dry-run). Never touches a "
            "production root or another lane. Exit 0 when the lane ends "
            "COMPLETE or a dry run plans without refusal; 1 on any refusal "
            "or failed step."
        ),
    )
    p_lane.add_argument(
        "--machine-config", required=True,
        help="Absolute machine-config directory (topology + placement files).")
    p_lane.add_argument(
        "--dry-run", action="store_true",
        help="Plan and print the due steps; write nothing.")
    p_lane.add_argument(
        "--reset-state", action="store_true",
        help="Replace Registry and Governance of this lane and rebuild them "
             "(preview, typed confirmation, pre/post_reset snapshots).")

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

    # --- restore ----------------------------------------------------------
    p_restore = subparsers.add_parser(
        "restore",
        help="Put a named snapshot in place of a DB (operator rollback).",
        description=(
            "Restore one database from an explicit snapshot file -- the "
            "operator rollback (e.g. of a forward migration) that `recover` "
            "does not do. Validates the snapshot (SQLite header, "
            "integrity_check, schema version, the DB's role/owner identity), "
            "refuses while any process holds the DB, takes a pre_restore "
            "snapshot, removes the -wal/-shm sidecars, replaces atomically and "
            "re-verifies. A snapshot older than the live DB needs "
            "--allow-downgrade. Never migrates. Exit 0 on success, 1 when "
            "refused or failed."
        ),
    )
    p_restore.add_argument(
        "--db", choices=db_choices, required=True, help="Which configured DB to restore.")
    p_restore.add_argument(
        "--snapshot", type=Path, required=True, metavar="PATH",
        help="The snapshot file to restore (e.g. a pre_migration snapshot).")
    p_restore.add_argument(
        "--allow-downgrade", action="store_true",
        help="Allow a snapshot whose schema version is older than the live DB.")
    p_restore.add_argument(
        "--dry-run", action="store_true",
        help="Run every validation and print the plan; write nothing.")
    p_restore.add_argument(
        "--actor", default=None,
        help="Who restores (logged; default operator:<user>).")

    # Dispatch binding: each leaf carries its handler as ``func``; main() calls
    # args.func(args, db_registry). migrate binds on the ``up`` LEAF, never on
    # the ``migrate`` group parent -- bare ``migrate`` must still fail via the
    # required-subparser error, not an AttributeError on a missing func.
    # resilience-policy-check's handler takes no db_registry, so an adapter
    # absorbs it (the handler signature is unchanged).
    p_status.set_defaults(func=cmd_status)
    p_up.set_defaults(func=cmd_migrate_up)
    p_adopt.set_defaults(func=cmd_adopt)
    p_seed.set_defaults(func=cmd_seed)
    p_stamp.set_defaults(func=cmd_stamp)
    p_rpc.set_defaults(func=lambda args, db_registry: cmd_resilience_policy_check(args))
    p_export.set_defaults(func=cmd_export_baseline)
    p_recover.set_defaults(func=cmd_recover)
    p_preflight.set_defaults(func=cmd_preflight)
    p_release.set_defaults(func=cmd_release_identity)
    p_release_migrate.set_defaults(func=cmd_release_migrate)
    p_release_build.set_defaults(func=cmd_release_build)
    p_preview.set_defaults(func=cmd_release_preview)
    p_rehearse.set_defaults(func=cmd_release_rehearse)
    p_receipt_check.set_defaults(func=cmd_release_receipt_check)
    p_store_check.set_defaults(func=cmd_release_store_check)
    p_lane.set_defaults(func=cmd_lane_provision)
    p_snapshot.set_defaults(func=cmd_snapshot)
    p_restore.set_defaults(func=cmd_restore)

    return parser


# ==========================================================================
# Productive-state guard
# ==========================================================================

# The commands that open no store at all: `release-identity` reads one
# manifest and resolves the state root, `resilience-policy-check` reads the
# MK policy file. Every other command opens a DB, and none of those opens is
# write-free: `connect_read` is an ordinary `sqlite3.connect` (no `mode=ro`),
# and the last connection to a WAL DB folds the `-wal` into the file and
# deletes the sidecars on close. `status` and every `--dry-run` are guarded
# for that reason, not only the commands that mean to write. The four release
# commands open no live store either: `release-preview` reads two release
# trees and the instance files, `release-rehearse` reads the receipt's
# snapshots as bytes and opens only its own copies in scratch (refused under a
# productive marker by the rehearsal itself), `release-receipt-check` reads
# JSON files, and `release-store-check` hashes store bytes and opens only byte
# copies of the snapshots with SQLite.
WRITE_FREE_COMMANDS = frozenset({
    "release-identity", "resilience-policy-check", RELEASE_PREVIEW_LABEL, RELEASE_REHEARSE_LABEL,
    RELEASE_RECEIPT_CHECK_LABEL, RELEASE_STORE_CHECK_LABEL,
})


def touched_store_paths(
    args: argparse.Namespace, db_registry: Mapping[str, DbSpec]
) -> list[Path]:
    """Every store path the parsed command may open.

    The `--db` spec, or every registered DB when the command takes none (the
    loops in `status`/`stamp`/`preflight`); the registry when a governance DB
    is in scope (its semantic gate reads the registry as counterpart); and the
    explicit `restore --snapshot` file.
    """
    db = getattr(args, "db", None)
    names = [db] if db is not None else sorted(db_registry)
    specs = [db_registry[name] for name in names]
    paths = [spec.db_path for spec in specs]
    if "registry" in db_registry and "registry" not in names and any(
        spec.db_role == "governance" for spec in specs
    ):
        paths.append(db_registry["registry"].db_path)
    snapshot = getattr(args, "snapshot", None)
    if snapshot is not None:
        paths.append(Path(snapshot))
    return paths


def admission_refusal(
    args: argparse.Namespace, db_registry: Mapping[str, DbSpec]
) -> MarkedStateRefused | None:
    """The first touched store path ``state_root.admit_state_path`` refuses.

    Guards the CLI before any handler runs; a direct library call is guarded
    by the framework opens themselves. Nothing is cached.
    """
    if args.command in WRITE_FREE_COMMANDS or args.command == RELEASE_BUILD_LABEL:
        return None
    for path in touched_store_paths(args, db_registry):
        try:
            admit_state_path(path)
        except MarkedStateRefused as refusal:
            return refusal
    return None


# ==========================================================================
# Entry point
# ==========================================================================


def main(
    argv: list[str] | None = None,
    *,
    db_registry: dict[str, DbSpec] | None = None,
) -> int:
    """CLI entry point.

    Tests inject a ``tmp_path`` db_registry; production uses the module
    default. Exit 0 success, 1 operational failure, 2 argparse usage error.
    """
    registry: Mapping[str, DbSpec] = (
        _DEFAULT_DB_REGISTRY if db_registry is None else db_registry
    )

    parser = _build_parser(registry)
    args = parser.parse_args(argv)

    label = " ".join(
        part for part in (args.command, getattr(args, "migrate_command", None))
        if part
    )
    # A capable tree builds a store generation instead (BL-195): release-migrate
    # refuses it first, before any store is opened or even admitted.
    if args.command == RELEASE_MIGRATE_LABEL and _capable_tree():
        print(f"{label} | REFUSED | {RELEASE_BUILD_REQUIRED} | this release tree is capable "
              f"of store generations: its stores are built with {RELEASE_BUILD_LABEL}, "
              f"never migrated in place", file=sys.stderr)
        return 1
    # One guard for every handler, before any store is touched. release-build
    # is admitted only by its own build context (opened by its handler).
    refusal = admission_refusal(args, registry)
    if refusal is not None:
        print(
            f"{label} | REFUSED | {refusal.code} | {refusal.path} {refusal.detail}",
            file=sys.stderr,
        )
        return 1

    # Every leaf parser bound its handler as ``func`` in _build_parser; the
    # required command/migrate_command subparsers guarantee a leaf (and thus a
    # func) is always selected, so argparse errors out (exit 2) on a bare/unknown
    # command before we get here. A framework open the guard did not foresee,
    # or an admitted store found absent, refuses with the same line shape.
    try:
        return args.func(args, registry)
    except MarkedStateError as error:
        print(
            f"{label} | REFUSED | {error.code} | {error.path} {error.detail}",
            file=sys.stderr,
        )
        return 1
