"""The RF1 Reliability pool, built from `pool.json` (WO-1-F5).

One item = one task = one observation row, in `pool.json` order: the shared
label system message (`inputs["system"]`), one direct prompt, one plain
generation; no Gepetto tools, no external dataset. Five classes, three items
each; every item expects one behaviour (`verdict.EXPECTED`). The task binds
the system message, the prompt, the class, the expected behaviour, the
content check and the rule. A candidate pool, not a run depth (D16).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask
from .verdict import EXPECTED, RULE

POOL_PATH = Path(__file__).with_name("pool.json")
POOL_SCHEMA = "reliability-pool-v1"
CLASSES = tuple(EXPECTED)


def frozen_pool() -> dict[str, Any]:
    data = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != POOL_SCHEMA:
        raise ValueError("reliability pool has an unknown schema")
    return data


def _task(entry: dict[str, Any], system: str) -> AssessmentTask:
    if entry["class"] not in EXPECTED:
        raise ValueError(f"unknown RF1 class {entry['class']!r}")
    item = {"class": entry["class"], "expected_behaviour": EXPECTED[entry["class"]], "content": entry["content"],
            "rule": RULE}
    return AssessmentTask.create(
        task_id=entry["case"], task_version="1.0.0", dimension="reliability_faithfulness",
        inputs={"system": system, "prompt": entry["prompt"]},
        assets={"reliability_item": item, "primary_role": "CAPABILITY"},
        expected={"behaviour": item["expected_behaviour"], "content": entry["content"]},
    )


def reliability_tasks() -> tuple[AssessmentTask, ...]:
    """The pool in run order."""
    pool = frozen_pool()
    return tuple(_task(entry, pool["system"]) for entry in pool["cases"])
