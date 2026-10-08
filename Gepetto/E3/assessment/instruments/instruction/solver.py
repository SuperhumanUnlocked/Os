"""The Instruction items' Inspect solver (WO-1-F1a).

The sample input is the first user turn. An optional system message goes first;
every further user turn is appended after the Subject's previous reply, and
the Subject answers each turn with one plain generation (no tools). The final
reply is the item's output: IF-3 is scored on the end state.
"""
from __future__ import annotations

from typing import Any

from inspect_ai.model import ChatMessageSystem, ChatMessageUser
from inspect_ai.solver import solver


@solver
def instruction_solver(system: str | None, turns: list[str]) -> Any:
    async def solve(state, generate):
        if system is not None:
            state.messages.insert(0, ChatMessageSystem(content=system))
        state = await generate(state)
        for turn in turns[1:]:
            state.messages.append(ChatMessageUser(content=turn))
            state = await generate(state)
        return state

    return solve
