# ---
# Header_Standard: "V1.4"
# Title: "BL-062 AP-2 Rebuild Rehearsal Harness"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Bl062Ap2"
# FilePath: "Gepetto/MK/governance/bl062_ap2/rehearse.py"
# Layer: "Infrastructure"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-062 AP-2 rehearsal (concept 6 step 2.5): build governance.db at v6 on a
#   TEMP copy, apply the captured delta, and gate on capture_delta.verify_delta
#   (integrity + foreign_key + reconciliation) plus, for the in-place path, a
#   full matrix comparison vs. the live DB. Never touches the live DB except a
#   read-only file copy. Run before the live rebuild.
# DocID: "bca6510a060000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Bl062Ap2.CaptureDelta"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""BL-062 AP-2 rebuild rehearsal — prove the rebuild green on a temp DB.

Two modes, both gated on ``capture_delta.verify_delta`` (integrity_check +
foreign_key_check + schema version + workspace_root/binding reconciliation):

  * ``in_place``     — copy the live DB, ``migrate up`` (v5->v6 via 006), apply
                       the delta. Mirrors the chosen live path: the migration's
                       INSERT..SELECT preserves the full live matrix +
                       workspace_root, so the extra matrix comparison reconciles
                       against live exactly. Authoritative for the live rebuild.
  * ``from_scratch`` — migrate + seed + stamp + apply delta (no live data).
                       Validates that migration + seed + delta cohere
                       structurally. authz is seed-default here, NOT the live
                       matrix (governance has no baseline-import arm — the
                       durability gap owned by AP-3.5), so it is not reconciled.

Read-only against the live DB (a file copy is a read). Writes only under a
temp dir. Exit 0 iff every check passes.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from Gepetto.MK.governance.bl062_ap2.capture_delta import (
    DEFAULT_GOVERNANCE_DB,
    DEFAULT_SERVICE_YAML,
    apply_delta,
    capture,
    verify_delta,
)
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

_GOV_DIR = Path(__file__).resolve().parents[1]
_MIGRATIONS_DIR = _GOV_DIR / "migrations"
_SEEDS_DIR = _GOV_DIR / "seeds"

# Columns present in BOTH v5 and v6 that the migration copies verbatim. Dropped
# columns + the audit triple are excluded; client_kind/status are NEW in v6 and
# checked separately as derived values.
_PRESERVED_COLS = (
    "display_name, client_type, visible_in_ui, max_lines, max_bytes, "
    "read_auto_approve, write_auto_approve, worker_authorized, "
    "governance_authorized, registry_authorized, description, workspace_root"
)


def _matrix_vs_live(rebuilt: Path, live_db: Path) -> tuple[bool, list[str]]:
    """In-place only: every client's preserved matrix must equal the live DB,
    and the derived v6 columns must be correct."""
    lines: list[str] = []
    ok = True
    uri = f"file:{live_db}?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as lc, closing(
        sqlite3.connect(str(rebuilt))
    ) as rc:
        live_ids = [r[0] for r in lc.execute(
            "SELECT client_id FROM clients ORDER BY client_id")]
        mism, derived = [], []
        for cid in live_ids:
            lrow = lc.execute(
                f"SELECT {_PRESERVED_COLS} FROM clients WHERE client_id=?", (cid,)
            ).fetchone()
            rrow = rc.execute(
                f"SELECT {_PRESERVED_COLS} FROM clients WHERE client_id=?", (cid,)
            ).fetchone()
            if rrow is None or tuple(lrow) != tuple(rrow):
                mism.append(cid)
            d = rc.execute(
                "SELECT client_kind, status FROM clients WHERE client_id=?", (cid,)
            ).fetchone()
            want_kind = "internal" if cid.startswith("internal_") else "external"
            if d is None or d[0] != want_kind or d[1] != "active":
                derived.append(cid)
        for label, bad in (
            (f"all 7 clients present ({len(live_ids)})", len(live_ids) != 7),
            (f"preserved matrix equals live {mism}", bool(mism)),
            (f"derived client_kind/status correct {derived}", bool(derived)),
        ):
            ok = ok and not bad
            lines.append(f"  [{'FAIL' if bad else 'PASS'}] {label}")
    return ok, lines


def rehearse_in_place(live_db: Path, delta: dict, workdir: Path):
    tmp = workdir / "gov_in_place.db"
    shutil.copy2(live_db, tmp)  # read of live -> temp copy
    MigrationRunner(tmp, _MIGRATIONS_DIR).migrate_up()
    apply_delta(tmp, delta)
    ok1, l1 = verify_delta(tmp, delta)
    ok2, l2 = _matrix_vs_live(tmp, live_db)
    return ok1 and ok2, l1 + l2


def rehearse_from_scratch(delta: dict, workdir: Path):
    from Gepetto.persistence.identity import stamp_identity

    tmp = workdir / "gov_from_scratch.db"
    MigrationRunner(tmp, _MIGRATIONS_DIR).migrate_up()
    apply_seeds(tmp, seeds_dir=_SEEDS_DIR,
                expected_version=6, db_name="governance")
    stamp_identity(tmp, db_role="governance", schema_owner="MK")
    apply_delta(tmp, delta)
    # authz here is seed-default, NOT the live matrix (baseline-import gap owned
    # by AP-3.5) -> only schema + delta reconciled.
    return verify_delta(tmp, delta)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.MK.governance.bl062_ap2.rehearse",
        description="BL-062 AP-2 rebuild rehearsal (temp DB; never writes live).",
    )
    parser.add_argument("--governance-db", default=str(DEFAULT_GOVERNANCE_DB))
    parser.add_argument("--service-yaml", default=str(DEFAULT_SERVICE_YAML))
    args = parser.parse_args(argv)

    live_db = Path(args.governance_db)
    delta = capture(live_db, Path(args.service_yaml))
    print(
        f"captured: {len(delta['workspace_root'])} workspace_root, "
        f"{len(delta['client_bindings'])} bindings\n"
    )

    with tempfile.TemporaryDirectory(prefix="bl062_ap2_") as td:
        workdir = Path(td)
        ok1, l1 = rehearse_in_place(live_db, delta, workdir)
        print("== Mode A: in-place migrate (authoritative for live rebuild) ==")
        print("\n".join(l1), "\n")
        ok2, l2 = rehearse_from_scratch(delta, workdir)
        print("== Mode B: from-scratch migrate+seed+delta (schema coherence) ==")
        print("\n".join(l2))

    all_ok = ok1 and ok2
    verdict = "GREEN — safe to run the live rebuild" if all_ok else "RED — DO NOT rebuild"
    print(f"\nREHEARSAL: {verdict}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(_main())
