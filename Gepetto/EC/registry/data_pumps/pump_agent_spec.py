# ---
# Header_Standard: "V1.4"
# Title: "Pump: agent_spec JSON Unpack (Phase 1.3)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.PumpAgentSpec"
# FilePath: "Gepetto/EC/registry/data_pumps/pump_agent_spec.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Phase 1.3 of BL-046 Slice 2 Compact: parses the agent_spec JSON blob
#   in runtime_instances and unpacks it into structured target columns
#   (context_*, kv_cache_budget_*, kv_cache_dtype, kv_cache_dtype_allowed).
#   agent_spec column itself stays untouched until Phase 5 rebuild.
# DocID: "bcb046090103000000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Pump: unpack ``agent_spec`` JSON into structured ``runtime_instances`` columns.

Source (``runtime_instances.agent_spec`` JSON, schema_version 1.1) →
target columns (``runtime_instances``):

    defaults.max_context                                     → context_ui_max
    max(constraints.max_context.allowed)                     → context_max_technical
    defaults.kv_cache_budget                                 → kv_cache_budget_ui_max
    constraints.kv_cache_budget.runtime_overrides.<rt>.max
      ↳ fallback: constraints.kv_cache_budget.base_range.max → kv_cache_budget_max_technical
    defaults.kv_cache_dtype                                  → kv_cache_dtype       (vllm only)
    constraints.kv_cache_dtype.allowed                       → kv_cache_dtype_allowed (vllm only)

Out of scope for this pump (none of these are present in agent_spec):

    cli_flags  → stays default '{}' (handled later if a source surfaces)
    quirks     → stays default '{}' (no source — manual maintenance)
    fc_parser  → stays NULL (likely sourced from worker_governance.yaml in 1.4)

See ``BL-046_Slice_2_Compact_Tracker.md`` "Open Issues / Deviations"
for the rationale.

Rerun-safe: only rows with ``kv_cache_budget_ui_max IS NULL`` are touched.
agent_spec rows that are NULL (Ollama by Charter §8) are skipped silently
and counted separately.

CLI usage::

    python -m Gepetto.EC.registry.data_pumps.pump_agent_spec --report

Exit codes:
    0 — pump ran (possibly with reported anomalies)
    1 — infrastructure failure (DB unreachable, etc.)
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


# Target columns the pump may write. Used both for null-counter init and
# for the UPDATE statement assembly.
TARGET_COLUMNS: list[str] = [
    "context_ui_max",
    "context_max_technical",
    "kv_cache_budget_ui_max",
    "kv_cache_budget_max_technical",
    "kv_cache_dtype",
    "kv_cache_dtype_allowed",
]

# Indicator column for rerun-safety. NULL today across all 22 rows;
# becomes non-NULL on first successful pump for any row with agent_spec.
_RERUN_INDICATOR = "kv_cache_budget_ui_max"


# Default paths (mirror pump_sedcard).
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_REGISTRY_DB = _REPO_ROOT / "Gepetto" / "EC" / "registry" / "data" / "registry.db"
_DEFAULT_REPORT_DIR = _REPO_ROOT / "Z_Archiv" / "BL-046_Slice2_Compact_backup" / "pump_reports"


@dataclass
class PumpReport:
    """Outcome of a single pump invocation."""

    rows_total: int = 0
    rows_already_set: int = 0
    rows_no_spec: int = 0           # agent_spec IS NULL (Ollama et al.)
    rows_updated: int = 0
    rows_skipped_anomaly: int = 0
    anomalies: list[dict] = field(default_factory=list)
    fields_left_null: dict[str, int] = field(default_factory=dict)

    @property
    def is_clean(self) -> bool:
        return not self.anomalies

    def add_anomaly(self, profile_id: str, runtime: str, reason: str) -> None:
        self.anomalies.append({
            "profile_id": profile_id,
            "runtime": runtime,
            "reason": reason,
        })


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ----------------------------------------------------------------------
# Pure JSON-extraction helpers (no DB access)
# ----------------------------------------------------------------------

def _get_path(d: Any, path: list[str]) -> Any:
    """Walk a nested dict by dotted path; return None if any step missing."""
    cur = d
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def extract_targets(spec: dict, runtime: str) -> tuple[dict[str, Any], list[str]]:
    """Pull target-column values from a parsed ``agent_spec`` dict.

    Returns ``(values, anomaly_reasons)``.

    - ``values`` is a dict with one entry per ``TARGET_COLUMNS``; missing
      sources yield ``None``.
    - ``anomaly_reasons`` is a list of plausibility issues that should
      surface in the report. The values dict is still returned even if
      anomalies fired — the pump is a backfill, not a validator.
    """
    values: dict[str, Any] = {col: None for col in TARGET_COLUMNS}
    anomalies: list[str] = []

    # ---- context ---------------------------------------------------
    ctx_default = _get_path(spec, ["defaults", "max_context"])
    if isinstance(ctx_default, int):
        values["context_ui_max"] = ctx_default
    elif ctx_default is not None:
        anomalies.append(
            f"defaults.max_context is not int: {type(ctx_default).__name__}={ctx_default!r}"
        )

    ctx_allowed = _get_path(spec, ["constraints", "max_context", "allowed"])
    if isinstance(ctx_allowed, list) and ctx_allowed:
        ints = [v for v in ctx_allowed if isinstance(v, int)]
        if ints:
            values["context_max_technical"] = max(ints)
        if len(ints) != len(ctx_allowed):
            anomalies.append(
                f"constraints.max_context.allowed has non-int entries: {ctx_allowed!r}"
            )
    elif ctx_allowed is not None:
        anomalies.append(
            f"constraints.max_context.allowed not a list: {ctx_allowed!r}"
        )

    # Plausibility: defaults.max_context should be in the allowed list.
    if (
        values["context_ui_max"] is not None
        and isinstance(ctx_allowed, list)
        and ctx_allowed
        and values["context_ui_max"] not in ctx_allowed
    ):
        anomalies.append(
            f"defaults.max_context={values['context_ui_max']} "
            f"not in constraints.max_context.allowed={ctx_allowed!r}"
        )

    # ---- kv_cache_budget -------------------------------------------
    budget_default = _get_path(spec, ["defaults", "kv_cache_budget"])
    if isinstance(budget_default, (int, float)):
        values["kv_cache_budget_ui_max"] = float(budget_default)
    elif budget_default is not None:
        anomalies.append(
            f"defaults.kv_cache_budget not numeric: {budget_default!r}"
        )

    # Per-runtime override has priority over base_range.max.
    override_max = _get_path(
        spec,
        ["constraints", "kv_cache_budget", "runtime_overrides", runtime, "max"],
    )
    base_max = _get_path(
        spec,
        ["constraints", "kv_cache_budget", "base_range", "max"],
    )
    if isinstance(override_max, (int, float)):
        values["kv_cache_budget_max_technical"] = float(override_max)
    elif isinstance(base_max, (int, float)):
        values["kv_cache_budget_max_technical"] = float(base_max)
    elif override_max is not None or base_max is not None:
        anomalies.append(
            f"kv_cache_budget max not numeric: override={override_max!r} base={base_max!r}"
        )

    # Plausibility: ui_max <= max_technical.
    if (
        values["kv_cache_budget_ui_max"] is not None
        and values["kv_cache_budget_max_technical"] is not None
        and values["kv_cache_budget_ui_max"] > values["kv_cache_budget_max_technical"]
    ):
        anomalies.append(
            f"defaults.kv_cache_budget={values['kv_cache_budget_ui_max']} > "
            f"effective max={values['kv_cache_budget_max_technical']}"
        )

    # ---- kv_cache_dtype (vllm-only field; trt has none) ------------
    dtype_default = _get_path(spec, ["defaults", "kv_cache_dtype"])
    if isinstance(dtype_default, str):
        values["kv_cache_dtype"] = dtype_default
    elif dtype_default is not None:
        anomalies.append(
            f"defaults.kv_cache_dtype not str: {dtype_default!r}"
        )

    dtype_allowed = _get_path(spec, ["constraints", "kv_cache_dtype", "allowed"])
    if isinstance(dtype_allowed, list):
        if all(isinstance(v, str) for v in dtype_allowed):
            values["kv_cache_dtype_allowed"] = json.dumps(dtype_allowed)
        else:
            anomalies.append(
                f"constraints.kv_cache_dtype.allowed has non-str entries: {dtype_allowed!r}"
            )
    elif dtype_allowed is not None:
        anomalies.append(
            f"constraints.kv_cache_dtype.allowed not a list: {dtype_allowed!r}"
        )

    # Plausibility: defaults.kv_cache_dtype should be in allowed list.
    if (
        values["kv_cache_dtype"] is not None
        and isinstance(dtype_allowed, list)
        and dtype_allowed
        and values["kv_cache_dtype"] not in dtype_allowed
    ):
        anomalies.append(
            f"defaults.kv_cache_dtype={values['kv_cache_dtype']!r} "
            f"not in constraints.kv_cache_dtype.allowed={dtype_allowed!r}"
        )

    return values, anomalies


# ----------------------------------------------------------------------
# DB-side runner
# ----------------------------------------------------------------------

def run(registry_db: Path) -> PumpReport:
    """Execute the agent_spec backfill against ``registry_db``.

    Returns the report. Caller is responsible for persisting it via
    :func:`write_report`.
    """
    if not registry_db.exists():
        raise FileNotFoundError(f"Registry DB not found: {registry_db}")

    report = PumpReport()
    for col in TARGET_COLUMNS:
        report.fields_left_null[col] = 0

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
            "SELECT runtime_profile_id, runtime, agent_spec, "
            f"  {_RERUN_INDICATOR} AS rerun_indicator "
            "FROM runtime_instances "
            "ORDER BY runtime_profile_id"
        ).fetchall()
        report.rows_total = len(rows)

        set_clause = ", ".join(f"{c} = ?" for c in TARGET_COLUMNS)
        update_sql = (
            f"UPDATE runtime_instances SET {set_clause} "
            f"WHERE runtime_profile_id = ? AND {_RERUN_INDICATOR} IS NULL"
        )

        for row in rows:
            profile_id = row["runtime_profile_id"]
            runtime = row["runtime"]
            raw_spec = row["agent_spec"]
            indicator = row["rerun_indicator"]

            if indicator is not None:
                report.rows_already_set += 1
                continue

            if raw_spec is None:
                report.rows_no_spec += 1
                continue

            try:
                spec = json.loads(raw_spec)
            except json.JSONDecodeError as exc:
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, runtime,
                    f"JSON parse error: {exc}",
                )
                continue

            if not isinstance(spec, dict):
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, runtime,
                    f"agent_spec is not a JSON object (got {type(spec).__name__})",
                )
                continue

            values, anomaly_reasons = extract_targets(spec, runtime)
            for reason in anomaly_reasons:
                report.add_anomaly(profile_id, runtime, reason)

            for col in TARGET_COLUMNS:
                if values[col] is None:
                    report.fields_left_null[col] += 1

            params = [values[col] for col in TARGET_COLUMNS] + [profile_id]
            conn.execute(update_sql, params)
            report.rows_updated += 1
            logger.info(
                "agent_spec unpacked: %s (runtime=%s)", profile_id, runtime,
            )

        conn.commit()

    return report


# ----------------------------------------------------------------------
# Report writer
# ----------------------------------------------------------------------

def write_report(report: PumpReport, report_dir: Path) -> Path:
    """Persist ``report`` as Markdown under ``report_dir``."""
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = report_dir / f"pump_agent_spec_{timestamp}.md"

    lines: list[str] = []
    lines.append("# Pump Report: agent_spec Unpack")
    lines.append("")
    lines.append(f"**Generated:** {_now_iso()}")
    lines.append(f"**Pump:** `pump_agent_spec`")
    lines.append(f"**Phase:** BL-046 Slice 2 Compact, Phase 1.3")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Total rows scanned: **{report.rows_total}**")
    lines.append(f"- Rows already had targets set: {report.rows_already_set}")
    lines.append(
        f"- Rows skipped (agent_spec IS NULL, e.g. Ollama): {report.rows_no_spec}"
    )
    lines.append(f"- Rows updated this run: **{report.rows_updated}**")
    lines.append(f"- Rows skipped due to anomaly: {report.rows_skipped_anomaly}")
    lines.append("")
    lines.append("## Mapping (agent_spec JSON → runtime_instances)")
    lines.append("")
    lines.append("| Source path | Target column |")
    lines.append("|---|---|")
    lines.append("| `defaults.max_context` | `context_ui_max` |")
    lines.append("| `max(constraints.max_context.allowed)` | `context_max_technical` |")
    lines.append("| `defaults.kv_cache_budget` | `kv_cache_budget_ui_max` |")
    lines.append(
        "| `constraints.kv_cache_budget.runtime_overrides.<rt>.max` "
        "→ fallback `…base_range.max` | `kv_cache_budget_max_technical` |"
    )
    lines.append("| `defaults.kv_cache_dtype` (vllm only) | `kv_cache_dtype` |")
    lines.append(
        "| `constraints.kv_cache_dtype.allowed` (vllm only) | `kv_cache_dtype_allowed` |"
    )
    lines.append("")
    lines.append("## Out-of-Scope Columns")
    lines.append("")
    lines.append(
        "These were originally listed for Phase 1.3 in concept v0.2 §3.1, "
        "but the live `agent_spec` JSON contains no source for them. "
        "See tracker \"Open Issues / Deviations\" for the deferral."
    )
    lines.append("")
    lines.append("| Column | Disposition |")
    lines.append("|---|---|")
    lines.append("| `cli_flags` | Stays default `'{}'` — no source in agent_spec. |")
    lines.append("| `quirks` | Stays default `'{}'` — manual curation later. |")
    lines.append("| `fc_parser` | Stays NULL — likely sourced from worker_governance.yaml in Phase 1.4. |")
    lines.append("")
    lines.append("## Fields Left NULL (target column not derivable for that row)")
    lines.append("")
    if any(v > 0 for v in report.fields_left_null.values()):
        lines.append("| Target column | NULL count |")
        lines.append("|---|---|")
        for col, n in report.fields_left_null.items():
            if n > 0:
                lines.append(f"| `{col}` | {n} |")
        lines.append("")
        lines.append(
            "*Note: `kv_cache_dtype` and `kv_cache_dtype_allowed` are vllm-only "
            "fields by spec convention — TensorRT bakes the dtype into the engine "
            "at build time, so trt rows legitimately leave these NULL.*"
        )
    else:
        lines.append("*(none — every target field was populated for every updated row)*")
    lines.append("")
    if report.anomalies:
        lines.append("## Anomalies")
        lines.append("")
        lines.append("| profile_id | runtime | reason |")
        lines.append("|---|---|---|")
        for a in report.anomalies:
            lines.append(
                f"| `{a['profile_id']}` | `{a['runtime']}` | {a['reason']} |"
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
        description="Unpack agent_spec JSON into structured runtime_instances columns.",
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

    print(f"Total rows:    {report.rows_total}")
    print(f"Already set:   {report.rows_already_set}")
    print(f"No agent_spec: {report.rows_no_spec}")
    print(f"Updated:       {report.rows_updated}")
    print(f"Anomalies:     {report.rows_skipped_anomaly}")
    nulls = sum(report.fields_left_null.values())
    if nulls:
        print(f"Target NULLs:  {nulls} (see report for breakdown)")

    if args.report:
        report_path = write_report(report, args.report_dir)
        print(f"Report written: {report_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
