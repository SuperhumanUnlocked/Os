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
* ``authorize_release_migration`` -- all-or-nothing for one release. With a
  token it checks the lock (closed key set, ``op`` release, ``tag`` = identity,
  token equal, ``pid == os.getppid()``) and the receipt its ``attempt_id``
  names (same tag and commit, migration phase). Then every marked role's
  version-2 rehearsal record (role/store, source sha256, candidate, migration
  and declaration hashes, versions, ``record_digest``, verdict PASS, or
  APPROVAL_REQUIRED with each required approval matched once in the receipt), its
  reference block and role state, and the Registry's binding to the
  Governance record. A changed reference artifact must be reproduced from the
  outgoing and executing release trees; a role the release does not write
  (not MUTATED) is re-checked on a live copy only where the release depends
  on it; the productive input of every ADD must reproduce its digest. Only
  then are copies of the MUTATED roles' live stores compared with their
  bound snapshots (``compare_stores``, nothing declared). The result is one
  ``MigrationAuthority`` per MUTATED role (its versions and ADD IDs), or a
  refusal and no authority at all.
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
    PRODUCTIVE_RELEASE_INSTRUCTION,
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
# A store-generation build (BL-195) runs in its own phase, before SWITCH.
BUILD_PHASES = frozenset({"BUILDING"})
# The receipt's optional `generation` block: which freeze record a build
# copies from (a release id or "base") and that record file's sha256.
RECEIPT_GENERATION_KEYS = frozenset({"outgoing", "freeze_sha256"})
# Added by the flow, never read by a build: `candidate` once the build is done
# (BL-195 WO-4-B), {"id": <release id>, "state": "COMPLETE"}; `retire`, the
# confirmed retirement list and its outcome (WO-4-C), an object.
RECEIPT_GENERATION_OPTIONAL = frozenset({"candidate", "retire"})
RECEIPT_CANDIDATE_KEYS = frozenset({"id", "state"})
RECORD_VERSION = 2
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
REFERENCE_LIVE_DIFFERENT = "REFERENCE_LIVE_DIFFERENT"
REFERENCE_INPUT_CHANGED = "REFERENCE_INPUT_CHANGED"
APPROVAL_MISSING = "APPROVAL_MISSING"
APPROVAL_NOT_REQUIRED = "APPROVAL_NOT_REQUIRED"

# What binds a receipt approval beyond the record's own required entry.
APPROVAL_BINDING_KEYS = ("attempt_id", "tag", "commit", "record_digest")
RECOVERY_UNDER_RELEASE_LOCK = "RECOVERY_UNDER_RELEASE_LOCK"
RECOVERY_NOT_QUALIFIED = "RECOVERY_NOT_QUALIFIED"

RELEASE_INSTRUCTION = PRODUCTIVE_RELEASE_INSTRUCTION  # one wording source: state_root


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


def _read_receipt(prod_root: Path, identity, attempt_id: str, *,
                  phases: frozenset[str] = MIGRATION_PHASES,
                  purpose: str = "migration") -> dict[str, Any]:
    """The receipt the lock names, checked for ``identity`` in one of ``phases``.

    Keys it does not check are ignored, so a block added later (the
    `generation` block) leaves release migration as it was.
    """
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
    elif doc.get("phase") not in phases:
        problem = f"phase {doc.get('phase')!r}, {purpose} needs one of {sorted(phases)}"
    elif not isinstance(doc.get("snapshots"), list) or not isinstance(doc.get("rehearsals"), list):
        problem = "snapshots and rehearsals must be lists"
    if problem:
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, problem)
    return doc


def read_generation_block(receipt: Mapping[str, Any], path: Path) -> dict[str, str]:
    """The receipt's `generation` block, or ``RELEASE_RECEIPT_INVALID``.

    ``RECEIPT_GENERATION_KEYS``, and at most ``RECEIPT_GENERATION_OPTIONAL``
    besides: ``outgoing`` is non-empty text (a release id or "base", judged by
    the build), ``freeze_sha256`` 64 lowercase hex, ``candidate`` (once the
    flow recorded the built generation) an object with exactly
    ``RECEIPT_CANDIDATE_KEYS``, ``retire`` an object. Read only by a
    store-generation build.
    """
    block = receipt.get("generation")
    keys = set(block) if isinstance(block, dict) else set()
    if (not isinstance(block, dict) or not RECEIPT_GENERATION_KEYS <= keys
            or not keys <= RECEIPT_GENERATION_KEYS | RECEIPT_GENERATION_OPTIONAL):
        found = sorted(block) if isinstance(block, dict) else type(block).__name__
        raise AdmissionRefused(
            RELEASE_RECEIPT_INVALID, path,
            f"generation block {found}, expected keys {sorted(RECEIPT_GENERATION_KEYS)}"
            f" (optional {sorted(RECEIPT_GENERATION_OPTIONAL)})",
        )
    if "candidate" in block and (not isinstance(block["candidate"], dict)
                                 or set(block["candidate"]) != RECEIPT_CANDIDATE_KEYS):
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path,
                               f"generation.candidate must be an object with exactly {sorted(RECEIPT_CANDIDATE_KEYS)}")
    if "retire" in block and not isinstance(block["retire"], dict):
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, "generation.retire must be an object")
    if not isinstance(block["outgoing"], str) or not block["outgoing"]:
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, "generation.outgoing must be non-empty text")
    if not re.fullmatch(r"[0-9a-f]{64}", str(block["freeze_sha256"])):
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, path, "generation.freeze_sha256 must be 64 lowercase hex")
    return dict(block)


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
    """Leave for one MUTATED role in this attempt: migrate exactly ``db_path``
    through ``versions`` (possibly none) and ADD exactly ``added_ids``.

    For a role with ADDs it also carries what keeps them bound: the record's
    ``input_digest``, the artifact sha256 pair (outgoing, candidate) and the
    two release trees and instance directory the input is re-read from.
    """

    role: str
    db_path: Path
    versions: tuple[int, ...]
    migrations: tuple[tuple[str, str], ...]  # (file path, sha256) in order
    attempt_id: str
    record_digest: str
    lock_path: Path
    lock_pid: int
    lock_token: str
    added_ids: tuple[str, ...] = ()
    input_digest: Optional[str] = None
    artifact: Optional[tuple[str, str]] = None
    outgoing_root: Optional[Path] = None
    candidate_root: Optional[Path] = None
    instance_dir: Optional[Path] = None

    def covers(self, db_path: str | Path, versions: tuple[int, ...]) -> bool:
        return (os.path.normcase(os.path.abspath(db_path)) == os.path.normcase(str(self.db_path))
                and tuple(versions) == self.versions)

    def covers_ids(self, db_path: str | Path, ids: Any) -> bool:
        """True iff ``ids`` are exactly this authority's ADD IDs on ``db_path``."""
        return (os.path.normcase(os.path.abspath(db_path)) == os.path.normcase(str(self.db_path))
                and frozenset(ids) == frozenset(self.added_ids))

    def recheck(self) -> None:
        """Cheap re-check right before use: same lock holder, same SQL bytes,
        and for ADDs the same artifacts and the same productive input."""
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
        if self.added_ids:
            diff = _reference_diff(self.role, self.db_path, self.outgoing_root, self.candidate_root)
            if (diff.outgoing_sha256, diff.candidate_sha256) != self.artifact:
                raise AdmissionRefused(
                    REHEARSAL_RECORD_MISMATCH, self.db_path,
                    "reference: an artifact changed since authorization", field="reference",
                )
            _require_input(self.role, self.db_path, diff, self.added_ids, self.instance_dir,
                           self.input_digest)


def _reference_diff(db_role: str, db_path: Path, outgoing: Optional[Path], candidate: Optional[Path]):
    from Gepetto.persistence import reference_intake as ri

    try:
        return ri.diff_reference(db_role, Path(outgoing), Path(candidate))  # type: ignore[arg-type]
    except ri.ReferenceRefused as refused:
        raise AdmissionRefused(
            REHEARSAL_RECORD_MISMATCH, db_path, f"reference: {refused.code.value}: {refused.detail}",
            field="reference",
        ) from refused


def _input_digest(db_role: str, diff, added: tuple[str, ...], instance_dir: Optional[Path]) -> str:
    """The digest the rehearsal recorded for the productive input of ``added``
    (the same reader calls as ``migration_rehearsal``)."""
    from Gepetto.persistence import reference_intake as ri

    if db_role == "governance":
        return ri.read_topology_inputs(diff.restricted_to(added), instance_dir).digest
    return ri.read_placement_inputs(diff, instance_dir, ids=added).digest


def _require_input(db_role: str, db_path: Path, diff, added: tuple[str, ...],
                   instance_dir: Optional[Path], recorded: Optional[str]) -> None:
    from Gepetto.persistence import reference_intake as ri

    try:
        digest = _input_digest(db_role, diff, added, instance_dir)
    except ri.ReferenceRefused as refused:
        raise AdmissionRefused(
            REFERENCE_INPUT_CHANGED, db_path,
            f"the productive input of {', '.join(added)} no longer reads: {refused.code.value}: "
            f"{refused.subject}",
        ) from refused
    if digest != recorded:
        raise AdmissionRefused(
            REFERENCE_INPUT_CHANGED, db_path,
            f"the productive input of {', '.join(added)} differs from the rehearsed one",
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
    from Gepetto.persistence.migration_rehearsal import APPROVAL_REQUIRED

    required = record.get("approvals_required")
    if not isinstance(required, list) or not all(isinstance(a, dict) for a in required):
        raise _mismatch(spec, "approvals_required", "not a list of approval entries")
    verdict = record.get("verdict")
    admissible = ((verdict == PASS and not required)
                  or (verdict == APPROVAL_REQUIRED and required and not record.get("reasons")))
    if not admissible:
        raise AdmissionRefused(
            REHEARSAL_NOT_PASS, spec.db_path,
            f"rehearsal verdict {verdict!r} ({', '.join(record.get('reasons') or [])})",
        )
    return tuple(bound)


def approval_entry(required: Mapping[str, Any], record: Mapping[str, Any], *,
                   attempt_id: str, tag: str, commit: str) -> dict[str, Any]:
    """The receipt entry that approves one ``approvals_required`` item of
    ``record`` in this release attempt: the item (kind, db and its binding)
    plus ``attempt_id``, ``tag``, ``commit`` and the record's ``record_digest``
    (``APPROVAL_BINDING_KEYS``, in that order)."""
    binding = (attempt_id, tag, commit, record["record_digest"])
    return {**dict(required), **dict(zip(APPROVAL_BINDING_KEYS, binding, strict=True))}


def _approval_name(entry: Mapping[str, Any]) -> str:
    what = entry.get("id", entry.get("version"))
    return f"{entry.get('kind')} {entry.get('db')} {what}"


def _check_approvals(bound: Mapping[str, Any], receipt: dict[str, Any], receipt_path: Path,
                     attempt_id: str, identity) -> None:
    """Every required approval needs exactly one receipt entry equal in every
    bound field; an entry no record requires refuses too. One never covers
    another; an approval never changes a record."""
    given = receipt.get("approvals", [])
    if not isinstance(given, list) or not all(isinstance(e, dict) for e in given):
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, receipt_path, "approvals must be a list of objects")
    expected = [
        (b.spec, approval_entry(required, b.record, attempt_id=attempt_id, tag=identity.tag,
                                commit=identity.commit))
        for b in bound.values() for required in b.record["approvals_required"]
    ]
    for spec, entry in expected:
        if sum(1 for e in given if e == entry) != 1:
            raise AdmissionRefused(
                APPROVAL_MISSING, spec.db_path,
                f"{_approval_name(entry)} needs exactly one matching approval in the receipt",
            )
    wanted = [entry for _, entry in expected]
    for entry in given:
        if entry not in wanted or sum(1 for e in given if e == entry) != 1:
            raise AdmissionRefused(
                APPROVAL_NOT_REQUIRED, receipt_path,
                f"approval {_approval_name(entry)} is not required by any record of this release",
            )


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


@dataclass
class _Bound:
    """One marked role as admission judges it."""

    spec: "DbSpec"
    record: dict[str, Any]
    snapshot: dict[str, Any]
    migrations: tuple[tuple[str, str], ...]
    block: Optional[dict[str, Any]] = None
    added: tuple[str, ...] = ()
    state: str = ""
    diff: Any = None  # ReferenceDiff for a reference role whose artifact changed


def _check_states(bound: Mapping[str, _Bound], pending: Mapping[str, Pending]) -> None:
    """Block presence, the role state against pending versions and added IDs,
    and the Registry's binding to the Governance record."""
    from Gepetto.persistence.migration_rehearsal import (
        DEPENDENCY,
        MUTATED,
        OBSERVED,
        REFERENCE_ROLES,
    )

    for b in bound.values():
        block = b.record.get("reference")
        if b.spec.db_role in REFERENCE_ROLES:
            if not isinstance(block, dict):
                raise _mismatch(b.spec, "reference", f"a {b.spec.db_role} record needs its reference block")
            added = block.get("added")
            if not isinstance(added, list) or not all(isinstance(i, str) for i in added):
                raise _mismatch(b.spec, "reference", "added is not a list of IDs")
            b.block, b.added = block, tuple(added)
        elif block is not None:
            raise _mismatch(b.spec, "reference", "a role without a reference artifact carries no block")
    by_role = {b.spec.db_role: b for b in bound.values()}
    registry_adds = bool(by_role["registry"].added) if "registry" in by_role else False
    for b in bound.values():
        if pending[b.spec.name].versions or b.added:
            expected = MUTATED
        elif b.spec.db_role == "governance" and registry_adds:
            expected = DEPENDENCY
        else:
            expected = OBSERVED
        if b.record.get("state") != expected:
            raise _mismatch(b.spec, "state", f"{b.record.get('state')!r}, pending versions and added IDs say {expected}")
        b.state = expected
    registry = by_role.get("registry")
    if registry is not None and registry.block is not None:
        governance = by_role.get("governance")
        expected_digest = None if governance is None else governance.record.get("record_digest")
        if expected_digest is None or registry.block.get("governance_record_digest") != expected_digest:
            raise _mismatch(registry.spec, "governance_record_digest",
                            "does not name the Governance record of this receipt")


def _check_artifacts(bound: Mapping[str, _Bound], identity, receipt: dict[str, Any],
                     receipt_path: Path) -> tuple[Optional[Path], Path]:
    """A changed artifact must be reproduced from the outgoing and executing
    trees: both sha256 (and Governance's manifest sha256)."""
    from Gepetto.persistence import reference_intake as ri

    executing = identity.root
    changed = [b for b in bound.values() if b.block is not None
               and not (isinstance(b.block.get("artifact"), dict) and b.block["artifact"].get("unchanged"))]
    if not changed:
        return None, executing
    release_id = receipt.get("outgoing_release_id")
    if not isinstance(release_id, str) or not _SAFE_ID.match(release_id):
        raise AdmissionRefused(RELEASE_RECEIPT_INVALID, receipt_path,
                               f"outgoing_release_id {release_id!r} does not name the outgoing release")
    outgoing = identity.root.parent / release_id
    for b in changed:
        artifact = b.block.get("artifact")
        if not isinstance(artifact, dict):
            raise _mismatch(b.spec, "reference", "no artifact hashes")
        b.diff = _reference_diff(b.spec.db_role, b.spec.db_path, outgoing, executing)
        if (b.diff.outgoing_sha256, b.diff.candidate_sha256) != (
                artifact.get("outgoing_sha256"), artifact.get("candidate_sha256")):
            raise _mismatch(b.spec, "reference", "the artifact sha256 differ from the release trees'")
        if b.spec.db_role == "governance":
            manifest = ri.authz_manifest_path(executing)
            sha = _sha256(manifest) if manifest.is_file() else None
            if sha != b.block.get("manifest_sha256"):
                raise _mismatch(b.spec, "reference", "the authz manifest sha256 differs from the executing tree's")
    return outgoing, executing


def _live_copy(stack: Any, spec: "DbSpec", scratch_dir: Optional[Path]) -> Path:
    tmp = stack.enter_context(_scratch(scratch_dir))
    try:
        return _copy_store(Path(spec.db_path), Path(tmp) / "live")
    except OSError as error:
        raise AdmissionRefused(REFERENCE_LIVE_DIFFERENT, spec.db_path, f"copy failed: {error}") from error


def _check_live(bound: Mapping[str, _Bound], executing: Path, scratch_dir: Optional[Path]) -> None:
    """Targeted live re-checks of the roles the release does not write: the
    judged IDs of a changed artifact, and the clients the Registry ADDs
    depend on. Unrelated drift is not looked at."""
    from contextlib import ExitStack

    from Gepetto.persistence import reference_intake as ri
    from Gepetto.persistence.migration_rehearsal import MUTATED, _differences_digest

    by_role = {b.spec.db_role: b for b in bound.values()}
    with ExitStack() as stack:
        copies: dict[str, Path] = {}

        def copy_of(b: _Bound) -> Path:
            if b.spec.name not in copies:
                copies[b.spec.name] = _live_copy(stack, b.spec, scratch_dir)
            return copies[b.spec.name]

        for b in bound.values():
            if b.diff is None or b.state == MUTATED:
                continue
            recorded = {(e.get("id"), e.get("origin"), e.get("verdict"), e.get("differences_digest"))
                        for e in b.block.get("ids") or [] if isinstance(e, dict)}
            try:
                live = {(v.id, v.origin, v.verdict.value, _differences_digest(v))
                        for v in ri.judge_store(b.diff, copy_of(b)).verdicts}
            except ri.ReferenceRefused as refused:
                raise AdmissionRefused(REFERENCE_LIVE_DIFFERENT, b.spec.db_path,
                                       f"{refused.code.value}: {refused.detail}") from refused
            if live != recorded:
                ids = sorted({str(e[0]) for e in live ^ recorded})
                raise AdmissionRefused(
                    REFERENCE_LIVE_DIFFERENT, b.spec.db_path,
                    f"live {b.spec.db_role} no longer judges as rehearsed for {', '.join(ids)}",
                )
        registry, governance = by_role.get("registry"), by_role.get("governance")
        if registry is None or registry.block is None or governance is None:
            return
        for dep in registry.block.get("dependencies") or []:
            client_id = dep.get("client_id") if isinstance(dep, dict) else None
            if client_id in governance.added or governance.state == MUTATED:
                continue  # added by this release, or governance is compared in full
            try:
                digest = ri.public_row_digest(copy_of(governance), "governance", executing, client_id)
            except ri.ReferenceRefused as refused:
                raise AdmissionRefused(REFERENCE_LIVE_DIFFERENT, governance.spec.db_path,
                                       f"{refused.code.value}: {refused.detail}") from refused
            if digest is None or digest != dep.get("client_digest"):
                raise AdmissionRefused(
                    REFERENCE_LIVE_DIFFERENT, governance.spec.db_path,
                    f"client {client_id}, a precondition of profile {dep.get('profile_id')}, "
                    "differs live from the rehearsed state",
                )


def authorize_release_migration(
    specs: Mapping[str, "DbSpec"], release_lock: Optional[str], *,
    scratch_dir: Optional[Path] = None, instance_dir: Optional[Path] = None,
) -> dict[str, MigrationAuthority]:
    """One authority per MUTATED role, or ``AdmissionRefused`` and none at all.

    ``specs`` are the roles of this release (``DEFAULT_DB_REGISTRY`` in
    production); unmarked stores are not productive and are skipped.
    ``instance_dir`` holds the productive input files (default
    ``config.loader.resolve_instance_dir()``). Order, every refusal before any
    authority exists:

    1. Without a token: nothing pending → ``{}``; pending → refused. With a
       token: the lock and the receipt are always read; a receipt without
       rehearsals while nothing is pending → ``{}``.
    2. Every marked role's version-2 record (``_check_record``: digest, role,
       store, snapshot sha256, candidate, migrations = the pending ones,
       versions, verdict PASS), then its block and state, and the Registry's
       binding to the Governance record.
    3. A changed artifact is reproduced from the outgoing
       (``outgoing_release_id``, the directory id of the executing release's
       sibling in the ``releases`` directory) and executing trees.
    4. Roles not MUTATED: targeted live re-checks (judged IDs, Registry ADD
       clients) -- ``REFERENCE_LIVE_DIFFERENT``.
    5. Roles with added IDs: the productive input reproduces ``input_digest``
       -- ``REFERENCE_INPUT_CHANGED``.
    6. MUTATED roles only: live store against its snapshot, nothing declared.
    """
    return _authorize(specs, release_lock, _identity(), MIGRATION_PHASES, "migration",
                      scratch_dir=scratch_dir, instance_dir=instance_dir)


def authorize_build_migration(
    specs: Mapping[str, "DbSpec"], release_lock: str, identity, *,
    scratch_dir: Optional[Path] = None, instance_dir: Optional[Path] = None,
) -> dict[str, MigrationAuthority]:
    """``authorize_release_migration`` for a store-generation build (BL-195).

    The same checks in the same order, with two differences only: the
    identity is the building candidate's own (``identity``, from its open
    ``generation_build.BuildContext`` -- it is not the active release), and
    the receipt must be in phase BUILDING. ``specs`` name the build's TARGET
    stores; the lock must be held by this process's parent as for a migration.
    """
    return _authorize(specs, release_lock, identity, BUILD_PHASES, "a store-generation build",
                      scratch_dir=scratch_dir, instance_dir=instance_dir)


def _authorize(
    specs: Mapping[str, "DbSpec"], release_lock: Optional[str], identity,
    phases: frozenset[str], purpose: str, *,
    scratch_dir: Optional[Path], instance_dir: Optional[Path],
) -> dict[str, MigrationAuthority]:
    """The body of ``authorize_release_migration`` (see there) for ``identity``
    and a receipt in one of ``phases``."""
    prod_root = identity.root.parent.parent
    marked = []
    for name in sorted(specs):
        spec = specs[name]
        if admit_state_path(spec.db_path) is not None:
            marked.append(spec)
    pending = {spec.name: pending_from_copy(spec.db_path, spec.migrations_dir, scratch_dir=scratch_dir)
               for spec in marked}
    any_pending = any(p.versions for p in pending.values())
    if not release_lock and not any_pending:
        return {}  # no token, no pending work: nothing to authorize
    lock = _read_lock(prod_root, identity, release_lock)
    receipt_path = prod_root / RECEIPT_DIR / f"{lock['attempt_id']}.json"
    receipt = _read_receipt(prod_root, identity, lock["attempt_id"], phases=phases, purpose=purpose)
    if not receipt["rehearsals"] and not any_pending:
        _check_approvals({}, receipt, receipt_path, lock["attempt_id"], identity)
        return {}  # the release changes no store
    bound: dict[str, _Bound] = {}
    for spec in marked:
        rehearsal = _one(receipt["rehearsals"], spec.name, receipt_path, "rehearsal")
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
        bound[spec.name] = _Bound(spec, record, snapshot, files)
    _check_approvals(bound, receipt, receipt_path, lock["attempt_id"], identity)
    _check_states(bound, pending)
    outgoing, executing = _check_artifacts(bound, identity, receipt, receipt_path)
    _check_live(bound, executing, scratch_dir)
    for b in bound.values():
        if b.added and b.diff is None:
            raise _mismatch(b.spec, "reference", "added IDs over an artifact recorded as unchanged")
        if b.added:
            _require_input(b.spec.db_role, b.spec.db_path, b.diff, b.added, instance_dir,
                           b.block.get("input_digest"))
    from Gepetto.persistence.migration_rehearsal import MUTATED

    mutated = [b for b in bound.values() if b.state == MUTATED]
    _equivalence(((b.spec, Path(b.snapshot["path"]), b.snapshot["sha256"]) for b in mutated), scratch_dir)
    return {
        b.spec.name: MigrationAuthority(
            role=b.spec.name, db_path=Path(os.path.abspath(b.spec.db_path)),
            versions=pending[b.spec.name].versions, migrations=b.migrations,
            attempt_id=lock["attempt_id"], record_digest=b.record["record_digest"],
            lock_path=prod_root / LOCK_NAME, lock_pid=lock["pid"], lock_token=lock["token"],
            added_ids=b.added,
            input_digest=b.block.get("input_digest") if b.added else None,
            artifact=(b.diff.outgoing_sha256, b.diff.candidate_sha256) if b.diff is not None else None,
            outgoing_root=outgoing if b.added else None,
            candidate_root=executing if b.added else None,
            instance_dir=Path(instance_dir) if instance_dir is not None else None,
        )
        for b in mutated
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
