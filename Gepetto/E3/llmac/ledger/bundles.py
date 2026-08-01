# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Gate-Bundle Ingestion"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/bundles.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The pre-ledger evidence adapter: gate bundles to RUN_RECORDED, the reclassification and
#   identity-migration overlays to their classes, every remaining gate file to a registration,
#   and the effective-verdict reconstruction that proves the ledger reproduces the file store.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-bundles-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "E3.Llmac.Evidence", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""These bundles were written before the ledger existed, so the adapter's job is to carry them
across without improving them. Three rules follow from that and shape everything here.

A subject whose descriptor cannot be reconstructed is recorded as absent with a reason. The
bundles carry the subject_id but not the fields it was hashed from, and no composition of what
they do carry reproduces it -- so the partial facts go into the snapshot, where they are
evidence, instead of into a descriptor, where they would be a false identity claim.

Neither overlay supersedes anything. A reclassification reinterprets a run's verdict and an
identity migration adds a reading of its subject; the run itself, its observations and its
device stay current in both cases. `supersedes_event_ref` is reserved for wholesale event
replacement, which no class here performs.

Authority comes from the artifact or not at all. The migration record names no person, so its
events are authorized by the record itself under the `legacy:` scheme rather than by an
operator the file never mentions.

Bundle files are read and never written. The only writes this module performs go to the ledger.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import views
from Gepetto.E3.llmac.ledger import writer
from Gepetto.E3.llmac.manifest import validate_layer
from Gepetto.E3.llmac.validity import RUN_VALIDITY

RECLASSIFICATION_ARTIFACT_KIND = "gate-reclassification"
IDENTITY_MIGRATION_ARTIFACT_KIND = "gate-identity-migration"
IDENTITY_MIGRATION_SCHEMA = "gate-identity-migration@v1"

DESCRIPTOR_ABSENCE_REASON = "NOT_RECONSTRUCTABLE"
# Versioned like the transport importer: a change here is a new authority.
GATE_IMPORTER_AUTHORITY = "importer:llmac-gate-ingest@1"
# evidence.py names this directory only inside LAYOUT_DIRS; it exports no constant.
OUTBOX_DIR_NAME = "outbox"

DEFERRED_MISSING_TARGET = "DEFERRED_MISSING_TARGET"

# The manifest blocks that carry subject-shaped facts. They are evidence, not identity:
# none of them reproduces the subject_id, so they are snapshotted rather than composed.
SNAPSHOT_BLOCKS = (
    "_expected",
    "_launch",
    "confirmed_backend_parser",
    "effective_config_diff",
    "device_state_at_start",
    "request_params",
    "runtime_hints",
)

BUNDLE_STATE_DIRS = ("completed", "aborted")


class BundleIngestError(RuntimeError):
    """A gate artifact could not be read or mapped."""


# ==========================================================================
# Reading
# ==========================================================================


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def gate_ref(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _drop_empty(value):
    """Omit-absent, applied to legacy content: null and empty-string are the same absence.

    The manifests spell 'no value' four ways; the ledger's canonical form admits one.
    """
    if isinstance(value, dict):
        cleaned = {k: _drop_empty(v) for k, v in value.items()}
        return {k: v for k, v in cleaned.items() if v is not None and v != "" and v != {} and v != []}
    if isinstance(value, list):
        items = [_drop_empty(v) for v in value]
        return [v for v in items if v is not None and v != ""]
    return value


@dataclass(frozen=True)
class BundleFacts:
    path: Path
    ref: str
    state_dir: str
    classification: str
    subject_id: str
    legacy_campaign_ref: str
    run_event_id: str
    manifest: dict

    @property
    def run_spec_id(self) -> str:
        value = self.manifest.get("run_spec_id")
        if not isinstance(value, str) or len(value) != 64:
            raise BundleIngestError(
                f"{self.ref}: run_spec_id is missing or not a 64-char digest"
            )
        return value


def scan_bundles(root: Path) -> list[BundleFacts]:
    """Every finalized bundle, via the evidence store's own scan. Read-only."""
    facts = []
    for entry in store.scan(root):
        path = Path(entry["path"])
        parts = path.resolve().relative_to(root.resolve()).parts
        if len(parts) != 4:
            raise BundleIngestError(
                f"unexpected bundle path shape {'/'.join(parts)}; "
                f"expected <state>/<subject>/<campaign>/<run>"
            )
        try:
            manifest = store.read_manifest(path)
        except (OSError, ValueError):
            # A bundle mid-write has no readable manifest yet. That is a classification, not
            # a crash: raising here would take down `reconcile` for a campaign in progress.
            manifest = {}
        facts.append(
            BundleFacts(
                path=path,
                ref=gate_ref(path, root),
                state_dir=entry["state_dir"],
                classification=(
                    store.SCAN_CORRUPT if not manifest and entry["state_dir"] != store.STATE_WORKING
                    else entry["classification"]
                ),
                subject_id=parts[1],
                legacy_campaign_ref=parts[2],
                run_event_id=parts[3],
                manifest=manifest,
            )
        )
    return sorted(facts, key=lambda b: b.ref)


def _in_flight_entry(bundle: BundleFacts) -> InFlightEntry:
    stamps = bundle.manifest.get("timestamps") or {}
    since = next(
        (stamps[k] for k in ("started_at", "queued_at")
         if isinstance(stamps.get(k), str) and stamps[k]),
        None,
    )
    return InFlightEntry(
        ref=bundle.ref,
        subject_id=bundle.subject_id,
        run_event_id=bundle.run_event_id,
        run_state=str(bundle.manifest.get("run_state") or "UNKNOWN"),
        classification=bundle.classification,
        since=since,
    )


def in_flight_bundles(root: Path) -> list[InFlightEntry]:
    """Bundles still being written: on disk, deliberately outside every ingest action."""
    return [
        _in_flight_entry(b) for b in scan_bundles(root)
        if b.state_dir not in BUNDLE_STATE_DIRS
    ]


def format_age(since: str | None) -> str:
    """Wall-clock age of an in-flight bundle, rendered for an operator reading a list."""
    if not since:
        return "unknown"
    try:
        started = datetime.fromisoformat(str(since).replace("Z", "+00:00"))
    except ValueError:
        return "unknown"
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    seconds = int((datetime.now(timezone.utc) - started).total_seconds())
    if seconds < 0:
        return "unknown"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def read_overlay_records(root: Path) -> tuple[list[dict], list[dict]]:
    """The reclassification and identity-migration records, each with its own file facts."""
    out = []
    for directory, kind in (
        (root / store.RECLASSIFICATION_DIR, RECLASSIFICATION_ARTIFACT_KIND),
        (root / store.IDENTITY_MIGRATION_DIR, IDENTITY_MIGRATION_ARTIFACT_KIND),
    ):
        records = []
        if directory.is_dir():
            for path in sorted(directory.glob("*.json")):
                if path.name == store.RECLASSIFICATION_INDEX_NAME:
                    continue
                records.append(
                    {
                        "kind": kind,
                        "path": path,
                        "ref": gate_ref(path, root),
                        "digest": sha256_file(path),
                        "content": json.loads(path.read_text(encoding="utf-8")),
                    }
                )
        out.append(records)
    return out[0], out[1]


# ==========================================================================
# Run events
# ==========================================================================


def _observations(manifest: dict) -> list[dict]:
    metrics = manifest.get("measured_metrics") or {}
    return [
        {"observation_key": key, "value": metrics[key]}
        for key in sorted(metrics)
        if metrics[key] is not None and metrics[key] != ""
    ]


def _run_block(bundle: BundleFacts) -> dict:
    m = bundle.manifest
    stamps = m.get("timestamps") or {}
    block = {
        "run_event_id": bundle.run_event_id,
        "run_spec_id": bundle.run_spec_id,
        "subject_id": bundle.subject_id,
        # The manifest is the authority on what the run was, not the directory it
        # was filed under: an INVALID run parked in aborted/ stays INVALID.
        "run_state": m["run_state"],
        "evidence_bundle_ref": bundle.ref,
        "legacy_campaign_ref": bundle.legacy_campaign_ref,
    }
    validity = m.get("run_validity")
    if isinstance(validity, str) and validity in RUN_VALIDITY:
        block["run_validity"] = validity
    reasons = [r for r in (m.get("invalid_reasons") or []) if r]
    if reasons:
        block["invalid_reasons"] = reasons
    attempt = m.get("attempt")
    if isinstance(attempt, int) and not isinstance(attempt, bool) and attempt >= 1:
        block["attempt"] = attempt
    for column, key in (("started_at", "started_at"), ("completed_at", "ended_at")):
        value = stamps.get(key)
        if isinstance(value, str) and value:
            block[column] = value
    device_id = (m.get("device_state_at_start") or {}).get("device_id")
    if isinstance(device_id, str) and device_id:
        block["device_id"] = device_id
    _carry_manifest_fields(m, block)
    return block


# Carried verbatim, never reinterpreted: the manifest is the authority on all five and the
# ledger is the only place they survive. Null and absent are one fact here, spelled absent,
# because RUN_RECORDED refuses a serialized null.
def _carry_manifest_fields(m: dict, block: dict) -> None:
    run_kind = m.get("run_kind")
    qualification_layer = m.get("qualification_layer")
    validate_layer(run_kind, qualification_layer)
    qualification_id = m.get("qualification_id")
    if run_kind == "PRP" and qualification_id is not None:
        raise BundleIngestError(
            f"PRP runs carry no qualification_id, got {qualification_id!r}"
        )
    for key in ("task_reference", "judged_results"):
        value = m.get(key)
        if value is not None and not isinstance(value, dict):
            raise BundleIngestError(
                f"manifest {key} must be a mapping when present, got {type(value).__name__}"
            )
    for key, value in (
        ("layer", m.get("layer")),
        ("qualification_layer", qualification_layer),
        ("qualification_id", qualification_id),
        ("task_reference", m.get("task_reference")),
        ("judged_results", m.get("judged_results")),
    ):
        if value is not None:
            block[key] = value


def _subject_block(bundle: BundleFacts) -> dict:
    block = {
        "subject_id": bundle.subject_id,
        "descriptor_absence_reason": DESCRIPTOR_ABSENCE_REASON,
    }
    device_id = (bundle.manifest.get("device_state_at_start") or {}).get("device_id")
    if isinstance(device_id, str) and device_id:
        block["device_id"] = device_id
    return block


def _snapshot_block(bundle: BundleFacts) -> dict | None:
    m = bundle.manifest
    snapshot = _drop_empty({name: m.get(name) for name in SNAPSHOT_BLOCKS})
    if not snapshot:
        return None
    block = {"subject_id": bundle.subject_id, "snapshot": snapshot}
    captured = (m.get("device_state_at_start") or {}).get("captured_at")
    if isinstance(captured, str) and captured:
        block["captured_at"] = captured
    return block


def _device_block(bundle: BundleFacts) -> dict | None:
    device_id = (bundle.manifest.get("device_state_at_start") or {}).get("device_id")
    if not isinstance(device_id, str) or not device_id:
        return None
    return {"device_id": device_id}


def build_run_event(bundle: BundleFacts) -> ev.LedgerEvent:
    """A bundle as an event. Identity is the bundle's own run_event_id, so no operation_id."""
    payload = {
        "gate_bundle": {
            "locator": bundle.ref,
            "state_dir": bundle.state_dir,
            "classification": bundle.classification,
            "manifest_schema_version": bundle.manifest.get("manifest_schema_version"),
        },
        "run_event_id": bundle.run_event_id,
        "run": _run_block(bundle),
        "subject": _subject_block(bundle),
    }
    snapshot = _snapshot_block(bundle)
    if snapshot is not None:
        payload["subject_snapshot"] = snapshot
    observations = _observations(bundle.manifest)
    if observations:
        payload["observations"] = observations
    device = _device_block(bundle)
    if device is not None:
        payload["device"] = device
    return ev.build_event(
        event_class=ev.CLASS_RUN_RECORDED,
        authority_ref=f"run-spec:{bundle.run_spec_id}",
        payload=payload,
    )


# ==========================================================================
# Overlay events
# ==========================================================================


def recorded_verdict(manifest: dict) -> dict:
    """The verdict the bundle itself recorded, in the shape the file store reports it."""
    return {
        "run_validity": manifest.get("run_validity") or manifest.get("run_state", ""),
        "invalid_reasons": list(manifest.get("invalid_reasons") or ()),
        "fc": (manifest.get("measured_metrics") or {}).get("fc_verdict"),
    }


def build_reclassification_event(record: dict, target_manifest: dict) -> ev.LedgerEvent:
    """Reinterprets a run's verdict; it does not replace the run.

    `supersedes_event_ref` is reserved for wholesale event replacement, so it is absent here:
    the run, its observations and its device stay current, and only the verdict resolves
    through this overlay.
    """
    content = record["content"]
    target = content["target_run_event_id"]
    payload = {
        "target_run_event_id": target,
        "record_ref": record["ref"],
        "record_digest": record["digest"],
        "recorded_at": content["recorded_at"],
        "recorded_by": content["recorded_by"],
        "superseded_by_run_event_id": content["superseded_by_run_event_id"],
        "overlay": {
            "overlay_kind": ev.OVERLAY_RECLASSIFICATION,
            "target_kind": "RUN",
            "target_ref": target,
            "prior_reading": _drop_empty(recorded_verdict(target_manifest)),
            "new_reading": _drop_empty(dict(content["superseding"])),
            "rationale": content["reason"],
        },
    }
    return ev.build_event(
        event_class=ev.CLASS_RECLASSIFICATION_AUTHORIZED,
        authority_ref=(
            f"legacy:{RECLASSIFICATION_ARTIFACT_KIND}#{record['digest']}"
        ),
        payload=payload,
        operation_id=record["path"].stem,
    )


def _migration_operation_id(migration_id: str, entry: dict) -> str:
    """Stable per entry and inside the frozen operation_id grammar.

    `<migration_id>#<subject_id>` is 129 characters and uses a separator the grammar
    excludes, so the entry's own snapshot_reference stands in for the subject.
    """
    stem = str(entry["snapshot_reference"]).removesuffix(".json")
    return f"{migration_id}:{stem}"


def build_identity_migration_event(record: dict, entry: dict) -> ev.LedgerEvent:
    content = record["content"]
    migration_id = content["migration_id"]
    payload = {
        "record_ref": record["ref"],
        "migration_id": migration_id,
        "schema": content.get("schema", IDENTITY_MIGRATION_SCHEMA),
        "effective_from": _drop_empty(content.get("effective_from") or {}),
        "snapshot_reference": entry["snapshot_reference"],
        "affected_run_event_ids": sorted(entry.get("affected_run_event_ids") or []),
        "overlay": {
            "overlay_kind": ev.OVERLAY_IDENTITY_MIGRATION,
            "target_kind": "SUBJECT",
            "target_ref": entry["old_subject_id"],
            "prior_reading": {
                "identity_rule": content["old_identity_rule"],
                "subject_id": entry["old_subject_id"],
                "campaign_id": entry["old_campaign_id"],
                "served_model_name": entry["old_served_model_name"],
            },
            "new_reading": {
                "identity_rule": content["new_identity_rule"],
                "subject_id": entry["new_subject_id"],
                "campaign_id": entry["new_campaign_id"],
                "served_model_name": entry["new_served_model_name"],
            },
            "rationale": content["reason"],
        },
    }
    return ev.build_event(
        event_class=ev.CLASS_INTERPRETATION_ADDED,
        authority_ref=(
            f"legacy:{IDENTITY_MIGRATION_ARTIFACT_KIND}@v1#{migration_id}"
        ),
        payload=payload,
        operation_id=_migration_operation_id(migration_id, entry),
    )


# ==========================================================================
# Planning
# ==========================================================================


@dataclass(frozen=True)
class CensusEntry:
    ref: str
    file_type: str
    digest: str
    byte_size: int
    disposition: str


@dataclass(frozen=True)
class DeferredEntry:
    target_ref: str
    reason: str
    detail: str


@dataclass(frozen=True)
class InFlightEntry:
    ref: str
    subject_id: str
    run_event_id: str
    run_state: str
    classification: str
    since: str | None


@dataclass
class GatePlan:
    root: Path
    run_events: list[ev.LedgerEvent] = field(default_factory=list)
    overlay_events: list[ev.LedgerEvent] = field(default_factory=list)
    registration_events: list[ev.LedgerEvent] = field(default_factory=list)
    census: list[CensusEntry] = field(default_factory=list)
    deferred: list[DeferredEntry] = field(default_factory=list)
    bundles: list[BundleFacts] = field(default_factory=list)
    in_flight: list[InFlightEntry] = field(default_factory=list)
    overlay_record_count: int = 0

    @property
    def semantic_events(self) -> list[ev.LedgerEvent]:
        return self.run_events + self.overlay_events

    @property
    def all_events(self) -> list[ev.LedgerEvent]:
        return self.semantic_events + self.registration_events


def _file_type(ref: str) -> str:
    name = ref.rsplit("/", 1)[-1]
    if name == store.MANIFEST_NAME:
        return "BUNDLE_MANIFEST"
    if name == store.HASH_INDEX_NAME:
        return "HASH_INDEX"
    if f"/{store.RAW_DIR_NAME}/" in ref:
        return "RAW_EVIDENCE"
    if ref.startswith(f"{store.RECLASSIFICATION_DIR}/"):
        return "RECLASSIFICATION_RECORD"
    if ref.startswith(f"{store.IDENTITY_MIGRATION_DIR}/"):
        return "IDENTITY_MIGRATION_RECORD"
    if ref.startswith(f"{OUTBOX_DIR_NAME}/"):
        return "AUDIT_OUTBOX"
    return "UNCLASSIFIED"


def _registration_event(group: str, entries: list[CensusEntry]) -> ev.LedgerEvent:
    return ev.build_event(
        event_class=ev.CLASS_SOURCE_FACT_INGESTED,
        authority_ref=GATE_IMPORTER_AUTHORITY,
        payload={
            "gate_group": group,
            "source_artifacts": [
                {
                    "artifact_ref": entry.ref,
                    "artifact_kind": "EVIDENCE_BUNDLE",
                    "content_digest": entry.digest,
                    "byte_size": entry.byte_size,
                    "provenance_status": ev.PROVENANCE_SEALED,
                    "evidence_eligible": False,
                    "ingest_disposition": ev.DISPOSITION_REGISTER_ONLY,
                }
                for entry in entries
            ],
        },
    )


def _group_of(ref: str, bundle_refs: list[str]) -> str:
    for bundle_ref in bundle_refs:
        if ref.startswith(bundle_ref + "/"):
            return bundle_ref
    return ref.split("/", 1)[0]


def plan_gate(root: Path) -> GatePlan:
    """Every event and every file, derived from the gate store alone. Writes nothing."""
    root = Path(root)
    if not root.is_dir():
        raise BundleIngestError(f"gate root is not a directory: {root}")

    plan = GatePlan(root=root)
    # A working bundle is still being written; ingesting it would record a run whose
    # finalized re-ingest yields a different event_digest, so it stays out of every action.
    scanned = scan_bundles(root)
    plan.bundles = [b for b in scanned if b.state_dir in BUNDLE_STATE_DIRS]
    plan.in_flight = [
        _in_flight_entry(b) for b in scanned if b.state_dir not in BUNDLE_STATE_DIRS
    ]
    by_run = {b.run_event_id: b for b in plan.bundles}

    digest_of_run: dict[str, str] = {}
    for bundle in plan.bundles:
        event = build_run_event(bundle)
        digest_of_run[bundle.run_event_id] = event.event_digest
        plan.run_events.append(event)

    reclassifications, migrations = read_overlay_records(root)
    plan.overlay_record_count = len(reclassifications) + len(migrations)

    for record in reclassifications:
        target = record["content"]["target_run_event_id"]
        if target not in digest_of_run:
            plan.deferred.append(
                DeferredEntry(
                    target_ref=target,
                    reason=DEFERRED_MISSING_TARGET,
                    detail=f"reclassification {record['ref']} targets a run this gate does not hold",
                )
            )
            continue
        plan.overlay_events.append(
            build_reclassification_event(record, by_run[target].manifest)
        )

    for record in migrations:
        for entry in record["content"].get("subjects", []):
            affected = [
                run for run in (entry.get("affected_run_event_ids") or [])
                if run in digest_of_run
            ]
            if not affected:
                plan.deferred.append(
                    DeferredEntry(
                        target_ref=entry["old_subject_id"],
                        reason=DEFERRED_MISSING_TARGET,
                        detail=(
                            f"identity migration entry {entry['snapshot_reference']} names "
                            f"no run this gate holds"
                        ),
                    )
                )
                continue
            plan.overlay_events.append(build_identity_migration_event(record, entry))

    # --- census: every file, one line, whatever it is ------------------------------
    bundle_refs = [b.ref for b in plan.bundles]
    in_flight_prefixes = tuple(f"{entry.ref}/" for entry in plan.in_flight)
    grouped: dict[str, list[CensusEntry]] = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        ref = gate_ref(path, root)
        if ref.startswith(in_flight_prefixes):
            continue
        entry = CensusEntry(
            ref=ref,
            file_type=_file_type(ref),
            digest=sha256_file(path),
            byte_size=path.stat().st_size,
            disposition=ev.DISPOSITION_REGISTER_ONLY,
        )
        plan.census.append(entry)
        grouped.setdefault(_group_of(ref, bundle_refs), []).append(entry)

    for group in sorted(grouped):
        plan.registration_events.append(_registration_event(group, grouped[group]))
    return plan


# ==========================================================================
# Execution
# ==========================================================================


@dataclass
class GateReport:
    root: Path
    appended: int = 0
    no_ops: int = 0
    bundles: int = 0
    overlay_records: int = 0
    semantic_events: int = 0
    registration_events: int = 0
    deferred: int = 0
    census_files: int = 0
    run_events: int = 0
    reclassification_events: int = 0
    identity_migration_events: int = 0

    @property
    def total(self) -> int:
        return self.appended + self.no_ops


def execute_plan(db_path: str | Path, plan: GatePlan) -> GateReport:
    """Bundles first, then overlays, then registrations: an overlay names a run event."""
    db_path = Path(db_path)
    report = GateReport(
        root=plan.root,
        bundles=len(plan.bundles),
        overlay_records=plan.overlay_record_count,
        semantic_events=len(plan.semantic_events),
        registration_events=len(plan.registration_events),
        deferred=len(plan.deferred),
        census_files=len(plan.census),
        run_events=len(plan.run_events),
        reclassification_events=sum(
            1 for e in plan.overlay_events
            if e.event_class == ev.CLASS_RECLASSIFICATION_AUTHORIZED
        ),
        identity_migration_events=sum(
            1 for e in plan.overlay_events
            if e.event_class == ev.CLASS_INTERPRETATION_ADDED
        ),
    )
    for event in plan.all_events:
        result = writer.append_event(
            db_path,
            event_class=event.event_class,
            authority_ref=event.authority_ref,
            payload=event.payload,
            supersedes_event_ref=event.supersedes_event_ref,
            operation_id=event.operation_id,
        )
        if result.inserted:
            report.appended += 1
        else:
            report.no_ops += 1
    return report


def ingest_bundles(db_path: str | Path, root: str | Path) -> GateReport:
    return execute_plan(db_path, plan_gate(Path(root)))


# ==========================================================================
# Parity: the ledger's reading of a run, in the file store's shape
# ==========================================================================


def capture_effective_verdicts(root: str | Path) -> dict:
    """The current file-store verdict for every bundle, keyed by run_event_id."""
    root = Path(root)
    out = {}
    for bundle in scan_bundles(root):
        out[bundle.run_event_id] = store.effective_verdict(
            root, bundle.path, bundle.run_event_id
        )
    return out


def _overlay_payload(conn, row: dict) -> dict:
    event = views.event_by_digest(conn, row["origin_event_digest"])
    return json.loads(event["payload"])


def effective_verdict_from_ledger(conn, run_event_id: str) -> dict | None:
    """Rebuild the file store's verdict shape from the ledger alone.

    The reclassification's own reading wins where it states one and the run's reading shows
    through everywhere else -- the same precedence `evidence.effective_verdict` applies, read
    from events instead of from files.
    """
    run = views.effective_run(conn, run_event_id)
    if run is None:
        return None
    observations = {
        row["observation_key"]: views.decode_observation(row)
        for row in views.effective_observations(conn, run_event_id)
    }
    recorded = {
        "run_validity": run["run_validity"] or run["run_state"],
        "invalid_reasons": json.loads(run["invalid_reasons"] or "[]"),
        "fc": observations.get("fc_verdict"),
    }
    overlays = views.effective_overlays(
        conn,
        target_kind="RUN",
        target_ref=run_event_id,
        overlay_kind=ev.OVERLAY_RECLASSIFICATION,
    )
    if not overlays:
        return {"superseded": False, "recorded": recorded, "effective": recorded}

    row = overlays[0]
    superseding = dict(json.loads(row["new_reading"]))
    payload = _overlay_payload(conn, row)
    reason = superseding.pop("invalid_reason", None)
    effective = {
        "run_validity": superseding.pop("run_validity", recorded["run_validity"]),
        "invalid_reasons": [reason] if reason else recorded["invalid_reasons"],
        "fc": superseding.pop("fc", recorded["fc"]),
        **superseding,
    }
    return {
        "superseded": True,
        "recorded": recorded,
        "effective": effective,
        "superseded_by_run_event_id": payload["superseded_by_run_event_id"],
        "reason": row["rationale"],
    }


def effective_identity(conn, subject_id: str) -> dict:
    """What this subject_id means now: the latest accepted interpretation, or itself."""
    overlays = views.effective_overlays(
        conn,
        target_kind="SUBJECT",
        target_ref=subject_id,
        overlay_kind=ev.OVERLAY_IDENTITY_MIGRATION,
    )
    if not overlays:
        return {"subject_id": subject_id, "migrated": False}
    reading = json.loads(overlays[0]["new_reading"])
    return {
        "subject_id": reading["subject_id"],
        "migrated": True,
        "superseded_subject_id": subject_id,
        "identity_rule": reading["identity_rule"],
        "served_model_name": reading.get("served_model_name"),
        "campaign_id": reading.get("campaign_id"),
    }


def canonical(value: object) -> str:
    return canonical_bytes(value).decode("utf-8")


def verdict_parity(db_path: str | Path, root: str | Path) -> dict:
    """Per bundle: does the ledger reproduce the file store's verdict byte for byte?"""
    captured = capture_effective_verdicts(root)
    result = {}
    with conn_mod.read_session(Path(db_path)) as conn:
        for run_event_id, expected in sorted(captured.items()):
            actual = effective_verdict_from_ledger(conn, run_event_id)
            result[run_event_id] = {
                "match": actual is not None and canonical(actual) == canonical(expected),
                "expected": expected,
                "actual": actual,
            }
    return result


# ==========================================================================
# Pending set
# ==========================================================================


def pending_bundles(db_path: str | Path, root: Path) -> list[BundleFacts]:
    """Finalized on disk MINUS already in the ledger. Derived, never stored.

    A pending set held as state would be a second truth that could disagree with both sides;
    this is recomputable at any moment from the two things that are already true.
    """
    plan = plan_gate(Path(root))
    with conn_mod.read_session(Path(db_path)) as conn:
        held = {row["event_digest"] for row in views.effective_events(conn)}
        held |= {row["event_digest"] for row in views.superseded_events(conn)}
    return [
        bundle for bundle, event in zip(plan.bundles, plan.run_events)
        if event.event_digest not in held
    ]


def ingest_pending(db_path: str | Path, root: Path) -> GateReport:
    """Ingest exactly what is pending. Re-running is a no-op: identity is the event digest,
    so an already-held bundle produces the same digest and appends nothing."""
    return ingest_bundles(db_path, root)
