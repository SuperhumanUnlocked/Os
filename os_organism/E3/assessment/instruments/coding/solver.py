"""The Coding cases' Inspect solver (WO-1-F3a-2).

One plain generation (no tools), then the extraction rule on the reply; when
it finds code, the candidate repository (fixture plus extracted files) runs
in the sandbox harness, one sandbox at a time, off the event loop. The report
lands in `state.metadata["method_v2_assessor"]`, which the engine projects
into the semantic evidence; `verdict.py` scores it.
"""
from __future__ import annotations

import asyncio
from typing import Any

from inspect_ai.solver import solver

from ..sandbox.contract import MAX_FILE_CHARS
from .extraction import extract, violations
from .items import coding_case
from .patch_scope import patch_scope


def assess_reply(task, text: str, run_case) -> dict[str, Any]:
    """The report for one reply; `run_case(case, files)` is the sandbox harness."""
    case = coding_case(task.assets["sandbox_case"])
    found = extract(text, case.allowed_writes)
    report: dict[str, Any] = {"task_identity": task.task_identity, "extraction": {
        "rule": found.rule, "status": found.status,
        "files": sorted(found.files) if found.files is not None else None,
        "violations": violations(found.files, case.fixture, case.allowed_writes, MAX_FILE_CHARS)
        if found.files is not None else []}}
    if found.files is None:
        return report
    files = dict(case.fixture) | found.files
    report["oracle"] = run_case(case, files)
    defect = task.assets["coding_item"].get("defect")
    if defect is not None:
        report["patch_scope"] = patch_scope(defect, case.fixture, files)
    return report


@solver
def coding_solver(task, oracle=None) -> Any:
    async def solve(state, generate):
        from ..sandbox.harness import run_case

        state = await generate(state)
        report = await asyncio.to_thread(assess_reply, task, state.output.completion,
                                         lambda case, files: run_case(case, files, oracle))
        state.metadata["method_v2_assessor"] = report
        return state

    return solve
