"""
Store generations -- the one definition of a release-bound store set (BL-195).

A *capable* release keeps the four generation roles of a marked state root in
its own generation, ``<state root>/generations/<release id>/<role>/``, instead
of the shared ``<state root>/<role>/``. ``state_root`` resolves and admits that
layout; this module only defines it, so the later builder and retirement steps
read the same facts the resolver does:

* the ``generation.json`` format (kind, schema version, closed key set,
  states, file entries);
* the capability test (``tools/release/store-generations.v1`` in the tree);
* the closed list of what counts as a *base store* of a generation role;
* the validity check and the freeze probe.

Validity, build integrity and frozen integrity are three separate checks.
Only validity lives here so far: it reads the record and checks that the
store files exist -- no sizes, no hashes. Build integrity (sizes and hashes of
``files`` against the stores) and frozen integrity (what a freeze record must
say) belong to the steps that write those records.

Stdlib only and no import of ``state_root``: ``state_root`` imports this
module at module scope, and importing either must stay free of config.
"""
from __future__ import annotations

import fnmatch
import json
import os
from collections.abc import Sequence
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

#: Freeze records: ``<ProdRoot>/release-ops/generation-frozen/<id>.json``.
_FREEZE_DIR = Path("release-ops") / "generation-frozen"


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
    state = data["state"]
    if state not in GENERATION_STATES:
        return f"{record}: state {state!r}, expected one of {sorted(GENERATION_STATES)}"
    if state != STATE_COMPLETE:
        return f"{record}: state {state}, not {STATE_COMPLETE}"
    absent = [
        str(directory / role / store_file_name(role))
        for role in sorted(GENERATION_ROLES)
        if not (directory / role / store_file_name(role)).is_file()
    ]
    if absent:
        return f"store file(s) missing: {', '.join(absent)}"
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
