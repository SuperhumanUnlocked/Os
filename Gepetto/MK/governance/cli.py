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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Operator CLI for MK/governance.db. Subcommands: client list/show
#   (read, via MKStore) and client set-name/set-approval/set-profile/
#   set-limits/set-authz/clear (write, via GovernanceTooling).
#   Top-level migrate-from-yaml imports clients.yaml +
#   access.db.client_settings atomically (A-6).
# DocID: "bca6510a0a0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.MK.Governance.Models"
# DependsOn: []
# ---

"""MK Governance CLI — ``python -m Gepetto.MK.governance <group> <command> ...``.

Subcommands (Concept §3.10 + A-4/A-5/A-6 execution decisions):

  client list [--visible-only]
  client show <slot>
  client set-name     <slot> (<n> | --clear)  [--actor NAME]
  client set-approval <slot> [--read on|off] [--write on|off]  [--actor NAME]
  client set-profile  <slot> (<profile_id> | --clear)  [--actor NAME]
  client set-limits   <slot> [--max-lines N] [--max-bytes N] [--allow-full-file on|off]  [--actor NAME]
  client set-authz    <slot> <flag> <on|off>  [--actor NAME]
  client clear        <slot>  [--actor NAME]

  migrate-from-yaml   [--yaml PATH] [--access-db PATH] [--dry-run]  [--actor NAME]

Global: ``--db-path PATH`` (default: ``<module>/data/governance.db``).

Design decisions mirrored from ``persistence/cli.py`` (unless noted):

  - argparse, stdlib only. No click/typer.
  - ``main(argv=None, *, store=None, tooling=None) -> int`` with DI —
    tests pass fakes, production uses defaults built from ``--db-path``.
  - Exit codes: ``0`` success, ``1`` operational failure
    (ValueError / FileNotFoundError / RuntimeError from store/tooling,
    also 'slot not found' on ``show``), ``2`` usage error. Two paths
    reach ``2``: argparse errors (unknown command, missing argument,
    choice violation) raise ``SystemExit(2)`` from inside
    ``parse_args``; handler-level mutex violations in ``set-name`` /
    ``set-profile`` use ``return 2``. Tests must distinguish.
  - Output is plain text, pipe-delimited for ``list``, colon-aligned
    block for ``show``. No JSON — the CLI is operator tooling; other
    services use ``MKStore`` directly as a Python library.
  - Booleans stored as ``1``/``0`` in DB are displayed as ``1``/``0``
    (no stringification to ``true``/``false``).
  - ``NULL`` columns render as ``-``; empty ``display_name`` in
    ``list`` renders as ``(empty)``.
  - ``--actor`` defaults to ``"operator"``. Operator identity is
    recorded in ``updated_by`` on every write.
  - ``client list`` defaults to ALL 7 slots — CLI is operator-facing,
    not UI-projection. ``--visible-only`` filters to ``visible_in_ui = 1``.
  - ``client set-authz`` accepts short flag names (``ollama``,
    ``worker``, ``governance``, ``registry``) mapped to the DB column
    names internally. Short names match Concept §3.10's example
    wording and reduce operator typing. The tooling-layer whitelist
    still governs which column names are SQL-safe.
  - ``set-name`` and ``set-profile`` accept either a positional value
    or ``--clear`` (mutually exclusive, enforced at handler level
    because argparse's native mutex support for optional positionals
    is fragile).

Error output format: ``error: <message>`` on stderr, no prefix DB name
(single-DB tool). Operational exceptions from store/tooling propagate
into the ``main`` try block and surface as the one-line error.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from Gepetto.MK.governance.bootstrap import pre_fill_workspace_root_bl051
from Gepetto.MK.governance.models import Client
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling

# Resolution: cli.py sits at <repo>/Gepetto/MK/governance/cli.py.
# The live DB sits at <repo>/Gepetto/MK/governance/data/governance.db.
_MODULE_DIR = Path(__file__).resolve().parent
_DEFAULT_DB_PATH = _MODULE_DIR / "data" / "governance.db"

# migrate-from-yaml operator defaults (A-6 / Q8). Both paths resolve
# relative to the repository root so the CLI behaves identically
# regardless of the operator's CWD. Either can be overridden with
# --yaml / --access-db.
_REPO_ROOT = _MODULE_DIR.parent.parent.parent  # .../governance -> .../MK -> Gepetto -> repo
_DEFAULT_YAML_PATH = (
    _REPO_ROOT / "Gepetto" / "MK" / "policies" / "clients.yaml"
)
_DEFAULT_ACCESS_DB_PATH = (
    _REPO_ROOT / "Gepetto" / "EC" / "file_service" / "data" / "access.db"
)

# pre-fill-workspace-root-bl051 default (BL-051 AP-1). Reads the legacy
# global workspace.root from S1's service.yaml. Operator can override
# with --service-yaml.
_DEFAULT_SERVICE_YAML_PATH = (
    _REPO_ROOT / "Gepetto" / "EC" / "file_service"
    / "config" / "service.yaml"
)


# ==========================================================================
# Short-name mapping for set-authz
# ==========================================================================


# Operator-facing short names for the four authz flags. The tooling
# layer enforces the canonical column-name whitelist; this mapping
# translates CLI ergonomics to the DB schema.
_AUTHZ_SHORT: dict[str, str] = {
    "ollama": "ollama_authorized",
    "worker": "worker_authorized",
    "governance": "governance_authorized",
    "registry": "registry_authorized",
}


# ==========================================================================
# Formatting helpers
# ==========================================================================


def _parse_on_off(value: Optional[str]) -> Optional[bool]:
    """Map argparse ``on`` / ``off`` / ``None`` to ``True`` / ``False`` / ``None``.

    Raises ``ValueError`` on any other input. The CLI path is already
    protected by ``argparse choices=["on", "off"]``, but this helper is
    public and may be called directly from tests or future handlers —
    silently coercing unknown strings to ``False`` would be a trap.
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
    if client.ollama_authorized:
        flags.append("ollama")
    return ",".join(flags) if flags else "-"


def _format_list_line(client: Client) -> str:
    """One-line summary per slot, pipe-delimited.

    Approvals (read/write) are kept in one segment without an inner
    pipe — they are semantically one concept and belong together. The
    operator's most frequent question is "are auto-approvals on?",
    so they sit in ``list`` rather than forcing a ``show`` round-trip.
    """
    display = client.display_name if client.display_name else "(empty)"
    return (
        f"{client.client_id} | {client.client_type} "
        f"| role={_format_none(client.policy_role)} "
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
        f"policy_role:            {_format_none(client.policy_role)}",
        f"visible_in_ui:          {_format_bool(client.visible_in_ui)}",
        f"active_profile_id:      {_format_none(client.active_profile_id)}",
        f"max_lines:              {_format_none(client.max_lines)}",
        f"max_bytes:              {_format_none(client.max_bytes)}",
        f"allow_full_file:        {_format_bool(client.allow_full_file)}",
        f"read_auto_approve:      {_format_bool(client.read_auto_approve)}",
        f"write_auto_approve:     {_format_bool(client.write_auto_approve)}",
        f"ollama_authorized:      {_format_bool(client.ollama_authorized)}",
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
    """List all seven slots (or only visible ones with ``--visible-only``)."""
    clients = store.list_clients(visible_only=args.visible_only)
    for client in clients:
        print(_format_list_line(client))
    return 0


def cmd_client_show(args: argparse.Namespace, store: MKStore) -> int:
    """Dump all columns for one slot as a colon-aligned block."""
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

    Mutex validation is manual — argparse's native mutex handling for
    optional positionals is unreliable when the positional has
    ``nargs='?'``.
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


def cmd_client_set_policy_role(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Set or clear ``policy_role``.

    Same mutex pattern as ``set-name`` / ``set-profile``: either a
    positional role or ``--clear``, not both. argparse ``choices``
    restricts the positional to the three valid role names; the
    tooling layer re-validates for defence in depth.
    """
    if args.clear and args.role is not None:
        print(
            "error: cannot combine a role argument with --clear",
            file=sys.stderr,
        )
        return 2
    if not args.clear and args.role is None:
        print(
            "error: must provide either a role or --clear",
            file=sys.stderr,
        )
        return 2
    new_role = None if args.clear else args.role
    tooling.set_policy_role(args.slot, new_role, actor=args.actor)
    return 0


def cmd_client_set_approval(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Update ``read_auto_approve`` and/or ``write_auto_approve``.

    The tooling layer rejects all-``None`` calls with ``ValueError``;
    the CLI does not pre-check to keep a single source of validation.
    """
    tooling.set_approval(
        args.slot,
        read=_parse_on_off(args.read),
        write=_parse_on_off(args.write),
        actor=args.actor,
    )
    return 0


def cmd_client_set_profile(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Set or clear ``active_profile_id``. Same mutex pattern as set-name."""
    if args.clear and args.profile_id is not None:
        print(
            "error: cannot combine a profile_id argument with --clear",
            file=sys.stderr,
        )
        return 2
    if not args.clear and args.profile_id is None:
        print(
            "error: must provide either a profile_id or --clear",
            file=sys.stderr,
        )
        return 2
    new_profile = None if args.clear else args.profile_id
    tooling.set_active_profile(args.slot, new_profile, actor=args.actor)
    return 0


def cmd_client_set_limits(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Update ``max_lines`` / ``max_bytes`` / ``allow_full_file``.

    The tooling layer validates all-``None`` and negative values —
    the CLI does not pre-check.
    """
    tooling.set_limits(
        args.slot,
        max_lines=args.max_lines,
        max_bytes=args.max_bytes,
        allow_full_file=_parse_on_off(args.allow_full_file),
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


def cmd_migrate_from_yaml(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Migrate clients.yaml + access.db.client_settings into governance.db (A-6).

    Defaults are resolved to repo-relative paths so the CLI behaves
    identically regardless of the operator's CWD. Pass ``--yaml`` /
    ``--access-db`` to override.

    Error handling is delegated to the tooling layer: missing files,
    missing ``client_settings`` table, occupied-slot guard, YAML schema
    violations, etc. all surface as exceptions caught in ``main``'s
    try block and formatted as ``error: <message>`` on stderr.
    """
    yaml_path = (
        Path(args.yaml) if args.yaml else _DEFAULT_YAML_PATH
    )
    access_db = (
        Path(args.access_db) if args.access_db else _DEFAULT_ACCESS_DB_PATH
    )
    result = tooling.migrate_from_yaml(
        yaml_path,
        access_db=access_db,
        dry_run=args.dry_run,
        actor=args.actor,
    )
    _print_migration_result(result)
    return 0


def _print_migration_result(result: dict) -> None:
    """Render the migrate_from_yaml return-value dict as human-readable text.

    Dry-run and real-run share one layout (Q13): a status header, the
    resolved input paths, and a per-slot block listing every column
    the migration would set (dry-run) or has set (real run). The per-
    slot block mirrors ``client show``'s colon-aligned style.

    An empty plan / applied section is rendered with an explicit
    ``(no slots to update)`` marker rather than silent blanks, so the
    operator never wonders whether the tool swallowed output.
    """
    if result["dry_run"]:
        print("DRY RUN — no changes written to governance.db")
        verb = "would update"
    else:
        print("Migration applied")
        verb = "updated"

    print(f"  yaml_path:   {result['yaml_path']}")
    print(f"  access_db:   {result.get('access_db') or '-'}")
    print()

    changes = (
        result.get("plan") if result["dry_run"] else result.get("applied")
    )
    changes = changes or {}
    if not changes:
        print("(no slots to update)")
        return

    for slot in sorted(changes.keys()):
        entry = changes[slot]
        print(f"{slot} — {verb} {len(entry)} column(s):")
        for col in sorted(entry.keys()):
            print(f"  {col:<22} {entry[col]}")
        print()


def cmd_inspect_schema(
    args: argparse.Namespace, db_path: Path
) -> int:
    """Dump ``PRAGMA table_info(<table>)`` as a pipe-delimited table.

    BL-051 AP-1 (Concept v0.8.3 §4 AP-1). Operator-facing schema
    inspection: shows column name, declared type, NOT NULL flag,
    default value, and PK position for every column in the named
    table. Default table is ``clients``.

    No diagnostic logic beyond the PRAGMA dump. AP-11c will use
    the same subcommand to verify ``policy_role`` is gone after the
    drop migration runs; AP-2 will use it for ``runtime_instances``.
    Reusing one inspection surface across migrations keeps the
    operator workflow uniform.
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


def cmd_pre_fill_workspace_root_bl051(
    args: argparse.Namespace, tooling: GovernanceTooling
) -> int:
    """Pre-fill ``clients.workspace_root`` from ``service.yaml`` (BL-051 AP-1).

    Default is dry-run: the operator surface requires two affirmations
    to mutate (the helper's own ``dry_run=True`` default plus the
    absence of ``--apply``). Without ``--apply`` the helper only
    prints the plan; with ``--apply`` it writes via
    ``GovernanceTooling.set_workspace_root``.

    Error handling delegates to the helper: missing file, malformed
    ``workspace.root``, empty actor all surface as exceptions caught
    in ``main``'s try block.
    """
    yaml_path = (
        Path(args.service_yaml) if args.service_yaml
        else _DEFAULT_SERVICE_YAML_PATH
    )
    pre_fill_workspace_root_bl051(
        yaml_path,
        tooling,
        actor=args.actor,
        dry_run=not args.apply,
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
        help="List all slots (or only visible ones with --visible-only).",
        description=(
            "List client slots. Default: all seven. --visible-only "
            "filters to visible_in_ui = 1."
        ),
    )
    p_list.add_argument(
        "--visible-only",
        action="store_true",
        help="Show only slots with visible_in_ui = 1.",
    )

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

    # --- client set-policy-role ------------------------------------------
    p_set_policy_role = client_subs.add_parser(
        "set-policy-role",
        help="Set or clear policy_role (zone-policy classification).",
        description=(
            "Set policy_role to one of external/local_remote/admin, or "
            "clear with --clear. Exactly one of <role> or --clear is "
            "required. policy_role is structural slot truth (Charter "
            "v0.7.1 §3.3) — it is orthogonal to client_type and to the "
            "authz flags, and is NOT reset by `client clear`."
        ),
    )
    p_set_policy_role.add_argument("slot", help="Slot ID.")
    p_set_policy_role.add_argument(
        "role",
        nargs="?",
        choices=["external", "local_remote", "admin"],
        default=None,
        help="New policy_role (omit when using --clear).",
    )
    p_set_policy_role.add_argument(
        "--clear",
        action="store_true",
        help="Set policy_role to NULL.",
    )
    _add_actor_arg(p_set_policy_role)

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

    # --- client set-profile -----------------------------------------------
    p_set_profile = client_subs.add_parser(
        "set-profile",
        help="Set or clear active_profile_id.",
        description=(
            "Bind a profile to the slot, or clear with --clear. Exactly "
            "one of <profile_id> or --clear is required. NOTE: cross-DB "
            "validation against EC/registry.db is deliberately not done "
            "at this layer (Slice 2 concern)."
        ),
    )
    p_set_profile.add_argument("slot", help="Slot ID.")
    p_set_profile.add_argument(
        "profile_id",
        nargs="?",
        default=None,
        help="Profile ID (omit when using --clear).",
    )
    p_set_profile.add_argument(
        "--clear",
        action="store_true",
        help="Set active_profile_id to NULL.",
    )
    _add_actor_arg(p_set_profile)

    # --- client set-limits -----------------------------------------------
    p_set_limits = client_subs.add_parser(
        "set-limits",
        help="Update output limits.",
        description=(
            "Update max_lines / max_bytes / allow_full_file. At least one "
            "of the three must be given. Negative values are rejected."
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
    p_set_limits.add_argument(
        "--allow-full-file",
        choices=["on", "off"],
        default=None,
        help="Update allow_full_file.",
    )
    _add_actor_arg(p_set_limits)

    # --- client set-authz -------------------------------------------------
    p_set_authz = client_subs.add_parser(
        "set-authz",
        help="Set one authz flag.",
        description=(
            "Set one of the four authz flags. Short names are mapped to "
            "DB column names internally."
        ),
    )
    p_set_authz.add_argument("slot", help="Slot ID.")
    p_set_authz.add_argument(
        "flag",
        choices=sorted(_AUTHZ_SHORT.keys()),
        help="Authz flag short name (ollama, worker, governance, registry).",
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
            "Reset display_name, active_profile_id, approvals, limits, "
            "description to seed defaults. Structural columns (type, "
            "visible_in_ui, authz flags) are preserved. internal_0 is "
            "rejected by the tooling layer."
        ),
    )
    p_clear.add_argument("slot", help="Slot ID.")
    _add_actor_arg(p_clear)

    # ----------------------------------------------------------------------
    # Top-level: migrate-from-yaml (A-6) — no sub-subcommands
    # ----------------------------------------------------------------------
    p_migrate = group_subs.add_parser(
        "migrate-from-yaml",
        help=(
            "Import clients.yaml + access.db.client_settings into "
            "governance.db (one-time, Slice 1)."
        ),
        description=(
            "Import the 4 legacy clients declared in clients.yaml into "
            "the 7-slot governance.db, letting access.db.client_settings "
            "win over YAML for read/write auto-approve. All four UPDATEs "
            "happen inside one BEGIN IMMEDIATE/COMMIT block. Use "
            "--dry-run to preview the plan without writing."
        ),
    )
    p_migrate.add_argument(
        "--yaml",
        default=None,
        metavar="PATH",
        help=(
            f"Path to clients.yaml (default: {_DEFAULT_YAML_PATH})."
        ),
    )
    p_migrate.add_argument(
        "--access-db",
        default=None,
        metavar="PATH",
        help=(
            f"Path to S1 access.db (default: {_DEFAULT_ACCESS_DB_PATH}). "
            f"If missing or lacking the client_settings table, migration "
            f"aborts — no silent fallback."
        ),
    )
    p_migrate.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Compute the migration plan (including the occupied-slot "
            "guard check) and print it; write nothing to governance.db."
        ),
    )
    _add_actor_arg(p_migrate)

    # ----------------------------------------------------------------------
    # Top-level: inspect-schema (BL-051 AP-1) — no sub-subcommands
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
    # Top-level: pre-fill-workspace-root-bl051 (BL-051 AP-1)
    # ----------------------------------------------------------------------
    p_prefill = group_subs.add_parser(
        "pre-fill-workspace-root-bl051",
        help=(
            "BL-051 AP-1: pre-fill workspace_root for occupied slots "
            "from the legacy global service.yaml.workspace.root."
        ),
        description=(
            "Read workspace.root from service.yaml and write it to "
            "every slot that has display_name set and workspace_root "
            "still NULL. Reserved slots (no display_name) are "
            "deliberately not touched. Default is dry-run; pass --apply "
            "to actually write to governance.db."
        ),
    )
    p_prefill.add_argument(
        "--service-yaml",
        default=None,
        metavar="PATH",
        help=(
            f"Path to service.yaml (default: "
            f"{_DEFAULT_SERVICE_YAML_PATH})."
        ),
    )
    p_prefill.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Actually write to governance.db. Without this flag the "
            "command runs in dry-run mode and prints the plan only."
        ),
    )
    _add_actor_arg(p_prefill)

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

    Args:
        argv:    Argument list (default: ``sys.argv[1:]``).
        store:   Injected ``MKStore`` for read commands (tests). Production
                 builds one from ``--db-path`` (or the default) on demand.
        tooling: Injected ``GovernanceTooling`` for write commands (tests).
                 Production builds one from ``--db-path`` (or the default)
                 on demand.

    Returns:
        Exit code: ``0`` success, ``1`` operational failure, ``2``
        argparse or handler-level usage error.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    db_path = Path(args.db_path) if args.db_path else _DEFAULT_DB_PATH

    # Read commands need store; write commands need tooling. Lazy
    # instantiation keeps --help and argparse errors cheap (no DB touch).
    _READ_COMMANDS = {"list", "show"}

    try:
        # Top-level groups without sub-subcommands dispatch on args.group.
        if args.group == "migrate-from-yaml":
            t = tooling if tooling is not None else GovernanceTooling(db_path)
            return cmd_migrate_from_yaml(args, t)

        if args.group == "inspect-schema":
            # inspect-schema does not need store or tooling — it opens
            # its own short-lived sqlite connection. Pass the resolved
            # db_path so the test/DI surface stays consistent with
            # other commands.
            return cmd_inspect_schema(args, db_path)

        if args.group == "pre-fill-workspace-root-bl051":
            t = tooling if tooling is not None else GovernanceTooling(db_path)
            return cmd_pre_fill_workspace_root_bl051(args, t)

        # args.group == "client" (only other registered group).
        if args.command in _READ_COMMANDS:
            s = store if store is not None else MKStore(db_path)
            if args.command == "list":
                return cmd_client_list(args, s)
            if args.command == "show":
                return cmd_client_show(args, s)
        else:
            t = tooling if tooling is not None else GovernanceTooling(db_path)
            if args.command == "set-name":
                return cmd_client_set_name(args, t)
            if args.command == "set-policy-role":
                return cmd_client_set_policy_role(args, t)
            if args.command == "set-approval":
                return cmd_client_set_approval(args, t)
            if args.command == "set-profile":
                return cmd_client_set_profile(args, t)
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
