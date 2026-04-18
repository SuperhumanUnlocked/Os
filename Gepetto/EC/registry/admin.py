# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Admin CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/admin.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Admin CLI for S0 Registry schema v2 (BL-032 AP-a2): list + show. Other subcommands (add/export/import/sync-profiles/generate-specs) return in AP-b3/b4/b5."
# DocID: "b2c3d4e5f6a7890123456789012bcde2"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: []
# ---
"""
S0 Registry Admin CLI — BL-032 AP-a2 minimal rewrite.

Supports the two read-only subcommands that are required by the Phase-a DoD:

    list                       — Tabular overview of all profiles + instance state
    show <profile_alias>       — Detailed view of one profile (identity, device,
                                 runtime instance, technical config)

All mutating subcommands (add-model, add-instance, export, import, sync-profiles,
generate-specs) were dropped in AP-a2 and will be re-implemented against the v2
schema in the respective later APs. The `admin.py` file from schema v1 is
preserved in git history; re-introducing subcommands means fresh, minimal
implementations against the new dataclasses — not resurrecting legacy code.

Usage:
    python -m Gepetto.EC.registry.admin list
    python -m Gepetto.EC.registry.admin show local2.vllm.qwen332b
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Optional

from Gepetto.EC.registry.models import ProfileWithDevice, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore, _DEFAULT_DB_PATH

logger = logging.getLogger(__name__)


# =====================================================================
# Display helpers
# =====================================================================


def _display_name_or_fallback(
    display_name: Optional[str],
    model_alias: str,
) -> str:
    """Return display_name if set, else fall back to model_alias.

    model_alias is chosen as fallback (over model_handle) because it keeps
    the list table aligned — HF-style handles like 'nvidia/Qwen3-32B-NVFP4'
    blow up column widths.
    """
    return display_name if display_name else model_alias


def _yes_no(value: bool) -> str:
    """Render a bool as 'yes'/'no' for table cells."""
    return "yes" if value else "no"


def _format_list(store: RegistryStore) -> str:
    """Build a tabular overview of profiles + runtime state.

    Columns: PROFILE_ALIAS | DISPLAY_NAME | RUNTIME | DEVICE | WORKER | STATUS.
    Sorted by profile_alias (stable regardless of display_name changes).
    Profiles without a registered runtime_instance show STATUS as '—'.
    """
    profiles = store.list_profiles_with_devices()
    if not profiles:
        return "(no profiles registered)"

    # Index runtime status by profile_id (LEFT-JOIN in Python).
    status_by_id: dict[int, str] = {
        inst.profile_id: (inst.runtime_status or "idle")
        for inst in store.list_instances()
    }

    # Build rows first to compute column widths.
    header = ("PROFILE_ALIAS", "DISPLAY_NAME", "RUNTIME", "DEVICE", "WORKER", "STATUS")
    rows: list[tuple[str, str, str, str, str, str]] = []
    for p in profiles:
        rows.append((
            p.profile_alias,
            _display_name_or_fallback(p.display_name, p.model_alias),
            p.runtime,
            p.device_id,
            _yes_no(p.worker_capable),
            status_by_id.get(p.profile_id, "—"),
        ))

    # Column widths: max(header, max-cell) with small minimums.
    widths = [
        max(len(header[i]), max(len(r[i]) for r in rows))
        for i in range(len(header))
    ]

    def _fmt(cells: tuple[str, ...]) -> str:
        parts = [cells[i].ljust(widths[i]) for i in range(len(cells))]
        return "  ".join(parts).rstrip()

    lines: list[str] = []
    lines.append(_fmt(header))
    lines.append(_fmt(tuple("-" * w for w in widths)))
    for r in rows:
        lines.append(_fmt(r))

    device_count = len({p.device_id for p in profiles})
    lines.append("")
    lines.append(
        f"Total: {len(profiles)} profile(s) across {device_count} device(s)"
    )
    return "\n".join(lines)


def _format_json_field(raw_json: str, pretty: bool = True) -> str:
    """Pretty-print a JSON-in-string field for `show`; graceful on invalid JSON."""
    if not raw_json:
        return "(empty)"
    try:
        parsed = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return raw_json  # fall back to raw; aids debugging of bad rows
    if pretty:
        return json.dumps(parsed, indent=2, ensure_ascii=False)
    return json.dumps(parsed, ensure_ascii=False)


def _format_show(store: RegistryStore, profile_alias: str) -> str:
    """Build a multi-section detail view for one profile.

    Sections:
      1. Identity
      2. Device
      3. Runtime Instance  (may read '(no runtime instance registered)')
      4. Technical Config

    Contract: never raises on missing data; returns a user-facing string.
    Exit-code handling is the caller's responsibility (`cmd_show`).
    """
    pwd: Optional[ProfileWithDevice] = store.get_profile_with_device(profile_alias)
    if pwd is None:
        return f"Profile not found: {profile_alias!r}"

    instance: Optional[RuntimeInstance] = store.get_instance(pwd.profile_id)

    lines: list[str] = []

    # ---- Section 1: Identity ----
    lines.append(f"Profile: {pwd.profile_alias}")
    lines.append("  Identity:")
    lines.append(f"    profile_id:    {pwd.profile_id}")
    lines.append(
        f"    display_name:  "
        f"{_display_name_or_fallback(pwd.display_name, pwd.model_alias)}"
    )
    lines.append(f"    model_alias:   {pwd.model_alias}")
    lines.append(f"    model_handle:  {pwd.model_handle}")
    lines.append(f"    runtime:       {pwd.runtime}")
    lines.append(f"    registered_at: {pwd.registered_at}")
    lines.append(f"    last_synced:   {pwd.last_synced_at or '(never)'}")

    # ---- Section 2: Device ----
    lines.append("")
    lines.append("  Device:")
    lines.append(f"    device_id:     {pwd.device_id}")
    lines.append(f"    display_name:  {pwd.device_display_name}")
    lines.append(f"    host:          {pwd.device_host}")
    lines.append(f"    agent_port:    {pwd.device_port if pwd.device_port is not None else '(unset)'}")
    lines.append(f"    type:          {pwd.device_type}")

    # ---- Section 3: Runtime Instance ----
    lines.append("")
    if instance is None:
        lines.append("  Runtime Instance: (no runtime instance registered)")
    else:
        lines.append("  Runtime Instance:")
        lines.append(f"    runtime_status:  {instance.runtime_status}")
        lines.append(f"    endpoint:        {instance.endpoint or '(none)'}")
        lines.append(f"    health_url:      {instance.health_url or '(none)'}")
        lines.append(f"    container_name:  {instance.container_name or '(none)'}")
        lines.append(f"    runtime_version: {instance.runtime_version or '(none)'}")
        lines.append(f"    last_updated:    {instance.last_updated}")
        lines.append(f"    registered_at:   {instance.registered_at}")
        lines.append(
            f"    warmup:          prompt={instance.warmup_prompt!r}, "
            f"max_tokens={instance.warmup_max_tokens}, "
            f"timeout={instance.warmup_timeout_sec}s"
        )
        if instance.agent_spec:
            lines.append("    agent_spec:      (present — see below)")
        else:
            lines.append("    agent_spec:      (none — not Agent-managed)")

    # ---- Section 4: Technical Config ----
    lines.append("")
    lines.append("  Technical Config:")
    lines.append(f"    container_image:    {pwd.container_image or '(none)'}")
    lines.append(f"    runtime_port:       {pwd.port if pwd.port is not None else '(unset)'}")
    lines.append(f"    fc_parser:          {pwd.fc_parser or '(none)'}")
    lines.append(f"    chat_template:      {pwd.chat_template or '(none)'}")
    lines.append(f"    reasoning_parser:   {pwd.reasoning_parser or '(none)'}")
    lines.append(
        f"    max_tokens_default: "
        f"{pwd.max_tokens_default if pwd.max_tokens_default is not None else '(unset)'}"
    )
    lines.append(f"    worker_capable:     {_yes_no(pwd.worker_capable)}")
    lines.append(f"    context_allowed:    {pwd.context_allowed}")
    lines.append(f"    capabilities:       {pwd.capabilities}")
    lines.append(f"    cli_flags:          {pwd.cli_flags}")
    lines.append(f"    quirks:             {pwd.quirks}")

    # Optional: dump agent_spec at the end if present.
    if instance is not None and instance.agent_spec:
        lines.append("")
        lines.append("  Agent Spec:")
        formatted = _format_json_field(instance.agent_spec, pretty=True)
        for spec_line in formatted.splitlines():
            lines.append(f"    {spec_line}")

    return "\n".join(lines)


# =====================================================================
# CLI command handlers
# =====================================================================


def cmd_list(args: argparse.Namespace) -> int:
    """`list` subcommand: always exits 0."""
    with RegistryStore(args.db) as store:
        print(_format_list(store))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    """`show <profile_alias>` subcommand.

    Exit codes:
      0 — profile found (with or without runtime instance)
      1 — profile_alias does not exist
    """
    with RegistryStore(args.db) as store:
        output = _format_show(store, args.profile_alias)
        print(output)
        # Signal "not found" via exit code, but we still print the message
        # so operators/tests see the query they issued.
        if output.startswith("Profile not found"):
            return 1
    return 0


# =====================================================================
# Argument parser
# =====================================================================


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser (list + show only)."""
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.EC.registry.admin",
        description=(
            "S0 Registry Admin CLI (BL-032 AP-a2). "
            "Minimal read-only view: list + show. "
            "Mutating subcommands return in AP-b3/b4/b5."
        ),
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=_DEFAULT_DB_PATH,
        help=f"Path to registry.db (default: {_DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable DEBUG logging",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- list ---
    subparsers.add_parser(
        "list",
        help="List all profiles with runtime status",
    )

    # --- show ---
    show_p = subparsers.add_parser(
        "show",
        help="Show detail for a given profile_alias",
    )
    show_p.add_argument(
        "profile_alias",
        help="The profile_alias (e.g. 'local2.vllm.qwen332b')",
    )

    return parser


# =====================================================================
# Main entry point
# =====================================================================


def main(argv: list[str] | None = None) -> int:
    """Main CLI entry point. Returns exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    dispatch = {
        "list": cmd_list,
        "show": cmd_show,
    }

    handler = dispatch.get(args.command)
    if handler is None:
        parser.print_help()
        return 1

    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
