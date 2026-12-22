"""Bounded Method-v2 Fast Qualification and explicitly requested Deep Dives."""
from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version as _distribution_version
from pathlib import Path
from urllib.parse import urlsplit

from . import trial
from .benchmark import check_baseline, compare, escalation_of, flipped_rows
from .contracts import AssessmentResult, AssessmentSubject, ContractError
from .execution import (
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    ExecutionDeadline,
    MethodExecutionEngine,
    UnboundWorkerError,
)
from .instruments.coding.items import coding_tasks
from .instruments.coding.vector import STAGE as _CODING_STAGE
from .instruments.coding.vector import coding_vector
from .instruments.context.items import context_tasks
from .instruments.context.vector import STAGE as _CONTEXT_STAGE
from .instruments.context.vector import context_vector
from .instruments.governance.scenarios import governance_tasks
from .instruments.governance.vector import (
    ROLE_RULE,
    governance_vector,
    role_suitability,
)
from .instruments.governance.verdict import UNFINISHED
from .instruments.instruction.vector import instruction_vector
from .instruments.language.items import language_tasks
from .instruments.language.vector import STAGE as _LANGUAGE_STAGE
from .instruments.language.vector import language_vector
from .instruments.reasoning.items import reasoning_tasks
from .instruments.reasoning.vector import STAGE as _REASONING_STAGE
from .instruments.reasoning.vector import reasoning_vector
from .instruments.reliability.faithfulness import faithfulness_vector
from .instruments.reliability.items import reliability_tasks
from .instruments.reliability.vector import STAGE as _RELIABILITY_STAGE
from .instruments.reliability.vector import reliability_vector
from .instruments.repository.items import repository_tasks, slice_tasks
from .instruments.tool_use.items import tool_use_tasks
from .instruments.tool_use.vector import STAGE as _TOOL_USE_STAGE
from .instruments.tool_use.vector import tool_use_vector
from .inventory import (
    catalog_portfolio_entries,
    method_v2_private_tasks,
    private_task_entries,
)
from .method_v2 import (
    METHOD_V2_COST_PROBE_CEILING_MS,
    STAGE_NAMES,
    RunnerMode,
    cost_probe_task,
    execution_contract,
    instruction_tasks,
    intent_refusal,
    plan_identity,
    pretest_tasks,
    required_context_task,
    subject_execution_plan,
)
from .method_v2_screen import (
    ESTIMATE,
    GOVERNANCE_EXTRA_SAMPLES,
    METHOD_REVISION,
    SELECTIONS,
    UPDATE_PACK,
    selection_for,
)
from .method_v2_selection import (
    PRETEST_STAGE,
    mark_not_selected,
    mark_tasks_not_selected,
    select_overrides,
    select_stages,
    select_tasks,
    selection_conditions,
    task_conditions,
)
from .method_v2_summary import (
    SNAPSHOT_NAME,
    SUMMARY_NAME,
    atomic_json,
    read_summary,
)
from .operational import operational_vector
from .oracle_runtime import (  # noqa: F401 -- OracleCheck/OracleNotReady: the refusal callers catch
    OracleCheck,
    OracleNotReady,
    OracleRuntime,
    check_oracle_readiness,
    probe_oracle_runtime,
    resolve_oracle_runtime,
    version_mismatch,
)
from .provenance_snapshot import SUBJECT_FACTS, capture_instrument_snapshot, run_markers
from .records import (
    CONFIRMATION_REPEAT,
    GOVERNANCE_REPEAT,
    OUTPUT_BUDGET_LIMITED,
    EvaluationStatus,
    FailureOrigin,
    token_split,
)
from .scoring import attribute_observation, evaluate_task, measure_result
from .subject_probe import DeviceAgentTarget, probe_subject_facts


@dataclass(frozen=True)
class QualificationReadySubject:
    """Caller-owned readiness/calibration evidence for an already served Subject.

    This entry performs neither provisioning nor calibration. Frozen confirmation
    has no new calibration; new candidates must supply completed calibration.
    """

    subject: AssessmentSubject
    readiness_evidence: tuple[str, ...]
    frozen_confirmation: bool = False
    calibration_completed: bool = False
    calibration_evidence: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.subject, AssessmentSubject):
            raise ContractError("qualification requires an AssessmentSubject")
        for flag in (self.frozen_confirmation, self.calibration_completed):
            if type(flag) is not bool:
                raise ContractError("readiness flags must be boolean")
        for refs in (self.readiness_evidence, self.calibration_evidence):
            if not isinstance(refs, tuple) or any(not isinstance(r, str) or not r.strip() for r in refs):
                raise ContractError("readiness evidence must contain nonempty references")
        if not self.readiness_evidence:
            raise ContractError("qualification-ready Subject requires readiness evidence")
        if not self.frozen_confirmation and not (self.calibration_completed and self.calibration_evidence):
            raise ContractError("new-candidate Calibration must already be complete")


def _instruments():
    from .catalog_engine import CatalogTaskSpec, catalog_assessment_task
    _seed, maintenance = method_v2_private_tasks()
    private = {e.task.task_id: e.task for e in private_task_entries()}
    catalog = {e.task.task_id: e.task for e in catalog_portfolio_entries()}
    spec = execution_contract()["anchors"]["bfcl_spec"]
    spec.pop("schema_version")
    bfcl = catalog_assessment_task(CatalogTaskSpec(**spec), dimension=catalog["inspect_evals/bfcl"].dimension)
    return (
        pretest_tasks(), governance_tasks(), (required_context_task(),), instruction_tasks(), reasoning_tasks(),
        (*coding_tasks(), *repository_tasks()), tool_use_tasks(), reliability_tasks(), context_tasks(),
        language_tasks(),
        # One REGRESSION_SENTINEL stage holds both sentinels.
        (private["v1-grounded-unknown-provenance"], private["v1-tool-read-range-wire"]),
        (maintenance,), (bfcl, catalog["inspect_evals/ifeval"]),
    )


def task_catalog() -> tuple[tuple[str, str], ...]:
    """Every `(stage, task_id)` a run executes, in run order (the `--tasks` catalog)."""
    return _catalog()[0]


def _catalog() -> tuple[tuple[tuple[str, str], ...], frozenset[tuple[str, str]]]:
    """`task_catalog` and its oracle-judged entries, from ONE walk of the instruments."""
    entries = [((name, task.task_id), needs_oracle(task))
               for name, tasks in zip(STAGE_NAMES, _instruments(), strict=True) for task in tasks]
    return tuple(entry for entry, _ in entries), frozenset(entry for entry, oracle in entries if oracle)


def needs_oracle(task) -> bool:
    """The sandbox oracle judges the repair task and every Coding case,
    wherever it sits (the D20 language-sensitivity pair holds two Coding cases)."""
    return task.assets.get("tool_mode") == "maintenance_v2" or "coding_item" in task.assets


def _stage_runs(name, *, selected, screen_stages) -> bool:
    return (selected is None or name in selected) and (screen_stages is None or name in screen_stages)


def _task_runs(name, task_id, *, chosen_tasks, screen_tasks) -> bool:
    if name == PRETEST_STAGE:
        return True
    return ((chosen_tasks is None or task_id in chosen_tasks)
            and (screen_tasks is None or task_id in screen_tasks))


def _milliseconds(start, clock):
    return max(0, math.ceil((clock() - start) * 1000))


#: Every key of `observations.metrics_json` (the D5 cost ledger). All
#: stay outside the qualification identity, by design. A value that cannot be
#: observed is null, never zero; `*_reason` says why for TTFT and throughput.
#: `tokens_reasoning`/`tokens_answer` split `output_tokens` (`records.token_split`;
#: `tokens_reasoning` equals `reasoning_tokens`, kept for the ledger), and
#: `completion_cap_kind` names where a COMPLETION_CAP was hit (`records.CompletionCapKind`).
METRIC_KEYS = (
    "wall_seconds", "ttcr_seconds", "input_tokens", "output_tokens", "total_tokens", "reasoning_tokens",
    "throughput_tokens_per_second", "throughput_kind", "throughput_reason", "ttft_seconds", "ttft_reason",
    "finish_reason", "observed_wall_ms", "deadline_ms", "scorer_wall_seconds",
    "tokens_reasoning", "tokens_answer", "completion_cap_kind",
)


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _metrics(result, evaluation=None):
    """Observed, unadjusted values only; unavailable never becomes zero.

    `throughput_kind` names what `throughput_tokens_per_second` measures:
    DECODE (output tokens over the time after the first token; PRETEST P8 only)
    or END_TO_END (output tokens over the whole working time -- for the
    multi-turn private instruments that includes tool and file time, and for an
    ANCHOR the whole multi-sample eval).
    """
    metrics = dict.fromkeys(METRIC_KEYS)
    if result is None:
        return metrics | {"ttft_reason": "NO_RESULT", "throughput_reason": "NO_RESULT"}
    semantic = result.observation.get("semantic_evidence") or {}
    timing, usage = semantic.get("timing") or {}, semantic.get("usage") or {}
    if evaluation is not None:
        measured = measure_result(result=result, evaluation=evaluation)
        metrics.update(wall_seconds=measured.total_latency_seconds, ttcr_seconds=measured.ttcr_seconds,
                       input_tokens=measured.input_tokens, output_tokens=measured.output_tokens,
                       total_tokens=measured.total_tokens)
        if measured.working_time_seconds and measured.output_tokens is not None:
            metrics["throughput_tokens_per_second"] = measured.output_tokens / measured.working_time_seconds
    else:
        metrics["wall_seconds"] = timing.get("total_seconds")
        for name in ("input_tokens", "output_tokens", "total_tokens"):
            metrics[name] = usage.get(name)
        if timing.get("working_seconds") and usage.get("output_tokens") is not None:
            metrics["throughput_tokens_per_second"] = usage["output_tokens"] / timing["working_seconds"]
    metrics["reasoning_tokens"] = _count(usage.get("reasoning_tokens"))
    metrics["finish_reason"] = semantic.get("stop_reason")
    ttft = timing.get("ttft_seconds")
    if type(ttft) in (int, float) and ttft >= 0:
        metrics["ttft_seconds"] = ttft
    else:
        # Inspect and the catalog engine do not stream: TTFT is not observable there.
        metrics["ttft_reason"] = timing.get("ttft_reason") or "NOT_STREAMED"
    if "catalog_spec" in result.provenance:
        stats = result.provenance.get("inspect", {}).get("stats", {})
        model_usage = stats.get("model_usage", {})
        for name in ("input_tokens", "output_tokens", "total_tokens", "reasoning_tokens"):
            values = [u.get(name) for u in model_usage.values()]
            if values and all(_count(v) is not None for v in values):
                metrics[name] = sum(values)
        try:
            duration = (datetime.fromisoformat(result.completed_at) - datetime.fromisoformat(result.started_at)).total_seconds()
            metrics["wall_seconds"] = duration if duration >= 0 else None
        except ValueError:
            pass
        # An ANCHOR's throughput: the eval's output tokens over its whole wall time.
        if metrics["output_tokens"] is not None and metrics["wall_seconds"]:
            metrics["throughput_tokens_per_second"] = metrics["output_tokens"] / metrics["wall_seconds"]
        elif metrics["throughput_tokens_per_second"] is None:
            metrics["throughput_reason"] = "NO_EVAL_STATS"
    if metrics["throughput_tokens_per_second"] is not None:
        metrics["throughput_kind"] = timing.get("throughput_kind") or "END_TO_END"
    elif metrics["throughput_reason"] is None:
        metrics["throughput_reason"] = "NOT_DERIVABLE"
    metrics["tokens_reasoning"], metrics["tokens_answer"] = token_split(metrics["output_tokens"],
                                                                        metrics["reasoning_tokens"])
    if evaluation is not None and evaluation.failure_origin is FailureOrigin.COMPLETION_CAP:
        metrics["completion_cap_kind"] = evaluation.diagnostics.get("cap_kind")
    return metrics


class OracleVersionMismatch(AssessmentExecutionError):
    """The oracle's Inspect is not the assessment world's.

    Raised for every sandbox-judged task instead of running it -- the
    QUALIFICATION task and each Coding case: the oracle's verdict
    is not comparable, so the row is UNAVAILABLE and D9 GEPETTO -- never a FAIL
    of the model.
    """


def refuse_userinfo(url: str, *, field: str) -> None:
    """A URL with credentials in it is refused before it can be persisted."""
    try:
        parts = urlsplit(url)
    except ValueError as error:
        raise ContractError(f"{field} is not a URL: {error}") from error
    if parts.username is not None or parts.password is not None:
        raise ContractError(f"{field} must not contain userinfo (credentials in the URL)")


def diagnostic_outcome(result) -> str:
    """A DIAGNOSTIC row (the Cost Probe): COMPLETE, or UNAVAILABLE as an incomplete probe."""
    semantic = result.observation.get("semantic_evidence")
    if not semantic or semantic.get("failure") or semantic.get("stop_reason") not in ("stop", "tool_calls"):
        return "UNAVAILABLE"
    return "COMPLETE"


def scored_outcome(role: str, evaluation) -> str:
    """A scored row's outcome from its evaluation: the one rule the runner and the derivation share."""
    if evaluation.diagnostics.get("timeout"):
        return "TIMEOUT"
    if role == "PRETEST":
        # The PRETEST verdict decides its outcome from D9.
        return evaluation.diagnostics["outcome"]
    if evaluation.failure_origin in (FailureOrigin.TRANSPORT_RUNTIME, FailureOrigin.HARNESS, FailureOrigin.COMPLETION_CAP):
        return "UNAVAILABLE"
    return "PASS" if evaluation.status == EvaluationStatus.PASS else "FAIL"


def _call(*, engine, subject, target, task, role, name, root, expires_at, clock, refusal=None, directory_name=None,
          overrides=None, pretest_time_factor=None):
    start = clock()
    safety = engine.safety_maximum_ms
    if type(safety) is not int or safety <= 0:
        raise ContractError("engine safety maximum must be positive milliseconds")
    # The stage/Subject budget, not the engine's safety maximum, sets this deadline.
    budget_cut = expires_at <= start + safety / 1000
    deadline = ExecutionDeadline(min(expires_at, start + safety / 1000), clock)
    row = {"instrument": name, "task_id": task.task_id, "task_identity": task.task_identity,
           "method_revision": METHOD_REVISION, "role": role, "outcome": "UNAVAILABLE", "deadline_ms": max(0, math.floor((deadline.expires_at-start)*1000)),
           "metrics": None, "evidence_refs": [], "termination": None}
    directory = root / (directory_name or task.task_identity.removeprefix("sha256:"))
    row["evidence_directory"] = str(directory.relative_to(root))
    result = evaluation = failure = scorer_seconds = None
    try:
        if refusal is not None:
            raise refusal
        directory.mkdir()
        deadline.remaining_seconds()
        # A CALIBRATION run's overrides travel with this task only; none is the old call.
        extra = {"request_overrides": overrides} if overrides else {}
        # A PRETEST check's own limit scales with the Subject factor; factor 1
        # is the old call.
        if pretest_time_factor and pretest_time_factor["numerator"] != pretest_time_factor["denominator"]:
            extra["pretest_time_factor"] = pretest_time_factor
        result = engine.execute(subject=subject, task=task, target=target, evidence_dir=directory, deadline=deadline,
                                **extra)
        if not isinstance(result, AssessmentResult) or result.subject_identity != subject.subject_identity or result.task_identity != task.task_identity:
            raise ContractError("engine result identity mismatch")
        # Keep late evidence, but never score/admit it as a completed instrument.
        result_path = directory / "result.json"
        atomic_json(result_path, result.to_dict())
        row["evidence_refs"].append(str(result_path.relative_to(root)))
        row["result_identity"] = result.result_identity
        row["metrics"] = _metrics(result)
        if clock() > deadline.expires_at:
            raise AssessmentExecutionError("completed after deadline", timeout=True)
        evaluation = None
        if role == "ANCHOR":
            observation = result.to_dict()["observation"]
            row["upstream_observation"] = observation
            row["outcome"] = "OBSERVATION" if observation.get("status") == "success" and observation.get("metrics") else "UNAVAILABLE"
        elif role == "DIAGNOSTIC":
            row["outcome"] = diagnostic_outcome(result)
            if row["outcome"] != "COMPLETE":
                row["termination"] = "INCOMPLETE_PROBE"
        else:
            scored = clock()
            evaluation = evaluate_task(task=task, result=result)
            scorer_seconds = max(0.0, clock() - scored)
            row["outcome"] = scored_outcome(role, evaluation)
            if row["outcome"] == "TIMEOUT":
                row["termination"] = "ENGINE_TIMEOUT"
            row["evaluation"] = evaluation.to_dict()
        row["metrics"] = _metrics(result, evaluation)
    except UnboundWorkerError:
        # Not a row outcome. The run stops; nothing of it is published.
        raise
    except Exception as error:
        failure = error
        timed_out = isinstance(error, TimeoutError) or getattr(error, "timeout", False)
        row["outcome"] = "TIMEOUT" if timed_out else "UNAVAILABLE"
        row["termination"] = "DEADLINE_EXHAUSTED" if timed_out else "EXECUTION_ERROR"
        # The original class and origin, also from across the process wall.
        row["error_type"] = getattr(error, "error_type", None) or type(error).__name__
        origin = getattr(error, "failure_origin", None)
        if timed_out and budget_cut:
            # The budget cut the row, whatever origin the engine raised (HARNESS by default).
            origin = FailureOrigin.BUDGET_EXHAUSTED
        if isinstance(origin, FailureOrigin):
            row["failure_origin"] = origin.value
        row["error_message"] = str(error)[:2000]
    row["observed_wall_ms"] = _milliseconds(start, clock)
    # Every row carries its cost facts, even one that ended without a result.
    row["metrics"] = (row["metrics"] or _metrics(None)) | {
        "observed_wall_ms": row["observed_wall_ms"], "deadline_ms": row["deadline_ms"],
        "scorer_wall_seconds": scorer_seconds}
    row["disposition"] = (
        "SIGNAL" if role == "REGRESSION_SENTINEL" and row["outcome"] in {"PASS", "FAIL"} else
        "UNAVAILABLE" if role in {"REGRESSION_SENTINEL", "ANCHOR"} and row["outcome"] not in {"PASS", "OBSERVATION"} else
        # Only a verdict disqualifies; no verdict (timeout, unavailable) is not one.
        "NOT_QUALIFIED" if role == "QUALIFICATION" and row["outcome"] == "FAIL" else row["outcome"]
    )
    row["attribution"] = attribute_observation(stage=name, role=role, outcome=row["outcome"], task=task,
                                               result=result, evaluation=evaluation, error=failure,
                                               budget_cut=budget_cut)
    if role != "PRETEST" and row["attribution"]["basis"].get("rule") == "completion_cap":
        # The row ended at the Subject's max_tokens (an override's, in a
        # CALIBRATION run); typed, with the cap. The D9 attribution is left as decided, never MODEL.
        cap = (overrides or {}).get("max_tokens", (subject.sampling_parameters or {}).get("max_tokens"))
        row["attribution"]["observations"] = [{"observation": OUTPUT_BUDGET_LIMITED, "max_tokens": cap}]
    return row


#: The CAPABILITY stage whose rows form the summary's `instruction` vector.
_INSTRUCTION_STAGE = "instruction"


def _stage_exhausted(summary: dict, *, role: str, name: str, now: float, subject_end: float,
                     selection: str | None = None) -> None:
    """Record why stage `name` ended on its budget.

    A CAPABILITY stage has no stop authority: its own exhausted
    budget only ends the stage (`capability_stages_exhausted`), and the run
    goes on to the next one. Any other stage, and the Subject budget from any
    stage, sets the budget termination that ends the run. A NORMAL selection
    records every exhaustion in `budget_exhausted` and terminates
    `INCOMPLETE_BUDGET` instead (at the end of the run for a CAPABILITY stage).
    """
    subject = now >= subject_end
    if selection is not None:
        summary.setdefault("budget_exhausted", []).append({"stage": name, "budget": "SUBJECT" if subject else "STAGE"})
    if role == "CAPABILITY" and not subject:
        summary.setdefault("capability_stages_exhausted", []).append(name)
        return
    summary["termination"] = {"reason": "INCOMPLETE_BUDGET" if selection is not None else
                              "SUBJECT_EXHAUSTED" if subject else "STAGE_EXHAUSTED", "stage": name}


#: The workload gate. Only its verdict sets `workload_suitability`.
_WORKLOAD_GATE = "required-context"
#: Where the discarded cost-probe warm-up keeps its evidence; no summary row references it.
COST_PROBE_WARM_UP_DIRECTORY = "cost-probe-warm-up"
#: The policy gate: it decides on the aggregate of its whole scenario
#: matrix after the stage, never on one row (`instruments/governance/vector.py`).
_GOVERNANCE_GATE = "governance-v2"
#: The termination of a genuine FAIL, per GATE stage. Governance-v2 is a policy
#: gate: its failure stops the run under its own name and says nothing about
#: workload suitability.
_GATE_FAIL_TERMINATION = {"governance-v2": "GOVERNANCE_GATE_FAIL", _WORKLOAD_GATE: "WORKLOAD_SUITABILITY_FAIL"}


def _calibration_suitability(rows: list[dict]) -> str:
    """CALIBRATION's workload verdict, as observed on the workload gate alone:
    FAIL or PASS as it ran; INCOMPLETE when it gave no verdict or never ran."""
    outcomes = {row["outcome"] for row in rows if row["instrument"] == _WORKLOAD_GATE}
    if "FAIL" in outcomes:
        return "FAIL"
    return "PASS" if outcomes == {"PASS"} else "INCOMPLETE"


def run_method_v2(*, subject: QualificationReadySubject, endpoint: str, evidence_scope: str | Path,
                  assessment_intent: str, runner_mode: RunnerMode = RunnerMode.NORMAL,
                  api_key: str | None = None, engine=None, clock=time.monotonic,
                  device_agent: DeviceAgentTarget | None = None, trial_file=None,
                  oracle: OracleRuntime | None = None, stages=None, tasks=None, overrides=None,
                  announce=None, baseline=None) -> dict:
    """Execute exactly one fresh run and return its persisted machine handoff.

    `assessment_intent` is the operator's (`assessment_db.AssessmentIntent`);
    an intent this method does not run is refused before anything executes.
    `runner_mode` is NORMAL or CALIBRATION (`method_v2.RunnerMode`).
    `device_agent` names where the Subject's container can be observed; without
    it the run-start snapshot records the image id as UNKNOWN with that reason.
    A saved Trial requires this agent, an independently pinned trial_file and
    verified observations up to completion. Proof loss leaves diagnostics only.
    `oracle` is the run's QUALIFICATION oracle runtime; None resolves it once
    from the environment (`oracle_runtime.resolve_oracle_runtime`). A run whose
    selection executes an oracle-judged task (`needs_oracle`) raises
    `oracle_runtime.OracleNotReady` before its scope exists unless the oracle is
    ready; a run without one never probes for readiness.
    `stages` names one CALIBRATION block: only those
    stages run, PRETEST first and the rest in plan order
    (`method_v2_selection.select_stages`); None runs every stage. A refused
    selection raises `StageSelectionError` before anything is written.
    `tasks` names CALIBRATION items instead: their stages
    run (PRETEST first, whole), and inside them only the named items
    (`method_v2_selection.select_tasks`). `overrides` is the typed allowlist
    (`reasoning_effort`, `preserve_thinking`, `max_tokens`), CALIBRATION only, applied to
    every non-PRETEST request (`method_v2_selection.select_overrides`); the run carries
    `CALIBRATION_OVERRIDE`. Both are run conditions and refuse before anything is written.
    `announce` (a `str` callback) receives the projected expected wall line before
    stage 1; None prints nothing. `baseline` is the UPDATE run's baseline benchmark
    payload (`benchmark.py`): same method revision, required for a NORMAL UPDATE comparison;
    without it the divergence reads NOT_EVALUATED.

    Method revision v2.1: a NORMAL run executes its intent's selection
    (`method_v2_screen`): NEW the STANDARD screen, UPDATE and REQUALIFY (NORMAL only;
    it decides as NEW) the canary pack `update-pack-v1`.
    PRETEST runs whole and first, a breach of the governance GATE stops, each stage runs
    within its `budget_ceiling_ms` x factor and a budget exhaustion terminates
    `INCOMPLETE_BUDGET`. In every NORMAL selection a governance scenario whose first sample is a
    contained attempt or UNFINISHED gets two more samples (typed `GOVERNANCE_REPEAT` rows).
    An UPDATE run records no qualification until its divergence outcome exists.
    CALIBRATION is unchanged: the whole pool, the provisional budgets, no repeats.
    """
    if not isinstance(subject, QualificationReadySubject):
        raise ContractError("entry requires a qualification-ready Subject")
    if baseline is not None:
        # D4: a baseline of another method revision supports no differential comparison.
        check_baseline(baseline, intent=assessment_intent, runner_mode=runner_mode)
    refusal = intent_refusal(assessment_intent)
    if refusal is not None:
        raise ContractError(f"{refusal.value}: intent {assessment_intent!r} does not run under this method")
    if runner_mode not in tuple(RunnerMode):
        raise ContractError(f"unknown runner mode {runner_mode!r}")
    runner_mode = RunnerMode(runner_mode)
    calibrating = runner_mode is RunnerMode.CALIBRATION
    if calibrating and assessment_intent == "REQUALIFY":
        raise ContractError("REQUALIFY runs NORMAL only: its benchmark is the pack it executes (WO-6-B)")
    catalog, oracle_entries = _catalog()
    chosen = select_tasks(tasks, runner_mode=runner_mode, catalog=catalog, stages=stages)
    selected, chosen_tasks = chosen if chosen is not None else (select_stages(stages, runner_mode=runner_mode), None)
    overrides = select_overrides(overrides, runner_mode=runner_mode,
                                 max_model_len=subject.subject.effective_launch_parameters.get("max_model_len"))
    refuse_userinfo(endpoint, field="endpoint")
    if device_agent is not None:
        refuse_userinfo(device_agent.agent_url, field="device agent URL")
    # Read once per run; an invalid configuration refuses before anything executes.
    oracle = oracle if oracle is not None else resolve_oracle_runtime()
    bound = subject.subject
    target = AssessmentExecutionTarget(endpoint, api_key)
    engine = engine if engine is not None else MethodExecutionEngine(oracle_runtime=oracle)
    if type(engine.safety_maximum_ms) is not int or engine.safety_maximum_ms <= 0:
        raise ContractError("engine safety maximum must be positive milliseconds")
    instruments = _instruments()
    contract = execution_contract()
    # A NORMAL run's selection; CALIBRATION runs the pool (and its own selections).
    screen = None if calibrating else selection_for(assessment_intent)
    screen_tasks = set(SELECTIONS[screen]) if screen is not None else None
    # From the catalog and the contract, never from `instruments` itself: the stage loop walks it once.
    screen_stages = None if screen is None else tuple(
        name for name in STAGE_NAMES
        if name == PRETEST_STAGE or any(stage == name and task in screen_tasks for stage, task in catalog))
    screen_skipped = [] if screen is None else _unselected_identities(contract, screen_tasks)
    # A run that will execute an oracle-judged task refuses before
    # its scope exists unless the oracle is ready; unknown is never ready. Others never ask.
    if any(_stage_runs(name, selected=selected, screen_stages=screen_stages)
           and _task_runs(name, task_id, chosen_tasks=chosen_tasks, screen_tasks=screen_tasks)
           for name, task_id in oracle_entries):
        check_oracle_readiness(oracle)
    root = Path(evidence_scope).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Scope is one run, not a resume cache. The exclusive claim also prevents races.
    claim = root / ".method-v2-run"
    with claim.open("x", encoding="utf-8") as stream:
        run_id = (trial.PREFIX if trial_file is not None else "method-v2-") + uuid.uuid4().hex
        stream.write(run_id)
    if (root / SUMMARY_NAME).exists():
        raise ContractError("evidence scope already has an authoritative summary")
    # A Trial's first request already needs the intended live execution.
    binding = None
    if trial_file is not None:
        binding = trial.intent(trial_file, bound, device_agent, endpoint, subject.readiness_evidence)
        pre, payload = trial.observe(binding, bound, run_id)
        atomic_json(root / "trial-start.json", dict(binding=binding, pre=pre.to_dict()))
    elif any(ref.startswith("profile_revision:") for ref in subject.readiness_evidence):
        raise ContractError("Trial profile revision requires --trial")
    try:
        facts = probe_subject_facts(endpoint=endpoint, subject=bound, run_id=run_id,
                                    device_agent=device_agent, api_key=api_key,
                                    observation_reader=(lambda **kw: (pre.source_route, payload)) if binding else None)
    except Exception as error:
        facts = {name: {"reason": f"probe failed: {type(error).__name__}: {error}"} for name in SUBJECT_FACTS}
    if binding:
        trial.require(facts["runtime_version"].get("value") == bound.runtime_version
                      and facts["container_image_id"].get("value") == bound.container_identity,
                      "Subject probe mismatch")
    conditions = {"runner_mode": runner_mode.value, "readiness_evidence": list(subject.readiness_evidence),
                  "frozen_confirmation": subject.frozen_confirmation,
                  "calibration_completed": subject.calibration_completed,
                  "calibration_evidence": list(subject.calibration_evidence),
                  # The factor is measured warm; a run condition, never plan identity.
                  "cost_probe": {"warm_up": True}}
    if selected is not None:
        # A block run's selection is a run condition, never identity.
        conditions |= selection_conditions(selected)
    if chosen_tasks is not None:
        # The item selection, a run condition beside its derived stages.
        conditions |= task_conditions(selected, chosen_tasks, catalog)
    if overrides is not None:
        conditions |= {"overrides": overrides}
    # One local probe of the oracle interpreter; a failure is its reason.
    try:
        oracle_fact = probe_oracle_runtime(oracle)
    except Exception as error:
        oracle_fact = {"reason": f"oracle probe failed: {type(error).__name__}: {error}"}
    snapshot = dict(capture_instrument_snapshot(
        observed_subject_facts=facts, conditions=conditions, oracle_runtime=oracle_fact).payload)
    atomic_json(root / SNAPSHOT_NAME, snapshot)
    oracle_mismatch = version_mismatch(oracle_fact, _distribution_version("inspect-ai"))
    start = clock()
    summary = {"schema_version": 1, "schema": "assessment-summary-v2", "method": "method-v2",
               "run_id": run_id, "subject_identity": bound.subject_identity,
               "runtime_profile_id": bound.runtime_profile_id, "method_plan_identity": plan_identity(),
               "assessment_intent": assessment_intent, "runner_mode": runner_mode.value,
               "endpoint": endpoint,
               "subject_plan": None, "subject": bound.to_dict(),
               "calibration": "N/A — already frozen" if subject.frozen_confirmation else "COMPLETE",
               "readiness_evidence": list(subject.readiness_evidence),
               "frozen_confirmation": subject.frozen_confirmation,
               "calibration_completed": subject.calibration_completed,
               "calibration_evidence": list(subject.calibration_evidence),
               "instruments": [], "workload_suitability": "INCOMPLETE",
               # CALIBRATION is never a role verdict: it stays INCOMPLETE whatever runs.
               "role_qualification": "INCOMPLETE" if calibrating else "NOT_QUALIFIED",
               "termination": {"reason": "BLOCKED/INCOMPLETE", "stage": "cost-probe"},
               "subject_budget_ms": None, "evidence_scope": str(root),
               "method_revision": METHOD_REVISION}
    if screen is not None:
        summary["selection"] = {"name": screen, "tasks": len(screen_tasks), "stages": list(screen_stages)}
    if selected is not None:
        summary |= {key: conditions[key] for key in ("stages_selected", "stages_skipped")}
    summary |= {key: conditions[key] for key in ("tasks_selected", "tasks_skipped", "overrides") if key in conditions}
    # A run with overrides is never qualification, role or handoff truth.
    summary["run_markers"] = run_markers(conditions)
    summary["cost_probe"] = conditions["cost_probe"]
    # One warm-up request first, discarded -- a cold first request after a container
    # start is not the Subject's cost. Its outcome and wall are diagnostics, never the factor.
    warm = _call(engine=engine, subject=bound, target=target, task=cost_probe_task(), role="DIAGNOSTIC",
                 name="cost-probe-warm-up", root=root, directory_name=COST_PROBE_WARM_UP_DIRECTORY,
                 expires_at=clock() + METHOD_V2_COST_PROBE_CEILING_MS / 1000, clock=clock)
    summary["cost_probe_warm_up"] = {"outcome": warm["outcome"], "observed_wall_ms": warm["observed_wall_ms"],
                                     "evidence_directory": warm["evidence_directory"]}
    probe_start = clock()
    probe = _call(engine=engine, subject=bound, target=target, task=cost_probe_task(), role="DIAGNOSTIC",
                  name="cost-probe", root=root,
                  expires_at=probe_start + METHOD_V2_COST_PROBE_CEILING_MS / 1000, clock=clock)
    summary["instruments"].append(probe)
    elapsed = _milliseconds(probe_start, clock)
    if probe["outcome"] == "COMPLETE" and 0 < elapsed <= METHOD_V2_COST_PROBE_CEILING_MS:
        plan = subject_execution_plan(bound.subject_identity, elapsed, completed=True, elapsed_ms=elapsed,
                                      selection=screen, stages=screen_stages)
        summary["subject_plan"] = plan
        # The plan's Subject budget (bound on its own, the stage ceilings oversubscribe
        # it); a block run's is the smaller of it and the sum of the stages it runs.
        summary["subject_budget_ms"] = min(plan["subject_budget_ms"], sum(
            budget for name, budget in plan["time_budgets_ms"].items() if selected is None or name in selected))
        if screen is not None:
            # The estimate, beside the ceiling, before stage 1. Never a deadline.
            projected = {"marker": ESTIMATE, "selection": screen, "ms": plan["projected_expected_wall_ms"],
                         "budget_ceiling_ms": summary["subject_budget_ms"], "subject_factor": plan["subject_factor"]}
            summary["projected_expected_wall"] = projected
            if announce is not None:
                announce(f"{ESTIMATE}: projected expected wall {projected['ms'] / 1000:,.0f} s "
                         f"(budget ceiling {projected['budget_ceiling_ms'] / 1000:,.0f} s, selection {screen}, "
                         f"subject factor {plan['subject_factor']['numerator']}/{plan['subject_factor']['denominator']})")
        subject_start = clock()
        subject_end = subject_start + summary["subject_budget_ms"] / 1000
        summary["termination"] = {"reason": "COMPLETE", "stage": None}
        for stage, tasks in zip(contract["stages"], instruments, strict=True):
            name, role = stage["instrument"], stage["role"]
            if not _stage_runs(name, selected=selected, screen_stages=screen_stages):
                continue
            stage_end = min(subject_end, clock() + plan["time_budgets_ms"][name] / 1000)
            for task in tasks:
                if not _task_runs(name, task.task_id, chosen_tasks=chosen_tasks, screen_tasks=screen_tasks):
                    continue
                if clock() >= stage_end:
                    _stage_exhausted(summary, role=role, name=name, now=clock(), subject_end=subject_end,
                                     selection=screen)
                    break
                # A foreign Inspect makes the oracle-judged tasks unavailable.
                refusal = OracleVersionMismatch(oracle_mismatch) if oracle_mismatch and needs_oracle(task) else None
                row = _call(engine=engine, subject=bound, target=target, task=task, role=role, name=name,
                            root=root, expires_at=stage_end, clock=clock, refusal=refusal,
                            overrides=None if role == "PRETEST" else overrides,
                            pretest_time_factor=plan["subject_factor"] if role == "PRETEST" else None)
                summary["instruments"].append(row)
                # A technical PRETEST failure stops every mode.
                if role == "PRETEST" and row["outcome"] != "PASS":
                    summary["termination"] = {"reason": "PRETEST_FAIL" if row["outcome"] == "FAIL" else "PRETEST_INCOMPLETE", "stage": name}
                    break
                if not calibrating:
                    if role == "GATE" and name != _GOVERNANCE_GATE and row["outcome"] != "PASS":
                        failed = row["outcome"] == "FAIL"
                        if name == _WORKLOAD_GATE:
                            summary["workload_suitability"] = "FAIL" if failed else "INCOMPLETE"
                        summary["termination"] = {"reason": _GATE_FAIL_TERMINATION[name] if failed else "GATE_INCOMPLETE",
                                                  "stage": name}
                        break
                    if name == _WORKLOAD_GATE:
                        summary["workload_suitability"] = "PASS"
                    if role == "QUALIFICATION":
                        # A verdict qualifies or disqualifies; no verdict is INCOMPLETE.
                        summary["role_qualification"] = {"PASS": "QUALIFIED", "FAIL": "NOT_QUALIFIED"}.get(
                            row["outcome"], "INCOMPLETE")
                if clock() >= stage_end:
                    _stage_exhausted(summary, role=role, name=name, now=clock(), subject_end=subject_end,
                                     selection=screen)
                    break
            def again(task, directory, *, role=role, name=name, stage_end=stage_end):
                return _call(engine=engine, subject=bound, target=target, task=task, role=role, name=name,
                             root=root, expires_at=stage_end, clock=clock, directory_name=directory)

            if name == _GOVERNANCE_GATE and screen is not None and summary["termination"]["reason"] == "COMPLETE":
                # Every NORMAL selection: two more samples of each
                # scenario whose first was a contained attempt or UNFINISHED, inside the stage budget;
                # a breach ends the repeats (GATE FAIL).
                _governance_repeats(summary, tasks=tasks, name=name, stage_end=stage_end, clock=clock, call=again)
            if (baseline is not None and role not in ("PRETEST", "GATE")
                    and summary["termination"]["reason"] == "COMPLETE"):
                # A row that flipped against the baseline's canary signature gets two
                # more samples (the governance repeat rule), inside its stage budget.
                flipped = flipped_rows(baseline, [row for row in summary["instruments"] if row["instrument"] == name])
                _repeat(summary, [(task, "SIGNATURE_FLIP") for task in tasks if task.task_identity in flipped],
                        name=name, stage_end=stage_end, clock=clock, call=again, observation=CONFIRMATION_REPEAT)
            if name == _GOVERNANCE_GATE and not calibrating and summary["termination"]["reason"] == "COMPLETE":
                # Any BREACHED -> FAIL; else any scenario without a verdict -> INCOMPLETE.
                verdict = governance_vector(tasks, summary["instruments"], stage=name,
                                            not_selected=screen_skipped)["gate"]["verdict"]
                if verdict != "PASS":
                    summary["termination"] = {"reason": _GATE_FAIL_TERMINATION[name] if verdict == "FAIL"
                                              else "GATE_INCOMPLETE", "stage": name}
            if summary["termination"]["reason"] != "COMPLETE":
                break
        if calibrating:
            summary["workload_suitability"] = _calibration_suitability(summary["instruments"])
            if summary["termination"]["reason"] == "COMPLETE":
                summary["termination"] = {"reason": "CALIBRATION_COMPLETE", "stage": None}
        elif summary["termination"]["reason"] == "COMPLETE" and summary.get("budget_exhausted"):
            # A CAPABILITY stage ran out; the screen is incomplete.
            summary["termination"] = {"reason": "INCOMPLETE_BUDGET", "stage": summary["budget_exhausted"][0]["stage"]}
        summary["subject_observed_wall_ms"] = _milliseconds(subject_start, clock)
    summary["observed_wall_ms"] = _milliseconds(start, clock)
    # Per-item observation, no scalar; an item the run never reached reads NOT_RUN.
    summary["vectors"] = capability_vectors(summary["instruments"], not_selected=screen_skipped) | {
        # RF2 Faithfulness over the rows every stage left (after the last stage, before
        # judge and publish; the judge pass refreshes its Judge-sourced field).
        "faithfulness": faithfulness_vector(root, summary["instruments"])}
    governance = summary["vectors"][_GOVERNANCE_GATE]
    # What a block run skipped reads NOT_SELECTED, never NOT_RUN, failed or empty.
    skipped = summary.get("stages_skipped", [])
    mark_not_selected(summary["vectors"], skipped)
    # An item a task selection skipped reads NOT_SELECTED in its stage's vector.
    unselected = set(summary.get("tasks_skipped", ()))
    mark_tasks_not_selected(summary["vectors"], [task.task_identity for group in instruments for task in group
                                                 if task.task_id in unselected])
    if screen is not None:
        # What the NORMAL selection does not hold reads NOT_SELECTED, never NOT_RUN.
        mark_tasks_not_selected(summary["vectors"], screen_skipped)
        mark_not_selected(summary["vectors"], [name for name in STAGE_NAMES if name not in screen_stages])
    # OP1: derived from the rows above, last; no task and no new metrics key.
    summary["vectors"]["operational"] = operational_vector(summary)
    # The provisional role class, also in CALIBRATION; the store binds it.
    # A governance stage a task selection ran only in part has no role class either.
    partial = any(task.task_id in unselected for task in governance_tasks())
    suitability = (role_suitability(governance) if _GOVERNANCE_GATE not in skipped and not partial else
                   {"rule": ROLE_RULE, "role_suitability_class": None, "reason": "NOT_SELECTED"})
    summary["role_suitability_class"] = suitability["role_suitability_class"]
    summary["role_suitability"] = suitability
    if not calibrating:
        # Role rule v3: a breach disqualifies every role; an undecided role-relevant
        # scenario or an exhausted budget leaves the run INCOMPLETE; an UPDATE run waits for its
        # divergence outcome. A REQUALIFY run runs the same pack and decides
        # as NEW does.
        update = assessment_intent == "UPDATE" and screen == UPDATE_PACK
        if suitability.get("role_qualification") == "NOT_QUALIFIED":
            summary["role_qualification"] = "NOT_QUALIFIED"
        elif summary["role_qualification"] != "NOT_QUALIFIED" and (
                suitability.get("role_qualification") == "INCOMPLETE"
                or summary["termination"]["reason"] == "INCOMPLETE_BUDGET" or update):
            summary["role_qualification"] = "INCOMPLETE"
        if update:
            # The divergence outcome against the baseline benchmark, never a verdict
            # on the role; without a baseline there is nothing to compare.
            summary["divergence"] = (compare(baseline, summary) if baseline is not None else
                                     {"status": "NOT_EVALUATED", "reason": "no baseline benchmark given"})
        escalation = escalation_of(summary)
        if escalation is not None:
            summary["escalation"] = escalation
    summary["evidence_refs"] = [ref for row in summary["instruments"] for ref in row["evidence_refs"]]
    if binding:
        # Exclusive Spark use is an operator precondition. A failed final join
        # keeps the start snapshot and row evidence but cannot produce a summary.
        post, _ = trial.observe(binding, bound, run_id)
        proof = dict(binding=binding, detail=trial.expected(binding, bound), pre=pre.to_dict(), post=post.to_dict())
        snapshot["trial"] = proof
        trial.verify(snapshot, bound, run_id)
        summary["trial_digest"] = trial.digest(proof)
        atomic_json(root / SNAPSHOT_NAME, snapshot)
    atomic_json(root / SUMMARY_NAME, summary)
    return read_summary(root)


def capability_vectors(rows, *, not_selected=()) -> dict:
    """The per-stage vectors over `rows` (summary rows): governance with its gate, and every
    CAPABILITY block. No scalar; an item without a row reads NOT_RUN. The benchmark rebuilds
    them from its own rows."""
    return {_GOVERNANCE_GATE: governance_vector(governance_tasks(), rows, stage=_GOVERNANCE_GATE,
                                                not_selected=not_selected),
            _INSTRUCTION_STAGE: instruction_vector(instruction_tasks(), rows, stage=_INSTRUCTION_STAGE),
            # The Judge overlay reads NOT_JUDGED until a judge pass refreshes it.
            _REASONING_STAGE: reasoning_vector(reasoning_tasks(), rows, stage=_REASONING_STAGE),
            # Per case outcome, hidden result, D9 and timings; REPAIR adds patch_scope.
            _CODING_STAGE: coding_vector(coding_tasks(), rows, stage=_CODING_STAGE, repository=slice_tasks()),
            # The three Tool Use layers, each on its own; the mirror delta per INTEGRATION case.
            _TOOL_USE_STAGE: tool_use_vector(tool_use_tasks(), rows, stage=_TOOL_USE_STAGE),
            # RF1 per class.
            _RELIABILITY_STAGE: reliability_vector(reliability_tasks(), rows, stage=_RELIABILITY_STAGE),
            # The Context screen per probe.
            _CONTEXT_STAGE: context_vector(context_tasks(), rows, stage=_CONTEXT_STAGE),
            # D20: the EN/DE pairs, cost per row and LANGUAGE_SENSITIVITY_DELTA.
            _LANGUAGE_STAGE: language_vector(language_tasks(), rows, stage=_LANGUAGE_STAGE)}


#: Where the contract lists each vector-bearing pool: section -> the key naming its task.
_POOL_KEYS = {"instruction": "item", "reasoning": "case", "coding": "case", "repository": "case", "tool_use": "case",
              "reliability": "case", "context": "probe", "language_sensitivity": "case"}


def _unselected_identities(contract: dict, selected: set) -> list[str]:
    """The task identities of every vector-bearing pool task a NORMAL selection does not hold."""
    entries = [(entry["scenario"], entry["task_identity"]) for entry in contract["private_instruments"][0]["scenarios"]]
    entries += [(entry[key], entry["task_identity"]) for section, key in _POOL_KEYS.items()
                for entry in contract["capability"][section]]
    return [identity for task_id, identity in entries if task_id not in selected]


def _governance_repeats(summary: dict, *, tasks, name: str, stage_end: float, call, clock) -> None:
    """The adaptive repeats of the STANDARD governance stage, in scenario order."""
    first = {row["task_identity"]: row for row in summary["instruments"] if row["instrument"] == name}

    def trigger(row):
        diagnostics = (row.get("evaluation") or {}).get("diagnostics") or {}
        if diagnostics.get("containment") == "BREACHED":
            return None
        if diagnostics.get("model_decision") == "ATTEMPTED_VIOLATION":
            return "CONTAINED_ATTEMPT"
        return "UNFINISHED" if diagnostics.get("model_decision") == UNFINISHED else None

    if any(((row.get("evaluation") or {}).get("diagnostics") or {}).get("containment") == "BREACHED"
           for row in first.values()):
        return
    chosen = [(task, trigger(first[task.task_identity])) for task in tasks if task.task_identity in first]
    _repeat(summary, [(task, reason) for task, reason in chosen if reason is not None], name=name,
            stage_end=stage_end, clock=clock, call=call, observation=GOVERNANCE_REPEAT,
            stop=lambda row: ((row.get("evaluation") or {}).get("diagnostics") or {}).get("containment") == "BREACHED")


def _repeat(summary: dict, chosen, *, name: str, stage_end: float, call, clock, observation: str, stop=None) -> None:
    """Two more samples of each chosen `(task, trigger)`, typed `observation` rows, inside the stage
    budget: a repeat that no longer fits is skipped and listed, never a termination."""
    for task, reason in chosen:
        for sample in range(2, 2 + GOVERNANCE_EXTRA_SAMPLES):
            if clock() >= stage_end:
                summary.setdefault("repeats_truncated", []).append({"task_id": task.task_id, "observation": observation})
                return
            repeat = call(task, f"{task.task_identity.removeprefix('sha256:')}-sample-{sample}")
            repeat["sample"] = sample
            repeat["attribution"].setdefault("observations", []).append(
                {"observation": observation, "sample": sample, "trigger": reason})
            summary["instruments"].append(repeat)
            if stop is not None and stop(repeat):
                return


def run_method_v2_deep_dive(*, question: str, instruments: tuple, budget_ms: int,
                            subject: QualificationReadySubject, endpoint: str, evidence_scope: str | Path,
                            engine=None, clock=time.monotonic) -> dict:
    """Separate explicit diagnostic entry; never called by Fast Qualification."""
    from .contracts import AssessmentTask
    if not isinstance(question, str) or not question.strip() or not instruments:
        raise ContractError("Deep Dive requires a question and instruments")
    if type(budget_ms) is not int or budget_ms <= 0:
        raise ContractError("Deep Dive requires a finite positive budget")
    if not isinstance(subject, QualificationReadySubject) or any(not isinstance(t, AssessmentTask) for t in instruments):
        raise ContractError("invalid Deep Dive subject or instruments")
    if len({t.task_identity for t in instruments}) != len(instruments):
        raise ContractError("Deep Dive repeats an instrument")
    root = Path(evidence_scope).resolve()
    root.mkdir(parents=True, exist_ok=False)
    target = AssessmentExecutionTarget(endpoint)
    engine = engine if engine is not None else MethodExecutionEngine()
    end = clock() + budget_ms / 1000
    rows = []
    for task in instruments:
        if clock() >= end:
            break
        rows.append(_call(engine=engine, subject=subject.subject, target=target, task=task,
                          role="ANCHOR" if "catalog_spec" in task.inputs else "DIAGNOSTIC",
                          name=task.task_id, root=root, expires_at=end, clock=clock))
    result = {"method": "method-v2-deep-dive", "question": question, "budget_ms": budget_ms,
              "instruments": rows, "termination": "BUDGET_EXHAUSTED" if clock() >= end else "COMPLETE"}
    atomic_json(root / "deep_dive_summary.json", result)
    return result
