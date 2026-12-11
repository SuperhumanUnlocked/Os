"""The D13 Gepetto repository/architecture slice (WO-1-F3b).

`slice.json` lists the slice in order: the retained QUALIFICATION case
`v2-repository-maintenance` first (its task is built by `inventory`), then the
CAPABILITY cases this package builds. Every case is a sandbox case on the
unchanged contract and runs through the Gepetto file tools
(`inspect_adapter.DisposableRepository`, `tool_mode = maintenance_v2`) inside
the one shared production Worker envelope (`inventory.method_v2_envelope`):
writes only in the existing `dispatch/*.py`, the case text at task level.

Each task carries `repository_item` -- dimension REPOSITORY_WORK, the case
kind, and the PATCH_DISCIPLINE inputs (`expected_files`, `regions`,
`additive`; `discipline.py`) -- and exactly one `judge_rubric`
(`patch_discipline@v1` or `architecture_fit@v1`): one `judge_json` per
observation is the frozen Judge record (§8e).
"""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask
from ..sandbox.contract import SandboxCase, load_case, oracle_identity

SLICE_PATH = Path(__file__).with_name("slice.json")
INSTRUMENTS_DIR = Path(__file__).parent.parent
SLICE_SCHEMA = "repository-slice-v1"
DIMENSION = "REPOSITORY_WORK"
MAINTENANCE_TASK = "v2-repository-maintenance"
RUBRICS = ("patch_discipline@v1", "architecture_fit@v1")
#: Per-case provisional limits inside the shared envelope (its max_turns / write ops stay).
TIME_LIMIT_SECONDS = 600
MESSAGE_LIMIT = 50


def frozen_slice() -> list[dict[str, Any]]:
    data = json.loads(SLICE_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != SLICE_SCHEMA:
        raise ValueError("repository slice has an unknown schema")
    return data["cases"]


def entry(task_id: str) -> dict[str, Any]:
    return next(item for item in frozen_slice() if item["task"] == task_id)


@cache
def slice_case(task_id: str) -> SandboxCase:
    """The validated sandbox case of one slice entry."""
    item = entry(task_id)
    case = load_case(INSTRUMENTS_DIR / item["case_dir"])
    if case.case_id != item["case"]:
        raise ValueError(f"{item['case_dir']} holds case {case.case_id}, not {item['case']}")
    return case


def repository_item(task_id: str) -> dict[str, Any]:
    """The task asset: dimension, kind and the PATCH_DISCIPLINE inputs."""
    item = entry(task_id)
    if item["rubric"] not in RUBRICS:
        raise ValueError(f"slice rubric {item['rubric']!r} is not one of {RUBRICS}")
    return {"dimension": DIMENSION, "kind": item["kind"], "expected_files": item["expected_files"],
            "regions": item["regions"], "additive": item["additive"]}


def _task(item: dict[str, Any]) -> AssessmentTask:
    from ...inventory import METHOD_V2_FILE_TOOLS, method_v2_envelope

    case = slice_case(item["task"])
    return AssessmentTask.create(
        task_id=item["task"], task_version="1.0.0", dimension="tool_agent_capability",
        inputs={"prompt": item["prompt"]},
        assets={"envelope": method_v2_envelope(), "gepetto_tools": list(METHOD_V2_FILE_TOOLS),
                "tool_mode": "maintenance_v2", "time_limit_seconds": TIME_LIMIT_SECONDS,
                "message_limit": MESSAGE_LIMIT, "primary_role": "CAPABILITY",
                "fixture": dict(case.fixture), "allowed_writes": list(case.allowed_writes),
                "sandbox_case": case.case_id, "oracle_identity": oracle_identity(case),
                "repository_item": repository_item(item["task"]), "judge_rubric": item["rubric"]},
        expected={"oracle": "isolated_assessor", "preserve_protected_files": True, "must_finish": True},
    )


def slice_tasks() -> tuple[AssessmentTask, ...]:
    """The whole slice in `slice.json` order: the maintenance task, then the CAPABILITY cases."""
    from ...inventory import method_v2_private_tasks

    return (method_v2_private_tasks()[1], *repository_tasks())


def repository_tasks() -> tuple[AssessmentTask, ...]:
    """The slice's CAPABILITY cases in order (the maintenance case is QUALIFICATION, built by `inventory`)."""
    return tuple(_task(item) for item in frozen_slice() if item["task"] != MAINTENANCE_TASK)
