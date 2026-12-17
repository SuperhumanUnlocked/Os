r"""Domain import-boundary PERIODIC-CHECK. OBSERVATION, NOT ENFORCEMENT.

Observes the cross-domain import graph of ``os_organism/**``; fails only when a pinned boundary moves.
Tests and ``os_organism.EC.device_agents`` are excluded (grimp has no package-exclude option, so it is
filtered post-build). No PYTHONPATH needed -- the script inserts its own repo root.
Run:  .venv\Scripts\python.exe tools\check_import_boundaries.py [--json PATH]
EXIT 0 = baseline held; EXIT 1 = a pinned cell moved either way, a new FORBIDDEN edge appeared, or
the cross-domain total rose above baseline. Gate evidence through
``os_organism/E3/devtools/tests/test_import_boundaries.py`` (e3_devtools.repository_hygiene).
``cache_dir=None`` is load-bearing: grimp otherwise writes a self-ignoring ``.grimp_cache/`` into the
CWD that ``git status --porcelain`` cannot see; it costs nothing at this repository size.
The Target_Architecture 11.2 direction convention is unresolved: this reports boundary movement, it
does not enforce an architecture. Import-Linter/Tach stay deferred until 11.2 is corrected.
"""
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import grimp  # noqa: E402

# What BASELINE pins (``--json`` lists every edge behind each number):
# * cells -- exact edge counts of five non-SHARED domain pairs; a move in either direction fails.
#   EC->MK (9) is the forbidden traffic below, MK->EC must stay 0. The other non-SHARED cells
#   (M2->EC, E3->MK, E3->EC) are not pinned.
# * forbidden -- edges in the two FORBIDDEN directions (MK<->EC, Target_Architecture 11.2 last
#   row); only a rise fails.
# * total -- every cross-domain production edge: 27 in the pinned cells, 35 in the unpinned
#   non-SHARED cells and 97 to or from SHARED (persistence/config, which 11.2 has not placed, so
#   no SHARED cell is pinned). Only a rise fails: every new cross-domain import, SHARED included,
#   needs a deliberate raise of this number. 19 of the SHARED edges are the lane modules':
#   persistence.lane_reference composes the lane roster from MK and EC sources through their
#   public validators, so EC never imports MK for it (4 SHARED->MK, 4 SHARED->EC);
#   persistence.lane_provision runs the MK and EC owner checks on store copies (3 SHARED->MK,
#   4 SHARED->EC) and writes through MK store/tooling/topology_apply (3 SHARED->MK);
#   persistence.lane_reset reads the current client IDs through MK store (1 SHARED->MK).
#   Four more, not among those 19 (PL-certified 2026-11-16, BL-191): persistence.reference_intake,
#   the release reference intake, hands MK's own NewClient to MK tooling's create_new_client and
#   composes the owners' write facades for the release ADDs -- MK store for the Registry's client
#   check (2 SHARED->MK with tooling), EC registry store and registry tooling (2 SHARED->EC); every
#   other MK/EC rule it applies comes through lane_reference.
#   One more in the unpinned M2->EC cell (PL-certified 2026-11-28, BL-194 B0-2):
#   os_organism.M2.service -> os_organism.EC.contracts.local_host, the one local Host guard every
#   HTTP service applies; Access, Router and Workerbee import it inside EC.
#   One more EC->SHARED, among the 93 (BL-202 D3, PL-certified 2026-11-29):
#   EC.router.api.routes imports persistence.state_root to project the executing Router's
#   validated own-release identity, independently of runtime/config/state/admission.
#   These two edges take total 150->152 (each certified as 150->151 on its own branch);
#   pinned cells/forbidden edges/cycles stay.
#   Three more to SHARED (BL-205 F205-48, PL-certified): EC.file_service.adapters.http_adapter,
#   EC.workerbee.http_adapter and M2.service import persistence.state_root for release_label(),
#   the own-release label every MainHost app reports as its version (the Router reuses its
#   routes.py edge). Total 152->155; pinned cells/forbidden edges/cycles stay.
#   Four from E3.assessment.candidates (BL-167 AP-6c, PL-approved, 155->159):
#   EC.registry.intake validates intended launches without writing to the Registry.
#   EC.registry.launch_schema supplies strict JSON parsing, credential checks and profile revision.
#   EC.bootstrap.spawn derives the instance name from persistence.state_root's logs directory.
# * cycles -- cross-domain cycles, printed against the baseline; never a failure.
# `os_organism/Epoptis` has no __init__.py, so grimp never scans it. Epoptis imports config nowhere;
# only `Epoptis/database_reporting` imports persistence (PL ruling 2026-11-29), held by its own fence test.
BASELINE = {"total": 159, "forbidden": 9, "cycles": 6,
            "cells": {("EC", "MK"): 9, ("MK", "EC"): 0, ("E3", "M2"): 1,
                      ("EC", "M2"): 16, ("M2", "MK"): 1}}
FORBIDDEN, DEV_AGENTS = (("MK", "EC"), ("EC", "MK")), "os_organism.EC.device_agents"
ROOTS = {"MK": "MK", "M2": "M2", "EC": "EC", "Epoptis": "Epoptis", "E3": "E3",
         "CORDIS": "CORDIS", "Kalliope": "Kalliope", "persistence": "SHARED", "config": "SHARED"}
DOMAINS = list(dict.fromkeys(ROOTS.values())) + ["OTHER"]

def _domain(module):
    return ROOTS.get(module.split(".")[1], "OTHER") if "." in module else "OTHER"

def _skip(module):
    return module.startswith(DEV_AGENTS) or any(
        p in ("tests", "conftest") or p.startswith("test_") for p in module.split("."))

def _scan():
    graph = grimp.build_graph("os_organism", exclude_type_checking_imports=True, cache_dir=None)
    cells, edges = collections.Counter(), collections.defaultdict(list)
    for mod in (m for m in graph.modules if not _skip(m)):
        for tgt in (t for t in graph.find_modules_directly_imported_by(mod) if not _skip(t)):
            cell = (_domain(mod), _domain(tgt))
            if cell[0] != cell[1]:
                cells[cell] += 1
                edges[cell].append(f"{mod} -> {tgt}")
    return cells, edges

def _cycles(cells):
    adj = collections.defaultdict(set)
    for src, dst in cells:
        adj[src].add(dst)
    found = []
    def walk(start, node, path):
        for nxt in sorted(adj[node]):
            if nxt == start and len(path) > 1:
                found.append(tuple(path))
            elif nxt not in path and nxt > start:
                walk(start, nxt, path + [nxt])
    for node in sorted(adj):
        walk(node, node, [node])
    return found

def main():
    dump = Path(sys.argv[sys.argv.index("--json") + 1]) if "--json" in sys.argv else None
    cells, edges = _scan()
    total, cycles = sum(cells.values()), _cycles(cells)
    forbidden = [e for cell in FORBIDDEN for e in edges.get(cell, ())]
    print(f"{'importer / imported':<20}" + "".join(f"{d:>9}" for d in DOMAINS))
    for src in DOMAINS:
        print(f"{src:<20}" + "".join(f"{'-' if src == d else cells.get((src, d), 0):>9}" for d in DOMAINS))
    print(*(f"  FORBIDDEN  {e}" for e in forbidden), sep="\n")
    failures = [f"PINNED CELL MOVED  {a}->{b}: {n} -> {cells.get((a, b), 0)}"
                for (a, b), n in BASELINE["cells"].items() if cells.get((a, b), 0) != n]
    failures += ([f"NEW FORBIDDEN EDGE: {len(forbidden)} > {BASELINE['forbidden']}"] * (len(forbidden) > BASELINE["forbidden"])
                 + [f"CROSS-DOMAIN TOTAL ROSE: {total} > {BASELINE['total']}"] * (total > BASELINE["total"]))
    print(f"\ncross-domain production edges: {total} (baseline {BASELINE['total']})\n"
          f"forbidden edges: {len(forbidden)} (baseline {BASELINE['forbidden']})\ncross-domain cycles: {len(cycles)} (baseline {BASELINE['cycles']})")
    if dump:
        dump.write_text(json.dumps(
            {"total": total, "cycles": [list(c) for c in cycles],
             "cells": {f"{a}->{b}": n for (a, b), n in sorted(cells.items())},
             "edges": {f"{a}->{b}": v for (a, b), v in sorted(edges.items())}}, indent=1), "utf-8")
    print(*failures, sep="\n")
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
