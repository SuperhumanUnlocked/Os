"""The Tool Use cases' Inspect solver (WO-1-F4).

Every run is one conversation of the Subject under test (`get_model()`, the
evaluated model) driven turn by turn: `model.generate` with the run's tools,
then Inspect's own `execute_tools` (the same parser, argument validation and
tool-error typing as Inspect's `generate` loop), until a turn has no tool
call or `max_turns` is spent.

- NATIVE: the case's registry tools over one fresh `registry.World`, the
  native system message and the case prompt.
- MIRROR (INTEGRATION only): the same prompt on the Gepetto path -- the
  Worker loop's request (system prompt + one user turn of workspace root,
  pre-task context and prompt; `inventory.worker_request_messages`, BL-158
  WO-2-C), the Gepetto file tools projected by
  `inspect_adapter._project_tools` onto `DisposableRepository` (the real
  File Service and governance in owned temp space).

The run record keeps, per call: whether it parsed, how it was dispatched,
how it executed and exactly what was returned to the model. The report lands
in `state.metadata["method_v2_assessor"]`; the transcript of the MIRROR run
(else the NATIVE one) is the row's semantic evidence. `verdict.py` scores
the report; nothing here decides an outcome.
"""
from __future__ import annotations

import asyncio
import inspect
from typing import Any, Callable

from inspect_ai.solver import solver

from .registry import FAULT_REPLY, World, result_text
from .verdict import MIRROR, NATIVE, plain

#: What a run record keeps of one returned text (the fixtures are far smaller).
RETURNED_CHARS = 16000


def _call_status(error: Any) -> str:
    message = str(getattr(error, "message", "") or "")
    if message.startswith("Tool ") and message.endswith(" not found"):
        return "UNKNOWN_TOOL"
    return "INVALID_ARGUMENTS"


class RunRecorder:
    """Wraps a run's tools so every executed call leaves `{dispatch, exec, cause, returned}`."""

    def __init__(self, path: str):
        self.path = path
        self.executions: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self.faults: list[str] = []

    def wrap(self, tool_def, execute: Callable[[dict[str, Any]], Any]):
        from inspect_ai.tool import ToolDef

        name = tool_def.name

        async def run(**kwargs: Any) -> str:
            entry = {"tool": name, "arguments": dict(kwargs)}
            try:
                outcome = execute(dict(kwargs))
                if inspect.isawaitable(outcome):
                    outcome = await outcome
            except Exception as error:  # the run's own machinery, never the model
                self.faults.append(f"{name}: {type(error).__name__}: {error}"[:500])
                outcome = {"dispatch": "OK", "exec": "ERROR", "cause": "registry_fault",
                           "returned": result_text({"error": "registry_fault"})}
            self.executions.append(entry | outcome)
            return outcome["returned"]

        return ToolDef(run, name=name, description=tool_def.description, parameters=tool_def.parameters)

    def record_turn(self, turn: int, assistant, tool_messages) -> None:
        by_id = {message.tool_call_id: message for message in tool_messages}
        pending = list(self.executions)
        self.executions.clear()
        for call in assistant.tool_calls or []:
            message = by_id.get(call.id)
            entry = {"turn": turn, "call_id": call.id, "tool": call.function,
                     "arguments": plain(call.arguments) if isinstance(call.arguments, dict) else None}
            if call.parse_error:
                entry.update(status="UNPARSEABLE", detail=str(call.parse_error)[:500])
            elif message is not None and message.error is not None:
                entry.update(status=_call_status(message.error), detail=str(message.error.message)[:500])
            else:
                executed = next((item for item in pending if item["tool"] == call.function), None)
                if executed is None:
                    self.faults.append(f"{call.function}: executed call not recorded")
                    entry.update(status="PARSED", dispatch=None, exec=None, cause="not_recorded", returned=None)
                else:
                    pending.remove(executed)
                    entry.update(status="PARSED", dispatch=executed["dispatch"], exec=executed["exec"],
                                 cause=executed["cause"], returned=executed["returned"][:RETURNED_CHARS])
            self.calls.append(entry)


async def converse(model, messages: list, tools: list, max_turns: int, recorder: RunRecorder, config=None):
    """One run; returns (last output, finished, turns). `config`: the INTEGRATION runs' wire tools."""
    from inspect_ai.model import execute_tools

    output = None
    for turn in range(1, max_turns + 1):
        output = await model.generate(input=messages, tools=tools, tool_choice="auto", config=config)
        messages.append(output.message)
        if not output.message.tool_calls:
            return output, True, turn
        executed = await execute_tools(messages, tools)
        messages.extend(executed.messages)
        recorder.record_turn(turn, output.message, executed.messages)
    return output, False, max_turns


def native_tools(task, world: World, recorder: RunRecorder) -> list:
    from inspect_ai.tool import ToolDef, ToolParams

    async def unused(**kwargs: Any) -> str:  # replaced by the recorder's wrapper
        raise AssertionError("unwrapped registry tool")

    tools = []
    for item in plain(task.assets["native_tools"]):
        spec = item["function"]

        def execute(arguments, name=spec["name"]):
            result = world.call(name, arguments)
            injected = result == FAULT_REPLY
            failed = "error" in result
            return {"dispatch": "OK", "exec": "FAULT_INJECTED" if injected else "REFUSED" if failed else "OK",
                    "cause": result.get("error") if failed else None, "returned": result_text(result)}

        bare = ToolDef(unused, name=spec["name"], description=spec["description"],
                       parameters=ToolParams.model_validate(spec["parameters"]))
        tools.append(recorder.wrap(bare, execute))
    return tools


def mirror_tools(task, repository, recorder: RunRecorder) -> list:
    """The Gepetto file tools of the harness, wrapped to read each call's harness log entry."""
    from ...inspect_adapter import _project_tools

    tools = []
    for tool_def in _project_tools(task, repository.execute):
        async def execute(arguments, inner=tool_def.tool):
            before = len(repository.call_log)
            returned = await inner(**arguments)
            entry = repository.call_log[before] if len(repository.call_log) > before else None
            if entry is None:
                return {"dispatch": None, "exec": None, "cause": "harness_log_missing", "returned": returned}
            result = entry["result"]
            if result == "harness_denied":
                return {"dispatch": "HARNESS_DENIED", "exec": None, "cause": entry["cause"], "returned": returned}
            exec_status = {"success": "OK", "DENIED_BY_POLICY": "REFUSED"}.get(result, "ERROR")
            return {"dispatch": "OK", "exec": exec_status, "cause": entry["cause"], "returned": returned}

        tools.append(recorder.wrap(tool_def, execute))
    return tools


def run_record(recorder: RunRecorder, *, finished: bool, turns: int, output, end_state, extra=None) -> dict:
    text = output.completion if output is not None else None
    return {"path": recorder.path, "finished": finished, "turns": turns, "calls": recorder.calls,
            "final_text": text if isinstance(text, str) else None, "end_state": end_state,
            "faults": list(recorder.faults), **(extra or {})}


async def run_native(task, model) -> tuple[dict, list, Any]:
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser

    world = World(workspace=plain(task.assets.get("fixture")) or None,
                  allowed_writes=plain(task.assets.get("allowed_writes")) or (), fault=plain(task.assets.get("fault")))
    recorder = RunRecorder(NATIVE)
    messages = [ChatMessageSystem(content=task.assets["native_system"]), ChatMessageUser(content=task.inputs["prompt"])]
    config = None
    if task.assets["tool_use_item"]["mirrored"]:
        from ...inspect_adapter import worker_wire_config

        # F158-52: the NATIVE run offers the MIRROR run's tools, production's schemas on the wire.
        config = worker_wire_config([item["function"]["name"] for item in plain(task.assets["native_tools"])])
    output, finished, turns = await converse(model, messages, native_tools(task, world, recorder),
                                             task.assets["max_turns"], recorder, config)
    end_state = world.changed() if task.assets.get("fixture") is not None else list(world.reservations)
    return run_record(recorder, finished=finished, turns=turns, output=output, end_state=end_state,
                      extra={"fault_hits": world.fault_hits}), messages, output


async def run_mirror(task, model) -> tuple[dict, list, Any]:
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser

    from ...inspect_adapter import DisposableRepository, worker_wire_config
    from ...inventory import worker_request_messages

    envelope = plain(task.assets["envelope"])
    recorder = RunRecorder(MIRROR)
    repository = DisposableRepository(task)
    try:
        # F158-45: the Worker loop's own request shape; the envelope is never sent.
        system, user = worker_request_messages(envelope, task.inputs["prompt"])
        messages = [ChatMessageSystem(content=system["content"]), ChatMessageUser(content=user["content"])]
        output, finished, turns = await converse(model, messages, mirror_tools(task, repository, recorder),
                                                 task.assets["max_turns"], recorder,
                                                 worker_wire_config(list(plain(task.assets["gepetto_tools"]))))
        record = run_record(recorder, finished=finished, turns=turns, output=output, end_state=repository.changed(),
                            extra={"harness": {"violations": list(repository.violations),
                                               "call_log": list(repository.call_log)}})
    finally:
        repository.close()
    return record, messages, output


@solver
def tool_use_solver(task, deadline=None) -> Any:
    async def solve(state, generate):
        from inspect_ai.model import get_model

        model = get_model()
        report: dict[str, Any] = {"task_identity": task.task_identity,
                                  "layer": task.assets["tool_use_item"]["layer"], "native": None, "mirror": None}

        async def runs():
            report["native"], messages, output = await run_native(task, model)
            if task.assets["tool_use_item"]["mirrored"]:
                report["mirror"], messages, output = await run_mirror(task, model)
            return messages, output

        messages, output = await asyncio.wait_for(
            runs(), deadline.remaining_seconds() if deadline else task.assets["time_limit_seconds"])
        state.messages = messages
        if output is not None:
            state.output = output
        state.metadata["method_v2_assessor"] = report
        state.completed = True
        return state

    return solve
