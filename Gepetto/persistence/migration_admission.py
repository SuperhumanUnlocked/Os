"""Release-bound admission for migrating or rebuilding productive stores.

Decides; never mutates. Nothing here opens a live store: every read of a store
is a byte copy (db plus ``-wal``) in scratch outside the marked root, so the
live file and its sidecars stay byte-identical. The only inputs are the
release lock, the release receipt it names, and the executing code's own
identity -- no second authority, nothing persisted, no environment read.

* ``pending_from_copy`` -- the store's schema version and pending versions,
  from a copy. An absent store refuses ``STORE_MISSING`` (a missing store of an
  existing role is never created by migration; recovery rules apply); an
  unreadable copy refuses ``PENDING_UNREADABLE``, never "no work".
* ``authorize_release_migration`` -- all-or-nothing for one release. It checks
  the lock (closed key set, ``op`` release, ``tag`` = identity, token equal,
  ``pid == os.getppid()``), the receipt its ``attempt_id`` names (same tag and
  commit, migration phase), and for every role with pending work the
  rehearsal record (role/store, source sha256, candidate, migration and
  declaration hashes, versions, ``record_digest``, verdict PASS). Only then are
  copies of all affected live stores compared with their bound snapshots
  (``compare_stores``, nothing declared); one difference refuses every role.
  The result is one ``MigrationAuthority`` per affected role, or a refusal and
  no authority at all.
* ``authorize_qualified_recovery`` -- a missing or corrupt productive store on
  the production root, never while ``release.lock`` exists. Its authority
  names exactly one replacement path beside that store.

The lock token is a consistency binding (it ties the call to this release's
lock file and holder), not a secret.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Mapping, Optional

from Gepetto.persistence._db import applied_schema_version, connect_read
from Gepetto.persistence.state_root import (
    STORE_MISSING,
    MarkedStateError,
    ProductiveMarker,
    admit_state_path,
    production_identity,
    productive_marker,
)
from Gepetto.persistence.store_compare import PASS, ChangeDeclaration, compare_stores

if TYPE_CHECKING:  # runtime imports stay lazy: the runner will import this module
    from Gepetto.persistence.db_registry import DbSpec

LOCK_NAME = "release.lock"
RECEIPT_DIR = "release-ops"
LOCK_KEYS = frozenset({"pid", "op", "tag", "host", "started_at", "token", "attempt_id"})
LOCK_OP = "release"
RECEIPT_VERSION = 1
# Receipt phases in which the flow migrates: after the cut-over, before start.
MIGRATION_PHASES = frozenset({"SWITCHED", "MIGRATING"})
RECORD_VERSION = 1
QUALIFIED_FAILURE_CLASSES = frozenset({"missing_empty", "file_header_corruption"})
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# Refusal codes.
NOT_PRODUCTION_ROOT = "NOT_PRODUCTION_ROOT"
RELEASE_MIGRATION_REQUIRED = "RELEASE_MIGRATION_REQUIRED"
RELEASE_LOCK_NOT_HELD = "RELEASE_LOCK_NOT_HELD"
RELEASE_RECEIPT_INVALID = "RELEASE_RECEIPT_INVALID"
PENDING_UNREADABLE = "PENDING_UNREADABLE"
REHEARSAL_RECORD_MISSING = "REHEARSAL_RECORD_MISSING"
REHEARSAL_RECORD_MISMATCH = "REHEARSAL_RECORD_MISMATCH"
REHEARSAL_NOT_PASS = "REHEARSAL_NOT_PASS"
LIVE_SNAPSHOT_DIFFERENT = "LIVE_SNAPSHOT_DIFFERENT"
RECOVERY_UNDER_RELEASE_LOCK = "RECOVERY_UNDER_RELEASE_LOCK"
RECOVERY_NOT_QUALIFIED = "RECOVERY_NOT_QUALIFIED"

RELEASE_INSTRUCTION = (
    "pending migrations of a productive store run only inside a release: "
    "gepetto.cmd release <tag> (Core/Runbook.md, Release with one command)"
)


class AdmissionRefused(MarkedStateError):
    """No authority. ``code`` is the token; ``field`` names a record mismatch."""

    def __init__(
        self, code: str, path: Path, detail: str, *,
        marker: Optional[ProductiveMarker] = None, field: Optional[str] = None,
    ) -> None:
        self.code = code
        self.field = field
        super().__init__(Path(path), marker, detail)  # type: ignore[arg-type]


# ==========================================================================
# Byte-copy reads
# ==========================================================================


@dataclass(frozen=True)
class Pending:
    db_path: Path
    version: int
    highest: int
    versions: tuple[int, ...]


def _scratch(parent: Optional[Path]) -> tempfile.TemporaryDirectory:
    holder = tempfile.TemporaryDirectory(prefix="gepetto-admission-", dir=parent)
    if productive_marker(Path(holder.name) / "probe") is not None:
        holder.cleanup()
        raise AdmissionRefused(
            PENDING_UNREADABLE, Path(holder.name),
            "scratch for store copies lies under a productive state root",
        )
    return holder


def _copy_store(db_path: Path, into: Path) -> Path:
    """Byte copy of ``db_path`` and its ``-wal`` (never ``-shm``); reads only."""
    into.mkdir(parents=True, exist_ok=True)
    copy = into / db_path.name
    shutil.copyfile(db_path, copy)
    wal = db_path.with_name(db_path.name + "-wal")
    if wal.exists():
        shutil.copyfile(wal, copy.with_name(copy.name + "-wal"))
    return copy


def _discover(migrations_dir: Path) -> list[Any]:
    from Gepetto.persistence.runner import MigrationRunner

    return MigrationRunner(migrations_dir / "_", migrations_dir).discover_migrations()


def pending_from_copy(
    db_path: str | Path, migrations_dir: str | Path, *, scratch_dir: Optional[Path] = None,
) -> Pending:
    """The store's version and pending versions, read from a byte copy."""
    from Gepetto.persistence.runner import MigrationError

    path = Path(os.path.abspath(db_path))
    if not path.exists() or path.stat().st_size == 0:
        raise AdmissionRefused(
            STORE_MISSING, path,
            "the store is missing; migration never creates it -- "
            "`python -m Gepetto.persistence recover --db <name>` applies",
        )
    with _scratch(scratch_dir) as tmp:
        try:
            copy = _copy_store(path, Path(tmp) / "live")
            with closing(connect_read(copy)) as conn:
                version = applied_schema_version(conn)
        except (OSError, sqlite3.DatabaseError) as error:
            raise AdmissionRefused(
                PENDING_UNREADABLE, path, f"its copy does not read: {type(error).__name__}: {error}",
            ) from error
    if version is None:
        raise AdmissionRefused(PENDING_UNREADABLE, path, "its copy carries no schema version")
    try:
        known = [m.version for m in _discover(Path(migrations_dir))]
    except MigrationError as error:
        raise AdmissionRefused(PENDING_UNREADABLE, path, str(error)) from error
    highest = known[-1] if known else 0
    pending = tuple(v for v in known if v > version)
    if pending != tuple(range(version + 1, highest + 1)):
        raise AdmissionRefused(
            PENDING_UNREADABLE, path,
            f"migrations after v{version} are not contiguous: {list(pending)}",
        )
    return Pending(path, version, highest, pending)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ==========================================================================
# Lock and receipt
# ==========================================================================


def _identity():
    identity = production_identity()
    if identity is None:
        raise AdmissionRefused(
            NOT_PRODUCTION_ROOT, Path(os.getcwd()),
            "this code is not the active production release",
        )
    return identity


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_lock(prod_root: Path, identity, token: Optional[str]) -> dict[str, Any]:
    lock = prod_root / LOCK_NAME
    if not token:
        raise AdmissionRefused(RELEASE_MIGRATION_REQUIRED, lock, RELEASE_INSTRUCTION)
    if not os.path.lexists(lock):
        raise AdmissionRefused(
            RELEASE_LOCK_NOT_HELD, lock, f"no release lock; {RELEASE_INSTRUCTION}",
        )
    try:
        doc = _read_json(lock)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, lock, f"unreadable ({error})") from error
    problem = None
    if not isinstance(doc, dict) or set(doc) != LOCK_KEYS:
        problem = f"keys {sorted(doc) if isinstance(doc, dict) else type(doc).__name__}, expected {sorted(LOCK_KEYS)}"
    elif doc["op"] != LOCK_OP:
        problem = f"op {doc['op']!r}, expected {LOCK_OP!r}"
    elif doc["tag"] != identity.tag:
        problem = f"tag {doc['tag']!r}, this release is {identity.tag!r}"
    elif not isinstance(doc["token"], str) or not hmac.compare_digest(doc["token"], token):
        problem = "token differs from the one this call was given"
    elif type(doc["pid"]) is not int or doc["pid"] != os.getppid():
        problem = f"held by pid {doc['pid']!r}, not by this process's parent {os.getppid()}"
    elif not isinstance(doc["attempt_id"], str) or not _SAFE_ID.match(doc["attempt_id"]):
        problem = f"attempt_id {doc['attempt_id']!r} is not a receipt name"
    if problem:
        raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, lock, problem)
    return doc


def _read_receipt(prod_root: Path, identity, attempt_id: str) -> dict[str, Any]:
    path = prod_root / RECEIPT_DIR / f"{attempt_id}.json"
    try:
        doc = _read_json(path)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, f"unreadable ({error})") from error
    problem = None
    if not isinstance(doc, dict):
        problem = "not an object"
    elif doc.get("receipt_version") != RECEIPT_VERSION:
        problem = f"receipt_version {doc.get('receipt_version')!r}, expected {RECEIPT_VERSION}"
    elif doc.get("attempt_id") != attempt_id:
        problem = f"attempt_id {doc.get('attempt_id')!r}, the lock names {attempt_id!r}"
    elif doc.get("tag") != identity.tag or doc.get("commit") != identity.commit:
        problem = (f"names {doc.get('tag')!r} @ {doc.get('commit')!r}, this release is "
                   f"{identity.tag!r} @ {identity.commit!r}")
    elif doc.get("phase") not in MIGRATION_PHASES:
        problem = f"phase {doc.get('phase')!r}, migration needs one of {sorted(MIGRATION_PHASES)}"
    elif not isinstance(doc.get("snapshots"), list) or not isinstance(doc.get("rehearsals"), list):
        problem = "snapshots and rehearsals must be lists"
    if problem:
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, problem)
    return doc


def _one(entries: list, role: str, path: Path, what: str) -> Optional[dict[str, Any]]:
    found = [e for e in entries if isinstance(e, dict) and e.get("db") == role]
    if len(found) > 1:
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, f"{len(found)} {what} entries for {role}")
    return found[0] if found else None


# ==========================================================================
# Release migration
# ==========================================================================


@dataclass(frozen=True)
class MigrationAuthority:
    """Leave to migrate exactly ``db_path`` through ``versions`` in this attempt."""

    role: str
    db_path: Path
    versions: tuple[int, ...]
    migrations: tuple[tuple[str, str], ...]  # (file path, sha256) in order
    attempt_id: str
    record_digest: str
    lock_path: Path
    lock_pid: int
    lock_token: str

    def covers(self, db_path: str | Path, versions: tuple[int, ...]) -> bool:
        return (os.path.normcase(os.path.abspath(db_path)) == os.path.normcase(str(self.db_path))
                and tuple(versions) == self.versions)

    def recheck(self) -> None:
        """Cheap re-check right before use: same lock holder, same SQL bytes."""
        try:
            doc = _read_json(self.lock_path)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, self.lock_path, f"gone or unreadable ({error})") from error
        if (not isinstance(doc, dict) or doc.get("pid") != self.lock_pid
                or doc.get("pid") != os.getppid() or doc.get("attempt_id") != self.attempt_id
                or not isinstance(doc.get("token"), str)
                or not hmac.compare_digest(doc["token"], self.lock_token)):
            raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, self.lock_path, "the lock changed since authorization")
        for file, sha in self.migrations:
            path = Path(file)
            if not path.is_file() or _sha256(path) != sha:
                raise AdmissionRefused(
                    REHEARSAL_RECORD_MISMATCH, self.db_path,
                    f"migration {path.name} changed since authorization", field="migrations",
                )


def _mismatch(spec: "DbSpec", field: str, detail: str) -> AdmissionRefused:
    return AdmissionRefused(
        REHEARSAL_RECORD_MISMATCH, spec.db_path, f"{field}: {detail}", field=field,
    )


def _check_record(
    spec: "DbSpec", record: Any, pending: Pending, snapshot: dict[str, Any], identity,
) -> tuple[tuple[str, str], ...]:
    from Gepetto.persistence.migration_rehearsal import (
        RehearsalRefused,
        load_declarations,
        record_digest,
    )

    if not isinstance(record, dict):
        raise _mismatch(spec, "record", "not an object")
    if record.get("record_version") != RECORD_VERSION:
        raise _mismatch(spec, "record_version", f"{record.get('record_version')!r}, expected {RECORD_VERSION}")
    if record_digest(record) != record.get("record_digest"):
        raise _mismatch(spec, "record_digest", "does not match the record's content")
    if record.get("role") != spec.name:
        raise _mismatch(spec, "role", f"{record.get('role')!r}, expected {spec.name!r}")
    store = {"db_role": spec.db_role, "schema_owner": spec.schema_owner}
    if record.get("store") != store:
        raise _mismatch(spec, "store", f"{record.get('store')!r}, expected {store!r}")
    source = record.get("source")
    source = source if isinstance(source, dict) else {}
    if source.get("sha256") != snapshot.get("sha256"):
        raise _mismatch(spec, "source", f"sha256 {source.get('sha256')!r}, receipt snapshot {snapshot.get('sha256')!r}")
    candidate = {"kind": "release", "commit": identity.commit, "tag": identity.tag, "rehearsal": False}
    if record.get("candidate") != candidate:
        raise _mismatch(spec, "candidate", f"{record.get('candidate')!r}, expected {candidate!r}")
    by_version = {m.version: m.path for m in _discover(Path(spec.migrations_dir))}
    entries = record.get("migrations") or []
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise _mismatch(spec, "migrations", "not a list of migration entries")
    if [e.get("version") for e in entries] != list(pending.versions):
        raise _mismatch(spec, "migrations", f"versions {[e.get('version') for e in entries]}, "
                                            f"pending {list(pending.versions)}")
    bound = []
    for entry in entries:
        path = by_version[entry["version"]]
        if entry.get("status") != "applied" or entry.get("file") != path.name or entry.get("sha256") != _sha256(path):
            raise _mismatch(spec, "migrations", f"{path.name} differs from the rehearsed file")
        bound.append((str(path), entry["sha256"]))
    try:
        declarations = load_declarations(spec.migrations_dir)
    except RehearsalRefused as error:
        raise _mismatch(spec, "declarations", error.detail) from error
    bound_declarations = record.get("declarations")
    if not isinstance(bound_declarations, dict) or bound_declarations.get("sha256") != declarations.sha256:
        raise _mismatch(spec, "declarations", "the declaration file differs from the rehearsed one")
    if record.get("from_version") != pending.version:
        raise _mismatch(spec, "from_version", f"{record.get('from_version')!r}, live v{pending.version}")
    if record.get("to_version") != pending.highest:
        raise _mismatch(spec, "to_version", f"{record.get('to_version')!r}, code v{pending.highest}")
    if record.get("verdict") != PASS:
        raise AdmissionRefused(
            REHEARSAL_NOT_PASS, spec.db_path,
            f"rehearsal verdict {record.get('verdict')!r} ({', '.join(record.get('reasons') or [])})",
        )
    return tuple(bound)


def _differences(report: dict[str, Any]) -> str:
    parts = []
    for finding in report["findings"][:5]:
        where = finding["object"] + (f".{finding['column']}" if "column" in finding else "")
        example = (finding.get("examples") or [None])[0]
        parts.append(f"{finding['code']} {where} x{finding['count']}"
                     + (f" e.g. {json.dumps(example, sort_keys=True)}" if example else ""))
    return "; ".join(parts)


def _equivalence(roles: Iterator[tuple["DbSpec", Path, str]], scratch_dir: Optional[Path]) -> None:
    for spec, snapshot, sha in roles:
        with _scratch(scratch_dir) as tmp:
            base = Path(tmp)
            snap = base / "snapshot" / f"{spec.name}.db"
            snap.parent.mkdir()
            try:
                shutil.copyfile(snapshot, snap)
                live = _copy_store(spec.db_path, base / "live")
            except OSError as error:
                raise AdmissionRefused(LIVE_SNAPSHOT_DIFFERENT, spec.db_path, f"copy failed: {error}") from error
            if _sha256(snap) != sha:
                raise AdmissionRefused(
                    LIVE_SNAPSHOT_DIFFERENT, spec.db_path,
                    f"snapshot {snapshot} no longer has the receipt's sha256",
                )
            report = compare_stores(snap, live, ChangeDeclaration())
            if report["verdict"] != PASS:
                raise AdmissionRefused(
                    LIVE_SNAPSHOT_DIFFERENT, spec.db_path,
                    f"the live store differs from its snapshot {snapshot.name}: {_differences(report)}",
                )


def authorize_release_migration(
    specs: Mapping[str, "DbSpec"], release_lock: Optional[str], *,
    scratch_dir: Optional[Path] = None,
) -> dict[str, MigrationAuthority]:
    """One authority per role with pending work, or ``AdmissionRefused``.

    ``specs`` are the roles of this release (``DEFAULT_DB_REGISTRY`` in
    production); unmarked stores are not productive and are skipped. A role
    without pending work gets no authority and needs none.
    """
    identity = _identity()
    prod_root = identity.root.parent.parent
    marked = []
    for name in sorted(specs):
        spec = specs[name]
        if admit_state_path(spec.db_path) is not None:
            marked.append(spec)
    pending = {spec.name: pending_from_copy(spec.db_path, spec.migrations_dir, scratch_dir=scratch_dir)
               for spec in marked}
    affected = [spec for spec in marked if pending[spec.name].versions]
    if not affected:
        return {}  # no pending work: nothing to authorize, nothing needed
    lock = _read_lock(prod_root, identity, release_lock)
    receipt_path = prod_root / RECEIPT_DIR / f"{lock['attempt_id']}.json"
    receipt = _read_receipt(prod_root, identity, lock["attempt_id"])
    bound: dict[str, tuple[tuple[tuple[str, str], ...], dict[str, Any], dict[str, Any]]] = {}
    for spec in marked:
        rehearsal = _one(receipt["rehearsals"], spec.name, receipt_path, "rehearsal")
        if spec not in affected:
            record = (rehearsal or {}).get("record") or {}
            if record.get("migrations"):
                raise _mismatch(spec, "migrations", "the record rehearsed migrations the live store does not need")
            continue
        if rehearsal is None:
            raise AdmissionRefused(
                REHEARSAL_RECORD_MISSING, spec.db_path,
                f"the receipt carries no rehearsal for {spec.name} (pending {list(pending[spec.name].versions)})",
            )
        snapshot = _one(receipt["snapshots"], spec.name, receipt_path, "snapshot")
        if (snapshot is None or not isinstance(snapshot.get("path"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", str(snapshot.get("sha256")))):
            raise AdmissionRefused(RELEASE_RECEIPT_INVALID, receipt_path, f"no snapshot entry for {spec.name}")
        record = rehearsal.get("record")
        files = _check_record(spec, record, pending[spec.name], snapshot, identity)
        bound[spec.name] = (files, record, snapshot)
    _equivalence(
        ((spec, Path(bound[spec.name][2]["path"]), bound[spec.name][2]["sha256"]) for spec in affected),
        scratch_dir,
    )
    return {
        spec.name: MigrationAuthority(
            role=spec.name, db_path=Path(os.path.abspath(spec.db_path)),
            versions=pending[spec.name].versions, migrations=bound[spec.name][0],
            attempt_id=lock["attempt_id"], record_digest=bound[spec.name][1]["record_digest"],
            lock_path=prod_root / LOCK_NAME, lock_pid=lock["pid"], lock_token=lock["token"],
        )
        for spec in affected
    }


# ==========================================================================
# Qualified recovery
# ==========================================================================


@dataclass(frozen=True)
class RecoveryAuthority:
    """Leave to build one replacement for ``db_path`` at ``replacement``."""

    role: str
    db_path: Path
    failure_class: str
    replacement: Path

    def permits(self, path: str | Path) -> bool:
        """True only for this authority's own, not yet existing, replacement path."""
        candidate = Path(os.path.abspath(path))
        return (os.path.normcase(str(candidate)) == os.path.normcase(str(self.replacement))
                and not os.path.lexists(candidate))


def _integrity_of_copy(db_path: Path) -> Optional[str]:
    with _scratch(None) as tmp:
        try:
            copy = _copy_store(db_path, Path(tmp) / "live")
            with closing(connect_read(copy)) as conn:
                rows = conn.execute("PRAGMA integrity_check").fetchall()
        except (OSError, sqlite3.DatabaseError) as error:
            return f"{type(error).__name__}: {error}"
    return None if rows == [("ok",)] else "; ".join(str(r[0]) for r in rows[:5])


def authorize_qualified_recovery(spec: "DbSpec", failure_class: Optional[str]) -> RecoveryAuthority:
    """Admit the rebuild of a missing or corrupt productive store, or refuse."""
    path = Path(os.path.abspath(spec.db_path))
    if failure_class not in QUALIFIED_FAILURE_CLASSES:
        raise AdmissionRefused(
            RECOVERY_NOT_QUALIFIED, path,
            f"failure class {failure_class!r}: only a missing or corrupt store is rebuilt "
            "(a healthy store needs nothing, an outdated one a release)",
        )
    identity = _identity()
    marker = admit_state_path(path)
    if marker is None:
        raise AdmissionRefused(RECOVERY_NOT_QUALIFIED, path, "not a productive store")
    lock = identity.root.parent.parent / LOCK_NAME
    if os.path.lexists(lock):
        raise AdmissionRefused(
            RECOVERY_UNDER_RELEASE_LOCK, path,
            f"a release holds {lock}; recovery waits until it ends", marker=marker,
        )
    absent = not path.exists() or path.stat().st_size == 0
    if failure_class == "missing_empty" and not absent:
        raise AdmissionRefused(RECOVERY_NOT_QUALIFIED, path, "the store is present", marker=marker)
    if failure_class == "file_header_corruption":
        if absent:
            raise AdmissionRefused(RECOVERY_NOT_QUALIFIED, path, "the store is missing, not corrupt", marker=marker)
        if _integrity_of_copy(path) is None:
            raise AdmissionRefused(
                RECOVERY_NOT_QUALIFIED, path, "a copy of the store passes integrity_check", marker=marker,
            )
    replacement = path.with_name(f"{path.name}.rebuild-tmp.{uuid.uuid4().hex}")
    return RecoveryAuthority(spec.name, path, failure_class, replacement)
