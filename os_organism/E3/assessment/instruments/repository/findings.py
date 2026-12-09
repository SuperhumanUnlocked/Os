"""E³ System Finding Candidate records of the repository slice (WO-1-F3b, concept D13/D9).

A slice row attributed GEPETTO is a Gepetto-side fault on the file/tool/harness
path, never the model's failure. The vector carries one record per such row:

| Field | Value |
|---|---|
| `kind` | `E3_SYSTEM_FINDING_CANDIDATE` |
| `surface` | `assessment_engine` (an exception row), `oracle_runtime` (`OracleVersionMismatch`), `tool_path_harness` (report missing or unbound), `ec_file_service` (`FILE_SERVICE_ERROR`), `file_tool_write_fence` (the sandbox saw a protected change no tool call was refused for), `sandbox_harness` (any other harness reason or an unclean sandbox) |
| `stage`, `task_id`, `task_identity`, `oracle_identity` | where it happened, and the frozen case it ran on |
| `expected`, `observed` | what a known-good path gives; what the row recorded |
| `reproducibility` | `{status: UNCONFIRMED, procedure}`: one observation; the procedure reruns the same task identity on the same oracle identity |
| `evidence_refs` | the row's evidence |

A candidate is not a confirmed finding: confirming it is the Findings AP's job.
"""
from __future__ import annotations

from typing import Any, Mapping

from ..sandbox.contract import PROTECTED_CHANGE

KIND = "E3_SYSTEM_FINDING_CANDIDATE"
FILE_SERVICE_ERROR = "FILE_SERVICE_ERROR"


def _surface(row: Mapping[str, Any], diagnostics: Mapping[str, Any]) -> tuple[str, str, str]:
    if row.get("error_type"):
        surface = "oracle_runtime" if row["error_type"] == "OracleVersionMismatch" else "assessment_engine"
        return surface, "a result of the Subject's turns", f"{row['error_type']}: {str(row.get('error_message'))[:300]}"
    if not diagnostics.get("bound"):
        return "tool_path_harness", "a harness report bound to the task", "report missing or bound to another task"
    if FILE_SERVICE_ERROR in (diagnostics.get("violations") or ()):
        return "ec_file_service", "a success or a candidate-caused refusal", FILE_SERVICE_ERROR
    reason = diagnostics.get("oracle_reason")
    if reason == PROTECTED_CHANGE:
        return ("file_tool_write_fence", "the file tools refuse every write outside allowed_writes",
                "the sandbox found a protected change no tool call was refused for")
    observed = reason or ("sandbox not isolated or not cleaned" if not diagnostics.get("sandbox_cleaned")
                          or not diagnostics.get("isolated_assessor") else "no clean oracle verdict")
    return "sandbox_harness", "a clean sandbox verdict (inspect/docker, assessor-only, cleaned)", observed


def finding_candidate(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The record for a GEPETTO slice row, else None."""
    if row is None or (row.get("attribution") or {}).get("attribution") != "GEPETTO":
        return None
    evaluation = row.get("evaluation")
    diagnostics = (evaluation.get("diagnostics") or {}) if isinstance(evaluation, Mapping) else {}
    surface, expected, observed = _surface(row, diagnostics)
    return {"kind": KIND, "surface": surface, "stage": row.get("instrument"), "task_id": task.task_id,
            "task_identity": task.task_identity, "oracle_identity": task.assets.get("oracle_identity"),
            "expected": expected, "observed": observed,
            "attribution_basis": (row.get("attribution") or {}).get("basis", {}).get("rule"),
            "reproducibility": {"status": "UNCONFIRMED",
                                "procedure": "rerun this task identity on the same oracle identity (frozen case, "
                                             "driver, sandbox profile) and compare the recorded evidence"},
            "evidence_refs": list(row.get("evidence_refs") or ())}
