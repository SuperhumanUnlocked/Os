"""The `coding` vector of a Method-v2 summary (WO-1-F3a-2).

One entry per pool case in run order:

- `case`, `task_identity`, `dimension`;
- `outcome`: PASS / FAIL / UNAVAILABLE (a TIMEOUT row and a HARNESS row read
  UNAVAILABLE; a case the run never reached reads UNAVAILABLE with
  `reason = NOT_RUN`), `row_outcome`, `reason` (the row's `failure_type`:
  `NO_EXTRACTABLE_CODE`, `fixture_or_protected_file_changed`,
  `nontermination`, `WRONG_RESULT`, a harness reason, or None on PASS);
- `hidden_result` and `public_tests` from the sandbox oracle;
- `failure_origin` and the D9 `attribution`;
- `timings`: `{wall_ms, oracle}` (the row's observed wall and the driver's
  `public_seconds`, `hidden_seconds`, `total_seconds`);
- `extraction`: `{rule, files}`;
- REPAIR only: `patch_scope`, the raw observation (`patch_scope.py`); there is
  no PATCH_DISCIPLINE dimension yet (F3b).

No scalar: no rate, count or score.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

VECTOR_SCHEMA = "coding-vector-v1"
STAGE = "coding"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}


def _failure_origin(row: Mapping[str, Any]) -> str | None:
    evaluation = row.get("evaluation")
    if isinstance(evaluation, Mapping) and evaluation.get("failure_origin") is not None:
        return evaluation["failure_origin"]
    return row.get("failure_origin")


def _entry(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    item = task.assets["coding_item"]
    entry: dict[str, Any] = {"case": task.task_id, "task_identity": task.task_identity,
                             "dimension": item["dimension"]}
    diagnostics: Mapping[str, Any] = {}
    if row is None:
        entry.update(outcome="UNAVAILABLE", row_outcome=None, reason="NOT_RUN", hidden_result=None,
                     public_tests=None, failure_origin=None, attribution=None,
                     timings={"wall_ms": None, "oracle": None}, extraction=None)
    else:
        evaluation = row.get("evaluation")
        if isinstance(evaluation, Mapping):
            diagnostics = evaluation.get("diagnostics") or {}
        entry.update(outcome=_VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), row_outcome=row["outcome"],
                     reason=diagnostics.get("failure_type") if diagnostics else row.get("termination"),
                     hidden_result=diagnostics.get("hidden_result"), public_tests=diagnostics.get("public_tests"),
                     failure_origin=_failure_origin(row),
                     attribution=(row.get("attribution") or {}).get("attribution"),
                     timings={"wall_ms": row.get("observed_wall_ms"), "oracle": diagnostics.get("oracle_timings")},
                     extraction={"rule": diagnostics.get("extraction_rule"),
                                 "files": diagnostics.get("extracted_files")} if diagnostics else None)
    if "defect" in item:
        entry["patch_scope"] = diagnostics.get("patch_scope")
    return entry


def coding_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str = STAGE) -> dict[str, Any]:
    """The vector over `tasks` (the pool) from the summary rows of `stage`."""
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    return {"schema": VECTOR_SCHEMA, "stage": stage,
            "cases": [_entry(task, by_identity.get(task.task_identity)) for task in tasks]}
