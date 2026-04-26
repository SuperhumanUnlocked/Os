"""Pre-flight check for BL-046 Slice 1 E-1.

Lists all tables in MK governance.db so we can verify what needs to be
dropped (client_settings, possibly client_profile_acl) and what should
remain (clients, profiles, etc.).

NOTE: Throwaway forensics artifact. Delete after BL-046 Slice 1 E-3 merge.
Run once during E-1 pre-flight (2026-04-26) to confirm DB structure.
Result documented in Tracker section 'Hintergrund — D-2'.
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(r"D:\Lab\Gepetto\MK\governance\data\governance.db")

if not DB_PATH.exists():
    print(f"ERROR: DB not found at {DB_PATH}")
    raise SystemExit(1)

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# All tables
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

# Specifically check the suspects
print()
print("=" * 60)
print("BL-046 E-1 candidates for DROP:")
print("=" * 60)
for candidate in ("client_settings", "client_profile_acl"):
    if candidate in tables:
        cols = cur.execute(f"PRAGMA table_info({candidate})").fetchall()
        print(f"  {candidate}: EXISTS")
        for col in cols:
            print(f"    - {col[1]} {col[2]}")
    else:
        print(f"  {candidate}: NOT IN MK governance.db")

conn.close()
