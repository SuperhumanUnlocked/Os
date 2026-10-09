"""The `context` vector of a Method-v2 summary (WO-1-F6).

`summary["vectors"]["context"]` = `{schema, stage, rule, probes}`, one entry per
probe in screen order: `probe`, `task_identity`, `factors` (the mix: LENGTH,
POSITION, SEMANTIC_DISTANCE, DISTRACTOR_DENSITY, REQUIRED_SPANS),
`size` (`rendered_characters` and the prompt tokens the row measured, null when
unmeasured), `outcome` (PASS / FAIL / UNAVAILABLE; a probe never reached reads
`reason = NOT_RUN`), `row_outcome`, `reason`, `answer_source`, `spans_cited`,
`failure_origin`, the D9 `attribution` and `timings` (`wall_ms`,
`wall_seconds`). No scalar.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from .items import factors_of
from .verdict import RULE

VECTOR_SCHEMA = "context-vector-v1"
STAGE = "context"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}


def _entry(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    item = task.assets["context_item"]
    evaluation = row.get("evaluation") if row is not None else None
    diagnostics = (evaluation.get("diagnostics") or {}) if isinstance(evaluation, Mapping) else {}
    metrics = (row.get("metrics") or {}) if row is not None else {}
    entry: dict[str, Any] = {"probe": task.task_id, "task_identity": task.task_identity, "factors": factors_of(task),
                             "size": {"rendered_characters": item["rendered_characters"],
                                      "prompt_tokens": metrics.get("input_tokens")},
                             "answer_source": diagnostics.get("answer_source"),
                             "spans_cited": diagnostics.get("spans_cited")}
    if row is None:
        return entry | {"outcome": "UNAVAILABLE", "row_outcome": None, "reason": "NOT_RUN", "failure_origin": None,
                        "attribution": None, "timings": {"wall_ms": None, "wall_seconds": None}}
    origin = evaluation.get("failure_origin") if isinstance(evaluation, Mapping) else None
    return entry | {
        "outcome": _VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), "row_outcome": row["outcome"],
        "reason": diagnostics.get("failure_type") if diagnostics else row.get("termination"),
        "failure_origin": origin if origin is not None else row.get("failure_origin"),
        "attribution": (row.get("attribution") or {}).get("attribution"),
        "timings": {"wall_ms": row.get("observed_wall_ms"), "wall_seconds": metrics.get("wall_seconds")}}


def context_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str = STAGE) -> dict[str, Any]:
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    return {"schema": VECTOR_SCHEMA, "stage": stage, "rule": RULE,
            "probes": [_entry(task, by_identity.get(task.task_identity)) for task in tasks]}
