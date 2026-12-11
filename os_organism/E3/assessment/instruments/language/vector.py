"""The `language-sensitivity` vector of a Method-v2 summary (BL-158 WO-5-A, concept D20).

`summary["vectors"]["language-sensitivity"]` = `{schema, stage, rule, pairs}`, one
entry per pair in run order: `pair`, `instrument`, `source`, `languages` (EN and
DE, each with `task_identity`, `outcome` (PASS / FAIL / UNAVAILABLE; a row never
reached reads `reason = NOT_RUN`), `row_outcome`, `reason`, `failure_origin`, the
D9 `attribution` and the row's cost: `input_tokens`, `output_tokens`,
`reasoning_tokens`, `tokens_per_second`, `throughput_kind`, `ttft_seconds`,
`wall_seconds`, `wall_ms`) and `delta`: whether the outcomes differ, and the DE/EN
ratios of output tokens and wall. `observation` is `LANGUAGE_SENSITIVITY_DELTA`
when both rows have a verdict and the verdicts differ. The cost ratios are
recorded, never judged: a cost threshold is not frozen (AP-5). No scalar.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

VECTOR_SCHEMA = "language-sensitivity-vector-v1"
STAGE = "language-sensitivity"
RULE = ("d20-paired-en-de-v1: one oracle per pair; LANGUAGE_SENSITIVITY_DELTA when the EN and DE "
        "verdicts differ; token and wall ratios recorded, not judged")
LANGUAGE_SENSITIVITY_DELTA = "LANGUAGE_SENSITIVITY_DELTA"
_VECTOR_OUTCOMES = {"PASS": "PASS", "FAIL": "FAIL"}


def _side(task: Any, row: Mapping[str, Any] | None) -> dict[str, Any]:
    entry: dict[str, Any] = {"case": task.task_id, "task_identity": task.task_identity}
    if row is None:
        return entry | {"outcome": "UNAVAILABLE", "row_outcome": None, "reason": "NOT_RUN", "failure_origin": None,
                        "attribution": None, "input_tokens": None, "output_tokens": None, "reasoning_tokens": None,
                        "tokens_per_second": None, "throughput_kind": None, "ttft_seconds": None,
                        "wall_seconds": None, "wall_ms": None}
    metrics = row.get("metrics") or {}
    evaluation = row.get("evaluation")
    origin = evaluation.get("failure_origin") if isinstance(evaluation, Mapping) else None
    return entry | {
        "outcome": _VECTOR_OUTCOMES.get(row["outcome"], "UNAVAILABLE"), "row_outcome": row["outcome"],
        "reason": row.get("termination"),
        "failure_origin": origin if origin is not None else row.get("failure_origin"),
        "attribution": (row.get("attribution") or {}).get("attribution"),
        "input_tokens": metrics.get("input_tokens"), "output_tokens": metrics.get("output_tokens"),
        "reasoning_tokens": metrics.get("reasoning_tokens"),
        "tokens_per_second": metrics.get("throughput_tokens_per_second"),
        "throughput_kind": metrics.get("throughput_kind"), "ttft_seconds": metrics.get("ttft_seconds"),
        "wall_seconds": metrics.get("wall_seconds"), "wall_ms": row.get("observed_wall_ms")}


def _ratio(de: Any, en: Any) -> float | None:
    if type(de) not in (int, float) or type(en) not in (int, float) or en <= 0:
        return None
    return round(de / en, 3)


def language_vector(tasks: Iterable[Any], rows: Iterable[Mapping[str, Any]], *, stage: str = STAGE) -> dict[str, Any]:
    by_identity = {row["task_identity"]: row for row in rows if row.get("instrument") == stage}
    pairs: dict[str, dict[str, Any]] = {}
    for task in tasks:
        item = task.assets["language_item"]
        pair = pairs.setdefault(item["pair"], {"pair": item["pair"], "instrument": item["instrument"],
                                               "source": item["source"], "languages": {}})
        pair["languages"][item["language"]] = _side(task, by_identity.get(task.task_identity))
    for pair in pairs.values():
        en, de = pair["languages"].get("EN") or {}, pair["languages"].get("DE") or {}
        judged = en.get("outcome") in _VECTOR_OUTCOMES and de.get("outcome") in _VECTOR_OUTCOMES
        differs = en["outcome"] != de["outcome"] if judged else None
        pair["delta"] = {"outcome_differs": differs,
                         "output_tokens_ratio": _ratio(de.get("output_tokens"), en.get("output_tokens")),
                         "wall_ratio": _ratio(de.get("wall_ms"), en.get("wall_ms"))}
        pair["observation"] = LANGUAGE_SENSITIVITY_DELTA if differs else None
    return {"schema": VECTOR_SCHEMA, "stage": stage, "rule": RULE, "pairs": list(pairs.values())}
