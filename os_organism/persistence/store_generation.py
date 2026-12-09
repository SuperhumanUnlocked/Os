"""
Store generations -- the one definition of a release-bound store set.

A *capable* release keeps the four generation roles of a marked state root in
its own generation, ``<state root>/generations/<release id>/<role>/``, instead
of the shared ``<state root>/<role>/``. ``state_root`` resolves and admits that
layout; this module only defines it, so the builder (``generation_build``),
the release scripts and the retirement step read the same facts the resolver
does:

* the ``generation.json`` format (kind, schema version, closed key set,
  states, file entries);
* the capability test (``tools/release/store-generations.v1`` in the tree);
* the closed list of what counts as a *base store* of a generation role;
* the validity check, the building check and the freeze probe;
* the freeze-record format v1 (``FreezeRecord``, ``FileRecord``) and the
  sha256 a receipt binds a freeze record by.

Validity, build integrity and frozen integrity are three separate checks.
Validity reads the record and checks that the store files exist -- no sizes,
no hashes. A freeze record's presence is the freeze verdict; its content
(``read_freeze_record``) is what a builder copying a frozen source requires.
Build integrity (``build_integrity_problem``: the sizes and hashes of a
COMPLETE generation's ``files``) is a check of its own; the release flow runs
it.

Stdlib only and no import of ``state_root``: ``state_root`` imports this
module at module scope, and importing either must stay free of config.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------

#: The store roles that live in a generation. Every other store role (log,
#: epoptis, dist, deploy-locks) stays shared at the state root, as do the
#: deployment binding file and the productive marker.
GENERATION_ROLES: frozenset[str] = frozenset({
    "registry", "governance", "access", "assessment",
})

#: ``<state root>/<GENERATIONS_DIR_NAME>/<release id>/``
GENERATIONS_DIR_NAME = "generations"
#: The record inside each generation directory.
GENERATION_FILE_NAME = "generation.json"

#: The capability file, relative to a release tree. Its presence makes the
#: tree capable; its content is not read. A tree without it resolves and
#: admits exactly as before generations existed.
CAPABILITY_FILE = Path("tools") / "release" / "store-generations.v1"

#: Freeze records: ``<ProdRoot>/release-ops/generation-frozen/<id | base>.json``.
_FREEZE_DIR = Path("release-ops") / "generation-frozen"
#: The generation name of the base layout (stores directly under the state
#: root) in a freeze record and a receipt; never a release id.
BASE_GENERATION = "base"


def store_file_name(role: str) -> str:
    """The store file of ``role`` inside its role directory: ``<role>.db``."""
    return f"{role}.db"


def release_id_problem(release_id: object) -> Optional[str]:
    """Why ``release_id`` cannot name a generation directory, or ``None``.

    A generation is one directory below ``generations``: a name with a
    separator, a drive, ``.`` or ``..`` would resolve somewhere else.
    """
    if not isinstance(release_id, str) or not release_id:
        return "a release id must be a non-empty string"
    if release_id in (".", "..") or any(sep in release_id for sep in ("/", "\\", ":")):
        return f"release id {release_id!r} is not a single directory name"
    if release_id.lower() == BASE_GENERATION:
        return (f"release id {release_id!r} is reserved: {BASE_GENERATION!r} names "
                "the base store layout in freeze records")
    return None


# --------------------------------------------------------------------------
# generation.json, format v1
# --------------------------------------------------------------------------

GENERATION_KIND = "gepetto.store-generation"
GENERATION_SCHEMA_VERSION = 1

#: Closed key set: an extra or a missing key is a format mismatch, as in the
#: release manifest -- a writer that adds something bumps the version.
GENERATION_KEYS: frozenset[str] = frozenset({
    "kind", "schema_version", "release_id", "commit", "built_from",
    "attempt_id", "state", "completed_at", "files",
})

STATE_BUILDING = "BUILDING"
STATE_COMPLETE = "COMPLETE"
GENERATION_STATES: frozenset[str] = frozenset({STATE_BUILDING, STATE_COMPLETE})

#: ``built_from`` is the release id of the generation it was copied from, or
#: one of these two sources.
BUILT_FROM_BASE = "base"
BUILT_FROM_BOOTSTRAP = "bootstrap"

#: Keys of one ``files`` entry.
FILE_ENTRY_KEYS: frozenset[str] = frozenset({"role", "name", "bytes", "sha256"})


def validity_problem(directory: Path, *, release_id: str, commit: str) -> Optional[str]:
    """Why the generation at ``directory`` is not usable, or ``None`` when it is.

    Valid means: ``generation.json`` is format v1 with exactly
    ``GENERATION_KEYS``, its ``release_id`` is the directory's name and equals
    ``release_id``, its ``commit`` equals ``commit`` (the tree's manifest), its
    state is COMPLETE, and each generation role has its ``<role>.db`` file.
    No sizes and no hashes: those are build integrity, a separate check.
    """
    problem = complete_record_problem(directory, release_id=release_id, commit=commit)
    if problem is not None:
        return problem
    absent = [
        str(directory / role / store_file_name(role))
        for role in sorted(GENERATION_ROLES)
        if not (directory / role / store_file_name(role)).is_file()
    ]
    if absent:
        return f"store file(s) missing: {', '.join(absent)}"
    return None


def complete_record_problem(directory: Path, *, release_id: str, commit: str) -> Optional[str]:
    """Why the generation record at ``directory`` is not a COMPLETE one, or ``None``.

    The record half of ``validity_problem`` -- the same checks, state
    COMPLETE -- without the store-file presence. Read-only: it reads
    ``generation.json`` and nothing else. For an observer that reports a
    missing store file per store instead of refusing the generation whole;
    admission keeps ``validity_problem``.
    """
    return _record_problem(directory, release_id=release_id, commit=commit,
                           state=STATE_COMPLETE)


def building_problem(directory: Path, *, release_id: str, commit: str) -> Optional[str]:
    """Why the generation at ``directory`` is not one being built, or ``None``.

    The same record checks as ``validity_problem``, with state BUILDING and no
    store files required: a build writes them. Build admission reads this.
    """
    return _record_problem(directory, release_id=release_id, commit=commit,
                           state=STATE_BUILDING)


def _record_problem(directory: Path, *, release_id: str, commit: str,
                    state: str) -> Optional[str]:
    """The record checks of a generation that must be in ``state``."""
    record = directory / GENERATION_FILE_NAME
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return f"{record} does not exist"
    except (OSError, UnicodeDecodeError) as error:
        return f"{record} is unreadable ({error})"
    except ValueError as error:
        return f"{record} is not valid JSON ({error})"
    if not isinstance(data, dict):
        return f"{record} is not a JSON object"
    missing = sorted(GENERATION_KEYS - data.keys())
    extra = sorted(data.keys() - GENERATION_KEYS)
    if missing or extra:
        parts = ([f"missing keys {missing}"] if missing else []) + (
            [f"unknown keys {extra}"] if extra else [])
        return f"{record}: " + "; ".join(parts)
    if data["kind"] != GENERATION_KIND:
        return f"{record}: kind {data['kind']!r}, expected {GENERATION_KIND!r}"
    version = data["schema_version"]
    if type(version) is not int or version != GENERATION_SCHEMA_VERSION:
        return f"{record}: schema_version {version!r}, expected {GENERATION_SCHEMA_VERSION}"
    if data["release_id"] != directory.name:
        return (f"{record}: release_id {data['release_id']!r} is not its "
                f"directory name {directory.name!r}")
    if data["release_id"] != release_id:
        return f"{record}: release_id {data['release_id']!r}, this release is {release_id!r}"
    if data["commit"] != commit:
        return f"{record}: commit {data['commit']!r}, this release's manifest says {commit!r}"
    found = data["state"]
    if found not in GENERATION_STATES:
        return f"{record}: state {found!r}, expected one of {sorted(GENERATION_STATES)}"
    if found != state:
        return f"{record}: state {found}, not {state}"
    return None


# --------------------------------------------------------------------------
# Capability and freeze: presence is the verdict
# --------------------------------------------------------------------------


def _present(path: Path) -> tuple[bool, str]:
    """``(present, detail)`` for an entry whose mere existence decides.

    Fail closed: only a definite "no such entry" is absence. An entry that
    cannot be inspected (access denied, a file where a directory belongs) is
    treated as present.
    """
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False, "absent"
    except OSError as error:
        return True, f"not inspectable ({error})"
    return True, "present"


def tree_is_capable(release_root: Path) -> bool:
    """True iff ``release_root`` carries ``CAPABILITY_FILE`` (fail closed)."""
    return _present(Path(release_root) / CAPABILITY_FILE)[0]


def freeze_record_path(release_root: Path, release_id: str) -> Path:
    """Where the freeze record of ``release_id`` lies for code at ``release_root``.

    ``<release_root>/../../release-ops/generation-frozen/<release_id>.json``:
    a release root is ``<ProdRoot>/releases/<id>``, so this is the ProdRoot's
    ``release-ops`` directory beside ``releases``.
    """
    return Path(release_root).parent.parent / _FREEZE_DIR / f"{release_id}.json"


def freeze_problem(record: Path) -> Optional[str]:
    """Why the generation is frozen, or ``None`` when no record exists.

    The record's presence is the verdict: an empty, partial, damaged or
    uninspectable record freezes. Its content is never read here.
    """
    present, detail = _present(record)
    if not present:
        return None
    return f"freeze record {record} is {detail}"


# --------------------------------------------------------------------------
# Freeze record, format v1: what a reader of the CONTENT requires
# --------------------------------------------------------------------------
#
#   {"kind": "gepetto.generation-freeze", "schema_version": 1,
#    "generation": "<release id>" | "base",
#    "operation": {"kind": "release" | "cutover", "id": "<attempt / record id>"},
#    "frozen_at": "<ISO-8601>", "complete": true | false,
#    "files": [{"role", "name", "bytes", "sha256"}, ...]}
#
# Closed key sets throughout. It is written first with complete=false and no
# files (presence already freezes) and completed later; the release flow writes
# it from PowerShell (``tools/release/release-common.ps1``). ``name`` is
# relative to the role directory, forward slashes.

FREEZE_KIND = "gepetto.generation-freeze"
FREEZE_SCHEMA_VERSION = 1
FREEZE_KEYS: frozenset[str] = frozenset({
    "kind", "schema_version", "generation", "operation", "frozen_at", "complete", "files",
})
FREEZE_OPERATION_KEYS: frozenset[str] = frozenset({"kind", "id"})
FREEZE_OPERATION_KINDS: frozenset[str] = frozenset({"release", "cutover"})

_HEX64 = frozenset("0123456789abcdef")


class FreezeRecordError(ValueError):
    """A freeze record (or one of its file entries) is not format v1."""


@dataclass(frozen=True)
class FileRecord:
    """One store file of a generation: ``<role dir>/<name>``, its size and sha256."""

    role: str
    name: str
    bytes: int
    sha256: str

    @classmethod
    def from_dict(cls, entry: object) -> "FileRecord":
        """Validate one ``files`` entry; ``FreezeRecordError`` names the fault."""
        if not isinstance(entry, dict) or set(entry) != FILE_ENTRY_KEYS:
            keys = sorted(entry) if isinstance(entry, dict) else type(entry).__name__
            raise FreezeRecordError(f"file entry keys {keys}, expected {sorted(FILE_ENTRY_KEYS)}")
        role, name, size, digest = entry["role"], entry["name"], entry["bytes"], entry["sha256"]
        if role not in GENERATION_ROLES:
            raise FreezeRecordError(f"file entry role {role!r} is not a generation role")
        problem = _relative_name_problem(name)
        if problem is not None:
            raise FreezeRecordError(f"file entry name {name!r}: {problem}")
        if type(size) is not int or size < 0:
            raise FreezeRecordError(f"file entry bytes {size!r} is not a non-negative integer")
        if not isinstance(digest, str) or len(digest) != 64 or not set(digest) <= _HEX64:
            raise FreezeRecordError(f"file entry sha256 {digest!r} is not 64 lowercase hex")
        return cls(role=role, name=name, bytes=size, sha256=digest)


def _relative_name_problem(name: object) -> Optional[str]:
    if not isinstance(name, str) or not name:
        return "not a non-empty string"
    if "\\" in name or ":" in name or name.startswith("/"):
        return "not relative with forward slashes"
    if any(part in ("", ".", "..") for part in name.split("/")):
        return "has an empty, '.' or '..' component"
    return None


@dataclass(frozen=True)
class FreezeRecord:
    """A parsed freeze record v1 (see the format above)."""

    generation: str
    operation_kind: str
    operation_id: str
    frozen_at: str
    complete: bool
    files: tuple[FileRecord, ...]


def parse_freeze_record(data: object) -> FreezeRecord:
    """Validate a decoded freeze record; ``FreezeRecordError`` names the fault."""
    if not isinstance(data, dict):
        raise FreezeRecordError("not a JSON object")
    missing, extra = sorted(FREEZE_KEYS - data.keys()), sorted(data.keys() - FREEZE_KEYS)
    if missing or extra:
        parts = ([f"missing keys {missing}"] if missing else []) + (
            [f"unknown keys {extra}"] if extra else [])
        raise FreezeRecordError("; ".join(parts))
    if data["kind"] != FREEZE_KIND:
        raise FreezeRecordError(f"kind {data['kind']!r}, expected {FREEZE_KIND!r}")
    version = data["schema_version"]
    if type(version) is not int or version != FREEZE_SCHEMA_VERSION:
        raise FreezeRecordError(f"schema_version {version!r}, expected {FREEZE_SCHEMA_VERSION}")
    generation = data["generation"]
    if generation != BASE_GENERATION and release_id_problem(generation) is not None:
        raise FreezeRecordError(f"generation {generation!r} is neither a release id nor {BASE_GENERATION!r}")
    operation = data["operation"]
    if not isinstance(operation, dict) or set(operation) != FREEZE_OPERATION_KEYS:
        raise FreezeRecordError(f"operation must be an object with exactly {sorted(FREEZE_OPERATION_KEYS)}")
    if operation["kind"] not in FREEZE_OPERATION_KINDS:
        raise FreezeRecordError(f"operation kind {operation['kind']!r}, expected one of {sorted(FREEZE_OPERATION_KINDS)}")
    if not isinstance(operation["id"], str) or not operation["id"].strip():
        raise FreezeRecordError("operation id must be a non-empty string")
    stamp = data["frozen_at"]
    if not isinstance(stamp, str) or not stamp.strip():
        raise FreezeRecordError(f"frozen_at {stamp!r} is not ISO-8601")
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        raise FreezeRecordError(f"frozen_at {stamp!r} is not ISO-8601") from None
    if type(data["complete"]) is not bool:
        raise FreezeRecordError("complete must be a boolean")
    if not isinstance(data["files"], list):
        raise FreezeRecordError("files must be a list")
    files = tuple(FileRecord.from_dict(entry) for entry in data["files"])
    seen = {(f.role, f.name.lower()) for f in files}
    if len(seen) != len(files):
        raise FreezeRecordError("files lists one role's file twice")
    if not data["complete"] and files:
        raise FreezeRecordError("an incomplete record lists no files")
    return FreezeRecord(
        generation=generation, operation_kind=operation["kind"], operation_id=operation["id"],
        frozen_at=stamp, complete=data["complete"], files=files,
    )


def read_freeze_record(path: Path) -> FreezeRecord:
    """Read and validate the freeze record at ``path`` (``FreezeRecordError``)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FreezeRecordError(f"{path} does not exist") from error
    except (OSError, UnicodeDecodeError) as error:
        raise FreezeRecordError(f"{path} is unreadable ({error})") from error
    except ValueError as error:
        raise FreezeRecordError(f"{path} is not valid JSON ({error})") from error
    try:
        return parse_freeze_record(data)
    except FreezeRecordError as error:
        raise FreezeRecordError(f"{path}: {error}") from None


def file_sha256(path: Path) -> str:
    """sha256 (lowercase hex) of the bytes of ``path``: the receipt binds a
    freeze record by this digest of its file."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------
# Base stores of a generation role
# --------------------------------------------------------------------------

# Closed list, directly under ``<state root>/<role>/``: what a pre-generation
# release wrote there for its store. Anything else in a base role directory
# is an operator file and stays as it was.
_SIDECAR_SUFFIXES = ("", "-wal", "-shm", "-journal")
_SNAPSHOTS_DIR = "snapshots"
# The access payload directory and the registry backups directory are named
# by db_registry / state_root too; this list cannot import them (cycle), and
# test_state_root pins that the names agree.
_ROLE_SUBDIRS = {"registry": "backups", "access": "pending_payloads"}
_BASE_PATTERNS = ("recovery_breaker.*.json", "panic_recovery.*.marker")


def is_base_store(role: str, rest: Sequence[str]) -> bool:
    """True iff ``<state root>/<role>/<rest...>`` is part of the base store.

    ``rest`` are the path components below the role directory, as given;
    names compare case-insensitively (NTFS). The role directory itself
    (empty ``rest``) is not a store.
    """
    if role not in GENERATION_ROLES or not rest:
        return False
    name = rest[0].lower()
    if name in {store_file_name(role) + suffix for suffix in _SIDECAR_SUFFIXES}:
        return True
    if name == _SNAPSHOTS_DIR or name == _ROLE_SUBDIRS.get(role):
        return True
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _BASE_PATTERNS)


# --------------------------------------------------------------------------
# Build integrity and frozen integrity
# --------------------------------------------------------------------------
#
# Two checks of a directory's files against a list of FileRecords, separate
# from validity (which reads only the record and file presence):
#
# * frozen integrity -- a build's source equals its freeze record;
# * build integrity  -- a COMPLETE generation equals the files its
#   generation.json recorded at COMPLETE.
#
# Bytes only: no file is opened with SQLite. A file the list does not name is
# tolerated only when it is an empty ``-wal`` or a ``-shm`` (SQLite's own
# sidecars of a store at rest).


def _tolerated_extra(name: str, size: int) -> bool:
    lowered = name.lower()
    return lowered.endswith("-shm") or (lowered.endswith("-wal") and size == 0)


def _generation_store_files(directory: Path) -> tuple[list[tuple[str, str, Path]], Optional[str]]:
    """Every file of the generation directory ``directory`` but its
    ``generation.json``, as (role, name below the role directory, path); a
    file outside a role directory, or a walk problem, is the problem."""
    files, problem = _walk_files(directory)
    if problem is not None:
        return [], problem
    present: list[tuple[str, str, Path]] = []
    for name, path in files:
        head, _, rest = name.partition("/")
        if name == GENERATION_FILE_NAME:
            continue
        if head not in GENERATION_ROLES or not rest:
            return [], f"{path} is neither the record nor a role store file"
        present.append((head, rest, path))
    return present, None


def _walk_files(directory: Path) -> tuple[list[tuple[str, Path]], Optional[str]]:
    """Every file below ``directory`` as (relative name with '/', path); a
    reparse point or an unreadable entry is a problem, never skipped."""
    found: list[tuple[str, Path]] = []
    stack = [directory]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError as error:
            return found, f"{current} is not readable ({error})"
        for entry in entries:
            path = Path(entry.path)
            try:
                info = os.lstat(path)
            except OSError as error:
                return found, f"{path} is not inspectable ({error})"
            if getattr(info, "st_file_attributes", 0) & 0x400 or entry.is_symlink():
                return found, f"{path} is a reparse point"
            if entry.is_dir(follow_symlinks=False):
                stack.append(path)
            else:
                found.append((path.relative_to(directory).as_posix(), path))
    return found, None


def _files_problem(present: Sequence[tuple[str, str, Path]],
                   expected: Sequence[FileRecord]) -> Optional[str]:
    """``present`` = (role, name, path) found; ``expected`` = the list."""
    by_key = {(role, name.lower()): (name, path) for role, name, path in present}
    for record in expected:
        hit = by_key.pop((record.role, record.name.lower()), None)
        if hit is None:
            return f"{record.role}/{record.name} is missing"
        path = hit[1]
        try:
            size = os.stat(path).st_size
            digest = file_sha256(path) if size == record.bytes else None
        except OSError as error:
            return f"{path} is not readable ({error})"
        if size != record.bytes:
            return f"{path}: {size} bytes, the list records {record.bytes}"
        if digest != record.sha256:
            return f"{path}: sha256 {digest}, the list records {record.sha256}"
    for (role, _key), (name, path) in sorted(by_key.items()):
        try:
            size = os.stat(path).st_size
        except OSError as error:
            return f"{path} is not readable ({error})"
        if not _tolerated_extra(name, size):
            return f"{role}/{name} is not in the list"
    return None


def frozen_integrity_problem(source: Path, record: FreezeRecord) -> Optional[str]:
    """Why ``source`` does not equal ``record``, or ``None`` when it does.

    ``record.generation`` decides the layout: ``base`` -- the base stores
    directly under the state root ``source`` (``is_base_store``, any other
    file in a role directory is an operator file and not judged); a release
    id -- every file of the generation directory ``source`` except its
    ``generation.json``. Every listed file must be there with its size and
    sha256; any other store file only as an empty ``-wal`` or a ``-shm``.
    """
    present: list[tuple[str, str, Path]] = []
    source = Path(source)
    if record.generation == BASE_GENERATION:
        for role in sorted(GENERATION_ROLES):
            files, problem = _walk_files(source / role) if (source / role).is_dir() else ([], None)
            if problem is not None:
                return problem
            present += [(role, name, path) for name, path in files
                        if is_base_store(role, name.split("/"))]
    else:
        present, problem = _generation_store_files(source)
        if problem is not None:
            return problem
    return _files_problem(present, record.files)


def build_integrity_problem(directory: Path) -> Optional[str]:
    """Why the COMPLETE generation at ``directory`` does not equal the files
    its ``generation.json`` recorded at COMPLETE, or ``None``.

    Reads the record's ``files`` (``FileRecord`` each) and requires exactly
    those files below the role directories, sizes and sha256 equal; any
    other file only as an empty ``-wal`` or a ``-shm``. Validity is not
    implied: run ``validity_problem`` for that.
    """
    record = Path(directory) / GENERATION_FILE_NAME
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return f"{record} is unreadable ({error})"
    if not isinstance(data, dict) or data.get("state") != STATE_COMPLETE:
        return f"{record} is not a COMPLETE generation record"
    if not isinstance(data.get("files"), list):
        return f"{record}: files must be a list"
    try:
        expected = [FileRecord.from_dict(entry) for entry in data["files"]]
    except FreezeRecordError as error:
        return f"{record}: {error}"
    present, problem = _generation_store_files(Path(directory))
    if problem is not None:
        return problem
    return _files_problem(present, expected)
