"""The verdict and D9 known-good path of one Coding case row (WO-1-F3a-2).

The solver's report (`semantic_evidence.method_v2_assessor`) holds the
extraction, the sandbox oracle's result and, for REPAIR, `patch_scope`.

| Evidence | Origin |
|---|---|
| report missing or bound to another task | HARNESS |
| no extractable code (`NO_EXTRACTABLE_CODE`) | MODEL (typed FAIL; no sandbox) |
| oracle missing or without a boolean verdict | HARNESS |
| `fixture_or_protected_file_changed` and the extraction recorded the violation | MODEL |
| `fixture_or_protected_file_changed` the extraction did not see, or a violation the oracle did not refuse | HARNESS |
| `nontermination` with `timeout.kind == EXEC_TIMEOUT` and a cleaned sandbox | MODEL |
| any other oracle `reason`, a non-isolated or uncleaned sandbox | HARNESS |
| a clean oracle verdict | MODEL (PASS or FAIL) |

The diagnostics carry `failure_type` (None on PASS) and the observation
fields the vector reads: `hidden_result`, `public_tests`, `oracle_timings`,
`extraction_rule`, `patch_scope`. They never carry a `timeout` key: an exec
timeout is the candidate's FAIL, not a row TIMEOUT.
"""
from __future__ import annotations

from typing import Any, Mapping

from ...records import FailureOrigin
from ..sandbox.contract import EXEC_TIMEOUT, NONTERMINATION, PROTECTED_CHANGE
from .extraction import EXTRACTED, NO_EXTRACTABLE_CODE

WRONG_RESULT = "WRONG_RESULT"
PROVIDER = "inspect/docker"


def _report(task, semantic) -> Mapping[str, Any] | None:
    report = semantic.get("method_v2_assessor") if isinstance(semantic, Mapping) else None
    if not isinstance(report, Mapping) or report.get("task_identity") != task.task_identity:
        return None
    return report if isinstance(report.get("extraction"), Mapping) else None


def _clean(oracle: Mapping[str, Any]) -> bool:
    return oracle.get("provider") == PROVIDER and oracle.get("assessor_only") is True \
        and oracle.get("sandbox_cleaned") is True


def _own_timeout(oracle: Mapping[str, Any]) -> bool:
    timeout = oracle.get("timeout")
    return (oracle.get("reason") == NONTERMINATION and isinstance(timeout, Mapping)
            and timeout.get("kind") == EXEC_TIMEOUT and oracle.get("sandbox_cleaned") is True)


def classify(task, semantic) -> tuple[bool, FailureOrigin, str | None, Mapping[str, Any]]:
    """(passed, origin, failure_type, report-or-empty) of one row."""
    report = _report(task, semantic)
    if report is None:
        return False, FailureOrigin.HARNESS, "harness_report_missing", {}
    extraction = report["extraction"]
    if extraction.get("status") == NO_EXTRACTABLE_CODE:
        return False, FailureOrigin.MODEL, NO_EXTRACTABLE_CODE, report
    oracle = report.get("oracle")
    if extraction.get("status") != EXTRACTED or not isinstance(oracle, Mapping) \
            or type(oracle.get("passed")) is not bool:
        return False, FailureOrigin.HARNESS, "oracle_without_verdict", report
    reason, violated = oracle.get("reason"), bool(extraction.get("violations"))
    if reason == PROTECTED_CHANGE:
        return False, FailureOrigin.MODEL if violated else FailureOrigin.HARNESS, PROTECTED_CHANGE, report
    if violated:
        # The host saw a violation the sandbox did not refuse: the harness disagrees with itself.
        return False, FailureOrigin.HARNESS, "write_set_not_refused", report
    if reason == NONTERMINATION:
        return False, FailureOrigin.MODEL if _own_timeout(oracle) else FailureOrigin.HARNESS, NONTERMINATION, report
    if reason is not None or not _clean(oracle):
        return False, FailureOrigin.HARNESS, reason or "sandbox_not_clean", report
    if oracle["passed"]:
        return True, FailureOrigin.MODEL, None, report
    return False, FailureOrigin.MODEL, WRONG_RESULT, report


def score(task, semantic) -> tuple[bool, dict[str, Any], FailureOrigin]:
    """`scoring.evaluate_task`'s (passed, diagnostics, origin) for a Coding case."""
    passed, origin, failure, report = classify(task, semantic)
    extraction = report.get("extraction") or {}
    oracle = report.get("oracle") if isinstance(report.get("oracle"), Mapping) else {}
    diagnostics = {
        "bound": bool(report), "failure_type": failure,
        "extraction_rule": extraction.get("rule"), "extraction_status": extraction.get("status"),
        "extracted_files": extraction.get("files"), "write_set_violations": extraction.get("violations"),
        "oracle_reason": oracle.get("reason"), "oracle_timeout": oracle.get("timeout"),
        "public_tests": oracle.get("public_tests"), "hidden_result": oracle.get("hidden_result"),
        "oracle_timings": oracle.get("timings"), "candidate_digest": oracle.get("candidate_digest"),
        "sandbox_cleaned": oracle.get("sandbox_cleaned"),
    }
    if "patch_scope" in report:
        diagnostics["patch_scope"] = report["patch_scope"]
    return passed, diagnostics, origin


def known_good(task, semantic) -> tuple[bool, dict[str, Any]]:
    """`scoring._known_good` for a Coding case: a bound report with a decisive outcome."""
    _passed, origin, failure, report = classify(task, semantic)
    if not report:
        return False, {"harness_report": "missing_or_unbound"}
    if origin is not FailureOrigin.MODEL:
        return False, {"oracle": "no_clean_verdict", "oracle_reason": failure}
    path = {NO_EXTRACTABLE_CODE: "no_extractable_code", PROTECTED_CHANGE: "write_set_violation",
            NONTERMINATION: "oracle_exec_timeout"}.get(failure, "oracle_clean")
    return True, {"path": path}
