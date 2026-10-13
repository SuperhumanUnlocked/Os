r"""Domain import-boundary PERIODIC-CHECK (BL-120 AP-3). OBSERVATION, NOT ENFORCEMENT.

Observes the cross-domain import graph of ``Gepetto/**``; fails only when a pinned boundary moves.
Baseline: HEAD c9b66e95 (AP-3 WO-a). Tests and ``Gepetto.EC.device_agents`` are excluded (grimp has
no package-exclude option, so it is filtered post-build). No PYTHONPATH needed -- the script inserts
its own repo root.  Run:  .venv\Scripts\python.exe tools\check_import_boundaries.py [--json PATH]
PINNED: the five non-SHARED cells in BASELINE["cells"], the two FORBIDDEN directions (MK<->EC,
Target_Architecture 11.2 last row), the forbidden-edge count, and the cross-domain total.
persistence/config (SHARED) traffic is printed but NOT pinned -- 11.2 has not placed them (F120-26).
EXIT 0 = baseline held; EXIT 1 = a pinned cell moved either way, a new FORBIDDEN edge appeared, or
the cross-domain total rose above baseline.
``cache_dir=None`` is load-bearing: grimp otherwise writes a self-ignoring ``.grimp_cache/`` into the
CWD that ``git status --porcelain`` cannot see (F120-27); it costs nothing at this repository size.
The 11.2 direction convention is unresolved (F120-26): this reports boundary movement, it does not
enforce an architecture. Import-Linter/Tach stay deferred until 11.2 is corrected.
"""
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import grimp  # noqa: E402

# total 99 -> 106 at BL-147 AP-2 WO-2-B (PL ruling F-3): the seven Assessment -> EC/MK consumer
# edges -- inspect_adapter -> EC.file_service.adapters.http_adapter, EC.workerbee.tool_result_projection,
# MK.governance.testing; inventory -> EC.workerbee.{result_envelope,tool_schema}; method_v2_summary ->
# EC.registry.{launch_schema,tooling} (84702abc, 3a51c290).
# 106 -> 110 at BL-147 AP-3 WO-3-A (PL ruling F-3): EC.registry.manifest_ingest, EC.router.config.loader,
# M2.service -> config.yaml_strict (BL-152, 9189169b) and M2.flow.operation_router ->
# EC.contracts.domains.fileops (BL-159, 63d9b30f). The pinned cells are untouched. Since the same WO
# this check is gate evidence (Gepetto/E3/devtools/tests/test_import_boundaries.py, dev.ownership_ratchet).
# 110 -> 109 and E3->M2 2 -> 1 at BL-165 AP-4 WO-4-C (PL R2): the retired Worker allowlist reader
# M2.policy.worker_policy.evaluate_permissions took E3.comms_harness.capture's import of that module
# with it; the harness measures the maximal declared Worker projection instead (PL R1). No edge added.
# 109 -> 113 at BL-157 AP-1 WO-1-B (PL ruling 2026-10-04, BL-157 E1): the Assessment store reuses the
# generic persistence library -- E3.assessment.assessment_db -> persistence (package surface),
# persistence.runner, persistence.bootstrap, persistence.snapshot (E3->SHARED, unpinned cell).
# 113 -> 119 at BL-162 AP-1a WO-1a-B (operator ruling 2026-10-13): every store path literal now
# resolves through persistence.db_registry (AC4) -- M2.caller_gate, EC.router.service,
# E3.comms_harness.capture, E3.assessment.assessment_db_cli, MK.governance.bl062_ap6_rehearse and
# MK.governance.testing -> persistence.db_registry (all ->SHARED, unpinned cells; M2.service and
# E3.comms_harness.run_battery reuse caller_gate/capture, so they add none).
# 119 -> 120 at BL-162 AP-1b WO-1b (operator ruling 2026-10-13): MK.governance.topology_local ->
# config.loader (instance_dir_override, the one validated GEPETTO_INSTANCE_DIR reader; MK->SHARED).
# Also ruled in, but NOT counted here: Epoptis.dependency_reporting.report -> persistence.state_root
# (epoptis_dir output defaults) -- `Gepetto/Epoptis` has no __init__.py, so grimp never scans it.
BASELINE = {"total": 120, "forbidden": 10, "cycles": 10,
            "cells": {("EC", "MK"): 9, ("MK", "EC"): 1, ("E3", "M2"): 1,
                      ("EC", "M2"): 16, ("M2", "MK"): 1}}
FORBIDDEN, DEV_AGENTS = (("MK", "EC"), ("EC", "MK")), "Gepetto.EC.device_agents"
ROOTS = {"MK": "MK", "M2": "M2", "EC": "EC", "Epoptis": "Epoptis", "E3": "E3",
         "CORDIS": "CORDIS", "Kalliope": "Kalliope", "persistence": "SHARED", "config": "SHARED"}
DOMAINS = list(dict.fromkeys(ROOTS.values())) + ["OTHER"]

def _domain(module):
    return ROOTS.get(module.split(".")[1], "OTHER") if "." in module else "OTHER"

def _skip(module):
    return module.startswith(DEV_AGENTS) or any(
        p in ("tests", "conftest") or p.startswith("test_") for p in module.split("."))

def _scan():
    graph = grimp.build_graph("Gepetto", exclude_type_checking_imports=True, cache_dir=None)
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
