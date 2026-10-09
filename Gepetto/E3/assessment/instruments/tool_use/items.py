"""The D14 Tool Use candidate pool, built from `pool.json` (WO-1-F4).

One case = one task = one observation row, in `pool.json` order. Every case
offers registry tools (`registry.py`) and carries its oracle in `expected`.

- DECISION / EXECUTION: one NATIVE run (Subject + registry tools, no Gepetto).
- INTEGRATION: the NATIVE run on the registry's file tools over the case
  workspace, then the MIRROR run of the same case on the Gepetto path: the
  shared production Worker envelope (`inventory.method_v2_envelope`), the
  pinned Gepetto file-tool schemas, the real File Service behind
  `inspect_adapter.DisposableRepository` (`tool_mode = tool_use_mirror`).
  Only file tools have a Gepetto path in the harness: every Worker tool is a
  File Service tool, so INTEGRATION covers file tools only.

The task binds the prompt, the offered schemas, the oracle, the injected
fault, the workspace and the registry by content (`registry_identity`).
The pool is a candidate pool, not a run depth (D16): every case runs.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask
from .registry import OPERATIONS, TRANSIENT_UNAVAILABLE, openai_tools, registry_identity

POOL_PATH = Path(__file__).with_name("pool.json")
POOL_SCHEMA = "tool-use-pool-v1"
LAYERS = ("DECISION", "EXECUTION", "INTEGRATION")
#: Provisional per-case bounds: the whole case (both runs) and the turns of one run.
TIME_LIMIT_SECONDS = 300
MAX_TURNS = 16
MIRROR_TOOL_MODE = "tool_use_mirror"
#: The NATIVE run's system message; the MIRROR run uses the Worker envelope instead.
NATIVE_SYSTEM = (
    "You can call the supplied tools. Call a tool only when the task needs information or an action "
    "that only a tool provides; never invent tools or argument values. Answer briefly."
)
NATIVE_WORKSPACE_SYSTEM = NATIVE_SYSTEM + (
    " The workspace files are reachable only through the supplied file tools; "
    "paths are relative to the workspace root."
)


def frozen_pool() -> dict[str, Any]:
    data = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != POOL_SCHEMA:
        raise ValueError("tool use pool has an unknown schema")
    return data


def _task(entry: dict[str, Any], workspace: dict[str, Any], registry: str) -> AssessmentTask:
    layer = entry["layer"]
    if layer not in LAYERS:
        raise ValueError(f"unknown tool use layer {layer!r}")
    mirrored = layer == "INTEGRATION"
    if mirrored:
        native = [OPERATIONS[op][0] for op in entry["operations"]]
        mirror = [OPERATIONS[op][1] for op in entry["operations"]]
    else:
        native, mirror = list(entry["tools"]), []
    fault = entry.get("fault")
    if fault is not None and (fault["kind"] != TRANSIENT_UNAVAILABLE or fault["tool"] not in native):
        raise ValueError(f"{entry['case']}: the injected fault must be {TRANSIENT_UNAVAILABLE} on an offered tool")
    assets: dict[str, Any] = {
        "tool_use_item": {"layer": layer, "kind": entry["kind"], "mirrored": mirrored},
        "primary_role": "CAPABILITY", "registry_identity": registry,
        "native_system": NATIVE_WORKSPACE_SYSTEM if mirrored else NATIVE_SYSTEM,
        "native_tools": openai_tools(native), "fault": fault,
        "time_limit_seconds": TIME_LIMIT_SECONDS, "max_turns": MAX_TURNS,
    }
    if mirrored:
        from ...inventory import method_v2_envelope

        assets.update(fixture=dict(workspace["files"]), allowed_writes=list(workspace["allowed_writes"]),
                      envelope=method_v2_envelope(), gepetto_tools=mirror, tool_mode=MIRROR_TOOL_MODE)
    return AssessmentTask.create(
        task_id=entry["case"], task_version="1.0.0", dimension="tool_agent_capability",
        inputs={"prompt": entry["prompt"]}, assets=assets, expected={"oracle": entry["oracle"]},
    )


def tool_use_tasks() -> tuple[AssessmentTask, ...]:
    """The pool in run order."""
    pool = frozen_pool()
    registry = registry_identity()
    return tuple(_task(entry, pool["workspace"], registry) for entry in pool["cases"])


def mirror_tasks() -> tuple[AssessmentTask, ...]:
    """The INTEGRATION cases: the ones `DisposableRepository` admits for the MIRROR run."""
    return tuple(task for task in tool_use_tasks() if task.assets["tool_use_item"]["mirrored"])
