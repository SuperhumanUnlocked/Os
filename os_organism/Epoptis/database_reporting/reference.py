"""Reference conformity of the registry and governance stores (BL-194 AP B1-2).

The projection is the owners' own (approved concept B1-D3), no list of this
package's:

* the reference source of a role is ``lane_reference.REGISTRY_SOURCE``
  (``runtime_instances`` by ``runtime_profile_id``) or ``GOVERNANCE_SOURCE``
  (``clients`` by ``client_id``); access and assessment have none;
* the artifact is that source's baseline in the *own bound tree* -- the
  inventory's ``source_root``, the code that is running -- validated by
  ``reference_intake.load_portable_baseline`` (its tree's migrations, its
  classification manifest, portable values only);
* the projected columns are the classification manifest's ``seedable-public``
  columns of the one durable-curated table. Every other column of it
  (seedable-local placement, runtime status, timestamps, grants, limits,
  audit) and every other table (``runtime_desired_state``,
  ``client_bindings``, ...) is never selected: the seam's ``tables`` and
  ``columns`` refuse it;
* rows are compared outside the transaction with
  ``reference_intake.differing_fields`` (``typed_equal``): missing keys, extra
  keys, changed field names. Identifiers and field names only, no value.

Policy. Seedable-public defines the projection, not a duty to be equal. The
only owner declaration found that requires equality on this projection is MK's
C2 (``consistency_checks.RequiredRowCheck``): every ``authz_manifest.json``
role with ``required: true`` exists as a client with the authz columns
``authz_manifest.role_columns`` names (PL ruling 2026-11-29). That subset --
those clients, those columns, against the own baseline -- is ``binding`` and
yields CONFORMS or DRIFT; when the baseline itself disagrees with the authz
manifest there, the evidence is invalid and the answer UNKNOWN. Every other
difference is informational under NOT_DECLARED. Declarations found that rule
equality out: EC registry's baseline lags curated writes until an operator
exports it; a COMPLETE lane "is not compared with the reference's rows"; the
release flow never looks at live drift outside the IDs a release writes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Optional

from os_organism.persistence import lane_reference as _lane
from os_organism.persistence import reference_intake as _intake

from . import acquisition as _acquisition
from . import inventory as _inventory

#: Keys listed per list (missing, extra, changed); the rest are counted in ``truncated``.
MAX_KEYS = 64
_PUBLIC = "seedable-public"
_DURABLE_CURATED = "durable-curated"
#: The package this code (and so its own source tree) lives in.
_OWN_PACKAGE = __name__.split(".")[0]
_SOURCES = {source.db_role: source for source in (_lane.REGISTRY_SOURCE, _lane.GOVERNANCE_SOURCE)}
#: The owner declaration that makes a subset binding, per role.
C2_DECLARATION = ("MK/governance consistency_checks.RequiredRowCheck (C2): every authz_manifest.json role "
                  "with required:true exists as a client with authz_manifest.role_columns(role)")


class ReferenceStatus(StrEnum):
    CONFORMS = "conforms"            # the binding subset is equal
    DRIFT = "drift"                  # the binding subset differs
    NOT_DECLARED = "not_declared"    # no owner declaration requires equality: informational only
    UNKNOWN = "unknown"              # required evidence missing or invalid, or the store not observed


class ReferenceUnknown(StrEnum):
    NOT_OBSERVED = "not_observed"                  # the store was not (completely) read
    ARTIFACT_INVALID = "artifact_invalid"          # missing, unreadable or invalid against its own tree
    ARTIFACT_NOT_OWN = "artifact_not_own"          # does not resolve inside the own bound tree
    TABLE_NOT_CURATED = "table_not_curated"
    AUTHZ_MANIFEST_INVALID = "authz_manifest_invalid"
    EVIDENCE_DISAGREES = "evidence_disagrees"      # the baseline disagrees with the authz manifest on the binding subset
    STORE_LACKS_PROJECTION = "store_lacks_projection"


@dataclass(frozen=True)
class ChangedKey:
    key: str
    fields: tuple[str, ...]
    binding: bool                    # a binding field of a binding key changed


@dataclass(frozen=True)
class ReferenceConformity:
    role: str
    status: ReferenceStatus
    #: The owner declarations that bind a subset (empty: nothing is binding).
    declarations: tuple[str, ...]
    table: Optional[str]
    key: Optional[str]
    artifact: Optional[str]          # path relative to the own bound tree
    artifact_sha256: Optional[str]
    binding_keys: tuple[str, ...]
    binding_fields: tuple[str, ...]
    #: ``<key>: missing`` or ``<key>.<field>``, binding subset only.
    binding_differences: tuple[str, ...]
    missing_keys: tuple[str, ...]    # in the artifact, not in the store
    extra_keys: tuple[str, ...]      # in the store, not in the artifact
    changed: tuple[ChangedKey, ...]
    truncated: int                   # keys not listed (beyond MAX_KEYS per list)
    unknown: Optional[ReferenceUnknown]
    detail: str


@dataclass(frozen=True)
class Projection:
    """What the reader selects, and what the result is compared with (prepared outside the transaction)."""

    role: str
    table: str
    key: str
    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    artifact: str
    artifact_sha256: str
    binding: dict[str, dict[str, int]]   # key -> {field: expected}, the binding subset
    declarations: tuple[str, ...]


def prepare(inventory: _inventory.Inventory, role: str) -> Projection | ReferenceConformity:
    """The projection of ``role``, or the final answer when there is nothing to read."""
    source = _SOURCES.get(role)
    if source is None:
        return _final(role, ReferenceStatus.NOT_DECLARED, None, "the owner declares no reference artifact")
    root = Path(inventory.binding.source_root)
    try:
        path = source.baseline_path(root)
    except _lane.LaneReferenceRefused as error:
        return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.ARTIFACT_INVALID, str(error), source)
    relative = path.relative_to(root).as_posix()
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.ARTIFACT_INVALID,
                      f"{relative} does not resolve ({error})", source)
    if _inventory._below(resolved, root.resolve()) is None:
        return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.ARTIFACT_NOT_OWN,
                      f"{relative} resolves outside the own tree ({resolved})", source)
    try:
        digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        baseline = _intake.load_portable_baseline(root, source)
    except (OSError, _intake.ReferenceRefused) as error:
        return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.ARTIFACT_INVALID, str(error), source)
    classified = {t.table: t for t in baseline.classification.tables}.get(source.table)
    columns = tuple(baseline.columns_by_class[_PUBLIC])
    if classified is None or classified.table_class != _DURABLE_CURATED or source.key not in columns:
        return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.TABLE_NOT_CURATED,
                      f"{source.table} is not durable-curated with a public {source.key} "
                      "in the own classification manifest", source)

    binding: dict[str, dict[str, int]] = {}
    declarations: tuple[str, ...] = ()
    if source is _lane.GOVERNANCE_SOURCE:
        try:
            manifest = _lane.load_reference_manifest(root)
        except _lane.LaneReferenceRefused as error:
            return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.AUTHZ_MANIFEST_INVALID,
                          str(error), source)
        rows = {row[source.key]: row for row in baseline.rows}
        for client_id, declared in manifest["roles"].items():
            if not declared["required"]:
                continue
            expected = {column: int(value) for column, value in _lane.authz_role_columns(declared).items()}
            row = rows.get(client_id)
            disagree = ([] if row is not None else ["absent"]) + (
                list(_intake.differing_fields(row, expected, tuple(expected))) if row is not None else [])
            if disagree:
                return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.EVIDENCE_DISAGREES,
                              f"the baseline's {client_id} disagrees with the authz manifest's required role: "
                              f"{', '.join(disagree)}", source)
            binding[client_id] = expected
        declarations = (C2_DECLARATION,)
    return Projection(role=role, table=source.table, key=source.key,
                      columns=columns, rows=baseline.rows,
                      artifact=relative, artifact_sha256="sha256:" + digest, binding=binding,
                      declarations=declarations)


def read(connection: _acquisition.ReadConnection, projection: Projection,
         objects: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Inside the seam's transaction: the projected columns of the one table, nothing else.

    The columns are checked against the schema just read first: SQLite reads
    a double-quoted unknown column as a string literal.
    """
    facts = objects.get(projection.table)
    present = {column[0] for column in (facts or {}).get("columns") or ()}
    missing = [c for c in projection.columns if c not in present]
    if facts is None or facts.get("type") != "table" or missing:
        return {"missing_columns": missing if facts is not None else list(projection.columns)}
    quoted = ", ".join(f'"{c}"' for c in projection.columns)
    rows = [list(row) for row in connection.execute(
        f'SELECT {quoted} FROM "{projection.table}" ORDER BY "{projection.key}"')]
    return {"rows": rows}


def compare(projection: Projection, observed: dict[str, Any]) -> ReferenceConformity:
    """Outside the transaction: the keyed typed differences and the policy status."""
    if "rows" not in observed:
        return _done(projection, ReferenceStatus.UNKNOWN, ReferenceUnknown.STORE_LACKS_PROJECTION,
                     f"{projection.table} lacks {', '.join(observed['missing_columns']) or 'the table'}")
    at = projection.columns.index(projection.key)
    store = {row[at]: dict(zip(projection.columns, row, strict=True)) for row in observed["rows"]}
    artifact = {row[projection.key]: row for row in projection.rows}
    missing = [k for k in artifact if k not in store]
    extra = [k for k in store if k not in artifact]
    changed = []
    differences: list[str] = []
    for key, row in artifact.items():
        if key not in store:
            if key in projection.binding:
                differences.append(f"{key}: missing")
            continue
        fields = _intake.differing_fields(store[key], row, projection.columns)
        bound = [f for f in fields if f in projection.binding.get(key, {})]
        differences.extend(f"{key}.{f}" for f in bound)
        if fields:
            changed.append(ChangedKey(key=str(key), fields=fields, binding=bool(bound)))
    if projection.binding:
        status = ReferenceStatus.DRIFT if differences else ReferenceStatus.CONFORMS
    else:
        status = ReferenceStatus.NOT_DECLARED
    truncated = sum(max(0, len(items) - MAX_KEYS) for items in (missing, extra, changed))
    detail = (f"{len(missing)} missing, {len(extra)} extra, {len(changed)} changed key(s); "
              f"{len(differences)} binding difference(s)")
    return _done(projection, status, None, detail, binding_differences=tuple(differences),
                 missing_keys=tuple(str(k) for k in missing[:MAX_KEYS]),
                 extra_keys=tuple(str(k) for k in extra[:MAX_KEYS]),
                 changed=tuple(changed[:MAX_KEYS]), truncated=truncated)


def not_observed(projection: Projection | ReferenceConformity, detail: str) -> ReferenceConformity:
    """The answer when the store was not, or not completely, read."""
    if isinstance(projection, ReferenceConformity):
        if projection.status is ReferenceStatus.NOT_DECLARED and projection.table is None:
            return projection
        return projection if projection.status is ReferenceStatus.UNKNOWN else _final(
            projection.role, ReferenceStatus.UNKNOWN, ReferenceUnknown.NOT_OBSERVED, detail)
    return _done(projection, ReferenceStatus.UNKNOWN, ReferenceUnknown.NOT_OBSERVED, detail)


def discarded(observed: ReferenceConformity, detail: str) -> ReferenceConformity:
    """``not_observed`` for an answer already given: what the read found is
    dropped, the prepared projection (artifact, keys, declarations) is kept.
    Equal to ``not_observed(projection, detail)`` of the projection it came from."""
    if observed.artifact_sha256 is None:         # a final answer of ``prepare``: no projection was read
        return not_observed(observed, detail)
    return replace(observed, status=ReferenceStatus.UNKNOWN, unknown=ReferenceUnknown.NOT_OBSERVED,
                               detail=detail, binding_differences=(), missing_keys=(), extra_keys=(),
                               changed=(), truncated=0)


def unobserved(role: str, detail: str) -> ReferenceConformity:
    """The answer before anything was prepared: the store was not read."""
    source = _SOURCES.get(role)
    if source is None:
        return _final(role, ReferenceStatus.NOT_DECLARED, None, "the owner declares no reference artifact")
    return _final(role, ReferenceStatus.UNKNOWN, ReferenceUnknown.NOT_OBSERVED, detail, source)


def readable(projection: Projection | ReferenceConformity) -> tuple[frozenset[str], dict[str, frozenset[str]]]:
    """The tables and columns the reference read adds to the seam's restriction."""
    if not isinstance(projection, Projection):
        return frozenset(), {}
    return frozenset({projection.table}), {projection.table: frozenset(projection.columns)}


def _final(role: str, status: ReferenceStatus, unknown: Optional[ReferenceUnknown], detail: str,
           source: Any = None) -> ReferenceConformity:
    return ReferenceConformity(
        role=role, status=status, declarations=(), table=source.table if source else None,
        key=source.key if source else None,
        artifact=source.relative_baseline(_OWN_PACKAGE).as_posix() if source else None, artifact_sha256=None,
        binding_keys=(), binding_fields=(), binding_differences=(), missing_keys=(), extra_keys=(),
        changed=(), truncated=0, unknown=unknown, detail=detail)


def _done(projection: Projection, status: ReferenceStatus, unknown: Optional[ReferenceUnknown], detail: str,
          **found: Any) -> ReferenceConformity:
    fields = sorted({f for expected in projection.binding.values() for f in expected})
    base = dict(binding_differences=(), missing_keys=(), extra_keys=(), changed=(), truncated=0)
    base.update(found)
    return ReferenceConformity(
        role=projection.role, status=status, declarations=projection.declarations, table=projection.table,
        key=projection.key, artifact=projection.artifact, artifact_sha256=projection.artifact_sha256,
        binding_keys=tuple(str(k) for k in projection.binding), binding_fields=tuple(fields),
        unknown=unknown, detail=detail, **base)


__all__ = [
    "C2_DECLARATION", "MAX_KEYS", "ChangedKey", "Projection", "ReferenceConformity", "ReferenceStatus",
    "ReferenceUnknown", "compare", "discarded", "not_observed", "prepare", "read", "readable", "unobserved",
]
