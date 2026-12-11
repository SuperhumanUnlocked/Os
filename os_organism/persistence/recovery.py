"""
Recovery orchestration.

The consumer side of the resilience stack: ``startup_integrity.classify``
says *what* is wrong; this module decides *what to do* and does it, bounded
by the MK policy's circuit breaker and never destroying diagnosis. It is
service-shaped — no ``print``/argparse/exit-codes in the core, so the CLI
(today) and a future service-boot caller share one path.

The decision tree (only the least-destructive disposition that preserves
diagnosis):

  ok                      -> none (boots)
  missing_empty           -> restore precedence (snapshot-first, seed fallback)
  file_header_corruption  -> preserve corrupt file, then restore precedence
  schema_drift            -> migrate (NOT restore — a migratable DB is recoverable)
  non_authoritative_db    -> fail-closed (restoring would overwrite the WRONG DB)
  cross_db_fk / data_drift / semantic_unavailable -> semantic; boot per policy

So exactly two classes drive a restore: ``missing_empty`` and
``file_header_corruption``. Everything else routes to migrate or fail-closed.

**Restore-time revalidation = the definition of "validated snapshot".** There
is no persisted sidecar manifest (deliberate concept deviation, open
topic): a snapshot is restore-eligible iff, *now*, it is readable + valid
SQLite + ``integrity_check`` ok + L0 role/owner match + schema version ==
the current code expectation. A stale pre-migration snapshot fails the
version check and is skipped — this is what makes governance snapshot-restore
safe across schema changes.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from os_organism.persistence._db import (
    applied_schema_version,
    checkpoint_wal,
    connect_read,
    remove_wal_sidecars,
)
from os_organism.persistence.db_registry import DbSpec
from os_organism.persistence.identity import stamp_identity, verify_identity
from os_organism.persistence.migration_admission import (
    LOCK_NAME,
    RECOVERY_UNDER_RELEASE_LOCK,
    AdmissionRefused,
    RecoveryAuthority,
    authorize_qualified_recovery,
)
from os_organism.persistence.resilience_policy import BootDecision, ResiliencePolicy
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.snapshot import (
    SnapshotError,
    list_snapshots,
    snapshot_database,
)
from os_organism.persistence.startup_integrity import (
    IntegrityCategory,
    StartupIntegrityResult,
    classify,
)
from os_organism.persistence.state_root import (
    PRODUCTIVE_RELEASE_INSTRUCTION,
    production_identity,
    productive_marker,
    productive_missing_command,
    productive_missing_hint,
)

logger = logging.getLogger(__name__)

# Classes that drive an actual restore (vs migrate / fail-closed / none).
_RESTORE_CLASSES = frozenset({"missing_empty", "file_header_corruption"})
# Owner-semantic classes: disposition read from policy, never a restore.
_DEFERRED_SEMANTIC_CLASSES = frozenset({
    "cross_db_fk_inconsistency", "data_drift", "semantic_validation_unavailable"})


class RecoveryAction(StrEnum):
    """The disposition chosen for a classified DB."""
    NONE = "none"                      # ok — no recovery
    RESTORE_SNAPSHOT = "restore_snapshot"  # snapshot-first restore precedence
    RESTORE_SEED = "restore_seed"      # seed fallback (precedence resolves to seed)
    MIGRATE = "migrate"                # schema drift — operator migration, not restore
    FAIL_CLOSED = "fail_closed"        # do not boot, do not restore; operator must act


@dataclass(frozen=True)
class RecoveryCapability:
    """Which restore arms a DB has (v1 capability matrix).

    registry: snapshot + seed. governance: snapshot only (no seed in v1,
    awaits BL-062). access / others: neither (identity stamp only) -> a fault
    routes straight to fail-closed.
    """
    db_name: str
    snapshot_restore: bool
    seed_restore: bool
    # The DB lies under a marked productive state root: a missing or empty
    # store there is lost, not new, and the automat never creates it.
    productive_state: bool = False
    # The operator's ``recover``: a missing productive store is planned onto
    # the role's arms (snapshot, then seed) instead of failing closed.
    operator: bool = False


@dataclass(frozen=True)
class SnapshotCandidate:
    """One snapshot file plus its restore-time revalidation verdict."""
    path: Path
    valid: bool
    reason: str


@dataclass(frozen=True)
class RecoveryPlan:
    """The pure decision for a classified DB (no I/O performed yet).

    ``action`` is what to attempt. ``boots`` is whether the system would boot
    *if the action succeeds* (restore/none -> True; migrate/fail-closed ->
    False). ``recovery_command`` carries the operator instruction for the
    non-automatable paths. ``failure_class`` is echoed for rendering/panic.
    """
    action: RecoveryAction
    failure_class: str | None
    reason: str
    boots: bool
    recovery_command: str | None = None


def plan_recovery(
    result: StartupIntegrityResult, capability: RecoveryCapability
) -> RecoveryPlan:
    """Map a classification + capability onto a recovery plan. Pure, no I/O.

    The restore *precedence* (snapshot-first, then seed) is resolved at
    execute time against what actually validates on disk; the plan only picks
    the entry action. For a restore class with no restore capability at all,
    the plan is fail-closed (nothing to restore from).
    """
    fc = result.failure_class

    if result.category is IntegrityCategory.OK:
        return RecoveryPlan(RecoveryAction.NONE, fc, "DB is OK.", boots=True)

    if result.category is IntegrityCategory.OPERATOR_SETUP:
        # needs_adoption / unstamped: a deployment state, not damage. Not
        # auto-recoverable — the operator onboards/stamps the DB.
        return RecoveryPlan(
            RecoveryAction.FAIL_CLOSED, None,
            f"operator setup required ({result.setup_state}); not auto-recoverable.",
            boots=False, recovery_command=result.recovery_command,
        )

    # INTEGRITY_FAULT below.
    has_arm = capability.snapshot_restore or capability.seed_restore
    if fc == "missing_empty" and capability.productive_state and not (capability.operator and has_arm):
        # A migration never creates a productive store; the boot never rebuilds
        # one. The operator recovers it (arms) or restores a named snapshot.
        return RecoveryPlan(
            RecoveryAction.FAIL_CLOSED, fc,
            f"{result.db_path} is missing on a productive state root and is "
            f"never created at start; "
            f"{productive_missing_hint(capability.db_name, recovery_arm=has_arm)}",
            boots=False,
            recovery_command=productive_missing_command(capability.db_name, recovery_arm=has_arm),
        )
    if fc in _RESTORE_CLASSES:
        if capability.snapshot_restore or capability.seed_restore:
            return RecoveryPlan(
                RecoveryAction.RESTORE_SNAPSHOT, fc,
                "restore precedence: newest valid snapshot, then seed fallback "
                f"if available (snapshot={capability.snapshot_restore}, "
                f"seed={capability.seed_restore}).",
                boots=True,
            )
        return RecoveryPlan(
            RecoveryAction.FAIL_CLOSED, fc,
            f"{fc}: no restore capability for {capability.db_name}; fail-closed.",
            boots=False, recovery_command=result.recovery_command,
        )

    if fc == "schema_drift":
        # A schema-drifted DB is recoverable by migration; restoring would
        # discard live state. Route to the operator migration command -- for a
        # productive store that is a release, never `migrate up`.
        return RecoveryPlan(
            RecoveryAction.MIGRATE, fc,
            "schema drift — run the migration; restore is not the remedy.",
            boots=False,
            recovery_command=(PRODUCTIVE_RELEASE_INSTRUCTION if capability.productive_state
                              else result.recovery_command),
        )

    if fc == "non_authoritative_db":
        # L0 identity fault: this is the WRONG DB. Restoring over it would
        # destroy a possibly-fine authoritative DB elsewhere. Never restore.
        return RecoveryPlan(
            RecoveryAction.FAIL_CLOSED, fc,
            "L0 identity fault — wrong/swapped DB; never restore over it.",
            boots=False, recovery_command=result.recovery_command,
        )

    if fc in _DEFERRED_SEMANTIC_CLASSES:
        # Disposition read from policy, not guessed: boot=no fails closed;
        # else absorbed degraded (CONDITIONAL adds the verify hint).
        rule = result.rule
        if rule.boot is BootDecision.NO:
            return RecoveryPlan(
                RecoveryAction.FAIL_CLOSED, fc,
                f"{fc}: policy boot=no; operator action required.",
                boots=False, recovery_command=result.recovery_command,
            )
        conditional = rule.boot is BootDecision.CONDITIONAL
        return RecoveryPlan(
            RecoveryAction.NONE, fc,
            f"{fc}: degraded, no restore; policy boot={rule.boot.value}"
            + ("; verify before relying on data." if conditional else "."),
            boots=True,
            recovery_command=result.recovery_command if conditional else None,
        )

    # Policy gradient is total: an unknown class is a bug, not a config gap — fail closed.
    return RecoveryPlan(
        RecoveryAction.FAIL_CLOSED, fc,
        f"unknown failure_class {fc!r}; refusing to guess.",
        boots=False, recovery_command=result.recovery_command,
    )


# ==========================================================================
# Restore-time revalidation (read-only) — the "validated snapshot" definition
# ==========================================================================


def revalidate_snapshot(
    path: Path,
    *,
    expected_version: int,
    expected_role: str,
    expected_owner: str,
) -> SnapshotCandidate:
    """Restore-time revalidation of a single snapshot (read-only).

    The universal safety clause, applied per candidate BEFORE it may overwrite
    a live DB: readable + valid SQLite + ``integrity_check`` ok + schema
    version == ``expected_version`` + L0 role/owner match. Any miss yields an
    invalid candidate with a sachliche reason; the scan then tries the next.
    """
    # Open once: integrity_check + schema version. DatabaseError => snapshot unusable.
    try:
        with closing(connect_read(path)) as conn:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
            version = applied_schema_version(conn)
    except sqlite3.DatabaseError as e:
        return SnapshotCandidate(path, False, f"not readable / not SQLite: {e}")
    if rows != [("ok",)]:
        detail = "; ".join(str(r[0]) for r in rows[:5])
        return SnapshotCandidate(path, False, f"integrity_check failed: {detail}")

    # Schema-version gate: skips stale pre-migration snapshots.
    if version != expected_version:
        return SnapshotCandidate(
            path, False,
            f"schema version {version} != expected {expected_version}",
        )

    # 3. L0 identity: never restore a snapshot of the wrong role/owner.
    identity = verify_identity(
        path, expected_role=expected_role, expected_owner=expected_owner
    )
    if not identity.ok:
        return SnapshotCandidate(
            path, False, f"identity {identity.state.value}: {identity.reason}"
        )

    return SnapshotCandidate(path, True, "valid")


def scan_restore_candidates(
    snapshot_dir: str | Path,
    stem: str,
    *,
    expected_version: int,
    expected_role: str,
    expected_owner: str,
) -> list[SnapshotCandidate]:
    """Revalidate all snapshots of ``stem``, newest-first (read-only).

    Returns every candidate with its verdict (not just the first valid one) so
    the caller and ``--dry-run`` can show what was found and why a newer one
    was skipped. The first ``valid`` entry is the one execute will restore.
    """
    return [
        revalidate_snapshot(
            path,
            expected_version=expected_version,
            expected_role=expected_role,
            expected_owner=expected_owner,
        )
        for path in list_snapshots(snapshot_dir, stem)
    ]


def first_valid(candidates: list[SnapshotCandidate]) -> SnapshotCandidate | None:
    """Return the newest valid candidate, or ``None`` if none validate."""
    return next((c for c in candidates if c.valid), None)


# ==========================================================================
# Execution contracts
# ==========================================================================


class RecoveryMechanicError(RuntimeError):
    """A restore mechanic (copy/replace/migrate/import) failed mid-operation."""


class PreserveIncomplete(RecoveryMechanicError):
    """The raw preserve of a live store could not be taken completely: the
    replace or rebuild it guards does not begin, and no copy is left."""


@dataclass(frozen=True)
class SeedRestoreOutcome:
    """Result of an owner seed import: ``ok`` + a sachliche ``detail``."""
    ok: bool
    detail: str


class SeedRestore(Protocol):
    """Owner-supplied seed import into a schema-ready DB (EC injects this).

    The orchestrator rebuilds the schema (migrate) and stamps identity first;
    this callback only loads the curated baseline data. Keeps persistence free
    of any EC import — the CLI layer wires the concrete registry callback.
    """
    def __call__(self, db_path: Path) -> SeedRestoreOutcome: ...


@dataclass(frozen=True)
class BreakerState:
    """Circuit-breaker counter, persisted in an off-DB sidecar.

    ``attempts`` recovery attempts within the current window starting at
    ``window_start`` (ISO); ``tripped`` once attempts exceed the policy max.
    """
    attempts: int
    window_start: str | None
    tripped: bool


@dataclass(frozen=True)
class RecoveryContext:
    """Everything ``recover_database`` needs, resolved from a DbSpec by the CLI.

    Primitives, not a DbSpec, so a future service-boot caller can build one
    without the CLI's registry. ``seed_restore`` is ``None`` for DBs with no
    seed arm (governance v1, access).
    """
    db_path: Path
    db_name: str
    db_role: str
    schema_owner: str
    expected_version: int
    snapshot_dir: Path
    migrations_dir: Path
    capability: RecoveryCapability
    seed_restore: SeedRestore | None = None


@dataclass(frozen=True)
class RecoveryResult:
    """Outcome of an executed recovery plan.

    ``success`` means the DB is now bootable (restored + verified, or already
    OK). ``action_taken`` is what actually happened (may differ from the
    plan's entry action when precedence falls through snapshot -> seed).
    ``source`` is the snapshot/seed used; ``preserved`` the saved old file;
    ``panic_marker`` is set when the breaker tripped or a marker blocked the
    run.
    """
    plan: RecoveryPlan
    success: bool
    action_taken: RecoveryAction
    detail: str
    source: Path | None = None
    preserved: Path | None = None
    panic_marker: Path | None = None
    breaker: BreakerState | None = None
    recovery_command: str | None = None


# ==========================================================================
# Circuit breaker + panic marker (off-DB sidecars)
# ==========================================================================


def _ts(now: datetime) -> str:
    return now.strftime("%Y%m%dT%H%M%SZ")


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _breaker_path(db_path: Path, db_name: str) -> Path:
    """Breaker sidecar next to the DB — NOT inside it (the DB may be the
    corrupt thing)."""
    return db_path.parent / f"recovery_breaker.{db_name}.json"


def _panic_path(db_path: Path, db_name: str) -> Path:
    return db_path.parent / f"PANIC_recovery.{db_name}.marker"


def _load_breaker(path: Path) -> BreakerState:
    """Read the breaker sidecar. Missing/unreadable = fresh (0 attempts)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return BreakerState(0, None, False)
    return BreakerState(
        attempts=int(data.get("attempts", 0)),
        window_start=data.get("window_start"),
        tripped=bool(data.get("tripped", False)),
    )


def _save_breaker(path: Path, state: BreakerState) -> None:
    path.write_text(
        json.dumps({
            "attempts": state.attempts,
            "window_start": state.window_start,
            "tripped": state.tripped,
        }),
        encoding="utf-8",
    )


def _tick_breaker(
    state: BreakerState, policy: ResiliencePolicy, now: datetime
) -> BreakerState:
    """Register one recovery attempt; return the updated state.

    Attempts older than ``window_minutes`` are forgotten (a fresh window
    opens). ``tripped`` once attempts exceed ``max_attempts`` in the window —
    that is the loop guard: a DB that keeps failing recovery stops auto-trying.
    """
    cb = policy.circuit_breaker
    window_start = state.window_start
    attempts = state.attempts
    if window_start is not None:
        elapsed_min = (
            now - datetime.fromisoformat(window_start)
        ).total_seconds() / 60.0
        if elapsed_min > cb.window_minutes:
            window_start = None
            attempts = 0
    if window_start is None:
        window_start = now.isoformat()
        attempts = 0
    attempts += 1
    return BreakerState(attempts, window_start, attempts > cb.max_attempts)


def _reset_breaker(breaker_path: Path, panic_path: Path) -> None:
    """Clear the counter and any panic marker (recovery succeeded / override)."""
    _safe_unlink(breaker_path)
    _safe_unlink(panic_path)


def _store_directory_problem(db_path: Path) -> str | None:
    """Make a missing store directory -- the one directory ``<state root>/<role>``,
    never its parents -- or say why not. ``None`` when the directory is there."""
    directory = db_path.parent
    if directory.is_dir():
        return None
    root = directory.parent
    if not root.is_dir():
        return (f"the state root {root} of {db_path.name} does not exist; nothing was "
                "created and nothing restored")
    try:
        directory.mkdir()
    except OSError as error:
        return (f"the store directory {directory} could not be created "
                f"({type(error).__name__}: {error}); nothing was restored")
    return None


def _write_panic(
    path: Path,
    *,
    db_name: str,
    failure_class: str | None,
    detail: str,
    recovery_command: str | None,
    now: datetime,
) -> None:
    """Write the panic marker: auto-recovery stays halted while it exists."""
    path.write_text(
        json.dumps({
            "db_name": db_name,
            "failure_class": failure_class,
            "detail": detail,
            "recovery_command": recovery_command,
            "written_at": now.isoformat(),
        }, indent=2),
        encoding="utf-8",
    )


# ==========================================================================
# Restore mechanics (destructive — the universal safety clause)
# ==========================================================================


#: The sidecars a raw preserve keeps beside the main file, when present.
_PRESERVED_SIDECARS = ("-wal", "-shm", "-journal")


def _copy_raw(source: Path, target: Path) -> None:
    """One file, byte for byte. No SQLite open, so nothing is folded."""
    shutil.copy2(source, target)


def _preserve_raw(db_path: Path, *, corruption: bool, now: datetime) -> Path | None:
    """Keep a live store as it is, before anything can change it.

    The main file and every sidecar present (``-wal``, ``-shm``,
    ``-journal``) are copied byte for byte -- no SQLite open, so no WAL is
    folded and no sidecar dropped -- to ``<db>.corrupt.<ts>`` (on corruption,
    else ``<db>.pre-recover.<ts>``) and ``<that name>-wal`` / ``-shm`` /
    ``-journal`` beside it: the names SQLite itself pairs, so the preserved
    set opens as the store was. Every copy must have its source's size.
    Otherwise every copy made here is removed and ``PreserveIncomplete``
    names the file: the caller does not begin its replace or rebuild. A
    missing or empty main file preserves nothing (``None``).
    """
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    suffix = "corrupt" if corruption else "pre-recover"
    preserved = db_path.with_name(f"{db_path.name}.{suffix}.{_ts(now)}")
    members = [(db_path, preserved)] + [
        (db_path.with_name(db_path.name + side), preserved.with_name(preserved.name + side))
        for side in _PRESERVED_SIDECARS
        if db_path.with_name(db_path.name + side).exists()
    ]
    made: list[Path] = []
    try:
        for source, target in members:
            made.append(target)
            _copy_raw(source, target)
            copied, expected = target.stat().st_size, source.stat().st_size
            if copied != expected:
                raise PreserveIncomplete(
                    f"{target.name} has {copied} bytes, {source.name} has {expected}")
    except (OSError, PreserveIncomplete) as error:
        for path in made:
            _safe_unlink(path)
        detail = error if isinstance(error, PreserveIncomplete) else f"{type(error).__name__}: {error}"
        raise PreserveIncomplete(
            f"the live store and its sidecars could not be preserved ({detail}); "
            "nothing was replaced") from error
    return preserved


def _safe_replace(
    target: Path,
    source: Path,
    *,
    corruption: bool,
    expected_version: int,
    expected_role: str,
    expected_owner: str,
    now: datetime,
    staging: Path | None = None,
    preserve: bool = True,
) -> Path | None:
    """Binary snapshot restore under the universal safety clause.

    Preserve the live store raw (``_preserve_raw``: the main file as
    ``.corrupt.<ts>`` on corruption, else ``.pre-recover.<ts>``, and every
    sidecar beside it) -> copy the source into a temp in the target dir ->
    revalidate the temp -> atomically replace the target -> re-verify the
    target. Returns the preserved path (``None`` if nothing live to preserve,
    or ``preserve=False``: the caller took the raw preserve itself, before
    its own first access). Raises ``PreserveIncomplete`` before anything is
    replaced when the preserve is incomplete, ``RecoveryMechanicError`` on
    any later failure, live store already saved.

    The preserve is the first step that touches the live files and opens no
    SQLite connection: a corrupt store's ``-wal`` is kept as it was (a fold
    would need a readable file). The ``source`` copy needs no such care:
    snapshots are produced by ``VACUUM INTO``, which always writes a
    standalone, fully-checkpointed file with no sidecars.
    """
    preserved = _preserve_raw(target, corruption=corruption, now=now) if preserve else None

    # A productive store stages at its recovery authority's replacement path.
    tmp = staging or target.with_name(f"{target.name}.restore-tmp.{_ts(now)}")
    try:
        shutil.copy2(source, tmp)
    except OSError as e:
        _safe_unlink(tmp)
        raise RecoveryMechanicError(f"could not stage snapshot copy: {e}") from e

    verdict = revalidate_snapshot(
        tmp, expected_version=expected_version,
        expected_role=expected_role, expected_owner=expected_owner,
    )
    if not verdict.valid:
        _safe_unlink(tmp)
        raise RecoveryMechanicError(
            f"staged snapshot copy failed revalidation: {verdict.reason}"
        )

    os.replace(tmp, target)  # atomic on the same filesystem

    # The replaced-away file may have left a -wal/-shm pair behind. They belong
    # to the OLD database; beside the restored one they are at best noise and
    # at worst a stale-WAL hazard. Drop them before anything reopens the DB.
    remove_wal_sidecars(target)

    final = revalidate_snapshot(
        target, expected_version=expected_version,
        expected_role=expected_role, expected_owner=expected_owner,
    )
    if not final.valid:
        raise RecoveryMechanicError(
            f"target failed post-restore verification: {final.reason}"
        )
    return preserved


def _seed_rebuild(
    context: RecoveryContext, corruption: bool, now: datetime, authority: RecoveryAuthority,
) -> Path | None:
    """Seed restore of a productive store: build first, then replace.

    The new store is built at the authority's replacement path beside the
    live one -- migrate (the runner provisions exactly that path), stamp, seed
    import, WAL fold, revalidation -- while the live file and its sidecars
    stay untouched. Only a replacement that validates is put in place: the
    live store is preserved raw (``.corrupt`` / ``.pre-recover`` and its
    sidecars, ``_preserve_raw``), the replacement moved over it atomically,
    and the old sidecars dropped. A failed build, or an incomplete preserve,
    removes the replacement and leaves the live store as it was.
    """
    db_path = context.db_path
    build = authority.replacement
    try:
        MigrationRunner(build, context.migrations_dir, authority=authority).migrate_up()
        stamp_identity(build, db_role=context.db_role, schema_owner=context.schema_owner,
                       created_from="recovery")
        if context.seed_restore is None:  # defensive; caller gates on capability
            raise RecoveryMechanicError("no seed-restore callback supplied")
        outcome = context.seed_restore(build)
        if not outcome.ok:
            raise RecoveryMechanicError(f"seed import failed: {outcome.detail}")
        if not checkpoint_wal(build):
            raise RecoveryMechanicError("the rebuilt store's WAL could not be folded")
        verdict = revalidate_snapshot(
            build, expected_version=context.expected_version,
            expected_role=context.db_role, expected_owner=context.schema_owner,
        )
        if not verdict.valid:
            raise RecoveryMechanicError(f"the rebuilt store failed revalidation: {verdict.reason}")
    except Exception as e:  # noqa: BLE001 - any build failure leaves the live store as it was
        _safe_unlink(build)
        remove_wal_sidecars(build)
        if isinstance(e, RecoveryMechanicError):
            raise
        raise RecoveryMechanicError(f"seed rebuild failed: {e}") from e
    remove_wal_sidecars(build)

    # The build never touched the live files; the raw preserve is the first
    # step that does. An incomplete preserve drops the build: no replace.
    try:
        preserved = _preserve_raw(db_path, corruption=corruption, now=now)
    except PreserveIncomplete:
        _safe_unlink(build)
        remove_wal_sidecars(build)
        raise
    os.replace(build, db_path)
    remove_wal_sidecars(db_path)
    return preserved


def _seed_fallback(
    context: RecoveryContext, corruption: bool, now: datetime
) -> Path | None:
    """Two-stage seed restore: preserve+clear -> migrate (schema) -> stamp ->
    seed import. Unmarked stores only; a productive store is rebuilt by
    ``_seed_rebuild`` (build first, then replace).

    A seed carries only curated data, so the schema is rebuilt first. A freshly
    migrated DB is unstamped and the seed import enforces L0 identity, so the
    DB is stamped before the import. Raises ``RecoveryMechanicError`` on any
    stage failure (live file already preserved).

    WAL awareness: same as ``_safe_replace`` — the raw preserve of the main
    file and its sidecars comes first (an incomplete one unlinks nothing), and
    the sidecars are cleared after unlinking the main file so ``migrate_up``
    builds the fresh DB with no stale WAL beside it.
    """
    db_path = context.db_path
    preserved = _preserve_raw(db_path, corruption=corruption, now=now)
    _safe_unlink(db_path)  # fresh start so migrate builds a clean schema
    remove_wal_sidecars(db_path)

    # Stage 1: schema. Fresh DB -> no pre-migration snapshot is taken.
    try:
        MigrationRunner(db_path, context.migrations_dir).migrate_up()
    except Exception as e:  # noqa: BLE001 - any migration failure aborts recovery
        raise RecoveryMechanicError(f"schema rebuild (migrate) failed: {e}") from e

    # A recovered DB must carry its identity before the seed import's L0 gate.
    stamp_identity(
        db_path, db_role=context.db_role, schema_owner=context.schema_owner,
        created_from="recovery",
    )

    # Stage 2: curated data.
    if context.seed_restore is None:  # defensive; caller gates on capability
        raise RecoveryMechanicError("no seed-restore callback supplied")
    outcome = context.seed_restore(db_path)
    if not outcome.ok:
        raise RecoveryMechanicError(f"seed import failed: {outcome.detail}")
    return preserved


# ==========================================================================
# Orchestration: execute + recover
# ==========================================================================


def qualify_restore_source(context: RecoveryContext) -> tuple[bool, str]:
    """Whether a RESTORE_SNAPSHOT plan would find a source, for a dry run.

    Read-only, in ``execute_recovery_plan``'s order: a panic marker halts;
    the newest valid snapshot (the same scan and revalidation, on snapshot
    files only); then a wired seed arm; else nothing to restore from. It
    creates and changes nothing and opens no live store. Not evaluated: the
    breaker counter, a productive store's ``authorize_qualified_recovery``,
    and whether a seed import would succeed. Returns ``(boots, reason)``.
    """
    panic = _panic_path(context.db_path, context.db_name)
    if panic.exists():
        return False, f"panic marker {panic} present; auto-recovery halted"
    if context.capability.snapshot_restore:
        valid = first_valid(scan_restore_candidates(
            context.snapshot_dir, context.db_path.stem,
            expected_version=context.expected_version,
            expected_role=context.db_role, expected_owner=context.schema_owner,
        ))
        if valid is not None:
            return True, f"newest valid snapshot {valid.path.name}"
    if context.capability.seed_restore and context.seed_restore is not None:
        return True, "seed fallback, no valid snapshot"
    return False, "no valid snapshot and no seed fallback"


def execute_recovery_plan(
    plan: RecoveryPlan,
    context: RecoveryContext,
    policy: ResiliencePolicy,
    *,
    now: datetime | None = None,
    reset_breaker: bool = False,
) -> RecoveryResult:
    """Execute a recovery plan — the destructive counterpart to plan_recovery.

    Non-restore actions (none/migrate/fail_closed) report without touching the
    DB or breaker. A restore action runs the breaker gate, then the precedence:
    newest valid snapshot -> seed fallback (if the DB has that arm) ->
    fail-closed + panic marker. ``reset_breaker`` clears a prior trip + marker
    first (the operator's 'I fixed the cause' override).

    A productive store's restore first needs ``authorize_qualified_recovery``
    (missing or corrupt, verified on a copy; production root; no release
    lock). Without it the result is FAIL_CLOSED with the refusal code in its
    detail, before the breaker reset or any write. With it the snapshot arm
    stages at the authority's replacement path and the seed arm builds there
    first (``_seed_rebuild``).
    """
    now = now or datetime.now(timezone.utc)
    db_path = context.db_path
    breaker_path = _breaker_path(db_path, context.db_name)
    panic_path = _panic_path(db_path, context.db_name)

    # A productive store is restored only under a qualified-recovery
    # authority, decided before the breaker or either arm writes anything.
    authority: RecoveryAuthority | None = None
    if context.capability.productive_state and plan.action is RecoveryAction.RESTORE_SNAPSHOT:
        try:
            authority = authorize_qualified_recovery(_spec_of(context), plan.failure_class)
        except AdmissionRefused as refusal:
            return RecoveryResult(
                plan, success=False, action_taken=RecoveryAction.FAIL_CLOSED,
                detail=f"{refusal.code}: {refusal.detail}",
                recovery_command=plan.recovery_command,
            )

    if reset_breaker:
        _reset_breaker(breaker_path, panic_path)

    if plan.action is RecoveryAction.NONE:
        return RecoveryResult(
            plan, success=True, action_taken=RecoveryAction.NONE,
            detail=plan.reason,
        )
    if plan.action is RecoveryAction.MIGRATE:
        return RecoveryResult(
            plan, success=False, action_taken=RecoveryAction.MIGRATE,
            detail=plan.reason, recovery_command=plan.recovery_command,
        )
    if plan.action is RecoveryAction.FAIL_CLOSED:
        return RecoveryResult(
            plan, success=False, action_taken=RecoveryAction.FAIL_CLOSED,
            detail=plan.reason, recovery_command=plan.recovery_command,
        )

    # RESTORE_SNAPSHOT: the precedence path. Breaker gate first.
    if panic_path.exists():
        return RecoveryResult(
            plan, success=False, action_taken=RecoveryAction.FAIL_CLOSED,
            panic_marker=panic_path,
            detail="panic marker present; auto-recovery halted. Fix the cause, "
                   "then `recover --reset-breaker`.",
        )

    def cannot_write(detail: str) -> RecoveryResult:
        return RecoveryResult(
            plan, success=False, action_taken=RecoveryAction.FAIL_CLOSED,
            detail=detail, recovery_command=plan.recovery_command,
        )

    # The breaker, the panic marker and every arm write beside the store: a
    # missing store directory is made here -- after the authority decided,
    # this one directory only, inside a state root that exists.
    directory_problem = _store_directory_problem(db_path)
    if directory_problem is not None:
        return cannot_write(directory_problem)
    breaker = _tick_breaker(_load_breaker(breaker_path), policy, now)
    try:
        _save_breaker(breaker_path, breaker)
    except OSError as error:
        return cannot_write(f"the breaker sidecar {breaker_path} could not be written "
                            f"({type(error).__name__}: {error}); nothing was restored")
    if breaker.tripped:
        try:
            _write_panic(
                panic_path, db_name=context.db_name,
                failure_class=plan.failure_class,
                detail="circuit breaker exhausted; recovery attempts bounded.",
                recovery_command=plan.recovery_command, now=now,
            )
        except OSError as error:
            return cannot_write(f"circuit breaker exhausted; the panic marker {panic_path} could not "
                                f"be written ({type(error).__name__}: {error})")
        return RecoveryResult(
            plan, success=False, action_taken=RecoveryAction.FAIL_CLOSED,
            panic_marker=panic_path, breaker=breaker,
            detail="circuit breaker exhausted; panic marker written.",
        )

    corruption = plan.failure_class == "file_header_corruption"

    # Step 1: newest valid snapshot.
    if context.capability.snapshot_restore:
        candidates = scan_restore_candidates(
            context.snapshot_dir, db_path.stem,
            expected_version=context.expected_version,
            expected_role=context.db_role,
            expected_owner=context.schema_owner,
        )
        valid = first_valid(candidates)
        if valid is not None:
            try:
                preserved = _safe_replace(
                    db_path, valid.path, corruption=corruption,
                    expected_version=context.expected_version,
                    expected_role=context.db_role,
                    expected_owner=context.schema_owner, now=now,
                    staging=None if authority is None else authority.replacement,
                )
            except RecoveryMechanicError as e:
                return RecoveryResult(
                    plan, success=False,
                    action_taken=RecoveryAction.RESTORE_SNAPSHOT,
                    breaker=breaker, detail=f"snapshot restore failed: {e}",
                )
            _reset_breaker(breaker_path, panic_path)
            return RecoveryResult(
                plan, success=True,
                action_taken=RecoveryAction.RESTORE_SNAPSHOT,
                source=valid.path, preserved=preserved,
                detail=f"restored from snapshot {valid.path.name}.",
            )

    # Step 2: seed fallback (only if this DB has that arm).
    if context.capability.seed_restore and context.seed_restore is not None:
        try:
            preserved = (_seed_fallback(context, corruption, now) if authority is None
                         else _seed_rebuild(context, corruption, now, authority))
        except RecoveryMechanicError as e:
            return RecoveryResult(
                plan, success=False, action_taken=RecoveryAction.RESTORE_SEED,
                breaker=breaker, detail=f"seed fallback failed: {e}",
            )
        _reset_breaker(breaker_path, panic_path)
        return RecoveryResult(
            plan, success=True, action_taken=RecoveryAction.RESTORE_SEED,
            preserved=preserved,
            detail="restored from committed seed baseline.",
        )

    # Step 3: nothing to restore from -> fail-closed + panic.
    try:
        _write_panic(
            panic_path, db_name=context.db_name, failure_class=plan.failure_class,
            detail="no valid snapshot and no seed fallback available.",
            recovery_command=plan.recovery_command, now=now,
        )
    except OSError as error:
        return cannot_write(f"no valid snapshot and no seed fallback; the panic marker {panic_path} "
                            f"could not be written ({type(error).__name__}: {error})")
    return RecoveryResult(
        plan, success=False, action_taken=RecoveryAction.FAIL_CLOSED,
        panic_marker=panic_path, breaker=breaker,
        detail="no valid snapshot and no seed fallback; manual recovery required.",
        recovery_command=plan.recovery_command,
    )


def _spec_of(context: RecoveryContext) -> DbSpec:
    return DbSpec(
        name=context.db_name, db_path=context.db_path, migrations_dir=context.migrations_dir,
        seeds_dir=None, db_role=context.db_role, schema_owner=context.schema_owner,
    )


def refuse_under_release_lock(db_path: str | Path) -> None:
    """Raise ``RECOVERY_UNDER_RELEASE_LOCK`` for a productive store while a release runs.

    Checked first by ``recover`` and ``restore`` (dry runs included), before
    any read that could fold a ``-wal``. Unmarked stores, and code that is not
    the production root (the admission refuses it on its first open), pass.
    """
    path = Path(db_path)
    if productive_marker(path) is None:
        return
    identity = production_identity()
    if identity is None:
        return
    lock = identity.root.parent.parent / LOCK_NAME
    if os.path.lexists(lock):
        raise AdmissionRefused(
            RECOVERY_UNDER_RELEASE_LOCK, path,
            f"a release holds {lock}; recover and restore wait until it ends",
        )


def recover_database(
    context: RecoveryContext,
    policy: ResiliencePolicy,
    *,
    now: datetime | None = None,
    reset_breaker: bool = False,
    semantic_checks=(),
    semantic_context=None,
) -> RecoveryResult:
    """Orchestrate classify -> plan -> execute for one DB.

    The single entry point the CLI (today) and a future service-boot caller
    share. Read-only classification decides the action; execution is bounded
    by the breaker and never overwrites without preserving. Optional semantic
    checks are forwarded to classify (governance leg only).
    """
    result = classify(
        context.db_path,
        expected_version=context.expected_version,
        db_role=context.db_role,
        schema_owner=context.schema_owner,
        policy=policy,
        db_name=context.db_name,
        semantic_checks=semantic_checks,
        semantic_context=semantic_context,
    )
    plan = plan_recovery(result, context.capability)
    return execute_recovery_plan(
        plan, context, policy, now=now, reset_breaker=reset_breaker,
    )


# ==========================================================================
# Operator restore: one named snapshot, any direction (BL-165 AP-7, F165-02)
# ==========================================================================
#
# ``recover_database`` restores only what the CODE expects (the exact-version
# rule) and only for a damaged DB; it never rolls a healthy DB back. Rolling a
# forward migration back means putting a NAMED older snapshot in place while
# the DB is healthy -- an operator decision, so it is this explicit entry and
# never part of the automat. It runs the same restore mechanic
# (``_safe_replace``) after its own gates, and it never migrates.

_SQLITE_HEADER = b"SQLite format 3\x00"
_SIDECAR_SUFFIXES = ("-wal", "-shm")
PRE_RESTORE_TAG = "pre_restore"


class RestoreRefused(RuntimeError):
    """A restore was refused before anything was written."""


@dataclass(frozen=True)
class RestoreReport:
    """What ``restore_from_snapshot`` checked and did.

    ``validations`` lists every gate that passed, in order. On a dry run
    nothing was written: ``pre_restore_snapshot``, ``preserved`` and
    ``final_version`` are ``None``, ``sidecars_removed`` lists the sidecars a
    real run would remove.
    """
    db_name: str
    db_path: Path
    snapshot: Path
    snapshot_version: int
    live_version: int | None
    downgrade: bool
    dry_run: bool
    actor: str
    validations: tuple[str, ...]
    sidecars_removed: tuple[str, ...]
    pre_restore_snapshot: Path | None = None
    preserved: Path | None = None
    final_version: int | None = None


def _resolve_spec(db: "str | Path", registry):
    """The registry entry for a DB name, or for the path one names."""
    if isinstance(db, str) and db in registry:
        return registry[db]
    wanted = Path(db).resolve()
    for name in registry:
        spec = registry[name]
        if Path(spec.db_path).resolve() == wanted:
            return spec
    raise RestoreRefused(f"{db!r} is not a registered database")


def _sidecars(db_path: Path) -> list[Path]:
    return [
        db_path.with_name(db_path.name + suffix)
        for suffix in _SIDECAR_SUFFIXES
        if db_path.with_name(db_path.name + suffix).exists()
    ]


def held_by_a_process(path: Path) -> bool:
    """Whether any process has ``path`` open (Windows) or holds an SQLite lock
    on it (every platform).

    Windows: an exclusive ``CreateFileW`` (share mode 0) fails with a sharing
    violation while ANY handle is open -- an idle SQLite connection included.
    It opens no SQLite connection, so it cannot fold a WAL into the file. The
    caller holds no handle at probe time, so a violation is someone else.
    Elsewhere: ``BEGIN EXCLUSIVE`` without a busy timeout fails while another
    connection reads or writes; a POSIX process holding an idle connection
    takes no lock and is not detected. Public: ``lane_provision`` probes a
    lane's stores with it.
    """
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel32.CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                           wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                           wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        generic_read, open_existing, sharing_violation = 0x80000000, 3, 32
        handle = create(str(path), generic_read, 0, None, open_existing, 0, None)
        if handle in (None, wintypes.HANDLE(-1).value):
            return ctypes.get_last_error() == sharing_violation
        kernel32.CloseHandle(handle)
        return False
    if path.name.endswith(_SIDECAR_SUFFIXES):
        return False
    try:
        conn = sqlite3.connect(str(path), timeout=0, isolation_level=None)
        try:
            conn.execute("BEGIN EXCLUSIVE")
            conn.execute("ROLLBACK")
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return True
    except sqlite3.DatabaseError:
        return False  # not a database: no SQLite lock to hold
    return False


def _read_version(path: Path) -> tuple[list, int | None]:
    with closing(connect_read(path)) as conn:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        return rows, applied_schema_version(conn)


def _live_version(db_path: Path, scratch: Path) -> int | None:
    """The live DB's schema version, read from a copy of the file and its
    ``-wal``: opening the live file would fold and delete that WAL on close
    -- a write, before the lock probe and on a dry run. ``None`` when the
    copy does not read as a versioned database."""
    scratch.mkdir()
    copy = scratch / db_path.name
    try:
        shutil.copy2(db_path, copy)
        wal = db_path.with_name(db_path.name + "-wal")
        if wal.exists():
            shutil.copy2(wal, copy.with_name(copy.name + "-wal"))
        return _read_version(copy)[1]
    except (OSError, sqlite3.DatabaseError):
        return None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def restore_from_snapshot(
    db: "str | Path",
    snapshot_path: str | Path,
    *,
    actor: str,
    registry,
    allow_downgrade: bool = False,
    dry_run: bool = False,
    now: datetime | None = None,
) -> RestoreReport:
    """Put a named snapshot in place of a registered DB (operator rollback).

    ``db`` is a name in ``registry`` (the ``db_registry`` mapping the caller
    holds -- the CLI passes ``DEFAULT_DB_REGISTRY``) or the path of one of its
    DBs. Gates, all before any write:
    the snapshot is a file with the SQLite header, passes ``integrity_check``,
    carries a readable schema version and the DB's L0 identity (role/owner);
    it is not older than the live DB unless ``allow_downgrade``; no process
    holds the DB or its sidecars. Then: the raw ``.pre-recover`` preserve of
    the live file and its sidecars (``_preserve_raw``, before anything opens
    the live file; an incomplete one is a refusal and leaves no copy), a
    verified ``pre_restore`` snapshot of the live DB, the ``-wal``/``-shm``
    sidecars folded and removed (the WAL of the old file must not replay
    into the restored one), ``_safe_replace`` (staged copy revalidated,
    atomic replace, sidecars dropped, target re-verified), and a final read
    of integrity and version. Never migrates. Raises ``RestoreRefused`` when
    a gate or the preserve fails (nothing replaced; a gate failure writes
    nothing) and ``RecoveryMechanicError`` when a later write step fails (the
    live state was saved first).
    """
    if not actor or not actor.strip():
        raise RestoreRefused("an actor is required")
    now = now or datetime.now(timezone.utc)
    spec = _resolve_spec(db, registry)
    db_path = Path(spec.db_path)
    refuse_under_release_lock(db_path)  # before the first read of anything
    snapshot = Path(snapshot_path)
    passed: list[str] = [f"registered database {spec.name!r} ({db_path})"]

    # --- the snapshot ----------------------------------------------------
    if not snapshot.is_file():
        raise RestoreRefused(f"snapshot {snapshot} is not a file")
    if snapshot.resolve() == db_path.resolve():
        raise RestoreRefused("the snapshot is the live database itself")
    with open(snapshot, "rb") as fh:
        if fh.read(len(_SQLITE_HEADER)) != _SQLITE_HEADER:
            raise RestoreRefused(f"snapshot {snapshot.name} has no SQLite header")
    passed.append("snapshot SQLite header")
    try:
        rows, snap_version = _read_version(snapshot)
    except sqlite3.DatabaseError as e:
        raise RestoreRefused(f"snapshot {snapshot.name} is not readable: {e}") from e
    if rows != [("ok",)]:
        raise RestoreRefused(
            f"snapshot integrity_check failed: {'; '.join(str(r[0]) for r in rows[:5])}")
    passed.append("snapshot integrity_check ok")
    if snap_version is None:
        raise RestoreRefused(f"snapshot {snapshot.name} carries no schema version")
    passed.append(f"snapshot schema version {snap_version}")
    identity = verify_identity(
        snapshot, expected_role=spec.db_role, expected_owner=spec.schema_owner)
    if not identity.ok:
        raise RestoreRefused(
            f"snapshot is not a {spec.db_role}/{spec.schema_owner} database "
            f"({identity.state.value}: {identity.reason})")
    passed.append(f"snapshot identity {spec.db_role}/{spec.schema_owner}")

    # --- the live DB -----------------------------------------------------
    sidecars = _sidecars(db_path)  # before anything opens the DB
    live_exists = db_path.exists() and db_path.stat().st_size > 0
    live_version = None
    if live_exists:
        with tempfile.TemporaryDirectory(prefix="restore-probe-") as tmp:
            live_version = _live_version(db_path, Path(tmp) / "live")
    downgrade = live_version is not None and snap_version < live_version
    if downgrade and not allow_downgrade:
        raise RestoreRefused(
            f"snapshot v{snap_version} is older than the live DB v{live_version}; "
            "a downgrade needs allow_downgrade")
    passed.append(
        f"direction v{live_version} -> v{snap_version}"
        + (" (downgrade allowed)" if downgrade else ""))

    for path in [db_path, *sidecars]:
        if path.exists() and held_by_a_process(path):
            raise RestoreRefused(f"{path.name} is held by a running process; stop it first")
    passed.append("no process holds the database")

    planned = RestoreReport(
        db_name=spec.name, db_path=db_path, snapshot=snapshot,
        snapshot_version=snap_version, live_version=live_version,
        downgrade=downgrade, dry_run=True, actor=actor.strip(),
        validations=tuple(passed), sidecars_removed=tuple(p.name for p in sidecars),
    )
    if dry_run:
        return planned

    # --- write: preserve, clear the sidecars, replace, verify ------------
    # The raw preserve comes before the pre_restore snapshot: that snapshot's
    # open of the live file can fold its -wal on close.
    try:
        preserved = _preserve_raw(db_path, corruption=False, now=now)
    except PreserveIncomplete as e:
        raise RestoreRefused(str(e)) from e
    pre_restore = None
    if live_exists:
        try:
            pre_restore = snapshot_database(
                db_path, db_path.parent / "snapshots",
                tag=PRE_RESTORE_TAG, schema_version=live_version)
        except SnapshotError as e:
            raise RestoreRefused(
                f"no pre-restore snapshot of the live DB ({e}); use `recover` "
                "for a damaged database") from e
    if not checkpoint_wal(db_path):
        raise RestoreRefused("the live WAL could not be folded; a reader still holds it")
    remove_wal_sidecars(db_path)
    left = _sidecars(db_path)
    if left:
        raise RestoreRefused(f"sidecars could not be removed: {[p.name for p in left]}")

    logger.warning(
        "restore %s from %s (v%s -> v%s) by %s", spec.name, snapshot.name,
        live_version, snap_version, actor.strip())
    _safe_replace(
        db_path, snapshot, corruption=False, expected_version=snap_version,
        expected_role=spec.db_role, expected_owner=spec.schema_owner, now=now,
        preserve=False,
    )
    rows, final_version = _read_version(db_path)
    if rows != [("ok",)] or final_version != snap_version:
        raise RecoveryMechanicError(
            f"restored DB failed its final check (integrity {rows[:1]}, "
            f"version {final_version})")
    return replace(
        planned, dry_run=False, pre_restore_snapshot=pre_restore,
        preserved=preserved, final_version=final_version,
    )
