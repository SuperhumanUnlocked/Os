# ---
# Header_Standard: "V1.4"
# Title: "Pump: client_id Backfill (Phase 1.1)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.PumpClientId"
# FilePath: "Gepetto/EC/registry/data_pumps/pump_client_id.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Phase 1.1 of BL-046 Slice 2 Compact: backfills the runtime_instances.
#   client_id column from a static device→slot mapping. Validates each
#   target slot against MK/governance.db (must exist, must not be
#   internal_0). Anomalies are reported, target row stays NULL.
# DocID: "bcb046090101000000000000000000a1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Slots"
# DependsOn: []
# ---
"""Pump: backfill ``runtime_instances.client_id`` from device mapping.

Mapping is intentionally explicit and small (Concept v0.2 §5 Phase 1).
Devices not in the mapping are reported as anomalies, not silently
defaulted. Devices mapping to an absent or forbidden slot in MK are
also reported as anomalies.

Rerun-safe: only rows with ``client_id IS NULL`` are touched. A second
run after a successful first run does nothing (or only retries previously
failed rows after the operator fixed the underlying cause).

CLI usage::

    python -m Gepetto.EC.registry.data_pumps.pump_client_id --report

Exit codes:
    0 — pump ran (possibly with reported anomalies)
    1 — infrastructure failure (DB unreachable, MK store missing, etc.)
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

from Gepetto.MK.governance.slots import ALL_SLOTS
from Gepetto.MK.governance.store import MKStore

logger = logging.getLogger(__name__)


# Static mapping per Concept v0.2 §5 Phase 1.
# Devices listed here are mapped to MK slots. Devices not listed are
# treated as anomalies.
DEVICE_TO_SLOT: dict[str, str] = {
    "spark": "internal_2",
    "proart": "internal_1",
}

# Slot that must never appear as a client_id on a runtime_instance.
# internal_0 is the operator slot per Charter §3.3 — providers only.
FORBIDDEN_SLOT: str = "internal_0"


# Default paths (overridable via CLI).
_REPO_ROOT = Path(__file__).resolve().parents[4]  # Lab\
_DEFAULT_REGISTRY_DB = _REPO_ROOT / "Gepetto" / "EC" / "registry" / "data" / "registry.db"
_DEFAULT_MK_DB = _REPO_ROOT / "Gepetto" / "MK" / "governance" / "data" / "governance.db"
_DEFAULT_REPORT_DIR = _REPO_ROOT / "Z_Archiv" / "BL-046_Slice2_Compact_backup" / "pump_reports"


@dataclass
class PumpReport:
    """Outcome of a single pump invocation."""

    rows_total: int = 0
    rows_already_set: int = 0
    rows_updated: int = 0
    rows_skipped_anomaly: int = 0
    anomalies: list[dict] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        """True if no anomalies were recorded."""
        return not self.anomalies

    def add_anomaly(self, profile_id: str, device: str, reason: str) -> None:
        self.anomalies.append({
            "profile_id": profile_id,
            "device": device,
            "reason": reason,
        })


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run(
    registry_db: Path,
    mk_db: Path,
) -> PumpReport:
    """Execute the backfill against ``registry_db``, validating slots in ``mk_db``.

    Returns the report. Caller is responsible for persisting it via
    :func:`write_report`.
    """
    if not registry_db.exists():
        raise FileNotFoundError(f"Registry DB not found: {registry_db}")
    if not mk_db.exists():
        raise FileNotFoundError(f"MK governance DB not found: {mk_db}")

    mk = MKStore(mk_db)
    report = PumpReport()

    with closing(sqlite3.connect(str(registry_db))) as conn:
        conn.row_factory = sqlite3.Row

        rows = conn.execute(
            "SELECT runtime_profile_id, device, client_id "
            "FROM runtime_instances "
            "ORDER BY runtime_profile_id"
        ).fetchall()
        report.rows_total = len(rows)

        for row in rows:
            profile_id = row["runtime_profile_id"]
            device = row["device"]
            current = row["client_id"]

            if current is not None:
                report.rows_already_set += 1
                continue

            target_slot = DEVICE_TO_SLOT.get(device)
            if target_slot is None:
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, device,
                    f"device '{device}' not in DEVICE_TO_SLOT mapping",
                )
                continue

            if target_slot not in ALL_SLOTS:
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, device,
                    f"target slot '{target_slot}' not in 7-slot universe",
                )
                continue

            if target_slot == FORBIDDEN_SLOT:
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, device,
                    f"target slot '{target_slot}' is operator slot, forbidden as provider",
                )
                continue

            mk_client = mk.get_client(target_slot)
            if mk_client is None:
                report.rows_skipped_anomaly += 1
                report.add_anomaly(
                    profile_id, device,
                    f"target slot '{target_slot}' not present in MK governance.db",
                )
                continue

            conn.execute(
                "UPDATE runtime_instances SET client_id = ? "
                "WHERE runtime_profile_id = ? AND client_id IS NULL",
                (target_slot, profile_id),
            )
            report.rows_updated += 1
            logger.info(
                "client_id backfilled: %s (%s) -> %s",
                profile_id, device, target_slot,
            )

        conn.commit()

    return report


def write_report(report: PumpReport, report_dir: Path) -> Path:
    """Persist ``report`` as Markdown under ``report_dir``. Returns file path."""
    report_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = report_dir / f"pump_client_id_{timestamp}.md"

    lines: list[str] = []
    lines.append("# Pump Report: client_id Backfill")
    lines.append("")
    lines.append(f"**Generated:** {_now_iso()}")
    lines.append(f"**Pump:** `pump_client_id`")
    lines.append(f"**Phase:** BL-046 Slice 2 Compact, Phase 1.1")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Total rows scanned: **{report.rows_total}**")
    lines.append(f"- Rows already had `client_id` set: {report.rows_already_set}")
    lines.append(f"- Rows updated this run: **{report.rows_updated}**")
    lines.append(f"- Rows skipped due to anomaly: {report.rows_skipped_anomaly}")
    lines.append("")
    lines.append("## Mapping Used")
    lines.append("")
    lines.append("| Device | Target Slot |")
    lines.append("|---|---|")
    for device, slot in DEVICE_TO_SLOT.items():
        lines.append(f"| `{device}` | `{slot}` |")
    lines.append("")
    if report.anomalies:
        lines.append("## Anomalies")
        lines.append("")
        lines.append("| profile_id | device | reason |")
        lines.append("|---|---|---|")
        for a in report.anomalies:
            lines.append(
                f"| `{a['profile_id']}` | `{a['device']}` | {a['reason']} |"
            )
        lines.append("")
    else:
        lines.append("## Anomalies")
        lines.append("")
        lines.append("*(none)*")
        lines.append("")
    lines.append("## Status")
    lines.append("")
    lines.append("✅ CLEAN" if report.is_clean else "⚠️ ANOMALIES — review before Phase-5 drops")
    lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill runtime_instances.client_id from device mapping."
    )
    parser.add_argument(
        "--registry-db", type=Path, default=_DEFAULT_REGISTRY_DB,
        help=f"Registry DB path (default: {_DEFAULT_REGISTRY_DB})",
    )
    parser.add_argument(
        "--mk-db", type=Path, default=_DEFAULT_MK_DB,
        help=f"MK governance DB path (default: {_DEFAULT_MK_DB})",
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
        report = run(args.registry_db, args.mk_db)
    except FileNotFoundError as exc:
        logger.error("infrastructure failure: %s", exc)
        return 1

    print(f"Total rows: {report.rows_total}")
    print(f"Already set: {report.rows_already_set}")
    print(f"Updated:     {report.rows_updated}")
    print(f"Anomalies:   {report.rows_skipped_anomaly}")

    if args.report:
        report_path = write_report(report, args.report_dir)
        print(f"Report written: {report_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
