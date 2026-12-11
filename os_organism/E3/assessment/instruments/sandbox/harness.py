"""Trusted host launcher of the sandbox driver (BL-158 WO-1-F3a-1).

Candidate data travels only through the driver's JSON stdin; there is
deliberately no host-Python candidate execution fallback. Windows delegates
ONLY the driver to the configured WSL oracle runtime (`oracle_runtime`).

F158-19 timeout matrix -- three distinct, typed reasons:

| Timeout | Who fires it | Oracle `reason` / `timeout.kind` | Origin |
|---|---|---|---|
| exec (`limits.exec_timeout_seconds`) | Inspect, per candidate exec | `nontermination` / `EXEC_TIMEOUT` | MODEL |
| driver wall (`limits.driver_wall_seconds`) | the driver | `driver_wall_timeout` / `DRIVER_WALL` | HARNESS (GEPETTO) |
| host (wall + `HOST_MARGIN_SECONDS`) | this launcher | `host_timeout` / `HOST_TIMEOUT` | HARNESS (GEPETTO) |

A Docker lifecycle timeout is `sandbox_timeout` (HARNESS), never nontermination.
"""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Callable, Mapping

from ...execution import AssessmentExecutionError
from ...oracle_runtime import OracleRuntime, resolve_oracle_runtime
from .contract import (
    CASE_MISMATCH,
    DRIVER_FILE,
    HOST_TIMEOUT,
    HOST_TIMEOUT_REASON,
    SandboxCase,
)


def driver_argv(runtime: OracleRuntime) -> list[str]:
    """The fixed argv that runs the driver; no candidate data, no shell."""
    driver = DRIVER_FILE.resolve()
    if os.name == "nt":
        return runtime.command("-B", "/mnt/" + driver.drive[0].lower() + driver.as_posix()[2:])
    return runtime.command("-B", str(driver))


def run_case(case: SandboxCase, files: Mapping[str, str], runtime: OracleRuntime | None = None,
             *, run: Callable[..., Any] | None = None) -> dict[str, Any]:
    """One case against one candidate in the isolated sandbox; the driver's result.

    A host timeout is a typed `host_timeout` result; a driver that crashes or
    answers without JSON is `AssessmentExecutionError`. A result for another
    case than the one sent is `case_identity_mismatch`.
    """
    runtime = runtime if runtime is not None else resolve_oracle_runtime()
    run = run if run is not None else subprocess.run
    seconds = case.host_timeout_seconds
    try:
        completed = run(driver_argv(runtime), input=json.dumps(case.payload(files)), capture_output=True,
                        text=True, encoding="utf-8", timeout=seconds, check=False)
    except subprocess.TimeoutExpired:
        return {"passed": False, "public_tests": None, "hidden_result": None,
                "reason": HOST_TIMEOUT_REASON, "timeout": {"kind": HOST_TIMEOUT, "seconds": seconds},
                "case_identity": case.identity, "provider": None, "sandbox_cleaned": False, "timings": {}}
    if completed.returncode:
        raise AssessmentExecutionError("isolated assessor failed: " + (completed.stderr or "")[-2000:])
    try:
        result = json.loads(completed.stdout)
    except ValueError as exc:
        raise AssessmentExecutionError("isolated assessor returned invalid evidence") from exc
    if not isinstance(result, dict):
        raise AssessmentExecutionError("isolated assessor returned invalid evidence")
    if result.get("case_identity") != case.identity:
        return result | {"passed": False, "reason": CASE_MISMATCH}
    return result
