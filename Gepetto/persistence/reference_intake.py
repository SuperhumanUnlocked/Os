"""Reference intake: what a release changes in the tracked reference artifacts.

Two steps, both read-only:

``diff_reference(role, outgoing_root, candidate_root)`` compares one role's
baseline artifact (``registry_baseline.json`` by ``runtime_profile_id``,
``governance_baseline.json`` by ``client_id``) between the outgoing and the
candidate release tree. Each artifact is validated against its own tree's
migrations and classification manifest (``lane_reference.load_reference_baseline``);
the trees are only read as files, so no code of the outgoing tree is imported
or run. ``diff_authz`` reports the authz manifest's role keys the same way.

``judge_store(diff, store_copy)`` judges every ID the diff touches against a
store *copy* projected under the candidate contract (``baseline.project_curated``
with the candidate manifest), so the caller passes a post-migration copy.

Equality is typed (``typed_equal``): ``(type, value)``, a bool is never equal
to anything, an int never equals a float, NULL is not "absent", JSON-text
columns compare as exact strings. Plain ``==`` would let ``1``, ``1.0`` and
``true`` stand for one another.

Only seedable-public columns are read or rendered, so operator text carries
IDs, fields and portable values, never a machine-local value. Nothing here
writes; ADDs, rehearsal and admission build on it elsewhere.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Optional

from Gepetto.persistence.baseline import project_curated
from Gepetto.persistence.classification import introspect_schema
from Gepetto.persistence.lane_reference import (
    GOVERNANCE_SOURCE,
    REGISTRY_SOURCE,
    LaneReferenceRefused,
    ReferenceBaseline,
    ReferenceSource,
    authz_manifest_path,
    load_reference_baseline,
    load_reference_manifest,
)
from Gepetto.persistence.state_root import productive_marker

_PUBLIC = "seedable-public"
_SOURCES: Mapping[str, ReferenceSource] = MappingProxyType({
    REGISTRY_SOURCE.db_role: REGISTRY_SOURCE,
    GOVERNANCE_SOURCE.db_role: GOVERNANCE_SOURCE,
})
_RENDER_CAP = 120


class ReferenceRefusal(StrEnum):
    """Machine codes of this module's refusals and blocking verdicts."""

    SOURCE_INVALID = "REFERENCE_SOURCE_INVALID"
    STORE_PRODUCTIVE = "REFERENCE_STORE_PRODUCTIVE"
    STORE_INVALID = "REFERENCE_STORE_INVALID"
    INTRODUCED_DIFFERENT = "REFERENCE_INTRODUCED_DIFFERENT"
    CHANGED_DIFFERENT = "REFERENCE_CHANGED_DIFFERENT"


class ReferenceRefused(Exception):
    """Nothing was returned: ``code`` names the class, ``subject`` the tree, file or store."""

    def __init__(self, code: ReferenceRefusal, subject: str, detail: str) -> None:
        super().__init__(f"{code.value}: {subject}: {detail}")
        self.code = code
        self.subject = subject
        self.detail = detail


class _Absent:
    """No such row or column -- distinct from a stored NULL."""

    _instance: Optional[_Absent] = None

    def __new__(cls) -> _Absent:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "<absent>"


ABSENT = _Absent()


def typed_equal(left: Any, right: Any) -> bool:
    """``(type, value)`` equality of two portable cell values.

    A bool is equal to nothing (a baseline never holds one); floats compare by
    their exact bits (``float.hex``), so NaN equals NaN and ``-0.0`` differs
    from ``0.0``; ``ABSENT`` equals only itself, never ``None``.
    """
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    if type(left) is not type(right):
        return False
    if isinstance(left, float):
        return left.hex() == right.hex()
    return left == right


def render_value(value: Any) -> str:
    """A portable value as operator text: JSON for scalars, capped."""
    if value is ABSENT:
        return "<absent>"
    if isinstance(value, bytes):
        text = f"blob:{value.hex()}"
    else:
        text = json.dumps(value, ensure_ascii=False)
    if len(text) > _RENDER_CAP:
        text = f"{text[:_RENDER_CAP]}...({len(text)} chars)"
    return text


# ==========================================================================
# Diff of two release trees
# ==========================================================================


@dataclass(frozen=True)
class ColumnChange:
    """One column of the ID table whose class differs between the trees.

    ``None`` on a side means the column is not classified there at all.
    """

    column: str
    outgoing_class: Optional[str]
    candidate_class: Optional[str]

    @property
    def kind(self) -> str:
        if self.outgoing_class is None:
            return "added"
        if self.candidate_class is None:
            return "removed"
        return "reclassified"


@dataclass(frozen=True)
class ReferenceDiff:
    """One role's reference change between the outgoing and candidate trees.

    ``changed`` maps an ID to the fields that differ among the columns public
    in both trees; ``columns`` names every contract change of the ID table.
    ``candidate_rows`` holds the candidate artifact rows of the introduced and
    changed IDs (portable values only).
    """

    role: str
    table: str
    key: str
    outgoing_sha256: str
    candidate_sha256: str
    outgoing_schema_version: int
    candidate_schema_version: int
    introduced: tuple[str, ...]
    changed: Mapping[str, tuple[str, ...]]
    omitted: tuple[str, ...]
    columns: tuple[ColumnChange, ...]
    candidate_public: tuple[str, ...]
    candidate_rows: Mapping[str, Mapping[str, Any]] = field(repr=False)
    _candidate: ReferenceBaseline = field(repr=False, compare=False)

    @property
    def unchanged(self) -> bool:
        """No ID change, no contract change and equal artifact bytes: the
        caller may skip the production comparison for this role."""
        return (not self.introduced and not self.changed and not self.omitted
                and not self.columns and self.outgoing_sha256 == self.candidate_sha256)


def _sha256(path: Path, tree: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise ReferenceRefused(ReferenceRefusal.SOURCE_INVALID, f"{tree}: {path}",
                               f"unreadable: {error}") from error


def _source(role: str) -> ReferenceSource:
    source = _SOURCES.get(role)
    if source is None:
        raise ReferenceRefused(ReferenceRefusal.SOURCE_INVALID, role,
                               f"no reference artifact for role {role!r}; one of {sorted(_SOURCES)}")
    return source


def _load(tree: Path, source: ReferenceSource) -> ReferenceBaseline:
    try:
        baseline = load_reference_baseline(tree, source)
    except LaneReferenceRefused as refused:
        raise ReferenceRefused(ReferenceRefusal.SOURCE_INVALID, f"{tree}: {refused.subject}",
                               refused.detail) from refused
    path = source.baseline_path(tree)
    for row in baseline.rows:
        for column, value in row.items():
            if isinstance(value, bool) or not isinstance(value, (type(None), int, float, str)):
                raise ReferenceRefused(
                    ReferenceRefusal.SOURCE_INVALID,
                    f"{tree}: {path}:{row[source.key]}.{column}",
                    f"not a portable SQLite value: {type(value).__name__}",
                )
    return baseline


def _differing(left: Mapping[str, Any], right: Mapping[str, Any],
               columns: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(c for c in columns
                 if not typed_equal(left.get(c, ABSENT), right.get(c, ABSENT)))


def diff_reference(role: str, outgoing_root: Path, candidate_root: Path) -> ReferenceDiff:
    """Diff ``role``'s baseline artifact between two release trees.

    "Changed" compares only the columns public in both trees, so a pure
    contract change (a column added, dropped or reclassified by a schema step)
    is named in ``columns`` and never marks an ID changed. Refuses
    ``REFERENCE_SOURCE_INVALID`` when either artifact is unreadable or invalid
    against its own tree.
    """
    source = _source(role)
    outgoing_root, candidate_root = Path(outgoing_root), Path(candidate_root)
    outgoing = _load(outgoing_root, source)
    candidate = _load(candidate_root, source)
    outgoing_sha = _sha256(source.baseline_path(outgoing_root), outgoing_root)
    candidate_sha = _sha256(source.baseline_path(candidate_root), candidate_root)

    old_rows = {row[source.key]: row for row in outgoing.rows}
    new_rows = {row[source.key]: row for row in candidate.rows}
    candidate_public = candidate.columns_by_class[_PUBLIC]
    shared = tuple(c for c in candidate_public if c in outgoing.columns_by_class[_PUBLIC])

    introduced = tuple(key for key in new_rows if key not in old_rows)
    omitted = tuple(key for key in old_rows if key not in new_rows)
    changed: dict[str, tuple[str, ...]] = {}
    for key, row in new_rows.items():
        if key in old_rows:
            fields = _differing(old_rows[key], row, shared)
            if fields:
                changed[key] = fields

    old_classes, new_classes = outgoing.column_classes, candidate.column_classes
    columns = tuple(
        ColumnChange(c, old_classes.get(c), new_classes.get(c))
        for c in (*new_classes, *(c for c in old_classes if c not in new_classes))
        if old_classes.get(c) != new_classes.get(c)
    )
    affected = (*introduced, *changed)
    return ReferenceDiff(
        role=role, table=source.table, key=source.key,
        outgoing_sha256=outgoing_sha, candidate_sha256=candidate_sha,
        outgoing_schema_version=outgoing.schema_version,
        candidate_schema_version=candidate.schema_version,
        introduced=introduced, changed=MappingProxyType(changed), omitted=omitted,
        columns=columns, candidate_public=candidate_public,
        candidate_rows=MappingProxyType(
            {key: MappingProxyType(dict(new_rows[key])) for key in affected}),
        _candidate=candidate,
    )


# ==========================================================================
# Authz manifest role keys (report only)
# ==========================================================================


@dataclass(frozen=True)
class AuthzDiff:
    """Role keys (``client_id``) of the authz manifest between the trees.

    Report only. A client's authorization flags are judged through the
    governance baseline columns; manifest grants of an existing client are
    production-owned runtime state, never compared with or applied to a store.
    """

    outgoing_sha256: str
    candidate_sha256: str
    introduced: tuple[str, ...]
    changed: Mapping[str, tuple[str, ...]]
    omitted: tuple[str, ...]

    @property
    def unchanged(self) -> bool:
        return (not self.introduced and not self.changed and not self.omitted
                and self.outgoing_sha256 == self.candidate_sha256)


def _manifest(tree: Path) -> dict:
    try:
        return load_reference_manifest(tree)
    except LaneReferenceRefused as refused:
        raise ReferenceRefused(ReferenceRefusal.SOURCE_INVALID, f"{tree}: {refused.subject}",
                               refused.detail) from refused


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def diff_authz(outgoing_root: Path, candidate_root: Path) -> AuthzDiff:
    """Introduced, changed (with the differing role fields) and omitted role keys."""
    outgoing_root, candidate_root = Path(outgoing_root), Path(candidate_root)
    old_roles = _manifest(outgoing_root)["roles"]
    new_roles = _manifest(candidate_root)["roles"]
    changed: dict[str, tuple[str, ...]] = {}
    for key, role in new_roles.items():
        old = old_roles.get(key)
        if old is None:
            continue
        fields = tuple(sorted(
            f for f in {*old, *role}
            if f not in old or f not in role or _canonical(old[f]) != _canonical(role[f])
        ))
        if fields:
            changed[key] = fields
    return AuthzDiff(
        outgoing_sha256=_sha256(authz_manifest_path(outgoing_root), outgoing_root),
        candidate_sha256=_sha256(authz_manifest_path(candidate_root), candidate_root),
        introduced=tuple(k for k in new_roles if k not in old_roles),
        changed=MappingProxyType(changed),
        omitted=tuple(k for k in old_roles if k not in new_roles),
    )


# ==========================================================================
# Verdict against a store copy
# ==========================================================================


class Verdict(StrEnum):
    ADD = "ADD"
    NOOP = "NOOP"
    BLOCK = "BLOCK"
    CONFLICT = "CONFLICT"
    REPORT = "REPORT"


@dataclass(frozen=True)
class FieldDifference:
    field: str
    store: Any
    candidate: Any


@dataclass(frozen=True)
class IdVerdict:
    """The verdict of one affected ID. ``origin``: introduced, changed or omitted.

    BLOCK and CONFLICT carry ``code`` and every differing field with both
    portable values; an omitted ID is a REPORT, never a refusal.
    """

    role: str
    id: str
    origin: str
    verdict: Verdict
    differences: tuple[FieldDifference, ...] = ()
    in_store: bool = False

    @property
    def code(self) -> Optional[ReferenceRefusal]:
        if self.verdict is Verdict.BLOCK:
            return ReferenceRefusal.INTRODUCED_DIFFERENT
        if self.verdict is Verdict.CONFLICT:
            return ReferenceRefusal.CHANGED_DIFFERENT
        return None

    def line(self) -> str:
        """Operator text: IDs, fields and portable values only."""
        head = f"{self.role} {self.id}"
        if self.verdict is Verdict.REPORT:
            where = "still in production" if self.in_store else "not in production"
            return f"REPORT: {head}: omitted by the candidate reference, {where}; left unchanged"
        if self.code is None:
            return f"{self.verdict.value}: {head} ({self.origin})"
        fields = "; ".join(
            f"{d.field} production={render_value(d.store)} candidate={render_value(d.candidate)}"
            for d in self.differences
        )
        text = f"{self.code.value}: {head}: {fields}"
        if self.verdict is Verdict.CONFLICT:
            text += "; needs rehearsal PASS and PL exception"
        return text


@dataclass(frozen=True)
class RoleVerdicts:
    role: str
    verdicts: tuple[IdVerdict, ...]

    @property
    def blocking(self) -> tuple[IdVerdict, ...]:
        return tuple(v for v in self.verdicts if v.code is not None)


def _store_rows(diff: ReferenceDiff, store_copy: Path) -> dict[str, dict[str, Any]]:
    marker = productive_marker(store_copy)
    if marker is not None:
        raise ReferenceRefused(
            ReferenceRefusal.STORE_PRODUCTIVE, str(store_copy),
            f"lies under a productive state root ({marker.path}); judge a scratch copy only",
        )
    if not store_copy.is_file():
        raise ReferenceRefused(ReferenceRefusal.STORE_INVALID, str(store_copy), "not a file")
    try:
        # Columns first: SQLite reads a double-quoted unknown column as a string
        # literal, so a projection alone would return the column's name as its value.
        present = introspect_schema(store_copy).get(diff.table)
        missing = None if present is None else [
            c for c in diff.candidate_public if c not in present
        ]
        if present is None or missing:
            raise ReferenceRefused(
                ReferenceRefusal.STORE_INVALID, str(store_copy),
                f"does not carry the candidate {diff.role} contract: "
                + (f"no {diff.table} table" if present is None
                   else f"{diff.table} lacks {missing}"),
            )
        tables = project_curated(store_copy, diff._candidate.classification,
                                 classes=frozenset({_PUBLIC}))
    except sqlite3.Error as error:
        raise ReferenceRefused(ReferenceRefusal.STORE_INVALID, str(store_copy),
                               f"unreadable store: {error}") from error
    return {row[diff.key]: row for row in tables[diff.table]["rows"]}


def judge_store(diff: ReferenceDiff, store_copy: Path) -> RoleVerdicts:
    """Judge each introduced, changed and omitted ID against ``store_copy``.

    Introduced: absent -> ADD, identical -> NOOP, different -> BLOCK.
    Changed: identical to the candidate -> NOOP, different (an absent row
    included) -> CONFLICT. Omitted: REPORT. Identity is over every candidate
    public column. ``store_copy`` must be a copy: a path under a productive
    marker refuses ``REFERENCE_STORE_PRODUCTIVE`` before any open.
    """
    store = _store_rows(diff, Path(store_copy))
    verdicts: list[IdVerdict] = []
    for origin, keys in (("introduced", diff.introduced), ("changed", tuple(diff.changed))):
        for key in keys:
            candidate = diff.candidate_rows[key]
            row = store.get(key)
            if row is None and origin == "introduced":
                verdicts.append(IdVerdict(diff.role, key, origin, Verdict.ADD))
                continue
            present = row if row is not None else {}
            fields = _differing(present, candidate, diff.candidate_public)
            if not fields:
                verdicts.append(IdVerdict(diff.role, key, origin, Verdict.NOOP, in_store=True))
                continue
            differences = tuple(
                FieldDifference(f, present.get(f, ABSENT), candidate[f]) for f in fields
            )
            verdict = Verdict.BLOCK if origin == "introduced" else Verdict.CONFLICT
            verdicts.append(IdVerdict(diff.role, key, origin, verdict, differences,
                                      in_store=row is not None))
    for key in diff.omitted:
        verdicts.append(IdVerdict(diff.role, key, "omitted", Verdict.REPORT,
                                  in_store=key in store))
    return RoleVerdicts(diff.role, tuple(verdicts))


__all__ = [
    "ABSENT",
    "AuthzDiff",
    "ColumnChange",
    "FieldDifference",
    "IdVerdict",
    "ReferenceDiff",
    "ReferenceRefusal",
    "ReferenceRefused",
    "RoleVerdicts",
    "Verdict",
    "diff_authz",
    "diff_reference",
    "judge_store",
    "render_value",
    "typed_equal",
]
