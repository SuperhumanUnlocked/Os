"""The summary's Judge-carrying overlays: one refresh, one consistency check (BL-158 WO-1-F5).

Three vectors carry Judge overlays (`{rubric, status, ...}`, status NOT_JUDGED /
JUDGED / FAULT): `reasoning` (R1/R2 members), `coding` (the repository slice's
`patch_discipline.judge` and `architecture_fit`) and `faithfulness` (RF2's
Judge-sourced `CLAIM_SUPPORT`). All three are pure functions of the summary
rows (and, for `faithfulness`, the rows' `result.json`).

- `refresh_overlays(root, summary)`: recompute every overlay-carrying vector
  the summary holds, in place. The judge pass calls it before its one summary
  write, so a library call and the CLI leave the same summary. A stage a
  CALIBRATION block run did not select keeps its NOT_SELECTED marker, and RF2
  keeps naming its skipped sources (BL-158 WO-2-A, `method_v2_selection`).
- `overlay_disagreements(summary)`: every overlay whose status, Judge identity,
  verdict or fault disagrees with the `judge` of the row it belongs to (the
  nearest enclosing entry's `task_identity`). Publish refuses a scope with any
  (`scope_inconsistent`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, Mapping

OVERLAY_VECTORS = ("reasoning", "coding", "faithfulness")


def refresh_overlays(root: str | Path, summary: dict[str, Any]) -> bool:
    """Recompute the overlay-carrying vectors present in `summary`; True when any changed."""
    from .instruments.coding.items import coding_tasks
    from .instruments.coding.vector import coding_vector
    from .instruments.reasoning.items import reasoning_tasks
    from .instruments.reasoning.vector import reasoning_vector
    from .instruments.reliability.faithfulness import faithfulness_vector
    from .instruments.repository.items import slice_tasks
    from .method_v2_selection import mark_not_selected, mark_tasks_not_selected

    vectors = summary.get("vectors")
    if not isinstance(vectors, dict):
        return False
    rows = summary.get("instruments") or []
    skipped = summary.get("stages_skipped") or []
    # WO-4-B: the identities of the items a task selection skipped keep reading NOT_SELECTED.
    unselected = set(summary.get("tasks_skipped") or ())
    identities = [task.task_identity for task in (*reasoning_tasks(), *coding_tasks(), *slice_tasks())
                  if task.task_id in unselected]
    fresh = {"reasoning": lambda: reasoning_vector(reasoning_tasks(), rows),
             "coding": lambda: coding_vector(coding_tasks(), rows, repository=slice_tasks()),
             "faithfulness": lambda: faithfulness_vector(root, rows)}
    changed = False
    for name in OVERLAY_VECTORS:
        if name in vectors and name not in skipped:
            value = {name: fresh[name]()}
            mark_not_selected(value, skipped)
            mark_tasks_not_selected(value, identities)
            value = value[name]
            if value != vectors[name]:
                vectors[name] = value
                changed = True
    return changed


def _overlays(value: Any, owner: str | None, path: str) -> Iterator[tuple[str, str | None, Mapping[str, Any]]]:
    if isinstance(value, Mapping):
        owner = value.get("task_identity", owner) if isinstance(value.get("task_identity"), str) else owner
        if "rubric" in value and "status" in value:
            yield path, owner, value
            return
        for key, item in value.items():
            yield from _overlays(item, owner, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _overlays(item, owner, f"{path}[{index}]")


def _normal(rubric: Any) -> str | None:
    """`name@1` and `name@v1` are one rubric."""
    if not isinstance(rubric, str) or "@" not in rubric:
        return None
    name, version = rubric.rsplit("@", 1)
    return f"{name}@{version if version.startswith('v') else 'v' + version}"


def _rubric_of(judge: Mapping[str, Any]) -> str | None:
    ref = (judge.get("identity") or {}).get("judgement_ref")
    if not isinstance(ref, str) or ":" not in ref:
        return None
    name, _, version = ref.split(":", 1)[1].partition("/")
    return _normal(f"{name}@{version}")


def overlay_disagreements(summary: Mapping[str, Any]) -> list[str]:
    """Where an overlay in the summary's vectors disagrees with its row's `judge`."""
    rows = {row.get("task_identity"): row for row in summary.get("instruments") or () if isinstance(row, Mapping)}
    found = []
    for name in OVERLAY_VECTORS:
        for path, owner, overlay in _overlays((summary.get("vectors") or {}).get(name), None, name):
            row = rows.get(owner)
            judge = row.get("judge") if isinstance(row, Mapping) else None
            status = overlay.get("status")
            if not isinstance(judge, Mapping):
                if status != "NOT_JUDGED":
                    found.append(f"{path}: {status} without a row judgement")
                continue
            if _rubric_of(judge) not in (None, _normal(overlay.get("rubric"))):
                continue  # the row's one judgement belongs to another rubric
            identity = (judge.get("identity") or {}).get("judge_identity")
            fault = judge.get("fault")
            expected = ("FAULT", (fault or {}).get("code")) if isinstance(fault, Mapping) else ("JUDGED", judge.get("verdict"))
            observed = (status, overlay.get("fault") if status == "FAULT" else overlay.get("verdict"))
            if observed != expected or overlay.get("judge_identity") != identity:
                found.append(f"{path}: overlay {observed} vs row judgement {expected}")
    return found
