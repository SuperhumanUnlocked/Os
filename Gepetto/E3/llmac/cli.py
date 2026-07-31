"""Operator-facing gate commands (concept §3.8).

One-shot commands only. Run state lives in the evidence store, so resumability across
separate invocations is the design, not a daemon; the read-only validation and assessment
commands touch no store at all.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

from Gepetto.E3.llmac import bridge
from Gepetto.E3.llmac import cutover as evidence_cutover
from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac import harvest
from Gepetto.E3.llmac import identity_migration
from Gepetto.E3.llmac.adapters.file_audit_outbox import FileAuditOutbox
from Gepetto.E3.llmac.adapters.local_device_state import LocalDeviceState
from Gepetto.E3.llmac.adapters.manual_prp_lifecycle import ManualPrpLifecycle
from Gepetto.E3.llmac.adapters import vllm_replay_binding
from Gepetto.E3.llmac.adapters.manual_runtime_evidence import ManualRuntimeEvidence
from Gepetto.E3.llmac.client import LlmacClient
from Gepetto.E3.llmac.campaign import command as campaign_command
from Gepetto.E3.llmac.campaign import artifacts as campaign_artifacts
from Gepetto.E3.llmac.campaign import runner as campaign_runner
from Gepetto.E3.llmac.campaign import specifications as campaign_specifications
from Gepetto.E3.llmac.campaign import window as campaign_window
# The campaign command surface names every contract it can be asked to seal or to read a
# cell's readiness from. Each import is a consumption path, not a re-export.
from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as cell_content
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as campaign_cell
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as campaign_prep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as harvest_prep
from Gepetto.E3.llmac.contracts import harvest_step_v1 as harvest_step
from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as hypothesis_attempt
from Gepetto.E3.llmac.contracts import hypothesis_history_v1 as hypothesis_history
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hypothesis
from Gepetto.E3.llmac.contracts import issue_sweep_v1 as issue_sweep
from Gepetto.E3.llmac.contracts import launch_admission_v1 as launch_admission
from Gepetto.E3.llmac.contracts import window_handoff_v1 as window_handoff
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.driver import LlmacDriver
from Gepetto.E3.llmac.ledger import backup as ledger_backup
from Gepetto.E3.llmac.ledger import bundles as ledger_bundles
from Gepetto.E3.llmac.ledger import projector as ledger_projector
from Gepetto.E3.llmac.ledger import catalog as ledger_catalog
from Gepetto.E3.llmac.ledger import descriptor as ledger_descriptor
from Gepetto.E3.llmac.ledger import events as ev_contract
from Gepetto.E3.llmac.ledger import connection as ledger_connection
from Gepetto.E3.llmac.ledger import ingest as ledger_ingest
from Gepetto.E3.llmac.ledger import integrity as ledger_integrity
from Gepetto.E3.llmac.ledger import reconcile as ledger_reconcile
from Gepetto.E3.llmac.ledger import views as ledger_views
from Gepetto.E3.llmac.render import assembly, projection_adapter
from Gepetto.config.loader import load_config
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_CONFIG = 3
EXIT_FAILED = 4

RESULT_PREFIX = "RESULT"

# Sidecars that share a candidate directory with the records. Matched by name only —
# sniffing content would let a record missing its schema version vanish instead of failing.
NON_RECORD_FILES = ("manifest.json", "path-log-*.json")

# The DbSpec owns the ledger's location; --db overrides for a scratch copy.
_LLMAC_SPEC = DEFAULT_DB_REGISTRY["llmac"]
LEDGER_DB_PATH = _LLMAC_SPEC.db_path
LEDGER_MANIFEST_PATH = _LLMAC_SPEC.manifest_path
LEDGER_BACKUP_ROOT = _LLMAC_SPEC.baseline_path.parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="Gepetto.E3.llmac",
        description="LLMAC assessment and evidence validation commands",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    prepare = subcommands.add_parser("prepare-prp", help="validate a snapshot and open a bundle")
    prepare.add_argument("snapshot", help="path to the subject snapshot JSON")

    attach = subcommands.add_parser("attach-evidence", help="ingest captured runtime evidence")
    attach.add_argument("run_event_id")
    attach.add_argument("init_log", help="path to the captured runtime init log")
    attach.add_argument("device_state", help="path to the captured device-state JSON")

    execute = subcommands.add_parser("execute-prp", help="poll readiness, probe, finalize")
    execute.add_argument("run_event_id")

    abort = subcommands.add_parser("abort", help="abort a run before it reaches RUNNING")
    abort.add_argument("run_event_id")
    abort.add_argument("--reason", default="operator abort")

    status_cmd = subcommands.add_parser(
        "status", help="list known runs and their state (reads the ledger)"
    )
    status_cmd.add_argument("--db", metavar="PATH")

    harvest = subcommands.add_parser(
        "harvest-validate", help="validate harvest records (read-only); a file or a directory"
    )
    harvest.add_argument("path", help="path to a harvest record JSON file or a directory of them")

    versioned = subcommands.add_parser(
        "bridge-validate", help="validate a versioned record or sealed package (read-only)"
    )
    versioned.add_argument("path", help="path to a record JSON file or a manifest directory")
    versioned.add_argument(
        "--dependency",
        action="append",
        default=[],
        metavar="DIR",
        help="directory of a SEALED manifest this package declares a dependency on",
    )

    replay = subcommands.add_parser(
        "assess-replay",
        help="assess a current configuration against a historical VALID run (read-only)",
    )
    replay.add_argument("profile", help="path to the Profile Record v1 JSON")
    replay.add_argument("resolved_launch", help="path to the Resolved Launch Descriptor v1 JSON")
    replay.add_argument("bundle", help="path to the historical run bundle manifest JSON")
    replay.add_argument("binding", help="path to the replay binding JSON")
    replay.add_argument(
        "--evidence-corpus",
        metavar="EVIDENCE_JSON",
        help="path to a JSON array of Evidence v2 records the Profile decisions cite",
    )

    generate = subcommands.add_parser(
        "generate-launch",
        help="render a Profile and Resolved Launch into a RenderedLaunchV1 payload (read-only)",
    )
    generate.add_argument("profile", help="path to the Profile Record v1 JSON")
    generate.add_argument("resolved_launch", help="path to the Resolved Launch Descriptor v1 JSON")
    generate.add_argument(
        "--evidence-corpus",
        metavar="EVIDENCE_JSON",
        help="path to a JSON array of Evidence v2 records the Profile decisions cite",
    )
    generate.add_argument(
        "--out",
        metavar="PAYLOAD_JSON",
        help="write the payload here instead of stdout; the envelope stays on the other stream",
    )

    verify = subcommands.add_parser(
        "verify-launch",
        help="classify drift of a rendered payload against its inputs (read-only)",
    )
    verify.add_argument("artifact", help="path to the RenderedLaunchV1 payload JSON")
    verify.add_argument("profile", help="path to the Profile Record v1 JSON")
    verify.add_argument("resolved_launch", help="path to the Resolved Launch Descriptor v1 JSON")
    verify.add_argument(
        "--evidence-corpus",
        metavar="EVIDENCE_JSON",
        help="path to a JSON array of Evidence v2 records the Profile decisions cite",
    )

    project = subcommands.add_parser(
        "project-launch",
        help="project a rendered payload into a start script and a SCRIPT_READY manifest",
    )
    project.add_argument("artifact", help="path to the RenderedLaunchV1 payload JSON")
    project.add_argument("profile", help="path to the Profile Record v1 JSON")
    project.add_argument("resolved_launch", help="path to the Resolved Launch Descriptor v1 JSON")
    project.add_argument(
        "--evidence-corpus",
        metavar="EVIDENCE_JSON",
        help="path to a JSON array of Evidence v2 records the Profile decisions cite",
    )
    project.add_argument(
        "--out-dir",
        required=True,
        metavar="DIR",
        help="write <container_name>.sh and its projection manifest here",
    )
    project.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing script or manifest instead of refusing",
    )

    ingest = subcommands.add_parser(
        "ingest",
        help="record the harvest transports in the ledger as SOURCE_FACT_INGESTED events",
    )
    ingest.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")
    ingest.add_argument(
        "--harvest-root",
        metavar="DIR",
        help="override the configured harvest root; must be absolute",
    )
    ingest.add_argument(
        "--dry-run",
        action="store_true",
        help="list the events that would be appended and write nothing",
    )

    ingest_bundles = subcommands.add_parser(
        "ingest-bundles",
        help="record the gate bundles and their overlays in the ledger",
    )
    ingest_bundles.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")
    ingest_bundles.add_argument(
        "--gate-root", metavar="DIR", help="override the configured evidence root"
    )
    ingest_bundles.add_argument(
        "--dry-run",
        action="store_true",
        help="list the events that would be appended and write nothing",
    )

    pending = subcommands.add_parser(
        "ingest-pending",
        help="ingest the finalized bundles the ledger does not yet hold; re-running is a no-op",
    )
    pending.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")
    pending.add_argument(
        "--gate-root", metavar="DIR", help="override the configured evidence root"
    )
    pending.add_argument(
        "--dry-run", action="store_true", help="list what is pending and write nothing"
    )

    reconcile = subcommands.add_parser(
        "reconcile",
        help="account every harvest and gate file against its manifest and the ledger",
    )
    reconcile.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")
    reconcile.add_argument(
        "--harvest-root", metavar="DIR", help="override the configured harvest root"
    )
    reconcile.add_argument(
        "--gate-root", metavar="DIR", help="override the configured evidence root"
    )

    campaign = subcommands.add_parser(
        "campaign", help="submit a campaign command and read derived campaign state"
    )
    campaign_commands = campaign.add_subparsers(dest="campaign_command", required=True)

    submit = campaign_commands.add_parser(
        "submit", help="execute one campaign command; replay of a known id returns its outcome"
    )
    submit.add_argument("command_file", help="path to the CampaignCommandV1 JSON")
    submit.add_argument(
        "--record", required=True, metavar="FILE",
        help="the sealed contract record this command carries",
    )
    submit.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")

    open_window = campaign_commands.add_parser(
        "open-window",
        help="open a window: seal the handoff, compute its admission, publish the artifacts",
    )
    open_window.add_argument("command_file", help="path to the OPEN_WINDOW command JSON")
    open_window.add_argument("--handoff", required=True, metavar="FILE",
                             help="the sealed WindowHandoffV1 reading")
    open_window.add_argument("--artifact-root", metavar="DIR",
                             help="override the configured launch artifact root")
    open_window.add_argument("--file", action="append", default=[], metavar="PATH",
                             help="an artifact to publish; repeatable")
    open_window.add_argument("--interim-descriptor", action="store_true",
                             help="the descriptor carries interim authority (refuses a live start)")
    open_window.add_argument("--db", metavar="PATH")

    window = campaign_commands.add_parser(
        "window", help="the handoff reading and the admission paired with it (read-only)"
    )
    window.add_argument("cell_id", help="64-char cell id")
    window.add_argument("--db", metavar="PATH")

    state = campaign_commands.add_parser(
        "state", help="derived cell state: ladder, authorizations, attempts, open commands"
    )
    state.add_argument("cell_id", help="64-char cell id")
    state.add_argument("--db", metavar="PATH")

    catalog = subcommands.add_parser(
        "catalog", help="author, list and resolve catalog entries"
    )
    catalog_commands = catalog.add_subparsers(dest="catalog_command", required=True)

    author = catalog_commands.add_parser(
        "author", help="authorize a catalog entry or result schema"
    )
    author.add_argument("spec", help="path to the authoring spec JSON")
    author.add_argument(
        "--authority",
        required=True,
        metavar="REF",
        help="I9 chain ref (catalog:<entry>@<version>#<digest>) or OPERATOR_INTERIM",
    )
    author.add_argument(
        "--operation-id",
        metavar="ID",
        help="the decision's stable id; generated here when omitted",
    )
    author.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")

    show = catalog_commands.add_parser("show", help="list authored catalog entries")
    show.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")
    show.add_argument(
        "--latest", action="store_true", help="newest version per entry only"
    )

    resolve = catalog_commands.add_parser(
        "resolve", help="resolve a catalog binding ref, refusing if it does not check out"
    )
    resolve.add_argument("binding_ref", help="catalog:<entry_id>/<version>/<frozen digest>")
    resolve.add_argument("--db", metavar="PATH", help="ledger database (default: the E3 ledger)")
    resolve.add_argument(
        "--admit",
        action="append",
        default=[],
        metavar="SCHEME",
        help=(
            "authority scheme this context admits; repeatable. Default admits the catalog "
            "chain only; pass OPERATOR_INTERIM to also admit sentinel-rooted entries"
        ),
    )

    observe = subcommands.add_parser(
        "observe", help="capture and ingest a normalized device observation"
    )
    observe_commands = observe.add_subparsers(dest="observe_command", required=True)

    capture = observe_commands.add_parser(
        "capture", help="run the read-only capture over ssh and write the raw bytes"
    )
    capture.add_argument("--host", required=True, metavar="USER@HOST")
    capture.add_argument("--device-id", required=True, metavar="ID")
    capture.add_argument(
        "--raw-dir", metavar="DIR", help="where the raw outputs go (default: under the harvest root)"
    )
    capture.add_argument(
        "--observation", metavar="FILE", help="where the normalized observation goes"
    )

    observe_ingest = observe_commands.add_parser(
        "ingest", help="record a normalized observation as an accepted source fact"
    )
    observe_ingest.add_argument("observation", help="path to device-observation.json")
    observe_ingest.add_argument("--db", metavar="PATH")

    descriptor = subcommands.add_parser(
        "descriptor", help="derive, authorize and gate-check a device descriptor"
    )
    descriptor_commands = descriptor.add_subparsers(dest="descriptor_command", required=True)

    derive = descriptor_commands.add_parser(
        "derive", help="emit a descriptor DRAFT for operator review; authorizes nothing"
    )
    derive.add_argument(
        "--from-observation", required=True, metavar="REF",
        help="observation file path, or its 64-hex observation_digest in this ledger",
    )
    derive.add_argument("--id", required=True, metavar="ID", help="device_descriptor_id")
    derive.add_argument("--entry-version", default="v1", metavar="VERSION")
    derive.add_argument("--out", metavar="FILE", help="write the draft here")
    derive.add_argument("--db", metavar="PATH")

    authorize = descriptor_commands.add_parser(
        "authorize", help="the operator step: authorize a reviewed descriptor"
    )
    authorize.add_argument("descriptor", help="path to the reviewed descriptor JSON")
    authorize.add_argument("--operation-id", required=True, metavar="ID")
    authorize.add_argument("--authority", default="OPERATOR_INTERIM", metavar="REF")
    authorize.add_argument("--db", metavar="PATH")

    gate = descriptor_commands.add_parser(
        "gate", help="compare an authorized descriptor against a bound observation"
    )
    gate.add_argument("--descriptor", required=True, metavar="REF", help="catalog binding ref")
    gate.add_argument(
        "--observation", required=True, metavar="REF",
        help="observation file path, or its 64-hex observation_digest in this ledger",
    )
    gate.add_argument("--db", metavar="PATH")

    export = subcommands.add_parser(
        "export", help="publish a verified snapshot export and move the watermark"
    )
    export.add_argument("--db", metavar="PATH")
    export.add_argument("--out", metavar="DIR", help="backup root (default: the DbSpec's)")

    # `status` belongs to the PRP lifecycle; the ledger's own status gets its own name
    # rather than displacing a command operators already use.
    status = subcommands.add_parser(
        "ledger-status", help="ledger head, watermark and unexported count"
    )
    status.add_argument("--db", metavar="PATH")
    status.add_argument("--out", metavar="DIR", help="backup root (default: the DbSpec's)")
    status.add_argument(
        "--strict",
        action="store_true",
        help="exit non-zero while any event sits beyond the watermark",
    )

    verify = subcommands.add_parser(
        "verify", help="run the six ledger-integrity checks against a ledger file"
    )
    verify.add_argument("--db", metavar="PATH")

    restore = subcommands.add_parser(
        "restore", help="replace a ledger file wholesale after fail-closed verification"
    )
    restore.add_argument("candidate", help="the ledger file to restore from")
    restore.add_argument("--into", required=True, metavar="PATH", help="target ledger file")

    cut = subcommands.add_parser(
        "evidence-root-cutover",
        help="rename the evidence root and switch the config key, reversibly",
    )
    cut.add_argument(
        "--execute", action="store_true", help="perform it; without this it is a dry run"
    )
    cut.add_argument("--target-name", default=evidence_cutover.TARGET_DIR_NAME, metavar="NAME")
    cut.add_argument("--config", metavar="PATH", help="runtime.local.json to switch")
    cut.add_argument("--source", metavar="DIR", help="override the configured evidence root")
    cut.add_argument("--db", metavar="PATH")
    return parser


def _require_migrated(db: Path, out) -> None:
    """The migration channel is `persistence migrate --db llmac`, and only that.

    A write command that quietly migrated would make schema changes a side effect of
    ingestion; refusing keeps the schema an operator decision with its own gate.
    """
    from Gepetto.persistence.runner import MigrationError, MigrationRunner

    runner = MigrationRunner(db, LEDGER_MANIFEST_PATH.parent / "migrations")
    try:
        pending = runner.pending_migrations()
    except MigrationError as exc:
        raise ledger_ingest.IngestError(f"the ledger migrations are unreadable: {exc}") from exc
    if pending:
        versions = ", ".join(f"{m.version:03d}" for m in pending)
        raise ledger_ingest.IngestError(
            f"{db} is behind: migration(s) {versions} are pending. "
            f"Run `python -m Gepetto.persistence migrate --db llmac` first -- "
            f"this command does not change the schema."
        )


def _ledger_db(args) -> Path:
    return Path(args.db) if getattr(args, "db", None) else LEDGER_DB_PATH


def _harvest_root(args) -> Path:
    """An explicit --harvest-root still goes through the same absolute/no-traversal rules."""
    if getattr(args, "harvest_root", None):
        return ledger_ingest.resolve_harvest_root(
            {"paths": {"llmac_harvest_root": args.harvest_root}}, {}
        )
    return ledger_ingest.resolve_harvest_root(load_config(), None)


def _ingest(args, out) -> int:
    root = _harvest_root(args)
    plan = ledger_ingest.plan_ingest(root)
    print(f"harvest root   {root}", file=out)
    if args.dry_run:
        for event in plan.events:
            print(f"  {event.kind:18s} {event.label}", file=out)
        print(
            f"planned        {len(plan.events)} events "
            f"({plan.record_count} records, {plan.quarantined_count} quarantined, "
            f"{len(plan.manifests)} manifests, {len(plan.trees)} raw trees, "
            f"{plan.standalone_count} standalone)",
            file=out,
        )
        return _result(out, "PLANNED", "-")

    db = _ledger_db(args)
    _require_migrated(db, out)
    report = ledger_ingest.execute_plan(db, plan)
    print(f"ledger         {db}", file=out)
    print(f"records        {report.record_count} sealed records ingested", file=out)
    print(f"quarantined    {report.quarantined_count} sidecars quarantined + accounted", file=out)
    print(f"manifests      {report.manifest_count} registered", file=out)
    for tree in plan.trees:
        print(
            f"raw tree       {tree.root_ref}: {tree.file_count} files, "
            f"{tree.byte_size:,} bytes, aggregate_digest {tree.aggregate_digest[:16]}...",
            file=out,
        )
    print(f"standalone     {report.standalone_count} raw file(s) registered", file=out)
    for written in report.inventories_written:
        print(f"inventory      {written}", file=out)
    print(f"events         {report.appended} appended, {report.no_ops} no-op "
          f"(already recorded), {report.total} total", file=out)
    return _result(out, "INGESTED", "-")


def _gate_root(args):
    if getattr(args, "gate_root", None):
        return store.resolve_root({"paths": {"llmac_evidence_root": args.gate_root}}, {})
    return store.resolve_root(load_config())


def _ingest_bundles(args, out) -> int:
    root = _gate_root(args)
    plan = ledger_bundles.plan_gate(root)
    print(f"gate root      {root}", file=out)
    if args.dry_run:
        for event in plan.semantic_events:
            print(f"  {event.event_class:28s} {event.payload.get('run_event_id') or event.payload['overlay']['target_ref']}", file=out)
        for event in plan.registration_events:
            print(f"  {'REGISTRATION':28s} {event.payload['gate_group']}", file=out)
        print(
            f"planned        {len(plan.all_events)} events "
            f"({len(plan.run_events)} runs, {len(plan.overlay_events)} overlays, "
            f"{len(plan.registration_events)} registrations); "
            f"{len(plan.census)} files, {len(plan.deferred)} deferred",
            file=out,
        )
        return _result(out, "PLANNED", "-")

    db = _ledger_db(args)
    _require_migrated(db, out)
    report = ledger_bundles.execute_plan(db, plan)
    print(f"ledger         {db}", file=out)
    print(f"bundles        {report.bundles} ingested", file=out)
    print(f"overlay records {report.overlay_records} on disk", file=out)
    print(
        f"semantic evts  {report.semantic_events} = {report.run_events} RUN_RECORDED "
        f"+ {report.reclassification_events} RECLASSIFICATION_AUTHORIZED "
        f"+ {report.identity_migration_events} INTERPRETATION_ADDED",
        file=out,
    )
    print(f"registrations  {report.registration_events} events over {report.census_files} files", file=out)
    print(f"deferred       {report.deferred} entries not applied", file=out)
    print(
        f"events         {report.appended} appended, {report.no_ops} no-op "
        f"(already recorded), {report.total} total",
        file=out,
    )
    return _result(out, "INGESTED", "-")


def _catalog_line(entry, out) -> None:
    print(
        f"  {entry.catalog_entry_id}@{entry.entry_version}  {entry.entry_kind:14s} "
        f"frozen {entry.frozen_digest}  authority {entry.authority_scheme}",
        file=out,
    )


def _catalog_author(args, out) -> int:
    spec = ledger_catalog.load_spec(args.spec)
    # Generated at the top of the stack so a retry reuses it; never inside the ledger.
    operation_id = args.operation_id or f"catalog-{uuid.uuid7()}"
    db = _ledger_db(args)
    _require_migrated(db, out)
    result = ledger_catalog.author_entry(
        db,
        catalog_entry_id=spec["catalog_entry_id"],
        entry_version=spec["entry_version"],
        entry_kind=spec["entry_kind"],
        body=spec["body"],
        authority_ref=args.authority,
        operation_id=operation_id,
    )
    entry = result.entry
    print(f"entry          {entry.catalog_entry_id}@{entry.entry_version}", file=out)
    print(f"kind           {entry.entry_kind}", file=out)
    print(f"body_digest    {entry.body_digest}", file=out)
    print(f"frozen_digest  {entry.frozen_digest}", file=out)
    print(f"authority      {entry.authority_ref}", file=out)
    print(f"operation_id   {entry.operation_id}", file=out)
    print(f"binding_ref    {entry.binding_ref}", file=out)
    return _result(out, "AUTHORED" if result.authored else "ALREADY_AUTHORED", "-")


def _catalog_show(args, out) -> int:
    with ledger_connection.read_session(_ledger_db(args)) as conn:
        entries = ledger_catalog.list_entries(conn, latest_only=args.latest)
    print(f"catalog        {len(entries)} entr{'y' if len(entries) == 1 else 'ies'}", file=out)
    for entry in entries:
        _catalog_line(entry, out)
    return _result(out, "LISTED", "-")


def _catalog_resolve(args, out) -> int:
    admissible = tuple(args.admit) or ledger_catalog.DEFAULT_ADMISSIBLE_SCHEMES
    try:
        with ledger_connection.read_session(_ledger_db(args)) as conn:
            entry = ledger_catalog.resolve_binding(
                conn, args.binding_ref, admissible_schemes=admissible
            )
    except ledger_catalog.CatalogError as exc:
        print(f"REFUSED {exc.code}", file=out)
        print(f"  {exc}", file=out)
        _result(out, exc.code, "-")
        return EXIT_FAILED
    print(f"resolved       {entry.catalog_entry_id}@{entry.entry_version}", file=out)
    print(f"kind           {entry.entry_kind}", file=out)
    print(f"frozen_digest  {entry.frozen_digest}", file=out)
    print(f"authority      {entry.authority_ref}", file=out)
    print(f"ledger_seq     {entry.ledger_seq}", file=out)
    return _result(out, "RESOLVED", "-")


def _campaign_submit(args, out) -> int:
    command = campaign_command.validate_command(_read_json(args.command_file, "command"))
    record = _read_json(args.record, "record")
    try:
        outcome = campaign_runner.submit(_ledger_db(args), command, record=record)
    except (campaign_runner.RunnerError, campaign_command.CampaignCommandError,
            ledger_projector.ProjectorError) as exc:
        code = getattr(exc, "code", None) or "INVALID"
        print(f"REFUSED {code}", file=out)
        print(f"  {exc}", file=out)
        _result(out, code, command[campaign_command.COMMAND_ID_FIELD])
        return EXIT_FAILED
    print(f"command        {outcome.command_id}", file=out)
    print(f"type           {command['command_type']}", file=out)
    print(f"outcome        {outcome.outcome}"
          f"{' (replayed)' if outcome.replayed else ''}", file=out)
    if outcome.refusal_reason:
        print(f"refusal        {outcome.refusal_reason}", file=out)
    for digest in outcome.produced:
        print(f"produced       {digest}", file=out)
    return _result(out, outcome.outcome, outcome.command_id)


def _campaign_state(args, out) -> int:
    db = _ledger_db(args)
    _require_migrated(db, out)
    with ledger_connection.read_session(db) as conn:
        state = campaign_runner.derive_cell_state(conn, args.cell_id)
        pending = campaign_runner.open_commands(conn)
    print(f"cell           {state.cell_id}", file=out)
    print(f"sealed         {state.sealed}"
          f"{'' if state.verdict is None else f' ({state.verdict})'}", file=out)
    print(f"ready verdict  {campaign_cell.CELL_READY} requires "
          f"{harvest_prep.COMPLETION_COMPLETE} harvest completion", file=out)
    print(f"ladder         {campaign_runner.ORDINALS}; next "
          f"{state.next_ordinal if state.next_ordinal is not None else 'CLOSED'}", file=out)
    print(f"hypotheses     {len(state.hypotheses)}", file=out)
    for row in state.hypotheses:
        authorized = row["hypothesis_id"] in {
            a["hypothesis_id"] for a in state.authorizations
        }
        print(f"   ordinal {row['ordinal']}  {row['hypothesis_id'][:16]}  "
              f"{'AUTHORIZED' if authorized else 'proposed'}", file=out)
    print(f"attempts       {len(state.attempts)}", file=out)
    for row in state.attempts:
        print(f"   {row['disposition']:24s} {row['run_event_id']}", file=out)
    print(f"spent ordinals {sorted(state.causal_ordinals()) or 'none'} "
          f"({hypothesis_attempt.CAUSAL_ATTEMPT} only)", file=out)
    print(f"open commands  {len(pending)}", file=out)
    for row in pending:
        print(f"   {row['command_type']:24s} {row['command_id']}", file=out)
    return _result(out, "LISTED", state.cell_id)


def _campaign_open_window(args, out) -> int:
    command = campaign_command.validate_command(_read_json(args.command_file, "command"))
    handoff = _read_json(args.handoff, "handoff")
    root = (
        Path(args.artifact_root) if args.artifact_root
        else campaign_artifacts.resolve_artifact_root(load_config())
    )
    files = {Path(p).name: Path(p).read_bytes() for p in args.file}
    try:
        outcome = campaign_runner.submit(
            _ledger_db(args), command,
            window={
                "handoff": handoff,
                "artifact_root": root,
                "files": files,
                "requested_by_authority_ref": command["authority_ref"],
                "descriptor_authority_is_interim": args.interim_descriptor,
            },
        )
    except (campaign_runner.RunnerError, campaign_window.WindowError,
            campaign_command.CampaignCommandError,
            ledger_projector.ProjectorError) as exc:
        code = getattr(exc, "code", None) or "INVALID"
        print(f"REFUSED {code}", file=out)
        print(f"  {exc}", file=out)
        _result(out, code, command[campaign_command.COMMAND_ID_FIELD])
        return EXIT_FAILED
    if outcome is None:
        print("HALTED  the saga stopped between publish and append", file=out)
        return _result(out, "HALTED", command[campaign_command.COMMAND_ID_FIELD])
    print(f"command        {outcome.command_id}", file=out)
    print(f"artifact root  {root}", file=out)
    print(f"published      {campaign_artifacts.published_path(root, outcome.command_id)}",
          file=out)
    print(f"outcome        {outcome.outcome}"
          f"{' (replayed)' if outcome.replayed else ''}", file=out)
    if outcome.refusal_reason:
        print(f"refusal        {outcome.refusal_reason}", file=out)
    for digest in outcome.produced:
        print(f"produced       {digest}", file=out)
    return _result(out, outcome.outcome, outcome.command_id)


def _campaign_window(args, out) -> int:
    """The handoff readings of a cell and the admission each one carries."""
    db = _ledger_db(args)
    _require_migrated(db, out)
    with ledger_connection.read_session(db) as conn:
        readings = [dict(r) for r in conn.execute(
            "SELECT * FROM campaign_handoffs WHERE cell_id = ? ORDER BY ledger_seq",
            (args.cell_id,),
        )]
        heads = {r["record_digest"] for r in conn.execute(
            "SELECT record_digest FROM campaign_handoff_head WHERE cell_id = ?",
            (args.cell_id,),
        )}
        admissions = {
            r[launch_admission.HANDOFF_REF_FIELD]: dict(r)
            for r in conn.execute(
                "SELECT * FROM campaign_launch_admissions WHERE cell_id = ?",
                (args.cell_id,),
            )
        }
    print(f"cell           {args.cell_id}", file=out)
    print(f"readings       {len(readings)} ({len(heads)} head)", file=out)
    for row in readings:
        mark = "HEAD" if row["record_digest"] in heads else "superseded"
        print(f"   {row['visit']:8s} {row['record_digest'][:16]}  {mark}", file=out)
        pair = admissions.get(row["record_digest"])
        if pair is None:
            print(f"      admission   ABSENT", file=out)
            continue
        print(
            f"      admission   {pair['record_digest'][:16]}  "
            f"artifacts={'yes' if pair['artifact_generation_admissible'] else 'no'}  "
            f"live_start={'yes' if pair['live_start_admissible'] else 'no'}",
            file=out,
        )
        reasons = json.loads(pair["refusal_reasons"] or "[]")
        if reasons:
            print(f"      refusals    {', '.join(reasons)}", file=out)
    print(f"handoff schema {window_handoff.HANDOFF_SCHEMA_VERSION}", file=out)
    return _result(out, "LISTED", args.cell_id)


def _campaign(args, out) -> int:
    return {
        "submit": _campaign_submit,
        "state": _campaign_state,
        "window": _campaign_window,
        "open-window": _campaign_open_window,
    }[args.campaign_command](args, out)


def _read_json(path, label):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} at {path} is not readable JSON: {exc}") from exc


def _catalog(args, out) -> int:
    return {
        "author": _catalog_author,
        "show": _catalog_show,
        "resolve": _catalog_resolve,
    }[args.catalog_command](args, out)


_HEX64_LEN = 64


def _load_observation(args, ref: str) -> dict:
    """A file path or a digest already in the ledger. Both name one observation."""
    if len(ref) == _HEX64_LEN and all(c in "0123456789abcdef" for c in ref):
        with ledger_connection.read_session(_ledger_db(args)) as conn:
            payload = ledger_descriptor.find_accepted_observation(conn, ref)
        if payload is None:
            raise ledger_descriptor.DescriptorError(
                f"no accepted observation {ref[:12]} in this ledger"
            )
        return {
            "observation_schema_version": payload["observation_schema_version"],
            "device_id": payload["device_id"],
            "captured_at": payload["captured_at"],
            "capture_channel": payload["capture_channel"],
            "readings": payload["readings"],
        }
    return json.loads(Path(ref).read_text(encoding="utf-8"))


def _observe_capture(args, out) -> int:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_dir = (
        Path(args.raw_dir)
        if args.raw_dir
        else _harvest_root(args) / ledger_descriptor.RAW_CAPTURE_DIR_NAME / args.device_id / stamp
    )
    observation_path = (
        Path(args.observation)
        if args.observation
        else LEDGER_DB_PATH.parent.parent / "observations" / f"{args.device_id}.{stamp}.observation.json"
    )

    script = ledger_descriptor.capture_script()
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", args.host, script]
    print(f"channel        ssh BatchMode=yes -> {args.host}", file=out)
    print(f"commands       {len(ledger_descriptor.CAPTURE_COMMANDS)} read-only probes", file=out)
    completed = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    if completed.returncode != 0:
        raise ledger_descriptor.DescriptorError(
            f"capture failed on {args.host}: {completed.stderr.strip()[:200]}"
        )

    raw = ledger_descriptor.parse_capture(completed.stdout)
    observation = ledger_descriptor.build_observation(
        device_id=args.device_id,
        captured_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        capture_channel=ledger_descriptor.CAPTURE_CHANNEL_SSH,
        raw=raw,
    )
    written = ledger_descriptor.write_capture(raw_dir, raw)
    ledger_descriptor.write_json(observation_path, observation)
    digest = ledger_descriptor.observation_digest(observation)

    print(f"raw capture    {raw_dir}  ({len(written)} files)", file=out)
    print(f"observation    {observation_path}", file=out)
    print(f"observation_digest {digest}", file=out)
    for axis in ledger_descriptor.PLATFORM_AXES:
        print(f"  {axis:26s} {observation['readings'][axis]}", file=out)
    print("", file=out)
    print("next (step 1, raw registration):  llmac ingest", file=out)
    print(f"next (step 2, observation):       llmac observe ingest {observation_path}", file=out)
    return _result(out, "CAPTURED", "-")


def _observe_ingest(args, out) -> int:
    path = Path(args.observation)
    observation = json.loads(path.read_text(encoding="utf-8"))
    db = _ledger_db(args)
    _require_migrated(db, out)
    try:
        ref = path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        ref = path.name
    result = ledger_descriptor.ingest_observation(
        db,
        observation,
        artifact_ref=ref,
        byte_size=path.stat().st_size,
        content_digest=ledger_descriptor.sha256_file(path),
    )
    digest = ledger_descriptor.observation_digest(observation)
    print(f"device_id      {observation['device_id']}", file=out)
    print(f"observation_digest {digest}", file=out)
    print(f"disposition    FACT_ACCEPTED", file=out)
    print(f"artifact_ref   {ref}", file=out)
    print(
        f"event          {'appended' if result.inserted else 'no-op (already recorded)'} "
        f"at ledger_seq {result.ledger_seq}",
        file=out,
    )
    return _result(out, "INGESTED" if result.inserted else "ALREADY_INGESTED", "-")


def _descriptor_derive(args, out) -> int:
    observation = _load_observation(args, args.from_observation)
    draft = ledger_descriptor.derive_draft(
        observation, device_descriptor_id=args.id, entry_version=args.entry_version
    )
    target = (
        Path(args.out)
        if args.out
        else LEDGER_DB_PATH.parent.parent / "descriptors" / f"{args.id}.{args.entry_version}.draft.json"
    )
    ledger_descriptor.write_json(target, draft)
    print(f"draft          {target}", file=out)
    print(f"derived_from   {draft['derived_from_observation_digest']}", file=out)
    print("authorized     NO - a draft is a proposal; review it, then authorize", file=out)
    print(json.dumps(draft, indent=2, sort_keys=True), file=out)
    print("", file=out)
    print(
        f"operator step: llmac descriptor authorize {target} --operation-id <decision-id>",
        file=out,
    )
    return _result(out, "DRAFTED", "-")


def _descriptor_authorize(args, out) -> int:
    descriptor = json.loads(Path(args.descriptor).read_text(encoding="utf-8"))
    db = _ledger_db(args)
    _require_migrated(db, out)
    result = ledger_descriptor.authorize_descriptor(
        db, descriptor, operation_id=args.operation_id, authority_ref=args.authority
    )
    entry = result.entry
    print(f"descriptor     {entry.catalog_entry_id}@{entry.entry_version}", file=out)
    print(f"entry_kind     {entry.entry_kind}", file=out)
    print(f"frozen_digest  {entry.frozen_digest}", file=out)
    print(f"authority      {entry.authority_ref}", file=out)
    print(f"binding_ref    {entry.binding_ref}", file=out)
    return _result(out, "AUTHORIZED" if result.authored else "ALREADY_AUTHORIZED", "-")


def _descriptor_gate(args, out) -> int:
    observation = _load_observation(args, args.observation)
    with ledger_connection.read_session(_ledger_db(args)) as conn:
        body = ledger_descriptor.load_authorized_descriptor(conn, args.descriptor)
    result = ledger_descriptor.gate_check(body, observation)
    print(f"descriptor     {args.descriptor}", file=out)
    print(f"descriptor_digest  {result.descriptor_digest}", file=out)
    print(f"observation_digest {result.observation_digest}", file=out)
    if result.passed:
        print("gate           PASS - every authorized axis matches the observation", file=out)
        return _result(out, "GATE_PASS", "-")
    print("gate           REFUSED", file=out)
    if result.mismatches:
        print(f"mismatch_axis  DEVICE_DESCRIPTOR", file=out)
        for mismatch in result.mismatches:
            print(
                f"  {mismatch.axis:26s} expected {mismatch.expected!r}, observed {mismatch.observed!r}",
                file=out,
            )
    print(f"reason         {result.refusal}", file=out)
    _result(out, "MANIFEST_MISMATCH", "-")
    return EXIT_FAILED


def _observe(args, out) -> int:
    return {"capture": _observe_capture, "ingest": _observe_ingest}[args.observe_command](args, out)


def _descriptor(args, out) -> int:
    return {
        "derive": _descriptor_derive,
        "authorize": _descriptor_authorize,
        "gate": _descriptor_gate,
    }[args.descriptor_command](args, out)


def _backup_root(args) -> Path:
    return Path(args.out) if getattr(args, "out", None) else LEDGER_BACKUP_ROOT


def _ledger_export(args, out) -> int:
    db = _ledger_db(args)
    _require_migrated(db, out)
    root = _backup_root(args)
    result = ledger_backup.export_snapshot(db, root, manifest_path=LEDGER_MANIFEST_PATH)
    w = result.watermark
    print(f"ledger         {db}", file=out)
    print(f"bundle         {result.bundle_dir}", file=out)
    print(f"baseline       {result.baseline_path}", file=out)
    print(f"pointer        {result.pointer_path}", file=out)
    print(f"exported_through_seq {w.exported_through_seq}", file=out)
    print(f"event_count    {w.event_count}", file=out)
    print(f"head_event_digest    {w.head_event_digest}", file=out)
    print(f"manifest_digest      {w.manifest_digest}", file=out)
    print(f"unexported     {ledger_backup.unexported_count(db, root)}", file=out)
    return _result(out, "EXPORTED", "-")


def _ledger_status(args, out) -> int:
    db = _ledger_db(args)
    root = _backup_root(args)
    with ledger_views.open_ledger(db) as conn:
        head = ledger_views.ledger_head(conn)
    watermark = ledger_backup.read_watermark(root)
    print(f"ledger         {db}", file=out)
    print(f"events         {head.event_count} (head ledger_seq {head.ledger_seq})", file=out)
    if watermark is None:
        print("watermark      none published", file=out)
        unexported = head.event_count
    else:
        print(f"watermark      {watermark.bundle}", file=out)
        print(f"  exported_through_seq {watermark.exported_through_seq}", file=out)
        print(f"  event_count          {watermark.event_count}", file=out)
        print(f"  head_event_digest    {watermark.head_event_digest}", file=out)
        print(f"  manifest_digest      {watermark.manifest_digest}", file=out)
        print(f"  exported_at          {watermark.exported_at}", file=out)
        unexported = ledger_backup.unexported_count(db, root)
    print(f"unexported     {unexported}", file=out)
    if args.strict and unexported:
        print(
            f"REFUSED {unexported} event(s) beyond the watermark; export before closing",
            file=out,
        )
        _result(out, "UNEXPORTED", "-")
        return EXIT_FAILED
    return _result(out, "CLEAN" if not unexported else "UNEXPORTED", "-")


def _ledger_verify(args, out) -> int:
    report = ledger_integrity.verify_ledger(_ledger_db(args))
    for line in ledger_integrity.render(report):
        print(line, file=out)
    if not report.passed:
        _result(out, "INTEGRITY_FAILED", "-")
        return EXIT_FAILED
    return _result(out, "INTEGRITY_PASS", "-")


def _ledger_restore(args, out) -> int:
    result = ledger_backup.restore_ledger(args.candidate, args.into)
    print(f"candidate      {args.candidate}", file=out)
    print(f"target         {result.target}", file=out)
    if result.report is not None:
        for line in ledger_integrity.render(result.report):
            print(f"  {line}", file=out)
    if not result.ok:
        print(f"REFUSED        {result.detail}", file=out)
        _result(out, "RESTORE_REFUSED", "-")
        return EXIT_FAILED
    if result.preserved is not None:
        print(f"preserved      {result.preserved}", file=out)
    print(f"detail         {result.detail}", file=out)
    return _result(out, "RESTORED", "-")


def _default_config_path() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "runtime.local.json"


def _cutover_postflight(args, out):
    """What healthy means after the move: both roots reconcile and the ledger verifies.

    Injected into the procedure rather than run after it, so a failure here rolls the
    rename and the config key back instead of leaving a half-cut system.
    """

    def check(new_root: Path) -> str:
        db = _ledger_db(args)
        harvest = ledger_reconcile.reconcile(db, _harvest_root(args))
        if not harvest.clean:
            raise RuntimeError(f"harvest reconcile reported {len(harvest.gaps)} gap(s)")
        gate = ledger_reconcile.reconcile_gate(db, new_root)
        if not gate.clean:
            raise RuntimeError(f"gate reconcile reported {len(gate.gaps)} gap(s)")
        parity = ledger_bundles.verdict_parity(db, new_root)
        mismatched = [run for run, entry in parity.items() if not entry["match"]]
        if mismatched:
            raise RuntimeError(f"verdict parity failed for {len(mismatched)} bundle(s)")
        return (
            f"harvest {harvest.files_accounted}/{harvest.files_seen} accounted; "
            f"gate {gate.axes.files_registered}/{gate.axes.files} registered; "
            f"parity {len(parity)}/{len(parity)}"
        )

    return check


def _evidence_root_cutover(args, out) -> int:
    source = Path(args.source) if args.source else _gate_root(args)
    config_path = Path(args.config) if args.config else _default_config_path()

    before = evidence_cutover.tree_digest(source)
    print(f"tree before    {before[0]} files, digest {before[1][:24]}", file=out)

    report = evidence_cutover.run_cutover(
        config_path=config_path,
        source=source,
        target_name=args.target_name,
        execute=args.execute,
        postflight=_cutover_postflight(args, out) if args.execute else None,
    )
    for line in evidence_cutover.render(report):
        print(line, file=out)

    settled = report.target if (report.ok and not report.dry_run) else source
    if settled.is_dir():
        after = evidence_cutover.tree_digest(settled)
        print(f"tree after     {after[0]} files, digest {after[1][:24]}", file=out)
        # The retirement removes an empty directory, so the file set is untouched either way.
        print(
            f"contents       {'UNCHANGED' if after == before else 'CHANGED'}",
            file=out,
        )
    if report.rolled_back:
        _result(out, "ROLLBACK", "-")
        return EXIT_FAILED
    if not report.ok:
        _result(out, "ABORTED", "-")
        return EXIT_FAILED
    return _result(out, "DRY_RUN_CLEAN" if report.dry_run else "CUTOVER_COMPLETE", "-")


def _ingest_pending(args, out) -> int:
    """The pending set is derived: finalized on disk minus already in the ledger."""
    root = _gate_root(args)
    db = _ledger_db(args)
    _require_migrated(db, out)
    pending = ledger_bundles.pending_bundles(db, root)
    print(f"gate root      {root}", file=out)
    print(f"pending        {len(pending)} finalized bundle(s) not yet in the ledger", file=out)
    for bundle in pending:
        print(f"   {bundle.state_dir:10s} {bundle.run_event_id}", file=out)
    if args.dry_run:
        return _result(out, "PENDING", "-")
    if not pending:
        return _result(out, "NOTHING_PENDING", "-")
    report = ledger_bundles.ingest_pending(db, root)
    print(f"events         {report.appended} appended, {report.no_ops} no-op "
          f"(already recorded), {report.total} total", file=out)
    return _result(out, "INGESTED", "-")


def _reconcile(args, out) -> int:
    """Both roots, each with its own section: they answer different questions."""
    db = _ledger_db(args)
    harvest = ledger_reconcile.reconcile(db, _harvest_root(args))
    for line in ledger_reconcile.render(harvest):
        print(line, file=out)
    print("", file=out)
    gate = ledger_reconcile.reconcile_gate(db, _gate_root(args))
    for line in ledger_reconcile.render_gate(gate):
        print(line, file=out)
    if not (harvest.clean and gate.clean):
        _result(out, "GAPS", "-")
        return EXIT_FAILED
    return _result(out, "RECONCILED", "-")


def build_driver(root: Path, runtime_family: str = "vllm") -> LlmacDriver:
    provider = ManualRuntimeEvidence(runtime_family, "operator capture", LocalDeviceState())
    lifecycle = ManualPrpLifecycle(root, provider)
    return LlmacDriver(root=root, lifecycle=lifecycle, client=LlmacClient(), audit=FileAuditOutbox(root))


def resolve_root(config=None, env=None) -> Path:
    # Standalone CLI: no launcher injects ENV, so read the config layer ourselves.
    # load_config folds GEPETTO_LLMAC_EVIDENCE_ROOT (highest) onto paths.llmac_evidence_root,
    # which store.resolve_root reads first — ENV override without a second read.
    if config is None:
        config = load_config()
    return store.ensure_layout(store.resolve_root(config, env))


def main(argv=None, driver_factory=build_driver, stdout=None) -> int:
    out = stdout or sys.stdout
    parser = build_parser()
    args = parser.parse_args(argv)

    # Ahead of resolve_root: validation reads a caller-named path and must not create the
    # evidence layout, nor fail because no evidence root is configured.
    if args.command == "harvest-validate":
        try:
            return _harvest_validate(args, out)
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_FAILED

    if args.command == "bridge-validate":
        try:
            return _bridge_validate(args, out)
        except bridge.BridgeError as exc:
            print(f"FAILED: {exc}", file=out)
            _result(out, "INVALID", "-")
            return EXIT_FAILED
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_FAILED

    # The ledger commands reach the harvest root and the ledger, never the gate root.
    if args.command in (
        "ingest", "ingest-bundles", "reconcile", "catalog", "observe", "descriptor",
        "export", "ledger-status", "verify", "restore", "evidence-root-cutover",
        "campaign", "ingest-pending",
    ):
        handler = {
            "ingest": _ingest,
            "ingest-bundles": _ingest_bundles,
            "reconcile": _reconcile,
            "catalog": _catalog,
            "observe": _observe,
            "descriptor": _descriptor,
            "campaign": _campaign,
            "ingest-pending": _ingest_pending,
            "export": _ledger_export,
            "ledger-status": _ledger_status,
            "verify": _ledger_verify,
            "restore": _ledger_restore,
            "evidence-root-cutover": _evidence_root_cutover,
        }[args.command]
        try:
            return handler(args, out)
        except (
            ledger_ingest.HarvestRootError,
            store.EvidenceRootError,
            ledger_connection.LedgerConnectionError,
        ) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        except (
            ledger_ingest.IngestError,
            ledger_bundles.BundleIngestError,
            ledger_catalog.CatalogError,
            ledger_descriptor.DescriptorError,
            ledger_backup.BackupError,
            evidence_cutover.CutoverError,
            subprocess.SubprocessError,
            ev_contract.EventContractError,
            OSError,
            ValueError,
        ) as exc:
            print(f"FAILED: {exc}", file=sys.stderr)
            return EXIT_FAILED

    if args.command == "assess-replay":
        try:
            return _assess_replay(args, out)
        except (OSError, ValueError) as exc:
            # A refused replay is a typed contract error, never a RESULT line.
            print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
            return EXIT_FAILED

    # Same placement and the same refusal shape: rendering reads named records and reaches
    # no evidence root, no store and no runtime.
    if args.command in ("generate-launch", "verify-launch", "project-launch"):
        handler = {
            "generate-launch": _generate_launch,
            "verify-launch": _verify_launch,
            "project-launch": _project_launch,
        }[args.command]
        try:
            return handler(args, out)
        except (OSError, ValueError) as exc:
            print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
            return EXIT_FAILED

    try:
        root = resolve_root()
    except store.EvidenceRootError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    try:
        if args.command == "prepare-prp":
            return _prepare(args, driver_factory, root, out)
        if args.command == "attach-evidence":
            return _attach(args, driver_factory, root, out)
        if args.command == "execute-prp":
            return _execute(args, driver_factory, root, out)
        if args.command == "abort":
            return _abort(args, driver_factory, root, out)
        if args.command == "status":
            return _status(args, driver_factory, root, out)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except Exception as exc:  # a defect, not a run outcome
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILED

    parser.error(f"unknown command {args.command!r}")
    return EXIT_USAGE


def _is_non_record(name: str) -> bool:
    return any(fnmatch(name, pattern) for pattern in NON_RECORD_FILES)


def _harvest_record_files(path: Path) -> tuple[list[Path], list[str]]:
    """An explicitly named file is always read; a directory scan is flat and drops sidecars.

    Flat because the records sit directly in the candidate directory: recursing would
    adopt whatever a neighbouring capture tree happens to contain.
    """
    if path.is_file():
        return [path], []
    if path.is_dir():
        found = sorted(entry for entry in path.glob("*.json") if entry.is_file())
        records = [entry for entry in found if not _is_non_record(entry.name)]
        return records, [entry.name for entry in found if _is_non_record(entry.name)]
    raise FileNotFoundError(f"no such file or directory: {path}")


def _load_harvest_records(path: Path) -> tuple[list[tuple[str, object]], list[str]]:
    """A file may carry one record or a list of them; the label keeps the source visible."""
    loaded: list[tuple[str, object]] = []
    candidates, skipped = _harvest_record_files(path)
    for candidate in candidates:
        document = json.loads(candidate.read_text(encoding="utf-8"))
        entries = document if isinstance(document, list) else [document]
        for index, record in enumerate(entries):
            label = candidate.name if len(entries) == 1 else f"{candidate.name}[{index}]"
            loaded.append((label, record))
    return loaded, skipped


def _harvest_validate(args, out) -> int:
    """Read-only: it validates, it never writes or moves records."""
    loaded, skipped = _load_harvest_records(Path(args.path))
    if skipped:
        print(f"skipped {len(skipped)} non-record file(s): {', '.join(skipped)}", file=out)
    if not loaded:
        print("no harvest records found", file=out)
        return _result(out, "EMPTY", "-")

    verdicts = harvest.validate_corpus(record for _, record in loaded)
    for (label, _), verdict in zip(loaded, verdicts):
        outcome = "PASS" if verdict.ok else f"FAIL {verdict.reason}"
        print(f"{verdict.record_id:<64} {verdict.status:<16} {outcome}  ({label})", file=out)

    failed = sum(1 for verdict in verdicts if not verdict.ok)
    print(f"{len(verdicts)} record(s), {failed} invalid", file=out)
    _result(out, "INVALID" if failed else "VALID", "-")
    return EXIT_FAILED if failed else EXIT_OK


def _record_sources(path: Path) -> dict:
    """The exact bytes on disk, keyed by file name. Nothing is decoded or normalized here."""
    return {
        entry.name: entry.read_bytes()
        for entry in sorted(path.glob("*.json"))
        if entry.is_file() and not _is_non_record(entry.name)
    }


def _read_manifest(path: Path) -> dict:
    manifest = path / "manifest.json"
    if not manifest.is_file():
        raise FileNotFoundError(f"no manifest.json in {path}")
    return json.loads(manifest.read_text(encoding="utf-8"))


def _dependency_descriptor(path: Path) -> dict:
    """A dependency is re-verified against its bytes before it may vouch for anything.

    Only SEALED v1 manifests may be declared here: a v2 dependency would have to be resealed
    against its own dependencies to be trustworthy, and that closure is not built yet.
    """
    manifest = _read_manifest(path)
    version = manifest.get("manifest_schema_version")
    if version != bridge.V1_MANIFEST_SCHEMA_VERSION:
        raise bridge.BridgeError(
            f"--dependency accepts a SEALED v1 manifest only, {path} declares "
            f"manifest_schema_version {version!r}"
        )
    return bridge.v1_dependency_descriptor(manifest, _record_sources(path))


def _bridge_validate(args, out) -> int:
    """Read-only: it validates, it never rewrites, moves or normalizes evidence."""
    path = Path(args.path)
    if path.is_file():
        return _bridge_validate_records(path, out)
    if not path.is_dir():
        raise FileNotFoundError(f"no such file or directory: {path}")

    manifest = _read_manifest(path)
    version = manifest.get("manifest_schema_version")
    if version == bridge.V1_MANIFEST_SCHEMA_VERSION:
        records = bridge.validate_sealed_v1_manifest(manifest, _record_sources(path))
        heads = bridge.effective_v1_head_ids(records)
        print(f"manifest       v1 SEALED {manifest[bridge.V1_DIGEST_FIELD]}", file=out)
        print(f"records        {len(records)} valid, {len(heads)} effective head(s)", file=out)
        return _result(out, "VALID", "-")

    dependencies = [_dependency_descriptor(Path(entry)) for entry in args.dependency]
    records = [json.loads(raw.decode("utf-8")) for _, raw in sorted(_record_sources(path).items())]
    sealed = bridge.validate_v2_package(manifest, records, dependencies)
    print(f"manifest       v2 SEALED {sealed['manifest_digest']}", file=out)
    print(
        f"records        {len(records)} valid, "
        f"{len(dependencies)} dependency manifest(s) resolved",
        file=out,
    )
    print(f"cells          {mf.expected_cell_count(sealed)} declared, all covered", file=out)
    return _result(out, "VALID", "-")


def _bridge_validate_records(path: Path, out) -> int:
    document = json.loads(path.read_text(encoding="utf-8"))
    entries = document if isinstance(document, list) else [document]
    for index, record in enumerate(entries):
        label = path.name if len(entries) == 1 else f"{path.name}[{index}]"
        validated = bridge.validate_versioned_record(record)
        version = validated["record_schema_version"]
        print(f"{validated['record_id']:<64} v{version} PASS  ({label})", file=out)
    print(f"{len(entries)} record(s), 0 invalid", file=out)
    return _result(out, "VALID", "-")


def _load_json(path_text: str, label: str, expected: type):
    """Every input is named by the operator; nothing is inferred from a path or a sibling."""
    path = Path(path_text)
    if not path.is_file():
        raise FileNotFoundError(f"no such {label} file: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{label} is not readable JSON ({path}): {exc}") from exc
    if not isinstance(value, expected):
        raise ValueError(
            f"{label} must be a JSON {'array' if expected is list else 'object'} ({path}), "
            f"got {type(value).__name__}"
        )
    return value


def _assess_replay(args, out) -> int:
    """Read-only: four named records in, one D21 outcome out. No root, no store, no runtime."""
    profile = _load_json(args.profile, "profile", dict)
    resolved_launch = _load_json(args.resolved_launch, "resolved launch", dict)
    bundle = _load_json(args.bundle, "bundle manifest", dict)
    binding = _load_json(args.binding, "replay binding", dict)
    records = (
        tuple(_load_json(args.evidence_corpus, "evidence corpus", list))
        if args.evidence_corpus
        else ()
    )

    assessed = vllm_replay_binding.assess_replay(
        profile,
        resolved_launch,
        bundle,
        binding,
        records,
    )
    return _render_replay(assessed, out)


def _render_replay(assessed: dict, out) -> int:
    attribution = assessed["attribution"]
    assessment = assessed["assessment"]
    print(f"run_event_id   {assessed['run_event_id']}", file=out)
    print(f"replay_scope   {attribution['replay_scope']}", file=out)
    print(f"historical_equivalence     {attribution['historical_equivalence']}", file=out)
    print(f"current_profile_assessment {attribution['current_profile_assessment']}", file=out)
    print(f"d21_outcome    {assessment['outcome']}", file=out)
    if assessment["failure_class"]:
        print(f"failure_class  {assessment['failure_class']}", file=out)
    if assessment["indeterminate_reason"]:
        print(f"indeterminate_reason       {assessment['indeterminate_reason']}", file=out)
    return _result(out, assessment["outcome"], assessed["run_event_id"])


def _render_inputs(args) -> tuple:
    profile = _load_json(args.profile, "profile", dict)
    resolved_launch = _load_json(args.resolved_launch, "resolved launch", dict)
    records = (
        tuple(_load_json(args.evidence_corpus, "evidence corpus", list))
        if args.evidence_corpus
        else ()
    )
    return profile, resolved_launch, records


def _generate_launch(args, out) -> int:
    """Read-only: two named records in, one COMMAND_READY payload out. Nothing starts."""
    profile, resolved_launch, records = _render_inputs(args)
    payload = assembly.assemble(profile, resolved_launch, records)
    body = json.dumps(payload, indent=2, sort_keys=True)

    # The envelope is never digested and never part of the record, so it never shares a
    # stream with the payload: a piped stdout stays parseable JSON.
    if args.out:
        Path(args.out).write_text(body + "\n", encoding="utf-8")
        envelope = out
    else:
        print(body, file=out)
        envelope = sys.stderr

    print(f"generated_at   {datetime.now(timezone.utc).isoformat(timespec='seconds')}", file=envelope)
    print(f"invocation     {' '.join(sys.argv[1:]) or 'generate-launch'}", file=envelope)
    print(f"profile        {args.profile}", file=envelope)
    print(f"resolved_launch {args.resolved_launch}", file=envelope)
    if args.out:
        print(f"payload        {args.out}", file=envelope)
    print(f"renderer       {payload['renderer_id']} {payload['renderer_version']}", file=envelope)
    print(f"runtime_family {payload['runtime_family']}", file=envelope)
    print(f"render_status  {payload['render_status']}", file=envelope)
    print(f"argv_length    {len(payload['argv'])} (entrypoint {payload['entrypoint_len']})", file=envelope)
    print(f"rendered_digest {payload[rd.RENDERED_DIGEST_FIELD]}", file=envelope)
    return _result(envelope, payload["render_status"], payload[rd.RENDERED_DIGEST_FIELD])


def _verify_launch(args, out) -> int:
    """A gate, not a record: a drifted artifact is a failed command, not a stated outcome."""
    profile, resolved_launch, records = _render_inputs(args)
    artifact = _load_json(args.artifact, "rendered launch", dict)
    verdict = assembly.classify_drift(
        artifact, profile=profile, resolved_launch=resolved_launch, evidence_records=records
    )
    print(f"artifact       {args.artifact}", file=out)
    print(f"drift          {verdict}", file=out)
    if verdict != rd.DRIFT_NONE:
        print(f"FAILED: {verdict}", file=sys.stderr)
        return EXIT_FAILED
    return _result(out, verdict, artifact.get(rd.RENDERED_DIGEST_FIELD, "-"))


def _atomic_write(target: Path, payload: bytes, *, force: bool, label: str) -> None:
    """Temp then rename, and the temp goes away on any failure.

    A half-written start script is worse than none: the operator would have a file the digest
    does not describe. The refusal on an existing target is deliberate — a projection is cheap
    to repeat and a silently replaced script is not.
    """
    if target.exists() and not force:
        raise FileExistsError(f"{label} already exists: {target} (pass --force to overwrite)")
    temporary = target.with_name(target.name + ".tmp")
    try:
        temporary.write_bytes(payload)
        temporary.replace(target)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def _project_launch(args, out) -> int:
    """Three named records in, a start script and a SCRIPT_READY manifest out. Nothing starts."""
    profile, resolved_launch, records = _render_inputs(args)
    artifact = _load_json(args.artifact, "rendered launch", dict)

    directory = Path(args.out_dir)
    if not directory.is_dir():
        raise NotADirectoryError(f"no such output directory: {directory}")

    # Every validator runs inside the adapter; a refusal here is a typed contract error and
    # nothing has been written yet when it is raised.
    script, manifest = projection_adapter.project(artifact, profile, resolved_launch, records)

    # Safe to read only now: the adapter refused a descriptor without it, and the contract
    # grammar it passed is narrower than any filename this could produce.
    container_name = resolved_launch["container_name"]
    script_path = directory / f"{container_name}.sh"
    manifest_path = directory / f"{container_name}.projection.json"
    body = json.dumps(manifest, indent=2, sort_keys=True) + "\n"

    # The script first, then its manifest: the manifest states the script's digest, so the
    # order in which a failure leaves the directory is the order that stays explainable.
    _atomic_write(script_path, script, force=args.force, label="script")
    try:
        _atomic_write(manifest_path, body.encode("utf-8"), force=args.force, label="manifest")
    except OSError:
        script_path.unlink(missing_ok=True)
        raise

    print(f"artifact       {args.artifact}", file=out)
    print(f"script         {script_path}", file=out)
    print(f"manifest       {manifest_path}", file=out)
    print(f"projector      {manifest['projector_id']} {manifest['projector_version']}", file=out)
    print(f"shell_dialect  {manifest['shell_dialect']}", file=out)
    print(f"device_id      {manifest['device_id']}", file=out)
    print(f"script_content_digest {manifest['script_content_digest']}", file=out)
    print(f"projection_status     {manifest['projection_status']}", file=out)
    return _result(out, manifest["projection_status"], manifest["script_content_digest"])


def _prepare(args, driver_factory, root, out) -> int:
    snapshot = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
    driver = driver_factory(root, snapshot.get("subject_descriptor", {}).get("runtime_family", "vllm"))
    prepared = driver.prepare(snapshot)
    print(f"subject_id     {prepared.subject_id}", file=out)
    print(f"campaign_id    {prepared.campaign_id}", file=out)
    print(f"run_event_id   {prepared.run_event_id}", file=out)
    print(f"bundle         {prepared.bundle_path}", file=out)
    print("", file=out)
    print("Run the approved launch procedure, then attach the captured evidence.", file=out)
    print(f"  launch procedure : {prepared.instruction.launch_reference}", file=out)
    print(f"  endpoint         : {prepared.instruction.endpoint_reference}", file=out)
    print(f"  readiness budget : {prepared.instruction.readiness_budget}s", file=out)
    return _result(out, "AWAITING_MANUAL_LAUNCH", prepared.run_event_id)


def _attach(args, driver_factory, root, out) -> int:
    # The runtime family selects the parser; read it back from the run's own manifest
    # so a TRT log is never handed to the vLLM parser (the empty-record defect).
    driver = driver_factory(root, _runtime_family_for(root, args.run_event_id))
    outcome = driver.attach(args.run_event_id, args.init_log, args.device_state)
    _render(outcome, out)
    return _result(out, outcome.state, outcome.run_event_id)


def _runtime_family_for(root, run_event_id: str) -> str:
    for finding in store.scan(root):
        bundle = Path(finding["path"])
        if bundle.name == run_event_id:
            launch = store.read_manifest(bundle).get("_launch") or {}
            return launch.get("runtime_family") or "vllm"
    return "vllm"


def _execute(args, driver_factory, root, out) -> int:
    driver = driver_factory(root)
    # Live progress to stderr so stdout stays clean for the RESULT line.
    if hasattr(driver, "progress"):
        driver.progress = lambda message: print(f"... {message}", file=sys.stderr, flush=True)
    outcome = driver.execute(args.run_event_id)
    _render(outcome, out)
    _print_assessment(outcome.bundle_path, out)
    return _result(out, outcome.state, outcome.run_event_id)


def _print_assessment(bundle_path: str, out) -> None:
    """A3 — surface the assessment outcome that exists; no more hand-reading the manifest."""
    try:
        manifest = store.read_manifest(bundle_path)
    except (OSError, ValueError):
        return
    metrics = manifest.get("measured_metrics") or {}
    probes = manifest.get("probe_results") or []
    judged = (manifest.get("judged_results") or {}).get("d21") or {}
    if judged:
        # One authority: the D21 outcome, with the reason an INDETERMINATE rests on.
        reason = judged.get("indeterminate_reason")
        suffix = f" ({reason})" if reason else ""
        print(f"d21_outcome    {manifest.get('assessment_outcome', '')}{suffix}", file=out)
        for probe in judged.get("probe_results") or []:
            print(
                f"  probe        {probe.get('probe_id', '?')} -> {probe.get('outcome')} "
                f"(failure_class={probe.get('failure_class')})",
                file=out,
            )
    elif "fc_verdict" in metrics:
        print(f"fc_verdict     {metrics['fc_verdict']}", file=out)
    for probe in probes:
        if probe.get("kind") not in ("positive", "negative"):
            continue
        print(
            f"  observed     {probe.get('probe_id', '?')} "
            f"(carried_by={probe.get('carried_by')}, finish={probe.get('finish_reason')}, "
            f"tool_calls={probe.get('tool_calls_count', 0)})",
            file=out,
        )


def _abort(args, driver_factory, root, out) -> int:
    driver = driver_factory(root)
    outcome = driver.abort(args.run_event_id, args.reason)
    _render(outcome, out)
    return _result(out, outcome.state, outcome.run_event_id)


def _status(args, driver_factory, root, out) -> int:
    """Read cutover: runs, verdicts and identity all come from the ledger.

    The file store stays the raw layer and the rebuild source; it is no longer what a reader
    is answered from. A ledger that is absent or behind is a refusal rather than a silent
    fall back to files -- two read models disagreeing quietly is what this cutover ends.
    """
    db = _ledger_db(args)
    if not db.is_file():
        print(
            f"ERROR: the ledger at {db} does not exist; `llmac status` reads the ledger "
            f"since the read cutover. Ingest the gate bundles first.",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    _require_migrated(db, out)

    with ledger_views.open_ledger(db) as conn:
        rows = ledger_views.effective_runs(conn)
        if not rows:
            print("no runs found", file=out)
            _render_in_flight(root, out)
            return _result(out, "EMPTY", "-")
        verdicts, identities = {}, {}
        for row in rows:
            verdicts[row["run_event_id"]] = ledger_bundles.effective_verdict_from_ledger(
                conn, row["run_event_id"]
            )
            subject = row["subject_id"]
            if subject and subject not in identities:
                identities[subject] = ledger_bundles.effective_identity(conn, subject)

    annotate = any(entry["migrated"] for entry in identities.values())
    header = f"{'RUN_EVENT_ID':<38} {'STATE':<10} {'SUBJECT':<18} VERDICT"
    print(f"{header}{'  IDENTITY' if annotate else ''}", file=out)
    for row in rows:
        subject = row["subject_id"] or "-"
        line = (
            f"{row['run_event_id']:<38} {row['run_state']:<10} {subject[:16]:<18} "
            f"{_verdict_line(verdicts[row['run_event_id']])}"
        )
        if annotate:
            line = f"{line}  {_identity_annotation(identities.get(subject))}"
        print(line, file=out)
    _render_in_flight(root, out)
    return _result(out, "LISTED", "-")


def _render_in_flight(root, out) -> None:
    """The one thing the ledger cannot answer: runs still being written.

    Source-labeled because it is a file reading standing next to ledger-backed rows.
    """
    print("", file=out)
    print("IN-FLIGHT (files, not ledger)", file=out)
    try:
        entries = ledger_bundles.in_flight_bundles(root)
    except (OSError, ValueError, ledger_bundles.BundleIngestError) as exc:
        print(f"unreadable: {exc}", file=out)
        return
    if not entries:
        print("none", file=out)
        return
    print(f"{'RUN_EVENT_ID':<38} {'RUN_STATE':<10} {'SUBJECT':<18} AGE", file=out)
    for entry in entries:
        print(
            f"{entry.run_event_id:<38} {entry.run_state:<10} "
            f"{entry.subject_id[:16]:<18} {ledger_bundles.format_age(entry.since)}",
            file=out,
        )


def _identity_annotation(entry) -> str:
    """What this subject_id means now, per the latest accepted interpretation."""
    if entry is None:
        return "UNKNOWN"
    if not entry["migrated"]:
        return "IDENTITY_CURRENT"
    return f"SUPERSEDED -> {entry['subject_id'][:12]}"


def _verdict_line(overlay) -> str:
    """What the run means now: the reclassification if one was authorized, with the
    superseded reading kept visible beside it."""
    if overlay is None:
        return "unreadable"
    rendered = _render_verdict(overlay["effective"])
    if not overlay["superseded"]:
        return rendered
    return f"{rendered} (SUPERSEDES {_render_verdict(overlay['recorded'])})"


def _render_verdict(verdict: dict) -> str:
    reasons = verdict.get("invalid_reasons") or []
    fc = verdict.get("fc")
    suffix = f" [{','.join(reasons)}]" if reasons else (f" fc={fc}" if fc else "")
    return f"{verdict.get('run_validity', '')}{suffix}"


def _render(outcome, out) -> None:
    print(f"state          {outcome.state}", file=out)
    print(f"bundle         {outcome.bundle_path}", file=out)
    if outcome.run_validity:
        print(f"run_validity   {outcome.run_validity}", file=out)
    if outcome.invalid_reasons:
        print(f"invalid        {', '.join(outcome.invalid_reasons)}", file=out)
    if outcome.observability_gaps:
        print(f"gaps           {', '.join(outcome.observability_gaps)}", file=out)
    if outcome.detail:
        print(f"detail         {outcome.detail}", file=out)


def _result(out, state: str, run_event_id: str) -> int:
    """Exit 0 means the command ran. A recorded INVALID is a completed command."""
    print(f"{RESULT_PREFIX} {state} {run_event_id}", file=out)
    return EXIT_OK
