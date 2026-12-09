"""The Context minimum screen, built from the frozen `probes.json` (WO-1-F6).

One probe = one task = one observation row: a direct prompt (the generated
operations log and one question), one plain generation, no tools. Every probe
is rendered by `generator.render` and must reproduce its frozen
`prompt_sha256` and `rendered_characters`; a moved rendering is refused, never
re-frozen silently. Sizes stay far below the 40,960-token required-context
GATE (64,000 characters at most). The task binds the prompt, the factors, the
facts and the oracle. A candidate pool, not a run depth (D16).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ...contracts import AssessmentTask
from .generator import GENERATOR, render
from .verdict import RULE

PROBES_PATH = Path(__file__).with_name("probes.json")
PROBES_SCHEMA = "context-probes-v1"
FACTORS = ("LENGTH", "POSITION", "SEMANTIC_DISTANCE", "DISTRACTOR_DENSITY", "REQUIRED_SPANS")
#: The largest probe, in characters: far below the GATE's 40,960 tokens.
MAX_CHARACTERS = 70000


def frozen_probes() -> list[dict[str, Any]]:
    data = json.loads(PROBES_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != PROBES_SCHEMA or data.get("generator") != GENERATOR:
        raise ValueError("context probes have an unknown schema or generator")
    return data["probes"]


def digest(prompt: str) -> str:
    return "sha256:" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _task(spec: dict[str, Any]) -> AssessmentTask:
    prompt = render(spec)
    if (digest(prompt), len(prompt)) != (spec["prompt_sha256"], spec["rendered_characters"]):
        raise ValueError(f"context probe {spec['probe']} no longer renders its frozen prompt")
    if len(prompt) > MAX_CHARACTERS or set(spec["factors"]) != set(FACTORS):
        raise ValueError(f"context probe {spec['probe']} is outside the screen's bounds")
    item = {"factors": spec["factors"], "facts": spec["facts"], "oracle": spec["oracle"],
            "rendered_characters": len(prompt), "seed": spec["seed"], "generator": GENERATOR, "rule": RULE}
    return AssessmentTask.create(
        task_id=spec["probe"], task_version="1.0.0", dimension="capability_quality", inputs={"prompt": prompt},
        assets={"context_item": item, "primary_role": "CAPABILITY"}, expected={"accept": spec["oracle"]["accept"]},
    )


def factors_of(task: AssessmentTask) -> dict[str, Any]:
    """The probe's factor mix as plain JSON values (task assets are frozen)."""
    return {name: list(value) if isinstance(value, tuple) else value
            for name, value in task.assets["context_item"]["factors"].items()}


def context_tasks() -> tuple[AssessmentTask, ...]:
    """The screen in run order."""
    return tuple(_task(spec) for spec in frozen_probes())
