"""
BL-05X AP-1 Schema-Recon Script (temporary, workspace-scratch).

Purpose:
  1. Introspect live access.db schema (all CREATE statements from sqlite_master).
  2. Build a reference in-memory DB by executing the current _init_db() statements
     from both M2 identity stores (SQLiteSessionStore, SQLiteSessionRequestStore).
  3. Fingerprint-compare both schemas. Any divergence means manual intervention
     happened in the live DB and AP-1 must stop for operator review.

This script is workspace-scratch (not part of the codebase). Will be deleted or
moved to workspace/Finished/ after AP-1 closure.

Run:
    cd D:\\Lab
    .\\Gepetto\\venv\\Scripts\\python.exe workspace\\scratch_bl05x_recon.py
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent  # workspace/ -> D:\Lab
LIVE_DB = REPO_ROOT / "Gepetto" / "EC" / "file_service" / "data" / "access.db"


def _normalise_ddl(sql: str | None) -> str:
    """Normalise DDL for fingerprint compare: lowercase, collapse whitespace, strip trailing ;."""
    if sql is None:
        return ""
    s = sql.strip().rstrip(";")
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def _introspect(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    """Return {(type, name): normalised_sql} for all schema objects.
    Skips sqlite-internal and the framework-owned _schema_version table (not present yet)."""
    rows = conn.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' "
        "ORDER BY type, name"
    ).fetchall()
    return {(t, n): _normalise_ddl(s) for (t, n, s) in rows if s is not None}


def _build_reference() -> sqlite3.Connection:
    """Execute current _init_db() DDL from both M2 stores into an in-memory DB.
    Mirrors what AccessService.__init__ does at startup."""
    conn = sqlite3.connect(":memory:")

    # --- SQLiteSessionStore._init_db() body (current state, lifted verbatim) ---
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            client_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            workspace_root_revision INTEGER NOT NULL,
            started_at TEXT NOT NULL,
            last_activity TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK(status IN ('active', 'expired', 'terminated'))
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_revision ON sessions(workspace_root_revision)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS workspace_config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)

    # --- SQLiteSessionRequestStore._init_db() body (current state, lifted verbatim) ---
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_requests (
            client_id TEXT PRIMARY KEY,
            requested_at TEXT NOT NULL,
            source_ip TEXT NOT NULL,
            scopes TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending', 'approved', 'denied', 'expired'))
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_requests_status ON session_requests(status)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS executed_requests (
            request_id TEXT PRIMARY KEY,
            client_id TEXT NOT NULL,
            action TEXT NOT NULL,
            executed_at TEXT NOT NULL,
            result TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_executed_client ON executed_requests(client_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_executed_at ON executed_requests(executed_at)")
    conn.commit()
    return conn


def main() -> int:
    print("=" * 70)
    print("BL-05X AP-1 Schema Reconnaissance")
    print("=" * 70)

    # --- Step 1: Live DB introspection ---
    print(f"\n[1] Live DB: {LIVE_DB}")
    if not LIVE_DB.exists():
        print(f"    !! Live DB not found at {LIVE_DB}")
        return 2
    print(f"    Size: {LIVE_DB.stat().st_size} bytes")

    live_conn = sqlite3.connect(str(LIVE_DB))
    try:
        live_schema = _introspect(live_conn)
    finally:
        live_conn.close()

    print(f"    Schema objects found: {len(live_schema)}")
    for (otype, oname) in sorted(live_schema.keys()):
        print(f"      {otype:10s}  {oname}")

    # --- Step 2: Reference DB from M2 stores ---
    print(f"\n[2] Building reference DB from M2 stores' _init_db() bodies")
    ref_conn = _build_reference()
    try:
        ref_schema = _introspect(ref_conn)
    finally:
        ref_conn.close()
    print(f"    Schema objects built: {len(ref_schema)}")
    for (otype, oname) in sorted(ref_schema.keys()):
        print(f"      {otype:10s}  {oname}")

    # --- Step 3: Fingerprint compare ---
    print(f"\n[3] Fingerprint compare (normalised DDL: lowercase, collapsed whitespace)")
    live_keys = set(live_schema.keys())
    ref_keys = set(ref_schema.keys())

    only_live = live_keys - ref_keys
    only_ref = ref_keys - live_keys
    common = live_keys & ref_keys

    if only_live:
        print(f"\n    !! Objects ONLY in live DB (not in M2 _init_db()):")
        for k in sorted(only_live):
            print(f"       {k}: {live_schema[k][:200]}")

    if only_ref:
        print(f"\n    !! Objects ONLY in reference DB (in M2 _init_db() but not in live):")
        for k in sorted(only_ref):
            print(f"       {k}: {ref_schema[k][:200]}")

    diffs = []
    for k in sorted(common):
        if live_schema[k] != ref_schema[k]:
            diffs.append(k)

    if diffs:
        print(f"\n    !! DDL DIVERGENCE on {len(diffs)} object(s):")
        for k in diffs:
            print(f"       {k}")
            print(f"         LIVE: {live_schema[k][:300]}")
            print(f"         REF : {ref_schema[k][:300]}")

    # --- Verdict ---
    print(f"\n{'=' * 70}")
    if only_live or only_ref or diffs:
        print("VERDICT: DIVERGENCE detected.")
        print("AP-1 requires operator review before generating 001_initial.sql.")
        return 1

    print("VERDICT: MATCH.")
    print(f"  {len(common)} schema objects, all identical (after normalisation).")
    print(f"  Safe to generate 001_initial.sql from the verified schema.")

    # --- Step 4: Print verified DDL for 001_initial.sql generation ---
    print(f"\n{'=' * 70}")
    print("Verified DDL (raw, from live DB sqlite_master.sql):")
    print("=" * 70)
    live_conn = sqlite3.connect(str(LIVE_DB))
    try:
        rows = live_conn.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END, name"
        ).fetchall()
    finally:
        live_conn.close()
    for (otype, oname, sql) in rows:
        if sql:
            print(f"\n-- {otype}: {oname}")
            print(f"{sql.strip()};")

    return 0


if __name__ == "__main__":
    sys.exit(main())
