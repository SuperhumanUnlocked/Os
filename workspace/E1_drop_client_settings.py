"""BL-046 Slice 1 E-1 Phase 3 — DROP TABLE client_settings from access.db.

This is the destructive step. Pre-flight (2026-04-26) confirmed:
- client_settings table lives in EC/file_service/data/access.db (4 rows)
- No active code path reads or writes it (only migrate-from-yaml CLI,
  which is one-shot and was last run in B-1c)
- Backup created at Z_Archiv/BL-046_Slice_1_E1_backup/access.db.pre-E1.*.bak

Verifies before/after table counts. Run once.

NOTE: Throwaway forensics artifact. Delete after BL-046 Slice 1 E-3 merge.
Executed 2026-04-26 during E-1. Result: 4 rows dropped
(claude_desktop, chatgpt_desktop, spark_llm, gepetto_ui — all legacy IDs,
untouched since 2026-04-08, replaced by MKStore in C-2). Post-DROP test
suite 1512/0/0 + live smoke 5/5 PASS.
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(r"D:\Lab\Gepetto\EC\file_service\data\access.db")

if not DB_PATH.exists():
    print(f"ERROR: DB not found at {DB_PATH}")
    raise SystemExit(1)

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()


def list_tables():
    return [
        r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        ).fetchall()
    ]


print("=" * 60)
print("BEFORE DROP:")
print("=" * 60)
tables_before = list_tables()
for t in tables_before:
    count = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {t:40s} ({count} rows)")

if "client_settings" not in tables_before:
    print()
    print("client_settings table not present — nothing to drop. Exit.")
    conn.close()
    raise SystemExit(0)

# Show the rows we're about to lose (for the audit trail)
print()
print("Rows in client_settings (will be lost):")
for row in cur.execute("SELECT * FROM client_settings").fetchall():
    print(f"  {row}")

print()
print("=" * 60)
print("Executing: DROP TABLE client_settings")
print("=" * 60)
cur.execute("DROP TABLE client_settings")
conn.commit()

print()
print("=" * 60)
print("AFTER DROP:")
print("=" * 60)
tables_after = list_tables()
for t in tables_after:
    count = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {t:40s} ({count} rows)")

if "client_settings" in tables_after:
    print()
    print("ERROR: DROP did not take effect")
    conn.close()
    raise SystemExit(2)

print()
print("client_settings successfully dropped.")
conn.close()
