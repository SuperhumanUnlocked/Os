"""The `reasoning` vector of a Method-v2 summary, with its Judge overlay (WO-1-F2).

- `R1`: one entry per case in run order -- difficulty (`<houses>x<attributes>`),
  clue count, PASS / FAIL / UNAVAILABLE (TIMEOUT reads UNAVAILABLE; a case the run
  never reached reads UNAVAILABLE with `reason = NOT_RUN`), failure origin, D9
  attribution and the Judge overlay.
- `R2`: one entry per pair -- the perturbation, both members (as above), and the
  pair verdict: CONSISTENT (both correct), INCONSISTENT (exactly one correct),
  BOTH_WRONG (both FAIL), or UNAVAILABLE when a member has no verdict.

**Judge overlay** (`judge`): null for an undeclared case; for a case declaring
`reasoning_quality@v1`, `{rubric, status}` with status NOT_JUDGED until the
judge pass ran, then JUDGED (`verdict`, `confidence`, `judge_identity`) or
FAULT (`fault` code and its D9 attribution). The overlay never changes an
outcome. No scalar.

The runner writes the vector at run end, before any judge pass; the judge pass
(`assessment_db_cli`) calls `refresh_scope` afterwards so the overlay shows the
verdicts the rows now carry.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

VECTOR_SCHEMA = "reasoning-vector-v1"
STAGE = "reasoning"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}


def _failure_origin(row: Mapping[str, Any]) -> str | None:
    evaluation = row.get("evaluation")
    if isinstance(evaluation, Mapping) and evaluation.get("failure_origin") is not None:
        return evaluation["failure_origin"]
    return row.get("failure_origin")


def judge_overlay(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    rubric = task.assets.get("judge_rubric")
    if rubric is None:
        return None
    judge = row.get("judge") if row is not None else None
    if not isinstance(judge, Mapping):
        return {"rubric": rubric, "status": "NOT_JUDGED"}
    identity = (judge.get("identity") or {}).get("judge_identity")
    fault = judge.get("fault")
    if isinstance(fault, Mapping):
        return {"rubric": rubric, "status": "FAULT", "fault": fault.get("code"),
                "fault_attribution": fault.get("attribution"), "judge_identity": identity}
    return {"rubric": rubric, "status": "JUDGED", "verdict": judge.get("verdict"),
            "confidence": judge.get("confidence"), "judge_identity": identity}


def _member(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    entry: dict[str, Any] = {"case": task.task_id, "task_identity": task.task_identity}
    if row is None:
        entry.update(outcome="UNAVAILABLE", reason="NOT_RUN", row_outcome=None, failure_origin=None, attribution=None)
    else:
        entry.update(outcome=_VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), row_outcome=row["outcome"],
                     failure_origin=_failure_origin(row),
                     attribution=(row.get("attribution") or {}).get("attribution"))
    entry["judge"] = judge_overlay(task, row)
    return entry


def pair_verdict(base: str, perturbed: str) -> str:
    if "UNAVAILABLE" in (base, perturbed):
        return "UNAVAILABLE"
    passed = (base == "PASS") + (perturbed == "PASS")
    return {2: "CONSISTENT", 1: "INCONSISTENT", 0: "BOTH_WRONG"}[passed]


def reasoning_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str = STAGE) -> dict[str, Any]:
    """The vector over `tasks` (the pool) from the summary rows of `stage`."""
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    r1: list[dict[str, Any]] = []
    pairs: dict[str, dict[str, Any]] = {}
    for task in tasks:
        item = task.assets["reasoning_item"]
        member = _member(task, by_identity.get(task.task_identity))
        if item["kind"] == "R1":
            r1.append({**member, "difficulty": item["difficulty"], "clues": item["clues"]})
            continue
        pair = pairs.setdefault(item["pair"], {"pair": item["pair"], "family": item["family"],
                                               "perturbation": None, "members": {}})
        if item["member"] == "perturbed":
            pair["perturbation"] = item["perturbation"]
        pair["members"][item["member"]] = member
    for pair in pairs.values():
        pair["pair_verdict"] = pair_verdict(pair["members"]["base"]["outcome"], pair["members"]["perturbed"]["outcome"])
    return {"schema": VECTOR_SCHEMA, "stage": stage, "R1": r1, "R2": list(pairs.values())}


def refresh_scope(scope: str | Path) -> bool:
    """Recompute `vectors.reasoning` of a scope's summary from its rows; True when it changed."""
    from ...method_v2_summary import SUMMARY_NAME, atomic_json, read_summary
    from .items import reasoning_tasks

    summary = read_summary(scope)
    vectors = summary.get("vectors")
    if not isinstance(vectors, dict) or STAGE not in vectors:
        return False
    fresh = reasoning_vector(reasoning_tasks(), summary.get("instruments") or [])
    if fresh == vectors[STAGE]:
        return False
    vectors[STAGE] = fresh
    atomic_json(Path(scope) / SUMMARY_NAME, summary)
    return True
