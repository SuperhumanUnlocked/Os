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
  migration's declaration. Any failure is BLOCK; LOSS_CONSENT_REQUIRED passes
  through.

Declarations: the owner states what a migration intends to change in
``<migrations_dir>/rehearsal_declarations.py`` (runner discovery reads only
``NNN_<desc>.sql``, so the file is invisible to it), which defines
``DECLARATIONS = {version: DeclaredChange | (DeclaredChange, ...)}``. A
migration without an entry may change nothing but ``_schema_version``. The
file is executed from the bytes it is hashed from, without writing bytecode,
in the caller's interpreter.

The record is JSON-serializable, carries no path and no time, and binds its
identity-bearing content through ``record_digest`` (sha256 over the canonical
JSON of every other field). The module persists nothing.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from Gepetto.persistence._db import applied_schema_version, checkpoint_wal, connect_read
from Gepetto.persistence.db_registry import (
    DEFAULT_DB_REGISTRY,
    DbSpec,
    expected_version,
)
from Gepetto.persistence.identity import IdentityState, verify_identity
from Gepetto.persistence.runner import MigrationError, MigrationRunner
from Gepetto.persistence.state_root import (
    ReleaseManifestError,
    productive_marker,
    release_identity,
)
from Gepetto.persistence.store_compare import (
    BLOCK,
    LOSS_CONSENT_REQUIRED,
    PASS,
    ChangeDeclaration,
    DeclaredChange,
    StoreCompareRefused,
    compare_stores,
)

RECORD_VERSION = 1
DECLARATIONS_FILE = "rehearsal_declarations.py"
_CHUNK = 1 << 20
# The directory holding the ``Gepetto`` package this module runs from.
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

# Reasons in a BLOCK record.
MIGRATION_FAILED = "MIGRATION_FAILED"
MIGRATION_FILE_CHANGED = "MIGRATION_FILE_CHANGED"
WAL_NOT_FOLDED = "WAL_NOT_FOLDED"
INTEGRITY_FAILED = "INTEGRITY_FAILED"
FOREIGN_KEY_VIOLATIONS = "FOREIGN_KEY_VIOLATIONS"
SCHEMA_VERSION_MISMATCH = "SCHEMA_VERSION_MISMATCH"
COMPARISON_BLOCK = "COMPARISON_BLOCK"
COMPARISON_REFUSED = "COMPARISON_REFUSED"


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
) -> dict[str, Any]:
    """Judge the applied copy; return the verdict record (see module docstring)."""
    prepared = applied.prepared
    candidate = _candidate()
    checks, reasons = _store_checks(applied)
    reasons = list(applied.reasons) + reasons
    comparisons = []
    pairs = list(zip(applied.states, applied.states[1:], applied.versions))
    if not applied.migrations:
        pairs = [(prepared.reference, prepared.working, None)]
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
        if report["verdict"] == BLOCK:
            reasons.append(COMPARISON_BLOCK)
    reasons = list(dict.fromkeys(reasons))
    if reasons:
        verdict = BLOCK
    elif any(c["verdict"] == LOSS_CONSENT_REQUIRED for c in comparisons):
        verdict = LOSS_CONSENT_REQUIRED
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
        "verdict": verdict,
        "reasons": reasons,
    }
    record["record_digest"] = record_digest(record)
    return record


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
    rehearsal directory is removed afterwards unless ``keep_scratch``.
    """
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
