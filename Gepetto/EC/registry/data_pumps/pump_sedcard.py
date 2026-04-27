# ---
# Header_Standard: "V1.4"
# Title: "Pump: Sedcard Backfill (Phase 1.2)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.PumpSedcard"
# FilePath: "Gepetto/EC/registry/data_pumps/pump_sedcard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Phase 1.2 of BL-046 Slice 2 Compact: backfills the 10 denormalised
#   sedcard columns in runtime_instances from the legacy models table.
#   models stays untouched until Phase 5. Anomalies (orphan model_id,
#   missing source rows) are reported, target row stays NULL.
# DocID: "bcb046090102000000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Pump: backfill ``runtime_instances`` sedcard columns from ``models``.

Source columns (``models``) → target columns (``runtime_instances``):

    display_name        → model_display_name
    model_family        → model_family
    parameter_count     → parameter_count
    quantization        → quantization
    training_language   → training_language
    strengths           → strengths
    response_time_avg   → response_time_avg
    work_quality        → work_quality
    reasoning_depth     → reasoning_depth
    notes               → notes

Rerun-safe: only rows with ``model_display_name IS NULL`` are touched.
The ``models`` table itself is read-only for this pump and is dropped
in Phase 5 once the consumer cut is verified.

CLI usage::

    python -m Gepetto.EC.registry.data_pumps.pump_sedcard --report

Exit codes:
    0 — pump ran (possibly with reported anomalies)
    1 — infrastructure failure (DB unreachable, etc.)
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
from typing import Optional

logger = logging.getLogger(__name__)


# Source-to-target mapping: identical names except for display_name → model_display_name.
SEDCARD_COLUMNS: list[tuple[str, str]] = [
    ("display_name", "model_display_name"),
    ("model_family", "model_family"),
    ("parameter_count", "parameter_count"),
    ("quantization", "quantization"),
    ("training_language", "training_language"),
    ("strengths", "strengths"),
    ("response_time_avg", "response_time_avg"),
    ("work_quality", "work_quality"),
    ("reasoning_depth", "reasoning_depth"),
    ("notes", "notes"),
]

# Indicator column for rerun-safety.
_RERUN_INDICATOR = "model_display_name"


# Default paths.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_REGISTRY_DB = _REPO_ROOT / "Gepetto" / "EC" / "registry" / "data" / "registry.db"
_DEFAULT_REPORT_DIR = _REPO_ROOT / "Z_Archiv" / "BL-046_Slice2_Compact_backup" / "pump_reports"


@dataclass
class PumpReport:
    """Outcome of a single pump invocation."""

    rows_total: int = 0
    rows_already_set: int = 0
    rows_updated: int = 0
    rows_skipped_anomaly: int = 0
    anomalies: list[dict] = field(default_factory=list)
    fields_left_null: dict[str, int] = field(default_factory=dict)

    @property
    def is_clean(self) -> bool:
        return not self.anomalies

    def add_anomaly(self, profile_id: str, model_id: str, reason: str) -> None:
        self.anomalies.append({
            "profile_id": profile_id,
            "model_id": model_id,
            "reason": reason,
        })


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run(registry_db: Path) -> PumpReport:
    """Execute the sedcard backfill against ``registry_db``.

    Returns the report. Caller is responsible for persisting it via
    :func:`write_report`.
    """
    if not registry_db.exists():
        raise FileNotFoundError(f"Registry DB not found: {registry_db}")

    report = PumpReport()
    # Pre-init the null-counter for every target column.
    for _, target in SEDCARD_COLUMNS:
        report.fields_left_null[target] = 0

    with closing(sqlite3.connect(str(registry_db))) as conn:
        conn.row_factory = sqlite3.Row

        # Verify both tables exist before doing anything.
        tables = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "runtime_instances" not in tables:
            raise RuntimeError("runtime_instances table missing")
        if "models" not in tables:
            raise RuntimeError(
                "models table missing — sedcard pump cannot run without source"
            )

        rows = conn.execute(
            "SELECT runtime_profile_id, model_id, "
            f"  {_RERUN_INDICATOR} AS rerun_indicator "
            "FROM runtime_instances "
            "ORDER BY runtime_profile_id"
        ).fetchall()
        report.rows_total = len(rows)

        # Build the UPDATE template once.
        target_cols = [t for _, t in SEDCARD_COLUMNS]
        set_clause = ", ".join(f"{c} = ?" for c in target_cols)
        update_sql = (
            f"UPDATE runtime_instances SET {set_clause} "
            f"WHERE runtime_profile_id = ? AND {_RERUN_INDICATOR} IS NULL"
        )

        for row in rows:
            profile_id = row["runtime_profile_id"]
            model_id = row["model_id"]
            indicator = row["rerun_indicator"]

            if indicator is not None:
                report.rows_already_set += 1
                continue

            # Fetch source row from models.
            source = conn.execute(
                "SELECT " + ", ".join(s for s, _ in SEDCARD_COLUMNS)
                + " FROM models WHERE model_id = ?",
                (model_id,),
            ).fetchone()

            if source is None:
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, model_id,
                    f"orphan: no row in models with model_id='{model_id}'",
                )
                continue

            # Build the value tuple in target order.
            values: list = []
            for src, tgt in SEDCARD_COLUMNS:
                v = source[src]
                values.append(v)
                if v is None:
                    report.fields_left_null[tgt] += 1
            values.append(profile_id)

            conn.execute(update_sql, values)
            report.rows_updated += 1
            logger.info(
                "sedcard backfilled: %s (model=%s)",
                profile_id, model_id,
            )

        conn.commit()

    return report


def write_report(report: PumpReport, report_dir: Path) -> Path:
    """Persist ``report`` as Markdown under ``report_dir``."""
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = report_dir / f"pump_sedcard_{timestamp}.md"

    lines: list[str] = []
    lines.append("# Pump Report: Sedcard Backfill")
    lines.append("")
    lines.append(f"**Generated:** {_now_iso()}")
    lines.append(f"**Pump:** `pump_sedcard`")
    lines.append(f"**Phase:** BL-046 Slice 2 Compact, Phase 1.2")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Total rows scanned: **{report.rows_total}**")
    lines.append(f"- Rows already had sedcard set: {report.rows_already_set}")
    lines.append(f"- Rows updated this run: **{report.rows_updated}**")
    lines.append(f"- Rows skipped due to anomaly: {report.rows_skipped_anomaly}")
    lines.append("")
    lines.append("## Mapping (models → runtime_instances)")
    lines.append("")
    lines.append("| Source (models) | Target (runtime_instances) |")
    lines.append("|---|---|")
    for src, tgt in SEDCARD_COLUMNS:
        lines.append(f"| `{src}` | `{tgt}` |")
    lines.append("")
    lines.append("## Fields Left NULL (source value was NULL)")
    lines.append("")
    if any(v > 0 for v in report.fields_left_null.values()):
        lines.append("| Target column | NULL count |")
        lines.append("|---|---|")
        for col, n in report.fields_left_null.items():
            if n > 0:
                lines.append(f"| `{col}` | {n} |")
        lines.append("")
        lines.append(
            "*Note: NULL in the target column reflects NULL in the source. "
            "This is expected for sparsely-populated sedcards (e.g. notes, "
            "training_language). Operator review recommended only if a "
            "field was expected to be set everywhere.*"
        )
    else:
        lines.append("*(none — every source field was populated)*")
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
        description="Backfill runtime_instances sedcard columns from models."
    )
    parser.add_argument(
        "--registry-db", type=Path, default=_DEFAULT_REGISTRY_DB,
        help=f"Registry DB path (default: {_DEFAULT_REGISTRY_DB})",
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
        report = run(args.registry_db)
    except (FileNotFoundError, RuntimeError) as exc:
        logger.error("infrastructure failure: %s", exc)
        return 1

    print(f"Total rows: {report.rows_total}")
    print(f"Already set: {report.rows_already_set}")
    print(f"Updated:     {report.rows_updated}")
    print(f"Anomalies:   {report.rows_skipped_anomaly}")
    nulls = sum(report.fields_left_null.values())
    if nulls:
        print(f"Source NULLs propagated: {nulls} (see report for breakdown)")

    if args.report:
        report_path = write_report(report, args.report_dir)
        print(f"Report written: {report_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
