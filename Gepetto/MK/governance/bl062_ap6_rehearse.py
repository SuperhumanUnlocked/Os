# ---
# Header_Standard: "V1.4"
# Title: "BL-062 AP-6 Anchor-Cutover Rehearsal"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Bl062Ap6"
# FilePath: "Gepetto/MK/governance/bl062_ap6_rehearse.py"
# Layer: "Infrastructure"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-062 AP-6 rehearsal: apply the authored client_topology.local.json
#   (externals -> process_anchor) to a TEMP COPY of the live governance.db and
#   gate on: full roster intact (no client dropped/deactivated), internal_0/2
#   keep every ip_allowlist binding, external_1/2 now single process_anchor, and
#   the AP-4 resolver resolves each live scenario. Never writes the live DB.
# DocID: "bca6510a140000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyApply"
#   - "Gepetto.EC.FileService.IdentityResolver"
# DependsOn: []
# ---

"""BL-062 AP-6 anchor-cutover rehearsal (temp copy; never writes the live DB).

Proves the external ip_allowlist -> process_anchor cutover green on a byte-copy
of the live governance.db before the operator runs `apply-topology` live:

  * every active client survives (no deactivation; the 3 unbound placeholders
    stay untouched -- they are not listed in the topology file);
  * internal_0 keeps BOTH loopbacks, internal_2 keeps BOTH IPs (recovery + Spark
    reachability preserved through the cutover);
  * external_1/external_2 now carry a single process_anchor binding;
  * the AP-4 resolver resolves external-by-anchor and internal-by-IP, and denies
    a wrong anchor (BINDING_MISMATCH) -- fail-closed.

Exit 0 iff every check passes.
"""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from Gepetto.EC.file_service.identity_resolver import resolve_identity
from Gepetto.MK.governance.identity import Outcome, ResolvedFrom
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.topology_apply import load_and_apply_topology
from Gepetto.MK.governance.topology_local import DEFAULT_TOPOLOGY_PATH

_GOV_DIR = Path(__file__).resolve().parent
DEFAULT_GOVERNANCE_DB = _GOV_DIR / "data" / "governance.db"

# Expected post-cutover binding state (the assertion oracle).
_EXPECT_BINDINGS = {
    "internal_0": {("ip_allowlist", "127.0.0.1"), ("ip_allowlist", "::1")},
    "internal_2": {("ip_allowlist", "127.0.0.1"), ("ip_allowlist", "192.168.50.197")},
    "external_1": {("process_anchor", "claude-desktop-01")},
    "external_2": {("process_anchor", "chatgpt-01")},
}
# Clients omitted from the topology file -> must be untouched (still active, unbound).
_UNTOUCHED = ("internal_1", "internal_3", "external_3")


def _bindings(conn, cid):
    return {
        (bk, bv)
        for bk, bv in conn.execute(
            "SELECT binding_kind, binding_value FROM client_bindings "
            "WHERE client_id=? AND status='active'",
            (cid,),
        )
    }


def rehearse(live_db: Path, topology_path: Path) -> tuple[bool, list[str]]:
    lines: list[str] = []
    ok = True

    def _c(label: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and passed
        mark = "PASS" if passed else "FAIL"
        lines.append(f"  [{mark}] {label}{(' -- ' + detail) if detail else ''}")

    with tempfile.TemporaryDirectory(prefix="bl062_ap6_") as td:
        tmp = Path(td) / "gov.db"
        shutil.copy2(live_db, tmp)  # read of live -> temp copy

        # Roster before (all active clients) for the no-drop check.
        with closing(sqlite3.connect(str(tmp))) as conn:
            before = {
                r[0] for r in conn.execute(
                    "SELECT client_id FROM clients WHERE status='active'")
            }

        report = load_and_apply_topology(db_path=tmp, topology_path=topology_path)
        _c("topology source is the authored live file (not template)",
           not report.template_only, str(report.source_path))
        _c("replaced the 4 bound clients",
           set(report.replaced) == {"internal_0", "internal_2",
                                     "external_1", "external_2"},
           f"replaced={sorted(report.replaced)} created={sorted(report.created)}")

        with closing(sqlite3.connect(str(tmp))) as conn:
            after = {
                r[0] for r in conn.execute(
                    "SELECT client_id FROM clients WHERE status='active'")
            }
            _c("no client dropped/deactivated", before == after and len(after) == 7,
               f"before={len(before)} after={len(after)}")

            for cid, want in _EXPECT_BINDINGS.items():
                _c(f"{cid} bindings correct", _bindings(conn, cid) == want,
                   f"got {sorted(_bindings(conn, cid))}")

            for cid in _UNTOUCHED:
                _c(f"{cid} untouched (active, unbound)",
                   not _bindings(conn, cid), "")

            # Manifest side-effect: internal_0 worker stripped, gov/reg kept;
            # internal_2 worker stays on.
            i0 = conn.execute(
                "SELECT worker_authorized, governance_authorized, "
                "registry_authorized FROM clients WHERE client_id='internal_0'"
            ).fetchone()
            _c("internal_0 authz = worker0/gov1/reg1 (bootstrap kept, worker stripped)",
               i0 == (0, 1, 1), f"got {i0}")
            i2w = conn.execute(
                "SELECT worker_authorized FROM clients WHERE client_id='internal_2'"
            ).fetchone()[0]
            _c("internal_2 keeps worker_authorized", i2w == 1, f"got {i2w}")

        # Resolver smoke against the rebuilt copy (AP-4 live scenarios).
        store = MKStore(tmp)

        def _res(cid, val, frm):
            return resolve_identity(store, client_id=cid, presented_value=val,
                                    resolved_from=frm).outcome

        _c("external_1 resolves via anchor",
           _res("external_1", "claude-desktop-01", ResolvedFrom.PROCESS_ENV)
           is Outcome.RESOLVED)
        _c("external_1 wrong anchor denied (fail-closed)",
           _res("external_1", "wrong-anchor", ResolvedFrom.PROCESS_ENV)
           is Outcome.FAILED)
        _c("internal_0 resolves via loopback (recovery path intact)",
           _res("internal_0", "127.0.0.1", ResolvedFrom.HEADER_IP)
           is Outcome.RESOLVED)
        _c("internal_2 resolves via Spark IP (worker path intact)",
           _res("internal_2", "192.168.50.197", ResolvedFrom.HEADER_IP)
           is Outcome.RESOLVED)

    return ok, lines


def verify_live(live_db: Path) -> tuple[bool, list[str]]:
    """Read-only check of the LIVE DB after `apply-topology` ran (runbook step).

    Confirms externals now carry their process_anchor and internals kept every
    ip_allowlist binding. Opens the live DB read-only; writes nothing.
    """
    lines: list[str] = []
    ok = True

    def _c(label: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and passed
        lines.append(f"  [{'PASS' if passed else 'FAIL'}] {label}"
                     f"{(' -- ' + detail) if detail else ''}")

    uri = f"file:{live_db}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        for cid, want in _EXPECT_BINDINGS.items():
            got = _bindings(conn, cid)
            _c(f"{cid} bindings", got == want, f"got {sorted(got)}")
    return ok, lines


def _main(argv: list[str] | None = None) -> int:
    import sys
    argv = sys.argv[1:] if argv is None else argv
    live = DEFAULT_GOVERNANCE_DB

    if argv and argv[0] == "verify":
        print(f"live DB (read-only): {live}\n")
        ok, lines = verify_live(live)
        print("\n".join(lines))
        print(f"\nVERIFY: {'GREEN -- live cutover correct' if ok else 'RED -- mismatch'}")
        return 0 if ok else 1

    topo = DEFAULT_TOPOLOGY_PATH
    print(f"live DB (read-only copy): {live}")
    print(f"topology file:            {topo}\n")
    ok, lines = rehearse(live, topo)
    print("\n".join(lines))
    print(f"\nREHEARSAL: {'GREEN -- safe to apply-topology live' if ok else 'RED -- DO NOT apply'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(_main())
