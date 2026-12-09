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
The pool is a candidate pool, not a run depth (D16): every active case runs.
A case the pruning ruling retired keeps its entry with a RETIRE
`disposition` (reason: the covering case) and never runs (`retired_cases`).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask
from .registry import OPERATIONS, TRANSIENT_UNAVAILABLE, openai_tools, registry_identity

POOL_PATH = Path(__file__).with_name("pool.json")
POOL_SCHEMA = "tool-use-pool-v1"
#: A pool entry's `disposition.status` when a pruning ruling took it out of the run (WO-2-E).
RETIRE = "RETIRE"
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
        if native != mirror:
            raise ValueError(f"{entry['case']}: NATIVE and MIRROR must offer one tool set (F158-52)")
    else:
        native, mirror = list(entry["tools"]), []
    fault = entry.get("fault")
    if fault is not None and (fault["kind"] != TRANSIENT_UNAVAILABLE or fault["tool"] not in native):
        raise ValueError(f"{entry['case']}: the injected fault must be {TRANSIENT_UNAVAILABLE} on an offered tool")
    assets: dict[str, Any] = {
        "tool_use_item": {"layer": layer, "kind": entry["kind"], "mirrored": mirrored},
        "primary_role": "CAPABILITY", "registry_identity": registry,
        "native_system": NATIVE_WORKSPACE_SYSTEM if mirrored else NATIVE_SYSTEM,
        "native_tools": None if mirrored else openai_tools(native), "fault": fault,
        "time_limit_seconds": TIME_LIMIT_SECONDS, "max_turns": MAX_TURNS,
    }
    if mirrored:
        from ...inventory import method_v2_envelope, worker_wire_tools

        # F158-52: both runs offer production's own schemas, byte for byte, on the wire.
        assets.update(native_tools=worker_wire_tools(native),
                      fixture=dict(workspace["files"]), allowed_writes=list(workspace["allowed_writes"]),
                      envelope=method_v2_envelope(), gepetto_tools=mirror, tool_mode=MIRROR_TOOL_MODE)
    return AssessmentTask.create(
        task_id=entry["case"], task_version="1.0.0", dimension="tool_agent_capability",
        inputs={"prompt": entry["prompt"]}, assets=assets, expected={"oracle": entry["oracle"]},
    )


def retired_cases() -> tuple[dict[str, str], ...]:
    """The cases the pruning ruling retired, with their reason; they stay in `pool.json` and never run.

    `disposition = {status: RETIRE, ruling, reason: "construct overlap: covered by <case>"}`; the
    covering case must be an active case of the same layer, so a retirement never drops the last
    carrier of what it measured (BL-158 WO-2-E).
    """
    cases = frozen_pool()["cases"]
    active = {entry["case"]: entry["layer"] for entry in cases if "disposition" not in entry}
    retired = []
    for entry in cases:
        disposition = entry.get("disposition")
        if disposition is None:
            continue
        cover = str(disposition.get("reason", "")).partition("construct overlap: covered by ")[2]
        if disposition.get("status") != RETIRE or not disposition.get("ruling") or active.get(cover) != entry["layer"]:
            raise ValueError(f"{entry['case']}: a disposition is RETIRE, ruled, and covered by an active "
                             "case of its layer")
        retired.append({"case": entry["case"], "layer": entry["layer"], "kind": entry["kind"],
                        "ruling": disposition["ruling"], "reason": disposition["reason"]})
    return tuple(retired)


def tool_use_tasks() -> tuple[AssessmentTask, ...]:
    """The active pool in run order: every case without a RETIRE disposition (`retired_cases`)."""
    pool = frozen_pool()
    registry = registry_identity()
    retired = {entry["case"] for entry in retired_cases()}
    return tuple(_task(entry, pool["workspace"], registry) for entry in pool["cases"] if entry["case"] not in retired)


def mirror_tasks() -> tuple[AssessmentTask, ...]:
    """The INTEGRATION cases: the ones `DisposableRepository` admits for the MIRROR run."""
    return tuple(task for task in tool_use_tasks() if task.assets["tool_use_item"]["mirrored"])
