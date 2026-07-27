# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Effective View"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.EffectiveView"
# FilePath: "Gepetto/E3/llmac/contracts/effective_view.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Relations and the deterministic Effective View over an Evidence v2 corpus.
#   Validates SUPERSEDES/CORROBORATES/CONFLICTS_WITH edges, resolves sealed dependency
#   manifests, and projects active records, conflicts, corroborations and forks.
# Version: "0.1.0"
# DocID: "e8a471245205a73ee0ed19f12873ddd3d6c3cc09b23226f13411f0b3e5e16518"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Pure projection: no I/O, no persistence, no ordering effects. File order, timestamp,
tier and confidence never choose an effective winner — only SUPERSEDES does.
"""

from __future__ import annotations

from types import MappingProxyType

from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.identity import IdValidationError, canonical_bytes, validate_id


class EffectiveViewError(ValueError):
    pass


SUPERSEDES = "SUPERSEDES"
CORROBORATES = "CORROBORATES"
CONFLICTS_WITH = "CONFLICTS_WITH"
RESOLVES = "RESOLVES"
DERIVED_FROM = "DERIVED_FROM"
RELATION_KINDS = (SUPERSEDES, CORROBORATES, CONFLICTS_WITH, RESOLVES, DERIVED_FROM)

# Only the newer record can declare these, since older records are immutable. The view
# republishes them from both ends.
SYMMETRIC_KINDS = (CONFLICTS_WITH, CORROBORATES)

RELATION_FIELDS = ("kind", "target_record_id")

DEPENDENCY_FIELDS = (
    "manifest_schema_version",
    "manifest_state",
    "manifest_digest",
    "record_ids",
    "effective_record_ids",
    "dependency_manifest_digests",
)
DEPENDENCY_SEALED = "SEALED"

# v2 manifests may depend on sealed v1 manifests, so both schema versions are supported.
DEPENDENCY_SCHEMA_VERSIONS = (1, 2)

COVERING_RECORD_KINDS = (ev.SOURCE_ASSERTION, ev.COVERAGE_REFERENCE)

ERROR_DANGLING_TARGET = "DANGLING_TARGET"
ERROR_MISSING_DEPENDENCY = "MISSING_DEPENDENCY"
ERROR_DEPENDENCY_CYCLE = "DEPENDENCY_CYCLE"
ERROR_SUPERSEDED_DEPENDENCY_TARGET = "SUPERSEDED_DEPENDENCY_TARGET"
DEPENDENCY_ERROR_KINDS = (
    ERROR_DANGLING_TARGET,
    ERROR_DEPENDENCY_CYCLE,
    ERROR_MISSING_DEPENDENCY,
    ERROR_SUPERSEDED_DEPENDENCY_TARGET,
)

VIEW_FIELDS = (
    "active_records",
    "superseded_records",
    "successor_forks",
    "active_conflicts",
    "corroboration_sets",
    "resolved_relations",
    "coverage_map",
    "dependency_errors",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise EffectiveViewError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_record_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise EffectiveViewError(f"{label} is not a record id: {value!r} ({exc})") from exc


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_record_id(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def validate_relation(value: object, label: str = "relation") -> dict:
    """Exact two-field shape. Anything else is a different contract wearing the same name."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(RELATION_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in RELATION_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        block["kind"] in RELATION_KINDS,
        f"{label}.kind must be one of {RELATION_KINDS}, got {block['kind']!r}",
    )
    _require_record_id(block["target_record_id"], f"{label}.target_record_id")
    return block


def _relation_order(relation: dict) -> tuple:
    return (relation["kind"], relation["target_record_id"])


def validate_relations(value: object, *, owner_id: object = None, label: str = "relations") -> list:
    """Sorted by (kind, target_record_id), unique, and never pointing at its own record."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        validate_relation(entry, f"{label}[{index}]")
    keys = [_relation_order(entry) for entry in value]  # type: ignore[arg-type]
    _require(len(set(keys)) == len(keys), f"{label} must not repeat a (kind, target) pair: {value!r}")
    _require(keys == sorted(keys), f"{label} must be sorted by (kind, target_record_id): {value!r}")
    if owner_id is not None:
        for entry in value:  # type: ignore[arg-type]
            _require(
                entry["target_record_id"] != owner_id,
                f"{label} contains a self-relation on {owner_id!r}",
            )
    return value  # type: ignore[return-value]


def validate_dependency_descriptor(value: object, label: str = "dependency") -> dict:
    """A dependency is a sealed manifest reduced to what the view needs from it."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(DEPENDENCY_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in DEPENDENCY_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        type(block["manifest_schema_version"]) is int
        and block["manifest_schema_version"] in DEPENDENCY_SCHEMA_VERSIONS,
        f"{label}.manifest_schema_version must be one of {DEPENDENCY_SCHEMA_VERSIONS}, "
        f"got {block['manifest_schema_version']!r}",
    )
    _require(
        block["manifest_state"] == DEPENDENCY_SEALED,
        f"{label}.manifest_state must be {DEPENDENCY_SEALED}, got {block['manifest_state']!r}",
    )
    _require_record_id(block["manifest_digest"], f"{label}.manifest_digest")
    _require_sorted_unique_ids(block["record_ids"], f"{label}.record_ids")
    _require_sorted_unique_ids(block["effective_record_ids"], f"{label}.effective_record_ids")
    _require_sorted_unique_ids(
        block["dependency_manifest_digests"], f"{label}.dependency_manifest_digests"
    )
    extra = sorted(set(block["effective_record_ids"]) - set(block["record_ids"]))
    _require(
        not extra,
        f"{label}.effective_record_ids must be a subset of record_ids; extra: {', '.join(extra)}",
    )
    return block


def coverage_key(applicability: dict, source_class: str) -> str:
    """Canonical cell key. Two spellings of one applicability must not make two cells."""
    return canonical_bytes({"applicability": applicability, "source_class": source_class}).decode("utf-8")


def _error(kind: str, detail: str, **extra) -> dict:
    entry = {"kind": kind, "detail": detail}
    entry.update(extra)
    return entry


def _resolve_dependencies(descriptors: object) -> tuple[dict, list]:
    """Index by digest and walk the transitive closure, reporting rather than raising."""
    _require(
        isinstance(descriptors, (list, tuple)),
        f"dependency_descriptors must be a list, got {type(descriptors).__name__}",
    )
    catalog: dict[str, dict] = {}
    for index, descriptor in enumerate(descriptors):  # type: ignore[arg-type]
        block = validate_dependency_descriptor(descriptor, f"dependency_descriptors[{index}]")
        digest = block["manifest_digest"]
        _require(
            digest not in catalog,
            f"dependency_descriptors repeats manifest_digest {digest!r}",
        )
        catalog[digest] = block

    errors: list[dict] = []
    visiting: list[str] = []
    reached: dict[str, dict] = {}

    def walk(digest: str) -> None:
        if digest in visiting:
            cycle = visiting[visiting.index(digest):] + [digest]
            errors.append(_error(ERROR_DEPENDENCY_CYCLE, " -> ".join(cycle), digest=digest))
            return
        if digest in reached:
            return
        descriptor = catalog.get(digest)
        if descriptor is None:
            errors.append(
                _error(ERROR_MISSING_DEPENDENCY, f"no descriptor for manifest_digest {digest}", digest=digest)
            )
            return
        reached[digest] = descriptor
        visiting.append(digest)
        for child in descriptor["dependency_manifest_digests"]:
            walk(child)
        visiting.pop()

    for digest in sorted(catalog):
        walk(digest)
    return reached, errors


def _dependency_state(reached: dict) -> tuple[set, set]:
    """One record may sit in several dependencies, but they must agree about its status.

    A union would let one descriptor's 'effective' silently outvote another's 'superseded',
    which would make effective truth depend on which dependency was consulted.
    """
    seen: dict[str, tuple[bool, str]] = {}
    for digest in sorted(reached):
        descriptor = reached[digest]
        effective = set(descriptor["effective_record_ids"])
        for record_id in descriptor["record_ids"]:
            is_effective = record_id in effective
            prior = seen.get(record_id)
            if prior is not None and prior[0] != is_effective:
                first_digest, first_state = prior[1], "effective" if prior[0] else "superseded"
                raise EffectiveViewError(
                    f"dependency record {record_id} is {first_state} in manifest {first_digest} "
                    f"but {'effective' if is_effective else 'superseded'} in manifest {digest}; "
                    "reachable dependencies must agree on effective state"
                )
            seen[record_id] = (is_effective, digest)
    return set(seen), {record_id for record_id, (ok, _) in seen.items() if ok}


def _supersedes_edges(records: dict) -> list[tuple[str, str]]:
    edges = []
    for record_id, record in records.items():
        for relation in record["relations"]:
            if relation["kind"] == SUPERSEDES:
                edges.append((record_id, relation["target_record_id"]))
    return sorted(edges)


def _reject_supersedes_cycles(records: dict, edges: list) -> None:
    successors: dict[str, list] = {}
    for source, target in edges:
        successors.setdefault(source, []).append(target)

    WHITE, GREY, BLACK = 0, 1, 2
    colour = {record_id: WHITE for record_id in records}

    def visit(node: str, path: list) -> None:
        if node not in colour:
            return
        if colour[node] == GREY:
            cycle = path[path.index(node):] + [node]
            raise EffectiveViewError(f"SUPERSEDES cycle: {' -> '.join(cycle)}")
        if colour[node] == BLACK:
            return
        colour[node] = GREY
        path.append(node)
        for target in sorted(successors.get(node, ())):
            visit(target, path)
        path.pop()
        colour[node] = BLACK

    for node in sorted(colour):
        visit(node, [])


def _symmetric_pairs(records: dict, kind: str, active: set) -> list:
    pairs = set()
    for record_id, record in records.items():
        for relation in record["relations"]:
            if relation["kind"] != kind:
                continue
            other = relation["target_record_id"]
            # Symmetric by contract: republish from both ends, declared from one.
            if record_id in active and other in active:
                pairs.add(tuple(sorted((record_id, other))))
    return sorted([list(pair) for pair in pairs])


def _components(pairs: list) -> list:
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for left, right in pairs:
        a, b = find(left), find(right)
        if a != b:
            parent[max(a, b)] = min(a, b)

    groups: dict[str, list] = {}
    for node in sorted(parent):
        groups.setdefault(find(node), []).append(node)
    return sorted([sorted(members) for members in groups.values()])


def _ancestor_reach(edges: list):
    """successor -> every ancestor reachable through the supersedes chain, memoised."""
    direct: dict[str, set] = {}
    for source, target in edges:
        direct.setdefault(source, set()).add(target)
    memo: dict[str, set] = {}

    def reach(node: str) -> set:
        found = memo.get(node)
        if found is not None:
            return found
        memo[node] = set()  # cycles are already refused; this only guards re-entry
        out: set = set()
        for target in direct.get(node, ()):
            out.add(target)
            out |= reach(target)
        memo[node] = out
        return out

    return reach


def _successor_forks(edges: list, active: set) -> list:
    """An ancestor with two active descendants anywhere down the chain.

    Two active records can never be comparable — if one superseded the other the loser
    would not be active — so any two active descendants of one ancestor already fork it.
    """
    reach = _ancestor_reach(edges)
    ancestors = {target for _, target in edges}
    forks = []
    for ancestor in sorted(ancestors):
        descendants = sorted(node for node in active if ancestor in reach(node))
        if len(descendants) > 1:
            forks.append({"ancestor": ancestor, "successors": descendants})
    return sorted(forks, key=lambda entry: (entry["ancestor"], entry["successors"]))


def build_effective_view(records: object, dependency_descriptors: object = ()) -> dict:
    """Deterministic projection of a local corpus plus its sealed dependencies."""
    _require(
        isinstance(records, (list, tuple)),
        f"records must be a list, got {type(records).__name__}",
    )
    local: dict[str, dict] = {}
    for index, record in enumerate(records):  # type: ignore[arg-type]
        try:
            validated = ev.validate_record(record)
        except ev.EvidenceContractError as exc:
            raise EffectiveViewError(f"records[{index}] is not a valid Evidence v2 record: {exc}") from exc
        record_id = validated["record_id"]
        _require(record_id not in local, f"duplicate local record_id: {record_id}")
        validate_relations(validated["relations"], owner_id=record_id, label=f"records[{index}].relations")
        local[record_id] = validated

    reached, dependency_errors = _resolve_dependencies(dependency_descriptors)
    dependency_ids, dependency_effective = _dependency_state(reached)

    collisions = sorted(set(local) & dependency_ids)
    _require(
        not collisions,
        f"local record_id(s) collide with dependency record_id(s): {', '.join(collisions)}",
    )

    known = set(local) | dependency_ids
    for record_id in sorted(local):
        for relation in local[record_id]["relations"]:
            target = relation["target_record_id"]
            if target not in known:
                dependency_errors.append(
                    _error(
                        ERROR_DANGLING_TARGET,
                        f"{record_id} declares {relation['kind']} on unresolvable {target}",
                        source=record_id,
                        target=target,
                    )
                )
            elif (
                relation["kind"] == SUPERSEDES
                and target in dependency_ids
                and target not in dependency_effective
            ):
                dependency_errors.append(
                    _error(
                        ERROR_SUPERSEDED_DEPENDENCY_TARGET,
                        f"{record_id} supersedes {target}, which is already superseded in its "
                        "dependency; a successor must target the effective head",
                        source=record_id,
                        target=target,
                    )
                )

    edges = _supersedes_edges(local)
    _reject_supersedes_cycles(local, edges)

    # A dependency already decided which of its own records are effective; a local edge can
    # supersede one more. active = known - superseded, over local and dependency ids alike.
    superseded = (dependency_ids - dependency_effective) | {target for _, target in edges}
    superseded &= known
    active = known - superseded

    coverage: dict[str, list] = {}
    for record_id in sorted(active & set(local)):
        record = local[record_id]
        if record["record_kind"] not in COVERING_RECORD_KINDS:
            continue
        key = coverage_key(record["applicability"], record["source_class"])
        coverage.setdefault(key, []).append(record_id)

    resolved = sorted(
        (
            {"source": record_id, "target": relation["target_record_id"]}
            for record_id in local
            for relation in local[record_id]["relations"]
            if relation["kind"] == RESOLVES and relation["target_record_id"] in known
        ),
        key=lambda entry: (entry["source"], entry["target"]),
    )

    return {
        "active_records": sorted(active),
        "superseded_records": sorted(superseded),
        "successor_forks": _successor_forks(edges, active),
        "active_conflicts": _symmetric_pairs(local, CONFLICTS_WITH, active),
        "corroboration_sets": _components(_symmetric_pairs(local, CORROBORATES, active)),
        "resolved_relations": resolved,
        "coverage_map": MappingProxyType({key: sorted(ids) for key, ids in sorted(coverage.items())}),
        "dependency_errors": sorted(
            dependency_errors, key=lambda entry: (entry["kind"], entry["detail"])
        ),
    }
