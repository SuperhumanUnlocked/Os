"""The CALIBRATION block selector (BL-158 AP-2, WO-2-A): which stages one block run executes.

AP-2 runs the calibration pilot block-wise: one operator command per block of
stages, an operator safety stop between blocks. A selection is a run
condition, never identity: the plan, its stage list and every task identity
stay as they are; the run records what it selected in its snapshot's
`run_conditions` (`stages_selected`, `stages_skipped`) and its summary restates
them.

Rules (`select_stages`):
- only in `RunnerMode.CALIBRATION`; NORMAL is refused (`STAGES_REQUIRE_CALIBRATION`);
- PRETEST runs first in every block, named or not;
- the named stages run in the plan's canonical order (`method_v2.STAGE_NAMES`),
  whatever order they were named in;
- an unknown, repeated or empty selection is refused before anything runs;
- no selection (`None`) is every stage: no selection conditions are recorded,
  so a full run's snapshot is unchanged.

A partial scope marks what it did not run as `NOT_SELECTED`, never as NOT_RUN,
failed or empty (`mark_not_selected`): the vector of a skipped stage becomes
`{schema, stage, status: NOT_SELECTED}`, the RF2 `faithfulness` vector names
its skipped sources in `sources_not_selected`, and a skipped governance stage
gives the role class reason `NOT_SELECTED`.

**Task selection (BL-158 AP-4, WO-4-B, PL ruling DP28).** `select_tasks` picks
items instead of stages: the stages are derived from the named tasks (PRETEST
first, whole, always), and inside a selected stage only the named items run.
The run conditions gain `tasks_selected` (canonical order) and `tasks_skipped`
(the other items of the selected stages); a skipped item's vector entry reads
`NOT_SELECTED` (`mark_tasks_not_selected`), and a partly selected governance
stage gives the role class reason `NOT_SELECTED`. `--stages` and `--tasks`
exclude each other; a repeat is a separate scope, never a second row.

**Calibration overrides (DP28).** A typed allowlist (`OVERRIDES`):
`reasoning_effort` (xhigh | medium | low) and `preserve_thinking` (bool) reach
the request as `chat_template_kwargs`, `max_tokens` (int) as the request's
completion budget, which must leave the plan's largest fixed prompt room under
the Subject's `max_model_len` (`opbind.prompt_budget`, the opbind fit rule).
They apply to the selected items only; PRETEST and the Cost Probe run the bound
Subject's sampling. Recorded verbatim in `run_conditions.overrides`; such a run
carries the marker `CALIBRATION_OVERRIDE` (`provenance_snapshot.run_markers`) and is
never qualification, role or handoff truth. Selections and overrides run only in CALIBRATION, refused typed
in NORMAL; none of them moves the plan, a task identity or the Subject.
"""
from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable, Mapping

from .contracts import ContractError

NOT_SELECTED = "NOT_SELECTED"
PRETEST_STAGE = "pretest"
#: The run conditions a block run adds; present together or not at all.
SELECTION_CONDITIONS = ("stages_selected", "stages_skipped")
#: The run conditions a task selection adds beside the stage pair (WO-4-B); together or not at all.
TASK_CONDITIONS = ("tasks_selected", "tasks_skipped")
#: The run condition calibration overrides add (WO-4-B).
OVERRIDE_CONDITIONS = ("overrides",)
#: The typed allowlist of calibration overrides (DP28): name -> admissible values (None: an int).
OVERRIDES = {"reasoning_effort": ("xhigh", "medium", "low"), "preserve_thinking": (True, False),
             "max_tokens": None}


class StageSelectionRefusal(StrEnum):
    STAGES_REQUIRE_CALIBRATION = "STAGES_REQUIRE_CALIBRATION"
    UNKNOWN_STAGE = "UNKNOWN_STAGE"
    REPEATED_STAGE = "REPEATED_STAGE"
    EMPTY_SELECTION = "EMPTY_SELECTION"
    # WO-4-B: the task selector and the calibration overrides.
    TASKS_REQUIRE_CALIBRATION = "TASKS_REQUIRE_CALIBRATION"
    UNKNOWN_TASK = "UNKNOWN_TASK"
    REPEATED_TASK = "REPEATED_TASK"
    PRETEST_NOT_SELECTABLE = "PRETEST_NOT_SELECTABLE"
    STAGES_AND_TASKS = "STAGES_AND_TASKS"
    OVERRIDES_REQUIRE_CALIBRATION = "OVERRIDES_REQUIRE_CALIBRATION"
    INVALID_OVERRIDE = "INVALID_OVERRIDE"
    MAX_TOKENS_DO_NOT_FIT = "MAX_TOKENS_DO_NOT_FIT"


class StageSelectionError(ContractError):
    """A refused selection; `refusal` names why. Raised before anything runs."""

    def __init__(self, refusal: StageSelectionRefusal, detail: str) -> None:
        super().__init__(f"{refusal.value}: {detail}")
        self.refusal = refusal


def stage_names() -> tuple[str, ...]:
    from .method_v2 import STAGE_NAMES

    return STAGE_NAMES


def parse_stage_list(text: str) -> list[str]:
    """`a,b , c` -> `["a", "b", "c"]`; an empty item stays and is refused as unknown."""
    return [] if not text.strip() else [item.strip() for item in text.split(",")]


def select_stages(names: Iterable[str] | None, *, runner_mode: str) -> tuple[str, ...] | None:
    """The stages one block runs, PRETEST first, in canonical order; `None` = every stage."""
    from .method_v2 import RunnerMode

    if names is None:
        return None
    names = list(names)
    if runner_mode != RunnerMode.CALIBRATION:
        raise StageSelectionError(StageSelectionRefusal.STAGES_REQUIRE_CALIBRATION,
                                  f"a stage selection runs only with runner mode CALIBRATION, not {runner_mode}")
    if not names:
        raise StageSelectionError(StageSelectionRefusal.EMPTY_SELECTION, "name at least one stage")
    known = stage_names()
    unknown = [name for name in names if name not in known]
    if unknown:
        raise StageSelectionError(StageSelectionRefusal.UNKNOWN_STAGE,
                                  f"{unknown} are not stages of the plan; stages: {list(known)}")
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise StageSelectionError(StageSelectionRefusal.REPEATED_STAGE, f"{repeated} named more than once")
    chosen = {*names, PRETEST_STAGE}
    return tuple(name for name in known if name in chosen)


def selection_conditions(selected: Iterable[str]) -> dict[str, list[str]]:
    """The two run conditions of a block run: what it runs and what it skips, both in canonical order."""
    selected = list(selected)
    return {"stages_selected": selected, "stages_skipped": [name for name in stage_names() if name not in selected]}


def check_selection(supplied: Mapping[str, Any], *, runner_mode: str) -> dict[str, list[str]]:
    """The checked selection conditions of a snapshot: a canonical-order partition of the plan's stages."""
    selected, skipped = supplied["stages_selected"], supplied["stages_skipped"]
    if not all(isinstance(value, list) and all(isinstance(name, str) for name in value)
               for value in (selected, skipped)):
        raise ContractError("stages_selected and stages_skipped must be lists of stage names")
    if select_stages(selected, runner_mode=runner_mode) != tuple(selected):
        raise ContractError(f"stages_selected {selected} is not a canonical selection with {PRETEST_STAGE} first")
    if skipped != selection_conditions(selected)["stages_skipped"]:
        raise ContractError(f"stages_skipped {skipped} is not the rest of the plan's stages")
    return {"stages_selected": list(selected), "stages_skipped": list(skipped)}


def parse_task_list(text: str) -> list[str]:
    """`a,b` or `@FILE` (ids separated by commas or lines, `#` starts a comment) -> the ids.

    An empty item stays and is refused as unknown; an unreadable file raises `OSError`.
    """
    if text.startswith("@"):
        lines = [line.split("#", 1)[0] for line in Path(text[1:]).read_text(encoding="utf-8").splitlines()]
        return [item.strip() for line in lines for item in line.split(",") if item.strip()]
    return parse_stage_list(text)


def select_tasks(ids: Iterable[str] | None, *, runner_mode: str, catalog: Iterable[tuple[str, str]],
                 stages: Iterable[str] | None = None) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """The stages and tasks one item selection runs, both in canonical order; `None` = no selection.

    `catalog` is every `(stage, task_id)` of the plan in run order (`method_v2_runner.task_catalog`).
    The stages are PRETEST plus each stage holding a named task; PRETEST runs whole and is never named.
    """
    from .method_v2 import RunnerMode

    if ids is None:
        return None
    ids = list(ids)
    if stages is not None:
        raise StageSelectionError(StageSelectionRefusal.STAGES_AND_TASKS,
                                  "--stages and --tasks exclude each other; the tasks name their stages")
    if runner_mode != RunnerMode.CALIBRATION:
        raise StageSelectionError(StageSelectionRefusal.TASKS_REQUIRE_CALIBRATION,
                                  f"a task selection runs only with runner mode CALIBRATION, not {runner_mode}")
    if not ids:
        raise StageSelectionError(StageSelectionRefusal.EMPTY_SELECTION, "name at least one task")
    catalog = list(catalog)
    stage_of = dict((task, stage) for stage, task in catalog)
    unknown = [task for task in ids if task not in stage_of]
    if unknown:
        raise StageSelectionError(StageSelectionRefusal.UNKNOWN_TASK, f"{unknown} are not task ids of the plan")
    pretest = [task for task in ids if stage_of[task] == PRETEST_STAGE]
    if pretest:
        raise StageSelectionError(StageSelectionRefusal.PRETEST_NOT_SELECTABLE,
                                  f"{pretest} are PRETEST checks; PRETEST always runs first, whole")
    repeated = sorted({task for task in ids if ids.count(task) > 1})
    if repeated:
        raise StageSelectionError(StageSelectionRefusal.REPEATED_TASK,
                                  f"{repeated} named more than once; a repeat is a separate scope")
    chosen = set(ids)
    stages_chosen = {PRETEST_STAGE, *(stage_of[task] for task in chosen)}
    return (tuple(name for name in stage_names() if name in stages_chosen),
            tuple(task for _stage, task in catalog if task in chosen))


def task_conditions(stages: Iterable[str], tasks: Iterable[str],
                    catalog: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    """The task pair: what runs, and the other items of the selected non-PRETEST stages."""
    stages, tasks = set(stages), list(tasks)
    return {"tasks_selected": tasks,
            "tasks_skipped": [task for stage, task in catalog
                              if stage in stages and stage != PRETEST_STAGE and task not in tasks]}


def check_task_selection(supplied: Mapping[str, Any], *, runner_mode: str) -> dict[str, list[str]]:
    """The checked task conditions of a snapshot: two disjoint id lists, CALIBRATION, with a stage pair."""
    from .method_v2 import RunnerMode

    selected, skipped = supplied["tasks_selected"], supplied["tasks_skipped"]
    if not all(isinstance(value, list) and all(isinstance(task, str) and task for task in value)
               for value in (selected, skipped)) or not selected:
        raise ContractError("tasks_selected and tasks_skipped must be lists of task ids, tasks_selected not empty")
    if set(selected) & set(skipped) or len(set(selected)) != len(selected) or len(set(skipped)) != len(skipped):
        raise ContractError("tasks_selected and tasks_skipped must be disjoint and free of repeats")
    if runner_mode != RunnerMode.CALIBRATION or "stages_selected" not in supplied:
        raise ContractError("a task selection needs runner mode CALIBRATION and its stage selection")
    return {"tasks_selected": list(selected), "tasks_skipped": list(skipped)}


def check_overrides(supplied: Any, *, runner_mode: str) -> dict[str, Any]:
    """The checked calibration overrides: a non-empty subset of the allowlist, CALIBRATION only."""
    from .method_v2 import RunnerMode

    if runner_mode != RunnerMode.CALIBRATION:
        raise StageSelectionError(StageSelectionRefusal.OVERRIDES_REQUIRE_CALIBRATION,
                                  f"calibration overrides run only with runner mode CALIBRATION, not {runner_mode}")
    if not isinstance(supplied, Mapping) or not supplied or set(supplied) - set(OVERRIDES):
        raise StageSelectionError(StageSelectionRefusal.INVALID_OVERRIDE,
                                  f"overrides must be a non-empty subset of {list(OVERRIDES)}: {supplied!r}")
    for name, value in supplied.items():
        allowed = OVERRIDES[name]
        valid = (type(value) is int and value > 0) if allowed is None else (
            type(value) is type(allowed[0]) and value in allowed)
        if not valid:
            raise StageSelectionError(StageSelectionRefusal.INVALID_OVERRIDE,
                                      f"{name}={value!r}; admissible: {'a positive integer' if allowed is None else list(allowed)}")
    return {name: supplied[name] for name in OVERRIDES if name in supplied}


def select_overrides(supplied: Mapping[str, Any] | None, *, runner_mode: str,
                     max_model_len: Any) -> dict[str, Any] | None:
    """The overrides one run applies, checked and fitted; `None` (or nothing given) = none.

    `max_model_len` is the Subject's declared one (the preflight binds it to the served value).
    A `max_tokens` must leave room under it for the plan's largest fixed prompt.
    """
    supplied = {name: value for name, value in (supplied or {}).items() if value is not None}
    if not supplied:
        return None
    overrides = check_overrides(supplied, runner_mode=runner_mode)
    if "max_tokens" in overrides:
        from .method_v2 import METHOD_V2_CONTEXT_TARGET_TOKENS
        from .opbind import prompt_budget

        if type(max_model_len) is not int or max_model_len <= 0:
            raise StageSelectionError(StageSelectionRefusal.MAX_TOKENS_DO_NOT_FIT,
                                      "the Subject declares no max_model_len, so max_tokens cannot be fitted")
        budget = prompt_budget(overrides["max_tokens"], max_model_len=max_model_len)
        if budget < METHOD_V2_CONTEXT_TARGET_TOKENS:
            raise StageSelectionError(
                StageSelectionRefusal.MAX_TOKENS_DO_NOT_FIT,
                f"max_tokens {overrides['max_tokens']} leaves a prompt budget of {budget} under max_model_len "
                f"{max_model_len}, less than the plan's {METHOD_V2_CONTEXT_TARGET_TOKENS}-token required context")
    return overrides


def mark_tasks_not_selected(vectors: dict[str, Any], identities: Iterable[str]) -> None:
    """In place: every vector entry of an item the selection skipped reads NOT_SELECTED, not NOT_RUN."""
    identities = set(identities)

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("task_identity") in identities and value.get("reason") == "NOT_RUN":
                value["outcome"] = value["reason"] = NOT_SELECTED
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    if identities:
        walk(vectors)


def not_selected_vector(stage: str, vector: Mapping[str, Any]) -> dict[str, Any]:
    return {"schema": vector.get("schema"), "stage": stage, "status": NOT_SELECTED}


def annotate_faithfulness(vector: dict[str, Any], skipped: Iterable[str]) -> dict[str, Any]:
    """RF2 reads rows, so a skipped source stage has no entries: name it instead of leaving them silent."""
    from .instruments.reliability.faithfulness import SOURCES

    missing = [source for source in SOURCES if source in set(skipped)]
    if missing:
        vector["sources_not_selected"] = missing
    return vector


def mark_not_selected(vectors: dict[str, Any], skipped: Iterable[str]) -> None:
    """In place: each skipped stage's vector reads NOT_SELECTED; RF2 names its skipped sources."""
    skipped = list(skipped)
    for name in skipped:
        if isinstance(vectors.get(name), Mapping):
            vectors[name] = not_selected_vector(name, vectors[name])
    if isinstance(vectors.get("faithfulness"), dict):
        annotate_faithfulness(vectors["faithfulness"], skipped)
