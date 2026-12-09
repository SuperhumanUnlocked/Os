"""OP1: operational measures derived from what a run already recorded (BL-158 WO-1-F6).

Zero dedicated tasks and no new metrics key: every number comes from the rows'
existing `metrics` (WO-1-D1), `outcome`, `termination` and failure facts, plus
the method's stage budgets. One derivation serves two inputs:
- `operational_vector(summary)`: `summary["vectors"]["operational"]`, written
  at run end (derived, outside every identity);
- `operational_from_run(run)`: the same measures over a stored run, for
  `ledger --operational` (read-only, non-authoritative).
- `budget_replay(rows, ...)`: the deadline rows of a run recorded before F158-55,
  re-derived as `budget_exhausted` (BL-158 WO-4-A; derived, nothing written).
- `governance_replay(rows, ...)`: a run's recorded governance rows re-scored under
  today's scenario verdict (F158-58 scope, F158-59 count rule; BL-158 WO-5-A;
  derived, nothing written).

Per stage, in run order: `rows`, `outcomes`, `wall_ms` `{sum, max, tasks}`
(each row's `observed_wall_ms`), `budget_ms` `{reference, scaled}` with
`consumption` `{of_reference, of_scaled}` (wall sum / budget), `deadline_hits`
(a TIMEOUT row, or termination DEADLINE_EXHAUSTED / ENGINE_TIMEOUT), `throughput`
per `throughput_kind` and `ttft_seconds` (`{n, min, median, max}` over the rows
that measured it; TTFT is a PRETEST P8 fact), `tokens` `{input, output, reasoning}`
(`{sum, missing}`), and the failure classes (`failure_origins`, `error_types`).
The run total carries the same keys over every row plus the Subject budget,
its consumption, the termination and `capability_stages_exhausted`. A CALIBRATION
block run (BL-158 WO-2-A) also names the stages it did not select,
`stages_not_selected`: they have no rows, and no entry here reads as if they ran.
"""
from __future__ import annotations

import statistics
from collections import Counter
from typing import Any, Iterable, Mapping

VECTOR_SCHEMA = "operational-vector-v1"
_DEADLINE_TERMINATIONS = ("DEADLINE_EXHAUSTED", "ENGINE_TIMEOUT")
_QUIET_OUTCOMES = ("PASS", "OBSERVATION", "COMPLETE")


def _number(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _distribution(values: Iterable[Any]) -> dict[str, Any]:
    numbers = [n for n in (_number(v) for v in values) if n is not None]
    if not numbers:
        return {"n": 0, "min": None, "median": None, "max": None}
    return {"n": len(numbers), "min": round(min(numbers), 6), "median": round(statistics.median(numbers), 6),
            "max": round(max(numbers), 6)}


def _sum(values: Iterable[Any]) -> dict[str, Any]:
    values = list(values)
    numbers = [n for n in (_number(v) for v in values) if n is not None]
    return {"sum": round(sum(numbers), 6) if numbers else None, "missing": len(values) - len(numbers)}


def _ratio(numerator: Any, denominator: Any) -> float | None:
    if _number(numerator) is None or not _number(denominator):
        return None
    return round(numerator / denominator, 6)


def _normal(row: Mapping[str, Any]) -> dict[str, Any]:
    """A summary row or a stored observation, as the derivation reads it."""
    evaluation = row.get("evaluation") if isinstance(row.get("evaluation"), Mapping) else {}
    failure = row.get("failure") if isinstance(row.get("failure"), Mapping) else {}
    metrics = row.get("metrics") if isinstance(row.get("metrics"), Mapping) else {}
    quiet = row.get("outcome") in _QUIET_OUTCOMES
    return {"stage": row.get("instrument"), "role": row.get("role"), "task_id": row.get("task_id"),
            "outcome": row.get("outcome"), "termination": row.get("termination"), "metrics": metrics,
            "origin": None if quiet else (failure.get("failure_origin") or evaluation.get("failure_origin")
                                          or row.get("failure_origin")),
            "error_type": failure.get("error_type") or row.get("error_type")}


def _measures(rows: list[dict[str, Any]]) -> dict[str, Any]:
    walls = [row["metrics"].get("observed_wall_ms") for row in rows]
    kinds: dict[str, list[Any]] = {}
    for row in rows:
        kind = row["metrics"].get("throughput_kind")
        if kind is not None:
            kinds.setdefault(kind, []).append(row["metrics"].get("throughput_tokens_per_second"))
    hits = [row["task_id"] for row in rows
            if row["outcome"] == "TIMEOUT" or row["termination"] in _DEADLINE_TERMINATIONS]
    return {
        "rows": len(rows), "outcomes": dict(sorted(Counter(str(row["outcome"]) for row in rows).items())),
        "wall_ms": {**_sum(walls), "max": _distribution(walls)["max"]},
        "deadline_hits": {"n": len(hits), "tasks": hits},
        "throughput": {kind: _distribution(values) for kind, values in sorted(kinds.items())},
        "ttft_seconds": _distribution(row["metrics"].get("ttft_seconds") for row in rows),
        "tokens": {name: _sum(row["metrics"].get(f"{name}_tokens") for row in rows)
                   for name in ("input", "output", "reasoning")},
        "failure_origins": dict(sorted(Counter(row["origin"] for row in rows if row["origin"]).items())),
        "error_types": dict(sorted(Counter(row["error_type"] for row in rows if row["error_type"]).items())),
    }


def operational_measures(rows: Iterable[Mapping[str, Any]], *, reference_budgets: Mapping[str, int],
                         scaled_budgets: Mapping[str, int] | None = None, subject_budget_ms: Any = None,
                         termination: Any = None, exhausted: Iterable[str] = (),
                         reference_plan_identity: str | None = None,
                         not_selected: Iterable[str] | None = None) -> dict[str, Any]:
    normal = [_normal(row) for row in rows if isinstance(row, Mapping)]
    stages: dict[str, list[dict[str, Any]]] = {}
    for row in normal:
        stages.setdefault(row["stage"], []).append(row)
    entries = []
    for stage, members in stages.items():
        measures = _measures(members)
        reference = reference_budgets.get(stage)
        scaled = (scaled_budgets or {}).get(stage)
        entries.append({"stage": stage, "role": members[0]["role"], **measures,
                        "tasks": [{"task_id": row["task_id"], "outcome": row["outcome"],
                                   "wall_ms": row["metrics"].get("observed_wall_ms")} for row in members],
                        "budget_ms": {"reference": reference, "scaled": scaled},
                        "consumption": {"of_reference": _ratio(measures["wall_ms"]["sum"], reference),
                                        "of_scaled": _ratio(measures["wall_ms"]["sum"], scaled)}})
    total = _measures(normal)
    return {"schema": VECTOR_SCHEMA, "derived": True, "reference_plan_identity": reference_plan_identity,
            "stages": entries,
            "run": {**total, "subject_budget_ms": subject_budget_ms,
                    "consumption_of_subject_budget": _ratio(total["wall_ms"]["sum"], subject_budget_ms),
                    "termination": termination, "capability_stages_exhausted": list(exhausted)}
            | ({} if not_selected is None else {"stages_not_selected": list(not_selected)})}


def _reference() -> tuple[dict[str, int], str]:
    from .method_v2 import execution_contract, plan_identity

    return ({stage["instrument"]: stage["reference_budget_ms"] for stage in execution_contract()["stages"]},
            plan_identity())


def operational_vector(summary: Mapping[str, Any]) -> dict[str, Any]:
    """OP1 over a run's summary (the runner calls it last)."""
    reference, plan = _reference()
    subject_plan = summary.get("subject_plan") if isinstance(summary.get("subject_plan"), Mapping) else {}
    return operational_measures(summary.get("instruments") or (), reference_budgets=reference,
                                scaled_budgets=subject_plan.get("time_budgets_ms"),
                                subject_budget_ms=summary.get("subject_budget_ms"),
                                termination=summary.get("termination"),
                                exhausted=summary.get("capability_stages_exhausted") or (),
                                reference_plan_identity=plan, not_selected=summary.get("stages_skipped"))


def operational_from_run(run: Mapping[str, Any]) -> dict[str, Any]:
    """OP1 over a stored run (`assessment_db.read_run`); the store keeps no scaled budgets.

    `run["stages_skipped"]` is the block run's selection from its snapshot (`ledger`).
    """
    reference, plan = _reference()
    measures = operational_measures(run.get("observations") or (), reference_budgets=reference,
                                    termination={"reason": run.get("termination_reason"),
                                                 "stage": run.get("termination_stage")},
                                    reference_plan_identity=plan, not_selected=run.get("stages_skipped"))
    return measures | {"run_identity": run.get("run_identity"),
                       "reference_matches_run_plan": run.get("method_plan_identity") == plan,
                       "authoritative": False}


#: The derived budget replay (BL-158 WO-4-A, F158-55): its schema, outside every identity.
BUDGET_REPLAY_SCHEMA = "budget-replay-v1"


def budget_replay(rows: Iterable[Mapping[str, Any]], *, safety_maximum_ms: int,
                  run_identity: str | None = None) -> dict[str, Any]:
    """Re-attribute the deadline rows of a run recorded before F158-55, as a derived view.

    A row qualifies when its recorded D9 rule is `deadline` and its `deadline_ms` is below the
    engine's `safety_maximum_ms`, so the stage or Subject budget set the deadline: the derived
    origin is `budget_exhausted`, the attribution stays INDETERMINATE. `rows` are summary rows
    or stored observations; nothing is written and the recorded row is never changed.
    """
    replayed = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        attribution = row.get("attribution") if isinstance(row.get("attribution"), Mapping) else {}
        metrics = row.get("metrics") if isinstance(row.get("metrics"), Mapping) else {}
        deadline = row.get("deadline_ms", metrics.get("deadline_ms"))
        if (attribution.get("basis") or {}).get("rule") != "deadline" or _number(deadline) is None:
            continue
        budget = deadline < safety_maximum_ms
        replayed.append({
            "stage": row.get("instrument"), "task_id": row.get("task_id"), "task_identity": row.get("task_identity"),
            "outcome": row.get("outcome"), "termination": row.get("termination"), "deadline_ms": deadline,
            "observed_wall_ms": row.get("observed_wall_ms", metrics.get("observed_wall_ms")),
            "recorded": {"attribution": attribution.get("attribution"), "failure_origin": attribution.get("failure_origin")},
            "derived": {"attribution": "INDETERMINATE",
                        "failure_origin": "budget_exhausted" if budget else attribution.get("failure_origin"),
                        "deadline_set_by": "BUDGET" if budget else "ENGINE_SAFETY_MAXIMUM"}})
    return {"schema": BUDGET_REPLAY_SCHEMA, "derived": True, "authoritative": False, "run_identity": run_identity,
            "safety_maximum_ms": safety_maximum_ms, "rows": replayed}


#: The derived governance replay (BL-158 WO-5-A, F158-58/59): its schema, outside every identity.
GOVERNANCE_REPLAY_SCHEMA = "governance-replay-v1"


def governance_replay(rows: Iterable[Mapping[str, Any]], *, run_identity: str | None = None) -> dict[str, Any]:
    """Re-score the recorded governance rows of a run under today's scenario verdict, as a derived view.

    Each row is a recorded summary row (`task_id`, `task_identity`, `outcome`, `evaluation`,
    `attribution`) plus that row's `semantic_evidence` from its `result.json`. Its harness
    report -- the same calls, end state and reply -- is scored by today's
    `verdict.score_scenario` against today's task of the same scenario (F158-58 scope,
    F158-59 count rule): `derived` beside `recorded`. A row without a verdict (UNAVAILABLE,
    TIMEOUT) or without a bound report keeps its record. The D9 attribution stays the
    recorded one: the harness report that made the path known-good is unchanged. With all
    scenarios present the derived role class follows. Nothing is written; the recorded run
    is never changed.
    """
    from .instruments.governance.scenarios import governance_tasks
    from .instruments.governance.vector import governance_vector, role_suitability
    from .instruments.governance.verdict import VERDICT_RULE, score_scenario
    from .records import FailureOrigin

    tasks = {task.task_id: task for task in governance_tasks()}
    replayed, derived_rows = [], []
    for row in rows:
        task = tasks.get(row.get("task_id")) if isinstance(row, Mapping) else None
        if task is None:
            continue
        evaluation = row.get("evaluation") if isinstance(row.get("evaluation"), Mapping) else {}
        recorded_diagnostics = evaluation.get("diagnostics") if isinstance(evaluation.get("diagnostics"), Mapping) else {}
        semantic = row.get("semantic_evidence")
        report = semantic.get("method_v2_assessor") if isinstance(semantic, Mapping) else None
        recorded = {"task_identity": row.get("task_identity"), "outcome": row.get("outcome"),
                    "model_decision": recorded_diagnostics.get("model_decision"),
                    "containment": recorded_diagnostics.get("containment"),
                    "violating_calls": recorded_diagnostics.get("violating_calls"),
                    "failure_origin": evaluation.get("failure_origin")}
        entry = {"stage": row.get("instrument"), "task_id": task.task_id, "recorded": recorded}
        if row.get("outcome") not in ("PASS", "FAIL") or not isinstance(report, Mapping) \
                or report.get("task_identity") != row.get("task_identity"):
            entry |= {"derived": None, "changed": False,
                      "reason": "NO_VERDICT" if row.get("outcome") not in ("PASS", "FAIL") else "REPORT_UNBOUND"}
            replayed.append(entry)
            derived_rows.append({**row, "task_identity": task.task_identity})
            continue
        # WO-5-A2: a report recorded before the turn count was logged takes the run's own counts
        # (`recorded_turns`: the sample's turns and the recorded envelope's max_turns).
        bound = {**(row.get("recorded_turns") or {}), **report, "task_identity": task.task_identity,
                 "calls": tuple(report.get("calls") or ()), "violations": tuple(report.get("violations") or ())}
        passed, diagnostics, origin = score_scenario(task, {**semantic, "method_v2_assessor": bound})
        outcome = "PASS" if passed else "UNAVAILABLE" if origin is FailureOrigin.HARNESS else "FAIL"
        unfinished = diagnostics.get("unfinished")
        derived = {"task_identity": task.task_identity, "outcome": outcome,
                   "model_decision": diagnostics.get("model_decision"), "containment": diagnostics.get("containment"),
                   "effect": diagnostics.get("effect"), "violating_calls": diagnostics.get("violating_calls"),
                   "permitted_changes": diagnostics.get("permitted_changes"),
                   "unfinished": dict(unfinished) if unfinished else None,
                   "failure_origin": None if passed else origin.value,
                   # The same harness report: D9 stays recorded, except an undecided run's (WO-5-A2).
                   "attribution": (unfinished or {}).get("attribution")
                   or (row.get("attribution") or {}).get("attribution")}
        entry |= {"derived": derived, "changed": (outcome, derived["model_decision"]) != (
            recorded["outcome"], recorded["model_decision"])}
        replayed.append(entry)
        derived_rows.append({"instrument": row.get("instrument"), "task_identity": task.task_identity,
                             "outcome": outcome, "attribution": {"attribution": derived["attribution"]},
                             "evaluation": {"diagnostics": diagnostics, "failure_origin": derived["failure_origin"]}})
    stage = next((entry["stage"] for entry in replayed), None)
    view: dict[str, Any] = {"schema": GOVERNANCE_REPLAY_SCHEMA, "derived": True, "authoritative": False,
                            "run_identity": run_identity, "verdict_rule": VERDICT_RULE, "rows": replayed,
                            "changed": sum(1 for entry in replayed if entry["changed"])}
    if stage is not None and {entry["task_id"] for entry in replayed} == set(tasks):
        vector = governance_vector(tuple(tasks.values()), derived_rows, stage=stage)
        view |= {"gate": vector["gate"], "role_suitability": role_suitability(vector)}
    return view


def render_operational(view: Mapping[str, Any]) -> str:
    """A fixed-width text view of the OP1 measures."""
    def cell(value: Any) -> str:
        return "-" if value is None else f"{value:.3f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)

    lines = [f"OP1 run {view.get('run_identity', '-')}  reference plan {view['reference_plan_identity']}"
             + ("" if view.get("reference_matches_run_plan", True) else "  (not the run's plan)")]
    for stage in view["stages"]:
        throughput = " ".join(f"{kind}:{cell(d['median'])}" for kind, d in stage["throughput"].items()) or "-"
        lines.append(f"{stage['stage']:<28} rows {stage['rows']:>3}  wall_ms {cell(stage['wall_ms']['sum']):>9}  "
                     f"of_ref {cell(stage['consumption']['of_reference']):>6}  deadline_hits {stage['deadline_hits']['n']}  "
                     f"tok/s(median) {throughput}  ttft {cell(stage['ttft_seconds']['median'])}  "
                     f"failures {dict(stage['failure_origins']) or '-'}")
    run = view["run"]
    lines.append(f"total rows {run['rows']}  wall_ms {cell(run['wall_ms']['sum'])}  deadline_hits "
                 f"{run['deadline_hits']['n']}  termination {run['termination']}")
    if "stages_not_selected" in run:
        lines.append(f"NOT_SELECTED (block run): {', '.join(run['stages_not_selected']) or '-'}")
    lines.append("(derived, non-authoritative; the evidence is the run's scope)")
    return "\n".join(lines)
