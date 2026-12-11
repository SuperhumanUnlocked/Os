"""Schema, version and reference conformity of the inventoried stores (BL-194 AP B1-2).

``check_store(inventory, role)`` answers whether ``role``'s store has the
schema its own migration chain declares, and how its reference projection
stands against the own bound reference artifact (``reference``):

* *expected*: the role's chain (``DbSpec.migrations_dir``) applied by the
  owner's ``MigrationRunner`` to a scratch database in a fresh temporary
  directory -- never under the source tree or a state root -- and stamped by
  ``identity.stamp_identity`` with the declared role and owner; then read
  back. Cached per (role, declaration digest, chain digest, version), so an
  edited migration file is a new key. Seeds are not applied: they carry rows,
  not structure;
* *observed*: one ``acquisition.acquire`` per store. The reader reads the
  stamp (``identity.read_stamp``), the applied migration versions
  (``_schema_version.version``), the database properties and the normalized
  structure (``store_compare.schema_objects``: every table with its columns,
  defaults, constraints and foreign keys, every index with its flags and key
  columns, every view and trigger with its stored SQL, ``_schema_version``
  and ``_sys_metadata`` included); for registry and governance, in the same
  acquisition, the reference projection (``reference.read``). Enforced by
  the seam's ``tables`` and ``columns``, nothing else: no other operational
  row or column is read;
* the comparison runs after the acquisition, outside its transaction, with
  ``store_compare``'s object facts and ``object_alteration`` aspects; the
  stamp with ``identity``'s states (ok / unstamped / divergent); the
  reference with ``reference.compare``.

A store behind its declaration is compared with the chain at its own version
(a clean but old store shows no structural difference); one ahead, or without
versions, with the declared head. Same-version drift is a difference like any
other. Every persistence call used on a store takes a connection; none
reopens a path.

``Conformity.UNKNOWN`` whenever the answer cannot be established -- an
unacquirable subject, an invalid or changed declaration, a chain that does not
build, a failed or refused acquisition -- never ``CONFORMING``. A bound
exceeded is UNKNOWN for the whole store, schema and reference alike, with
``extraction_truncated`` set: never a partial verdict.

Every result also carries ``health`` (reachable and readable, from the
inventory and the acquisition only) and ``backup`` (``backup.observe``: the
owners' backup and recovery evidence, file metadata and records only).
"""

from __future__ import annotations

import dataclasses
import hashlib
import shutil
import tempfile
import threading
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Optional

from os_organism.persistence import connect_read
from os_organism.persistence import identity as _identity
from os_organism.persistence import store_compare as _compare
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.state_root import productive_marker

from . import acquisition as _acquisition
from . import backup as _backup
from . import inventory as _inventory
from . import reference as _reference

#: Differences listed per store; the rest are counted in ``truncated``.
MAX_DIFFERENCES = 64
#: Versions named per direction in one ``versions`` difference.
_MAX_VERSIONS_NAMED = 10
_SCRATCH_PREFIX = "os-organism-dbguard-expected-"

#: The only tables the schema reader reads (the seam refuses every other).
SCHEMA_TABLES: frozenset[str] = frozenset({
    # sqlite_schema is read under its old name: the authorizer reports sqlite_master.
    "sqlite_master", _compare.SCHEMA_VERSION_TABLE, "_sys_metadata",
    "pragma_table_xinfo", "pragma_foreign_key_list", "pragma_index_list", "pragma_index_xinfo",
})


class Conformity(StrEnum):
    CONFORMING = "conforming"
    NONCONFORMING = "nonconforming"
    UNKNOWN = "unknown"


class VersionRelation(StrEnum):
    EQUAL = "equal"
    BEHIND = "behind"
    AHEAD = "ahead"
    UNVERSIONED = "unversioned"        # no _schema_version table, or no row in it


class Change(StrEnum):
    MISSING = "missing"                # declared, not observed
    EXTRA = "extra"                    # observed, not declared
    CHANGED = "changed"


class UnknownReason(StrEnum):
    NOT_ACQUIRABLE = "not_acquirable"          # not an expected_present subject of an issued inventory
    DECLARATION_INVALID = "declaration_invalid"
    DECLARATION_CHANGED = "declaration_changed"  # the registry declares otherwise than at the inventory
    EXPECTED_UNBUILDABLE = "expected_unbuildable"
    ACQUISITION_FAILED = "acquisition_failed"
    OBSERVATION_INVALID = "observation_invalid"  # versions that are not integers


@dataclass(frozen=True)
class Difference:
    #: table | index | view | trigger | property | versions | identity
    kind: str
    name: str
    change: Change
    #: For CHANGED: what differs (``store_compare`` aspects such as ``sql``,
    #: ``columns``, ``foreign_keys``, ``flags``, ``key_columns``, plus
    #: ``column:<name>`` per changed column; ``missing:<v>`` / ``extra:<v>``
    #: for versions; the identity state).
    aspects: tuple[str, ...] = ()


@dataclass(frozen=True)
class StoreConformity:
    role: str
    path: Optional[Path]
    conformity: Conformity
    declared_version: Optional[int]
    observed_version: Optional[int]
    version: Optional[VersionRelation]
    #: The chain version the structure was compared with.
    compared_to_version: Optional[int]
    identity: Optional[str]            # identity.IdentityState value
    differences: tuple[Difference, ...]
    truncated: int                     # differences not listed (beyond MAX_DIFFERENCES)
    unknown: Optional[UnknownReason]
    detail: str
    #: The reference part: registry and governance against the own bound artifact.
    reference: Optional[_reference.ReferenceConformity] = None
    #: True when a bound stopped the extraction (the store is then UNKNOWN).
    extraction_truncated: bool = False
    #: Reachable and readable, from the inventory and the acquisition only: no integrity verdict.
    health: Optional["StoreHealth"] = None
    #: Backup and recovery evidence (``backup.observe``): file metadata and records only.
    backup: Optional[_backup.BackupEvidence] = None
    fetched_rows: Optional[int] = None
    fetched_bytes: Optional[int] = None
    result_bytes: Optional[int] = None
    duration_s: Optional[float] = None


@dataclass(frozen=True)
class StoreHealth:
    """Basic health, derived from the inventory and the acquisition outcome only."""

    reachable: bool                  # the inventory classified the store expected_present
    readable: Optional[bool]         # the acquisition succeeded; None when it was not attempted
    detail: str


def check_store(inventory: _inventory.Inventory, role: str, *,
                bounds: _acquisition.Bounds = _acquisition.BOUNDS,
                cancel: Optional[threading.Event] = None) -> StoreConformity:
    """The conformity of ``role``'s store (module docstring), with its health and backup evidence."""
    result = _check(inventory, role, bounds=bounds, cancel=cancel)
    subject = next((s for s in getattr(inventory, "subjects", ()) if s.role == role), None)
    reachable = (_inventory.issued(inventory) and subject is not None
                 and subject.classification is _inventory.Classification.EXPECTED_PRESENT)
    if result.unknown is UnknownReason.ACQUISITION_FAILED:
        health = StoreHealth(reachable, False, result.detail)
    elif result.fetched_rows is not None:
        health = StoreHealth(reachable, True, "read")
    else:
        health = StoreHealth(reachable, None,
                             subject.classification.value if subject is not None and not reachable
                             else f"not read: {result.unknown.value if result.unknown else 'not attempted'}")
    evidence = _backup.observe(inventory, role) if _inventory.issued(inventory) else None
    return dataclasses.replace(result, health=health, backup=evidence)


def binding_changed(inventory: _inventory.Inventory, observed: StoreConformity, when: str,
                    error: Exception) -> StoreConformity:
    """``observed`` once its binding no longer holds after the read: every fact
    of the read is discarded, exactly as when the acquisition's check after the
    close refuses (``ACQUISITION_FAILED``, ``binding_changed: <when>: ...``),
    with the backup evidence observed again (``backup.observe`` refuses to read
    under a changed binding). Opens no database."""
    detail = f"{_acquisition.FailureCode.BINDING_CHANGED.value}: {when}: {error}"
    health = observed.health
    reachable = health.reachable if health is not None else False
    return dataclasses.replace(
        observed, conformity=Conformity.UNKNOWN, observed_version=None, version=None, compared_to_version=None,
        identity=None, differences=(), truncated=0, unknown=UnknownReason.ACQUISITION_FAILED, detail=detail,
        reference=(_reference.discarded(observed.reference, detail) if observed.reference is not None
                   else _reference.unobserved(observed.role, detail)),
        extraction_truncated=False, health=StoreHealth(reachable, False, detail),
        backup=_backup.observe(inventory, observed.role) if _inventory.issued(inventory) else None,
        fetched_rows=None, fetched_bytes=None, result_bytes=None)


def _check(inventory: _inventory.Inventory, role: str, *,
           bounds: _acquisition.Bounds, cancel: Optional[threading.Event]) -> StoreConformity:
    subject = next((s for s in getattr(inventory, "subjects", ()) if s.role == role), None)
    declared = subject.declaration.expected_version if subject is not None and subject.declaration else None
    projection: Any = None

    def unknown(reason: UnknownReason, detail: str, **facts: Any) -> StoreConformity:
        referenced = (_reference.not_observed(projection, detail) if projection is not None
                      else _reference.unobserved(role, detail))
        return StoreConformity(
            role=role, path=subject.canonical_path if subject is not None else None,
            conformity=Conformity.UNKNOWN, declared_version=declared, observed_version=None, version=None,
            compared_to_version=None, identity=None, differences=(), truncated=0, unknown=reason,
            detail=detail, reference=referenced, **facts)

    if (not _inventory.issued(inventory) or subject is None
            or subject.classification is not _inventory.Classification.EXPECTED_PRESENT):
        what = "no subject" if subject is None else subject.classification.value
        return unknown(UnknownReason.NOT_ACQUIRABLE, f"{role!r}: {what} of an issued inventory")
    declaration = subject.declaration
    if declaration is None or declaration.problem is not None or declared is None:
        return unknown(UnknownReason.DECLARATION_INVALID,
                       declaration.problem if declaration is not None and declaration.problem else "no declaration")
    try:
        chain = _Chain.of(inventory, role)
    except _Unknown as error:
        return unknown(error.reason, error.detail)
    try:
        head = chain.expected(declared)
    except _Unknown as error:
        return unknown(error.reason, error.detail)

    projection = _reference.prepare(inventory, role)
    tables, columns = _reference.readable(projection)

    def reader(connection: _acquisition.ReadConnection) -> dict[str, Any]:
        observed = _read_schema(connection)
        if isinstance(projection, _reference.Projection):
            observed["reference"] = _reference.read(connection, projection, observed["objects"])
        return observed

    try:
        acquired = _acquisition.acquire(inventory, role, reader, bounds=bounds, cancel=cancel,
                                        tables=SCHEMA_TABLES | tables, columns=columns)
    except _acquisition.AcquisitionFailed as error:
        return unknown(UnknownReason.ACQUISITION_FAILED, f"{error.code.value}: {error.detail}",
                       duration_s=error.duration_s,
                       extraction_truncated=error.code is _acquisition.FailureCode.RESULT_TOO_LARGE)
    facts = dict(fetched_rows=acquired.fetched_rows, fetched_bytes=acquired.fetched_bytes,
                 result_bytes=acquired.result_bytes, duration_s=acquired.duration_s)

    # Outside the transaction from here on.
    observed = acquired.result
    versions = observed["versions"]
    if versions and not all(type(v) is int for v in versions):
        return unknown(UnknownReason.OBSERVATION_INVALID, "_schema_version holds a version that is not an integer",
                       **facts)
    observed_version = max(versions) if versions else None
    if observed_version is None:
        relation, reference = VersionRelation.UNVERSIONED, head
    elif observed_version < declared:
        relation = VersionRelation.BEHIND
        try:
            reference = chain.expected(observed_version) if observed_version >= 1 else head
        except _Unknown as error:
            return unknown(error.reason, error.detail, **facts)
    elif observed_version > declared:
        relation, reference = VersionRelation.AHEAD, head
    else:
        relation, reference = VersionRelation.EQUAL, head

    differences = _differences(reference, observed)
    stamp = observed["stamp"]
    if stamp is None:
        state = _identity.IdentityState.UNSTAMPED
    elif tuple(stamp) == (declaration.db_role, declaration.schema_owner):
        state = _identity.IdentityState.OK
    else:
        state = _identity.IdentityState.DIVERGENT
    if state is not _identity.IdentityState.OK:
        differences.append(Difference("identity", "_sys_metadata", Change.CHANGED, (state.value,)))
    conforming = relation is VersionRelation.EQUAL and not differences
    listed = tuple(differences[:MAX_DIFFERENCES])
    referenced = (_reference.compare(projection, observed["reference"])
                  if isinstance(projection, _reference.Projection) else projection)
    return StoreConformity(
        role=role, path=subject.canonical_path,
        conformity=Conformity.CONFORMING if conforming else Conformity.NONCONFORMING,
        declared_version=declared, observed_version=observed_version, version=relation,
        compared_to_version=reference.version, identity=state.value, differences=listed,
        truncated=len(differences) - len(listed), unknown=None,
        detail="conforming" if conforming else f"{len(differences)} difference(s), version {relation.value}",
        reference=referenced, **facts)


# --------------------------------------------------------------------------
# Observed: the reader inside the seam's transaction
# --------------------------------------------------------------------------


def _read_schema(connection: _acquisition.ReadConnection) -> dict[str, Any]:
    properties = {name: connection.execute(f"PRAGMA {name}").fetchone()[0]
                  for name in _compare.DATABASE_PROPERTIES}
    objects = _compare.schema_objects(connection)
    versions = None
    if objects.get(_compare.SCHEMA_VERSION_TABLE, {}).get("type") == "table":
        versions = [row[0] for row in connection.execute(
            f'SELECT version FROM "{_compare.SCHEMA_VERSION_TABLE}" ORDER BY version')]
    stamp = _identity.read_stamp(connection)
    return {"properties": properties, "objects": objects, "versions": versions,
            "stamp": list(stamp) if stamp is not None else None}


# --------------------------------------------------------------------------
# Expected: the role's own chain, rebuilt in scratch
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Schema:
    version: int
    properties: dict[str, Any]
    objects: dict[str, dict[str, Any]]
    versions: tuple[int, ...]


class _Unknown(Exception):
    def __init__(self, reason: UnknownReason, detail: str) -> None:
        super().__init__(detail)
        self.reason, self.detail = reason, detail


_EXPECTED: dict[tuple[str, str, str, int], _Schema] = {}


@dataclass(frozen=True)
class _Chain:
    role: str
    spec: Any
    declaration_digest: str
    chain_digest: str
    avoid: tuple[Path, ...]            # roots the scratch database must not lie below

    @classmethod
    def of(cls, inventory: _inventory.Inventory, role: str) -> "_Chain":
        subject = next(s for s in inventory.subjects if s.role == role)
        try:
            seam = _inventory._Seam.load()
            spec = seam.db_registry.DEFAULT_DB_REGISTRY[role]
            now = _inventory._declaration(spec, seam.db_registry)
        except Exception as error:
            raise _Unknown(UnknownReason.DECLARATION_INVALID, f"{type(error).__name__}: {error}") from error
        if now.digest != subject.declaration.digest or now.problem is not None:
            raise _Unknown(UnknownReason.DECLARATION_CHANGED,
                           now.problem or f"the declaration of {role!r} changed since the inventory")
        try:
            migrations = MigrationRunner(Path("unused.db"), spec.migrations_dir).discover_migrations()
            digest = hashlib.sha256()
            for migration in migrations:
                digest.update(f"{migration.version}\0{migration.path.name}\0".encode("utf-8"))
                digest.update(hashlib.sha256(migration.path.read_bytes()).digest())
        except Exception as error:
            raise _Unknown(UnknownReason.DECLARATION_INVALID, f"{type(error).__name__}: {error}") from error
        binding = inventory.binding
        return cls(role=role, spec=spec, declaration_digest=now.digest, chain_digest="sha256:" + digest.hexdigest(),
                   avoid=(binding.source_root, binding.state_root))

    def expected(self, version: int) -> _Schema:
        key = (self.role, self.declaration_digest, self.chain_digest, version)
        cached = _EXPECTED.get(key)
        if cached is None:
            cached = _EXPECTED[key] = self._build(version)
        return cached

    def _build(self, version: int) -> _Schema:
        scratch = Path(tempfile.mkdtemp(prefix=_SCRATCH_PREFIX))
        try:
            database = scratch / f"{self.role}.db"
            if productive_marker(database) is not None or any(
                    _inventory._below(scratch, root) is not None for root in self.avoid):
                raise _Unknown(UnknownReason.EXPECTED_UNBUILDABLE,
                               f"the scratch directory {scratch} lies under a state root or the source tree")
            try:
                MigrationRunner(database, self.spec.migrations_dir).migrate_up(target=version)
                _identity.stamp_identity(database, db_role=self.spec.db_role,
                                         schema_owner=self.spec.schema_owner)
                with closing(connect_read(database)) as connection:
                    connection.execute("BEGIN")
                    properties = {name: connection.execute(f"PRAGMA {name}").fetchone()[0]
                                  for name in _compare.DATABASE_PROPERTIES}
                    objects = _compare.schema_objects(connection)
                    versions = tuple(row[0] for row in connection.execute(
                        f'SELECT version FROM "{_compare.SCHEMA_VERSION_TABLE}" ORDER BY version'))
                    connection.execute("ROLLBACK")
            except _Unknown:
                raise
            except Exception as error:
                raise _Unknown(UnknownReason.EXPECTED_UNBUILDABLE,
                               f"the chain of {self.role!r} does not build to version {version} "
                               f"({type(error).__name__}: {error})") from error
            if not versions or versions[-1] != version:
                raise _Unknown(UnknownReason.EXPECTED_UNBUILDABLE,
                               f"the chain of {self.role!r} built {versions[-1:] or 'nothing'}, not {version}")
            return _Schema(version=version, properties=properties, objects=objects, versions=versions)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


def _differences(expected: _Schema, observed: dict[str, Any]) -> list[Difference]:
    found: list[Difference] = []
    for name in sorted(set(expected.properties) | set(observed["properties"])):
        if expected.properties.get(name) != observed["properties"].get(name):
            found.append(Difference("property", name, Change.CHANGED))
    theirs = observed["objects"]
    for name in sorted(set(expected.objects) | set(theirs)):
        if name == _compare.SEQUENCE_TABLE:
            continue        # created by SQLite itself (store_compare compares its rows, not its schema)
        mine, seen = expected.objects.get(name), theirs.get(name)
        if seen is None:
            found.append(Difference(mine["type"], name, Change.MISSING))
        elif mine is None:
            found.append(Difference(seen["type"], name, Change.EXTRA))
        elif mine != seen:
            altered = _compare.object_alteration(mine, seen)
            aspects = list(altered["aspects"]) + [f"column:{c['column']}" for c in altered.get("columns", ())]
            found.append(Difference(seen["type"], name, Change.CHANGED, tuple(aspects)))
    versions = observed["versions"]
    if versions:
        declared = set(range(1, max(expected.versions) + 1))
        missing = sorted(v for v in expected.versions if v not in set(versions))
        extra = sorted(v for v in set(versions) if v not in declared)
        duplicate = len(versions) != len(set(versions))
        if missing or extra or duplicate:
            aspects = ([f"missing:{v}" for v in missing[:_MAX_VERSIONS_NAMED]]
                       + [f"extra:{v}" for v in extra[:_MAX_VERSIONS_NAMED]] + ["duplicate"] * duplicate)
            found.append(Difference("versions", _compare.SCHEMA_VERSION_TABLE, Change.CHANGED, tuple(aspects)))
    return found
