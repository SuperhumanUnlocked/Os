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

import inspect
import json
from dataclasses import replace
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


def strict_value(value):
    """The one strict serialiser of every coding hidden program (BL-158 WO-2-E, F158-46).

    A hidden program answers `{"value": strict_value(run(item))}` and the driver
    compares the printed JSON with `expected.json`. `json.loads(json.dumps(...))`
    was more lenient than the public `assertEqual` (a tuple read as a list, an int
    key as a string); this keeps every distinction `assertEqual` makes: `None`,
    `bool`, `int`, `float`, `str` and `list` are themselves; a tuple is
    `{"$tuple": [...]}`; a dict with only `str` keys is itself, any other dict
    `{"$dict": [[key, value], ...]}` sorted by the key's JSON; anything else (a
    set, a `Decimal`, an object) raises `TypeError` -- an error answer, as
    `json.dumps` gave. The program runs as `python -I -B -c <source>` and cannot
    import this module, so `coding_case` prepends this function's source to it.
    Self-contained by construction: standard library, imported inside.
    """
    import json

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [strict_value(item) for item in value]
    if isinstance(value, tuple):
        return {"$tuple": [strict_value(item) for item in value]}
    if isinstance(value, dict):
        if all(isinstance(key, str) for key in value):
            return {key: strict_value(item) for key, item in value.items()}
        pairs = [[strict_value(key), strict_value(item)] for key, item in value.items()]
        return {"$dict": sorted(pairs, key=lambda pair: json.dumps(pair[0], sort_keys=True))}
    raise TypeError(f"{type(value).__name__} has no strict JSON form")


#: What every `program`-kind hidden program runs before its own source (F158-46).
STRICT_PRELUDE = inspect.getsource(strict_value) + "\n\n"


@cache
def coding_case(case_id: str) -> SandboxCase:
    """The validated sandbox case of one pool entry (exactly its listed files).

    A `program`-kind hidden program carries the shared `strict_value` prelude
    (F158-46): the sandbox receives, and the case identity binds, the composed text.
    """
    case = load_case(CASES_DIR / case_id)
    if case.case_id != case_id:
        raise ValueError(f"case directory {case_id} holds case {case.case_id}")
    spec = case.manifest["hidden"]
    if spec["kind"] == "program":
        program = spec["program"]
        case = replace(case, hidden={**case.hidden, program: STRICT_PRELUDE + case.hidden[program]})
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
