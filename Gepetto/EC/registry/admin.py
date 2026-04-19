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
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from Gepetto.EC.registry.models import Profile, ProfileWithDevice, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore, _DEFAULT_DB_PATH
from Gepetto.EC.registry.spec_generator import (
    SpecResult,
    generate_specs_for_device,
)
from Gepetto.EC.registry.sync_parser import (
    ProfileMetadata,
    SyncError,
    is_profile_script,
    parse_profile_script,
)

logger = logging.getLogger(__name__)


# =====================================================================
# sync-profiles — constants (BL-032 AP-b3)
# =====================================================================

# Operator-friendly default mapping. --script-dir overrides per-call.
# Add an entry here when a new device with profile-scripts comes online.
_DEVICE_DEFAULT_SCRIPT_DIRS: dict[str, Path] = {
    "local2": Path(r"D:\Lab\Spark\profiles"),
}

# Scraped fields whitelist — what sync-profiles extracts from script
# headers and may write to the DB. MUST NOT include alias-segment fields
# (device_id, model_alias, profile_alias): a mismatch there means
# "different profile", not "drift to apply" — and is reported as FAIL.
_SCRAPED_FIELDS: tuple[str, ...] = (
    "model_handle",
    "container_image",
    "port",
    "runtime",
)

# Runtimes managed via *_start.sh scripts. Ollama is excluded: always-on
# system service, lifecycle via Agent2 + sync_ollama_instances. Including
# it here would surface every Ollama profile as DB_ONLY each run.
_SCRIPT_RUNTIMES: tuple[str, ...] = ("vllm", "trt")

# Device -> default Agent Specs output directory (BL-032 AP-b5).
# Mirrors _DEVICE_DEFAULT_SCRIPT_DIRS in intent: per-device paths so that
# `generate-specs --device X` and `generate-specs --all` drop YAMLs into
# the right place for each Agent to consume. Add an entry when a new
# device with a device-local Agent comes online.
_DEVICE_DEFAULT_AGENT_SPECS_DIRS: dict[str, Path] = {
    "local2": Path(r"D:\Lab\Spark\agent\specs"),
}


# =====================================================================
# sync-profiles — data structures
# =====================================================================


class SyncStatus:
    """String constants for sync result classification.

    Not an Enum — kept as plain strings for stable serialization in
    test assertions and CLI output. Values double as display labels.
    """
    UNCHANGED = "UNCHANGED"
    UPDATED = "UPDATED"
    NEW = "NEW"
    DB_ONLY = "DB_ONLY"
    FAIL = "FAIL"


@dataclass(frozen=True)
class SyncResult:
    """One row in the sync report. Field semantics by status:

      UNCHANGED:  script_name + profile_alias set; diff empty
      UPDATED:    all set; diff non-empty {field: (db_value, script_value)}
      NEW:        script_name + profile_alias set; detail is operator hint
      DB_ONLY:    profile_alias set; script_name = None
      FAIL:       script_name set; profile_alias may be None (parse failed
                  before alias was extracted); error_code set per spec §10
    """
    status: str                                  # SyncStatus.*
    profile_alias: Optional[str]
    script_name: Optional[str]
    detail: str
    diff: dict[str, tuple[Any, Any]] = field(default_factory=dict)
    error_code: Optional[str] = None


# =====================================================================
# sync-profiles — pure utilities
# =====================================================================


def _now_iso() -> str:
    """ISO-8601 UTC timestamp. Local helper to avoid private store import."""
    return datetime.now(timezone.utc).isoformat()


def _resolve_script_dir(
    device_id: str,
    override: Optional[Path] = None,
) -> Path:
    """Resolve the script source directory for a device.

    Priority: --script-dir override (explicit) > _DEVICE_DEFAULT_SCRIPT_DIRS map.

    Raises:
        ValueError: device_id has no default mapping AND no override given
        FileNotFoundError: resolved path does not exist on disk
    """
    if override is not None:
        path = override
    else:
        try:
            path = _DEVICE_DEFAULT_SCRIPT_DIRS[device_id]
        except KeyError:
            raise ValueError(
                f"No default script-dir for device {device_id!r}. "
                f"Specify --script-dir <path>, or add an entry to "
                f"_DEVICE_DEFAULT_SCRIPT_DIRS in admin.py. "
                f"Known devices: {sorted(_DEVICE_DEFAULT_SCRIPT_DIRS)}"
            )
    if not path.is_dir():
        raise FileNotFoundError(
            f"Script directory does not exist: {path}"
        )
    return path


def _scraped_diff(
    meta: ProfileMetadata,
    db: Profile,
) -> dict[str, tuple[Any, Any]]:
    """Compare scraped fields between parsed metadata and DB profile.

    Returns dict[field_name, (db_value, script_value)] for differing fields.
    Empty dict means UNCHANGED. Compares ONLY _SCRAPED_FIELDS — authored
    fields (display_name, fc_parser, etc.) are operator-managed and never
    enter the diff.
    """
    diff: dict[str, tuple[Any, Any]] = {}
    pairs = (
        ("model_handle",    meta.model_handle,    db.model_handle),
        ("container_image", meta.container_image, db.container_image),
        ("port",            meta.port,            db.port),
        ("runtime",         meta.runtime,         db.runtime),
    )
    for field_name, script_val, db_val in pairs:
        if script_val != db_val:
            diff[field_name] = (db_val, script_val)
    return diff


def _exit_code_for_results(
    results: list[SyncResult],
    verify_mode: bool,
) -> int:
    """Compute exit code from sync results.

    verify-all (CI/strict): any non-UNCHANGED row → 1
    dry-run / apply (operator feedback): only FAIL → 1
      (UPDATED/NEW/DB_ONLY are reportable findings, not failures)
    """
    if verify_mode:
        return 0 if all(r.status == SyncStatus.UNCHANGED for r in results) else 1
    return 1 if any(r.status == SyncStatus.FAIL for r in results) else 0


# =====================================================================
# sync-profiles — status sorting
# =====================================================================

# Sort priority: "what does the operator need to act on first?"
# FAIL is most urgent (broken state), UNCHANGED is least (no work needed).
_STATUS_PRIORITY: dict[str, int] = {
    SyncStatus.FAIL:      0,
    SyncStatus.UPDATED:   1,
    SyncStatus.NEW:       2,
    SyncStatus.DB_ONLY:   3,
    SyncStatus.UNCHANGED: 4,
}


def _sort_key(r: SyncResult) -> tuple[int, str, str]:
    """Stable sort: status priority first, then alias, then script_name.

    None values for alias/script_name sort first within their bucket
    (empty string ≤ any non-empty string).
    """
    return (
        _STATUS_PRIORITY[r.status],
        r.profile_alias or "",
        r.script_name or "",
    )


# =====================================================================
# sync-profiles — core computation
# =====================================================================


def _compute_sync_results(
    script_dir: Path,
    device_id: str,
    store: RegistryStore,
    verify_mode: bool = False,
) -> list[SyncResult]:
    """Compute the sync state for one device. Pure read-only.

    Enumerates *.sh files in `script_dir`, parses profile-script metadata,
    compares against DB profiles, and classifies each row by SyncStatus.
    Does NOT write to the DB.

    Args:
        script_dir: Directory containing *_start.sh files for this device.
                    Helper scripts (install_*.sh, *_stop.sh) are silently
                    skipped per spec §1.1 whitelist.
        device_id:  Device ID to scope DB lookup. Scripts whose header
                    declares a different device_id are reported as FAIL.
        store:      Open RegistryStore.
        verify_mode: If True, *_start.sh files without a metadata block
                     are reported as FAIL (spec §10 #1'). Otherwise they
                     are silently skipped (spec §10 #1).

    Returns:
        list[SyncResult] sorted by (status priority, alias, script_name).
    """
    results: list[SyncResult] = []
    parsed_aliases: set[str] = set()

    # ---- Pass 1: scripts ----
    for path in sorted(script_dir.glob("*.sh")):
        if not is_profile_script(path):
            # Helper script (install_*.sh, vllm_stop.sh, ...) — silent skip.
            continue

        # Parse — may raise SyncError for any spec §10 hard-fail condition.
        try:
            meta = parse_profile_script(path)
        except SyncError as e:
            results.append(SyncResult(
                status=SyncStatus.FAIL,
                profile_alias=None,
                script_name=path.name,
                detail=e.message,
                error_code=e.code,
            ))
            continue

        # No metadata block — spec §10 #1 (silent) vs #1' (FAIL in verify).
        if meta is None:
            if verify_mode:
                results.append(SyncResult(
                    status=SyncStatus.FAIL,
                    profile_alias=None,
                    script_name=path.name,
                    detail="Profile script lacks GEPETTO PROFILE METADATA block",
                    error_code="missing_profile_block",
                ))
            # else: silent skip per spec
            continue

        # Wrong-device script in this dir — operator misplacement.
        if meta.device_id != device_id:
            results.append(SyncResult(
                status=SyncStatus.FAIL,
                profile_alias=meta.profile_alias,
                script_name=path.name,
                detail=(
                    f"Script declares device_id={meta.device_id!r}, "
                    f"expected {device_id!r}"
                ),
                error_code="device_id_mismatch",
            ))
            continue

        # Successful parse + correct device. Compare against DB.
        parsed_aliases.add(meta.profile_alias)
        db_profile = store.get_profile_by_alias(meta.profile_alias)

        if db_profile is None:
            results.append(SyncResult(
                status=SyncStatus.NEW,
                profile_alias=meta.profile_alias,
                script_name=path.name,
                detail=(
                    f"Run: admin add-profile {meta.profile_alias} "
                    f"--display-name '...' [authored fields]"
                ),
            ))
            continue

        diff = _scraped_diff(meta, db_profile)
        if not diff:
            results.append(SyncResult(
                status=SyncStatus.UNCHANGED,
                profile_alias=meta.profile_alias,
                script_name=path.name,
                detail="-",
            ))
        else:
            summary = ", ".join(
                f"{k}: {old!r}→{new!r}" for k, (old, new) in diff.items()
            )
            results.append(SyncResult(
                status=SyncStatus.UPDATED,
                profile_alias=meta.profile_alias,
                script_name=path.name,
                detail=summary,
                diff=diff,
            ))

    # ---- Pass 2: DB_ONLY (DB profiles for this device with no script) ----
    db_profiles = [
        p for p in store.list_profiles_by_device(device_id)
        if p.runtime in _SCRIPT_RUNTIMES   # Ollama excluded by design
    ]
    for p in db_profiles:
        if p.profile_alias not in parsed_aliases:
            results.append(SyncResult(
                status=SyncStatus.DB_ONLY,
                profile_alias=p.profile_alias,
                script_name=None,
                detail="No script found in source dir",
            ))

    return sorted(results, key=_sort_key)


# =====================================================================
# sync-profiles — apply (writes)
# =====================================================================


def _apply_sync_results(
    store: RegistryStore,
    results: list[SyncResult],
) -> dict[str, Any]:
    """Apply UPDATED results to the DB. Side-effecting.

    Per-profile atomicity is delegated to `store.update_profile`, which
    runs each UPDATE statement in its own implicit transaction with an
    immediate commit. A sqlite error on one profile does not affect the
    others.

    Race handling: if a profile referenced by an UPDATED result no longer
    exists (deleted between compute and apply), the alias is recorded in
    `skipped_race` rather than silently dropped (per ChatGPT review).

    Args:
        store:   Open RegistryStore.
        results: Output of _compute_sync_results. Only UPDATED rows are
                 acted on; UNCHANGED/NEW/DB_ONLY/FAIL are ignored here.

    Returns:
        {
          "written":      int,                  # successful UPDATEs
          "skipped_race": list[str],            # aliases of vanished profiles
          "errors":       list[tuple[str, str]] # (alias, sqlite_message)
        }
    """
    now = _now_iso()
    written = 0
    skipped_race: list[str] = []
    errors: list[tuple[str, str]] = []

    for r in results:
        if r.status != SyncStatus.UPDATED:
            continue

        profile = store.get_profile_by_alias(r.profile_alias)
        if profile is None:
            # Race: profile vanished between compute and apply. Surface,
            # do not silently drop.
            skipped_race.append(r.profile_alias)
            continue

        # Diff is {field: (old_value, new_value)}; we want to write new_value.
        fields = {k: new_val for k, (_old, new_val) in r.diff.items()}
        fields["last_synced_at"] = now

        try:
            store.update_profile(profile.profile_id, **fields)
            written += 1
        except sqlite3.Error as e:
            errors.append((r.profile_alias, str(e)))

    return {
        "written": written,
        "skipped_race": skipped_race,
        "errors": errors,
    }


# =====================================================================
# sync-profiles — output formatting
# =====================================================================


_REPORT_SEPARATOR = "─" * 80


def _format_device_block(
    device_id: str,
    script_dir: Path,
    results: list[SyncResult],
) -> str:
    """Per-device section: header + table + per-device counts.

    Tabular output is identical across dry-run / apply / verify-all modes
    by design — mode-specific information (writes, skip-race, errors) lives
    in the global footer (_format_sync_report).
    """
    lines: list[str] = []
    lines.append(f"Device: {device_id} ({script_dir})")
    lines.append(_REPORT_SEPARATOR)

    if not results:
        lines.append("(no profile scripts and no DB profiles for this device)")
        return "\n".join(lines)

    headers = ("SCRIPT", "ALIAS", "STATUS", "DETAILS")
    rows: list[tuple[str, str, str, str]] = [
        (
            r.script_name or "-",
            r.profile_alias or "-",
            r.status,
            r.detail,
        )
        for r in results
    ]

    # Pad first 3 columns; leave DETAILS unpadded so long diffs aren't
    # right-padded with whitespace.
    widths = [
        max(len(headers[i]), max(len(row[i]) for row in rows))
        for i in range(3)
    ]

    def _fmt(cells: tuple[str, ...]) -> str:
        padded = "  ".join(cells[i].ljust(widths[i]) for i in range(3))
        return f"{padded}  {cells[3]}".rstrip()

    lines.append(_fmt(headers))
    lines.append(_fmt((
        "-" * widths[0], "-" * widths[1], "-" * widths[2], "-" * len(headers[3]),
    )))
    for r in rows:
        lines.append(_fmt(r))

    # Per-device counts — always show all 5 statuses (clarity over compactness).
    lines.append("")
    lines.append("Counts:")
    counts = {s: 0 for s in (
        SyncStatus.UNCHANGED, SyncStatus.UPDATED, SyncStatus.NEW,
        SyncStatus.DB_ONLY, SyncStatus.FAIL,
    )}
    for r in results:
        counts[r.status] += 1
    for status in (SyncStatus.UNCHANGED, SyncStatus.UPDATED, SyncStatus.NEW,
                   SyncStatus.DB_ONLY, SyncStatus.FAIL):
        lines.append(f"  {status:<10} {counts[status]:>3}")

    return "\n".join(lines)


def _format_action_items(results: list[SyncResult]) -> str:
    """Operator-actionable next-step block.

    Returns empty string if nothing actionable. Aggregates across devices
    when called from _format_sync_report (caller passes flattened results).
    """
    new_aliases = [r.profile_alias for r in results if r.status == SyncStatus.NEW]
    dbonly_aliases = [r.profile_alias for r in results if r.status == SyncStatus.DB_ONLY]
    fail_count = sum(1 for r in results if r.status == SyncStatus.FAIL)

    if not (new_aliases or dbonly_aliases or fail_count):
        return ""

    lines = ["Action items:"]
    if new_aliases:
        lines.append(
            "  • NEW profiles need manual registration (sync will not auto-create):"
        )
        for alias in new_aliases:
            lines.append(
                f"      admin add-profile {alias} "
                f"--display-name '...' [authored fields]"
            )
    if dbonly_aliases:
        lines.append(
            "  • DB_ONLY profiles need explicit cleanup (sync will not auto-delete):"
        )
        for alias in dbonly_aliases:
            lines.append(
                f"      admin delete-profile {alias}   # or restore the script"
            )
    if fail_count:
        lines.append(
            f"  • {fail_count} FAIL script(s) need operator fix; re-run sync after editing."
        )

    return "\n".join(lines)


def _format_apply_footer(apply_summary: dict[str, Any]) -> str:
    """Apply-mode footer: written count + race/error reports."""
    lines = [f"Wrote {apply_summary['written']} profile update(s)."]
    if apply_summary["skipped_race"]:
        aliases = ", ".join(apply_summary["skipped_race"])
        lines.append(
            f"Skipped {len(apply_summary['skipped_race'])} profile(s) "
            f"deleted between compute and apply: {aliases}"
        )
    if apply_summary["errors"]:
        lines.append(
            f"Encountered {len(apply_summary['errors'])} sqlite error(s) during apply:"
        )
        for alias, msg in apply_summary["errors"]:
            lines.append(f"  {alias}: {msg}")
    return "\n".join(lines)


def _format_sync_report(
    device_blocks: list[tuple[str, Path, list[SyncResult]]],
    mode: str,
    apply_summary: Optional[dict[str, Any]] = None,
) -> str:
    """Top-level sync output orchestrator.

    Args:
        device_blocks: list of (device_id, script_dir, results) per device.
        mode:          "dry-run" | "apply" | "verify-all"
        apply_summary: aggregated summary across all devices (apply mode only).

    Returns:
        Multi-line string ready to print().
    """
    sections: list[str] = []
    for device_id, script_dir, results in device_blocks:
        sections.append(_format_device_block(device_id, script_dir, results))

    # Action items skipped in verify-all (verify is a check, not a workflow).
    all_results = [r for _, _, results in device_blocks for r in results]
    if mode != "verify-all":
        ai = _format_action_items(all_results)
        if ai:
            sections.append(ai)

    # Mode footer
    if mode == "dry-run":
        sections.append(
            "Mode: dry-run (no writes performed). "
            "Run with --apply to commit UPDATED."
        )
    elif mode == "apply":
        sections.append("Mode: apply (writes committed).")
        if apply_summary is not None:
            sections.append(_format_apply_footer(apply_summary))
    elif mode == "verify-all":
        sections.append("Mode: verify-all (read-only).")

    # Exit code line (informational)
    exit_code = _exit_code_for_results(
        all_results, verify_mode=(mode == "verify-all")
    )
    sections.append(f"Exit code: {exit_code}")

    return "\n\n".join(sections)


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


def cmd_sync_profiles(args: argparse.Namespace) -> int:
    """`sync-profiles` subcommand handler (BL-032 AP-b3).

    Modes:
      --device X            → dry-run scoped to one device
      --device X --apply    → apply scoped to one device
      --all                 → dry-run all devices in default-map
      --all --apply         → apply all devices
      --verify-all          → exclusive: read-only check across all devices

    Exit codes:
      0 — success (no FAIL in dry-run/apply; nothing non-UNCHANGED in verify-all)
      1 — FAIL present (dry-run/apply) or any drift (verify-all)
      2 — configuration error (unknown device, bad path, conflicting flags)
    """
    # --verify-all is exclusive; reject post-parse conflicts that argparse
    # cannot express (mutex group only covers --device/--all/--verify-all).
    if args.verify_all:
        if args.apply:
            print(
                "Error: --verify-all is exclusive; cannot combine with --apply.",
                file=sys.stderr,
            )
            return 2
        if args.script_dir is not None:
            print(
                "Error: --verify-all is exclusive; cannot combine with --script-dir.",
                file=sys.stderr,
            )
            return 2

    # Determine scope and mode
    if args.verify_all:
        mode = "verify-all"
        device_ids = sorted(_DEVICE_DEFAULT_SCRIPT_DIRS)
        do_apply = False
        verify_mode_flag = True
        script_dir_override = None
    elif args.all:
        mode = "apply" if args.apply else "dry-run"
        device_ids = sorted(_DEVICE_DEFAULT_SCRIPT_DIRS)
        do_apply = bool(args.apply)
        verify_mode_flag = False
        script_dir_override = None  # --script-dir only meaningful with --device
    else:
        # args.device is set (argparse mutex group required at least one)
        mode = "apply" if args.apply else "dry-run"
        device_ids = [args.device]
        do_apply = bool(args.apply)
        verify_mode_flag = False
        script_dir_override = args.script_dir

    device_blocks: list[tuple[str, Path, list[SyncResult]]] = []
    apply_aggregator: dict[str, Any] = {
        "written": 0, "skipped_race": [], "errors": [],
    }

    with RegistryStore(args.db) as store:
        for device_id in device_ids:
            try:
                script_dir = _resolve_script_dir(
                    device_id, override=script_dir_override,
                )
            except (ValueError, FileNotFoundError) as e:
                print(
                    f"Error resolving script-dir for {device_id!r}: {e}",
                    file=sys.stderr,
                )
                return 2

            results = _compute_sync_results(
                script_dir, device_id, store, verify_mode=verify_mode_flag,
            )
            device_blocks.append((device_id, script_dir, results))

            if do_apply:
                summary = _apply_sync_results(store, results)
                apply_aggregator["written"] += summary["written"]
                apply_aggregator["skipped_race"].extend(summary["skipped_race"])
                apply_aggregator["errors"].extend(summary["errors"])

    output = _format_sync_report(
        device_blocks=device_blocks,
        mode=mode,
        apply_summary=apply_aggregator if do_apply else None,
    )
    print(output)

    all_results = [r for _, _, results in device_blocks for r in results]
    return _exit_code_for_results(all_results, verify_mode=verify_mode_flag)


# =====================================================================
# add-profile / update-profile / delete-profile (BL-032 AP-b4)
# =====================================================================


def cmd_add_profile(args: argparse.Namespace) -> int:
    """`add-profile <alias>` subcommand.

    Creates a profile with required identity (derived from alias + model_handle)
    plus optional authored fields. Scraped fields (container_image, port,
    cli_flags_json) are intentionally NOT settable here — they get filled by
    `sync-profiles --apply` when the operator's start-script is parsed.

    Exit codes:
      0 — created
      1 — validation error (bad alias, alias collision, unknown device)
    """
    alias: str = args.profile_alias

    # Decompose alias to derive device_id, runtime, model_alias.
    # Full regex validation is done by store.add_profile.
    parts = alias.split(".")
    if len(parts) not in (3, 4):
        print(
            f"Error: invalid profile_alias {alias!r}; "
            f"expected 3 or 4 dot-separated segments "
            f"(<device>.<runtime>.<model_alias>[.<quant>]).",
            file=sys.stderr,
        )
        return 1
    device_id, runtime, model_alias = parts[0], parts[1], parts[2]

    # Build Profile. Scraped fields stay None / dataclass defaults; sync-profiles
    # populates them from the start-script.
    profile = Profile(
        profile_id=0,                          # AUTOINCREMENT fills this
        profile_alias=alias,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=args.model_handle,
        runtime=runtime,
        registered_at=_now_iso(),
        display_name=args.display_name,
        fc_parser=args.fc_parser,
        max_tokens_default=args.max_tokens_default,
        worker_capable=args.worker_capable,
        chat_template=args.chat_template,
        reasoning_parser=args.reasoning_parser,
        # Other fields use dataclass defaults:
        # container_image=None, port=None, cli_flags_json="[]",
        # context_allowed_json="[]", capabilities_json="{}", quirks_json="{}",
        # last_synced_at=None.
    )

    with RegistryStore(args.db) as store:
        if store.get_device(device_id) is None:
            print(
                f"Error: device {device_id!r} (derived from alias) does not "
                f"exist in registry. Add the device entry first.",
                file=sys.stderr,
            )
            return 1
        try:
            profile_id = store.add_profile(profile)
        except ValueError as e:
            # Alias regex violation surfaced by store._validate_profile_alias.
            print(f"Error: {e}", file=sys.stderr)
            return 1
        except sqlite3.IntegrityError as e:
            # UNIQUE on profile_alias, or FK violation on device_id.
            print(
                f"Error: cannot add profile {alias!r}: {e}",
                file=sys.stderr,
            )
            return 1

    print(f"Added profile {alias!r} (profile_id={profile_id})")
    print(
        f"Note: container_image and port are unset until you run "
        f"'admin sync-profiles --device {device_id} --apply'."
    )
    return 0


def cmd_update_profile(args: argparse.Namespace) -> int:
    """`update-profile <alias>` subcommand for AUTHORED fields only.

    Scraped fields (model_handle, container_image, port, runtime) are managed
    by sync-profiles based on script metadata. Attempting to update them here
    yields a clear error pointing at the right tool.

    Exit codes:
      0 — updated
      1 — alias not found, no fields, or scraped-field update attempt
    """
    alias: str = args.profile_alias

    # Reject any scraped-field update with an explicit pointer to sync-profiles.
    # We accept these flags in argparse only to produce this clear error.
    for scraped_field in _SCRAPED_FIELDS:
        if getattr(args, scraped_field, None) is not None:
            print(
                f"Error: field {scraped_field!r} is scraped from script metadata. "
                f"Edit the GEPETTO PROFILE METADATA block in the start-script "
                f"and run 'admin sync-profiles --apply'.",
                file=sys.stderr,
            )
            return 1

    # Build authored-fields dict from CLI args. Only include fields the operator
    # actually set (None means "not specified", not "set to null").
    fields: dict[str, Any] = {}
    if args.display_name is not None:
        fields["display_name"] = args.display_name
    if args.fc_parser is not None:
        fields["fc_parser"] = args.fc_parser
    if args.max_tokens_default is not None:
        fields["max_tokens_default"] = args.max_tokens_default
    if args.chat_template is not None:
        fields["chat_template"] = args.chat_template
    if args.reasoning_parser is not None:
        fields["reasoning_parser"] = args.reasoning_parser
    if args.capabilities_json is not None:
        fields["capabilities_json"] = args.capabilities_json
    if args.context_allowed_json is not None:
        fields["context_allowed_json"] = args.context_allowed_json
    if args.quirks_json is not None:
        fields["quirks_json"] = args.quirks_json
    # worker_capable uses store_const tri-state: None = not set, True / False = set.
    if args.worker_capable is not None:
        fields["worker_capable"] = args.worker_capable

    if not fields:
        print(
            "Error: no fields to update. Specify at least one --<field> flag. "
            "Run with -h for available authored fields.",
            file=sys.stderr,
        )
        return 1

    with RegistryStore(args.db) as store:
        profile = store.get_profile_by_alias(alias)
        if profile is None:
            print(f"Error: profile {alias!r} not found.", file=sys.stderr)
            return 1
        try:
            store.update_profile(profile.profile_id, **fields)
        except (ValueError, sqlite3.Error) as e:
            print(f"Error updating profile {alias!r}: {e}", file=sys.stderr)
            return 1

    field_summary = ", ".join(sorted(fields))
    print(f"Updated profile {alias!r}: {field_summary}")
    return 0


def cmd_delete_profile(args: argparse.Namespace) -> int:
    """`delete-profile <alias>` subcommand.

    Without --force: refuses if any runtime_instance references this profile.
    With --force: cascades — first deletes the runtime_instance with explicit
    visibility (count + status reported), then deletes the profile. Cascade is
    admin-layer logic, not a store-level method (keeps the store strict).

    Exit codes:
      0 — deleted
      1 — alias not found, or instance references without --force
    """
    alias: str = args.profile_alias

    with RegistryStore(args.db) as store:
        profile = store.get_profile_by_alias(alias)
        if profile is None:
            print(f"Error: profile {alias!r} not found.", file=sys.stderr)
            return 1

        instance = store.get_instance(profile.profile_id)
        if instance is not None:
            if not args.force:
                print(
                    f"Error: profile {alias!r} has an active runtime_instance "
                    f"(status={instance.runtime_status!r}). "
                    f"Use --force to cascade-delete the instance.",
                    file=sys.stderr,
                )
                return 1
            # Cascade with explicit reporting (visibility before magic).
            print(
                f"Cascading delete: removing 1 runtime_instance for "
                f"profile_id={profile.profile_id} (alias={alias}, "
                f"status={instance.runtime_status!r})"
            )
            store.delete_instance(profile.profile_id)
            print(f"Deleted runtime_instance for profile_id={profile.profile_id}")

        store.delete_profile(profile.profile_id)

    print(f"Deleted profile {alias!r}")
    return 0


# =====================================================================
# generate-specs (BL-032 AP-b5)
# =====================================================================


def _resolve_agent_specs_dir(
    device_id: str,
    override: Optional[Path] = None,
) -> Path:
    """Resolve the Agent-spec output directory for a device.

    Priority: --output override (explicit) > _DEVICE_DEFAULT_AGENT_SPECS_DIRS.

    Raises:
        ValueError: device has no default mapping AND no override given.
                    (FileNotFoundError is NOT raised here — we create the
                    output dir on demand, unlike script-dir which must
                    pre-exist.)
    """
    if override is not None:
        return override
    try:
        return _DEVICE_DEFAULT_AGENT_SPECS_DIRS[device_id]
    except KeyError:
        raise ValueError(
            f"No default agent-specs output dir for device {device_id!r}. "
            f"Specify --output <path>, or add an entry to "
            f"_DEVICE_DEFAULT_AGENT_SPECS_DIRS in admin.py. "
            f"Known devices: {sorted(_DEVICE_DEFAULT_AGENT_SPECS_DIRS)}"
        )


def _format_generate_specs_report(
    device_blocks: list[tuple[str, Optional[Path], list[SpecResult], Optional[str]]],
) -> str:
    """Render the generate-specs report (per-device blocks + global summary).

    device_blocks entries are (device_id, output_dir, results, skip_reason).
    skip_reason is set (and output_dir may be None) when a device was
    skipped entirely — e.g., no default output path configured under --all.
    """
    sections: list[str] = []
    total_success = 0
    total_failed = 0
    skipped_devices: list[tuple[str, str]] = []

    for device_id, output_dir, results, skip_reason in device_blocks:
        if skip_reason is not None:
            skipped_devices.append((device_id, skip_reason))
            sections.append(
                f"Device: {device_id}\n"
                + ("─" * 80)
                + f"\nSKIPPED: {skip_reason}"
            )
            continue

        header = f"Device: {device_id} (-> {output_dir})"
        lines = [header, "─" * 80]

        if not results:
            lines.append("(no profiles with agent_spec on this device)")
            sections.append("\n".join(lines))
            continue

        success = [r for r in results if r.success]
        failed = [r for r in results if not r.success]
        total_success += len(success)
        total_failed += len(failed)

        for r in success:
            lines.append(f"  OK    {r.filename}")
        for r in failed:
            lines.append(f"  FAIL  {r.filename}  ({r.error})")

        lines.append("")
        lines.append(f"Counts:  OK {len(success)}  FAIL {len(failed)}")
        sections.append("\n".join(lines))

    # Global summary
    global_lines = [
        "Summary:",
        f"  Written:         {total_success}",
        f"  Failed:          {total_failed}",
        f"  Skipped devices: {len(skipped_devices)}",
    ]
    if skipped_devices:
        for dev, reason in skipped_devices:
            global_lines.append(f"    - {dev}: {reason}")
    sections.append("\n".join(global_lines))

    return "\n\n".join(sections)


def cmd_generate_specs(args: argparse.Namespace) -> int:
    """`generate-specs` subcommand handler (BL-032 AP-b5).

    Modes:
      --device X               -> only device X
      --device X --output Y    -> device X, output override
      --device X --script-dir Z-> device X, scripts from Z (overrides script map)
      --all                    -> all devices in _DEVICE_DEFAULT_AGENT_SPECS_DIRS;
                                  devices without a default output path are
                                  reported as skipped, not a hard failure
                                  (ChatGPT review: resilient --all)

    Exit codes:
      0 - all attempted devices succeeded (no FAILs, nothing skipped
          unexpectedly). Empty device sets also return 0.
      1 - at least one FAIL occurred during generation.
      2 - configuration error for a --device run (--all tolerates it).
    """
    do_all = bool(args.all)
    # --all does not accept --output / --script-dir overrides (ambiguous target).
    if do_all and args.output is not None:
        print(
            "Error: --all cannot be combined with --output; "
            "per-device output paths come from _DEVICE_DEFAULT_AGENT_SPECS_DIRS.",
            file=sys.stderr,
        )
        return 2
    if do_all and args.script_dir is not None:
        print(
            "Error: --all cannot be combined with --script-dir; "
            "per-device script paths come from _DEVICE_DEFAULT_SCRIPT_DIRS.",
            file=sys.stderr,
        )
        return 2

    if do_all:
        device_ids = sorted(_DEVICE_DEFAULT_AGENT_SPECS_DIRS)
    else:
        device_ids = [args.device]

    # Per-device collection: (device_id, output_dir, results, skip_reason).
    device_blocks: list[
        tuple[str, Optional[Path], list[SpecResult], Optional[str]]
    ] = []
    had_fail = False

    with RegistryStore(args.db) as store:
        for device_id in device_ids:
            # Resolve output dir
            try:
                output_dir = _resolve_agent_specs_dir(
                    device_id, override=args.output,
                )
            except ValueError as e:
                if do_all:
                    # Resilient: report + continue (ChatGPT Zusatzregel 1).
                    device_blocks.append((device_id, None, [], str(e)))
                    continue
                print(f"Error: {e}", file=sys.stderr)
                return 2

            # Resolve script dir (for filesystem-derived script_name).
            # Missing script dirs degrade to "no script_name in output" but do
            # not abort — the ops can still see the semantic YAML structure.
            script_dir: Optional[Path]
            if args.script_dir is not None:
                script_dir = args.script_dir
            else:
                script_dir = _DEVICE_DEFAULT_SCRIPT_DIRS.get(device_id)

            results = generate_specs_for_device(
                store=store,
                device_id=device_id,
                output_dir=output_dir,
                script_dir=script_dir,
            )
            if any(not r.success for r in results):
                had_fail = True
            device_blocks.append((device_id, output_dir, results, None))

    print(_format_generate_specs_report(device_blocks))
    return 1 if had_fail else 0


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

    # --- sync-profiles ---
    sync_p = subparsers.add_parser(
        "sync-profiles",
        help="Sync profile metadata from script headers to DB (BL-032 AP-b3)",
    )
    scope_group = sync_p.add_mutually_exclusive_group(required=True)
    scope_group.add_argument(
        "--device",
        help="Single device id (e.g. 'local2')",
    )
    scope_group.add_argument(
        "--all",
        action="store_true",
        help="All devices in the default script-dir map",
    )
    scope_group.add_argument(
        "--verify-all",
        action="store_true",
        help=(
            "Read-only check across all devices; exit 1 on any drift/fail. "
            "Exclusive: cannot combine with --apply or --script-dir."
        ),
    )
    mode_group = sync_p.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Commit UPDATED profiles to DB (default is dry-run)",
    )
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Show diff without writing (default behavior; flag is for clarity)",
    )
    sync_p.add_argument(
        "--script-dir",
        type=Path,
        default=None,
        help="Override default script directory (only meaningful with --device)",
    )

    # --- add-profile (BL-032 AP-b4) ---
    add_p = subparsers.add_parser(
        "add-profile",
        help="Register a new profile (BL-032 AP-b4)",
    )
    add_p.add_argument(
        "profile_alias",
        help="profile_alias in <device>.<runtime>.<model_alias>[.<quant>] format",
    )
    add_p.add_argument(
        "--model-handle",
        required=True,
        help="HF-style identifier (e.g. 'nvidia/Qwen3-32B-NVFP4')",
    )
    add_p.add_argument("--display-name", default=None, help="UI label")
    add_p.add_argument(
        "--worker-capable",
        action="store_true",
        help="Mark profile as worker-eligible (default False)",
    )
    add_p.add_argument(
        "--max-tokens-default",
        type=int, default=None,
        help="Technical max_tokens for this model",
    )
    add_p.add_argument(
        "--fc-parser", default=None,
        help="Function-call parser (e.g. 'hermes')",
    )
    add_p.add_argument("--chat-template", default=None, help="Chat template name")
    add_p.add_argument(
        "--reasoning-parser", default=None, help="Reasoning parser name",
    )

    # --- update-profile (BL-032 AP-b4) ---
    update_p = subparsers.add_parser(
        "update-profile",
        help="Update authored fields on a profile (BL-032 AP-b4)",
    )
    update_p.add_argument("profile_alias", help="The profile_alias to update")
    # Authored fields
    update_p.add_argument("--display-name", default=None)
    update_p.add_argument("--fc-parser", default=None)
    update_p.add_argument("--max-tokens-default", type=int, default=None)
    update_p.add_argument("--chat-template", default=None)
    update_p.add_argument("--reasoning-parser", default=None)
    update_p.add_argument(
        "--capabilities-json", default=None,
        help='JSON object string, e.g. \'{"tools": true, "vision": false}\'',
    )
    update_p.add_argument(
        "--context-allowed-json", default=None,
        help='JSON array string, e.g. \'[2048, 8192, 32768]\'',
    )
    update_p.add_argument(
        "--quirks-json", default=None,
        help='JSON object string, e.g. \'{"slow_response_time_sec": 15}\'',
    )
    # worker_capable: tri-state via store_const, defaults to None.
    update_p.add_argument(
        "--worker-capable",
        dest="worker_capable", action="store_const", const=True, default=None,
        help="Mark as worker-eligible",
    )
    update_p.add_argument(
        "--no-worker-capable",
        dest="worker_capable", action="store_const", const=False,
        help="Mark as NOT worker-eligible",
    )
    # Scraped-field flags: accepted only to surface a clear error pointing at
    # sync-profiles. Argparse default of None means "not specified".
    update_p.add_argument(
        "--model-handle", default=None,
        help="REJECTED: scraped from script metadata; use 'sync-profiles --apply'.",
    )
    update_p.add_argument(
        "--container-image", default=None,
        help="REJECTED: scraped from script metadata.",
    )
    update_p.add_argument(
        "--port", type=int, default=None,
        help="REJECTED: scraped from script metadata.",
    )
    update_p.add_argument(
        "--runtime", default=None,
        help="REJECTED: scraped from script metadata.",
    )

    # --- delete-profile (BL-032 AP-b4) ---
    delete_p = subparsers.add_parser(
        "delete-profile",
        help="Delete a profile (BL-032 AP-b4)",
    )
    delete_p.add_argument("profile_alias", help="The profile_alias to delete")
    delete_p.add_argument(
        "--force", action="store_true",
        help="Cascade-delete the runtime_instance if present (visible report).",
    )

    # --- generate-specs (BL-032 AP-b5) ---
    gen_p = subparsers.add_parser(
        "generate-specs",
        help="Generate Agent Spec YAMLs from Registry (BL-032 AP-b5)",
    )
    gen_scope = gen_p.add_mutually_exclusive_group(required=True)
    gen_scope.add_argument(
        "--device",
        help="Single device id (e.g. 'local2')",
    )
    gen_scope.add_argument(
        "--all",
        action="store_true",
        help=(
            "All devices in the default agent-specs map; devices without a "
            "configured output path are reported as skipped, not failures."
        ),
    )
    gen_p.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "Override default output directory (only meaningful with --device). "
            "Default per device is taken from _DEVICE_DEFAULT_AGENT_SPECS_DIRS."
        ),
    )
    gen_p.add_argument(
        "--script-dir",
        type=Path,
        default=None,
        help=(
            "Override default script directory for exec_template.script_name "
            "lookup (only meaningful with --device). Default per device is "
            "taken from _DEVICE_DEFAULT_SCRIPT_DIRS."
        ),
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
        "sync-profiles": cmd_sync_profiles,
        "add-profile": cmd_add_profile,
        "update-profile": cmd_update_profile,
        "delete-profile": cmd_delete_profile,
        "generate-specs": cmd_generate_specs,
    }

    handler = dispatch.get(args.command)
    if handler is None:
        parser.print_help()
        return 1

    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
