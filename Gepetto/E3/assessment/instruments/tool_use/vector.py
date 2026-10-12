"""The `tool_use` vector of a Method-v2 summary (WO-1-F4).

`summary["vectors"]["tool_use"]` = `{schema, stage, tool_decision,
tool_execution, tool_integration_delta, finding_candidates}`: three layers,
each reported on its own, one entry per case in pool order. Every entry has
`case`, `task_identity`, `kind`, `outcome` (PASS / FAIL / UNAVAILABLE; a
TIMEOUT or HARNESS row reads UNAVAILABLE, a case never reached reads
`reason = NOT_RUN`), `row_outcome`, `reason` (the row's `failure_type`),
`failure_origin`, the D9 `attribution` and `wall_ms`, plus:

- `tool_decision`: `verdict`, `call_decision`, `selection`, `arguments`,
  `grounded_args`, `invented_tools`, `final` (`verdict.decision`);
- `tool_execution`: `verdict`, `steps`, `propagation`, `recovery`,
  `end_state`, `final` (`verdict.execution`);
- `tool_integration_delta`: `native` and `mirror` (per stage PARSE ... FINAL
  and the first failure), `delta` (the first stage where MIRROR diverged from
  a correct NATIVE run), `verdict` (AGREE / GEPETTO / MODEL / COUPLED /
  UNAVAILABLE) and `finding_candidate` (`findings.py`).

`finding_candidates` lists the records of every GEPETTO row. No scalar: no
rate, count or score hides a layer.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from .findings import finding_candidate

VECTOR_SCHEMA = "tool-use-vector-v1"
STAGE = "tool_use"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}
_LAYER_KEYS = {"DECISION": "tool_decision", "EXECUTION": "tool_execution", "INTEGRATION": "tool_integration_delta"}


def _diagnostics(row: Mapping[str, Any] | None) -> Mapping[str, Any]:
    evaluation = row.get("evaluation") if row is not None else None
    return (evaluation.get("diagnostics") or {}) if isinstance(evaluation, Mapping) else {}


def _entry(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    item = task.assets["tool_use_item"]
    entry: dict[str, Any] = {"case": task.task_id, "task_identity": task.task_identity, "kind": item["kind"]}
    diagnostics = _diagnostics(row)
    if row is None:
        entry.update(outcome="UNAVAILABLE", row_outcome=None, reason="NOT_RUN", failure_origin=None,
                     attribution=None, wall_ms=None)
    else:
        evaluation = row.get("evaluation")
        origin = evaluation.get("failure_origin") if isinstance(evaluation, Mapping) else None
        entry.update(outcome=_VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), row_outcome=row["outcome"],
                     reason=diagnostics.get("failure_type") if diagnostics else row.get("termination"),
                     failure_origin=origin if origin is not None else row.get("failure_origin"),
                     attribution=(row.get("attribution") or {}).get("attribution"),
                     wall_ms=row.get("observed_wall_ms"))
    layer = item["layer"]
    if layer == "DECISION":
        result = diagnostics.get("decision") or {}
        checks = result.get("checks") or {}
        entry.update(verdict=result.get("verdict", "UNAVAILABLE"),
                     **{name: checks.get(name) for name in ("call_decision", "selection", "arguments",
                                                           "grounded_args", "invented_tools", "final")})
    elif layer == "EXECUTION":
        result = diagnostics.get("execution") or {}
        entry.update(verdict=result.get("verdict", "UNAVAILABLE"),
                     **{name: result.get(name) for name in ("steps", "propagation", "recovery", "end_state", "final")})
    else:
        delta = diagnostics.get("integration") or {}
        entry.update(native=_stages(delta.get("native")), mirror=_stages(delta.get("mirror")),
                     delta=delta.get("delta"), verdict=delta.get("verdict", "UNAVAILABLE"),
                     finding_candidate=finding_candidate(task, row))
    if layer != "INTEGRATION":
        entry["finding_candidate"] = finding_candidate(task, row)
    return entry


def _stages(record: Any) -> dict[str, Any] | None:
    if not isinstance(record, Mapping):
        return None
    return {"stages": record.get("stages"), "first_failure": record.get("first_failure")}


def tool_use_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str = STAGE) -> dict[str, Any]:
    """The vector over `tasks` (the pool) from the summary rows of `stage`."""
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    vector: dict[str, Any] = {"schema": VECTOR_SCHEMA, "stage": stage, **{key: [] for key in _LAYER_KEYS.values()}}
    for task in tasks:
        vector[_LAYER_KEYS[task.assets["tool_use_item"]["layer"]]].append(_entry(task, by_identity.get(task.task_identity)))
    vector["finding_candidates"] = [entry["finding_candidate"] for key in _LAYER_KEYS.values()
                                    for entry in vector[key] if entry["finding_candidate"]]
    return vector
