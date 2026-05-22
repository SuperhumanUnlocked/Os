"""
BL-05X AP-1 Migration-Verification Script (temporary, workspace-scratch).

Purpose:
  Apply the freshly generated 001_initial_schema.sql to a fresh in-memory
  SQLite DB and fingerprint-compare against the live access.db. This proves
  that the migration produces exactly the schema we baselined.

This is the second-stage verification: scratch_bl05x_recon.py proved that
live access.db matches the M2-store _init_db() bodies. This script proves
that the new migration file faithfully captures that same schema.

Run:
    cd D:\\Lab
    .\\Gepetto\\venv\\Scripts\\python.exe workspace\\scratch_bl05x_verify_migration.py
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent  # workspace/ -> D:\Lab
LIVE_DB = REPO_ROOT / "Gepetto" / "EC" / "file_service" / "data" / "access.db"
MIGRATION = REPO_ROOT / "Gepetto" / "EC" / "file_service" / "migrations" / "001_initial_schema.sql"


def _normalise_ddl(sql: str | None) -> str:
    """Same normalisation as scratch_bl05x_recon.py."""
    if sql is None:
        return ""
    s = sql.strip().rstrip(";")
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def _introspect(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    rows = conn.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' "
        "ORDER BY type, name"
    ).fetchall()
    return {(t, n): _normalise_ddl(s) for (t, n, s) in rows if s is not None}


def main() -> int:
    print("=" * 70)
    print("BL-05X AP-1 Migration File Verification")
    print("=" * 70)

    # --- Step 1: Live DB schema (baseline) ---
    print(f"\n[1] Live DB schema: {LIVE_DB}")
    if not LIVE_DB.exists():
        print(f"    !! Live DB not found.")
        return 2
    live_conn = sqlite3.connect(str(LIVE_DB))
    try:
        live_schema = _introspect(live_conn)
    finally:
        live_conn.close()
    print(f"    {len(live_schema)} schema objects.")

    # --- Step 2: Apply 001_initial_schema.sql to fresh in-memory DB ---
    print(f"\n[2] Apply migration: {MIGRATION}")
    if not MIGRATION.exists():
        print(f"    !! Migration file not found.")
        return 2
    sql = MIGRATION.read_text(encoding="utf-8")
    mig_conn = sqlite3.connect(":memory:")
    try:
        mig_conn.executescript(sql)
        mig_conn.commit()
        mig_schema = _introspect(mig_conn)
    finally:
        mig_conn.close()
    print(f"    {len(mig_schema)} schema objects after migration.")

    # --- Step 3: Compare ---
    print(f"\n[3] Fingerprint compare")
    live_keys = set(live_schema.keys())
    mig_keys = set(mig_schema.keys())

    only_live = live_keys - mig_keys
    only_mig = mig_keys - live_keys
    common = live_keys & mig_keys

    if only_live:
        print(f"\n    !! Objects ONLY in live DB (missing from migration):")
        for k in sorted(only_live):
            print(f"       {k}")

    if only_mig:
        print(f"\n    !! Objects ONLY in migration (would be added on top of live):")
        for k in sorted(only_mig):
            print(f"       {k}")

    diffs = []
    for k in sorted(common):
        if live_schema[k] != mig_schema[k]:
            diffs.append(k)

    if diffs:
        print(f"\n    !! DDL DIVERGENCE on {len(diffs)} object(s):")
        for k in diffs:
            print(f"       {k}")
            print(f"         LIVE: {live_schema[k][:300]}")
            print(f"         MIG : {mig_schema[k][:300]}")

    # --- Verdict ---
    print(f"\n{'=' * 70}")
    if only_live or only_mig or diffs:
        print("VERDICT: MIGRATION DOES NOT MATCH LIVE SCHEMA.")
        print("AP-1 must not proceed. Fix 001_initial_schema.sql first.")
        return 1

    print("VERDICT: MIGRATION MATCHES LIVE SCHEMA.")
    print(f"  {len(common)} schema objects, all identical after normalisation.")
    print(f"  001_initial_schema.sql is safe for adopt --as-version 1 in AP-2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
