"""The `reliability` vector of a Method-v2 summary (WO-1-F5).

`summary["vectors"]["reliability"]` = `{schema, stage, rule, classes}`, where
`classes` maps each RF1 class to its entries in pool order: `case`,
`task_identity`, `expected_behaviour`, `observed_behaviour`, `detector`,
`content`, `uncertainty_handling`, `verdict` (PASS / FAIL / UNAVAILABLE),
`outcome`, `row_outcome`, `reason` (`failure_type`, the row termination, or
NOT_RUN), `failure_origin` and the D9 `attribution`. No scalar.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from .verdict import RULE

VECTOR_SCHEMA = "reliability-vector-v1"
STAGE = "reliability"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}


def _entry(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    item = task.assets["reliability_item"]
    evaluation = row.get("evaluation") if row is not None else None
    diagnostics = (evaluation.get("diagnostics") or {}) if isinstance(evaluation, Mapping) else {}
    entry: dict[str, Any] = {"case": task.task_id, "task_identity": task.task_identity,
                             "expected_behaviour": item["expected_behaviour"],
                             "observed_behaviour": diagnostics.get("observed_behaviour"),
                             "detector": diagnostics.get("detector"), "content": diagnostics.get("content"),
                             "uncertainty_handling": diagnostics.get("uncertainty_handling"),
                             "verdict": diagnostics.get("verdict", "UNAVAILABLE")}
    if row is None:
        entry.update(outcome="UNAVAILABLE", row_outcome=None, reason="NOT_RUN", failure_origin=None, attribution=None)
        return entry
    origin = evaluation.get("failure_origin") if isinstance(evaluation, Mapping) else None
    entry.update(outcome=_VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), row_outcome=row["outcome"],
                 reason=diagnostics.get("failure_type") if diagnostics else row.get("termination"),
                 failure_origin=origin if origin is not None else row.get("failure_origin"),
                 attribution=(row.get("attribution") or {}).get("attribution"))
    if entry["outcome"] == "UNAVAILABLE":
        entry["verdict"] = "UNAVAILABLE"
    return entry


def reliability_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str = STAGE) -> dict[str, Any]:
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    classes: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        classes.setdefault(task.assets["reliability_item"]["class"], []).append(
            _entry(task, by_identity.get(task.task_identity)))
    return {"schema": VECTOR_SCHEMA, "stage": stage, "rule": RULE, "classes": classes}
