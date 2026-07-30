# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Transport Ingestion"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/ingest.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Harvest-root resolution, the v1 and v2 manifest readers behind one interface, the raw-tree
#   inventory manifest, and the plan/execute split that turns transport files into
#   SOURCE_FACT_INGESTED events. Reads transport files; never modifies one.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-ingest-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""A sealed file is evidence precisely because nobody edited it, so nothing here opens a
transport file for writing. The only files this module creates are inventory manifests, in
their own directory, and it refuses to overwrite one: an inventory that disagrees with its
tree is a reconciliation finding, not something to quietly regenerate.

Planning and execution are separate so `--dry-run` is the same code path minus the append.
A plan is derived from file content alone -- root-relative paths, digests, sizes -- so the
same transport produces the same event digests on any machine, and a second run is a run of
no-ops rather than a second copy of the wave.

Classification is discovered, never hardcoded to today's directory names: a directory holding
a readable manifest is a candidate, anything else is raw, and a raw file that sits beside
candidates rather than inside a tree is registered on its own.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

HARVEST_ROOT_ENV_KEY = "GEPETTO_LLMAC_HARVEST_ROOT"
HARVEST_ROOT_CONFIG_PATH = "paths.llmac_harvest_root"

# Versioned: an importer change is a new authority, so events it wrote stay attributable.
IMPORTER_AUTHORITY = "importer:llmac-ingest@1"

MANIFEST_NAME = "manifest.json"
INVENTORY_DIR_NAME = "_inventory"
INVENTORY_SUFFIX = ".inventory.json"
INVENTORY_SCHEMA_VERSION = 1
TEMP_SUFFIX = ".tmp"

SUPPORTED_MANIFEST_VERSIONS = (1, 2)

KIND_RECORD = "RECORD"
KIND_MANIFEST = "MANIFEST"
KIND_SIDECAR = "SIDECAR"
KIND_INVENTORY = "INVENTORY_MANIFEST"
KIND_RAW_TREE = "RAW_TREE"
KIND_RAW_FILE = "RAW_FILE"


class HarvestRootError(RuntimeError):
    """The harvest root is unresolvable or unusable."""


class IngestError(RuntimeError):
    """A transport could not be read or ingested."""


# ==========================================================================
# Harvest root
# ==========================================================================


def _from_config(config: dict | None) -> str | None:
    if not isinstance(config, dict):
        return None
    value = (config.get("paths") or {}).get("llmac_harvest_root")
    return value if isinstance(value, str) and value.strip() else None


def resolve_harvest_root(config: dict | None = None, env: dict | None = None) -> Path:
    """Config layer first, then the ENV key; absent means a startup error, never a default."""
    env = os.environ if env is None else env

    raw = _from_config(config)
    if raw is None:
        candidate = env.get(HARVEST_ROOT_ENV_KEY)
        raw = candidate if isinstance(candidate, str) and candidate.strip() else None

    if raw is None:
        raise HarvestRootError(
            f"Harvest root is not configured. Set {HARVEST_ROOT_ENV_KEY} to an absolute "
            f"path (or {HARVEST_ROOT_CONFIG_PATH} in the config layer). "
            "The transport area has no default location."
        )

    path = Path(raw)
    if not path.is_absolute():
        raise HarvestRootError(
            f"{HARVEST_ROOT_ENV_KEY} must be an absolute path, got relative: {raw!r}"
        )
    normalized = Path(os.path.normpath(str(path)))
    if any(part == ".." for part in normalized.parts):
        raise HarvestRootError(
            f"{HARVEST_ROOT_ENV_KEY} must not contain traversal segments: {raw!r}"
        )
    return normalized


# ==========================================================================
# File helpers
# ==========================================================================


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_ref(path: Path, root: Path) -> str:
    """Root-relative posix. Absolute paths would make an event digest machine-specific."""
    return path.resolve().relative_to(root.resolve()).as_posix()


def load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise IngestError(f"{path.name} is unreadable: {exc}") from exc
    if not isinstance(value, dict):
        raise IngestError(f"{path.name} must contain a JSON object")
    return value


def compute_manifest_digest(manifest: dict) -> str:
    """The digest a sealed manifest carries: sha256 over its own canonical body.

    The carried value is excluded from the body it covers -- a digest cannot cover itself.
    """
    body = {k: v for k, v in manifest.items() if k != "manifest_digest"}
    return hashlib.sha256(canonical_bytes(body)).hexdigest()


# ==========================================================================
# Manifest model
# ==========================================================================


@dataclass(frozen=True)
class TransportRecord:
    record_id: str
    path: Path
    artifact_ref: str
    content_digest: str
    byte_size: int
    record_schema_version: int


@dataclass(frozen=True)
class QuarantinedFile:
    """In a candidate directory but named by no manifest. Accounted, never evidence."""

    path: Path
    artifact_ref: str
    content_digest: str
    byte_size: int


@dataclass(frozen=True)
class TransportManifest:
    path: Path
    artifact_ref: str
    schema_version: int
    manifest_digest: str
    digest_reproduces: bool
    state: str
    wave: str
    candidate: str
    content_digest: str
    byte_size: int
    records: tuple[TransportRecord, ...]
    quarantined: tuple[QuarantinedFile, ...]
    dependency_digests: tuple[str, ...]


def _quarantine(path: Path, root: Path) -> QuarantinedFile:
    return QuarantinedFile(
        path=path,
        artifact_ref=artifact_ref(path, root),
        content_digest=sha256_file(path),
        byte_size=path.stat().st_size,
    )


def _record(path: Path, root: Path, record: dict, expected_digest: str | None) -> TransportRecord:
    digest = sha256_file(path)
    if expected_digest is not None and digest != expected_digest:
        raise IngestError(
            f"{path.name}: sha256 {digest} does not match the manifest entry "
            f"{expected_digest}; a sealed record was modified"
        )
    record_id = record.get("record_id")
    if not isinstance(record_id, str) or len(record_id) != 64:
        raise IngestError(f"{path.name}: record_id is missing or not a 64-char digest")
    version = record.get("record_schema_version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise IngestError(f"{path.name}: record_schema_version is missing or not an int")
    return TransportRecord(
        record_id=record_id,
        path=path,
        artifact_ref=artifact_ref(path, root),
        content_digest=digest,
        byte_size=path.stat().st_size,
        record_schema_version=version,
    )


def _candidate_json_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.json") if p.name != MANIFEST_NAME)


def _read_v1(path: Path, root: Path, manifest: dict) -> TransportManifest:
    """entries[]: one row per file, carrying that file's own sha256 and record_id."""
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        raise IngestError(f"{path}: a v1 manifest needs a non-empty entries list")
    directory = path.parent
    records, listed = [], set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise IngestError(f"{path}: entries[{index}] must be an object")
        name = entry.get("file")
        if not isinstance(name, str) or not name:
            raise IngestError(f"{path}: entries[{index}] names no file")
        target = directory / name
        if not target.is_file():
            raise IngestError(f"{path}: entries[{index}] names a missing file {name}")
        listed.add(name)
        parsed = load_json(target)
        record = _record(target, root, parsed, entry.get("sha256"))
        if record.record_id != entry.get("record_id"):
            raise IngestError(
                f"{name}: record_id disagrees with the manifest entry; the file and the "
                f"seal describe different records"
            )
        records.append(record)
    quarantined = tuple(
        _quarantine(p, root) for p in _candidate_json_files(directory) if p.name not in listed
    )
    return _assemble(
        path, root, manifest, records, quarantined, dependency_digests=()
    )


def _read_v2(path: Path, root: Path, manifest: dict) -> TransportManifest:
    """record_ids[]: membership by identity, with no per-file hash to check it against."""
    ids = manifest.get("record_ids")
    if not isinstance(ids, list) or not ids:
        raise IngestError(f"{path}: a v2 manifest needs a non-empty record_ids list")
    directory = path.parent
    by_id: dict[str, TransportRecord] = {}
    for target in _candidate_json_files(directory):
        parsed = load_json(target)
        record = _record(target, root, parsed, None)
        if record.record_id in by_id:
            raise IngestError(
                f"{directory.name}: record_id {record.record_id[:12]} appears in two files"
            )
        by_id[record.record_id] = record
    listed = set(ids)
    missing = [r for r in ids if r not in by_id]
    if missing:
        raise IngestError(
            f"{path}: {len(missing)} record_id(s) named by the manifest have no file, "
            f"first {missing[0][:12]}"
        )
    records = [by_id[r] for r in ids]
    quarantined = tuple(
        _quarantine(record.path, root)
        for rid, record in sorted(by_id.items())
        if rid not in listed
    )
    deps = manifest.get("dependency_manifests") or []
    if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
        raise IngestError(f"{path}: dependency_manifests must be a list of digests")
    return _assemble(path, root, manifest, records, quarantined, tuple(deps))


def _assemble(
    path: Path,
    root: Path,
    manifest: dict,
    records: list[TransportRecord],
    quarantined: tuple[QuarantinedFile, ...],
    dependency_digests: tuple[str, ...],
) -> TransportManifest:
    carried = manifest.get("manifest_digest")
    if not isinstance(carried, str) or len(carried) != 64:
        raise IngestError(f"{path}: manifest_digest is missing or not a 64-char digest")
    relative = path.resolve().relative_to(root.resolve()).parts
    return TransportManifest(
        path=path,
        artifact_ref=artifact_ref(path, root),
        schema_version=int(manifest["manifest_schema_version"]),
        manifest_digest=carried,
        digest_reproduces=compute_manifest_digest(manifest) == carried,
        state=str(manifest.get("state") or manifest.get("manifest_state") or "UNKNOWN"),
        wave=relative[0],
        candidate=str(manifest.get("candidate") or path.parent.name),
        content_digest=sha256_file(path),
        byte_size=path.stat().st_size,
        records=tuple(records),
        quarantined=quarantined,
        dependency_digests=dependency_digests,
    )


def read_manifest(path: Path, root: Path) -> TransportManifest:
    """The one reader interface. The manifest's own schema version selects the parser."""
    manifest = load_json(path)
    version = manifest.get("manifest_schema_version")
    if version not in SUPPORTED_MANIFEST_VERSIONS:
        raise IngestError(
            f"{path}: manifest_schema_version {version!r} is not one of "
            f"{SUPPORTED_MANIFEST_VERSIONS}"
        )
    reader = _read_v1 if version == 1 else _read_v2
    return reader(path, root, manifest)


def discover_manifests(root: Path) -> list[Path]:
    """Candidate directories are the ones holding a manifest; our own output is not one."""
    return sorted(
        p
        for p in root.rglob(MANIFEST_NAME)
        if p.is_file() and INVENTORY_DIR_NAME not in p.relative_to(root).parts
    )


# ==========================================================================
# Raw trees
# ==========================================================================


@dataclass(frozen=True)
class InventoryEntry:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class RawTree:
    root_ref: str
    directory: Path
    entries: tuple[InventoryEntry, ...]
    aggregate_digest: str
    manifest_path: Path
    manifest_ref: str

    @property
    def file_count(self) -> int:
        return len(self.entries)

    @property
    def byte_size(self) -> int:
        return sum(entry.size for entry in self.entries)


def build_inventory(directory: Path, root: Path) -> dict:
    """The canonical inventory: normalized relative path, size, sha256, stable path sort.

    Carries no timestamp and no absolute path, so the same tree always yields the same
    aggregate_digest on any machine.
    """
    entries = []
    for path in sorted(
        (p for p in directory.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(directory).as_posix(),
    ):
        entries.append(
            {
                "path": path.relative_to(directory).as_posix(),
                "sha256": sha256_file(path),
                "size": path.stat().st_size,
            }
        )
    body = {
        "inventory_schema_version": INVENTORY_SCHEMA_VERSION,
        "tree": artifact_ref(directory, root),
        "file_count": len(entries),
        "byte_size": sum(e["size"] for e in entries),
        "files": entries,
    }
    return {**body, "aggregate_digest": hashlib.sha256(canonical_bytes(body)).hexdigest()}


def inventory_path(root: Path, tree_ref: str) -> Path:
    return root / INVENTORY_DIR_NAME / f"{tree_ref.replace('/', '__')}{INVENTORY_SUFFIX}"


def write_inventory(root: Path, inventory: dict) -> Path:
    """Write once, atomically. An existing manifest is never rewritten -- a tree that no
    longer matches its inventory is a reconciliation finding, not a regeneration trigger.
    """
    target = inventory_path(root, inventory["tree"])
    if target.exists():
        existing = load_json(target)
        if existing.get("aggregate_digest") != inventory["aggregate_digest"]:
            raise IngestError(
                f"{target.name} already exists with aggregate_digest "
                f"{existing.get('aggregate_digest')}, the tree now hashes to "
                f"{inventory['aggregate_digest']}. The inventory is not rewritten; "
                f"run reconcile to see what moved."
            )
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(target.name + TEMP_SUFFIX)
    staging.write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(staging, target)
    return target


def _tree_root(path: Path, root: Path, candidate_dirs: set[Path]) -> Path | None:
    """The shallowest ancestor of `path` under `root` that holds no candidate directory.

    None means the file sits beside candidate directories rather than inside a tree, and is
    registered on its own.
    """
    relative = path.relative_to(root).parts[:-1]
    for depth in range(1, len(relative) + 1):
        ancestor = root.joinpath(*relative[:depth])
        if not any(c == ancestor or ancestor in c.parents for c in candidate_dirs):
            return ancestor
    return None


def _under_candidate(path: Path, candidate_dirs: set[Path]) -> bool:
    return any(c == path.parent or c in path.parents for c in candidate_dirs)


def discover_raw(root: Path, candidate_dirs: set[Path]) -> tuple[list[Path], list[Path]]:
    """Raw tree roots and the standalone raw files that belong to no tree.

    Our own inventory output is neither: it is registered as part of the tree it describes.
    """
    trees: set[Path] = set()
    standalone: list[Path] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        parts = path.relative_to(root).parts
        if INVENTORY_DIR_NAME in parts or _under_candidate(path, candidate_dirs):
            continue
        tree = _tree_root(path, root, candidate_dirs)
        if tree is None:
            standalone.append(path)
        else:
            trees.add(tree)
    return sorted(trees), standalone


# ==========================================================================
# Planning
# ==========================================================================


@dataclass(frozen=True)
class PlannedEvent:
    kind: str
    label: str
    payload: dict
    dependency_digests: tuple[str, ...] = ()


@dataclass
class IngestPlan:
    root: Path
    events: list[PlannedEvent] = field(default_factory=list)
    manifests: list[TransportManifest] = field(default_factory=list)
    trees: list[RawTree] = field(default_factory=list)
    inventories: dict = field(default_factory=dict)
    record_count: int = 0
    quarantined_count: int = 0
    standalone_count: int = 0


def _artifact(
    ref: str,
    kind: str,
    *,
    provenance: str,
    eligible: bool,
    disposition: str,
    content_digest: str | None = None,
    aggregate_digest: str | None = None,
    byte_size: int | None = None,
    file_count: int | None = None,
    manifest_ref: str | None = None,
) -> dict:
    entry = {
        "artifact_ref": ref,
        "artifact_kind": kind,
        "provenance_status": provenance,
        "evidence_eligible": eligible,
        "ingest_disposition": disposition,
    }
    for key, value in (
        ("content_digest", content_digest),
        ("aggregate_digest", aggregate_digest),
        ("byte_size", byte_size),
        ("file_count", file_count),
        ("manifest_ref", manifest_ref),
    ):
        if value is not None:
            entry[key] = value
    return entry


def plan_ingest(root: Path) -> IngestPlan:
    """Everything that would be appended, derived from file content alone. Writes nothing."""
    root = Path(root)
    if not root.is_dir():
        raise HarvestRootError(f"harvest root is not a directory: {root}")

    plan = IngestPlan(root=root)
    manifest_paths = discover_manifests(root)
    candidate_dirs = {p.parent for p in manifest_paths}

    # v1 before v2: a v2 manifest declares its v1 dependency, and the check that
    # enforces it can only pass if the earlier wave is already in the ledger.
    manifests = sorted(
        (read_manifest(p, root) for p in manifest_paths),
        key=lambda m: (m.schema_version, m.artifact_ref),
    )
    plan.manifests = manifests

    for manifest in manifests:
        plan.events.append(
            PlannedEvent(
                kind=KIND_MANIFEST,
                label=manifest.artifact_ref,
                dependency_digests=manifest.dependency_digests,
                payload={
                    "wave": manifest.wave,
                    "candidate": manifest.candidate,
                    "manifest_schema_version": manifest.schema_version,
                    "manifest_digest": manifest.manifest_digest,
                    "manifest_state": manifest.state,
                    "record_count": len(manifest.records),
                    "dependency_manifests": list(manifest.dependency_digests),
                    "source_artifacts": [
                        _artifact(
                            manifest.artifact_ref,
                            KIND_MANIFEST,
                            provenance=ev.PROVENANCE_SEALED,
                            eligible=False,
                            disposition=ev.DISPOSITION_REGISTER_ONLY,
                            content_digest=manifest.content_digest,
                            aggregate_digest=manifest.manifest_digest,
                            byte_size=manifest.byte_size,
                        )
                    ],
                },
            )
        )
        for record in manifest.records:
            plan.record_count += 1
            plan.events.append(
                PlannedEvent(
                    kind=KIND_RECORD,
                    label=record.artifact_ref,
                    payload={
                        "wave": manifest.wave,
                        "candidate": manifest.candidate,
                        "manifest_digest": manifest.manifest_digest,
                        "record_id": record.record_id,
                        "record_schema_version": record.record_schema_version,
                        "source_artifacts": [
                            _artifact(
                                record.artifact_ref,
                                KIND_RECORD,
                                provenance=ev.PROVENANCE_SEALED,
                                eligible=True,
                                disposition=ev.DISPOSITION_FACT_ACCEPTED,
                                content_digest=record.content_digest,
                                byte_size=record.byte_size,
                                manifest_ref=manifest.manifest_digest,
                            )
                        ],
                    },
                )
            )
        for quarantined in manifest.quarantined:
            plan.quarantined_count += 1
            plan.events.append(
                PlannedEvent(
                    kind=KIND_SIDECAR,
                    label=quarantined.artifact_ref,
                    payload={
                        "wave": manifest.wave,
                        "candidate": manifest.candidate,
                        "manifest_digest": manifest.manifest_digest,
                        "quarantine_reason": "named by no manifest entry",
                        "source_artifacts": [
                            _artifact(
                                quarantined.artifact_ref,
                                KIND_SIDECAR,
                                provenance=ev.PROVENANCE_UNMANIFESTED,
                                eligible=False,
                                disposition=ev.DISPOSITION_REGISTER_ONLY,
                                content_digest=quarantined.content_digest,
                                byte_size=quarantined.byte_size,
                            )
                        ],
                    },
                )
            )

    tree_dirs, standalone = discover_raw(root, candidate_dirs)
    for directory in tree_dirs:
        inventory = build_inventory(directory, root)
        tree_ref = inventory["tree"]
        manifest_file = inventory_path(root, tree_ref)
        # Kept so execution writes the inventory it planned, rather than re-hashing
        # the tree and possibly seeing a different one.
        plan.inventories[tree_ref] = inventory
        plan.trees.append(
            RawTree(
                root_ref=tree_ref,
                directory=directory,
                entries=tuple(
                    InventoryEntry(e["path"], e["size"], e["sha256"]) for e in inventory["files"]
                ),
                aggregate_digest=inventory["aggregate_digest"],
                manifest_path=manifest_file,
                manifest_ref=artifact_ref(manifest_file, root),
            )
        )
    for tree in plan.trees:
        plan.events.append(
            PlannedEvent(
                kind=KIND_RAW_TREE,
                label=tree.root_ref,
                payload={
                    "inventory_schema_version": INVENTORY_SCHEMA_VERSION,
                    "tree": tree.root_ref,
                    "aggregate_digest": tree.aggregate_digest,
                    "source_artifacts": [
                        _artifact(
                            tree.root_ref,
                            KIND_RAW_TREE,
                            provenance=ev.PROVENANCE_RAW_REGISTERED,
                            eligible=False,
                            disposition=ev.DISPOSITION_REGISTER_ONLY,
                            aggregate_digest=tree.aggregate_digest,
                            byte_size=tree.byte_size,
                            file_count=tree.file_count,
                            manifest_ref=tree.manifest_ref,
                        ),
                        _artifact(
                            tree.manifest_ref,
                            KIND_INVENTORY,
                            provenance=ev.PROVENANCE_RAW_REGISTERED,
                            eligible=False,
                            disposition=ev.DISPOSITION_REGISTER_ONLY,
                            aggregate_digest=tree.aggregate_digest,
                        ),
                    ],
                },
            )
        )
    for path in standalone:
        plan.standalone_count += 1
        ref = artifact_ref(path, root)
        plan.events.append(
            PlannedEvent(
                kind=KIND_RAW_FILE,
                label=ref,
                payload={
                    "location": path.parent.relative_to(root).as_posix(),
                    "source_artifacts": [
                        _artifact(
                            ref,
                            KIND_RAW_FILE,
                            provenance=ev.PROVENANCE_RAW_REGISTERED,
                            eligible=False,
                            disposition=ev.DISPOSITION_REGISTER_ONLY,
                            content_digest=sha256_file(path),
                            byte_size=path.stat().st_size,
                        )
                    ],
                },
            )
        )
    return plan


# ==========================================================================
# Execution
# ==========================================================================


@dataclass
class IngestReport:
    root: Path
    appended: int = 0
    no_ops: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    inventories_written: list[str] = field(default_factory=list)
    record_count: int = 0
    quarantined_count: int = 0
    manifest_count: int = 0
    tree_count: int = 0
    standalone_count: int = 0

    @property
    def total(self) -> int:
        return self.appended + self.no_ops


def _manifest_is_ingested(db_path: Path, manifest_digest: str) -> bool:
    with conn_mod.read_session(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM source_artifacts WHERE artifact_kind = ? "
            "AND aggregate_digest = ? LIMIT 1",
            (KIND_MANIFEST, manifest_digest),
        ).fetchone()
    return row is not None


def execute_plan(db_path: str | Path, plan: IngestPlan) -> IngestReport:
    """Append every planned event. One transaction per event; a repeat run is all no-ops."""
    db_path = Path(db_path)
    report = IngestReport(
        root=plan.root,
        record_count=plan.record_count,
        quarantined_count=plan.quarantined_count,
        manifest_count=len(plan.manifests),
        tree_count=len(plan.trees),
        standalone_count=plan.standalone_count,
    )
    for event in plan.events:
        for dependency in event.dependency_digests:
            if not _manifest_is_ingested(db_path, dependency):
                raise IngestError(
                    f"{event.label} depends on manifest {dependency[:12]}, which this "
                    f"ledger does not hold. Ingest the wave it belongs to first."
                )
        if event.kind == KIND_RAW_TREE:
            target = write_inventory(plan.root, plan.inventories[event.payload["tree"]])
            report.inventories_written.append(artifact_ref(target, plan.root))
        result = writer.append_event(
            db_path,
            event_class=ev.CLASS_SOURCE_FACT_INGESTED,
            authority_ref=IMPORTER_AUTHORITY,
            payload=event.payload,
        )
        if result.inserted:
            report.appended += 1
        else:
            report.no_ops += 1
        report.by_kind[event.kind] = report.by_kind.get(event.kind, 0) + 1
    return report


def ingest(db_path: str | Path, root: str | Path) -> IngestReport:
    return execute_plan(db_path, plan_ingest(Path(root)))
