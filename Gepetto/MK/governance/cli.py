# ---
# Header_Standard: "V1.4"
# Title: "MK Governance CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Cli"
# FilePath: "Gepetto/MK/governance/cli.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Operator CLI for MK/governance.db. Subcommands: client list/show
#   (read, via MKStore) and client set-name/set-approval/set-limits/
#   set-authz/clear (write, via GovernanceTooling).
# DocID: "bca6510a0a0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.MK.Governance.Models"
# DependsOn: []
# ---

"""MK Governance CLI — ``python -m Gepetto.MK.governance <group> <command> ...``.

Design decisions (mirrored from ``persistence/cli.py`` unless noted):

  - ``main(argv=None, *, store=None, tooling=None) -> int`` with DI —
    tests pass fakes, production builds defaults from ``--db-path``.
  - Exit codes: ``0`` success, ``1`` operational failure
    (ValueError / FileNotFoundError / RuntimeError from store/tooling,
    also 'slot not found' on ``show``), ``2`` usage error. Two paths
    reach ``2``: argparse errors raise ``SystemExit(2)`` inside
    ``parse_args``; handler-level mutex violations in ``set-name``
    use ``return 2`` — tests must distinguish.
  - No JSON: operator tooling; other services use ``MKStore`` directly.
  - ``--actor`` (default ``"operator"``) is recorded in ``updated_by``
    on every write.
  - ``client list`` defaults to ALL 7 slots (operator-facing, not
    UI-projection); ``--visible-only`` filters to ``visible_in_ui = 1``.
  - ``client set-authz`` accepts short flag names (``worker``,
    ``governance``, ``registry``) mapped to the DB column
    names internally. The tooling-layer whitelist still governs which
    column names are SQL-safe.
  - ``set-name`` accepts a positional value or ``--clear`` (mutually
    exclusive, enforced at handler level because argparse's native
    mutex for optional positionals is fragile).

Error output: ``error: <message>`` on stderr, no DB-name prefix
(single-DB tool). Store/tooling exceptions propagate into ``main``'s
try block and surface as the one-line error.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from Gepetto.MK.governance.authz_manifest import DEFAULT_MANIFEST_PATH
from Gepetto.MK.governance.identity import BindingKind, BindingSpec, ClientKind
from Gepetto.MK.governance.models import Client
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.MK.governance.topology_apply import (
    TEMPLATE_ONLY_MARKER,
    load_and_apply_topology,
)
from Gepetto.MK.governance.topology_local import (
    DEFAULT_TOPOLOGY_PATH,
    load_client_topology,
)
from Gepetto.persistence.cli import make_auto_snapshot_hook

_MODULE_DIR = Path(__file__).resolve().parent
_DEFAULT_DB_PATH = _MODULE_DIR / "data" / "governance.db"


# ==========================================================================
# Short-name mapping for set-authz
# ==========================================================================


# Operator-facing short names for the authz flags. The tooling
# layer enforces the canonical column-name whitelist; this mapping
# translates CLI ergonomics to the DB schema.
_AUTHZ_SHORT: dict[str, str] = {
    "worker": "worker_authorized",
    "governance": "governance_authorized",
    "registry": "registry_authorized",
}


# ==========================================================================
# Formatting helpers
# ==========================================================================


def _parse_on_off(value: Optional[str]) -> Optional[bool]:
    """Map ``on``/``off``/``None`` to ``True``/``False``/``None``; raise on else.

    Public helper — silently coercing unknown strings to ``False`` would
    be a trap, so it raises rather than defaulting.
    """
    if value is None:
        return None
    if value == "on":
        return True
    if value == "off":
        return False
    raise ValueError(f"expected 'on' or 'off', got {value!r}")


def _format_bool(value: bool) -> str:
    """``1`` / ``0`` string form, matching DB storage."""
    return "1" if value else "0"


def _format_none(value) -> str:
    """NULL columns render as ``-``."""
    return "-" if value is None else str(value)


def _format_authz_short(client: Client) -> str:
    """Comma-joined short names of enabled authz flags, or ``-`` if none."""
    flags = []
    if client.worker_authorized:
        flags.append("worker")
    if client.governance_authorized:
        flags.append("gov")
    if client.registry_authorized:
        flags.append("reg")
    return ",".join(flags) if flags else "-"


def _format_list_line(client: Client) -> str:
    """One-line summary per slot, pipe-delimited.

    read/write approvals share one segment (one concept) and live in
    ``list`` so the common "are auto-approvals on?" needs no ``show``.
    """
    display = client.display_name if client.display_name else "(empty)"
    return (
        f"{client.client_id} | {client.client_type} "
        f"| status={client.status} "
        f"| visible={_format_bool(client.visible_in_ui)} "
        f"| read={_format_bool(client.read_auto_approve)} "
        f"write={_format_bool(client.write_auto_approve)} "
        f"| authz={_format_authz_short(client)} "
        f"| {display}"
    )


def _format_show_block(client: Client) -> str:
    """Multi-line field dump for ``show <slot>``. Colon-aligned."""
    lines = [
        f"client_id:              {client.client_id}",
        f"display_name:           {_format_none(client.display_name)}",
        f"client_type:            {client.client_type}",
        f"client_kind:            {client.client_kind}",
        f"status:                 {client.status}",
        f"visible_in_ui:          {_format_bool(client.visible_in_ui)}",
        f"max_lines:              {_format_none(client.max_lines)}",
        f"max_bytes:              {_format_none(client.max_bytes)}",
        f"read_auto_approve:      {_format_bool(client.read_auto_approve)}",
        f"write_auto_approve:     {_format_bool(client.write_auto_approve)}",
        f"worker_authorized:      {_format_bool(client.worker_authorized)}",
        f"governance_authorized:  {_format_bool(client.governance_authorized)}",
        f"registry_authorized:    {_format_bool(client.registry_authorized)}",
        f"description:            {_format_none(client.description)}",
    ]
    return "\n".join(lines)


# ==========================================================================
# Command handlers
# ==========================================================================


def cmd_client_list(args: argparse.Namespace, store: MKStore) -> int:
    clients = store.list_clients(
        visible_only=args.visible_only, status=args.status
    )
    for client in clients:
        print(_format_list_line(client))
    return 0


def _parse_bindings(raw: Optional[list[str]]) -> list[BindingSpec]:
    """Parse repeatable ``--bind kind:value`` into ``BindingSpec``.

    Splits on FIRST ``:`` so IPv6 (``ip_allowlist:::1``) survives;
    reserved crypto ``BindingKind``s raise ``ValueError`` here.
    """
    specs: list[BindingSpec] = []
    for item in raw or []:
        kind_str, sep, value = item.partition(":")
        if not sep or not value:
            raise ValueError(
                f"malformed --bind {item!r}; expected 'kind:value'"
            )
        specs.append(BindingSpec(BindingKind(kind_str), value))
    return specs


def cmd_client_create(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Create a client + its bindings atomically (validation in the store)."""
    tooling.create_client(
        args.client_id,
        ClientKind(args.kind),
        _parse_bindings(args.bind),
        display_name=args.display_name,
        actor=args.actor,
    )
    return 0


def cmd_client_deactivate(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Soft-delete a client (status -> inactive; internal_0 protected)."""
    tooling.deactivate_client(args.client_id, actor=args.actor)
    return 0


def cmd_client_show(args: argparse.Namespace, store: MKStore) -> int:
    client = store.get_client(args.slot)
    if client is None:
        print(f"error: slot {args.slot!r} not found", file=sys.stderr)
        return 1
    print(_format_show_block(client))
    return 0


def cmd_client_set_name(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Set or clear ``display_name``.

    Mutex is validated manually — argparse's native mutex for
    ``nargs='?'`` optional positionals is unreliable.
    """
    if args.clear and args.name is not None:
        print(
            "error: cannot combine a name argument with --clear",
            file=sys.stderr,
        )
        return 2
    if not args.clear and args.name is None:
        print(
            "error: must provide either a name or --clear",
            file=sys.stderr,
        )
        return 2
    new_name = None if args.clear else args.name
    tooling.set_display_name(args.slot, new_name, actor=args.actor)
    return 0


def cmd_client_set_approval(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Update ``read_auto_approve`` and/or ``write_auto_approve``.

    Tooling is the sole validator (rejects all-``None``); CLI does not
    pre-check.
    """
    tooling.set_approval(
        args.slot,
        read=_parse_on_off(args.read),
        write=_parse_on_off(args.write),
        actor=args.actor,
    )
    # BL-095 AP-4 (DD-3): on a write->ON flip, remind the operator that
    # auto-approve is a birth-gate for NEW requests only -- existing pendings
    # are untouched and stay manual. Static hint (no live count): MK governance
    # has no visibility into the pending_writes store (access.db is EC/M2-owned;
    # a cross-domain read would violate ownership). The Governance panel shows
    # the live per-client count.
    if args.write == "on":
        print(
            "Auto-approve applies to new requests only; existing pendings "
            "remain manual - check the Governance panel for counts."
        )
    return 0


def cmd_client_set_visible(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Set visible_in_ui for a slot (``internal_0`` rejected by tooling)."""
    tooling.set_visible(
        args.slot,
        _parse_on_off(args.state),
        actor=args.actor,
    )
    return 0


def cmd_client_set_limits(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Update ``max_lines`` / ``max_bytes``.

    Tooling is the sole validator (all-``None`` and negatives); CLI
    does not pre-check.
    """
    tooling.set_limits(
        args.slot,
        max_lines=args.max_lines,
        max_bytes=args.max_bytes,
        actor=args.actor,
    )
    return 0


def cmd_client_set_authz(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Set one authz flag by short name (mapped to DB column internally)."""
    full_flag = _AUTHZ_SHORT[args.flag]
    value = args.value == "on"
    tooling.set_authz_flag(args.slot, full_flag, value, actor=args.actor)
    return 0


def cmd_client_clear(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Reset occupant data for a slot (``internal_0`` is rejected by tooling)."""
    tooling.clear_slot(args.slot, actor=args.actor)
    return 0


def cmd_inspect_schema(
    args: argparse.Namespace, db_path: Path
) -> int:
    """Dump ``PRAGMA table_info(<table>)`` as a pipe-delimited table.

    Operator surface for verifying schema state across migrations
    (default table ``clients``); no logic beyond the PRAGMA dump.
    """
    import sqlite3
    from contextlib import closing

    if not db_path.exists():
        print(
            f"error: governance.db not found at {db_path}",
            file=sys.stderr,
        )
        return 1

    with closing(sqlite3.connect(str(db_path))) as conn:
        rows = conn.execute(
            f"PRAGMA table_info({args.table})"
        ).fetchall()

    if not rows:
        print(
            f"error: table {args.table!r} not found in {db_path}",
            file=sys.stderr,
        )
        return 1

    # PRAGMA table_info columns: cid | name | type | notnull | dflt_value | pk
    print(f"Table: {args.table}")
    print("column | type | not_null | default | pk")
    print("-" * 60)
    for row in rows:
        _cid, name, ctype, notnull, dflt, pk = row
        print(
            f"{name} | {ctype or '-'} | {notnull} "
            f"| {dflt if dflt is not None else '-'} | {pk}"
        )
    return 0


def cmd_apply_topology(args: argparse.Namespace, db_path: Path) -> int:
    """Provision governance.db from ``client_topology.local.json`` (stages 2+3).

    Applies topology (create/replace bindings + workspace_root) then the
    authz manifest (sole grant step); surfaces created/replaced clients,
    authz warnings, the ``LOCAL_TOPOLOGY_TEMPLATE_ONLY`` marker, and an
    ``internal_2``-missing warning before the registry-import step.
    ``--check`` is read-only: marker + declared roster, applies nothing.
    """
    topology_path = (
        Path(args.topology_path) if args.topology_path else DEFAULT_TOPOLOGY_PATH
    )
    manifest_path = (
        Path(args.manifest_path) if args.manifest_path else DEFAULT_MANIFEST_PATH
    )

    if args.check:
        topo = load_client_topology(topology_path)
        print(f"topology source: {topo.source_path}")
        if topo.template_only:
            print(
                f"[{TEMPLATE_ONLY_MARKER}] live topology file absent; showing "
                f"bootstrap-only template. Provision {topology_path} to declare "
                f"this machine's active roster."
            )
        clients = ", ".join(c.client_id for c in topo.clients) or "(none)"
        print(f"declared clients: {clients}")
        return 0

    report = load_and_apply_topology(
        db_path=db_path,
        topology_path=topology_path,
        manifest_path=manifest_path,
        actor=args.actor,
        snapshot_hook=make_auto_snapshot_hook("governance", db_path),
    )
    print(f"topology source: {report.source_path}")
    if report.template_only:
        print(
            f"[{TEMPLATE_ONLY_MARKER}] live topology file absent; applied "
            f"bootstrap-only template. Provision {topology_path} to declare "
            f"this machine's active roster."
        )
    print(f"created:  {', '.join(report.created) or '(none)'}")
    print(f"replaced: {', '.join(report.replaced) or '(none)'}")
    print(
        f"workspace_root set: "
        f"{', '.join(report.workspace_roots_set) or '(none)'}"
    )
    for w in report.authz_warnings:
        print(f"authz warning: {w}")
    if not report.internal_2_present:
        print(
            "[WARN] internal_2 absent after apply -- the registry baseline "
            "import (recovery step 4) will FK-fail until it is provisioned."
        )
    return 0


# ==========================================================================
# Argparse
# ==========================================================================


def _add_actor_arg(parser: argparse.ArgumentParser) -> None:
    """``--actor`` is shared by every write subcommand; read commands skip it."""
    parser.add_argument(
        "--actor",
        default="operator",
        metavar="NAME",
        help="Identity recorded in updated_by (default: 'operator').",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.MK.governance",
        description=(
            "MK Governance CLI — manage MK/governance.db client rows. "
            "Operator tool; other services use MKStore as a Python library."
        ),
    )
    parser.add_argument(
        "--db-path",
        default=None,
        metavar="PATH",
        help=(
            f"Path to governance.db (default: {_DEFAULT_DB_PATH})."
        ),
    )

    # Two levels of subparsers: group 'client', then commands within.
    group_subs = parser.add_subparsers(dest="group", required=True)
    p_client = group_subs.add_parser(
        "client", help="Client slot management."
    )
    client_subs = p_client.add_subparsers(dest="command", required=True)

    # --- client list ------------------------------------------------------
    p_list = client_subs.add_parser(
        "list",
        help="List clients (filter with --visible-only / --status).",
        description=(
            "List clients. Default: all. --visible-only filters to "
            "visible_in_ui = 1; --status filters by lifecycle status."
        ),
    )
    p_list.add_argument(
        "--visible-only",
        action="store_true",
        help="Show only clients with visible_in_ui = 1.",
    )
    p_list.add_argument(
        "--status",
        choices=["active", "inactive"],
        default=None,
        help="Filter by lifecycle status.",
    )

    # --- client create-client ---------------------------------------------
    p_create = client_subs.add_parser(
        "create-client",
        help="Create a new client + bindings (atomic).",
        description=(
            "Create a client row and its client_bindings in one transaction. "
            "At least one valid --bind is required. binding_kind must be "
            "ip_allowlist or process_anchor (reserved kinds are refused)."
        ),
    )
    p_create.add_argument("client_id", help="e.g. internal_4 / external_4.")
    p_create.add_argument(
        "--kind", required=True, choices=["internal", "external"],
        help="client_kind (must match the client_id prefix).",
    )
    p_create.add_argument(
        "--bind", action="append", metavar="KIND:VALUE",
        help="Binding, repeatable for 1:N. e.g. ip_allowlist:127.0.0.1",
    )
    p_create.add_argument("--display-name", default=None, help="Optional display name.")
    _add_actor_arg(p_create)

    # --- client deactivate ------------------------------------------------
    p_deactivate = client_subs.add_parser(
        "deactivate",
        help="Soft-delete a client (status -> inactive).",
        description=(
            "Flip status to inactive; the row is never removed. internal_0 "
            "is protected (self-lockout guard)."
        ),
    )
    p_deactivate.add_argument("client_id", help="Client ID to deactivate.")
    _add_actor_arg(p_deactivate)

    # --- client show ------------------------------------------------------
    p_show = client_subs.add_parser(
        "show",
        help="Show full field dump for one slot.",
    )
    p_show.add_argument("slot", help="Slot ID (e.g. external_1, internal_2).")

    # --- client set-name --------------------------------------------------
    p_set_name = client_subs.add_parser(
        "set-name",
        help="Set or clear display_name.",
        description=(
            "Set display_name to a string, or clear it with --clear. "
            "Exactly one of <n> or --clear is required."
        ),
    )
    p_set_name.add_argument("slot", help="Slot ID.")
    p_set_name.add_argument(
        "name",
        nargs="?",
        default=None,
        help="New display_name (omit when using --clear).",
    )
    p_set_name.add_argument(
        "--clear",
        action="store_true",
        help="Set display_name to NULL.",
    )
    _add_actor_arg(p_set_name)

    # --- client set-approval ---------------------------------------------
    p_set_approval = client_subs.add_parser(
        "set-approval",
        help="Set read/write auto-approval flags.",
        description=(
            "Update read_auto_approve and/or write_auto_approve. At least "
            "one of --read / --write must be given."
        ),
    )
    p_set_approval.add_argument("slot", help="Slot ID.")
    p_set_approval.add_argument(
        "--read",
        choices=["on", "off"],
        default=None,
        help="Set read_auto_approve.",
    )
    p_set_approval.add_argument(
        "--write",
        choices=["on", "off"],
        default=None,
        help="Set write_auto_approve.",
    )
    _add_actor_arg(p_set_approval)

    # --- client set-visible ----------------------------------------------
    p_set_visible = client_subs.add_parser(
        "set-visible",
        help="Set Governance-tab visibility (visible_in_ui).",
        description=(
            "Set visible_in_ui on the clients row. internal_0 is rejected "
            "(bootstrap slot must stay invisible)."
        ),
    )
    p_set_visible.add_argument("slot", help="Slot ID.")
    p_set_visible.add_argument("state", choices=["on", "off"])
    _add_actor_arg(p_set_visible)

    # --- client set-limits -----------------------------------------------
    p_set_limits = client_subs.add_parser(
        "set-limits",
        help="Update output limits.",
        description=(
            "Update max_lines / max_bytes. At least one of the two must "
            "be given. Negative values are rejected."
        ),
    )
    p_set_limits.add_argument("slot", help="Slot ID.")
    p_set_limits.add_argument(
        "--max-lines",
        type=int,
        default=None,
        metavar="N",
        help="Update max_lines.",
    )
    p_set_limits.add_argument(
        "--max-bytes",
        type=int,
        default=None,
        metavar="N",
        help="Update max_bytes.",
    )
    _add_actor_arg(p_set_limits)

    # --- client set-authz -------------------------------------------------
    p_set_authz = client_subs.add_parser(
        "set-authz",
        help="Set one authz flag.",
        description=(
            "Set one authz flag. Short names are mapped to "
            "DB column names internally."
        ),
    )
    p_set_authz.add_argument("slot", help="Slot ID.")
    p_set_authz.add_argument(
        "flag",
        choices=sorted(_AUTHZ_SHORT.keys()),
        help="Authz flag short name (worker, governance, registry).",
    )
    p_set_authz.add_argument(
        "value",
        choices=["on", "off"],
        help="New flag value.",
    )
    _add_actor_arg(p_set_authz)

    # --- client clear -----------------------------------------------------
    p_clear = client_subs.add_parser(
        "clear",
        help="Reset occupant data for a slot (internal_0 is protected).",
        description=(
            "Reset display_name, approvals, limits, "
            "description to seed defaults. Structural columns (type, "
            "visible_in_ui, authz flags) are preserved. internal_0 is "
            "rejected by the tooling layer."
        ),
    )
    p_clear.add_argument("slot", help="Slot ID.")
    _add_actor_arg(p_clear)

    # ----------------------------------------------------------------------
    # Top-level: inspect-schema — no sub-subcommands
    # ----------------------------------------------------------------------
    p_inspect = group_subs.add_parser(
        "inspect-schema",
        help=(
            "Dump PRAGMA table_info for a table in governance.db."
        ),
        description=(
            "Operator-facing schema inspection. Default table is "
            "'clients'. Use --table to inspect another table. Output "
            "is pipe-delimited: column | type | not_null | default | pk."
        ),
    )
    p_inspect.add_argument(
        "--table",
        default="clients",
        metavar="NAME",
        help="Table to inspect (default: clients).",
    )

    # ----------------------------------------------------------------------
    # Top-level: apply-topology — no sub-subcommands
    # ----------------------------------------------------------------------
    p_apply = group_subs.add_parser(
        "apply-topology",
        help=(
            "Provision governance.db from client_topology.local.json "
            "(stages 2+3 of the recovery chain)."
        ),
        description=(
            "Apply the machine-local topology (create missing clients, replace "
            "existing bindings, set workspace_root) then the authz manifest "
            "(the sole grant step). Missing live file falls back to the "
            "bootstrap-only template and prints LOCAL_TOPOLOGY_TEMPLATE_ONLY. "
            "Does NOT run seed (stage 1) or the registry import (stage 4). "
            "Use --check for a read-only marker/roster view."
        ),
    )
    p_apply.add_argument(
        "--check",
        action="store_true",
        help="Read-only: show the template-only marker + declared roster; "
             "apply nothing.",
    )
    p_apply.add_argument(
        "--topology-path",
        default=None,
        metavar="PATH",
        help="Path to client_topology.local.json (default: "
             "<module>/config/client_topology.local.json).",
    )
    p_apply.add_argument(
        "--manifest-path",
        default=None,
        metavar="PATH",
        help="Path to authz_manifest.json (default: "
             "<module>/authz_manifest.json).",
    )
    _add_actor_arg(p_apply)

    return parser


# ==========================================================================
# Entry point
# ==========================================================================


def main(
    argv: Optional[list[str]] = None,
    *,
    store: Optional[MKStore] = None,
    tooling: Optional[GovernanceTooling] = None,
) -> int:
    """CLI entry point.

    ``store``/``tooling`` are injected in tests; production lazily builds
    them from ``--db-path`` (read commands need store, writes need
    tooling). Returns ``0`` success / ``1`` operational failure / ``2``
    usage error.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    db_path = Path(args.db_path) if args.db_path else _DEFAULT_DB_PATH

    # Read commands need store; write commands need tooling. Lazy
    # instantiation keeps --help and argparse errors cheap (no DB touch).
    _READ_COMMANDS = {"list", "show"}

    try:
        if args.group == "inspect-schema":
            # inspect-schema does not need store or tooling — it opens
            # its own short-lived sqlite connection. Pass the resolved
            # db_path so the test/DI surface stays consistent with
            # other commands.
            return cmd_inspect_schema(args, db_path)

        if args.group == "apply-topology":
            # apply-topology builds its own store/tooling from db_path
            # (via load_and_apply_topology) — like inspect-schema it does
            # not use the injected DI handles.
            return cmd_apply_topology(args, db_path)

        # args.group == "client" (only other registered group).
        if args.command in _READ_COMMANDS:
            s = store if store is not None else MKStore(db_path)
            if args.command == "list":
                return cmd_client_list(args, s)
            if args.command == "show":
                return cmd_client_show(args, s)
        else:
            t = tooling if tooling is not None else GovernanceTooling(
                db_path,
                snapshot_hook=make_auto_snapshot_hook("governance", db_path),
            )
            if args.command == "create-client":
                return cmd_client_create(args, t)
            if args.command == "deactivate":
                return cmd_client_deactivate(args, t)
            if args.command == "set-name":
                return cmd_client_set_name(args, t)
            if args.command == "set-approval":
                return cmd_client_set_approval(args, t)
            if args.command == "set-visible":
                return cmd_client_set_visible(args, t)
            if args.command == "set-limits":
                return cmd_client_set_limits(args, t)
            if args.command == "set-authz":
                return cmd_client_set_authz(args, t)
            if args.command == "clear":
                return cmd_client_clear(args, t)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    # Unreachable: argparse ``required=True`` on both subparsers.
    parser.print_help(sys.stderr)
    return 2
