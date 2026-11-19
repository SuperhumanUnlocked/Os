"""Reference intake: what a release changes in the tracked reference artifacts.

The read-only steps first:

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

``read_topology_inputs`` / ``read_placement_inputs`` read the two productive
machine inputs (file reads only) for the introduced IDs alone, judged per
entry with the lane rules, each with a digest of exactly the entries used.
``add_governance_client`` / ``add_registry_profile`` write one introduced ID
through the owners (``GovernanceTooling.create_new_client``,
``RegistryTooling.add_instance``) on the stores the caller supplies; nothing
else here writes.

The diff and verdicts read only seedable-public columns. Operator text
carries IDs, keys, portable values and placement values, never a binding
value.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Optional

from Gepetto.config.loader import resolve_instance_dir
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.tooling import RegistryTooling
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import (
    ClientCreationRefused,
    GovernanceTooling,
    NewClient,
)
from Gepetto.persistence.baseline import project_curated
from Gepetto.persistence.classification import introspect_schema
from Gepetto.persistence.lane_reference import (
    GOVERNANCE_SOURCE,
    PLACEMENT_FILE,
    REGISTRY_SOURCE,
    TOPOLOGY_FILE,
    LaneReferenceRefused,
    LaneRefusal,
    ReferenceBaseline,
    ReferenceSource,
    authz_manifest_path,
    check_placement_entry,
    check_row_generatable,
    compose_registry_row,
    compose_topology_client,
    load_reference_baseline,
    load_reference_manifest,
    prove_registry_row,
    read_placement_file,
    read_topology_file,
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
    TOPOLOGY_ENTRY_MISSING = "TOPOLOGY_ENTRY_MISSING"
    TOPOLOGY_ENTRY_INVALID = "TOPOLOGY_ENTRY_INVALID"
    PLACEMENT_INPUT_MISSING = "PLACEMENT_INPUT_MISSING"
    PLACEMENT_INVALID = "PLACEMENT_INVALID"
    ADD_NOT_GENERATABLE = "REFERENCE_ADD_NOT_GENERATABLE"
    ADD_REFUSED = "REFERENCE_ADD_REFUSED"
    ADD_NOT_AUTHORIZED = "REFERENCE_ADD_NOT_AUTHORIZED"
    REPLAY_NOT_NOOP = "REFERENCE_REPLAY_NOT_NOOP"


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
    # Set when the outgoing artifact is an accepted shipped one whose version
    # label was waived (``ACCEPTED_OUTGOING_ARTIFACTS``); ``None`` otherwise.
    outgoing_label_accepted: Optional[AcceptedOutgoingArtifact] = None

    @property
    def unchanged(self) -> bool:
        """No ID change, no contract change and equal artifact bytes: the
        caller may skip the production comparison for this role."""
        return (not self.introduced and not self.changed and not self.omitted
                and not self.columns and self.outgoing_sha256 == self.candidate_sha256)

    @property
    def candidate_classification(self) -> Any:
        """The candidate tree's parsed classification manifest of this role."""
        return self._candidate.classification

    def restricted_to(self, ids: Any) -> ReferenceDiff:
        """The same diff with ``introduced`` narrowed to ``ids`` (diff order kept),
        for the input readers of exactly the IDs a release adds."""
        keep = set(ids)
        return replace(self, introduced=tuple(i for i in self.introduced if i in keep))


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


@dataclass(frozen=True)
class AcceptedOutgoingArtifact:
    """A shipped outgoing artifact whose ``schema_version`` label is behind its
    own tree's migration head while its columns and rows are valid there.

    Matched byte for byte (``sha256``) with ``declared_version`` and
    ``tree_head``; only the version check is waived, and only for the
    outgoing side of a diff.
    """

    role: str
    sha256: str
    declared_version: int
    tree_head: int
    label: str


# One narrowly bound exception: v1.5.0 shipped its governance baseline at
# schema_version 6 beside migration head 7. Temporary: remove the entry once
# v1.5.0 is neither ``current`` nor ``previous`` in production.
ACCEPTED_OUTGOING_ARTIFACTS: tuple[AcceptedOutgoingArtifact, ...] = (
    AcceptedOutgoingArtifact(
        role="governance",
        sha256="2051a7b749a910ffdd28d29ec416deb62d31a73aa941c99e5a67607a1f5b555f",
        declared_version=6, tree_head=7, label="v1.5.0",
    ),
)


def _accepted_entry(tree: Path, source: ReferenceSource) -> Optional[AcceptedOutgoingArtifact]:
    """The accepted-artifact entry whose role and sha256 match ``tree``'s
    artifact, or ``None``. The declared version and the tree head are
    checked by ``load_reference_baseline`` itself."""
    try:
        sha = hashlib.sha256(source.baseline_path(tree).read_bytes()).hexdigest()
    except OSError:
        return None
    return next((e for e in ACCEPTED_OUTGOING_ARTIFACTS
                 if e.role == source.db_role and e.sha256 == sha), None)


def _load_outgoing(tree: Path, source: ReferenceSource
                   ) -> tuple[ReferenceBaseline, Optional[AcceptedOutgoingArtifact]]:
    """The outgoing artifact, strictly; failing that, once more with the
    version check waived when the file is an accepted shipped artifact.
    Any other refusal, and a mismatch of its declared version or tree
    head, stays ``REFERENCE_SOURCE_INVALID``."""
    try:
        return _load(tree, source), None
    except ReferenceRefused:
        entry = _accepted_entry(tree, source)
        if entry is None:
            raise
    return _load(tree, source, accepted_label=(entry.declared_version, entry.tree_head)), entry


def _load(tree: Path, source: ReferenceSource, *,
          accepted_label: Optional[tuple[int, int]] = None) -> ReferenceBaseline:
    try:
        baseline = load_reference_baseline(tree, source, accepted_label=accepted_label)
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
    against its own tree; the one exception is an outgoing artifact listed in
    ``ACCEPTED_OUTGOING_ARTIFACTS`` (its version label only), named in
    ``outgoing_label_accepted``. The candidate side is never waived.
    """
    source = _source(role)
    outgoing_root, candidate_root = Path(outgoing_root), Path(candidate_root)
    outgoing, accepted = _load_outgoing(outgoing_root, source)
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
        outgoing_label_accepted=accepted,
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


# ==========================================================================
# Productive inputs of the introduced IDs (file reads only)
# ==========================================================================

_LOCAL = "seedable-local"
_AUTHZ_ROLE_MISSING = "AUTHZ_ROLE_MISSING"


def _manifest_relative(candidate_root: Path) -> str:
    return authz_manifest_path(candidate_root).relative_to(candidate_root).as_posix()


def introduced_without_role(diff: ReferenceDiff, candidate_root: Path) -> tuple[str, ...]:
    """The introduced client IDs that have no entry in the candidate tree's
    authz manifest, in diff order.

    Every client a release introduces needs its own ``roles[<id>]``; a missing
    one is never replaced by a default. Reads only the candidate tree (its
    manifest, shape-checked by the existing loader): no store, no instance
    directory, so it can run before production is stopped.
    """
    _require_role(diff, GOVERNANCE_SOURCE.db_role)
    roles = _manifest(Path(candidate_root))["roles"]
    return tuple(client_id for client_id in diff.introduced if client_id not in roles)


@dataclass(frozen=True)
class TopologyInput:
    """The productive topology entries of a governance diff's introduced IDs.

    ``entries`` maps each introduced ``client_id`` to its entry as read;
    ``digest`` is the sha256 of their canonical JSON. Empty (no file read)
    when nothing is introduced.
    """

    path: Optional[Path]
    entries: Mapping[str, Mapping[str, Any]]
    digest: str
    _composed: Mapping[str, tuple[Any, Any, tuple[Any, ...]]] = field(repr=False, compare=False)


@dataclass(frozen=True)
class PlacementInput:
    """The productive placement entries of a registry diff's introduced IDs,
    with the digest of exactly those entries."""

    path: Optional[Path]
    entries: Mapping[str, Mapping[str, Any]]
    digest: str


def entries_digest(entries: Mapping[str, Mapping[str, Any]]) -> str:
    """sha256 over the canonical JSON (sorted keys, no whitespace) of ``entries``."""
    text = json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_role(diff: ReferenceDiff, role: str) -> None:
    if diff.role != role:
        raise ReferenceRefused(ReferenceRefusal.SOURCE_INVALID, diff.role,
                               f"a {role} diff is required")


def _operator_detail(refused: LaneReferenceRefused) -> str:
    # A binding value is deployment-local: its refusal is named, never quoted.
    if refused.subject.endswith(".binding_value"):
        return "not a valid binding value"
    return refused.detail


def read_topology_inputs(diff: ReferenceDiff, instance_dir: Optional[Path] = None
                         ) -> TopologyInput:
    """The topology entry of each introduced client, judged per entry.

    Reads ``<instance_dir>/client_topology.local.json`` (default
    ``config.loader.resolve_instance_dir()``) and judges each introduced
    client's entry with the lane per-entry rules
    (``lane_reference.compose_topology_client``) against the candidate artifact
    row, so an echoed display field must equal it. Entries of other clients
    are neither required nor judged. ``TOPOLOGY_ENTRY_MISSING``: no file, or
    no entry for an introduced ID. ``TOPOLOGY_ENTRY_INVALID``: an unreadable
    file, an entry declared twice, or an entry the rules refuse.
    """
    _require_role(diff, GOVERNANCE_SOURCE.db_role)
    if not diff.introduced:
        return TopologyInput(None, MappingProxyType({}), entries_digest({}), MappingProxyType({}))
    root = Path(instance_dir) if instance_dir is not None else resolve_instance_dir()
    path = root / TOPOLOGY_FILE
    try:
        data = read_topology_file(root)
    except LaneReferenceRefused as refused:
        code = (ReferenceRefusal.TOPOLOGY_ENTRY_MISSING
                if refused.code is LaneRefusal.MACHINE_CONFIG_MISSING
                else ReferenceRefusal.TOPOLOGY_ENTRY_INVALID)
        raise ReferenceRefused(code, refused.subject, refused.detail) from refused
    clients = data.get("clients")
    if not isinstance(clients, list):
        raise ReferenceRefused(ReferenceRefusal.TOPOLOGY_ENTRY_INVALID,
                               f"{TOPOLOGY_FILE}:clients", "must be a list")
    wanted = set(diff.introduced)
    found: dict[str, Mapping[str, Any]] = {}
    for entry in clients:
        client_id = entry.get("client_id") if isinstance(entry, dict) else None
        if client_id not in wanted:
            continue
        if client_id in found:
            raise ReferenceRefused(ReferenceRefusal.TOPOLOGY_ENTRY_INVALID, client_id,
                                   f"declared twice in {TOPOLOGY_FILE}")
        found[client_id] = entry
    composed: dict[str, tuple[Any, Any, tuple[Any, ...]]] = {}
    for client_id in diff.introduced:
        entry = found.get(client_id)
        if entry is None:
            raise ReferenceRefused(ReferenceRefusal.TOPOLOGY_ENTRY_MISSING, client_id,
                                   f"no entry in {TOPOLOGY_FILE}")
        try:
            composed[client_id] = compose_topology_client(entry, diff.candidate_rows[client_id])
        except LaneReferenceRefused as refused:
            raise ReferenceRefused(ReferenceRefusal.TOPOLOGY_ENTRY_INVALID, refused.subject,
                                   f"{refused.code.value}: {_operator_detail(refused)}"
                                   ) from refused
    entries = {client_id: found[client_id] for client_id in diff.introduced}
    return TopologyInput(path, MappingProxyType(entries), entries_digest(entries),
                         MappingProxyType(composed))


def _placement_refusal(refused: LaneReferenceRefused, local: frozenset[str]) -> ReferenceRefused:
    """A write-model refusal of a placement key is the placement's; any other
    field is the artifact row's."""
    field_name = refused.subject.partition(".")[2]
    if refused.code is LaneRefusal.REGISTRY_ROW_INVALID and field_name not in local:
        return ReferenceRefused(ReferenceRefusal.ADD_REFUSED, refused.subject,
                                f"{refused.code.value}: {refused.detail}")
    return ReferenceRefused(ReferenceRefusal.PLACEMENT_INVALID, refused.subject,
                            f"{refused.code.value}: {refused.detail}")


def read_placement_inputs(diff: ReferenceDiff, instance_dir: Optional[Path] = None,
                          *, ids: Optional[Any] = None) -> PlacementInput:
    """The placement entry of each profile to be added, judged per entry.

    Reads ``<instance_dir>/registry_placement.local.json`` (default
    ``config.loader.resolve_instance_dir()``). ``ids`` are the profiles to be
    added (default: every introduced one; each must be introduced): each needs
    an entry with exactly the seedable-local keys (``check_placement_entry``)
    whose values pass the EC write model on the candidate row
    (``compose_registry_row``). An entry of another introduced profile (one
    already present in production, say) is accepted and not used; an entry
    for a profile the release does not introduce refuses.
    ``PLACEMENT_INPUT_MISSING``: no file or no entry; ``PLACEMENT_INVALID``:
    bad content, naming ``<id>.<key>``. The digest covers the used entries.
    """
    _require_role(diff, REGISTRY_SOURCE.db_role)
    used = diff.introduced if ids is None else tuple(i for i in diff.introduced if i in set(ids))
    if ids is not None and set(ids) - set(used):
        raise ReferenceRefused(ReferenceRefusal.ADD_REFUSED, sorted(set(ids) - set(used))[0],
                               "not a profile this release introduces")
    if not used:
        return PlacementInput(None, MappingProxyType({}), entries_digest({}))
    root = Path(instance_dir) if instance_dir is not None else resolve_instance_dir()
    path = root / PLACEMENT_FILE
    try:
        data = read_placement_file(root)
    except LaneReferenceRefused as refused:
        code = (ReferenceRefusal.PLACEMENT_INPUT_MISSING
                if refused.code is LaneRefusal.MACHINE_CONFIG_MISSING
                else ReferenceRefusal.PLACEMENT_INVALID)
        raise ReferenceRefused(code, refused.subject, refused.detail) from refused
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        raise ReferenceRefused(ReferenceRefusal.PLACEMENT_INVALID,
                               f"{PLACEMENT_FILE}:profiles", "must be an object")
    extra = sorted(set(profiles) - set(diff.introduced))
    if extra:
        raise ReferenceRefused(ReferenceRefusal.PLACEMENT_INVALID, extra[0],
                               "not a profile this release introduces")
    local = frozenset(diff._candidate.columns_by_class[_LOCAL])
    now = datetime.now(timezone.utc).isoformat()
    for pid in used:
        if pid not in profiles:
            raise ReferenceRefused(ReferenceRefusal.PLACEMENT_INPUT_MISSING, pid,
                                   f"no entry in {PLACEMENT_FILE}")
        try:
            check_placement_entry(pid, profiles[pid], local)
            compose_registry_row(diff.candidate_rows[pid], profiles[pid], now)
        except LaneReferenceRefused as refused:
            raise _placement_refusal(refused, local) from refused
    entries = {pid: profiles[pid] for pid in used}
    return PlacementInput(path, MappingProxyType(entries), entries_digest(entries))


REGISTRY_PROOF_CHECKS = ("InstanceWriteModel", "check_generatable", "container_name_collisions")


def prove_conflict(diff: ReferenceDiff, verdict: IdVerdict, store_copy: Path,
                   candidate_root: Path) -> tuple[Optional[dict[str, Any]], tuple[str, ...]]:
    """The owner's proof that a CONFLICT row, as stored, is valid under candidate code.

    Governance: MK ``judge_client`` on ``store_copy`` with the client's role in
    the candidate tree's authz manifest (a missing role is MK's finding).
    Registry: EC's write model, ``check_generatable`` and the container-name
    check on the stored row (``lane_reference.prove_registry_row``). Returns
    ``(proof, ())`` when proven, else ``(None, findings)``. Reads only; the copy
    must not lie under a productive marker.
    """
    from Gepetto.MK.governance.tooling import judge_client
    from Gepetto.persistence._db import connect_read

    store_copy = Path(store_copy)
    marker = productive_marker(store_copy)
    if marker is not None:
        raise ReferenceRefused(ReferenceRefusal.STORE_PRODUCTIVE, str(store_copy),
                               f"lies under a productive state root ({marker.path})")
    if diff.role == GOVERNANCE_SOURCE.db_role:
        role = _manifest(Path(candidate_root))["roles"].get(verdict.id)
        result = judge_client(MKStore(store_copy), verdict.id, role)
        if result.ok:
            return {"owner": "MK", "check": "judge_client", "verdict": result.verdict.value}, ()
        return None, tuple(f"{f.field}: {f.reason}" for f in result.findings)
    try:
        conn = connect_read(store_copy)
        try:
            conn.row_factory = sqlite3.Row
            rows = [dict(r) for r in conn.execute(f'SELECT * FROM "{diff.table}"')]
        finally:
            conn.close()
    except sqlite3.Error as error:
        raise ReferenceRefused(ReferenceRefusal.STORE_INVALID, str(store_copy),
                               f"unreadable store: {error}") from error
    row = next((r for r in rows if r.get(diff.key) == verdict.id), None)
    if row is None:
        return None, (f"{diff.key}: not stored",)
    problems = prove_registry_row(row, rows)
    if problems:
        return None, tuple(problems)
    return {"owner": "EC", "checks": list(REGISTRY_PROOF_CHECKS), "verdict": "PASS"}, ()


def public_row_digest(store_copy: Path, role: str, tree_root: Path, row_id: str) -> Optional[str]:
    """sha256 of one row's public columns in ``store_copy`` under the contract of
    ``tree_root`` (``entries_digest({"row": row})``), or ``None`` if absent.

    The digest a release rehearsal records for a Registry ADD's client; the
    copy must not lie under a productive marker (``REFERENCE_STORE_PRODUCTIVE``).
    """
    source = _source(role)
    store_copy = Path(store_copy)
    marker = productive_marker(store_copy)
    if marker is not None:
        raise ReferenceRefused(ReferenceRefusal.STORE_PRODUCTIVE, str(store_copy),
                               f"lies under a productive state root ({marker.path})")
    baseline = _load(Path(tree_root), source)
    try:
        tables = project_curated(store_copy, baseline.classification, classes=frozenset({_PUBLIC}))
    except sqlite3.Error as error:
        raise ReferenceRefused(ReferenceRefusal.STORE_INVALID, str(store_copy),
                               f"unreadable store: {error}") from error
    rows = {r[source.key]: r for r in tables.get(source.table, {}).get("rows", [])}
    return entries_digest({"row": rows[row_id]}) if row_id in rows else None


# ==========================================================================
# ADD through the owners
# ==========================================================================


def _introduced(diff: ReferenceDiff, key: str, entries: Mapping[str, Any],
                missing: ReferenceRefusal) -> Mapping[str, Any]:
    if key not in diff.introduced:
        raise ReferenceRefused(ReferenceRefusal.ADD_REFUSED, key,
                               f"not a {diff.role} ID this release introduces")
    if key not in entries:
        raise ReferenceRefused(missing, key, "no productive input entry was read for it")
    return diff.candidate_rows[key]


def _flag(value: Any) -> Any:
    """A stored 0/1 flag as a bool; anything else unchanged, for MK to refuse."""
    return bool(value) if type(value) is int and value in (0, 1) else value


def add_governance_client(diff: ReferenceDiff, client_id: str, topology: TopologyInput,
                          candidate_root: Path, tooling: Any, *, actor: str) -> None:
    """Create one introduced client through ``GovernanceTooling.create_new_client``.

    The client is the candidate artifact row (display fields, visibility,
    authz flags), its judged topology entry (workspace root, bindings) and
    its own role in the candidate tree's authz manifest (``roles[<id>]``).
    Nothing is reconciled here: MK judges the three together, and its verdict
    text is the refusal (``REFERENCE_ADD_REFUSED``). Refused before any MK
    call: a row that is not ``active`` or whose ``client_type`` is not its
    kind (``REFERENCE_ADD_REFUSED``; a create writes both), and a client
    without a manifest role (``REFERENCE_SOURCE_INVALID``, detail
    ``AUTHZ_ROLE_MISSING: …``; see ``introduced_without_role``). ``tooling``
    is a ``GovernanceTooling`` on the store the caller chose.
    """
    _require_role(diff, GOVERNANCE_SOURCE.db_role)
    row = _introduced(diff, client_id, topology.entries,
                      ReferenceRefusal.TOPOLOGY_ENTRY_MISSING)
    for column, expected in (("status", "active"), ("client_type", row["client_kind"])):
        if row[column] != expected:
            raise ReferenceRefused(
                ReferenceRefusal.ADD_REFUSED, f"{client_id}.{column}",
                f"artifact {render_value(row[column])}; a created client has "
                f"{render_value(expected)}",
            )
    roles = _manifest(Path(candidate_root))["roles"]
    if client_id not in roles:
        raise ReferenceRefused(
            ReferenceRefusal.SOURCE_INVALID, f"{candidate_root}: {client_id}",
            f"{_AUTHZ_ROLE_MISSING}: introduced client {client_id} has no entry in "
            f"{_manifest_relative(Path(candidate_root))}; every introduced client "
            f"needs its own role",
        )
    role = roles[client_id]
    entry, kind, specs = topology._composed[client_id]
    client = NewClient(
        client_id=client_id,
        client_kind=kind,
        bindings=specs,
        display_name=row["display_name"],
        description=row["description"],
        workspace_root=entry.workspace_root,
        visible_in_ui=_flag(row["visible_in_ui"]),
        worker_authorized=_flag(row["worker_authorized"]),
        governance_authorized=_flag(row["governance_authorized"]),
        registry_authorized=_flag(row["registry_authorized"]),
    )
    try:
        tooling.create_new_client(client, dict(role), actor=actor)
    except ClientCreationRefused as refused:
        raise ReferenceRefused(ReferenceRefusal.ADD_REFUSED, client_id,
                               refused.verdict.describe()) from refused


def add_registry_profile(diff: ReferenceDiff, profile_id: str, placement: PlacementInput,
                         tooling: Any, *, now: Optional[str] = None) -> Any:
    """Add one introduced profile through ``RegistryTooling.add_instance``.

    The row is the candidate artifact row plus its placement entry, with
    ``now`` (default: the current UTC time, ISO) as ``last_updated`` and
    ``registered_at``; it passes the EC write model and ``check_generatable``
    first (``REFERENCE_ADD_NOT_GENERATABLE``). ``add_instance`` then runs the
    write model again, the client FK against the tooling's MK store and the
    container-name check against its registry store, so a client or profile
    added earlier in the same release counts. The caller supplies the tooling,
    with ``reconcile_hook=None`` (nothing converges during a release). An owner
    refusal is ``REFERENCE_ADD_REFUSED`` with the owner's text. Returns the
    owner's ``WriteResult``.
    """
    _require_role(diff, REGISTRY_SOURCE.db_role)
    row = _introduced(diff, profile_id, placement.entries,
                      ReferenceRefusal.PLACEMENT_INPUT_MISSING)
    local = frozenset(diff._candidate.columns_by_class[_LOCAL])
    stamp = now if now is not None else datetime.now(timezone.utc).isoformat()
    try:
        instance = compose_registry_row(row, placement.entries[profile_id], stamp)
    except LaneReferenceRefused as refused:
        raise _placement_refusal(refused, local) from refused
    try:
        check_row_generatable(instance)
    except LaneReferenceRefused as refused:
        raise ReferenceRefused(ReferenceRefusal.ADD_NOT_GENERATABLE, profile_id,
                               refused.detail) from refused
    try:
        return tooling.add_instance(instance)
    except (ValueError, sqlite3.Error) as error:
        raise ReferenceRefused(ReferenceRefusal.ADD_REFUSED, profile_id,
                               _owner_reason(instance, error)) from error


def _owner_reason(instance: Any, error: BaseException) -> str:
    """The Registry owner's refusal of ``add_instance`` as operator text.

    Each refusal path of ``RegistryTooling.add_instance`` is named and
    rendered from its typed facts -- IDs, fields, portable and placement
    values (a registry row holds no binding value):

    * ``pydantic.ValidationError`` (``InstanceWriteModel``): ``<field>: <msg>``
      per error, without the offending input;
    * ``ClientFKError`` (client unknown or not active in the MK store): its
      own sentence, which names the client ID and its status only;
    * ``ContainerNameCollisionError``: the container name and the profiles
      already using it;
    * ``sqlite3.IntegrityError`` (``RegistryStore.add_instance``: the profile
      ID exists, or another constraint): SQLite's constraint text, which
      names columns only;
    * anything else: the error class only, never its text.
    """
    from pydantic import ValidationError

    from Gepetto.EC.registry.tooling import ClientFKError, ContainerNameCollisionError

    name = type(error).__name__
    if isinstance(error, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()]
        return f"{name}: {'; '.join(parts)}"
    if isinstance(error, ClientFKError):
        return f"{name}: {error}"
    if isinstance(error, ContainerNameCollisionError):
        return (f"{error.code}: container_name {instance.container_name!r} is already used by "
                f"{list(error.others)}")
    if isinstance(error, sqlite3.IntegrityError):
        return f"{name}: {error}"
    return name


# ==========================================================================
# Owner toolings: the one composition, two configurations
# ==========================================================================


@dataclass(frozen=True)
class OwnerToolings:
    """How the owners' write facades are composed on store paths.

    Composition only: no authorization, no mutation. ``reconcile_hook`` is
    always ``None`` -- a reference ADD triggers no device action -- and the
    Governance tooling never gets a hook. ``registry_snapshots`` gives the
    Registry tooling the registry auto-snapshot hook (production); without it
    no snapshot is written (rehearsal on scratch stores). ``registry`` is a
    context manager, so its store handle is closed on every path.
    """

    name: str
    registry_snapshots: bool

    def governance(self, governance_db: Path) -> GovernanceTooling:
        return GovernanceTooling(Path(governance_db))

    @contextmanager
    def registry(self, registry_db: Path, governance_db: Path) -> Iterator[RegistryTooling]:
        hook = None
        if self.registry_snapshots:
            from Gepetto.persistence.db_registry import make_auto_snapshot_hook

            hook = make_auto_snapshot_hook("registry", Path(registry_db))
        store = RegistryStore(Path(registry_db))
        try:
            yield RegistryTooling(store, snapshot_hook=hook, reconcile_hook=None,
                                  mk_store=MKStore(Path(governance_db)))
        finally:
            store.close()


REHEARSAL_TOOLINGS = OwnerToolings("rehearsal", registry_snapshots=False)
PRODUCTION_TOOLINGS = OwnerToolings("production", registry_snapshots=True)


# ==========================================================================
# The guarded ADD step of a release
# ==========================================================================

ADD_ACTOR = "release-migrate"
ADDED, FAILED, UNTOUCHED = "ADDED", "FAILED", "UNTOUCHED"


@dataclass(frozen=True)
class AddOutcome:
    """One ID of a guarded ADD step. ``text`` names IDs, keys and codes only."""

    id: str
    status: str
    code: Optional[str] = None
    text: str = ""


@dataclass(frozen=True)
class AddStep:
    """A role's ADDs: one outcome per ID, and ``failure`` (``code: text``) when
    the step failed -- at an ID, or afterwards when the live store did not
    judge every added ID NOOP."""

    role: str
    outcomes: tuple[AddOutcome, ...]
    failure: Optional[str] = None

    @property
    def failed(self) -> bool:
        return self.failure is not None


def _operator_text(role: str, refused: ReferenceRefused) -> str:
    """A refusal as release output. Registry: the subject and the reason the
    owner path rendered (``_owner_reason``: IDs, fields, portable and placement
    values; no binding exists in a registry row). Governance: MK's verdict
    (fields and reasons), or the reader's subject and code for an input."""
    if role != GOVERNANCE_SOURCE.db_role:
        return f"{refused.subject}: {refused.detail}"
    return refused.detail


@contextmanager
def _live_copy(db_path: Path) -> Iterator[Path]:
    """A byte copy (db and ``-wal``) in a fresh temp directory; never ``-shm``."""
    with tempfile.TemporaryDirectory(prefix="gepetto-add-check-") as tmp:
        copy = Path(tmp) / Path(db_path).name
        shutil.copyfile(db_path, copy)
        wal = Path(db_path).with_name(Path(db_path).name + "-wal")
        if wal.exists():
            shutil.copyfile(wal, copy.with_name(copy.name + "-wal"))
        yield copy


def run_reference_adds(authority: Any, ids: Any, *, governance_db: Path, registry_db: Path,
                       toolings: OwnerToolings = PRODUCTION_TOOLINGS,
                       actor: str = ADD_ACTOR) -> AddStep:
    """ADD ``ids`` of one reference role under its ``MigrationAuthority``.

    Guard first, before anything is composed: ``authority`` must be a
    ``MigrationAuthority`` whose ``covers_ids`` names exactly ``ids`` on the
    role's store; otherwise ``REFERENCE_ADD_NOT_AUTHORIZED`` is raised and
    nothing is written. Then the diff of the authority's outgoing and
    executing trees and the productive input (the same readers as rehearsal
    and admission) are read, the owner tooling is composed, and per ID:
    ``authority.recheck()`` (lock, migration bytes, artifacts, input digest),
    then the owner ADD (``add_governance_client`` / ``add_registry_profile``).
    The first failing ID stops the step; the rest are UNTOUCHED. After every
    ID is added, ``judge_store`` on a byte copy of the
    live store must find each added ID NOOP, else the step fails
    (``REFERENCE_REPLAY_NOT_NOOP``). Refusals of the step are outcomes, never
    raised (except the guard).
    """
    from Gepetto.persistence.migration_admission import (
        AdmissionRefused,
        MigrationAuthority,
    )

    ids = tuple(ids)
    role = getattr(authority, "role", None)
    store = {GOVERNANCE_SOURCE.db_role: Path(governance_db),
             REGISTRY_SOURCE.db_role: Path(registry_db)}.get(role)
    if (not isinstance(authority, MigrationAuthority) or store is None or not ids
            or not authority.covers_ids(store, ids)):
        raise ReferenceRefused(ReferenceRefusal.ADD_NOT_AUTHORIZED, str(store or role),
                               f"no authority of this release covers the ADD of {', '.join(ids)}")
    outcomes: list[AddOutcome] = []

    def fail(index: int, code: str, text: str) -> AddStep:
        outcomes.append(AddOutcome(ids[index], FAILED, code, text))
        outcomes.extend(AddOutcome(i, UNTOUCHED) for i in ids[index + 1:])
        return AddStep(role, tuple(outcomes), f"{code}: {text}")

    try:
        diff = diff_reference(role, authority.outgoing_root, authority.candidate_root)
        if role == GOVERNANCE_SOURCE.db_role:
            topology = read_topology_inputs(diff.restricted_to(ids), authority.instance_dir)
        else:
            placement = read_placement_inputs(diff, authority.instance_dir, ids=ids)
    except ReferenceRefused as refused:
        return fail(0, refused.code.value, _operator_text(role, refused))

    def each(add: Any) -> Optional[AddStep]:
        for index, item in enumerate(ids):
            try:
                authority.recheck()
                add(item)
            except AdmissionRefused as refused:
                return fail(index, refused.code, refused.detail)
            except ReferenceRefused as refused:
                return fail(index, refused.code.value, _operator_text(role, refused))
            outcomes.append(AddOutcome(item, ADDED))
        return None

    if role == GOVERNANCE_SOURCE.db_role:
        tooling = toolings.governance(store)
        step = each(lambda item: add_governance_client(
            diff, item, topology, authority.candidate_root, tooling, actor=actor))
    else:
        with toolings.registry(store, Path(governance_db)) as tooling:
            step = each(lambda item: add_registry_profile(diff, item, placement, tooling))
    if step is not None:
        return step
    with _live_copy(store) as copy:
        verdicts = {v.id: v.verdict for v in judge_store(diff, copy).verdicts}
    not_noop = [i for i in ids if verdicts.get(i) is not Verdict.NOOP]
    if not_noop:
        return AddStep(role, tuple(outcomes), f"{ReferenceRefusal.REPLAY_NOT_NOOP.value}: "
                                              f"live {role} does not hold {', '.join(not_noop)} as added")
    return AddStep(role, tuple(outcomes))


__all__ = [
    "ABSENT",
    "ACCEPTED_OUTGOING_ARTIFACTS",
    "ADD_ACTOR",
    "AcceptedOutgoingArtifact",
    "PRODUCTION_TOOLINGS",
    "REHEARSAL_TOOLINGS",
    "AddOutcome",
    "AddStep",
    "OwnerToolings",
    "run_reference_adds",
    "AuthzDiff",
    "ColumnChange",
    "FieldDifference",
    "IdVerdict",
    "PlacementInput",
    "ReferenceDiff",
    "ReferenceRefusal",
    "ReferenceRefused",
    "RoleVerdicts",
    "TopologyInput",
    "Verdict",
    "add_governance_client",
    "add_registry_profile",
    "diff_authz",
    "diff_reference",
    "entries_digest",
    "introduced_without_role",
    "judge_store",
    "prove_conflict",
    "public_row_digest",
    "read_placement_inputs",
    "read_topology_inputs",
    "render_value",
    "typed_equal",
]
