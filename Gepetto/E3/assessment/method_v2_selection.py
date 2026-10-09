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
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any, Iterable, Mapping

from .contracts import ContractError

NOT_SELECTED = "NOT_SELECTED"
PRETEST_STAGE = "pretest"
#: The run conditions a block run adds; present together or not at all.
SELECTION_CONDITIONS = ("stages_selected", "stages_skipped")


class StageSelectionRefusal(StrEnum):
    STAGES_REQUIRE_CALIBRATION = "STAGES_REQUIRE_CALIBRATION"
    UNKNOWN_STAGE = "UNKNOWN_STAGE"
    REPEATED_STAGE = "REPEATED_STAGE"
    EMPTY_SELECTION = "EMPTY_SELECTION"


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
