"""The D12 Reasoning candidate pool, built from the frozen cases (WO-1-F2).

Tasks are built from `cases.json` -- the generator's frozen output -- so task
identities bind the cases, never the generator code. One case = one task = one
observation row: a direct prompt, no Gepetto tools, one plain generation. The
pool is a candidate pool, not a run depth (D16): every case runs; pruning is
an AP-2 output.

`JUDGED` is the Judge-overlay subset (concept D11/D12, calibration cost): those
tasks declare `judge_rubric = reasoning_quality@v1`, so the judge pass
(`judge --scope` / `qualify --judge`) judges exactly them. The deterministic
outcome stays the row outcome; the verdict is an overlay.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask

CASES_PATH = Path(__file__).with_name("cases.json")
RUBRIC_REF = "reasoning_quality@v1"
#: One R1 case per difficulty tier plus the two distractor/trap perturbations: six judged rows.
JUDGED = frozenset({"r1-3x3-a", "r1-4x3-a", "r1-4x4-a", "r1-5x4-a",
                    "r2-ordering-distractor-perturbed", "r2-clock-trap-perturbed"})
_META = ("kind", "difficulty", "houses", "attributes", "clues", "pair", "family", "member", "perturbation", "seed")


def frozen_cases() -> list[dict[str, Any]]:
    """The repo-owned fixture, as written by `generator.generate_cases()`."""
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != "reasoning-cases-v1":
        raise ValueError("reasoning cases fixture has an unknown schema")
    return data["cases"]


def _task(case: dict[str, Any]) -> AssessmentTask:
    assets: dict[str, Any] = {"reasoning_item": {key: case[key] for key in _META if key in case},
                              "primary_role": "CAPABILITY"}
    if case["case"] in JUDGED:
        assets["judge_rubric"] = RUBRIC_REF
    return AssessmentTask.create(
        task_id=case["case"], task_version="1.0.0", dimension="capability_quality",
        inputs={"prompt": case["prompt"]}, assets=assets,
        expected={"answer": case["answer"], "answer_kind": case["answer_kind"]},
    )


def reasoning_tasks() -> tuple[AssessmentTask, ...]:
    """The pool in run order: the R1 ladder, then each R2 pair (base, perturbed)."""
    return tuple(_task(case) for case in frozen_cases())
