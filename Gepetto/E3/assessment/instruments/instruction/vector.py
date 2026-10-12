"""The `instruction` vector of a Method-v2 summary (WO-1-F1a).

Per DT1 target (IF-1, IF-2, IF-3) one entry per pool item, in run order:
PASS / FAIL / UNAVAILABLE, the failure origin and the D9 attribution of its
row. There is deliberately no scalar -- no rate, count or score: the vector is
an observation, and the CAPABILITY stage has no stop authority. A row that
ended TIMEOUT reads UNAVAILABLE here (the row keeps its own outcome); an item
the run never reached reads UNAVAILABLE with `reason = NOT_RUN`.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from .items import TARGETS

VECTOR_SCHEMA = "capability-vector-v1"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}


def _failure_origin(row: Mapping[str, Any]) -> str | None:
    evaluation = row.get("evaluation")
    if isinstance(evaluation, Mapping) and evaluation.get("failure_origin") is not None:
        return evaluation["failure_origin"]
    return row.get("failure_origin")


def instruction_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str) -> dict[str, Any]:
    """The vector over `tasks` (the pool) from the summary `rows` of `stage`."""
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    targets: dict[str, list[dict[str, Any]]] = {target: [] for target in TARGETS}
    for task in tasks:
        item = task.assets["instruction_item"]
        row = by_identity.get(task.task_identity)
        entry = {"item": task.task_id, "task_identity": task.task_identity,
                 "failure_type": item["failure_type"], "depth": item["depth"]}
        if row is None:
            entry.update(outcome="UNAVAILABLE", reason="NOT_RUN", row_outcome=None,
                         failure_origin=None, attribution=None)
        else:
            attribution = row.get("attribution") or {}
            entry.update(outcome=_VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"),
                         row_outcome=row["outcome"], failure_origin=_failure_origin(row),
                         attribution=attribution.get("attribution"))
        targets[item["target"]].append(entry)
    return {"schema": VECTOR_SCHEMA, "stage": stage, "targets": targets}
