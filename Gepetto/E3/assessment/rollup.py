# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Dimension Rollup"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentDimensionRollup"
# FilePath: "Gepetto/E3/assessment/rollup.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One verdict, fixed metric keys and one line of reasoning per (dimension, output_mode)."
# DocID: "bl134-assessment-dimension-rollup-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentMeasurementRecords"]
# DependsOn: []
# ---

"""Roll a run's task outcomes up into one verdict per (dimension, output_mode).

Pure values in, pure values out: no I/O, no store, no engine. The unit is the
PAIR, not the dimension, because a STRUCTURED task can fail on shape alone and
collapsing it into its dimension's FREE result hides exactly that.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from .inventory import TaskClassification
from .records import DimensionOutcome, Verdict

# THE THREE FIXED METRIC KEYS. The ledger reads these names verbatim; a rollup
# that emits anything else renders as MISSING in every row, which is the visible
# failure mode and the reason these are constants rather than f-strings at the
# call site. `test_rollup.py` pins them against the ledger's own constants so the
# two cannot drift apart silently.
THROUGHPUT_METRIC = "tokens_per_second"
TTCR_METRIC = "ttcr_seconds"
CAP_RATE_METRIC = "completion_cap_rate"
ROLLUP_METRIC_KEYS = (THROUGHPUT_METRIC, TTCR_METRIC, CAP_RATE_METRIC)

# Reported alongside the three, so a rolled-up outcome is never metric-less even
# when nothing measurable came back. These are descriptive, not the ledger's.
TASK_COUNT_METRIC = "task_count"
PASS_RATE_METRIC = "pass_rate"
# Upstream numbers live under their own key: never mistakable for a Gepetto
# measurement, and never able to collide with the three fixed ledger names.
UPSTREAM_METRICS_KEY = "upstream"


class AssessmentRollupError(ValueError):
    """A run's outcomes cannot be rolled up into dimension verdicts."""


@dataclass(frozen=True, slots=True)
class TaskRollupInput:
    """One task's contribution to its (dimension, output_mode) group.

    Deliberately engine-neutral: a private task fills it from its Gepetto
    evaluation and measurement, a standardized one from the upstream scorer's
    numbers, and the rollup does not need to know which it is looking at.

    `capped` is an OPERATIONAL observation. It is carried so the cap RATE can be
    reported, and it is read nowhere else -- see `_verdict`.
    """

    dimension: str
    output_mode: str
    task_id: str
    passed: bool | None
    capped: bool
    private: bool = True
    upstream_metrics: Mapping[str, Any] | None = None
    output_tokens: int | None = None
    working_time_seconds: float | None = None
    ttcr_seconds: float | None = None

    def __post_init__(self) -> None:
        for field in ("dimension", "output_mode", "task_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise AssessmentRollupError(f"rollup {field} must be a non-empty string")
        if self.passed is not None and type(self.passed) is not bool:
            raise AssessmentRollupError("rollup passed must be a bool or None")
        if type(self.capped) is not bool:
            raise AssessmentRollupError("rollup capped must be a bool")
        if type(self.private) is not bool:
            raise AssessmentRollupError("rollup private must be a bool")
        # A standardized task never carries a Gepetto verdict -- WO-7-A split
        # those authorities, and a catalog entry arriving here with a pass/fail
        # means the inventory and the run disagree about what it is.
        if not self.private and self.passed is not None:
            raise AssessmentRollupError(
                f"catalog task {self.task_id!r} carries a Gepetto pass/fail "
                "verdict; a standardized task is measured upstream and judged "
                "by nobody here"
            )

    @property
    def key(self) -> tuple[str, str]:
        return (self.dimension, self.output_mode)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _throughput(items: tuple[TaskRollupInput, ...]) -> float | None:
    """Tokens per second over the group, or None when nothing measurable exists.

    Summed rather than averaged per task: a group's throughput is the tokens it
    produced over the time it spent producing them, and averaging per-task rates
    would let one very short task dominate the number.
    """
    tokens = 0.0
    seconds = 0.0
    measured = False
    for item in items:
        count = _finite(item.output_tokens)
        duration = _finite(item.working_time_seconds)
        if count is None or duration is None or duration <= 0:
            continue
        tokens += count
        seconds += duration
        measured = True
    if not measured or seconds <= 0:
        return None
    return tokens / seconds


def _mean_ttcr(items: tuple[TaskRollupInput, ...]) -> float | None:
    values = [
        value
        for value in (_finite(item.ttcr_seconds) for item in items)
        if value is not None
    ]
    if not values:
        return None
    return sum(values) / len(values)


def _cap_rate(items: tuple[TaskRollupInput, ...]) -> float | None:
    if not items:
        return None
    return sum(1 for item in items if item.capped) / len(items)


def _verdict(items: tuple[TaskRollupInput, ...]) -> Verdict:
    """The verdict, from pass/fail and from NOTHING else.

    Capping is not consulted here, on purpose. A completion cap is an operational
    fact about how the run was driven, not a statement about the model's
    capability, and letting it move a verdict would turn a budget decision into
    a quality judgement. It is reported as its own rate and stops there.

    WHETHER A CELL IS CATALOG-ONLY IS READ OFF THE INVENTORY, never chosen per
    run. `private` comes from `TaskInventoryEntry.classification`, so a cell is
    OBSERVED_UPSTREAM because the frozen portfolio put no private task in it --
    not because this particular run happened to produce no verdict for it. The
    difference matters: the second reading would silently downgrade a cell whose
    private task merely failed to execute.
    """
    private = [item for item in items if item.private]
    if not private:
        return Verdict.OBSERVED_UPSTREAM
    scored = [item.passed for item in private if item.passed is not None]
    if not scored:
        return Verdict.UNRECORDED
    if any(value is False for value in scored):
        return Verdict.FAIL
    return Verdict.PASS


def _rationale(
    items: tuple[TaskRollupInput, ...], verdict: Verdict, cap_rate: float | None
) -> str:
    """One line, naming what drove the verdict and what merely accompanied it."""
    if verdict is Verdict.OBSERVED_UPSTREAM:
        names = ", ".join(sorted(item.task_id for item in items))
        return (
            f"{len(items)} standardized task(s) measured upstream and not judged "
            f"by Gepetto: {names}"
        )
    if verdict is Verdict.UNRECORDED:
        return f"{len(items)} task(s) ran with no recorded pass/fail outcome"
    failed = sorted(item.task_id for item in items if item.passed is False)
    capped = "" if cap_rate is None else f", cap rate {cap_rate:.2f} (not scored)"
    if verdict is Verdict.FAIL:
        return f"{len(failed)} of {len(items)} task(s) failed: {', '.join(failed)}{capped}"
    return f"all {len(items)} task(s) passed{capped}"


def roll_up_dimensions(
    items: Iterable[TaskRollupInput],
) -> tuple[DimensionOutcome, ...]:
    """One `DimensionOutcome` per (dimension, output_mode), sorted and complete.

    A metric that could not be measured is OMITTED rather than reported as a
    zero. The ledger renders an omitted key as MISSING on a non-legacy row,
    which is the honest answer; a zero would read as a measurement.
    """
    grouped: dict[tuple[str, str], list[TaskRollupInput]] = {}
    for item in items:
        if not isinstance(item, TaskRollupInput):
            raise AssessmentRollupError("rollup inputs must be TaskRollupInput values")
        grouped.setdefault(item.key, []).append(item)
    if not grouped:
        raise AssessmentRollupError("a rollup needs at least one task outcome")

    outcomes: list[DimensionOutcome] = []
    for key in sorted(grouped):
        group = tuple(grouped[key])
        verdict = _verdict(group)
        cap_rate = _cap_rate(group)
        metrics: dict[str, Any] = {
            TASK_COUNT_METRIC: len(group),
        }
        throughput = _throughput(group)
        if throughput is not None:
            metrics[THROUGHPUT_METRIC] = throughput
        ttcr = _mean_ttcr(group)
        if ttcr is not None:
            metrics[TTCR_METRIC] = ttcr
        if cap_rate is not None:
            metrics[CAP_RATE_METRIC] = cap_rate
        # THE STANDARDIZED HALF OF THE CELL, WHATEVER THE CELL'S VERDICT IS.
        # BL-134 AP-10-P WO-19. This used to live inside the OBSERVED_UPSTREAM
        # branch, which coupled two orthogonal questions: a verdict answers how
        # the dimension is JUDGED, an upstream metric answers what was MEASURED.
        # A cell holding both a private and a standardized task earns a Gepetto
        # verdict (D3, unchanged and correct) and therefore left the upstream
        # branch -- taking the measurement with it. Measured on the real ocicek
        # run: truthfulqa 0.9 and bfcl 0.7 were recorded by the run, landed in
        # dimensions that also hold private tasks, and reached no record at all.
        # That is half the external portfolio, and it is the evidence four
        # builds are compared on.
        #
        # Only non-private entries contribute, so a cell with no standardized
        # task has nothing here and the key is absent -- absence stays absence.
        # For an OBSERVED_UPSTREAM cell the filter is a no-op, because such a
        # cell may hold no private entry at all (asserted below), so those
        # records are byte-identical to what they were.
        upstream = {
            item.task_id: dict(item.upstream_metrics or {})
            for item in group
            if not item.private
        }
        if verdict is Verdict.UNRECORDED:
            # An UNRECORDED outcome may carry no metrics at all: a measurement
            # that never happened has no numbers, and `DimensionOutcome` refuses
            # the combination outright. Nothing measured it, so there is no
            # upstream block either.
            metrics = {}
        else:
            if verdict is not Verdict.OBSERVED_UPSTREAM:
                scored = [
                    item for item in group if item.private and item.passed is not None
                ]
                metrics[PASS_RATE_METRIC] = (
                    sum(1 for item in scored if item.passed) / len(scored)
                )
            if upstream:
                # Kept under its own key so it can never be mistaken for a
                # Gepetto measurement and can never collide with the three fixed
                # names the ledger reads -- which matters more now that the key
                # can sit beside a `pass` verdict and a `pass_rate`.
                metrics[UPSTREAM_METRICS_KEY] = upstream

        # Both directions of the inventory/run contradiction, stated rather than
        # relied upon: the rule above cannot produce either, and if it ever does
        # the cause is a disagreement about what the inventory says a cell is.
        has_private = any(item.private for item in group)
        if verdict is Verdict.OBSERVED_UPSTREAM and has_private:
            raise AssessmentRollupError(
                f"cell {key} holds a private entry and cannot be "
                "observed_upstream; the inventory and the run disagree"
            )
        if verdict in (Verdict.PASS, Verdict.FAIL) and not has_private:
            raise AssessmentRollupError(
                f"cell {key} holds no private entry and cannot carry a Gepetto "
                "verdict; the inventory and the run disagree"
            )
        outcomes.append(
            DimensionOutcome(
                dimension=key[0],
                output_mode=key[1],
                verdict=verdict,
                metrics=metrics,
                rationale=_rationale(group, verdict, cap_rate),
            )
        )
    return tuple(outcomes)


def rollup_from_run(
    *,
    entries: Mapping[str, Any],
    evaluations: Mapping[str, Any],
    measurements: Mapping[str, Any],
    catalog_summaries: Iterable[Any] = (),
) -> tuple[DimensionOutcome, ...]:
    """Build the rollup inputs from one run's own outputs, then roll them up.

    `entries` maps task id to its `TaskInventoryEntry`, which is where the
    dimension and the output mode live; `evaluations` and `measurements` are the
    Gepetto-private halves keyed the same way; `catalog_summaries` are the
    standardized tasks' upstream numbers. Nothing here re-scores anything -- the
    verdicts already exist, and this only groups them.
    """
    items: list[TaskRollupInput] = []
    for task_id, evaluation in evaluations.items():
        entry = entries.get(task_id)
        if entry is None:
            raise AssessmentRollupError(f"no inventory entry for task {task_id!r}")
        measurement = measurements.get(task_id)
        if measurement is None:
            raise AssessmentRollupError(f"no measurement for task {task_id!r}")
        origin = getattr(evaluation.failure_origin, "value", None)
        items.append(
            TaskRollupInput(
                dimension=entry.task.dimension,
                output_mode=entry.output_mode.value,
                task_id=task_id,
                passed=bool(measurement.task_success),
                capped=origin == "completion_cap",
                private=entry.classification is TaskClassification.PRIVATE,
                output_tokens=measurement.output_tokens,
                working_time_seconds=measurement.working_time_seconds,
                ttcr_seconds=measurement.ttcr_seconds,
            )
        )
    for summary in catalog_summaries:
        entry = entries.get(summary.task_id)
        if entry is None:
            raise AssessmentRollupError(
                f"no inventory entry for catalog task {summary.task_id!r}"
            )
        capped = _finite(summary.n_capped)
        items.append(
            TaskRollupInput(
                dimension=entry.task.dimension,
                output_mode=entry.output_mode.value,
                task_id=summary.task_id,
                # An upstream metric is a number, not a Gepetto verdict. The
                # standardized half of the matrix contributes its cap and timing
                # facts and leaves the pass/fail column to the private tasks.
                passed=None,
                capped=bool(capped) if capped is not None else False,
                private=entry.classification is TaskClassification.PRIVATE,
                upstream_metrics=getattr(summary, "metrics", None),
            )
        )
    return roll_up_dimensions(items)
