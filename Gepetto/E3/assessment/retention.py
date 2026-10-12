"""Run disposition retention (BL-158 AP-5 WO-5-C2, MUST 4).

Every NEW, UPDATE and CALIBRATION run ends in `ADOPT | DELETE | DEFER` (operator CLI
`disposition`; no row = OPEN). Retention plans what happens to each run's **detail evidence**
(its scope directory); the run row, its observations and every benchmark row always stay:

- **ADOPT** -- kept while its scope backs the CURRENT benchmark or its immediate predecessor;
  a scope that backs only older generations (a SUPERSEDED benchmark whose successor is
  SUPERSEDED too, so its comparison closed) is retired;
- **DELETE** -- retired (the benchmark row is kept), unless it still backs a CURRENT, CANDIDATE
  or immediate-predecessor benchmark (`PROTECTED_BY_BENCHMARK`);
- **DEFER** and **OPEN** -- kept until resolved.

`plan_retirement` only reads; `apply_retirement` deletes the planned scopes (a directory holding
the run's own `.method-v2-run` claim and summary, nothing else) and records `retired_at`. The
CLI `retire` prints the plan by default and deletes only with `--apply`.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import assessment_db as db


def _backing(db_path, benchmarks: list[dict]) -> dict[str, set[str]]:
    """Benchmark identity -> the run identities whose scopes back it (sources and origin run)."""
    backing = {}
    for row in benchmarks:
        payload = db.read_benchmark(db_path, row["benchmark_identity"]) or {}
        runs = {source["run_identity"] for source in payload.get("sources") or () if source.get("run_identity")}
        if row.get("origin_run_identity"):
            runs.add(row["origin_run_identity"])
        backing[row["benchmark_identity"]] = runs
    return backing


def plan_retirement(db_path: str | Path) -> list[dict[str, Any]]:
    """One `{run_identity, scope, disposition, action, reason}` per recorded run. Writes nothing."""
    benchmarks = db.list_benchmarks(db_path)
    backing = _backing(db_path, benchmarks)
    by_identity = {row["benchmark_identity"]: row for row in benchmarks}
    successor = {row["predecessor_identity"]: row for row in benchmarks if row["predecessor_identity"]}
    keep, older = set(), set()
    for row in benchmarks:
        identity, state = row["benchmark_identity"], row["state"]
        if state in ("CURRENT", "CANDIDATE"):
            keep |= backing[identity]
        elif state == "SUPERSEDED":
            after = successor.get(identity)
            if after is not None and by_identity[after["benchmark_identity"]]["state"] == "CURRENT":
                keep |= backing[identity]                 # the immediate predecessor
            else:
                older |= backing[identity]                # an older generation; its comparison closed
    dispositions = db.read_dispositions(db_path)
    plan = []
    for run in db.list_runs(db_path):
        record = dispositions.get(run["run_identity"]) or {}
        disposition = record.get("disposition", db.OPEN)
        entry = {"run_identity": run["run_identity"], "scope": run["origin_evidence_locator"],
                 "disposition": disposition}
        if record.get("retired_at"):
            plan.append(entry | {"action": "NONE", "reason": "ALREADY_RETIRED"})
        elif disposition == "DELETE":
            protected = run["run_identity"] in keep
            plan.append(entry | {"action": "KEEP" if protected else "RETIRE",
                                 "reason": "PROTECTED_BY_BENCHMARK" if protected else "DELETE"})
        elif disposition == "ADOPT" and run["run_identity"] in older and run["run_identity"] not in keep:
            plan.append(entry | {"action": "RETIRE", "reason": "OLDER_GENERATION"})
        else:
            plan.append(entry | {"action": "KEEP", "reason": disposition})
    return plan


def _deletable(scope: Path) -> bool:
    return scope.is_dir() and (scope / ".method-v2-run").is_file() and (scope / "assessment_summary_v2.json").is_file()


def apply_retirement(db_path: str | Path, plan: list[dict[str, Any]], *, retired_at: str) -> list[dict[str, Any]]:
    """Delete every planned RETIRE scope and record it; a scope that is not a run scope is refused."""
    done = []
    for entry in plan:
        if entry["action"] != "RETIRE":
            continue
        scope = Path(entry["scope"])
        if scope.exists() and not _deletable(scope):
            done.append(entry | {"applied": False, "error": "not a Method-v2 run scope"})
            continue
        if scope.exists():
            shutil.rmtree(scope)
        db.mark_retired(db_path, entry["run_identity"], retired_at=retired_at)
        done.append(entry | {"applied": True})
    return done
