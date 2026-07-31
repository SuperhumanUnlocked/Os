# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ingest Reconciliation"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/reconcile.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Three-way accounting: live tree against inventory and transport manifests, and both
#   against the ledger's registrations. Reports per class with an explicit gap list; a flat
#   total is never the answer.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-reconcile-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""A sum tells you nothing about what is missing, so nothing here reports one. Every file
under the harvest root lands in exactly one class, each class is counted separately, and a
file that reaches no class is a gap with a name.

The three sides are compared pairwise, because each pair catches a different failure: live
against manifest catches a tree that moved, manifest against ledger catches an ingest that
never ran, and stored digest against recomputed digest catches a file that changed under a
seal that still claims to cover it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import ingest as ing

GAP_NOT_REGISTERED = "NOT_REGISTERED"
GAP_MISSING_ON_DISK = "MISSING_ON_DISK"
GAP_DIGEST_MISMATCH = "DIGEST_MISMATCH"
GAP_TREE_EXTRA = "TREE_EXTRA_FILE"
GAP_TREE_MISSING = "TREE_MISSING_FILE"
GAP_TREE_DIGEST = "TREE_DIGEST_MISMATCH"
GAP_INVENTORY_MISSING = "INVENTORY_MISSING"
GAP_MANIFEST_DIGEST = "MANIFEST_DIGEST_UNVERIFIED"

# How many gap instances a report carries per class; the count is always exact.
GAP_SAMPLE = 20

# One ledger, two roots. The reverse sweep -- "registered but no longer on disk" --
# must only ever look at the artifacts its own root put there, or each section would
# report the other's files as missing.
HARVEST_ARTIFACT_KINDS = frozenset(
    {"RECORD", "MANIFEST", "SIDECAR", "INVENTORY_MANIFEST", "RAW_TREE", "RAW_FILE"}
)
GATE_ARTIFACT_KINDS = frozenset({"EVIDENCE_BUNDLE"})


@dataclass(frozen=True)
class Gap:
    kind: str
    artifact_ref: str
    detail: str


@dataclass
class TreeAccount:
    root_ref: str
    file_count: int
    byte_size: int
    aggregate_digest: str
    registered: bool
    inventory_ref: str
    inventory_present: bool


@dataclass
class ReconcileReport:
    root: Path
    records_ingested: int = 0
    records_expected: int = 0
    quarantined: int = 0
    manifests_registered: int = 0
    manifests_expected: int = 0
    standalone_registered: int = 0
    standalone_expected: int = 0
    trees: list[TreeAccount] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    files_seen: int = 0
    files_accounted: int = 0

    @property
    def unaccounted(self) -> int:
        return self.files_seen - self.files_accounted

    @property
    def clean(self) -> bool:
        return not self.gaps and self.unaccounted == 0


def _registered_artifacts(db_path: Path) -> dict[str, dict]:
    """Every artifact the ledger currently holds, by ref. Effective reading only."""
    with conn_mod.read_session(db_path) as conn:
        rows = conn.execute(
            "SELECT artifact_ref, artifact_kind, content_digest, aggregate_digest, "
            "byte_size, file_count, provenance_status, evidence_eligible, "
            "ingest_disposition FROM source_artifacts_effective"
        ).fetchall()
    return {row["artifact_ref"]: dict(row) for row in rows}


def _check(report: ReconcileReport, ref: str, registered: dict, digest: str | None) -> bool:
    """Registered at all, and registered as the bytes that are there now."""
    row = registered.get(ref)
    if row is None:
        report.gaps.append(Gap(GAP_NOT_REGISTERED, ref, "no ledger registration"))
        return False
    stored = row.get("content_digest")
    if digest is not None and stored is not None and stored != digest:
        report.gaps.append(
            Gap(
                GAP_DIGEST_MISMATCH,
                ref,
                f"ledger holds {stored[:12]}, the file now hashes to {digest[:12]}",
            )
        )
        return False
    return True


def reconcile(db_path: str | Path, root: str | Path) -> ReconcileReport:
    """Compare live files, their manifests, and the ledger's registrations."""
    db_path = Path(db_path)
    root = Path(root)
    if not root.is_dir():
        raise ing.HarvestRootError(f"harvest root is not a directory: {root}")

    report = ReconcileReport(root=root)
    registered = _registered_artifacts(db_path)
    on_disk = sorted(p for p in root.rglob("*") if p.is_file())
    report.files_seen = len(on_disk)
    accounted: set[str] = set()

    manifest_paths = ing.discover_manifests(root)
    candidate_dirs = {p.parent for p in manifest_paths}

    # --- transports: manifest, its records, its quarantined neighbours -------------
    for path in manifest_paths:
        manifest = ing.read_manifest(path, root)
        report.manifests_expected += 1
        if not manifest.digest_reproduces:
            report.gaps.append(
                Gap(
                    GAP_MANIFEST_DIGEST,
                    manifest.artifact_ref,
                    "the carried manifest_digest does not reproduce from the manifest body",
                )
            )
        if _check(report, manifest.artifact_ref, registered, manifest.content_digest):
            report.manifests_registered += 1
        accounted.add(manifest.artifact_ref)

        for record in manifest.records:
            report.records_expected += 1
            if _check(report, record.artifact_ref, registered, record.content_digest):
                report.records_ingested += 1
            accounted.add(record.artifact_ref)

        for item in manifest.quarantined:
            if _check(report, item.artifact_ref, registered, item.content_digest):
                report.quarantined += 1
            accounted.add(item.artifact_ref)

    # --- raw trees: live tree against its inventory, inventory against the ledger ---
    tree_dirs, standalone = ing.discover_raw(root, candidate_dirs)
    for directory in tree_dirs:
        tree_ref = ing.artifact_ref(directory, root)
        inventory_file = ing.inventory_path(root, tree_ref)
        live = ing.build_inventory(directory, root)
        live_entries = {e["path"]: e for e in live["files"]}

        if not inventory_file.is_file():
            report.gaps.append(
                Gap(GAP_INVENTORY_MISSING, tree_ref, "no inventory manifest was written")
            )
            stored_digest, stored_entries = None, {}
        else:
            stored = ing.load_json(inventory_file)
            stored_digest = stored.get("aggregate_digest")
            stored_entries = {e["path"]: e for e in stored.get("files", [])}
            accounted.add(ing.artifact_ref(inventory_file, root))
            _check(
                report,
                ing.artifact_ref(inventory_file, root),
                registered,
                None,
            )
            if stored_digest != live["aggregate_digest"]:
                report.gaps.append(
                    Gap(
                        GAP_TREE_DIGEST,
                        tree_ref,
                        f"inventory says {str(stored_digest)[:12]}, the tree now hashes "
                        f"to {live['aggregate_digest'][:12]}",
                    )
                )

        for relative in sorted(set(live_entries) - set(stored_entries)):
            report.gaps.append(
                Gap(GAP_TREE_EXTRA, f"{tree_ref}/{relative}", "on disk, not in the inventory")
            )
        for relative in sorted(set(stored_entries) - set(live_entries)):
            report.gaps.append(
                Gap(GAP_TREE_MISSING, f"{tree_ref}/{relative}", "in the inventory, not on disk")
            )
        for relative in sorted(set(live_entries) & set(stored_entries)):
            if live_entries[relative]["sha256"] != stored_entries[relative]["sha256"]:
                report.gaps.append(
                    Gap(
                        GAP_DIGEST_MISMATCH,
                        f"{tree_ref}/{relative}",
                        "content changed since the inventory was sealed",
                    )
                )

        row = registered.get(tree_ref)
        tree_registered = row is not None
        if not tree_registered:
            report.gaps.append(Gap(GAP_NOT_REGISTERED, tree_ref, "the tree is not registered"))
        elif row.get("aggregate_digest") != live["aggregate_digest"]:
            report.gaps.append(
                Gap(
                    GAP_TREE_DIGEST,
                    tree_ref,
                    f"ledger holds {str(row.get('aggregate_digest'))[:12]}, the tree now "
                    f"hashes to {live['aggregate_digest'][:12]}",
                )
            )
        report.trees.append(
            TreeAccount(
                root_ref=tree_ref,
                file_count=live["file_count"],
                byte_size=live["byte_size"],
                aggregate_digest=live["aggregate_digest"],
                registered=tree_registered,
                inventory_ref=ing.artifact_ref(inventory_file, root),
                inventory_present=inventory_file.is_file(),
            )
        )
        # A tree file is accounted by its inventory entry, not by a row of its own.
        for relative in live_entries:
            accounted.add(f"{tree_ref}/{relative}")

    for path in standalone:
        ref = ing.artifact_ref(path, root)
        report.standalone_expected += 1
        if _check(report, ref, registered, ing.sha256_file(path)):
            report.standalone_registered += 1
        accounted.add(ref)

    # --- anything this root registered but the disk no longer has -------------------
    tree_refs = {tree.root_ref for tree in report.trees}
    for ref in sorted(registered):
        if ref in accounted or ref in tree_refs:
            continue
        if registered[ref].get("artifact_kind") not in HARVEST_ARTIFACT_KINDS:
            continue
        report.gaps.append(Gap(GAP_MISSING_ON_DISK, ref, "registered, but not found on disk"))

    report.files_accounted = sum(
        1 for path in on_disk if ing.artifact_ref(path, root) in accounted
    )
    return report


def render(report: ReconcileReport) -> list[str]:
    """The exit contract, per class. Never a flat sum."""
    lines = [f"harvest root   {report.root}"]
    lines.append(f"{report.records_ingested} sealed records ingested "
                 f"(of {report.records_expected} listed by the manifests)")
    lines.append(f"{report.quarantined} sidecars quarantined + accounted")
    lines.append(f"{report.manifests_registered} manifests registered "
                 f"(of {report.manifests_expected})")
    lines.append(f"{report.standalone_registered} standalone raw files registered "
                 f"(of {report.standalone_expected})")
    for tree in report.trees:
        lines.append(
            f"raw tree {tree.root_ref}: {tree.file_count} files, {tree.byte_size:,} bytes, "
            f"aggregate_digest {tree.aggregate_digest[:16]}..., "
            f"registered {'yes' if tree.registered else 'NO'}, "
            f"inventory {'present' if tree.inventory_present else 'MISSING'}"
        )
    # ASCII only: this renders on a Windows console whose code page is not UTF-8.
    lines.append(f"files seen {report.files_seen} | accounted {report.files_accounted} | "
                 f"unaccounted {report.unaccounted}")
    if report.clean:
        lines.append("ZERO UNACCOUNTED FILES")
        return lines
    lines.append(f"GAPS: {len(report.gaps)}")
    shown = 0
    for gap in report.gaps:
        if shown >= GAP_SAMPLE:
            lines.append(f"   ... and {len(report.gaps) - shown} more")
            break
        lines.append(f"   {gap.kind:26s} {gap.artifact_ref}  ({gap.detail})")
        shown += 1
    return lines


# ==========================================================================
# Gate root
# ==========================================================================
# The gate store answers a different question from the harvest transports, so it gets
# its own section rather than a shared total. Counting axes stay separated: files,
# overlay records, semantic events, registration events and deferred entries measure
# five different things, and adding them would describe none of them.


GAP_BUNDLE_NOT_INGESTED = "BUNDLE_NOT_INGESTED"
GAP_OVERLAY_NOT_INGESTED = "OVERLAY_NOT_INGESTED"


@dataclass
class GateAxes:
    files: int = 0
    files_registered: int = 0
    bundles: int = 0
    bundles_ingested: int = 0
    overlay_records: int = 0
    semantic_events: int = 0
    run_events: int = 0
    reclassification_events: int = 0
    identity_migration_events: int = 0
    registration_events: int = 0
    deferred: int = 0
    in_flight: int = 0


@dataclass
class GateReconcileReport:
    root: Path
    axes: GateAxes = field(default_factory=GateAxes)
    census: list = field(default_factory=list)
    deferred: list = field(default_factory=list)
    in_flight: list = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)

    @property
    def unaccounted(self) -> int:
        return self.axes.files - self.axes.files_registered

    @property
    def clean(self) -> bool:
        return not self.gaps and self.unaccounted == 0


def reconcile_gate(db_path: str | Path, root: str | Path) -> GateReconcileReport:
    """Every gate file against its ledger registration, every bundle against its run event."""
    from Gepetto.E3.llmac.ledger import bundles as bnd
    from Gepetto.E3.llmac.ledger import events as ev
    from Gepetto.E3.llmac.ledger import views

    db_path, root = Path(db_path), Path(root)
    if not root.is_dir():
        raise bnd.BundleIngestError(f"gate root is not a directory: {root}")

    plan = bnd.plan_gate(root)
    report = GateReconcileReport(
        root=root, census=plan.census, deferred=plan.deferred,
        in_flight=plan.in_flight,
    )
    registered = _registered_artifacts(db_path)

    # In-flight is neither unaccounted nor a gap: the files are known, and not yet due.
    report.axes.in_flight = len(plan.in_flight)
    report.axes.files = len(plan.census)
    report.axes.bundles = len(plan.bundles)
    report.axes.overlay_records = plan.overlay_record_count
    report.axes.registration_events = len(plan.registration_events)
    report.axes.deferred = len(plan.deferred)
    report.axes.run_events = len(plan.run_events)
    report.axes.reclassification_events = sum(
        1 for e in plan.overlay_events
        if e.event_class == ev.CLASS_RECLASSIFICATION_AUTHORIZED
    )
    report.axes.identity_migration_events = sum(
        1 for e in plan.overlay_events
        if e.event_class == ev.CLASS_INTERPRETATION_ADDED
    )
    report.axes.semantic_events = len(plan.semantic_events)

    on_disk = {entry.ref for entry in plan.census}
    for entry in plan.census:
        if _check(report, entry.ref, registered, entry.digest):
            report.axes.files_registered += 1
    for ref in sorted(registered):
        if ref in on_disk:
            continue
        if registered[ref].get("artifact_kind") not in GATE_ARTIFACT_KINDS:
            continue
        report.gaps.append(Gap(GAP_MISSING_ON_DISK, ref, "registered, but not found on disk"))

    with conn_mod.read_session(db_path) as conn:
        held = {row["event_digest"] for row in views.effective_events(conn)}
        superseded = {row["event_digest"] for row in views.superseded_events(conn)}
        present = held | superseded
        for bundle, event in zip(plan.bundles, plan.run_events):
            if event.event_digest in present:
                report.axes.bundles_ingested += 1
            else:
                report.gaps.append(
                    Gap(GAP_BUNDLE_NOT_INGESTED, bundle.ref, "no RUN_RECORDED event")
                )
        for event in plan.overlay_events:
            if event.event_digest not in present:
                report.gaps.append(
                    Gap(
                        GAP_OVERLAY_NOT_INGESTED,
                        event.payload["overlay"]["target_ref"],
                        f"no {event.event_class} event",
                    )
                )
    return report


def render_gate(report: GateReconcileReport) -> list[str]:
    """Five axes, never one total."""
    from Gepetto.E3.llmac.ledger import bundles as bnd

    a = report.axes
    lines = [f"gate root      {report.root}"]
    lines.append(f"files          {a.files_registered}/{a.files} registered (census below)")
    lines.append(f"overlay records {a.overlay_records} on disk")
    lines.append(
        f"semantic events {a.semantic_events} = {a.run_events} RUN_RECORDED "
        f"+ {a.reclassification_events} RECLASSIFICATION_AUTHORIZED "
        f"+ {a.identity_migration_events} INTERPRETATION_ADDED"
    )
    lines.append(f"registration events {a.registration_events}")
    lines.append(f"bundles        {a.bundles_ingested}/{a.bundles} ingested")
    lines.append(f"in-flight      {a.in_flight} working, not yet ingestable")
    for item in report.in_flight:
        lines.append(
            f"   {item.run_state:24s} {item.run_event_id[:24]}  "
            f"({item.subject_id[:16]}, age {bnd.format_age(item.since)})"
        )
    lines.append(f"deferred       {a.deferred} entries not applied")
    for item in report.deferred:
        lines.append(f"   {item.reason:24s} {item.target_ref[:24]}  ({item.detail})")
    lines.append(f"census         {len(report.census)} files")
    for entry in report.census:
        lines.append(
            f"   {entry.file_type:26s} {entry.digest[:12]} {entry.byte_size:>9,}  "
            f"{entry.disposition:14s} {entry.ref}"
        )
    if report.clean:
        lines.append("ZERO UNACCOUNTED GATE FILES")
        return lines
    lines.append(f"GAPS: {len(report.gaps)}")
    for gap in report.gaps[:GAP_SAMPLE]:
        lines.append(f"   {gap.kind:26s} {gap.artifact_ref}  ({gap.detail})")
    return lines
