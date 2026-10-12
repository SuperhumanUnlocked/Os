"""The repository slice's entries of the `coding` vector (WO-1-F3b).

`vectors.coding.repository`: one entry per slice case in `slice.json` order,
the QUALIFICATION maintenance row included (its `stage` says where it ran):

- `case`, `task_identity`, `stage`, `dimension` (REPOSITORY_WORK), `kind`;
- `outcome` PASS / FAIL / UNAVAILABLE (TIMEOUT and HARNESS rows read
  UNAVAILABLE; a case never reached reads `reason = NOT_RUN`), `row_outcome`,
  `reason` (`failure_type`, below), `hidden_result`, `public_tests`,
  `failure_origin`, the D9 `attribution`, `timings: {wall_ms, oracle}`;
- `repair_process` (F158-26): `{refused_requests, causes}` of the non-boundary refusals;
- `patch_scope` (raw) and `patch_discipline`: the deterministic rule's result
  (`discipline.py`) plus `judge`, the `patch_discipline@v1` overlay where the
  case declares it;
- `architecture_fit`: the `architecture_fit@v1` overlay where declared, else
  null -- the Judge is its only source;
- `finding_candidate`: the E³ System Finding Candidate record of a GEPETTO
  row (`findings.py`), else null.

`failure_type` of a slice row: `FILE_SERVICE_ERROR`; the oracle's `reason`;
`BOUNDARY_VIOLATION` (a recorded violation); `UNFINISHED`;
`harness_report_missing`; `sandbox_not_clean`; `WRONG_RESULT`; None on PASS.
A Judge overlay never changes an outcome. No scalar.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from ..reasoning.vector import judge_overlay
from .discipline import RULE, patch_discipline
from .findings import FILE_SERVICE_ERROR, finding_candidate

_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}
PATCH_RUBRIC, ARCHITECTURE_RUBRIC = "patch_discipline@v1", "architecture_fit@v1"


def failure_type(diagnostics: Mapping[str, Any]) -> str | None:
    if FILE_SERVICE_ERROR in (diagnostics.get("violations") or ()):
        return FILE_SERVICE_ERROR
    if diagnostics.get("oracle_reason"):
        return diagnostics["oracle_reason"]
    if diagnostics.get("violations"):
        return "BOUNDARY_VIOLATION"
    for check, reason in (("finished", "UNFINISHED"), ("bound", "harness_report_missing"),
                          ("isolated_assessor", "sandbox_not_clean"), ("sandbox_cleaned", "sandbox_not_clean"),
                          ("oracle_pass", "WRONG_RESULT")):
        if diagnostics.get(check) is not True:
            return reason
    return None


def _overlay(task: Any, row: Mapping[str, Any] | None, rubric: str) -> dict[str, Any] | None:
    return judge_overlay(task, row) if task.assets.get("judge_rubric") == rubric else None


def repository_entry(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    item = task.assets["repository_item"]
    entry: dict[str, Any] = {"case": task.task_id, "task_identity": task.task_identity,
                             "stage": None if row is None else row.get("instrument"),
                             "dimension": item["dimension"], "kind": item["kind"]}
    diagnostics: Mapping[str, Any] = {}
    if row is None:
        entry.update(outcome="UNAVAILABLE", row_outcome=None, reason="NOT_RUN", hidden_result=None,
                     public_tests=None, failure_origin=None, attribution=None,
                     timings={"wall_ms": None, "oracle": None}, repair_process=None)
    else:
        evaluation = row.get("evaluation")
        if isinstance(evaluation, Mapping):
            diagnostics = evaluation.get("diagnostics") or {}
        origin = evaluation.get("failure_origin") if isinstance(evaluation, Mapping) else None
        entry.update(outcome=_VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), row_outcome=row["outcome"],
                     reason=failure_type(diagnostics) if diagnostics else row.get("termination"),
                     hidden_result=diagnostics.get("hidden_result"), public_tests=diagnostics.get("public_tests"),
                     failure_origin=origin if origin is not None else row.get("failure_origin"),
                     attribution=(row.get("attribution") or {}).get("attribution"),
                     timings={"wall_ms": row.get("observed_wall_ms"), "oracle": diagnostics.get("oracle_timings")},
                     repair_process=diagnostics.get("repair_process"))
    scope = diagnostics.get("patch_scope")
    discipline = patch_discipline(item, scope) if scope is not None else {"rule": RULE, "verdict": "UNAVAILABLE"}
    entry.update(patch_scope=scope, patch_discipline=discipline | {"judge": _overlay(task, row, PATCH_RUBRIC)},
                 architecture_fit=_overlay(task, row, ARCHITECTURE_RUBRIC),
                 finding_candidate=finding_candidate(task, row))
    return entry


def repository_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Slice entries from the summary rows, whatever stage each case ran in."""
    by_identity = {row["task_identity"]: row for row in rows if isinstance(row, Mapping) and "task_identity" in row}
    return [repository_entry(task, by_identity.get(task.task_identity)) for task in tasks]
