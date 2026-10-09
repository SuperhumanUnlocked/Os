"""The D13 generic Coding candidate pool, built from the frozen cases (WO-1-F3a-2).

`pool.json` lists the cases in run order with their dimension, the task
statement and, for REPAIR, the defect region; each case is a sandbox case
directory under `cases/` (`instruments/sandbox/contract.py`). One case = one
task = one observation row: a direct prompt, no Gepetto tools, one plain
generation; the sandbox's hidden oracle decides. The pool is a candidate pool,
not a run depth (D16): every case runs; pruning is an AP-2 output.

The prompt shows the statement, every fixture file (the public tests
included) and the answer format of the extraction rule (`extraction.py`);
hidden material never reaches it. The task binds the prompt and the case's
oracle identity (driver + sandbox profile + case identity).
"""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask
from ..sandbox.contract import SandboxCase, load_case, oracle_identity
from .extraction import RULE

POOL_PATH = Path(__file__).with_name("pool.json")
CASES_DIR = Path(__file__).with_name("cases")
POOL_SCHEMA = "coding-pool-v1"
DIMENSIONS = ("GENERATION", "REPAIR", "API_LIBRARY_USE", "TEST_INTERPRETATION", "REGRESSION_SAFETY")


def frozen_pool() -> list[dict[str, Any]]:
    data = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != POOL_SCHEMA:
        raise ValueError("coding pool has an unknown schema")
    return data["cases"]


@cache
def coding_case(case_id: str) -> SandboxCase:
    """The validated sandbox case of one pool entry (exactly its listed files)."""
    case = load_case(CASES_DIR / case_id)
    if case.case_id != case_id:
        raise ValueError(f"case directory {case_id} holds case {case.case_id}")
    return case


def prompt(entry: dict[str, Any], case: SandboxCase) -> str:
    allowed = ", ".join(f"`{path}`" for path in case.allowed_writes)
    shown = "\n\n".join(f"FILE: {path}\n```python\n{text}```" if path.endswith(".py")
                        else f"FILE: {path}\n```\n{text}```" for path, text in sorted(case.fixture.items()))
    return (
        f"{entry['statement']}\n\n"
        f"The repository:\n\n{shown}\n\n"
        "Rules:\n"
        "- Use only the Python 3.12 standard library; no network, no files, no printing.\n"
        f"- You may change only {allowed}. Do not change the tests.\n"
        f"- The public tests run with `{' '.join(case.manifest['public']['command'])}`; "
        "hidden tests check further inputs of the same behaviour.\n\n"
        "Answer format: for every file you change, write a line `FILE: <path>` followed by the complete "
        "new content of that file in one fenced code block. Nothing else in your reply is read."
    )


def _task(entry: dict[str, Any]) -> AssessmentTask:
    case = coding_case(entry["case"])
    if entry["dimension"] not in DIMENSIONS:
        raise ValueError(f"unknown coding dimension {entry['dimension']!r}")
    item = {"dimension": entry["dimension"]}
    if "defect" in entry:
        item["defect"] = entry["defect"]
    return AssessmentTask.create(
        task_id=entry["case"], task_version="1.0.0", dimension="capability_quality",
        inputs={"prompt": prompt(entry, case)},
        assets={"coding_item": item, "primary_role": "CAPABILITY", "sandbox_case": case.case_id,
                "oracle_identity": oracle_identity(case), "allowed_writes": list(case.allowed_writes),
                "extraction_rule": RULE},
        expected={"oracle": "sandbox_hidden_" + case.manifest["hidden"]["kind"]},
    )


def coding_tasks() -> tuple[AssessmentTask, ...]:
    """The pool in run order."""
    return tuple(_task(entry) for entry in frozen_pool())
