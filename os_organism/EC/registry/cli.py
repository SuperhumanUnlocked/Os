"""
S0 Registry CLI — operator entry point for runtime_instances writes/reads.

Front door for all registry operations the operator runs by hand.
Programmatic callers should use RegistryTooling directly.

Subcommands:
    list               — Tabular overview of all runtime_instances
    show <profile_id>  — Detailed view of a single instance
    add-instance       — Register a new runtime instance (with sedcard fields)
    intake             — Register a validated runtime instance from a file
    update-instance    — Update fields on an existing instance
    delete-instance    — Remove an instance (auto pre-backup)
    export             — Snapshot to JSON
    import             — Restore from JSON snapshot (auto pre-backup, validated batch)
    import-baseline    — Restore the curated public baseline (pre-restore guards)

Usage:
    python -m os_organism.EC.registry.cli list
    python -m os_organism.EC.registry.cli show vllm-qwen32b-fp4
    python -m os_organism.EC.registry.cli export --output backup.json
    python -m os_organism.EC.registry.cli import --source backup.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from os_organism.EC.profiles.contracts import (
    ClientSyncResult,
    ClientSyncStatus,
    ProfileSyncResult,
)
from os_organism.EC.profiles.reconcile import (
    aggregate as aggregate_sync,
)
from os_organism.EC.profiles.reconcile import (
    load_bindings_or_empty,
    make_reconcile_hook,
)
from os_organism.EC.registry.intake import (
    IDENTITY_COLUMNS,
    INTAKE_CREATED_VIA,
    IntakeFileError,
    IntakeRefusal,
    container_name_refusals,
    load_intake_file,
    plan_intake,
    plan_update,
)
from os_organism.EC.registry.launch_schema import (
    INTAKE_WRITABLE_COLUMNS,
    CliFlagsShapeError,
    load_launch_json,
    profile_revision,
)
from os_organism.EC.registry.manifest_ingest import (
    ManifestIngestError,
    ingest_launch_manifest,
)
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import (
    NOT_STATE_ROOT_REGISTRY,
    OPEN_REFUSALS,
    RegistryStore,
    is_state_root_registry,
)
from os_organism.EC.registry.tooling import (
    ClientFKError,
    RegistryTooling,
    _auto_export,
    _instance_to_dict,
)
from os_organism.MK.governance.store import MKStore
from os_organism.persistence import applied_schema_version
from os_organism.persistence.classification import ManifestParseError, load_manifest
from os_organism.persistence.db_registry import (
    DEFAULT_DB_REGISTRY,
    make_auto_snapshot_hook,
)
from os_organism.persistence.identity import verify_identity

logger = logging.getLogger(__name__)


def _skipping_reconcile_hook(db_path: Path):
    """The hook a non-authoritative Registry gets: reports, converges nothing.

    A hook rather than `reconcile_hook=None`, because None already means
    `--no-reconcile` — the operator asked to defer. This is a different
    fact: nobody asked to defer, and the convergence is being withheld
    because these rows have no authority over any device. Collapsing the
    two would print "not run" for both and leave the operator to guess
    which.

    The reason is TYPED: every client the write touched is
    reported as `ClientSyncStatus.NOT_STATE_ROOT_REGISTRY`, so a caller
    branches on a member of the status set instead of parsing a token off
    the front of a message. The message-prefix convention this used to rely
    on is gone — it existed only because the member did not.

    The aggregate follows the per-client statuses through `aggregate`, which
    puts this run in DEGRADED for the same reason `NOT_PRODUCTION_ROOT` is
    there: the guard held, nothing was generated and nothing on any device
    moved. **The Registry write itself is committed and stays committed** —
    this hook runs after the commit and never reports on it.
    """
    def hook(change):
        logger.warning(
            "registry: %s — '%s' is not the Registry of the active state "
            "root; the write is committed, no device was contacted",
            NOT_STATE_ROOT_REGISTRY, db_path,
        )
        targets = tuple(change.clients)
        per_client = {
            client: ClientSyncStatus.NOT_STATE_ROOT_REGISTRY
            for client in targets
        }
        return ProfileSyncResult(
            status=(
                aggregate_sync(tuple(
                    ClientSyncResult(
                        client_id=client,
                        status=ClientSyncStatus.NOT_STATE_ROOT_REGISTRY,
                    )
                    for client in targets
                ))
            ),
            per_client=per_client,
            message=(
                f"{NOT_STATE_ROOT_REGISTRY}: '{db_path}' is not the Registry "
                "database of the active state root; the write is committed "
                "and no device was contacted. Converge the authoritative "
                "Registry with `python -m os_organism.EC.profiles reconcile --all`"
            ),
        )
    return hook


def _reconcile_hook_for(store: RegistryStore):
    """Wire the real hook only for the authoritative Registry.

    The decision is made here, at the composition, rather than inside
    `make_reconcile_hook`: that function belongs to `EC.profiles`.
    `store.is_state_root_registry` is the shared
    rule, so the direct `EC.profiles --db` entry can bind to the same
    function rather than a second copy of it.

    This is the ROW-authority gate, not the production gate:
    whether this host is the active production release is asked by the hook
    itself first, before the binding file is read (`production_refusal`),
    and again per client leg; nothing overrides it.
    """
    if is_state_root_registry(store.db_path):
        return make_reconcile_hook(
            store=store,
            bindings_loader=load_bindings_or_empty,
        )
    return _skipping_reconcile_hook(store.db_path)


def _write_tooling(
    store: RegistryStore, *, reconcile: bool = True,
    governance_db: Optional[Path] = None,
) -> RegistryTooling:
    """The productive Registry write composition.

    Every operator write goes through this one function, so "a productive
    write validates client_id against MK and snapshots afterwards" is a
    single fact rather than six copies that can drift apart. Read-only
    commands compose `RegistryTooling(store)` directly — they need neither
    hook and should not open governance.db to print a table.

    The MK path comes from the governance DbSpec, not a hand-built
    repo-relative path: the DbSpec is where a database's location is
    decided, and a second derivation here is a second thing to move when
    governance follows the registry onto the state root.

    MKStore raises FileNotFoundError when governance.db is absent, and that
    is left to propagate to the command's error handler. A productive write
    composition that cannot check its foreign key is broken, not degraded;
    the exception names the bootstrap command that fixes it.

    ``governance_db`` (`--governance-db`) replaces that path for one command.
    It exists so a caller validating a write against a COPY of the Registry
    can check the client foreign key against a copy of governance.db too:
    without it the copy's write still read the live MK database, and a read
    of a WAL database can fold its `-wal` (BL-157 AP-4-pre, F3).

    The reconcile hook is wired here too, beside the
    snapshot hook and with the opposite failure contract: a snapshot failure
    is swallowed, a sync failure is returned to the operator. `reconcile` is
    False for `--no-reconcile`, which exists because an operator editing six
    rows in sequence should be able to converge once at the end rather than
    six times — and because a curation session on a host whose device is down
    should not report a degraded sync per write.

    The binding loader is passed as a CALLABLE, not a loaded mapping: the hook
    outlives this call, and a mapping read here would pin the process to
    whatever bindings existed when the command started.

    Which hook is wired is decided by `_reconcile_hook_for`: only the
    Registry of the active state root converges a device. Any other database — a temp DB under test, a copy, an
    alternate root — commits its write and reports
    NOT_STATE_ROOT_REGISTRY instead of deploying.
    """
    return RegistryTooling(
        store,
        snapshot_hook=make_auto_snapshot_hook("registry", store.db_path),
        mk_store=MKStore(
            governance_db if governance_db is not None
            else DEFAULT_DB_REGISTRY["governance"].db_path
        ),
        reconcile_hook=(
            _reconcile_hook_for(store)
            if reconcile else None
        ),
    )


def _print_sync(result: Any) -> None:
    """Print the `sync` half of a WriteResult, or say why there is none.

    Printed after every sanctioned write because D10's two answers are only
    useful together: "Updated instance" alone lets an operator believe the
    device now serves it. A `None` sync is stated rather than omitted --
    silence there is indistinguishable from a sync that reported nothing.
    """
    sync = getattr(result, "sync", None)
    if sync is None:
        print("  sync: not run (no generator-relevant change, or --no-reconcile)")
        return
    print(f"  sync: {sync.status.value}")
    for client_id, status in sorted(sync.per_client.items()):
        print(f"    {client_id}: {status.value}")
    if sync.message:
        print(f"    {sync.message}")

_MANIFEST_PATH = (
    Path(__file__).resolve().parent / "classification_manifest.yaml"
)
_BASELINE_PATH = (
    Path(__file__).resolve().parent / "seeds" / "registry_baseline.json"
)
_ALLOWED_BASELINE_TABLES = {"runtime_instances"}


# =====================================================================
# Display helpers
# =====================================================================

def _format_list(store: RegistryStore) -> str:
    """Tabular overview grouped by model_id.

    Row layout: profile_id | runtime | device | client_id | status | worker | display_name
    """
    lines: list[str] = []
    instances = store.list_instances()
    lines.append(f"Instances: {len(instances)}")
    lines.append("")

    # Group by model_id (denormalized handle, no FK after Phase 5)
    by_model: dict[str, list[RuntimeInstance]] = {}
    for inst in instances:
        by_model.setdefault(inst.model_id, []).append(inst)

    for model_id in sorted(by_model):
        insts = by_model[model_id]
        # Pick a representative display_name (first non-null wins)
        display = next(
            (i.model_display_name for i in insts if i.model_display_name),
            "(no display name)",
        )
        lines.append(f"  {model_id}  ({display})")
        for inst in sorted(insts, key=lambda i: i.runtime_profile_id):
            worker_tag = "worker" if inst.worker_capable else "chat"
            client = inst.client_id or "(no client)"
            lines.append(
                f"    {inst.runtime_profile_id:32s} "
                f"[{inst.runtime:10s}] "
                f"{inst.device:8s} "
                f"{client:12s} "
                f"{inst.runtime_status:8s} "
                f"{worker_tag}"
            )
    return "\n".join(lines)


def _format_show(store: RegistryStore, profile_id: str) -> str:
    inst = store.get_instance(profile_id)
    if not inst:
        return f"Instance not found: {profile_id}"

    def line(label: str, value: Any) -> str:
        rendered = "(none)" if value is None or value == "" else str(value)
        return f"  {label:24s} {rendered}"

    lines: list[str] = []
    lines.append(f"Instance: {inst.runtime_profile_id}")
    lines.append("")
    lines.append("  -- Identity & Provider --")
    lines.append(line("Model ID:", inst.model_id))
    lines.append(line("Display name:", inst.model_display_name))
    lines.append(line("Family:", inst.model_family))
    lines.append(line("Parameters:", inst.parameter_count))
    lines.append(line("Quantization:", inst.quantization))
    lines.append(line("Runtime:", inst.runtime))
    lines.append(line("Device:", inst.device))
    lines.append(line("Client ID:", inst.client_id))
    lines.append("")
    lines.append("  -- State --")
    lines.append(line("Status:", inst.runtime_status))
    lines.append(line("Endpoint:", inst.endpoint))
    lines.append(line("Health URL:", inst.health_url))
    lines.append(line("Port:", inst.port))
    lines.append("")
    lines.append("  -- Container --")
    lines.append(line("Image:", inst.container_image))
    lines.append(line("Container:", inst.container_name))
    lines.append(line("Version:", inst.runtime_version))
    lines.append(line("Start script:", inst.start_script))
    lines.append(line("Stop script:", inst.stop_script))
    lines.append("")
    lines.append("  -- Capabilities --")
    lines.append(line("Worker capable:", inst.worker_capable))
    lines.append(line("Tool parser:", inst.tool_parser))
    lines.append(line("Reasoning parser:", inst.reasoning_parser))
    lines.append("")
    lines.append("  -- KV-cache & Context --")
    lines.append(line("Context max tech:", inst.context_max_technical))
    lines.append(line("Context UI max:", inst.context_ui_max))
    lines.append(line("KV-cache max tech:", inst.kv_cache_budget_max_technical))
    lines.append(line("KV-cache UI max:", inst.kv_cache_budget_ui_max))
    # The operator's chosen operating point on the qualified ceiling, and the
    # only per-host decision in this block. It is a provisionable column: a
    # release refuses to generate while it is NULL, and the refusal names it by
    # name -- so an operator sent here to fix it has to be able to read it.
    lines.append(line("KV-cache default:", inst.kv_cache_budget_default))
    lines.append(line("KV-cache dtype:", inst.kv_cache_dtype))
    lines.append(line("KV dtypes allowed:", inst.kv_cache_dtype_allowed))
    lines.append("")
    lines.append("  -- Worker Governance --")
    lines.append(line("Worker status:", inst.worker_status))
    lines.append(line("Default max tokens:", inst.default_max_tokens))
    lines.append(line("Default temperature:", inst.default_temperature))
    lines.append(line("Worker context lim:", inst.worker_context_limit))
    lines.append("")
    lines.append("  -- Runtime extras --")
    lines.append(line("CLI flags:", inst.cli_flags))
    lines.append(line("Quirks:", inst.quirks))
    lines.append("")
    lines.append("  -- Sedcard --")
    lines.append(line("Training language:", inst.training_language))
    lines.append(line("Strengths:", inst.strengths))
    lines.append(line("Reasoning depth:", inst.reasoning_depth))
    lines.append(line("Notes:", inst.notes))
    lines.append(line("Work quality:", inst.work_quality))
    lines.append(line("Response time:", inst.response_time_avg))
    lines.append("")
    lines.append("  -- Warmup --")
    lines.append(line("Warmup prompt:", inst.warmup_prompt))
    lines.append(line("Warmup max tokens:", inst.warmup_max_tokens))
    lines.append(line("Warmup timeout:", inst.warmup_timeout_sec))
    lines.append("")
    lines.append("  -- Provenance --")
    lines.append(line("Created via:", inst.created_via))
    lines.append(line("Created by:", inst.created_by))
    lines.append(line("Created at:", inst.created_at))
    lines.append(line("Last updated:", inst.last_updated))
    lines.append(line("Registered at:", inst.registered_at))

    return "\n".join(lines)


# =====================================================================
# CLI command handlers
# =====================================================================

def cmd_list(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        print(_format_list(store))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        print(_format_show(store, args.profile_id))
    return 0


def cmd_add_instance(args: argparse.Namespace) -> int:
    """Add a new runtime instance with optional sedcard + capability fields.

    client_id is validated against MK governance: the
    slot must exist and be active. An unknown or retired client is exit 2,
    distinct from exit 1 for every other refusal, because it is the one
    failure an operator fixes in MK rather than in the command line.
    """
    with RegistryStore(args.db) as store:
        try:
            now = datetime.now(timezone.utc).isoformat()
            inst = RuntimeInstance(
                # Identity (required positional via argparse)
                runtime_profile_id=args.profile_id,
                model_id=args.model_id,
                runtime=args.runtime,
                device=args.device or "spark",
                last_updated=now,
                registered_at=now,
                # Provider
                client_id=args.client_id,
                # Container
                container_image=args.image,
                container_name=args.container_name,
                runtime_version=args.runtime_version,
                # Network
                endpoint=args.endpoint,
                health_url=args.health_url,
                port=args.port,
                # Lifecycle
                start_script=args.start_script,
                stop_script=args.stop_script,
                # Capabilities
                worker_capable=args.worker_capable,
                tool_parser=args.tool_parser,
                reasoning_parser=args.reasoning_parser,
                # Sedcard
                model_display_name=args.display_name,
                model_family=args.family,
                parameter_count=args.params,
                quantization=args.quantization,
                # Provenance
                created_via=args.created_via,
                created_by=args.created_by,
                created_at=now,
            )
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            result = tooling.add_instance(inst)
            print(f"Added instance: {inst.runtime_profile_id}")
            _print_sync(result)
        except ClientFKError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    return 0


# argparse dest -> runtime_instances column, for `update-instance`.
# Most are the same word; the ones that are not (`--image`, `--params`,
# `--display-name`, `--family`) are short operator spellings of longer
# column names. Declared once, as data, because two things read it: the
# command that builds the patch, and the test that asserts every
# emitter-required field has a sanctioned writer. A flag added to the
# parser but forgotten here would be a flag that silently does nothing.
_UPDATE_FIELD_BY_ARG: dict[str, str] = {
    "device": "device",
    "client_id": "client_id",
    "image": "container_image",
    "container_name": "container_name",
    "runtime_version": "runtime_version",
    "endpoint": "endpoint",
    "health_url": "health_url",
    "port": "port",
    "start_script": "start_script",
    "stop_script": "stop_script",
    "worker_capable": "worker_capable",
    "dtype": "dtype",
    "model_revision": "model_revision",
    "tool_parser": "tool_parser",
    "reasoning_parser": "reasoning_parser",
    "context_max_technical": "context_max_technical",
    "context_ui_max": "context_ui_max",
    "kv_cache_budget_max_technical": "kv_cache_budget_max_technical",
    "kv_cache_budget_ui_max": "kv_cache_budget_ui_max",
    "kv_cache_budget_default": "kv_cache_budget_default",
    "kv_cache_dtype": "kv_cache_dtype",
    "kv_cache_dtype_allowed": "kv_cache_dtype_allowed",
    "worker_status": "worker_status",
    "default_max_tokens": "default_max_tokens",
    "default_temperature": "default_temperature",
    "worker_context_limit": "worker_context_limit",
    "cli_flags": "cli_flags",
    "quirks": "quirks",
    "display_name": "model_display_name",
    "family": "model_family",
    "params": "parameter_count",
    "quantization": "quantization",
}


def cmd_update_instance(args: argparse.Namespace) -> int:
    """Update one or more fields on an existing instance — admin corrections only.

    A raw patch: typed write-model validation, but none of intake's unit,
    ordering or generatability checks, and it cannot set an identity column or
    clear one. Qualified data (an Assessment handoff) goes through
    `intake-update`, which runs the same checks as `intake`.

    Field names map directly to RuntimeInstance attributes. Empty or
    omitted flags are not sent in the patch — only explicitly set
    fields are updated.
    """
    fields = {
        column: getattr(args, arg)
        for arg, column in _UPDATE_FIELD_BY_ARG.items()
        if getattr(args, arg) is not None
    }
    if not fields:
        print("No fields specified for update.", file=sys.stderr)
        return 1

    with RegistryStore(args.db) as store:
        try:
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            result = tooling.update_instance(args.profile_id, **fields)
            if not result:
                print(f"Instance not found: {args.profile_id}", file=sys.stderr)
                return 1
            print(f"Updated instance: {args.profile_id} ({len(fields)} fields)")
            _print_sync(result)
        except ClientFKError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    return 0


def _print_refusals(source: Any, refusals: list[IntakeRefusal]) -> None:
    """Print every refusal, then say plainly that nothing happened.

    The closing line is not decoration. A command that printed six errors
    and exited non-zero still leaves the operator asking whether some of
    the row went in, and the answer to that question is the whole contract
    this command is built on.
    """
    print(
        f"Refusing intake: {len(refusals)} problem(s) in {source}",
        file=sys.stderr,
    )
    for refusal in refusals:
        print(f"  {refusal}", file=sys.stderr)
    print("Nothing was written.", file=sys.stderr)


def cmd_intake(args: argparse.Namespace) -> int:
    """Turn a launch-parameter file into a Registry row, or write nothing.

    Every check runs before the transaction opens: admissible keys,
    declared units and ordering, a candidate built in memory, and the
    generator's own verdict on that candidate. `check_generatable` is
    asked about the UNPERSISTED row — the alternative, insert-then-check,
    would need a compensating delete to undo, and a compensating delete is
    how a half-written row survives a crash.

    Exit 1 for any refusal, 2 for an unknown or retired client slot — the
    same split `add-instance` uses, because it is the same distinction:
    exit 2 is the one failure fixed in MK rather than in the file.

    `LaunchVocabularyError` from the writability check is deliberately not
    caught. It means a column exists that `launch_schema` has not ruled
    on, which is a defect in the code rather than in the operator's file,
    and a traceback is the correct signal for that.
    """
    try:
        payload = load_intake_file(args.file)
    except IntakeFileError as error:
        print(f"Refusing intake: {error}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc).isoformat()
    plan = plan_intake(payload, created_via=args.created_via, now=now)
    refusals = list(plan.refusals)

    with RegistryStore(args.db) as store:
        # Create-only. Checked here rather than left to the PK constraint
        # so it joins the same one-pass report as everything else, and so
        # an operator who meant to edit is told to use intake-update
        # instead of reading an IntegrityError.
        profile_id = payload.get("runtime_profile_id")
        if isinstance(profile_id, str) and store.get_instance(profile_id):
            refusals.append(IntakeRefusal(
                "runtime_profile_id", "DUPLICATE_PROFILE_ID",
                f"'{profile_id}' is already registered; intake creates, it "
                "never overwrites — use intake-update",
            ))

        if plan.candidate is not None:
            refusals.extend(container_name_refusals(plan.candidate, store.list_instances()))

        if refusals or plan.candidate is None:
            _print_refusals(args.file, refusals)
            return 1

        try:
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            result = tooling.add_instance(plan.candidate)
        except ClientFKError as error:
            print(f"Error: {error}", file=sys.stderr)
            return 2
        except Exception as error:  # noqa: BLE001 - reported, never swallowed
            print(f"Error: {error}", file=sys.stderr)
            return 1

        print(
            f"Intake: {plan.candidate.runtime_profile_id} "
            f"({plan.candidate.runtime}, created_via={args.created_via})"
        )
        print(f"  profile_revision: {profile_revision(plan.candidate)}")
        _print_sync(result)
    return 0


def cmd_intake_update(args: argparse.Namespace) -> int:
    """Update an existing profile from a launch-parameter file, or write nothing.

    The governed counterpart of `intake` for a row that already exists, and
    the path for qualified data (`update-instance` stays an admin correction
    tool and must not carry it). The file names the profile and states the
    columns it changes: a value replaces, an explicit null clears, an omitted
    key keeps. `plan_update` merges that onto the row and runs the SAME
    checks a create does; an identity column with a different value
    (`IDENTITY_COLUMNS`) is refused as `IDENTITY_CHANGE`. A container_name
    already used by another profile is refused before the write.

    Only the changed columns are written, in one statement. Nothing changed
    is reported as UNCHANGED and writes nothing. Provenance (`created_via`,
    `created_by`, `created_at`) is never touched; `last_updated` moves with
    the write. Exit codes as `intake`: 1 refusal, 2 client FK.
    """
    try:
        payload = load_intake_file(args.file)
    except IntakeFileError as error:
        print(f"Refusing intake: {error}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc).isoformat()
    profile_id = payload.get("runtime_profile_id")
    with RegistryStore(args.db) as store:
        existing = store.get_instance(profile_id) if isinstance(profile_id, str) else None
        # The isinstance leg only narrows for the checker: a non-str id already
        # left `existing` None.
        if existing is None or not isinstance(profile_id, str):
            _print_refusals(args.file, [IntakeRefusal(
                "runtime_profile_id", "PROFILE_NOT_FOUND",
                f"{profile_id!r} is not registered; intake-update changes an "
                "existing profile — use intake to create one",
            )])
            return 1
        plan = plan_update(existing, payload, now=now)
        refusals = list(plan.refusals)
        if plan.candidate is not None:
            refusals.extend(container_name_refusals(plan.candidate, store.list_instances()))
        if refusals or plan.candidate is None:
            _print_refusals(args.file, refusals)
            return 1

        patch = {
            column: getattr(plan.candidate, column)
            for column in sorted(INTAKE_WRITABLE_COLUMNS - set(IDENTITY_COLUMNS))
            if getattr(plan.candidate, column) != getattr(existing, column)
        }
        if not patch:
            print(f"Unchanged: {profile_id} (nothing written)")
            print(f"  profile_revision: {profile_revision(existing)}")
            return 0
        try:
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            result = tooling.update_instance(profile_id, **patch)
        except ClientFKError as error:
            print(f"Error: {error}", file=sys.stderr)
            return 2
        except Exception as error:  # noqa: BLE001 - reported, never swallowed
            print(f"Error: {error}", file=sys.stderr)
            return 1
        if not result:
            print(f"Error: {profile_id} vanished before the update", file=sys.stderr)
            return 1
        print(f"Updated (intake): {profile_id} ({', '.join(sorted(patch))})")
        print(f"  profile_revision: {profile_revision(store.get_instance(profile_id))}")
        _print_sync(result)
    return 0


def cmd_delete_instance(args: argparse.Namespace) -> int:
    """Delete an instance with auto pre-backup."""
    with RegistryStore(args.db) as store:
        try:
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            result = tooling.delete_instance(args.profile_id)
            if not result:
                print(f"Instance not found: {args.profile_id}", file=sys.stderr)
                return 1
            print(f"Deleted instance: {args.profile_id}")
            _print_sync(result)
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        tooling = RegistryTooling(store)
        snapshot = tooling.export_snapshot()
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(snapshot, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(
                f"Exported: {snapshot['count']} instances → {out_path}"
            )
        else:
            print(json.dumps(snapshot, indent=2, ensure_ascii=False))
    return 0


#: Columns a migration REMOVED, and the migration that did it.
#:
#: A JSON export taken before one of those migrations still carries them, and
#: such a file is deliberately not importable -- old JSON backups need not
#: stay importable, and nothing pretends otherwise. What this table
#: buys is the difference between an operator reading "unexpected keyword
#: argument 'kv_cache_budget_ui_value'" — or, worse, nothing at all — and
#: reading that their file predates a named migration and which artefact to
#: restore from instead.
#:
#: Note the asymmetry this is correcting: an unknown key was SILENTLY DROPPED
#: here, so a pre-012 backup would have imported "successfully" while five
#: columns quietly went missing. Silence is the wrong answer for a key that
#: used to mean something.
_RETIRED_COLUMNS: dict[str, int] = {
    "max_seq_len": 11,
    "max_context_ui_value": 12,
    "max_context_ui_min": 12,
    "kv_cache_budget_ui_value": 12,
    "kv_cache_budget_ui_min": 12,
    "kv_cache_dtype_ui_value": 12,
    "capabilities": 13,
}


def _retired_keys_refusal(
    payloads: "list[dict[str, Any]]", source: object
) -> Optional[str]:
    """The operator-facing refusal for a payload carrying dropped columns.

    ``None`` when nothing retired is present. Reports every retired key found
    across the whole batch, not just the first row's, so one run names
    everything that has to be dealt with.
    """
    found: dict[str, int] = {}
    for payload in payloads:
        for key in payload:
            if key in _RETIRED_COLUMNS:
                found[key] = _RETIRED_COLUMNS[key]
    if not found:
        return None

    migrations = sorted({version for version in found.values()})
    named = ", ".join(sorted(found))
    plural = "s" if len(found) != 1 else ""
    which = ", ".join(f"{version:03d}" for version in migrations)
    return (
        f"Refusing {source}: it carries {len(found)} column{plural} this "
        f"Registry has dropped — {named} "
        f"(migration{'s' if len(migrations) != 1 else ''} {which}).\n"
        "This export predates that migration. Exports taken before a column "
        "drop are not importable and are not meant to be.\n"
        "To restore a pre-migration state, use the whole-file .db snapshot "
        "written beside the database (registry/snapshots/, tag "
        "'pre_migration'); to import current data, re-export from a Registry "
        "at this schema version."
    )


def cmd_import(args: argparse.Namespace) -> int:
    source = Path(args.source)
    if not source.exists():
        print(f"Source file not found: {source}", file=sys.stderr)
        return 1

    try:
        data = load_launch_json(source.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, CliFlagsShapeError) as error:
        print(f"Import refused: {error}", file=sys.stderr)
        return 1
    instances_data = data.get("instances", [])

    # A key a migration RETIRED is refused by name. Checked
    # before the filter below, because that filter would otherwise drop it in
    # silence and report a clean import of an incomplete row.
    refusal = _retired_keys_refusal(instances_data, source)
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 1

    # Reconstruct RuntimeInstance objects from the dict payloads.
    # Unknown fields in the JSON are silently dropped; missing fields
    # take dataclass defaults. Validation runs in tooling.import_instances.
    valid_fields = set(_instance_to_dict(_minimal_instance()).keys())
    instances: list[RuntimeInstance] = []
    for d in instances_data:
        kwargs = {k: v for k, v in d.items() if k in valid_fields}
        try:
            instances.append(RuntimeInstance(**kwargs))
        except TypeError as e:
            print(f"Error reconstructing instance from JSON: {e}", file=sys.stderr)
            return 1

    with RegistryStore(args.db) as store:
        try:
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            result = tooling.import_instances(instances, clear_first=True)
            print(
                f"Imported: {len(result.profile_ids)} instances "
                f"(cleared={result.cleared}) from {source}"
            )
            _print_sync(result)
        except ClientFKError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        except Exception as e:
            print(f"Error during import: {e}", file=sys.stderr)
            return 1
    return 0


def _minimal_instance() -> RuntimeInstance:
    """Construct a minimal RuntimeInstance solely to discover its field names.

    Used by cmd_import to filter unknown JSON keys without hardcoding the
    55-field list a second time.
    """
    return RuntimeInstance(
        runtime_profile_id="_probe",
        model_id="_probe",
        runtime="vllm",
        device="spark",
        last_updated="",
        registered_at="",
        client_id="_probe",
    )


# =====================================================================
# Baseline restore
# =====================================================================


def _public_columns() -> set[str]:
    """The seedable-public column allow-list from the registry manifest."""
    manifest = load_manifest(_MANIFEST_PATH)
    return {
        c.column
        for t in manifest.tables
        for c in t.columns
        if c.column_class == "seedable-public"
    }


def _check_baseline_envelope(data: Any, source: Path) -> str | None:
    """Pre-restore envelope guard.

    Return None if the baseline is a well-formed registry/EC baseline carrying
    only seedable-public columns; else a sachliche refusal reason (no UX
    prefix — the caller frames it). The counter-check to the export:
    only a legitimate baseline format is accepted, never arbitrary JSON.
    """
    if not isinstance(data, dict):
        return f"baseline is not a JSON object: {source}"
    if data.get("db_role") != "registry" or data.get("schema_owner") != "EC":
        return (
            f"not a registry/EC baseline "
            f"(db_role={data.get('db_role')!r}, "
            f"schema_owner={data.get('schema_owner')!r})."
        )
    tables = data.get("tables")
    if not isinstance(tables, dict):
        return "baseline has no 'tables' object."
    unknown = set(tables) - _ALLOWED_BASELINE_TABLES
    if unknown:
        return f"unknown table(s) in baseline: {sorted(unknown)}"
    if "runtime_instances" not in tables:
        return "baseline missing 'runtime_instances'."
    try:
        allowed = _public_columns()
    except (ManifestParseError, OSError) as e:
        return f"cannot read registry manifest: {e}"
    cols = set(tables["runtime_instances"].get("columns", []))
    illegal = cols - allowed
    if illegal:
        return (
            f"baseline contains non-public column(s): {sorted(illegal)}. "
            "Only seedable-public columns may be imported."
        )
    return None


@dataclass(frozen=True)
class BaselineRestoreResult:
    """Outcome of a registry baseline restore.

    ``ok`` True on success; otherwise ``detail`` carries a sachliche refusal/
    error reason (no UX prefix). ``fk_error`` flags a cross-DB client FK
    violation, which the CLI maps to a distinct exit code and the
    recovery orchestrator records in its panic marker. ``backup`` is the
    pre-restore backup path when one was written (the fail-closed pre-clear
    backup ran).
    """
    ok: bool
    detail: str
    instances: int = 0
    cleared: bool = False
    fk_error: bool = False
    backup: Optional[Path] = None


def restore_baseline_into(
    db_path: Optional[Path], source: Path,
    *, reconcile: bool = True,
) -> BaselineRestoreResult:
    """Restore the curated public baseline at ``source`` into the registry DB.

    The owner-validated registry seed-restore mechanic, reused
    both by the operator CLI (``cmd_import_baseline``) and by the
    recovery orchestrator's seed-fallback. ``persistence`` never imports this;
    the CLI layer injects it as the registry seed-restore callback.

    ``reconcile`` is an explicit parameter rather than something read off an
    argparse Namespace, because the recovery orchestrator calls this with no
    Namespace at all. It defaults to True: a restore rewrites every row, so the
    devices serving them are owed the restored release. The dev-root guard
    still applies, so a recovery on a dev lane converges nothing.

    Pre-restore guards (all before any write): source present + valid JSON,
    envelope/format, live L0 identity, schema present + exact version match.
    Restore runs through the validated tooling import (clear_first, atomic
    batch validation) behind a fail-closed pre-backup. last_updated/
    registered_at are synthesized (one UTC timestamp per run) since they are
    runtime-never-seed and absent from the baseline.

    Structured: never raises on an expected fault; returns ``ok=False``. Only a
    genuinely unexpected import failure is caught and surfaced as a fault too,
    so a recovery caller can panic cleanly rather than crash.
    """
    if not source.exists():
        return BaselineRestoreResult(False, f"Baseline source not found: {source}")
    try:
        data = load_launch_json(source.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, CliFlagsShapeError) as e:
        return BaselineRestoreResult(False, f"Baseline is not valid JSON: {e}")

    envelope_fault = _check_baseline_envelope(data, source)
    if envelope_fault is not None:
        return BaselineRestoreResult(False, envelope_fault)

    with RegistryStore(db_path) as store:
        # Guard: live L0 identity (never restore into a swapped DB).
        identity = verify_identity(
            store.db_path, expected_role="registry", expected_owner="EC"
        )
        if not identity.ok:
            return BaselineRestoreResult(False, identity.reason)

        # Guard: schema present + exact version match. A seed restores data
        # into an existing schema; it does not bootstrap one.
        live_version = applied_schema_version(store.connection)
        if live_version is None:
            return BaselineRestoreResult(
                False,
                "registry schema not initialized (no _schema_version). "
                "Run `migrate up` first.",
            )
        base_version = data.get("schema_version")
        if base_version != live_version:
            return BaselineRestoreResult(
                False,
                "schema version mismatch.\n"
                f"  baseline: {base_version}\n"
                f"  live:     {live_version}\n"
                f"  source:   {source}\n"
                "  hint: bring code/migrations and the baseline to the same "
                "schema version before importing.",
            )

        # Build instances. Synthesize the two required runtime-never-seed
        # timestamps with one UTC value for the whole run.
        now_utc = datetime.now(timezone.utc).isoformat()
        rows = data["tables"]["runtime_instances"]["rows"]

        # A retired column reaches this loop only if someone edited the
        # baseline's schema_version past the guard above, so the mismatch
        # message would be actively misleading. Name the real cause instead
        # of letting RuntimeInstance raise TypeError on the first row.
        refusal = _retired_keys_refusal(rows, source)
        if refusal is not None:
            return BaselineRestoreResult(False, refusal)

        instances: list[RuntimeInstance] = []
        for row in rows:
            kwargs = dict(row)
            kwargs["last_updated"] = now_utc
            kwargs["registered_at"] = now_utc
            try:
                instances.append(RuntimeInstance(**kwargs))
            except TypeError as e:
                return BaselineRestoreResult(False, f"Bad baseline row: {e}")

        # Fail-closed pre-backup: no clear without a successful backup.
        backup = _auto_export(store, "pre_restore_baseline")
        if backup is None:
            return BaselineRestoreResult(
                False,
                "pre-restore backup failed; the registry was not cleared.",
            )

        try:
            tooling = _write_tooling(
                store,
                reconcile=reconcile,
            )
            result = tooling.import_instances(instances, clear_first=True)
        except ClientFKError as e:
            return BaselineRestoreResult(False, str(e), fk_error=True, backup=backup)
        except Exception as e:  # noqa: BLE001 - surface any import failure as a fault
            return BaselineRestoreResult(
                False, f"Error during baseline import: {e}", backup=backup
            )

    return BaselineRestoreResult(
        True,
        f"Baseline restored: {len(result.profile_ids)} instances "
        f"(cleared={result.cleared}) from {source}",
        instances=len(result.profile_ids),
        cleared=bool(result.cleared),
        backup=backup,
    )


def cmd_ingest_manifest(args: argparse.Namespace) -> int:
    """Ingest the BL-052 frozen launch manifest into the canonical columns.

    The manifest path is a required positional: there is no default,
    because a defaulted path lets a run ingest a manifest nobody named.
    Exit 0 when nothing was refused, 1 otherwise. A non-empty
    RESOLUTION_REQUIRED worklist is NOT a failure — it is the AP-5 list of
    facts BL-052 never evidenced.
    """
    with RegistryStore(args.db) as store:
        try:
            tooling = _write_tooling(
                store,
                reconcile=not getattr(args, "no_reconcile", False),
                governance_db=getattr(args, "governance_db", None),
            )
            report = ingest_launch_manifest(
                tooling, Path(args.manifest),
                profile_keys=args.profile or None,
                addendum_path=Path(args.addendum) if args.addendum else None,
            )
        except ManifestIngestError as e:
            print(f"Refusing ingest: {e}", file=sys.stderr)
            return 1
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1

    print(f"Manifest: {report.manifest_path}")
    for result in report.results:
        print()
        print(f"[{result.status}] {result.profile_key}")
        if result.reason:
            print(f"  reason: {result.reason}")
        if result.revision_before:
            print(f"  revision: {result.revision_before[:12]} -> "
                  f"{(result.revision_after or '')[:12]}")
        if result.written:
            for name in sorted(result.written):
                print(f"  set    {name} = {result.written[name]!r}")
        if result.nulled:
            print(f"  NULLed {', '.join(result.nulled)}")
        if result.sources:
            for name in sorted(result.sources):
                print(f"  source {name} <- {result.sources[name]}")
        if result.cli_flag_keys:
            print(f"  cli_flags: {', '.join(result.cli_flag_keys)}")
        if result.cli_flags_before != result.cli_flags_after:
            print(f"  cli_flags before: {result.cli_flags_before}")
            print(f"  cli_flags after : {result.cli_flags_after}")
        if result.projection_evidence:
            for name in sorted(result.projection_evidence):
                print(f"  PROJECTION_EVIDENCE {name} = "
                      f"{result.projection_evidence[name]!r}")
        if result.unrecorded_skipped:
            print(
                f"  UNRECORDED_SKIPPED: {', '.join(result.unrecorded_skipped)}"
            )
        if result.not_persisted:
            print(f"  NOT_PERSISTED: {', '.join(result.not_persisted)}")
        if result.unmapped:
            print(f"  UNMAPPED (escalate): {', '.join(result.unmapped)}")
        if result.resolution_required:
            print(f"  RESOLUTION_REQUIRED: {', '.join(result.resolution_required)}")

    print()
    print(
        f"written={len(report.written)} unchanged={len(report.unchanged)} "
        f"skipped={len(report.skipped)} refused={len(report.refused)}"
    )
    return 0 if report.ok else 1


def cmd_generate(args: argparse.Namespace) -> int:
    """Generate the client release (Agent Specs + lifecycle scripts).

    Reads canonical rows for one client and emits one Spec and one start
    script per profile, plus the family stop script. A profile whose
    emitter-required fields are NULL is REFUSED by name and field rather
    than generated with a substituted default — a file that looks
    launchable and is not is worse than no file.

    Exit 0 only when every selected profile generated. `--dry-run` runs
    every check and renders every byte without writing.
    """
    # One import, from the PACKAGE. Registration is the generator's own
    # business since BL-152 AP-4, so naming the emitter modules here would be
    # a second place that has to remember a third family exists.
    from os_organism.EC.registry.generator import (
        GenerationError,
        generate_client_release,
        verify_specs,
    )

    with RegistryStore(args.db) as store:
        rows = [
            inst for inst in store.list_instances()
            if inst.client_id == args.client
        ]
    if not rows:
        print(f"No rows for client '{args.client}'.", file=sys.stderr)
        return 1

    out_dir = Path(args.out)
    try:
        result = generate_client_release(
            rows, out_dir, client_id=args.client, dry_run=args.dry_run,
            local_composition=getattr(args, "local_composition", False),
            asset_manifests=tuple(Path(p).read_text(encoding="utf8") for p in getattr(args, "asset_manifest", ())),
        )
    except (GenerationError, OSError, UnicodeError) as e:
        print(f"Refusing release: {e}", file=sys.stderr)
        return 1

    mode = "DRY-RUN" if args.dry_run else "WRITE"
    print(f"Client: {args.client}  |  rows: {len(rows)}  |  mode: {mode}")
    print(f"Out:    {out_dir}")

    if result.generated_profiles:
        print()
        print(f"GENERATED ({len(result.generated_profiles)} profile(s)):")
        for profile_id in result.generated_profiles:
            print(f"  {profile_id}")
        for item in result.files:
            marker = "x" if item.executable else "-"
            print(f"    [{marker}] {item.path}  ({len(item.content)} bytes)")

    if result.notes:
        print()
        print("NOT PROJECTED (reported, never guessed onto a side):")
        for note in result.notes:
            print(f"  {note}")

    if result.refusals:
        print()
        print(f"REFUSED ({len(result.refusals)} profile(s)):")
        for refusal in result.refusals:
            print(f"  {refusal}")

    if not args.dry_run and result.files:
        print()
        print("VERIFY (real Device-Agent _validate_spec + resolver dry-run):")
        for check in verify_specs(out_dir):
            if check.valid:
                print(f"  OK   {check.filename}  argv={list(check.argv)}  "
                      f"script={check.script_name}")
            else:
                print(f"  FAIL {check.filename}: {check.error}", file=sys.stderr)
                return 1

    print()
    print(
        f"generated={len(result.generated_profiles)} "
        f"refused={len(result.refusals)} files={len(result.files)}"
    )
    return 0 if result.ok else 1


def cmd_import_baseline(args: argparse.Namespace) -> int:
    """CLI wrapper over ``restore_baseline_into``.

    Maps the structured result onto operator output + exit codes: 0 success,
    2 cross-DB client FK violation, 1 any other refusal/error.
    """
    outcome = restore_baseline_into(
        args.db, Path(args.source),
        reconcile=not getattr(args, "no_reconcile", False),
    )
    if outcome.backup is not None:
        print(f"Pre-restore backup: {outcome.backup}")
    if outcome.ok:
        print(outcome.detail)
        return 0
    if outcome.fk_error:
        print(f"Error: {outcome.detail}", file=sys.stderr)
        return 2
    print(f"Refusing import: {outcome.detail}", file=sys.stderr)
    return 1


# =====================================================================
# Argument parser
# =====================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m os_organism.EC.registry.cli",
        description="S0 Registry CLI — operator tool for runtime_instances",
    )
    parser.add_argument(
        "--db", type=Path, default=None,
        help="Custom DB path (default: standard location)",
    )
    parser.add_argument(
        "--governance-db", type=Path, default=None,
        help="MK governance.db the client foreign key is checked against "
             "(default: the governance DbSpec path)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Verbose logging",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- list ---
    subparsers.add_parser("list", help="List all runtime instances")

    # --- show ---
    show_p = subparsers.add_parser("show", help="Show instance detail")
    show_p.add_argument("profile_id", help="runtime_profile_id to show")

    # --- add-instance ---
    ai_p = subparsers.add_parser("add-instance", help="Register a new runtime instance")
    # Identity
    ai_p.add_argument("profile_id", help="runtime_profile_id (e.g. vllm-qwen32b-fp4)")
    ai_p.add_argument("model_id", help="Model handle (denormalized, e.g. nvidia/Qwen3-32B-FP4)")
    ai_p.add_argument("runtime", help="Runtime: vllm | tensorrt | ollama | sglang")
    ai_p.add_argument("--device", default="spark", help="Device (default: spark)")
    # Provider
    ai_p.add_argument("--client-id", dest="client_id", required=True,
                      help="Client slot ID (e.g. internal_2 for Spark) -- REQUIRED")
    # Container
    ai_p.add_argument("--image", help="Container image")
    ai_p.add_argument("--container-name", dest="container_name", help="Container name")
    ai_p.add_argument("--runtime-version", dest="runtime_version", help="Runtime version")
    # Network
    ai_p.add_argument("--endpoint", help="Endpoint URL")
    ai_p.add_argument("--health-url", dest="health_url", help="Health check URL")
    ai_p.add_argument("--port", type=int, help="Port number")
    # Lifecycle
    ai_p.add_argument("--start-script", dest="start_script", help="Start script name")
    ai_p.add_argument("--stop-script", dest="stop_script", help="Stop script name")
    # Capabilities
    ai_p.add_argument("--worker-capable", dest="worker_capable",
                      action="store_true", default=False,
                      help="Mark as worker-capable")
    ai_p.add_argument("--tool-parser", dest="tool_parser",
                      help="Tool/function-calling parser token (launch_schema.PARSER_TOKENS)")
    ai_p.add_argument("--reasoning-parser", dest="reasoning_parser",
                      help="Reasoning-channel parser token (launch_schema.PARSER_TOKENS)")
    # Sedcard
    ai_p.add_argument("--display-name", dest="display_name", help="Model display name")
    ai_p.add_argument("--family", help="Model family (e.g. Qwen3)")
    ai_p.add_argument("--params", help="Parameter count (e.g. 32B)")
    ai_p.add_argument("--quantization",
                      help="Canonical quantization token (launch_schema.CANONICAL_QUANTIZATIONS)")
    # Provenance
    ai_p.add_argument("--created-via", dest="created_via", default="admin_bootstrap",
                      choices=["assessment", "admin_bootstrap", "admin_hotfix", "migration"],
                      help="Provenance marker (default: admin_bootstrap)")
    ai_p.add_argument("--created-by", dest="created_by", help="Operator identifier")

    # --- update-instance ---
    up_p = subparsers.add_parser(
        "update-instance",
        help=("Admin correction of fields on an existing instance (raw patch; "
              "qualified data goes through intake-update)"))
    up_p.add_argument("profile_id", help="runtime_profile_id to update")
    # All updatable fields as optional flags. None = not in patch.
    up_p.add_argument("--device")
    up_p.add_argument("--client-id", dest="client_id")
    up_p.add_argument("--image", dest="image")
    up_p.add_argument("--container-name", dest="container_name")
    up_p.add_argument("--runtime-version", dest="runtime_version")
    up_p.add_argument("--endpoint")
    up_p.add_argument("--health-url", dest="health_url")
    up_p.add_argument("--port", type=int)
    up_p.add_argument("--start-script", dest="start_script")
    up_p.add_argument("--stop-script", dest="stop_script")
    up_p.add_argument("--worker-capable", dest="worker_capable",
                      type=lambda s: s.lower() in ("1", "true", "yes", "on"),
                      help="Boolean as 1|true|yes|on or 0|false|no|off")
    # Both are canonical launch columns the generator reads and
    # both were updatable in the store all along; only the operator-facing
    # flag was missing, so the single way to correct either was a hand-written
    # UPDATE against the live database.
    up_p.add_argument("--dtype", dest="dtype",
                      help="Compute dtype, e.g. bfloat16 (vLLM: required)")
    up_p.add_argument("--model-revision", dest="model_revision",
                      help="Artefact revision pinned on the command line")
    up_p.add_argument("--tool-parser", dest="tool_parser")
    up_p.add_argument("--reasoning-parser", dest="reasoning_parser")
    up_p.add_argument("--context-max-technical", dest="context_max_technical", type=int)
    up_p.add_argument("--context-ui-max", dest="context_ui_max", type=int)
    up_p.add_argument("--kv-cache-budget-max-technical",
                      dest="kv_cache_budget_max_technical", type=float)
    up_p.add_argument("--kv-cache-budget-ui-max",
                      dest="kv_cache_budget_ui_max", type=float)
    up_p.add_argument("--kv-cache-budget-default",
                      dest="kv_cache_budget_default", type=float,
                      help="FROZEN launch value for kv_cache_budget (D7). "
                           "Never derived from a ui_max ceiling.")
    up_p.add_argument("--kv-cache-dtype", dest="kv_cache_dtype")
    up_p.add_argument("--kv-cache-dtype-allowed", dest="kv_cache_dtype_allowed",
                      help="JSON array literal, e.g. '[\"fp8_e5m2\",\"auto\"]'")
    up_p.add_argument("--worker-status", dest="worker_status",
                      choices=["recommended", "supported", "experimental", "paused"])
    up_p.add_argument("--default-max-tokens", dest="default_max_tokens", type=int)
    up_p.add_argument("--default-temperature", dest="default_temperature", type=float)
    up_p.add_argument("--worker-context-limit", dest="worker_context_limit", type=int)
    up_p.add_argument("--cli-flags", dest="cli_flags", help="JSON object literal")
    up_p.add_argument("--quirks", dest="quirks", help="JSON object literal")
    up_p.add_argument("--display-name", dest="display_name")
    up_p.add_argument("--family")
    up_p.add_argument("--params")
    up_p.add_argument("--quantization")

    # --- intake ---
    itk_p = subparsers.add_parser(
        "intake",
        help="Register a runtime instance from a validated launch-parameter file",
    )
    itk_p.add_argument(
        "file", type=Path,
        help=(
            "JSON or YAML file holding ONE object whose keys are "
            "runtime_instances column names; cli_flags as an object"
        ),
    )
    itk_p.add_argument(
        "--created-via", dest="created_via", required=True,
        choices=list(INTAKE_CREATED_VIA),
        help=(
            "Provenance marker. Never read from the file: naming it in the "
            "file is a non-writable-key refusal"
        ),
    )

    itk_p.add_argument("--confirmed-handoff", action="store_true", help=argparse.SUPPRESS)

    # --- intake-update ---
    itu_p = subparsers.add_parser(
        "intake-update",
        help="Update an existing runtime instance from a validated launch-parameter file",
    )
    itu_p.add_argument(
        "file", type=Path,
        help=(
            "JSON or YAML file holding ONE object: runtime_profile_id plus the "
            "columns to change (null clears); checked like intake"
        ),
    )

    # --- delete-instance ---
    del_p = subparsers.add_parser("delete-instance",
                                   help="Delete an instance (auto pre-backup)")
    del_p.add_argument("profile_id", help="runtime_profile_id to delete")

    # --- export ---
    exp_p = subparsers.add_parser("export", help="Export Registry to JSON")
    exp_p.add_argument("--output", help="Output file path (default: stdout)")

    # --- import ---
    imp_p = subparsers.add_parser("import", help="Import Registry from JSON (clears existing)")
    imp_p.add_argument("--source", required=True, help="Source JSON file")

    # --- import-baseline ---
    imb_p = subparsers.add_parser(
        "import-baseline",
        help="Restore the curated public baseline (pre-restore guards + backup)",
    )
    imb_p.add_argument(
        "--source", type=Path, default=_BASELINE_PATH,
        help="Baseline JSON (default: the configured registry baseline)",
    )

    ing_p = subparsers.add_parser(
        "ingest-manifest",
        help="Ingest a frozen launch manifest into the canonical launch columns",
    )
    ing_p.add_argument(
        "manifest", type=Path,
        help="Path to the frozen launch manifest YAML (no default, by design)",
    )
    ing_p.add_argument(
        "--profile", action="append", default=[],
        help="Restrict to this profile_key (repeatable)",
    )
    ing_p.add_argument(
        "--addendum", type=Path, default=None,
        help=(
            "Additive BL-050 evidence overlay YAML. Fills only facts the base "
            "manifest marks UNRECORDED; never overrides the base"
        ),
    )

    # Registered on every subcommand that performs a
    # sanctioned generator-relevant write, rather than globally, because the
    # read-only commands would then advertise an opt-out from something they
    # never do.
    for writer in (ai_p, itk_p, itu_p, up_p, del_p, imp_p, imb_p, ing_p):
        writer.add_argument(
            "--no-reconcile", action="store_true",
            help=(
                "Skip the post-commit profile reconciliation. The write still "
                "commits; converge later with "
                "`python -m os_organism.EC.profiles reconcile --all`"
            ),
        )
        writer.add_argument(
            "--allow-dev-root", action="store_true",
            help=(
                "Accepted for compatibility and has NO effect: the "
                "reconciliation mutates a device only from the active "
                "production release; nothing overrides that"
            ),
        )

    gen_p = subparsers.add_parser(
        "generate",
        help="Generate the client release (Agent Specs + lifecycle scripts)",
    )
    gen_p.add_argument(
        "--client", required=True,
        help="client_id whose rows are generated",
    )
    gen_p.add_argument(
        "--out", type=Path, required=True,
        help="Release output directory",
    )
    gen_p.add_argument("--asset-manifest", action="append", default=[],
                       help="Expected JSON manifest for local composition (repeat per binding)")
    gen_p.add_argument("--local-composition", action="store_true",
                       help="Render guarded composed artifacts for local inspection only")
    gen_p.add_argument(
        "--dry-run", dest="dry_run", action="store_true",
        help="Run every check and render every byte, write nothing",
    )

    return parser


# =====================================================================
# Main entry point
# =====================================================================

def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    dispatch = {
        "list": cmd_list,
        "show": cmd_show,
        "add-instance": cmd_add_instance,
        "intake": cmd_intake,
        "intake-update": cmd_intake_update,
        "update-instance": cmd_update_instance,
        "delete-instance": cmd_delete_instance,
        "export": cmd_export,
        "import": cmd_import,
        "import-baseline": cmd_import_baseline,
        "ingest-manifest": cmd_ingest_manifest,
        "generate": cmd_generate,
    }

    if getattr(args, "confirmed_handoff", False):
        from ._handoff import intake

        if args.created_via != "assessment" or args.no_reconcile:
            parser.error("handoff requires Assessment intake with reconciliation")
        return intake(args.db, args.governance_db, args.file)

    handler = dispatch.get(args.command)
    if handler is None:
        parser.print_help()
        return 1

    # Every store is opened inside a handler, and every open refusal is raised
    # before a connection exists: one typed line, exit 1, nothing written.
    try:
        return handler(args)
    except OPEN_REFUSALS as refusal:
        path = getattr(refusal, "db_path", None) or getattr(refusal, "path", "")
        print(
            f"{args.command} | REFUSED | {refusal.code} | {path} {refusal.detail}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
