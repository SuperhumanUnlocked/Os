"""Snapshot-copy migration rehearsal for one store, ending in a verdict record.

Before a release switches code, the candidate's pending migrations run on a
writable copy of the stopped-state production snapshot. This module is that
rehearsal for one store; its record is what a productive migration later
requires, so every step fails closed.

Steps (``rehearse_store`` runs all three):

* ``prepare_rehearsal`` byte-copies the snapshot twice into a new directory
  ``<scratch>/rehearsal-<name>/`` (``reference.db`` stays pristine,
  ``working.db`` is migrated), hashing the source while reading it. The source
  is opened for reading bytes only -- never with SQLite, never for writing --
  so a snapshot under a productive marker is safe to name. Refused: a hash
  other than the caller's expected one; scratch under a productive marker or
  inside the executing code root; a copy that fails ``integrity_check``,
  carries no or another role/owner stamp, or has no readable schema version.
* ``apply_rehearsal`` runs the pending migrations on ``working.db`` only, one
  ``MigrationRunner.migrate_up(target=v)`` per version and without a
  snapshot hook, recording each file's version and sha256 in order. After
  each step the working copy is byte-copied (``after-<v>.db``) so every step
  can be judged on its own. A failing migration ends the run: verdict BLOCK at
  the version reached.
* ``inspect_rehearsal`` checks the working copy (``integrity_check``,
  ``foreign_key_check``, schema version = the code's expected version) and
  compares every step's before/after pair with ``store_compare`` under that
  migration's declaration. Any failure is BLOCK; a LOSS_CONSENT_REQUIRED
  comparison becomes an INTENTIONAL_LOSS approval (verdict APPROVAL_REQUIRED).

Declarations: the owner states what a migration intends to change in
``<migrations_dir>/rehearsal_declarations.py`` (runner discovery reads only
``NNN_<desc>.sql``, so the file is invisible to it), which defines
``DECLARATIONS = {version: DeclaredChange | (DeclaredChange, ...)}``. A
migration without an entry may change nothing but ``_schema_version``. The
file is executed from the bytes it is hashed from, without writing bytecode,
in the caller's interpreter.

The record (``record_version`` 2) is JSON-serializable, carries no path and no
time, and binds its identity-bearing content through ``record_digest`` (sha256
over the canonical JSON of every other field). Besides the migration part it
holds the role's ``state`` (MUTATED / DEPENDENCY / OBSERVED) and its
``reference`` block: ``None`` for a role without a reference artifact, always
present for Governance and Registry, which therefore only ``rehearse_release``
rehearses (``rehearse_store`` refuses them). The block is value-free: hashes,
IDs, field names, verdicts and digests, never a binding, placement or other
machine-local value. The module persists nothing.

``rehearse_release`` rehearses a whole release: every role's migrations, then
on the migrated working copies the reference step, Governance first, then
Registry (``reference_intake``: diff, judgement, inputs, owner ADDs), each
proven additive by ``store_compare`` and replayed to NOOP.
"""
from __future__ import annotations

import collections
import dataclasses
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import AbstractContextManager, closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from os_organism.persistence import reference_intake as ri
from os_organism.persistence._db import (
    applied_schema_version,
    checkpoint_wal,
    connect_read,
)
from os_organism.persistence.baseline import project_curated
from os_organism.persistence.db_registry import (
    DEFAULT_DB_REGISTRY,
    DbSpec,
    expected_version,
)
from os_organism.persistence.identity import IdentityState, verify_identity
from os_organism.persistence.runner import MigrationError, MigrationRunner
from os_organism.persistence.state_root import (
    ReleaseManifestError,
    productive_marker,
    release_identity,
)
from os_organism.persistence.store_compare import (
    BLOCK,
    LOSS_CONSENT_REQUIRED,
    PASS,
    ChangeDeclaration,
    DeclaredChange,
    StoreCompareRefused,
    compare_stores,
)

RECORD_VERSION = 2
DECLARATIONS_FILE = "rehearsal_declarations.py"

# The roles whose tracked reference artifact a release rehearses (Governance
# first: the Registry's client check reads the Governance working copy).
REFERENCE_ROLES = ("governance", "registry")

# Role states.
MUTATED = "MUTATED"         # a migration is pending, or at least one ADD applies
DEPENDENCY = "DEPENDENCY"   # its data is a precondition of another role's ADD
OBSERVED = "OBSERVED"       # NOOP / REPORT only

# A record with no reason but required approvals (``approvals_required``).
APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
# The two approval kinds.
CONFLICT_EXCEPTION = "CONFLICT_EXCEPTION"   # a CONFLICT row the owner proves valid stays as stored
INTENTIONAL_LOSS = "INTENTIONAL_LOSS"       # a declared, measured data loss of one migration
_CHUNK = 1 << 20
# The directory holding the ``os_organism`` package this module runs from.
_CODE_ROOT = Path(__file__).resolve().parents[2]

# Refusal codes (raised; no record exists).
SOURCE_NOT_A_FILE = "SOURCE_NOT_A_FILE"
SOURCE_HASH_MISMATCH = "SOURCE_HASH_MISMATCH"
SCRATCH_PRODUCTIVE = "SCRATCH_PRODUCTIVE"
SCRATCH_IN_CODE_ROOT = "SCRATCH_IN_CODE_ROOT"
SCRATCH_OCCUPIED = "SCRATCH_OCCUPIED"
COPY_DAMAGED = "COPY_DAMAGED"
COPY_IDENTITY = "COPY_IDENTITY"
COPY_NO_SCHEMA_VERSION = "COPY_NO_SCHEMA_VERSION"
DECLARATION_INVALID = "DECLARATION_INVALID"
CANDIDATE_IDENTITY_INVALID = "CANDIDATE_IDENTITY_INVALID"
REFERENCE_ROLE_REQUIRES_RELEASE = "REFERENCE_ROLE_REQUIRES_RELEASE"
REFERENCE_ROLES_MISSING = "REFERENCE_ROLES_MISSING"

# Reasons in a BLOCK record.
MIGRATION_FAILED = "MIGRATION_FAILED"
MIGRATION_FILE_CHANGED = "MIGRATION_FILE_CHANGED"
WAL_NOT_FOLDED = "WAL_NOT_FOLDED"
INTEGRITY_FAILED = "INTEGRITY_FAILED"
FOREIGN_KEY_VIOLATIONS = "FOREIGN_KEY_VIOLATIONS"
SCHEMA_VERSION_MISMATCH = "SCHEMA_VERSION_MISMATCH"
COMPARISON_BLOCK = "COMPARISON_BLOCK"
COMPARISON_REFUSED = "COMPARISON_REFUSED"
# ... of the reference step (besides the ReferenceRefusal / IdVerdict codes,
# which are recorded as they are).
AUTHZ_ROLE_MISSING = "AUTHZ_ROLE_MISSING"
GOVERNANCE_BLOCKED = "GOVERNANCE_BLOCKED"
REFERENCE_COMPARISON_BLOCK = "REFERENCE_COMPARISON_BLOCK"
REFERENCE_COMPARISON_REFUSED = "REFERENCE_COMPARISON_REFUSED"
REPLAY_NOT_NOOP = "REPLAY_NOT_NOOP"
# Why a reference step did not run (``reference.skipped``).
SKIPPED_MIGRATION_BLOCK = "MIGRATION_BLOCK"


class RehearsalRefused(RuntimeError):
    """The rehearsal did not start; ``code`` is the machine contract."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Declarations:
    """The owner's declaration file of one migrations directory."""

    file: Optional[str]
    sha256: Optional[str]
    by_version: Mapping[int, tuple[DeclaredChange, ...]]

    def for_version(self, version: int) -> ChangeDeclaration:
        return ChangeDeclaration(self.by_version.get(version, ()))


@dataclass(frozen=True)
class PreparedRehearsal:
    spec: DbSpec            # db_path = the working copy
    directory: Path
    reference: Path
    working: Path
    source: Mapping[str, Any]


@dataclass(frozen=True)
class AppliedRehearsal:
    prepared: PreparedRehearsal
    migrations: tuple[Mapping[str, Any], ...]
    states: tuple[Path, ...]   # states[0] = reference, states[k] = after step k
    versions: tuple[int, ...]  # the version each step k > 0 applied
    reached_version: int
    reasons: tuple[str, ...]
    error: Optional[str] = None  # why pending migrations could not be listed


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inside(path: Path, root: Path) -> bool:
    return Path(os.path.normcase(path)).is_relative_to(os.path.normcase(root))


# ==========================================================================
# Declarations
# ==========================================================================


def load_declarations(migrations_dir: str | Path) -> Declarations:
    """Load ``<migrations_dir>/rehearsal_declarations.py``; none = no entries.

    Refused (``DECLARATION_INVALID``): the file does not execute, defines no
    ``DECLARATIONS`` mapping, keys a version without a migration file, or maps
    a version to anything but ``DeclaredChange`` values.
    """
    directory = Path(migrations_dir)
    path = directory / DECLARATIONS_FILE
    if not path.is_file():
        return Declarations(None, None, {})
    source = path.read_bytes()
    namespace: dict[str, Any] = {"__name__": f"_rehearsal_declarations_{directory.name}",
                                 "__file__": str(path)}
    try:
        exec(compile(source, str(path), "exec"), namespace)  # owner code, hashed below
    except Exception as error:
        raise RehearsalRefused(
            DECLARATION_INVALID, f"{path} does not execute: {type(error).__name__}: {error}"
        ) from error
    raw = namespace.get("DECLARATIONS")
    if not isinstance(raw, Mapping):
        raise RehearsalRefused(DECLARATION_INVALID, f"{path} defines no DECLARATIONS mapping")
    try:
        known = {m.version for m in MigrationRunner(directory / "_", directory).discover_migrations()}
    except MigrationError as error:
        raise RehearsalRefused(DECLARATION_INVALID, str(error)) from error
    by_version: dict[int, tuple[DeclaredChange, ...]] = {}
    for version, value in raw.items():
        if type(version) is not int or version not in known:
            raise RehearsalRefused(
                DECLARATION_INVALID, f"{path}: {version!r} names no migration in {directory}"
            )
        changes = (value,) if isinstance(value, DeclaredChange) else tuple(value)
        if not changes or not all(isinstance(c, DeclaredChange) for c in changes):
            raise RehearsalRefused(
                DECLARATION_INVALID, f"{path}: version {version} maps to no DeclaredChange"
            )
        by_version[version] = changes
    return Declarations(DECLARATIONS_FILE, hashlib.sha256(source).hexdigest(), by_version)


# ==========================================================================
# Prepare
# ==========================================================================


def _copy_twice(source: Path, first: Path, second: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as src, first.open("xb") as a, second.open("xb") as b:
        for chunk in iter(lambda: src.read(_CHUNK), b""):
            digest.update(chunk)
            size += len(chunk)
            a.write(chunk)
            b.write(chunk)
        a.flush()
        b.flush()
        os.fsync(a.fileno())
        os.fsync(b.fileno())
    return digest.hexdigest(), size


def _verify_copy(spec: DbSpec, working: Path) -> int:
    try:
        with closing(connect_read(working)) as conn:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
            if rows != [("ok",)]:
                raise RehearsalRefused(
                    COPY_DAMAGED, "; ".join(str(r[0]) for r in rows[:5])
                )
            version = applied_schema_version(conn)
        identity = verify_identity(
            working, expected_role=spec.db_role, expected_owner=spec.schema_owner
        )
    except sqlite3.DatabaseError as error:
        raise RehearsalRefused(COPY_DAMAGED, f"{type(error).__name__}: {error}") from error
    if identity.state is not IdentityState.OK:
        raise RehearsalRefused(COPY_IDENTITY, identity.reason)
    if version is None:
        raise RehearsalRefused(COPY_NO_SCHEMA_VERSION, f"{working} has no _schema_version row")
    return version


def prepare_rehearsal(
    spec: DbSpec, snapshot: str | Path, expected_sha256: str, scratch_dir: str | Path,
) -> PreparedRehearsal:
    """Copy and verify; see the module docstring for the refusals."""
    source = Path(os.path.abspath(snapshot))
    if not source.is_file():
        raise RehearsalRefused(SOURCE_NOT_A_FILE, f"{source} is not a file")
    scratch = Path(os.path.abspath(scratch_dir))
    # Probed on a child: a marker in the scratch directory itself counts too.
    marker = productive_marker(scratch / "rehearsal-probe")
    if marker is not None:
        raise RehearsalRefused(
            SCRATCH_PRODUCTIVE, f"{scratch} lies under a productive state root ({marker.path})"
        )
    if _inside(scratch.resolve(), _CODE_ROOT):
        raise RehearsalRefused(SCRATCH_IN_CODE_ROOT, f"{scratch} lies inside the code root {_CODE_ROOT}")
    directory = scratch / f"rehearsal-{spec.name}"
    if directory.exists():
        raise RehearsalRefused(SCRATCH_OCCUPIED, f"{directory} already exists")
    directory.mkdir(parents=True)
    reference, working = directory / "reference.db", directory / "working.db"
    try:
        sha256, size = _copy_twice(source, reference, working)
        if sha256 != expected_sha256.lower():
            raise RehearsalRefused(
                SOURCE_HASH_MISMATCH, f"{source.name}: sha256 {sha256}, expected {expected_sha256}"
            )
        version = _verify_copy(spec, working)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return PreparedRehearsal(
        spec=dataclasses.replace(spec, db_path=working),
        directory=directory, reference=reference, working=working,
        source={"file": source.name, "sha256": sha256, "bytes": size, "schema_version": version},
    )


# ==========================================================================
# Apply
# ==========================================================================


def apply_rehearsal(prepared: PreparedRehearsal) -> AppliedRehearsal:
    """Migrate the working copy step by step; never raises for a failed step."""
    runner = MigrationRunner(prepared.working, prepared.spec.migrations_dir)
    reached = prepared.source["schema_version"]
    migrations: list[dict[str, Any]] = []
    states, versions, reasons = [prepared.reference], [], []
    try:
        pending = runner.pending_migrations()
    except MigrationError as error:
        return AppliedRehearsal(prepared, (), tuple(states), (), reached,
                                (MIGRATION_FAILED,), str(error))
    for index, migration in enumerate(pending):
        entry = {
            "version": migration.version, "file": migration.path.name,
            "sha256": _sha256_file(migration.path), "status": "not_run",
        }
        migrations.append(entry)
        if reasons:
            continue
        try:
            runner.migrate_up(target=migration.version)
        except MigrationError as error:
            entry["status"] = "failed"
            entry["error"] = str(error)
            reasons.append(MIGRATION_FAILED)
            continue
        entry["status"] = "applied"
        reached = migration.version
        if _sha256_file(migration.path) != entry["sha256"]:
            reasons.append(MIGRATION_FILE_CHANGED)
        if not checkpoint_wal(prepared.working) or _wal_bytes(prepared.working):
            reasons.append(WAL_NOT_FOLDED)
            continue
        state = prepared.working
        if index < len(pending) - 1:
            state = prepared.directory / f"after-{migration.version:03d}.db"
            shutil.copyfile(prepared.working, state)
        states.append(state)
        versions.append(migration.version)
    return AppliedRehearsal(prepared, tuple(migrations), tuple(states), tuple(versions),
                            reached, tuple(dict.fromkeys(reasons)))


def _wal_bytes(db_path: Path) -> int:
    wal = db_path.with_name(db_path.name + "-wal")
    return wal.stat().st_size if wal.exists() else 0


# ==========================================================================
# Inspect
# ==========================================================================


def _candidate() -> dict[str, Any]:
    try:
        identity = release_identity()
    except ReleaseManifestError as error:
        raise RehearsalRefused(CANDIDATE_IDENTITY_INVALID, str(error)) from error
    if identity is None:
        return {"kind": "dev"}
    return {"kind": "release", "commit": identity.commit, "tag": identity.tag,
            "rehearsal": identity.rehearsal}


def _store_checks(applied: AppliedRehearsal) -> tuple[list[dict[str, Any]], list[str]]:
    prepared = applied.prepared
    expected = expected_version(prepared.spec)
    checks, reasons = [], []
    with closing(connect_read(prepared.working)) as conn:
        integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        version = applied_schema_version(conn)
    ok = integrity == ["ok"]
    checks.append({"check": "integrity_check", "ok": ok, "detail": integrity[:5]})
    if not ok:
        reasons.append(INTEGRITY_FAILED)
    tables = sorted({str(r[0]) for r in violations})
    checks.append({"check": "foreign_key_check", "ok": not violations,
                   "violations": len(violations), "tables": tables})
    if violations:
        reasons.append(FOREIGN_KEY_VIOLATIONS)
    checks.append({"check": "schema_version", "ok": version == expected,
                   "observed": version, "expected": expected})
    if version != expected:
        reasons.append(SCHEMA_VERSION_MISMATCH)
    return checks, reasons


def _summary(version: Optional[int], report: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": version,
        "verdict": report["verdict"],
        "findings": [
            {k: f[k] for k in ("code", "object", "column", "count") if k in f}
            for f in report["findings"]
        ],
        "changes": [
            {"objects": c["objects"], "assertion": c["assertion"], "blocked": c["blocked"],
             "intentional_loss": c["intentional_loss"], "loss": c["loss"]}
            for c in report["changes"]
        ],
    }


def inspect_rehearsal(
    applied: AppliedRehearsal, declarations: Declarations, *, example_cap: int = 5,
    reference: Optional[Mapping[str, Any]] = None, state: Optional[str] = None,
    migrated: Optional[Path] = None, extra_reasons: tuple[str, ...] = (),
    approvals: tuple[Mapping[str, Any], ...] = (),
    findings: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Judge the applied copy; return the verdict record (see module docstring).

    ``reference`` is the value-free reference block (``None`` for a role
    without a reference artifact; a Governance or Registry record always has
    one). ``migrated`` is a byte copy of the working copy taken right after
    the migrations: the migration steps are judged on it, so a later
    reference step on the working copy is not mistaken for a migration's
    change. ``extra_reasons`` (the reference step's) make the record BLOCK.
    ``state`` defaults to MUTATED with pending migrations, else OBSERVED.

    ``approvals_required`` lists every approval the record needs: one
    INTENTIONAL_LOSS per declared change with measured loss (from a
    LOSS_CONSENT_REQUIRED comparison), plus the reference step's
    ``approvals`` (CONFLICT_EXCEPTION). Verdict: BLOCK with any reason, else
    APPROVAL_REQUIRED while approvals are required, else PASS.

    ``findings``, when given, receives each comparison's ``operator_findings``
    (capped example values under the role's value rule); the record itself keeps
    code, object, column and count only and stays value-free.
    """
    prepared = applied.prepared
    if reference is None and prepared.spec.db_role in REFERENCE_ROLES:
        raise RehearsalRefused(
            REFERENCE_ROLE_REQUIRES_RELEASE,
            f"a {prepared.spec.db_role} record needs its reference block (rehearse_release)",
        )
    candidate = _candidate()
    checks, reasons = _store_checks(applied)
    reasons = list(applied.reasons) + reasons
    comparisons = []
    working = migrated if migrated is not None else prepared.working
    states = tuple(working if s == prepared.working else s for s in applied.states)
    pairs = list(zip(states, states[1:], applied.versions, strict=False))
    if not applied.migrations:
        pairs = [(prepared.reference, working, None)]
    for before, after, version in pairs:
        declaration = (ChangeDeclaration() if version is None
                       else declarations.for_version(version))
        try:
            report = compare_stores(before, after, declaration, example_cap=example_cap)
        except StoreCompareRefused as error:
            comparisons.append({"version": version, "verdict": BLOCK, "refused": error.code,
                                "detail": error.detail})
            reasons.append(COMPARISON_REFUSED)
            continue
        comparisons.append(_summary(version, report))
        if findings is not None:
            findings.extend(operator_findings(prepared.spec, report["findings"], version))
        if report["verdict"] == BLOCK:
            reasons.append(COMPARISON_BLOCK)
    reasons = list(dict.fromkeys([*reasons, *extra_reasons]))
    required = [*_loss_approvals(prepared.spec.name, comparisons), *(dict(a) for a in approvals)]
    if reasons:
        verdict = BLOCK
    elif required:
        verdict = APPROVAL_REQUIRED
    else:
        verdict = PASS
    record: dict[str, Any] = {
        "record_version": RECORD_VERSION,
        "role": prepared.spec.name,
        "store": {"db_role": prepared.spec.db_role, "schema_owner": prepared.spec.schema_owner},
        "source": dict(prepared.source),
        "candidate": candidate,
        "declarations": {"file": declarations.file, "sha256": declarations.sha256},
        "migrations": [dict(m) for m in applied.migrations],
        "apply_error": applied.error,
        "from_version": prepared.source["schema_version"],
        "to_version": applied.reached_version,
        "checks": checks,
        "comparisons": comparisons,
        "state": state if state is not None else (MUTATED if applied.migrations else OBSERVED),
        "reference": None if reference is None else dict(reference),
        "approvals_required": required,
        "verdict": verdict,
        "reasons": reasons,
    }
    record["record_digest"] = record_digest(record)
    return record


def _loss_approvals(role: str, comparisons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One INTENTIONAL_LOSS per declared intentional-loss change with measured
    loss: the role, the migration version, the change's objects and the loss
    by kind and count, exactly as measured."""
    approvals = []
    for comparison in comparisons:
        if comparison.get("verdict") != LOSS_CONSENT_REQUIRED:
            continue
        for change in comparison.get("changes") or []:
            loss = change.get("loss") or {}
            if change.get("intentional_loss") and sum(loss.values()):
                approvals.append({"kind": INTENTIONAL_LOSS, "db": role,
                                  "version": comparison["version"],
                                  "objects": sorted(change["objects"]), "loss": dict(loss)})
    return approvals


# ==========================================================================
# Operator findings (outside the record and every digest)
# ==========================================================================

#: What an operator finding shows in place of a value it may not show.
WITHHELD = "<withheld>"

# The value rule of the operator findings (PL rulings 2026-11-17: IDs, keys,
# portable and placement values may be shown, binding values never; Access
# and Assessment values are shown). Per role:
#   governance -- the owner manifest's seedable-public columns only: its
#                 seedable-local class holds client_bindings.binding_value;
#   registry   -- seedable-public and seedable-local (its seedable-local
#                 columns are the six placement keys: endpoint, health_url,
#                 port, container_name, start_script, stop_script);
#   access     -- every column but the ones below;
#   assessment -- every column (no binding, no credential: the execution
#                 target's api_key is connection material, never stored);
#   any other  -- nothing.
_MANIFEST_CLASSES: Mapping[str, frozenset[str]] = {
    "governance": frozenset({"seedable-public"}),
    "registry": frozenset({"seedable-public", "seedable-local"}),
}
_ALL_COLUMNS_ROLES = frozenset({"access", "assessment"})
#: Withheld although their role shows every column: a client's network
#: address, the same kind of value an ip_allowlist binding holds.
_WITHHELD_COLUMNS: Mapping[str, frozenset[tuple[str, str]]] = {
    "access": frozenset({("session_requests", "source_ip")}),
}


def _value_rule(spec: DbSpec) -> Callable[[str, Optional[str]], bool]:
    """``shown(table, column)`` for the role of ``spec``. A manifest-ruled
    role without a readable manifest (``spec.manifest_path``) shows nothing."""
    role = spec.db_role
    if role in _ALL_COLUMNS_ROLES:
        withheld = _WITHHELD_COLUMNS.get(role, frozenset())
        return lambda table, column: column is not None and (table, column) not in withheld
    classes = _MANIFEST_CLASSES.get(role)
    if classes is None or getattr(spec, "manifest_path", None) is None:
        return lambda table, column: False
    from os_organism.persistence.classification import load_manifest

    try:
        manifest = load_manifest(spec.manifest_path)
    except Exception:  # noqa: BLE001 - an unreadable manifest shows nothing
        return lambda table, column: False
    shown = {(t.table, c.column) for t in manifest.tables for c in t.columns if c.column_class in classes}
    return lambda table, column: (table, column) in shown


def _shown_example(example: Any, table: str, column: Optional[str],
                   shown: Callable[[str, Optional[str]], bool]) -> Any:
    """``store_compare``'s example with every value the rule does not show
    replaced by ``WITHHELD``: ``key`` / ``row`` per column, ``before`` /
    ``after`` by the finding's column, counts kept; any other field withheld."""
    if not isinstance(example, dict):
        return WITHHELD
    out: dict[str, Any] = {}
    for name, value in example.items():
        if name in ("key", "row") and isinstance(value, dict):
            out[name] = {c: (v if shown(table, c) else WITHHELD) for c, v in value.items()}
        elif name in ("before", "after"):
            out[name] = value if shown(table, column) else WITHHELD
        elif name in ("before_count", "after_count") and type(value) is int:
            out[name] = value
        else:
            out[name] = WITHHELD
    return out


def operator_findings(spec: DbSpec, findings: list[Mapping[str, Any]],
                      version: Optional[int]) -> list[dict[str, Any]]:
    """The findings of one comparison for the operator: code, object, column,
    count and ``store_compare``'s capped examples, each value shown by the
    role's value rule (``_value_rule``). ``version`` is the migration
    compared, ``None`` for a reference ADD step."""
    shown = _value_rule(spec)
    return [{"version": version, "code": f.get("code"), "object": f.get("object"),
             "column": f.get("column"), "count": f.get("count"),
             "examples": [_shown_example(e, str(f.get("object")), f.get("column"), shown)
                          for e in f.get("examples") or ()]}
            for f in findings]


def record_digest(record: Mapping[str, Any]) -> str:
    """sha256 over the canonical JSON of every field except ``record_digest``."""
    body = {k: v for k, v in record.items() if k != "record_digest"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ==========================================================================
# One call
# ==========================================================================


def rehearse_store(
    spec: DbSpec, snapshot: str | Path, expected_sha256: str, scratch_dir: str | Path,
    *, example_cap: int = 5, keep_scratch: bool = False,
) -> dict[str, Any]:
    """Prepare, apply and inspect one store; return the verdict record.

    Raises ``RehearsalRefused`` for a refusal (nothing left behind). The
    rehearsal directory is removed afterwards unless ``keep_scratch``. A role
    with a reference artifact (Governance, Registry) is refused
    (``REFERENCE_ROLE_REQUIRES_RELEASE``): it is rehearsed only by
    ``rehearse_release``, whose record always carries its reference block.
    """
    if spec.db_role in REFERENCE_ROLES:
        raise RehearsalRefused(
            REFERENCE_ROLE_REQUIRES_RELEASE,
            f"{spec.name}: a {spec.db_role} store is rehearsed by rehearse_release",
        )
    declarations = load_declarations(spec.migrations_dir)
    _candidate()  # refuse an unreadable manifest before copying anything
    prepared = prepare_rehearsal(spec, snapshot, expected_sha256, scratch_dir)
    try:
        return inspect_rehearsal(apply_rehearsal(prepared), declarations,
                                 example_cap=example_cap)
    finally:
        if not keep_scratch:
            shutil.rmtree(prepared.directory, ignore_errors=True)


def rehearse_role(
    role: str, snapshot: str | Path, expected_sha256: str, scratch_dir: str | Path,
    *, example_cap: int = 5, keep_scratch: bool = False,
) -> dict[str, Any]:
    """``rehearse_store`` for a registered role (its migrations and stamp)."""
    return rehearse_store(DEFAULT_DB_REGISTRY[role], snapshot, expected_sha256, scratch_dir,
                          example_cap=example_cap, keep_scratch=keep_scratch)


# ==========================================================================
# Release rehearsal: migrations, then Governance ADDs, then Registry ADDs
# ==========================================================================

# The tables a reference ADD writes, each with its ID column; the first is the
# role's ID table.
_ADD_TABLES: Mapping[str, Mapping[str, str]] = {
    "governance": {"clients": "client_id", "client_bindings": "client_id"},
    "registry": {"runtime_instances": "runtime_profile_id"},
}
_PUBLIC = frozenset({"seedable-public"})

GovernanceToolingFactory = Callable[[Path], Any]
RegistryToolingFactory = Callable[[Path, Path], AbstractContextManager[Any]]


@dataclass(frozen=True)
class ReleaseRehearsal:
    """One release rehearsal: a version-2 record per role, and for operator
    output (outside the records and every digest) the per-ID verdicts of the
    reference roles and the comparison findings with their shown example
    values per role (``operator_findings``)."""

    records: Mapping[str, dict[str, Any]]
    verdicts: Mapping[str, tuple[ri.IdVerdict, ...]]
    findings: Mapping[str, tuple[dict[str, Any], ...]] = field(default_factory=dict)

    @property
    def verdict(self) -> str:
        """BLOCK if any role blocks, else APPROVAL_REQUIRED if any role requires
        an approval, else PASS."""
        verdicts = {r["verdict"] for r in self.records.values()}
        for verdict in (BLOCK, APPROVAL_REQUIRED):
            if verdict in verdicts:
                return verdict
        return PASS


@dataclass
class _Step:
    """The reference step of one role, as it runs."""

    role: str
    diff: Optional[ri.ReferenceDiff] = None
    verdicts: tuple[ri.IdVerdict, ...] = ()
    reasons: list[str] = field(default_factory=list)
    add_ids: tuple[str, ...] = ()
    added: list[str] = field(default_factory=list)
    input_digest: Optional[str] = None
    comparison: Optional[dict[str, Any]] = None
    raw_findings: list[dict[str, Any]] = field(default_factory=list)  # the ADD comparison's, for the operator
    replay: list[dict[str, Any]] = field(default_factory=list)
    skipped: Optional[str] = None
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    approvals: list[dict[str, Any]] = field(default_factory=list)

    def refuse(self, code: str) -> None:
        if code not in self.reasons:
            self.reasons.append(code)


def _plan(role: str, applied: AppliedRehearsal, outgoing_root: Path,
          candidate_root: Path, instance_dir: Path) -> _Step:
    """Diff the artifacts and judge the migrated working copy; no write."""
    step = _Step(role)
    if applied.reasons:
        step.skipped = SKIPPED_MIGRATION_BLOCK
        return step
    try:
        step.diff = ri.diff_reference(role, outgoing_root, candidate_root)
        if step.diff.unchanged:
            return step
        step.verdicts = ri.judge_store(step.diff, applied.prepared.working).verdicts
    except ri.ReferenceRefused as refused:
        step.refuse(refused.code.value)
        return step
    for verdict in step.verdicts:
        if verdict.verdict is ri.Verdict.CONFLICT:
            _prove_conflict(step, verdict, applied.prepared.working, candidate_root, instance_dir)
        elif verdict.code is not None:  # BLOCK is never excepted
            step.refuse(verdict.code.value)
    step.add_ids = tuple(v.id for v in step.verdicts if v.verdict is ri.Verdict.ADD)
    return step


def _prove_conflict(step: _Step, verdict: ri.IdVerdict, working: Path, candidate_root: Path,
                    instance_dir: Path) -> None:
    """A CONFLICT row the owner proves valid under candidate code is not BLOCK:
    it stays as stored (never written), its ``ids`` entry stays CONFLICT, and
    it requires one CONFLICT_EXCEPTION. Not proven: BLOCK as before.

    A Governance row is proven only when, in addition, the instance topology
    declares every kept value (``_undeclared_by_topology``): the start
    preflight's reconstruction (MK C3, also the build's conformity step)
    builds the row from the candidate reference and that topology, so a kept
    value the topology does not declare would be refused there as drift."""
    try:
        proof, findings = ri.prove_conflict(step.diff, verdict, working, candidate_root)
    except ri.ReferenceRefused as refused:
        step.refuse(refused.code.value)
        return
    if proof is not None and step.role == ri.GOVERNANCE_SOURCE.db_role:
        findings = _undeclared_by_topology(verdict, instance_dir)
        if findings:
            proof = None
    step.conflicts.append({"id": verdict.id, "proven": proof is not None, "findings": list(findings)})
    if proof is None:
        step.refuse(verdict.code.value)
        return
    step.approvals.append({
        "kind": CONFLICT_EXCEPTION, "db": step.role, "id": verdict.id,
        "fields": [d.field for d in verdict.differences],
        "differences_digest": _differences_digest(verdict), "proof": proof,
    })


# The topology echoes `visible_in_ui` as a JSON boolean; the store holds 0/1.
_TOPOLOGY_BOOLEAN_FIELDS = frozenset({"visible_in_ui"})


def _undeclared_by_topology(verdict: ri.IdVerdict, instance_dir: Path) -> tuple[str, ...]:
    """The differing fields of a Governance CONFLICT whose kept (stored)
    value the instance topology does not declare, as value-free findings.

    Declared means: ``<instance_dir>/client_topology.local.json`` is readable
    and holds exactly one entry for the ID, and that entry has the field
    with the stored value (type included; ``visible_in_ui`` as its boolean).
    A field the topology has no key for is never declared. Reads one file;
    the entry is not judged otherwise (the ID is not introduced)."""
    fields = [d.field for d in verdict.differences]
    try:
        clients = ri.read_topology_file(Path(instance_dir)).get("clients")
    except ri.LaneReferenceRefused as refused:
        return tuple(f"{name}: not declared ({ri.TOPOLOGY_FILE}: {refused.code.value})" for name in fields)
    entries = [e for e in clients if isinstance(e, dict) and e.get("client_id") == verdict.id] \
        if isinstance(clients, list) else []
    if len(entries) != 1:
        why = "no entry for this client" if not entries else "the client is declared twice"
        return tuple(f"{name}: not declared ({ri.TOPOLOGY_FILE}: {why})" for name in fields)
    entry = entries[0]
    findings = []
    for difference in verdict.differences:
        kept = difference.store
        if difference.field in _TOPOLOGY_BOOLEAN_FIELDS and isinstance(kept, int):
            kept = bool(kept)
        if difference.field not in entry:
            findings.append(f"{difference.field}: not declared ({ri.TOPOLOGY_FILE} has no such key for this client)")
        elif entry[difference.field] != kept or type(entry[difference.field]) is not type(kept):
            findings.append(f"{difference.field}: not declared ({ri.TOPOLOGY_FILE} declares another value "
                            "than the one production keeps)")
    return tuple(findings)


def _typed_rows(conn: sqlite3.Connection, table: str) -> tuple[list[str], collections.Counter]:
    columns = [str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table}")')]
    select = ", ".join(f'"{c}"' for c in columns)
    rows = collections.Counter(
        tuple((type(v).__name__, v) for v in row)
        for row in conn.execute(f'SELECT {select} FROM "{table}"')
    )
    return columns, rows


def _additions_only(tables: Mapping[str, str], added: frozenset[str]):
    """Owner assertion of a reference ADD: every existing row of ``tables``
    is still there unchanged, every new row belongs to an added ID, and every
    added ID has its row in the ID table. Violations name tables and IDs only."""
    def assertion(before: sqlite3.Connection, after: sqlite3.Connection) -> list[str]:
        violations: list[str] = []
        for index, (table, key) in enumerate(tables.items()):
            columns, old = _typed_rows(before, table)
            _, new = _typed_rows(after, table)
            gone = old - new
            if gone:
                violations.append(f"{table}: {sum(gone.values())} existing rows altered or removed")
            at = columns.index(key)
            keys = {row[at][1] for row in new - old}
            if keys - added:
                violations.append(f"{table}: rows added for IDs not added: {sorted(keys - added)}")
            if index == 0 and added - keys:
                violations.append(f"{table}: no row for added IDs {sorted(added - keys)}")
        return violations
    return assertion


def _prove(step: _Step, working: Path, migrated: Path, example_cap: int) -> None:
    """After the ADDs: the comparer proves only rows were added, and a second
    judgement finds every former ADD a NOOP."""
    if not checkpoint_wal(working) or _wal_bytes(working):
        step.refuse(WAL_NOT_FOLDED)
        return
    tables = _ADD_TABLES[step.role]
    change = DeclaredChange(frozenset(tables), _additions_only(tables, frozenset(step.added)),
                            f"reference ADD of {', '.join(step.added)}")
    try:
        report = compare_stores(migrated, working, ChangeDeclaration((change,)),
                                example_cap=example_cap)
    except StoreCompareRefused as error:
        step.comparison = {"version": None, "verdict": BLOCK, "refused": error.code}
        step.refuse(REFERENCE_COMPARISON_REFUSED)
    else:
        step.comparison = _summary(None, report)
        step.raw_findings = list(report["findings"])
        if report["verdict"] != PASS:
            step.refuse(REFERENCE_COMPARISON_BLOCK)
    try:
        replay = {v.id: v for v in ri.judge_store(step.diff, working).verdicts}
    except ri.ReferenceRefused as refused:
        step.refuse(refused.code.value)
        return
    for client_id in step.added:
        verdict = replay[client_id].verdict
        step.replay.append({"id": client_id, "verdict": verdict.value})
        if verdict is not ri.Verdict.NOOP:
            step.refuse(REPLAY_NOT_NOOP)


def _governance_adds(step: _Step, working: Path, migrated: Path, candidate_root: Path,
                     instance_dir: Path, factory: GovernanceToolingFactory, actor: str,
                     example_cap: int) -> None:
    if step.reasons or step.skipped or step.diff is None:
        return
    if not step.add_ids:
        return
    try:
        adds = step.diff.restricted_to(step.add_ids)
        # A role is required only for an ID that needs the ADD (an introduced
        # ID already in production is NOOP and needs none); refused before
        # any input is read or anything is written.
        if ri.introduced_without_role(adds, candidate_root):
            step.refuse(AUTHZ_ROLE_MISSING)
            return
        topology = ri.read_topology_inputs(adds, instance_dir)
        step.input_digest = topology.digest
        tooling = factory(working)
        for client_id in step.add_ids:
            ri.add_governance_client(adds, client_id, topology, candidate_root, tooling,
                                     actor=actor)
            step.added.append(client_id)
    except ri.ReferenceRefused as refused:
        step.refuse(refused.code.value)
        return
    _prove(step, working, migrated, example_cap)


def _registry_adds(step: _Step, working: Path, migrated: Path, governance_working: Path,
                   instance_dir: Path, factory: RegistryToolingFactory, now: str,
                   governance_blocked: bool, example_cap: int) -> None:
    if step.reasons or step.skipped or not step.add_ids:
        return
    if governance_blocked:
        step.refuse(GOVERNANCE_BLOCKED)
        return
    try:
        adds = step.diff.restricted_to(step.add_ids)
        # Entries are required for the ADD IDs and accepted for every introduced one.
        placement = ri.read_placement_inputs(step.diff, instance_dir, ids=step.add_ids)
        step.input_digest = placement.digest
        with factory(working, governance_working) as tooling:
            for profile_id in step.add_ids:
                ri.add_registry_profile(adds, profile_id, placement, tooling, now=now)
                step.added.append(profile_id)
    except ri.ReferenceRefused as refused:
        step.refuse(refused.code.value)
        return
    _prove(step, working, migrated, example_cap)


def _portable(value: Any) -> Any:
    if value is ri.ABSENT:
        return {"absent": True}
    if isinstance(value, bytes):
        return {"blob": value.hex()}
    return [type(value).__name__, value]


def _differences_digest(verdict: ri.IdVerdict) -> Optional[str]:
    if not verdict.differences:
        return None
    return ri.entries_digest({"differences": [
        [d.field, _portable(d.store), _portable(d.candidate)] for d in verdict.differences
    ]})


def _file_sha256(path: Path) -> Optional[str]:
    return _sha256_file(path) if path.is_file() else None


def _block(step: _Step) -> dict[str, Any]:
    """The value-free part every reference block shares."""
    diff = step.diff
    return {
        "artifact": None if diff is None else {
            "outgoing_sha256": diff.outgoing_sha256, "candidate_sha256": diff.candidate_sha256,
            "unchanged": diff.unchanged,
        },
        "columns": [] if diff is None else [
            {"column": c.column, "outgoing_class": c.outgoing_class,
             "candidate_class": c.candidate_class} for c in diff.columns
        ],
        "ids": [
            {"id": v.id, "origin": v.origin, "verdict": v.verdict.value,
             "code": None if v.code is None else v.code.value,
             "differences_digest": _differences_digest(v)}
            for v in step.verdicts
        ],
        "added": list(step.added),
        "input_digest": step.input_digest,
        "comparison": step.comparison,
        "replay": list(step.replay),
        "skipped": step.skipped,
        "conflicts": list(step.conflicts),
    }


def _client_digests(governance: _Step, governance_working: Path,
                    client_ids: set[str]) -> dict[str, Optional[str]]:
    """sha256 of each client's public row (candidate contract) in the
    Governance working copy, as the Registry ADDs found it."""
    if not client_ids or governance.diff is None:
        return {client_id: None for client_id in client_ids}
    tables = project_curated(governance_working, governance.diff.candidate_classification,
                             classes=_PUBLIC)
    rows = {r["client_id"]: r for r in tables.get("clients", {}).get("rows", [])}
    return {client_id: (ri.entries_digest({"row": rows[client_id]}) if client_id in rows else None)
            for client_id in client_ids}


def rehearse_release(
    snapshots: Mapping[str, tuple[str | Path, str]],
    scratch_dir: str | Path,
    *,
    outgoing_root: str | Path,
    candidate_root: str | Path,
    instance_dir: str | Path,
    governance_tooling: GovernanceToolingFactory,
    registry_tooling: RegistryToolingFactory,
    actor: str = "release-rehearsal",
    specs: Optional[Mapping[str, DbSpec]] = None,
    example_cap: int = 5,
    keep_scratch: bool = False,
) -> ReleaseRehearsal:
    """Rehearse a release over every role in ``snapshots`` (``{role: (path, sha256)}``).

    Every role is prepared and migrated as in ``rehearse_store``. Then, on the
    migrated working copies, the reference step: Governance first (diff,
    ``judge_store``, ``introduced_without_role`` over the ADD IDs, the topology input, each ADD
    through ``add_governance_client`` on ``governance_tooling(<working copy>)``),
    then Registry (diff, judge, the placement input, each ADD through
    ``add_registry_profile`` on ``registry_tooling(<registry working copy>,
    <governance working copy>)``, a context manager, so the client check sees
    the Governance ADDs). An unchanged diff judges nothing. After a role's
    ADDs: the store checks, ``compare_stores`` against the migrated copy under
    an additions-only declaration, and a second ``judge_store`` in which every
    former ADD must be NOOP. A ``ReferenceRefused``, a BLOCK or a CONFLICT
    verdict (no exception exists yet) makes that role BLOCK with the code as
    reason; a blocked Governance stops the Registry ADDs.

    ``specs`` overrides ``DEFAULT_DB_REGISTRY`` per role. ``instance_dir``
    holds ``client_topology.local.json`` and ``registry_placement.local.json``.
    Raises ``RehearsalRefused`` as ``rehearse_store`` does, and
    ``REFERENCE_ROLES_MISSING`` without a Governance and a Registry snapshot.
    Scratch is removed afterwards unless ``keep_scratch``.
    """
    missing = [role for role in REFERENCE_ROLES if role not in snapshots]
    if missing:
        raise RehearsalRefused(REFERENCE_ROLES_MISSING, f"no snapshot for {missing}")
    overrides = dict(specs or {})
    chosen = {role: overrides.get(role) or DEFAULT_DB_REGISTRY[role] for role in snapshots}
    declarations = {role: load_declarations(spec.migrations_dir) for role, spec in chosen.items()}
    _candidate()
    outgoing, candidate = Path(outgoing_root), Path(candidate_root)
    instance = Path(instance_dir)
    prepared: dict[str, PreparedRehearsal] = {}
    try:
        for role, (snapshot, sha256) in snapshots.items():
            prepared[role] = prepare_rehearsal(chosen[role], snapshot, sha256, scratch_dir)
        applied = {role: apply_rehearsal(p) for role, p in prepared.items()}
        migrated = {}
        for role in REFERENCE_ROLES:
            p = prepared[role]
            checkpoint_wal(p.working)
            migrated[role] = p.directory / "migrated.db"
            shutil.copyfile(p.working, migrated[role])
        gov_working = prepared["governance"].working
        now = datetime.now(timezone.utc).isoformat()

        gov = _plan("governance", applied["governance"], outgoing, candidate, instance)
        _governance_adds(gov, gov_working, migrated["governance"], candidate, instance,
                         governance_tooling, actor, example_cap)
        reg = _plan("registry", applied["registry"], outgoing, candidate, instance)

        if applied["governance"].migrations or gov.add_ids:
            gov_state = MUTATED
        elif reg.add_ids:
            gov_state = DEPENDENCY
        else:
            gov_state = OBSERVED
        gov_block = {**_block(gov), "manifest_sha256": _file_sha256(ri.authz_manifest_path(candidate))}
        records: dict[str, dict[str, Any]] = {}
        findings: dict[str, list[dict[str, Any]]] = {role: [] for role in snapshots}
        records["governance"] = inspect_rehearsal(
            applied["governance"], declarations["governance"], example_cap=example_cap,
            reference=gov_block, state=gov_state, migrated=migrated["governance"],
            extra_reasons=tuple(gov.reasons), approvals=tuple(gov.approvals),
            findings=findings["governance"])

        _registry_adds(reg, prepared["registry"].working, migrated["registry"], gov_working,
                       instance, registry_tooling, now,
                       records["governance"]["verdict"] == BLOCK, example_cap)
        clients = {pid: reg.diff.candidate_rows[pid]["client_id"] for pid in reg.added}
        digests = _client_digests(gov, gov_working, set(clients.values()))
        reg_block = {
            **_block(reg),
            "governance_record_digest": records["governance"]["record_digest"],
            "dependencies": [
                {"profile_id": pid, "client_id": cid, "client_digest": digests[cid]}
                for pid, cid in clients.items()
            ],
        }
        records["registry"] = inspect_rehearsal(
            applied["registry"], declarations["registry"], example_cap=example_cap,
            reference=reg_block,
            state=MUTATED if applied["registry"].migrations or reg.add_ids else OBSERVED,
            migrated=migrated["registry"], extra_reasons=tuple(reg.reasons),
            approvals=tuple(reg.approvals), findings=findings["registry"])

        for role in snapshots:
            if role not in records:
                records[role] = inspect_rehearsal(applied[role], declarations[role],
                                                  example_cap=example_cap, findings=findings[role])
        for step in (gov, reg):  # each reference ADD step's own comparison
            findings[step.role].extend(operator_findings(chosen[step.role], step.raw_findings, None))
        return ReleaseRehearsal(
            records={role: records[role] for role in snapshots},
            verdicts={"governance": gov.verdicts, "registry": reg.verdicts},
            findings={role: tuple(items) for role, items in findings.items()},
        )
    finally:
        if not keep_scratch:
            for p in prepared.values():
                shutil.rmtree(p.directory, ignore_errors=True)
