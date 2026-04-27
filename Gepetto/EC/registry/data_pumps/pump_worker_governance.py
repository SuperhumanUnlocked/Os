# ---
# Header_Standard: "V1.4"
# Title: "Pump: Worker Governance YAML Unpack (Phase 1.4)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.PumpWorkerGovernance"
# FilePath: "Gepetto/EC/registry/data_pumps/pump_worker_governance.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Phase 1.4 of BL-046 Slice 2 Compact: reads MK/policies/worker_governance.yaml
#   and backfills the worker-related columns in runtime_instances. Match key
#   is model_id. YAML entry implies worker_capable=True. The YAML file
#   itself stays in place until Phase 5.3 (git rm).
# DocID: "bcb046090104000000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Pump: backfill worker-governance columns from worker_governance.yaml.

Source (``Gepetto/MK/policies/worker_governance.yaml``) → target columns
(``runtime_instances``):

    <key>                  → match against runtime_instances.model_id
    .status                → worker_status
    .max_tokens            → default_max_tokens
    .temperature           → default_temperature
    .context_limit         → worker_context_limit
    (presence of entry)    → worker_capable = True

Match strategy: exact string match between the YAML key and
``runtime_instances.model_id``. One YAML entry may match N runtime
instance rows (e.g. one model running both as vllm and tensorrt).
All matched rows receive the same overlay.

Out of scope (no source in worker_governance.yaml):

    fc_parser   → stays NULL — manual curation in Phase 2.3 tooling
    cli_flags   → stays default '{}'
    quirks      → stays default '{}'

Rerun-safe: only rows with ``worker_status IS NULL`` are touched.
Rows whose ``model_id`` is absent from the YAML are left untouched
(they remain ``worker_capable = False`` per DB default — by design,
since YAML presence IS the worker_capable signal per Charter §3.2).

CLI usage::

    python -m Gepetto.EC.registry.data_pumps.pump_worker_governance --report

Exit codes:
    0 — pump ran (possibly with reported anomalies)
    1 — infrastructure failure (DB / YAML unreachable, parse error)
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger(__name__)


# Allowed values for worker_status (mirrors CHECK constraint from migration 003).
_ALLOWED_STATUS = {"recommended", "supported", "experimental", "paused"}

# Required keys per YAML entry.
_REQUIRED_FIELDS = ("status", "max_tokens", "temperature", "context_limit")

# Indicator column for rerun-safety. NULL today across all 22 rows;
# becomes one of the four enum strings on first successful pump.
_RERUN_INDICATOR = "worker_status"


# Default paths.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_REGISTRY_DB = _REPO_ROOT / "Gepetto" / "EC" / "registry" / "data" / "registry.db"
_DEFAULT_YAML_PATH = _REPO_ROOT / "Gepetto" / "MK" / "policies" / "worker_governance.yaml"
_DEFAULT_REPORT_DIR = _REPO_ROOT / "Z_Archiv" / "BL-046_Slice2_Compact_backup" / "pump_reports"


@dataclass
class PumpReport:
    """Outcome of a single pump invocation."""

    rows_total: int = 0
    rows_already_set: int = 0
    rows_no_governance_entry: int = 0   # model_id not in YAML — by design
    rows_updated: int = 0
    rows_skipped_anomaly: int = 0

    yaml_entries_total: int = 0
    yaml_orphans: list[str] = field(default_factory=list)  # YAML key with no DB hit

    anomalies: list[dict] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return not self.anomalies and not self.yaml_orphans

    def add_anomaly(self, profile_id: str, model_id: str, reason: str) -> None:
        self.anomalies.append({
            "profile_id": profile_id,
            "model_id": model_id,
            "reason": reason,
        })


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ----------------------------------------------------------------------
# Pure YAML-validation helpers (no DB access)
# ----------------------------------------------------------------------

def validate_entry(entry: Any) -> list[str]:
    """Return a list of validation issues for a single YAML entry.

    Empty list = entry is valid. Non-empty = entry is malformed and
    matched rows must be skipped.
    """
    issues: list[str] = []
    if not isinstance(entry, dict):
        return [f"entry is not a dict (got {type(entry).__name__})"]

    for fname in _REQUIRED_FIELDS:
        if fname not in entry:
            issues.append(f"missing required field '{fname}'")

    status = entry.get("status")
    if status is not None and status not in _ALLOWED_STATUS:
        issues.append(
            f"status={status!r} not in allowed set {sorted(_ALLOWED_STATUS)}"
        )

    max_tokens = entry.get("max_tokens")
    if max_tokens is not None and not isinstance(max_tokens, int):
        issues.append(f"max_tokens not int: {max_tokens!r}")

    temp = entry.get("temperature")
    if temp is not None and not isinstance(temp, (int, float)):
        issues.append(f"temperature not numeric: {temp!r}")

    ctx_limit = entry.get("context_limit")
    if ctx_limit is not None and not isinstance(ctx_limit, int):
        issues.append(f"context_limit not int: {ctx_limit!r}")

    return issues


def load_yaml(yaml_path: Path) -> dict[str, dict]:
    """Load and minimally normalise the worker_governance YAML.

    Returns the dict mapped under top-level ``worker_governance`` key.
    Raises ``RuntimeError`` if the structure is malformed at top level.
    """
    if not yaml_path.exists():
        raise FileNotFoundError(f"YAML file not found: {yaml_path}")

    with yaml_path.open(encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as exc:
            raise RuntimeError(f"YAML parse error in {yaml_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(
            f"YAML top level is not a mapping (got {type(data).__name__})"
        )

    inner = data.get("worker_governance")
    if not isinstance(inner, dict):
        raise RuntimeError(
            "YAML missing 'worker_governance' top-level key, or it is not a mapping"
        )

    return inner


# ----------------------------------------------------------------------
# DB-side runner
# ----------------------------------------------------------------------

def run(registry_db: Path, yaml_path: Path) -> PumpReport:
    """Execute the worker-governance backfill.

    Returns the report. Caller is responsible for persisting it via
    :func:`write_report`.
    """
    if not registry_db.exists():
        raise FileNotFoundError(f"Registry DB not found: {registry_db}")

    governance = load_yaml(yaml_path)

    report = PumpReport()
    report.yaml_entries_total = len(governance)

    # Track which YAML keys never matched a DB row.
    matched_keys: set[str] = set()

    with closing(sqlite3.connect(str(registry_db))) as conn:
        conn.row_factory = sqlite3.Row

        tables = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "runtime_instances" not in tables:
            raise RuntimeError("runtime_instances table missing")

        rows = conn.execute(
            "SELECT runtime_profile_id, model_id, "
            f"  {_RERUN_INDICATOR} AS rerun_indicator "
            "FROM runtime_instances "
            "ORDER BY runtime_profile_id"
        ).fetchall()
        report.rows_total = len(rows)

        update_sql = (
            "UPDATE runtime_instances SET "
            "  worker_status = ?, "
            "  default_max_tokens = ?, "
            "  default_temperature = ?, "
            "  worker_context_limit = ?, "
            "  worker_capable = 1 "
            f"WHERE runtime_profile_id = ? AND {_RERUN_INDICATOR} IS NULL"
        )

        for row in rows:
            profile_id = row["runtime_profile_id"]
            model_id = row["model_id"]
            indicator = row["rerun_indicator"]

            if indicator is not None:
                report.rows_already_set += 1
                # If a YAML entry exists for this model_id, mark it matched
                # so we don't report it as orphan even though we skipped.
                if model_id in governance:
                    matched_keys.add(model_id)
                continue

            entry = governance.get(model_id)
            if entry is None:
                report.rows_no_governance_entry += 1
                continue

            matched_keys.add(model_id)

            issues = validate_entry(entry)
            if issues:
                report.rows_skipped_anomaly += 1
                for issue in issues:
                    report.add_anomaly(profile_id, model_id, issue)
                continue

            params = (
                entry["status"],
                entry["max_tokens"],
                float(entry["temperature"]),
                entry["context_limit"],
                profile_id,
            )
            conn.execute(update_sql, params)
            report.rows_updated += 1
            logger.info(
                "worker governance applied: %s (model=%s, status=%s)",
                profile_id, model_id, entry["status"],
            )

        conn.commit()

    # YAML orphans: keys that never matched any DB row.
    report.yaml_orphans = sorted(set(governance.keys()) - matched_keys)

    return report


# ----------------------------------------------------------------------
# Report writer
# ----------------------------------------------------------------------

def write_report(report: PumpReport, report_dir: Path) -> Path:
    """Persist ``report`` as Markdown under ``report_dir``."""
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = report_dir / f"pump_worker_governance_{timestamp}.md"

    lines: list[str] = []
    lines.append("# Pump Report: Worker Governance Backfill")
    lines.append("")
    lines.append(f"**Generated:** {_now_iso()}")
    lines.append(f"**Pump:** `pump_worker_governance`")
    lines.append(f"**Phase:** BL-046 Slice 2 Compact, Phase 1.4")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- YAML entries total: **{report.yaml_entries_total}**")
    lines.append(f"- DB rows total: **{report.rows_total}**")
    lines.append(f"- Rows already had targets set: {report.rows_already_set}")
    lines.append(
        f"- Rows skipped (no governance entry, model_id absent in YAML): "
        f"{report.rows_no_governance_entry}"
    )
    lines.append(f"- Rows updated this run: **{report.rows_updated}**")
    lines.append(f"- Rows skipped due to anomaly: {report.rows_skipped_anomaly}")
    lines.append("")
    lines.append("## Mapping (worker_governance.yaml → runtime_instances)")
    lines.append("")
    lines.append("| Source path | Target column |")
    lines.append("|---|---|")
    lines.append("| `<key>` matched against `model_id` | (filter) |")
    lines.append("| `.status` | `worker_status` |")
    lines.append("| `.max_tokens` | `default_max_tokens` |")
    lines.append("| `.temperature` | `default_temperature` |")
    lines.append("| `.context_limit` | `worker_context_limit` |")
    lines.append("| (presence of entry) | `worker_capable = 1` |")
    lines.append("")
    lines.append("## Out-of-Scope Columns")
    lines.append("")
    lines.append(
        "These columns were originally listed for Phase 1 backfill but have no "
        "source in `worker_governance.yaml`:"
    )
    lines.append("")
    lines.append("| Column | Disposition |")
    lines.append("|---|---|")
    lines.append(
        "| `fc_parser` | Stays NULL. Not in YAML. Manual curation in Phase 2.3 tooling. |"
    )
    lines.append("| `cli_flags` | Stays default `'{}'`. No source. |")
    lines.append("| `quirks` | Stays default `'{}'`. No source. |")
    lines.append("")
    lines.append("## Coverage")
    lines.append("")
    lines.append(
        f"By design, only DB rows whose `model_id` appears as a key in "
        f"`worker_governance.yaml` receive a worker-governance overlay "
        f"(presence in YAML implies worker eligibility per Charter §3.2). "
        f"{report.rows_no_governance_entry} of {report.rows_total} rows have no entry "
        f"and are left at default `worker_capable=0` — this is correct, not an anomaly."
    )
    lines.append("")
    if report.yaml_orphans:
        lines.append("## YAML Orphans")
        lines.append("")
        lines.append(
            "These YAML keys did not match any `runtime_instances.model_id`. "
            "Operator should review whether the YAML entry is stale or whether "
            "a profile is missing."
        )
        lines.append("")
        lines.append("| YAML key |")
        lines.append("|---|")
        for key in report.yaml_orphans:
            lines.append(f"| `{key}` |")
        lines.append("")
    else:
        lines.append("## YAML Orphans")
        lines.append("")
        lines.append("*(none — every YAML key matched at least one runtime instance)*")
        lines.append("")
    if report.anomalies:
        lines.append("## Anomalies")
        lines.append("")
        lines.append("| profile_id | model_id | reason |")
        lines.append("|---|---|---|")
        for a in report.anomalies:
            lines.append(
                f"| `{a['profile_id']}` | `{a['model_id']}` | {a['reason']} |"
            )
        lines.append("")
    else:
        lines.append("## Anomalies")
        lines.append("")
        lines.append("*(none)*")
        lines.append("")
    lines.append("## Status")
    lines.append("")
    lines.append(
        "✅ CLEAN" if report.is_clean
        else "⚠️ ANOMALIES — review before Phase-5 drops"
    )
    lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill worker-governance columns from worker_governance.yaml.",
    )
    parser.add_argument(
        "--registry-db", type=Path, default=_DEFAULT_REGISTRY_DB,
        help=f"Registry DB path (default: {_DEFAULT_REGISTRY_DB})",
    )
    parser.add_argument(
        "--yaml-path", type=Path, default=_DEFAULT_YAML_PATH,
        help=f"worker_governance.yaml path (default: {_DEFAULT_YAML_PATH})",
    )
    parser.add_argument(
        "--report", action="store_true",
        help="Write a Markdown report under the default report directory.",
    )
    parser.add_argument(
        "--report-dir", type=Path, default=_DEFAULT_REPORT_DIR,
        help=f"Report directory (default: {_DEFAULT_REPORT_DIR})",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Enable INFO-level logging.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        report = run(args.registry_db, args.yaml_path)
    except (FileNotFoundError, RuntimeError) as exc:
        logger.error("infrastructure failure: %s", exc)
        return 1

    print(f"YAML entries:      {report.yaml_entries_total}")
    print(f"Total rows:        {report.rows_total}")
    print(f"Already set:       {report.rows_already_set}")
    print(f"No gov. entry:     {report.rows_no_governance_entry}")
    print(f"Updated:           {report.rows_updated}")
    print(f"Anomalies:         {report.rows_skipped_anomaly}")
    if report.yaml_orphans:
        print(f"YAML orphans:      {len(report.yaml_orphans)} ({report.yaml_orphans})")

    if args.report:
        report_path = write_report(report, args.report_dir)
        print(f"Report written: {report_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
