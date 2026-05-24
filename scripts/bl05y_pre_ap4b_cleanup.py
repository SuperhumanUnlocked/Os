# ---
# Header_Standard: "V1.4"
# Title: "BL-05Y AP-4b Pre-Commit Live DB Cleanup"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Scripts.BL05YPreAP4bCleanup"
# FilePath: "scripts/bl05y_pre_ap4b_cleanup.py"
# Layer: "Operational"
# Owner: "Mirko Kubin"
# Maturity: "1 - Ephemeral"
# Status: "Active"
# Summary: >
#   One-shot cleanup script for the live pending_writes table. Deletes
#   terminal records (status IN ('executed','rejected','expired','failed'))
#   that pre-date BL-05Y AP-4b. Rationale: those records lack the new
#   `failure_class` field in result_json; they carry no current value
#   (audit history lives in git + LLM context). After this run, every new
#   failed record will persist failure_class structurally. The Read-Path
#   helper (`_record_terminal_fields`) remains legacy-tolerant as a
#   future-drift safety net, but the live DB starts clean.
#
#   Safety: takes a timestamped backup copy of the DB file BEFORE any
#   DELETE. Aborts if the backup cannot be written.
#
#   Ephemeral: this script is deleted in AP-7 closure alongside the rest of
#   the BL-05Y workspace clean-up.
# Version: "0.2.0"
# DocID: "bl05y-ap4b-cleanup-001"
# Visibility: "Visible"
# DependsOn: []
# ---

"""BL-05Y AP-4b pre-commit cleanup for the live pending_writes table.

Usage (from D:\\Lab):
    .\\Gepetto\\venv\\Scripts\\python.exe scripts\\bl05y_pre_ap4b_cleanup.py <path-to-access.db>

The script:
  1. Validates the database file exists and contains pending_writes.
  2. Creates a timestamped backup copy next to the original DB file.
     Aborts if the backup cannot be created.
  3. Reports the current row counts per status.
  4. Deletes all rows where status IN ('executed','rejected','expired','failed').
  5. Reports the post-cleanup row counts.

The backup is created via Python shutil.copy2 (preserves metadata). The
DB must NOT be open by any other process (Workbench stopped) for the
operation to be lock-safe; the script itself uses a single SQLite
transaction.
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


TERMINAL_STATUSES = ("executed", "rejected", "expired", "failed")


def _row_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Return per-status row counts for pending_writes."""
    cursor = conn.execute(
        "SELECT status, COUNT(*) FROM pending_writes GROUP BY status"
    )
    return {row[0]: row[1] for row in cursor.fetchall()}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    )
    return cursor.fetchone() is not None


def _backup_path_for(db_file: Path) -> Path:
    """Build a timestamped sibling path for the DB backup."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f".bl05y_ap4b_backup_{timestamp}{db_file.suffix}"
    return db_file.with_name(db_file.stem + suffix)


def make_backup(db_file: Path) -> Path:
    """Copy the DB file to a timestamped backup; return the backup path.

    Raises on any I/O error; caller aborts the run.
    """
    backup_file = _backup_path_for(db_file)
    if backup_file.exists():
        raise FileExistsError(
            f"backup destination already exists (unexpected): {backup_file}"
        )
    shutil.copy2(db_file, backup_file)
    # Sanity check: backup is non-empty and matches source size.
    if backup_file.stat().st_size != db_file.stat().st_size:
        raise IOError(
            f"backup size mismatch: source={db_file.stat().st_size} "
            f"backup={backup_file.stat().st_size}"
        )
    return backup_file


def main(db_file: Path) -> int:
    if not db_file.exists():
        print(f"ERROR: database file not found: {db_file}", file=sys.stderr)
        return 2

    print(f"Target DB: {db_file}")

    # Inspect-only first to decide whether a cleanup is even needed.
    with sqlite3.connect(db_file) as conn:
        if not _table_exists(conn, "pending_writes"):
            print(
                "ERROR: table 'pending_writes' does not exist; aborting.",
                file=sys.stderr,
            )
            return 3
        before = _row_counts(conn)

    print("\nRow counts BEFORE cleanup:")
    for status in sorted(before):
        print(f"  {status:>10s}: {before[status]}")
    total_before = sum(before.values())
    print(f"  {'TOTAL':>10s}: {total_before}")

    terminal_before = sum(before.get(s, 0) for s in TERMINAL_STATUSES)
    if terminal_before == 0:
        print("\nNo terminal records to delete. Nothing to do (no backup made).")
        return 0

    # Mandatory backup before any DELETE.
    print(f"\nCreating backup before delete...")
    try:
        backup_file = make_backup(db_file)
    except Exception as exc:
        print(f"ERROR: backup failed: {exc}", file=sys.stderr)
        print("Aborting without modifying the database.", file=sys.stderr)
        return 4
    print(f"  backup written: {backup_file}")
    print(f"  backup size:    {backup_file.stat().st_size} bytes")

    print(
        f"\nDeleting {terminal_before} terminal record(s) "
        f"(status IN {TERMINAL_STATUSES})..."
    )
    with sqlite3.connect(db_file) as conn:
        placeholders = ",".join("?" for _ in TERMINAL_STATUSES)
        cursor = conn.execute(
            f"DELETE FROM pending_writes WHERE status IN ({placeholders})",
            TERMINAL_STATUSES,
        )
        deleted = cursor.rowcount
        conn.commit()
        after = _row_counts(conn)
    print(f"Deleted {deleted} row(s).")

    print("\nRow counts AFTER cleanup:")
    for status in sorted(after):
        print(f"  {status:>10s}: {after[status]}")
    total_after = sum(after.values())
    print(f"  {'TOTAL':>10s}: {total_after}")

    print(f"\nBackup preserved at: {backup_file}")
    print("If anything looks wrong, restore by copying the backup file back over the live DB.")

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="BL-05Y AP-4b pre-commit cleanup for pending_writes."
    )
    parser.add_argument(
        "db_file",
        type=Path,
        help="Path to the live access.db (or whichever SQLite file holds pending_writes).",
    )
    args = parser.parse_args()
    sys.exit(main(args.db_file))
