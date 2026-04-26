"""Pre-flight check for BL-046 Slice 1 E-1 — access.db inspection.

Checks if S1 access.db still contains client_settings or
client_profile_acl tables (legacy from pre-BL-046).

NOTE: Throwaway forensics artifact. Delete after BL-046 Slice 1 E-3 merge.
Run once during E-1 pre-flight (2026-04-26) to confirm DB structure.
Result: client_settings (4 rows) found in access.db, NOT in governance.db.
E-1 plan corrected accordingly. See Tracker E-1 Scope section.
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(r"D:\Lab\Gepetto\EC\file_service\data\access.db")

if not DB_PATH.exists():
    print(f"ERROR: DB not found at {DB_PATH}")
    raise SystemExit(1)

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

print("=" * 60)
print(f"Tables in {DB_PATH.name}:")
print("=" * 60)
tables = [
    r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    ).fetchall()
]
for t in tables:
    count = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {t:40s} ({count} rows)")

print()
print("=" * 60)
print("BL-046 E-1 candidates for DROP (in S1 access.db):")
print("=" * 60)
for candidate in ("client_settings", "client_profile_acl"):
    if candidate in tables:
        cols = cur.execute(f"PRAGMA table_info({candidate})").fetchall()
        print(f"  {candidate}: EXISTS")
        for col in cols:
            print(f"    - {col[1]} {col[2]}")
    else:
        print(f"  {candidate}: NOT IN access.db")

conn.close()
