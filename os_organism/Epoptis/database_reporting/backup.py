"""Backup and recovery evidence of the inventoried stores (BL-194 AP B1-3).

``observe(inventory, role)`` reports, for one store of the own binding, what
the owners' own locations hold -- read as file metadata and existing records
only:

* *database snapshots* -- persistence ``snapshot_database`` writes them beside
  the store, ``<role dir>/snapshots/<stem>.<UTC>.v<n>.<tag>.snapshot.db``
  (tags ``manual``, ``auto``, ``pre_migration``, ``pre_restore``). Scope: the
  whole database file by ``VACUUM INTO``; nothing beside it (the access
  ``pending_payloads`` directory is not in it). Recency is the name's UTC
  stamp, as for persistence's own retention, never the mtime;
* *partial exports* -- EC registry tooling writes ``<registry dir>/backups/
  registry_<YYYYmmdd>_<HHMMSS>_<operation>.json`` before a destructive
  operation. Scope: the ``runtime_instances`` rows only;
* *retained store generations* -- other ``generations/<id>`` directories of a
  production state root. Reported apart and never counted: a generation is
  not a backup;
* *release receipts* (production) -- ``<ProdRoot>/release-ops/<attempt>.json``
  records every snapshot the release flow took with ``integrity``, ``bytes``,
  ``sha256`` and ``at``. The only bound integrity record there is: a snapshot
  a receipt names carries it as ``recorded_ok`` (or ``recorded_not_ok``),
  with its source, never re-verified here.

The binding is re-applied first (``inventory.verify_binding``); a changed
binding reads nothing. Nothing is opened as a database, no producer, restore, revalidation or check
runs, nothing is written. A snapshot no receipt names is ``unverified``: its
producer checked it when it wrote it, but no record says so, and recovery
defines validity as a revalidation at restore time. ``unknown`` when a receipt
that might name it could not be read. No restore record exists anywhere, so
``restore_evidence`` is always "none recorded".

Policy (PL ruling 2026-11-29): no owner declaration requires any of these
artifacts to exist, of any age or count, so every store is ``not_declared``
and a missing artifact is no deviation. Count and age prove neither integrity
nor a restore. Foreign artifacts -- reached through a link, of another
generation, outside the own state root, of another ProdRoot -- are listed as
foreign and never counted.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Optional

from os_organism.persistence import db_registry as _registry
from os_organism.persistence import migration_admission as _admission
from os_organism.persistence import snapshot as _snapshot
from os_organism.persistence import state_root as _state_root
from os_organism.persistence import store_generation as _generations

from . import inventory as _inventory

#: Artifacts listed per location, and foreign entries and retained generations
#: per store; the rest are counted in ``truncated``.
MAX_LISTED = 64
#: Directory entries looked at per location, and receipts read (newest first).
MAX_SCANNED = 10_000
MAX_RECEIPTS = 64
#: The release tools' cut-over and thaw records share release-ops with the
#: receipts but are none (release-common.ps1 Get-ReceiptFiles skips them too):
#: neither read nor counted, nor do they take a receipt's place in the window.
_NOT_RECEIPTS = ("cutover-", "thaw-")
#: A record larger than this is not read (``unreadable``).
MAX_RECORD_BYTES = 1 << 20

_SNAPSHOT_STAMP = "%Y%m%dT%H%M%SZ"
# EC registry tooling's export name (``_BACKUP_NAME_RE`` there; EC cannot be imported here).
_EXPORT_NAME = re.compile(r"^registry_(\d{8}_\d{6})_(.+)\.json$")

#: The owner declarations found; none requires an artifact.
DECLARATIONS: tuple[str, ...] = (
    "persistence snapshot / snapshot_producer: snapshots are best-effort restore points, verified "
    "(integrity_check) when written and deleted on failure; no persisted integrity record",
    "persistence recovery: a snapshot is valid only by revalidation at restore time; restore arms "
    "per role (registry snapshot+seed, governance snapshot, others none); no restore record",
    "EC registry tooling: JSON exports of runtime_instances before destructive operations only",
    "release flow: every store is snapshotted before a cut-over and recorded in the attempt's "
    "release-ops receipt (integrity, bytes, sha256, at) -- a release-time duty",
    "MK resilience policy and the persistence capability matrix: no RPO, age, count or retention minimum",
    "PL ruling 2026-11-29: no declaration requires an artifact at observation (not_declared)",
)


class BackupPolicy(StrEnum):
    NOT_DECLARED = "not_declared"    # no owner declaration requires an artifact: no deviation


class ArtifactKind(StrEnum):
    DATABASE_SNAPSHOT = "database_snapshot"
    PARTIAL_EXPORT = "partial_export"


class Integrity(StrEnum):
    RECORDED_OK = "recorded_ok"            # a bound receipt records integrity ok for this artifact
    RECORDED_NOT_OK = "recorded_not_ok"    # ... records something else
    UNVERIFIED = "unverified"              # no record states it (optional evidence, unverified)
    UNKNOWN = "unknown"                    # a record that may state it could not be read, or is malformed


class LocationState(StrEnum):
    PRESENT = "present"        # holds at least one recognized artifact
    EMPTY = "empty"            # exists, holds none
    ABSENT = "absent"
    UNREADABLE = "unreadable"
    FOREIGN = "foreign"        # reached through a link: not listed


@dataclass(frozen=True)
class Artifact:
    kind: ArtifactKind
    name: str
    path: str                        # relative to the active store root
    time: Optional[str]              # UTC from the name (ISO 8601)
    age_s: Optional[float]           # at ``observed_at``
    size: int
    label: str                       # snapshot tag, or export operation
    schema_version: Optional[int]    # the snapshot name's v<n>
    integrity: Integrity
    integrity_source: Optional[str]  # the receipt and its ``at``, when recorded


@dataclass(frozen=True)
class Location:
    kind: ArtifactKind
    scope: str
    path: str                        # relative to the active store root
    state: LocationState
    count: int                       # recognized artifacts
    newest_time: Optional[str]
    newest_age_s: Optional[float]
    artifacts: tuple[Artifact, ...]  # newest first, at most MAX_LISTED
    truncated: int
    unrecognized: int                # other entries: not counted
    detail: str = ""


@dataclass(frozen=True)
class ForeignArtifact:
    path: str
    reason: str


@dataclass(frozen=True)
class RetainedGeneration:
    generation_id: str
    record_state: Optional[str]      # generation.json ``state``, or None if absent / unreadable
    holds_store: bool                # <generation>/<role>/<file> exists
    detail: str = ""


@dataclass(frozen=True)
class ReceiptEvidence:
    state: str                       # not_applicable | read | partly_unreadable | unreadable | absent
    read: int
    problems: tuple[str, ...]
    #: Snapshots of this store a receipt names inside its own location that no longer exist.
    recorded_missing: tuple[str, ...]


@dataclass(frozen=True)
class BackupEvidence:
    role: str
    policy: BackupPolicy
    declarations: tuple[str, ...]
    observed_at: str
    environment_id: str
    active_store_root: str
    generation_id: Optional[str]
    locations: tuple[Location, ...]
    adjuncts_not_covered: tuple[str, ...]
    retained_generations: tuple[RetainedGeneration, ...]
    retained_truncated: int
    foreign: tuple[ForeignArtifact, ...]
    foreign_truncated: int
    receipts: ReceiptEvidence
    restore_evidence: str
    detail: str = ""


def observe(inventory: _inventory.Inventory, role: str, *, now: Optional[datetime] = None) -> BackupEvidence:
    """The backup and recovery evidence of ``role``'s store (module docstring)."""
    now = now or datetime.now(timezone.utc)
    binding = inventory.binding
    active = Path(binding.active_store_root)
    foreign: list[ForeignArtifact] = []
    base = dict(role=role, policy=BackupPolicy.NOT_DECLARED, declarations=DECLARATIONS,
                observed_at=now.isoformat(timespec="seconds"), environment_id=binding.environment_id,
                active_store_root=str(active), generation_id=binding.generation_id,
                restore_evidence="none recorded")
    subject = next((s for s in inventory.subjects if s.role == role), None) if _inventory.issued(inventory) else None
    if subject is None or subject.declaration is None:
        return BackupEvidence(locations=(), adjuncts_not_covered=(), retained_generations=(), retained_truncated=0,
                              foreign=(), foreign_truncated=0,
                              receipts=ReceiptEvidence("not_applicable", 0, (), ()),
                              detail=f"{role!r} is no declared subject of an issued inventory", **base)
    try:
        _inventory.verify_binding(inventory)     # the same binding checks as the acquisition
    except (_inventory.InventoryRefused, _inventory.InventoryFailure) as error:
        return BackupEvidence(locations=(), adjuncts_not_covered=(), retained_generations=(), retained_truncated=0,
                              foreign=(), foreign_truncated=0, receipts=ReceiptEvidence("not_applicable", 0, (), ()),
                              detail=f"binding changed; nothing read ({error})", **base)
    store = Path(subject.canonical_path)
    role_dir = store.parent
    if _inventory._below(role_dir, active) is None:
        return BackupEvidence(locations=(), adjuncts_not_covered=(), retained_generations=(), retained_truncated=0,
                              foreign=(ForeignArtifact(str(role_dir), "outside the own active store root"),),
                              foreign_truncated=0, receipts=ReceiptEvidence("not_applicable", 0, (), ()),
                              detail="the role directory lies outside the own active store root", **base)

    recorded, receipts = _receipts(binding, role, store, foreign)
    snapshots = _location(ArtifactKind.DATABASE_SNAPSHOT, role_dir / _state_root.SNAPSHOTS_DIR_NAME, active, now,
                          foreign, _snapshot_entry(store.stem), recorded, receipts.state,
                          f"the whole {store.name} (VACUUM INTO); nothing beside it")
    locations = [snapshots]
    if role == "registry":
        locations.append(_location(
            ArtifactKind.PARTIAL_EXPORT, role_dir / _state_root.BACKUPS_DIR_NAME, active, now, foreign,
            _export_entry, {}, "not_applicable", "partial: the runtime_instances rows as JSON"))
    receipts = ReceiptEvidence(receipts.state, receipts.read, receipts.problems,
                               tuple(_rel(Path(p), active) for p in receipts.recorded_missing))

    adjuncts = []
    if role == "access":
        payloads = role_dir / _registry.ACCESS_PAYLOAD_DIR_NAME
        if os.path.lexists(payloads):
            adjuncts.append(f"{_registry.ACCESS_PAYLOAD_DIR_NAME}: present beside the store, in no database "
                            "snapshot (not assumed covered)")
    retained, retained_cut = _retained(binding, role, store, foreign)
    listed = foreign[:MAX_LISTED]
    return BackupEvidence(locations=tuple(locations), adjuncts_not_covered=tuple(adjuncts),
                          retained_generations=retained, retained_truncated=retained_cut,
                          foreign=tuple(listed), foreign_truncated=len(foreign) - len(listed),
                          receipts=receipts, **base)


# --------------------------------------------------------------------------
# Locations: metadata only
# --------------------------------------------------------------------------


def _rel(path: Path, active: Path) -> str:
    parts = _inventory._below(path, active)
    return "/".join(parts) if parts is not None else str(path)


def _snapshot_entry(stem: str):
    prefix, suffix = f"{stem}.", _snapshot.SNAPSHOT_SUFFIX

    def parse(name: str) -> Optional[tuple[datetime, str, Optional[int]]]:
        # {stem}.{UTC}.v{n|NA}.{tag}.snapshot.db -- snapshot.py's scheme; stems carry no dots.
        if not (name.startswith(prefix) and name.endswith(suffix)):
            return None
        fields = name[len(prefix):-len(suffix)].split(".")
        if len(fields) != 3 or not fields[1].startswith("v"):
            return None
        try:
            when = datetime.strptime(fields[0], _SNAPSHOT_STAMP).replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        version = int(fields[1][1:]) if fields[1][1:].isdigit() else None
        return when, fields[2], version
    return parse


def _export_entry(name: str) -> Optional[tuple[datetime, str, Optional[int]]]:
    match = _EXPORT_NAME.match(name)
    if match is None:
        return None
    try:
        when = datetime.strptime(match.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return when, match.group(2), None


def _location(kind: ArtifactKind, directory: Path, active: Path, now: datetime, foreign: list[ForeignArtifact],
              parse, recorded: dict[str, tuple[Integrity, str]], receipt_state: str, scope: str) -> Location:
    rel = _rel(directory, active)

    def at(state: LocationState, detail: str = "", **found: Any) -> Location:
        values = dict(count=0, newest_time=None, newest_age_s=None, artifacts=(), truncated=0, unrecognized=0)
        values.update(found)
        return Location(kind=kind, scope=scope, path=rel, state=state, detail=detail, **values)

    try:
        info = os.lstat(directory)
    except FileNotFoundError:
        return at(LocationState.ABSENT)
    except OSError as error:
        return at(LocationState.UNREADABLE, f"not inspectable ({error})")
    if _inventory._is_reparse(info):
        foreign.append(ForeignArtifact(str(directory), "the location is reached through a link; not listed"))
        return at(LocationState.FOREIGN, "reached through a link")
    if not stat.S_ISDIR(info.st_mode):
        return at(LocationState.UNREADABLE, "not a directory")
    fallback = Integrity.UNKNOWN if receipt_state in ("partly_unreadable", "unreadable") else Integrity.UNVERIFIED
    found: list[Artifact] = []
    unrecognized = 0
    try:
        with os.scandir(directory) as entries:
            for n, entry in enumerate(entries):
                if n >= MAX_SCANNED:
                    return at(LocationState.UNREADABLE, f"more than {MAX_SCANNED} entries; not counted")
                parsed = parse(entry.name)
                if parsed is None:
                    unrecognized += 1
                    continue
                try:
                    entry_info = entry.stat(follow_symlinks=False)
                except OSError as error:
                    foreign.append(ForeignArtifact(entry.path, f"not inspectable ({error})"))
                    continue
                if _inventory._is_reparse(entry_info) or not stat.S_ISREG(entry_info.st_mode):
                    foreign.append(ForeignArtifact(entry.path, "a link or not a regular file; not counted"))
                    continue
                when, label, version = parsed
                key = os.path.normcase(os.path.abspath(entry.path))
                integrity, source = recorded.get(key, (fallback, None))
                found.append(Artifact(
                    kind=kind, name=entry.name, path=_rel(Path(entry.path), active),
                    time=when.isoformat(), age_s=(now - when).total_seconds(), size=entry_info.st_size,
                    label=label, schema_version=version, integrity=integrity, integrity_source=source))
    except OSError as error:
        return at(LocationState.UNREADABLE, f"not listable ({error})")
    found.sort(key=lambda a: (a.time or "", a.name), reverse=True)
    if not found:
        return at(LocationState.EMPTY, unrecognized=unrecognized)
    listed = tuple(found[:MAX_LISTED])
    return at(LocationState.PRESENT, count=len(found), newest_time=found[0].time, newest_age_s=found[0].age_s,
              artifacts=listed, truncated=len(found) - len(listed), unrecognized=unrecognized)


# --------------------------------------------------------------------------
# Release receipts (production only): the bound integrity records
# --------------------------------------------------------------------------


def _prod_root(binding: Any) -> Optional[Path]:
    source = Path(binding.source_root)
    if binding.release_id is None or source.parent.name.lower() != "releases":
        return None
    return source.parent.parent


def _read_record(path: Path) -> Any:
    info = os.lstat(path)
    if _inventory._is_reparse(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("a link or not a regular file")
    if info.st_size > MAX_RECORD_BYTES:
        raise ValueError(f"{info.st_size} bytes > {MAX_RECORD_BYTES}")
    return json.loads(path.read_text(encoding="utf-8"))


def _receipts(binding: Any, role: str, store: Path, foreign: list[ForeignArtifact]
              ) -> tuple[dict[str, tuple[Integrity, str]], ReceiptEvidence]:
    """Snapshot path (normcase) -> (integrity, source), and what was read."""
    prod = _prod_root(binding)
    if prod is None:
        return {}, ReceiptEvidence("not_applicable", 0, (), ())
    directory = prod / _admission.RECEIPT_DIR
    try:
        names = sorted((e.name for e in os.scandir(directory)
                        if e.name.lower().endswith(".json") and not e.name.lower().startswith(_NOT_RECEIPTS)
                        and e.is_file(follow_symlinks=False)), reverse=True)
    except FileNotFoundError:
        return {}, ReceiptEvidence("absent", 0, (), ())
    except OSError as error:
        return {}, ReceiptEvidence("unreadable", 0, (f"{directory}: {error}",), ())
    snapshots_dir = os.path.normcase(os.path.abspath(store.parent / _state_root.SNAPSHOTS_DIR_NAME))
    own_prod = os.path.normcase(os.path.abspath(prod))
    recorded: dict[str, tuple[Integrity, str]] = {}
    problems: list[str] = []
    missing: list[str] = []
    read = 0
    for name in names[:MAX_RECEIPTS]:
        path = directory / name
        try:
            doc = _read_record(path)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            problems.append(f"{name}: unreadable ({error})")
            continue
        if not isinstance(doc, dict) or doc.get("receipt_version") != _admission.RECEIPT_VERSION:
            problems.append(f"{name}: not a receipt of version {_admission.RECEIPT_VERSION}")
            continue
        read += 1
        if os.path.normcase(os.path.abspath(str(doc.get("prod_root") or ""))) != own_prod:
            foreign.append(ForeignArtifact(str(path), "a receipt of another ProdRoot; not used"))
            continue
        entries = doc.get("snapshots")
        if not isinstance(entries, list):
            problems.append(f"{name}: snapshots is not a list")
            continue
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("db") != role:
                continue
            target = os.path.normcase(os.path.abspath(str(entry.get("path") or "")))
            if os.path.dirname(target) != snapshots_dir:
                foreign.append(ForeignArtifact(str(entry.get("path")),
                                               f"recorded by {name} outside this store's own snapshot location "
                                               "(another generation or root); not counted"))
                continue
            verdict = entry.get("integrity")
            if not isinstance(verdict, str) or not isinstance(entry.get("sha256"), str):
                integrity = Integrity.UNKNOWN
            else:
                integrity = Integrity.RECORDED_OK if verdict == "ok" else Integrity.RECORDED_NOT_OK
            recorded.setdefault(target, (integrity, f"{_admission.RECEIPT_DIR}/{name} at {entry.get('at')}: "
                                                    f"integrity={verdict}, sha256={entry.get('sha256')}"))
            if not os.path.lexists(target):
                missing.append(str(entry.get("path")))
    if len(names) > MAX_RECEIPTS:
        problems.append(f"{len(names) - MAX_RECEIPTS} older receipt(s) not read")
    state = "read" if not problems else ("unreadable" if read == 0 else "partly_unreadable")
    return recorded, ReceiptEvidence(state, read, tuple(problems[:MAX_LISTED]), tuple(missing[:MAX_LISTED]))


# --------------------------------------------------------------------------
# Retained store generations (production): reported, never a backup
# --------------------------------------------------------------------------


def _retained(binding: Any, role: str, store: Path, foreign: list[ForeignArtifact]
              ) -> tuple[tuple[RetainedGeneration, ...], int]:
    if binding.generation_id is None:
        return (), 0
    directory = Path(binding.state_root) / _generations.GENERATIONS_DIR_NAME
    found: list[RetainedGeneration] = []
    try:
        entries = sorted(os.scandir(directory), key=lambda e: e.name)[:MAX_SCANNED]
    except OSError:
        return (), 0
    for entry in entries:
        if os.path.normcase(entry.name) == os.path.normcase(binding.generation_id):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if _inventory._is_reparse(info):
            foreign.append(ForeignArtifact(entry.path, "a generation reached through a link; not listed"))
            continue
        if not stat.S_ISDIR(info.st_mode):
            continue
        state, detail = None, ""
        try:
            record = _read_record(Path(entry.path) / _generations.GENERATION_FILE_NAME)
            state = record.get("state") if isinstance(record, dict) else None
        except FileNotFoundError:
            detail = "no generation record"
        except (OSError, UnicodeDecodeError, ValueError) as error:
            detail = f"record unreadable ({error})"
        holds = os.path.lexists(Path(entry.path) / role / store.name)
        found.append(RetainedGeneration(entry.name, state if isinstance(state, str) else None, holds, detail))
    listed = tuple(found[:MAX_LISTED])
    return listed, len(found) - len(listed)


__all__ = [
    "ArtifactKind", "Artifact", "BackupEvidence", "BackupPolicy", "DECLARATIONS", "ForeignArtifact",
    "Integrity", "Location", "LocationState", "MAX_LISTED", "ReceiptEvidence", "RetainedGeneration", "observe",
]
