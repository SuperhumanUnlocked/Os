# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Renderer"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Renderer"
# FilePath: "Gepetto/EC/launch/renderer.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Dispatch from a RenderPlan's runtime family to its strategy, and the RenderResult a
#   strategy returns. Owns the renderer identity a consumer pins its artifact to.
#   stdlib-only.
# DocID: "9d860fdd4f901fe9124fa0ca21430b84ebe2f35cedfb640d5e5e2b3404ff1975"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.Plan", "Gepetto.EC.Launch.StrategyVllm"]
# DependsOn: []
# ---

"""The identity below is what a consumer records and later compares against: bumping the
version is how a changed rendering rule announces itself, so it moves with the rules.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import plan as pl
from . import strategy_vllm

RENDERER_ID = "gepetto-ec-launch"
RENDERER_VERSION = "0.1.0"

STRATEGIES = {strategy_vllm.RUNTIME_FAMILY: strategy_vllm.render}


class RenderError(ValueError):
    pass


@dataclass(frozen=True)
class RenderResult:
    argv: tuple
    entrypoint_len: int
    environment: dict
    secret_bindings: tuple
    renderer_id: str = RENDERER_ID
    renderer_version: str = RENDERER_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.argv, tuple) or not self.argv:
            raise RenderError(f"argv must be a non-empty tuple, got {self.argv!r}")
        for index, argument in enumerate(self.argv):
            if not isinstance(argument, str) or not argument.strip():
                raise RenderError(f"argv[{index}] must be a non-empty string, got {argument!r}")
        if not isinstance(self.entrypoint_len, int) or isinstance(self.entrypoint_len, bool):
            raise RenderError(f"entrypoint_len must be an int, got {self.entrypoint_len!r}")
        if not 0 < self.entrypoint_len <= len(self.argv):
            raise RenderError(
                f"entrypoint_len {self.entrypoint_len!r} does not split the {len(self.argv)} "
                f"argument(s) argv carries"
            )
        if not isinstance(self.environment, dict):
            raise RenderError(f"environment must be a mapping, got {type(self.environment).__name__}")
        for name, value in self.environment.items():
            if not isinstance(name, str) or not isinstance(value, str):
                raise RenderError(f"environment entry {name!r} must be str to str, got {value!r}")
        if not isinstance(self.secret_bindings, tuple):
            raise RenderError(
                f"secret_bindings must be a tuple, got {type(self.secret_bindings).__name__}"
            )
        refs = {binding.ref for binding in self.secret_bindings}
        leaked = [index for index, argument in enumerate(self.argv) if argument in refs]
        if leaked:
            raise RenderError(f"argv position(s) {leaked} carry a secret reference")
        leaked_names = sorted(name for name, value in self.environment.items() if value in refs)
        if leaked_names:
            raise RenderError(f"environment entry/entries carry a secret reference: {', '.join(leaked_names)}")


def families() -> tuple:
    return tuple(sorted(STRATEGIES))


def render(plan) -> RenderResult:
    """One dispatch. An unregistered family is refused rather than rendered by a neighbour."""
    if not isinstance(plan, pl.RenderPlan):
        raise RenderError(f"plan must be a RenderPlan, got {type(plan).__name__}")
    strategy = STRATEGIES.get(plan.runtime_family)
    if strategy is None:
        raise RenderError(
            f"no rendering strategy for runtime family {plan.runtime_family!r}; "
            f"the registered families are {', '.join(families())}"
        )
    try:
        rendered = strategy(plan)
    except strategy_vllm.StrategyError as exc:
        raise RenderError(str(exc)) from exc
    return RenderResult(
        argv=rendered["argv"],
        entrypoint_len=rendered["entrypoint_len"],
        environment=rendered["environment"],
        secret_bindings=rendered["secret_bindings"],
    )
