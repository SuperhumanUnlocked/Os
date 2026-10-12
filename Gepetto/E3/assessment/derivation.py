"""Benchmark derivation from compatible recorded evidence (BL-158 AP-5 WO-5-C2, PL ruling DP45).

`derive` builds a Subject's benchmark (`qualification_evidence_mode =
DERIVED_COMPATIBLE_EVIDENCE`) from the latest compatible recorded sample of every STANDARD row
(the Cost Probe, the PRETEST pack and the screen, 60 rows) instead of a fresh NORMAL run. It
reads the store's runs and their scopes (raw `result.json`); it never runs a model.

A recorded row is compatible with today's task for the target Subject when all of these hold;
each check names itself in the sample's `compatibility` list:

1. **Subject** -- the recorded Subject is the target (`SUBJECT_IDENTITY`), or differs from it
   only in `sampling_parameters.max_tokens` and the row's completions never reached the recorded
   cap (`MAX_TOKENS_IRRELEVANT`: output tokens below the cap -- a sum over turns, so every turn
   is -- no length finish, no completion-cap origin; PRETEST checks send a fixed budget).
2. **Task** -- the recorded task identity is today's (`TASK_IDENTITY`), or a registered
   transition (`TRANSITIONS`) reverted on today's task reproduces it byte for byte and the
   transition's irrelevance predicate holds on the recorded evidence (`TRANSITION:<id>`).
3. **Harness** -- every registered harness change since the recording is irrelevant to the
   row (`HARNESS_CHANGES`; today: the PRETEST end-to-end deadline, `PRETEST_WITHIN_LIMIT`).
4. **Run** -- the run carried no CALIBRATION override (`NO_OVERRIDE`) and the row was not cut by
   a stage or Subject budget (`NOT_BUDGET_CUT`).
5. **Scoring** -- today's scorer re-derives the outcome from the raw result, bound to today's
   task identity (`RESCORED`); a recorded verdict under an older rule (e.g. governance v3) is
   replaced by today's.

The latest compatible sample (by the result's `completed_at`) is primary; contradicting ones
stay on the row as `stochastic_evidence`. The benchmark is built only if every row has one;
otherwise the result is `DERIVATION_INCOMPLETE` with the rows and the escalation menu
`RERUN_MISSING_ROWS`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Mapping

from . import assessment_db as db
from .benchmark import ESCALATION_MENUS, EvidenceMode, benchmark_rows_scope, build_benchmark, standard_rows
from .contracts import AssessmentResult, AssessmentSubject, AssessmentTask, ContractError
from .method_v2_summary import read_summary

#: The Subject field that may differ when the row provably never reached it.
_MAX_TOKENS = ("sampling_parameters", "max_tokens")
#: BL-158 WO-5-C1: the PRETEST bases before it (WO-5-B §4 derived the new ones).
_PRETEST_BASES_BEFORE_C1 = {"P2": 10, "P3": 15, "P4": 15, "P5a": 15, "P5b": 30, "P6": 10, "P7": 20, "P8": 10}
_CALL_WALL = 24


def _calls_lists(value: Any):
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key == "calls" and isinstance(item, list):
                yield item
            yield from _calls_lists(item)
    elif isinstance(value, list):
        for item in value:
            yield from _calls_lists(item)


def _call_wall_unreached(task: AssessmentTask, semantic: Mapping[str, Any]) -> bool:
    """No call met the removed 24-call wall: no `tool_limit` denial, every call log shorter."""
    return "tool_limit" not in json.dumps(semantic) and all(len(calls) < _CALL_WALL for calls in _calls_lists(semantic))


def _pretest_within_limit(task: AssessmentTask, semantic: Mapping[str, Any]) -> bool:
    """Every attempt ended inside today's check limit and none timed out."""
    attempts = ((semantic.get("pretest") or {}).get("attempts")) or []
    limit = float(task.assets["time_limit_seconds"])
    if not attempts:
        # A result without per-attempt evidence: its own total wall, and no failure recorded.
        total = (semantic.get("timing") or {}).get("total_seconds")
        return semantic.get("failure") is None and isinstance(total, (int, float)) and total <= limit
    return all(
        not (attempt.get("failure") or {}).get("timeout")
        and sum(float(exchange.get("wall_seconds") or 0) for exchange in attempt.get("exchanges") or ()) <= limit
        for attempt in attempts)


def _revert_call_wall(fields: dict) -> dict:
    assets = fields["assets"]
    if "envelope" in assets:
        fields["assets"] = {**assets, "envelope": {**assets["envelope"], "max_tool_calls": _CALL_WALL}}
    return fields


def _revert_pretest_bases(fields: dict) -> dict:
    assets = fields["assets"]
    if assets.get("engine") == "pretest" and assets.get("check") in _PRETEST_BASES_BEFORE_C1:
        fields["assets"] = {**assets, "time_limit_seconds": _PRETEST_BASES_BEFORE_C1[assets["check"]]}
    return fields


#: Registered task-identity transitions: (id, revert on the task's fields, irrelevance predicate).
TRANSITIONS: tuple[tuple[str, Callable[[dict], dict], Callable[[AssessmentTask, Mapping], bool]], ...] = (
    # WO-5-C1: the shared Worker envelope lost its 24-call wall (production has none).
    ("WO-5-C1-ENVELOPE-CALL-WALL", _revert_call_wall, _call_wall_unreached),
    # WO-5-C1: the PRETEST per-check bases from WO-5-B §4.
    ("WO-5-C1-PRETEST-BASES", _revert_pretest_bases, _pretest_within_limit),
)
#: Registered harness changes outside any task identity: (id, applies to, irrelevance predicate).
HARNESS_CHANGES = (
    # WO-5-C1: the PRETEST limit bounds the whole attempt, streamed reads included.
    ("WO-5-C1-PRETEST-END-TO-END", lambda task: task.assets.get("engine") == "pretest", _pretest_within_limit),
)


def _fields(task: AssessmentTask) -> dict:
    fields = task.to_dict()
    fields.pop("schema_version", None)
    fields.pop("task_identity", None)
    return fields


def _task_match(task: AssessmentTask, recorded_identity: str, semantic: Mapping) -> tuple[list[str] | None, str]:
    if recorded_identity == task.task_identity:
        return ["TASK_IDENTITY"], ""
    fields, applied = _fields(task), []
    for name, revert, predicate in TRANSITIONS:
        before = json.dumps(fields, sort_keys=True)
        fields = revert(fields)
        if json.dumps(fields, sort_keys=True) != before:
            applied.append((name, predicate))
    if not applied or AssessmentTask.create(**fields).task_identity != recorded_identity:
        return None, "TASK_CHANGED"
    for name, predicate in applied:
        if not predicate(task, semantic):
            return None, f"TRANSITION_RELEVANT:{name}"
    return [f"TRANSITION:{name}" for name, _ in applied], ""


def _flatten(value: Any, prefix: tuple = ()) -> dict[tuple, Any]:
    if isinstance(value, Mapping):
        out: dict[tuple, Any] = {}
        for key, item in value.items():
            out |= _flatten(item, prefix + (key,))
        return out
    return {prefix: value}


def subject_difference(recorded: AssessmentSubject, target: AssessmentSubject) -> set[tuple]:
    """The Subject fields that differ, identity excluded."""
    a = {k: v for k, v in _flatten(recorded.to_dict()).items() if k[:1] != ("subject_identity",)}
    b = {k: v for k, v in _flatten(target.to_dict()).items() if k[:1] != ("subject_identity",)}
    return {key for key in set(a) | set(b) if a.get(key) != b.get(key)}


def _max_tokens_irrelevant(row: Mapping[str, Any], cap: Any, pretest: bool) -> bool:
    if pretest:
        return True        # the PRETEST engine sends its own fixed budget, whatever the Subject declares
    metrics = row.get("metrics") or {}
    tokens = metrics.get("output_tokens")
    origin = ((row.get("attribution") or {}).get("failure_origin")) or row.get("failure_origin")
    return (type(cap) is int and type(tokens) is int and tokens < cap
            and metrics.get("finish_reason") not in ("length", "max_tokens") and origin != "completion_cap")


def _rebound(result: Mapping[str, Any], subject: AssessmentSubject, task: AssessmentTask) -> AssessmentResult:
    """The recorded result bound to today's task identity (the report carries it too)."""
    observation = json.loads(json.dumps(result["observation"]).replace(result["task_identity"], task.task_identity))
    return AssessmentResult.create(subject=subject, task=task, observation=observation, output=result["output"],
                                   run_id=result["run_id"], started_at=result["started_at"],
                                   completed_at=result["completed_at"], provenance=result["provenance"])


def _rescore(row: Mapping[str, Any], result: AssessmentResult, task: AssessmentTask, stage: str, role: str) -> dict:
    """Today's outcome, evaluation and D9 attribution of the recorded result."""
    from .method_v2_runner import diagnostic_outcome, scored_outcome
    from .scoring import attribute_observation, evaluate_task

    evaluation = None
    if role == "DIAGNOSTIC":
        outcome = diagnostic_outcome(result)
    else:
        evaluation = evaluate_task(task=task, result=result)
        outcome = scored_outcome(role, evaluation)
    attribution = attribute_observation(stage=stage, role=role, outcome=outcome, task=task, result=result,
                                        evaluation=evaluation)
    rescored = {"instrument": stage, "task_id": task.task_id, "task_identity": task.task_identity, "role": role,
                "outcome": outcome, "attribution": attribution, "metrics": row.get("metrics"),
                "judge": row.get("judge"), "sample": row.get("sample", 1),
                "result_identity": result.result_identity}
    if evaluation is not None:
        rescored["evaluation"] = evaluation.to_dict()
    return rescored


def derive(db_path: str | Path, subject_identity: str) -> dict[str, Any]:
    """The derivation of one Subject's benchmark from the store; writes nothing.

    Returns `{status, benchmark, rows, missing, escalation}`: `status` COMPLETE with the
    benchmark payload, or DERIVATION_INCOMPLETE with the rows that have no compatible sample.
    """
    from .method_v2 import plan_identity
    from .method_v2_screen import METHOD_REVISION

    target = db.read_subject(db_path, subject_identity)
    if target is None:
        raise ContractError(f"Subject {subject_identity} is not stored")
    tasks, stages, roles = benchmark_rows_scope()
    wanted = standard_rows()
    samples: dict[str, list[dict]] = {task: [] for task in wanted}
    rejected: dict[str, list[dict]] = {task: [] for task in wanted}
    runs_seen = []
    for run in db.list_runs(db_path):
        recorded = db.read_subject(db_path, run["subject_identity"])
        difference = subject_difference(recorded, target)
        if difference - {_MAX_TOKENS}:
            continue                                    # another Subject: not evidence for this one
        scope = Path(run["origin_evidence_locator"])
        conditions = db.read_run_conditions(db_path, run["run_identity"]) or {}
        verdict = {"run_identity": run["run_identity"], "scope": str(scope)}
        if conditions.get("overrides"):
            runs_seen.append(verdict | {"used": False, "reason": "CALIBRATION_OVERRIDE"})
            continue
        if not (scope / "assessment_summary_v2.json").is_file():
            runs_seen.append(verdict | {"used": False, "reason": "SCOPE_MISSING"})
            continue
        runs_seen.append(verdict | {"used": True})
        cap = (recorded.sampling_parameters or {}).get("max_tokens")
        for row in read_summary(scope).get("instruments") or ():
            task_id = row.get("task_id")
            if task_id not in samples:
                continue
            task, stage, role = tasks[task_id], stages[task_id], roles[task_id]
            reason, checks = _compatibility(row, scope, recorded, task, stage, role, difference, cap, run["run_identity"])
            if reason is not None:
                rejected[task_id].append(verdict | {"reason": reason})
                continue
            samples[task_id].append(checks)
    missing = [task for task in wanted if not samples[task]]
    report_rows = [{"task_id": task, "samples": len(samples[task]), "rejected": rejected[task],
                    "source": None if not samples[task] else max(samples[task], key=lambda s: s["completed_at"])["scope"]}
                   for task in wanted]
    if missing:
        return {"status": "DERIVATION_INCOMPLETE", "benchmark": None, "missing": missing, "rows": report_rows,
                "runs": runs_seen, "escalation": [{"reason": "DERIVATION_INCOMPLETE",
                                                   "menu": ESCALATION_MENUS["DERIVATION_INCOMPLETE"], "rows": missing}]}
    entries = [{"task_id": task, "task_identity": tasks[task].task_identity, "stage": stages[task],
                "role": roles[task], "rubric": tasks[task].assets.get("judge_rubric"), "samples": samples[task]}
               for task in wanted]
    # WO-6-B: a later derivation of the same Subject and revision succeeds the chain's head.
    benchmark = build_benchmark(subject_identity=subject_identity, method_revision=METHOD_REVISION,
                                method_plan_identity=plan_identity(), mode=EvidenceMode.DERIVED_COMPATIBLE_EVIDENCE,
                                entries=entries, origin={"kind": "DERIVATION"},
                                predecessor=db.benchmark_head(db_path, subject_identity, METHOD_REVISION))
    return {"status": "COMPLETE", "benchmark": benchmark, "missing": [], "rows": report_rows, "runs": runs_seen,
            "escalation": None}


def _compatibility(row, scope: Path, recorded: AssessmentSubject, task: AssessmentTask, stage: str, role: str,
                   difference: set, cap, run_identity: str) -> tuple[str | None, dict | None]:
    """`(reason, None)` when the row is not compatible, else `(None, sample)`."""
    checks = ["NO_OVERRIDE"]
    if ((row.get("attribution") or {}).get("failure_origin") or row.get("failure_origin")) == "budget_exhausted":
        return "BUDGET_CUT", None
    checks.append("NOT_BUDGET_CUT")
    refs = row.get("evidence_refs") or []
    try:
        result = json.loads((scope / refs[0]).read_text(encoding="utf-8")) if refs else None
    except (OSError, ValueError):
        result = None
    if result is None:
        return "NOT_REDERIVABLE:NO_RESULT", None
    semantic = (result.get("observation") or {}).get("semantic_evidence") or {}
    pretest = task.assets.get("engine") == "pretest"
    if difference:
        if not _max_tokens_irrelevant(row, cap, pretest):
            return "MAX_TOKENS_RELEVANT", None
        checks.append("MAX_TOKENS_IRRELEVANT")
    else:
        checks.append("SUBJECT_IDENTITY")
    matched, reason = _task_match(task, row.get("task_identity"), semantic)
    if matched is None:
        return reason, None
    checks += matched
    for name, applies, predicate in HARNESS_CHANGES:
        if applies(task):
            if not predicate(task, semantic):
                return f"HARNESS_RELEVANT:{name}", None
            checks.append(f"HARNESS:{name}")
    try:
        rescored = _rescore(row, _rebound(result, recorded, task), task, stage, role)
    except Exception as error:          # a result today's scorer cannot read is no evidence
        return f"NOT_REDERIVABLE:{type(error).__name__}", None
    checks.append("RESCORED")
    return None, {"row": rescored, "run_identity": run_identity, "scope": str(scope),
                  "evidence_ref": refs[0], "completed_at": result.get("completed_at"), "compatibility": checks}
