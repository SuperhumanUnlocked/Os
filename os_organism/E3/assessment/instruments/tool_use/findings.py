"""E³ System Finding Candidate records of the Tool Use pool (WO-1-F4, concept D14/D9).

The record has the repository slice's shape (WO-1-F3b, FACT_SHEET §4): `kind`,
`surface`, `stage`, `task_id`, `task_identity`, `oracle_identity` (here the
registry identity, the pool's value oracle), `expected`, `observed`,
`attribution_basis`, `reproducibility`, `evidence_refs`. Every Tool Use row
attributed GEPETTO gets one; it is never a model failure.

| Where the row failed | `surface` |
|---|---|
| an exception row | `assessment_engine` |
| report missing or unbound, the MIRROR run or its harness log missing | `tool_path_harness` |
| a registry fault in a run | `tool_use_registry` |
| a `FILE_SERVICE_ERROR` on the MIRROR run | `ec_file_service` |
| mirror delta PARSE or FINAL (the Subject under the Worker envelope and schemas) | `worker_envelope` |
| mirror delta DISPATCH | `tool_path_harness` |
| mirror delta EXEC | `ec_file_service` |
| mirror delta RETURN or PROPAGATE (what the model got back) | `worker_result_projection` |
"""
from __future__ import annotations

from typing import Any, Mapping

KIND = "E3_SYSTEM_FINDING_CANDIDATE"
_DELTA_SURFACES = {"PARSE": "worker_envelope", "DISPATCH": "tool_path_harness", "EXEC": "ec_file_service",
                   "RETURN": "worker_result_projection", "PROPAGATE": "worker_result_projection",
                   "FINAL": "worker_envelope"}
_HARNESS_SURFACES = {"harness_report_missing": "tool_path_harness", "native_run_missing": "tool_path_harness",
                     "mirror_run_missing": "tool_path_harness", "mirror_harness_fault": "tool_path_harness",
                     "registry_fault": "tool_use_registry"}


def _surface(row: Mapping[str, Any], diagnostics: Mapping[str, Any]) -> tuple[str, str, str]:
    if row.get("error_type"):
        return ("assessment_engine", "a result of the Subject's runs",
                f"{row['error_type']}: {str(row.get('error_message'))[:300]}")
    integration = diagnostics.get("integration")
    if isinstance(integration, Mapping) and integration.get("delta"):
        stage = integration["delta"]
        surface = "ec_file_service" if integration.get("cause") == "FILE_SERVICE_ERROR" else _DELTA_SURFACES[stage]
        detail = ((integration.get("mirror") or {}).get("details") or {}).get(stage)
        return (surface, f"MIRROR passes {stage} as the correct NATIVE run did",
                f"MIRROR {stage} FAIL: {detail}"[:500])
    failure = diagnostics.get("failure_type")
    return _HARNESS_SURFACES.get(failure, "tool_path_harness"), "a bound report of complete runs", str(failure)


def finding_candidate(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The record for a GEPETTO Tool Use row, else None."""
    if row is None or (row.get("attribution") or {}).get("attribution") != "GEPETTO":
        return None
    evaluation = row.get("evaluation")
    diagnostics = (evaluation.get("diagnostics") or {}) if isinstance(evaluation, Mapping) else {}
    surface, expected, observed = _surface(row, diagnostics)
    return {"kind": KIND, "surface": surface, "stage": row.get("instrument"), "task_id": task.task_id,
            "task_identity": task.task_identity, "oracle_identity": task.assets.get("registry_identity"),
            "expected": expected, "observed": observed,
            "attribution_basis": (row.get("attribution") or {}).get("basis", {}).get("rule"),
            "reproducibility": {"status": "UNCONFIRMED",
                                "procedure": "rerun this task identity (same registry identity, Worker envelope and "
                                             "File Service) and compare the NATIVE and MIRROR run records"},
            "evidence_refs": list(row.get("evidence_refs") or ())}
