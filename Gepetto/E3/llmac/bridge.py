# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Versioned v1/v2 Bridge"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.Llmac.Bridge"
# FilePath: "Gepetto/E3/llmac/bridge.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Version dispatch between harvest schema v1 and Evidence v2. Validates a SEALED v1
#   manifest against its own bytes and records, derives v1 effective heads from the
#   supersedes graph, projects a dependency descriptor, and runs a v2 package through
#   the Effective View and the Manifest v2 seal gate.
# Version: "0.1.0"
# DocID: "3a0f7f39e4bb1d4a1b0a5b6d5d1a2fbd0da3f0f6e3f0f6a2c1a45e6d7f8a9b0c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.EffectiveView", "E3.LlmacContracts.ManifestV2", "E3.Llmac.Harvest", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Pure: bytes and records are handed in, nothing is read, written, moved or normalized.

Version is decided by the record's own `record_schema_version` and by nothing else — not
by file name, directory or content sniffing, so a record missing its version fails rather
than being adopted by the wrong reader.
"""

from __future__ import annotations

import hashlib
import json

from Gepetto.E3.llmac import harvest
from Gepetto.E3.llmac.contracts import effective_view as view
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.identity import IdValidationError, sha256_id, validate_id


class BridgeError(ValueError):
    pass


RECORD_VERSION_FIELD = "record_schema_version"
RECORD_VERSIONS = (harvest.RECORD_SCHEMA_VERSION, ev.RECORD_SCHEMA_VERSION)

V1_MANIFEST_SCHEMA_VERSION = 1
V1_STATE_SEALED = "SEALED"
V1_DIGEST_FIELD = "manifest_digest"
V1_MANIFEST_FIELDS = (
    "manifest_schema_version",
    "candidate",
    "state",
    "entries",
    "sealed_at",
    V1_DIGEST_FIELD,
)
V1_ENTRY_FIELDS = ("seq", "file", "sha256", "record_id", "batch", "appended_at")

# The six fields the Effective View consumes from any sealed manifest, v1 or v2 alike.
DEPENDENCY_FIELDS = view.DEPENDENCY_FIELDS

# Where a record may name another record. Relations are checked by the Effective View;
# these two are not, so the bridge resolves them against the same known-id universe.
REFERENCE_FIELDS = ("covered_by_record_ids", "input_record_ids")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BridgeError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_hash(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise BridgeError(f"{label} is not a 64-char lowercase hex hash: {value!r} ({exc})") from exc


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


# ----------------------------------------------------------------- record dispatch
def record_version(record: object) -> int:
    """The declared version, or a refusal. `True` is not 1 — bool would hash differently."""
    block = _require_mapping(record, "record")
    version = block.get(RECORD_VERSION_FIELD)
    _require(
        type(version) is int and version in RECORD_VERSIONS,
        f"record carries no supported {RECORD_VERSION_FIELD}: {version!r}; "
        f"supported versions are {RECORD_VERSIONS}",
    )
    return version  # type: ignore[return-value]


def validate_versioned_record(record: object) -> dict:
    """Each version keeps its own validator; the bridge only chooses between them."""
    version = record_version(record)
    reader = harvest.validate_record if version == harvest.RECORD_SCHEMA_VERSION else ev.validate_record
    try:
        return reader(record)
    except (harvest.HarvestValidationError, ev.EvidenceContractError) as exc:
        raise BridgeError(f"v{version} record is invalid: {exc}") from exc


# ----------------------------------------------------------------- v1 manifest
def v1_manifest_content(manifest: dict) -> dict:
    """Everything the digest commits to; the digest cannot contain itself."""
    return {key: value for key, value in manifest.items() if key != V1_DIGEST_FIELD}


def compute_v1_manifest_digest(manifest: dict) -> str:
    return sha256_id(v1_manifest_content(manifest))


def _validate_v1_entries(manifest: dict) -> list[dict]:
    entries = manifest["entries"]
    _require(isinstance(entries, list), f"manifest.entries must be a list, got {type(entries).__name__}")
    _require(bool(entries), "a SEALED manifest must carry at least one entry")
    for index, entry in enumerate(entries):
        label = f"manifest.entries[{index}]"
        block = _require_mapping(entry, label)
        _require_exact_fields(block, V1_ENTRY_FIELDS, label)
        _require(
            type(block["seq"]) is int and block["seq"] > 0,
            f"{label}.seq must be a positive int, got {block['seq']!r}",
        )
        for name in ("file", "batch", "appended_at"):
            _require_text(block[name], f"{label}.{name}")
        _require_hash(block["sha256"], f"{label}.sha256")
        _require_hash(block["record_id"], f"{label}.record_id")
    for name in ("seq", "file", "record_id"):
        values = [entry[name] for entry in entries]
        _require(len(set(values)) == len(values), f"manifest.entries must not repeat a {name}")
    return entries


def validate_sealed_v1_manifest(manifest: object, sources: object) -> list[dict]:
    """A sealed manifest is checked against the bytes it claims, not against its own prose.

    `sources` maps file name to the exact bytes on disk; an unlisted source is a breach,
    because a sealed manifest is the complete statement of what the candidate contains.
    """
    block = _require_mapping(manifest, "manifest")
    _require_exact_fields(block, V1_MANIFEST_FIELDS, "manifest")
    _require(
        type(block["manifest_schema_version"]) is int
        and block["manifest_schema_version"] == V1_MANIFEST_SCHEMA_VERSION,
        f"unsupported manifest_schema_version: {block['manifest_schema_version']!r}",
    )
    _require(
        block["state"] == V1_STATE_SEALED,
        f"manifest.state must be {V1_STATE_SEALED}, got {block['state']!r}",
    )
    _require_text(block["candidate"], "manifest.candidate")
    _require_text(block["sealed_at"], "manifest.sealed_at")
    entries = _validate_v1_entries(block)

    stated = _require_hash(block[V1_DIGEST_FIELD], f"manifest.{V1_DIGEST_FIELD}")
    computed = compute_v1_manifest_digest(block)
    _require(
        stated == computed,
        f"manifest.{V1_DIGEST_FIELD} does not reproduce from the manifest content: "
        f"stated {stated!r}, computed {computed!r}",
    )

    supplied = _require_mapping(sources, "sources")
    unlisted = sorted(set(supplied) - {entry["file"] for entry in entries})
    _require(not unlisted, f"source file(s) the manifest does not list: {', '.join(unlisted)}")

    records = []
    for entry in entries:
        name = entry["file"]
        _require(name in supplied, f"manifest lists {name!r}, which was not supplied")
        raw = supplied[name]
        _require(isinstance(raw, bytes), f"sources[{name!r}] must be bytes, got {type(raw).__name__}")
        digest = hashlib.sha256(raw).hexdigest()
        _require(
            digest == entry["sha256"],
            f"{name} does not match its manifest digest: stated {entry['sha256']}, computed {digest}",
        )
        try:
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise BridgeError(f"{name} is not readable as UTF-8 JSON: {exc}") from exc
        _require(
            record_version(document) == harvest.RECORD_SCHEMA_VERSION,
            f"{name} is not a schema-v1 record; a v1 manifest may only list v1 records",
        )
        record = validate_versioned_record(document)
        _require(
            record[harvest.RECORD_ID_FIELD] == entry["record_id"],
            f"{name} carries record_id {record[harvest.RECORD_ID_FIELD]}, "
            f"the manifest lists {entry['record_id']}",
        )
        records.append(record)

    failures = [
        f"{verdict.record_id}: {verdict.reason}"
        for verdict in harvest.validate_corpus(records)
        if not verdict.ok
    ]
    _require(not failures, f"the v1 corpus is not internally valid: {'; '.join(failures)}")
    return records


def _ancestor_reach(edges: list):
    """successor -> every ancestor reachable through the supersedes chain, memoised."""
    ancestors_of: dict[str, list] = {}
    for source, target in edges:
        ancestors_of.setdefault(source, []).append(target)
    memo: dict[str, set] = {}

    def reach(node: str) -> set:
        if node in memo:
            return memo[node]
        memo[node] = set()  # cycles are already refused; this only guards re-entry
        out: set = set()
        for target in ancestors_of.get(node, ()):
            out.add(target)
            out |= reach(target)
        memo[node] = out
        return out

    return reach


def effective_v1_head_ids(records: object) -> list[str]:
    """Heads of the supersedes graph. File order, seq and timestamp decide nothing.

    A fork is refused rather than flattened: the descriptor keeps only ids, so a consumer
    that received two heads of one ancestor could never discover they disagree.
    """
    _require(isinstance(records, (list, tuple)), f"records must be a list, got {type(records).__name__}")
    by_id: dict[str, dict] = {}
    for index, record in enumerate(records):
        block = _require_mapping(record, f"records[{index}]")
        record_id = _require_hash(block.get(harvest.RECORD_ID_FIELD), f"records[{index}].record_id")
        _require(record_id not in by_id, f"duplicate record_id: {record_id}")
        by_id[record_id] = block

    superseded = set()
    edges = []
    for record_id in sorted(by_id):
        seen = [record_id]
        target = by_id[record_id].get("supersedes")
        while target is not None:
            _require(
                target not in seen,
                f"supersedes cycle: {' -> '.join(seen + [target])}",
            )
            _require(target in by_id, f"{seen[-1]} supersedes {target}, which is not in this corpus")
            superseded.add(target)
            edges.append((seen[-1], target))
            seen.append(target)
            target = by_id[target].get("supersedes")

    active = set(by_id) - superseded
    reach = _ancestor_reach(sorted(set(edges)))
    for ancestor in sorted({target for _, target in edges}):
        heads = sorted(node for node in active if ancestor in reach(node))
        _require(
            len(heads) <= 1,
            f"v1 successor fork: {ancestor} has {len(heads)} active descendant head(s): "
            f"{', '.join(heads)}",
        )
    return sorted(active)


def _project_v1_descriptor(manifest: dict, records: object) -> dict:
    """The v1 manifest reduced to what a v2 consumer is allowed to know about it.

    Private on purpose: it trusts the records it is handed, so only the verifying public
    boundary above may call it.
    """
    return {
        "manifest_schema_version": V1_MANIFEST_SCHEMA_VERSION,
        "manifest_state": V1_STATE_SEALED,
        V1_DIGEST_FIELD: manifest[V1_DIGEST_FIELD],
        "record_ids": sorted(record[harvest.RECORD_ID_FIELD] for record in records),
        "effective_record_ids": effective_v1_head_ids(records),
        "dependency_manifest_digests": [],
    }


def v1_dependency_descriptor(manifest: object, sources: object) -> dict:
    """The only way to obtain a v1 descriptor: the seal is verified against the bytes first."""
    records = validate_sealed_v1_manifest(manifest, sources)
    return _project_v1_descriptor(manifest, records)  # type: ignore[arg-type]


# ----------------------------------------------------------------- v2 package
def _declared_closure(manifest: dict, dependencies: object) -> set:
    """Record ids the manifest actually declares, transitively.

    A supplied descriptor the manifest never declared and no declared one reaches must not
    widen the reference universe; a reference into it would otherwise be vouched for by a
    manifest that never took responsibility for it. Digests the catalog cannot serve are
    left to the seal gate, which owns the missing/contradictory-dependency vocabulary.
    """
    catalog: dict[str, object] = {}
    for descriptor in dependencies:  # type: ignore[union-attr]
        if not isinstance(descriptor, dict):
            continue
        try:
            digest = validate_id(descriptor.get(mf.DIGEST_FIELD))
        except IdValidationError:
            continue  # unusable key; it can never satisfy a declared digest
        catalog.setdefault(digest, descriptor)

    known: set = set()
    pending = list(manifest["dependency_manifests"])
    seen: set = set()
    while pending:
        digest = pending.pop()
        if digest in seen:
            continue
        seen.add(digest)
        raw = catalog.get(digest)
        if raw is None:
            continue
        try:
            block = view.validate_dependency_descriptor(raw, f"dependency[{digest}]")
        except view.EffectiveViewError as exc:
            raise BridgeError(str(exc)) from exc
        known |= set(block["record_ids"])
        pending.extend(block["dependency_manifest_digests"])
    return known


def _reject_unresolvable_references(records: list, known: set) -> None:
    for record in records:
        for field in REFERENCE_FIELDS:
            for target in record.get(field, ()):
                _require(
                    target in known,
                    f"{record[ev.RECORD_ID_FIELD]}.{field} names {target}, which is neither a "
                    "local record nor reachable through a declared dependency",
                )


def validate_v2_package(
    manifest: object, records: object, dependencies: object = (), sealed_at: object = None
) -> dict:
    """Runs the real seal gate. A SEALED manifest must re-derive, byte for byte.

    Re-sealing is the check: a stored seal that a fresh gate run cannot reproduce is a
    claim about a corpus that no longer exists.
    """
    block = _require_mapping(manifest, "manifest")
    _require(
        type(block.get("manifest_schema_version")) is int
        and block["manifest_schema_version"] == mf.MANIFEST_SCHEMA_VERSION,
        f"validate_v2_package expects a v2 manifest, got "
        f"{block.get('manifest_schema_version')!r}",
    )
    try:
        block = mf.validate_manifest(block)
    except mf.ManifestContractError as exc:
        raise BridgeError(str(exc)) from exc
    _require(isinstance(records, (list, tuple)), f"records must be a list, got {type(records).__name__}")
    _require(
        isinstance(dependencies, (list, tuple)),
        f"dependencies must be a list, got {type(dependencies).__name__}",
    )

    local = []
    for index, record in enumerate(records):
        _require(
            record_version(record) == ev.RECORD_SCHEMA_VERSION,
            f"records[{index}] is not a v2 record; a v2 manifest may only list v2 records",
        )
        local.append(validate_versioned_record(record))

    known = {record[ev.RECORD_ID_FIELD] for record in local}
    known |= _declared_closure(block, dependencies)
    _reject_unresolvable_references(local, known)

    if block["manifest_state"] == mf.STATE_OPEN:
        return _seal(block, local, dependencies, sealed_at)

    _require(
        sealed_at is None,
        "a SEALED manifest carries its own sealed_at; supplying another one would seal a "
        "different manifest",
    )
    reopened = dict(block)
    reopened["manifest_state"] = mf.STATE_OPEN
    reopened["sealed_at"] = None
    reopened[mf.DIGEST_FIELD] = None
    resealed = _seal(reopened, local, dependencies, block["sealed_at"])
    _require(
        resealed == block,
        f"the SEALED manifest does not re-derive from its own corpus: stated digest "
        f"{block[mf.DIGEST_FIELD]!r}, re-sealed {resealed[mf.DIGEST_FIELD]!r}",
    )
    return resealed


def _seal(open_manifest: dict, records: list, dependencies: object, sealed_at: object) -> dict:
    try:
        return mf.seal_manifest(open_manifest, records, list(dependencies), sealed_at)
    except mf.ManifestContractError as exc:
        raise BridgeError(str(exc)) from exc
