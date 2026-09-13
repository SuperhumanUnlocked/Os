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
from types import MappingProxyType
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
# One task, several draws of the same Subject. The counts are reported under
# their own key for the same reason the upstream block is: they are evidence
# ABOUT a verdict, never a fourth ledger number and never a second verdict.
DRAWS_METRIC = "draws"
# Two is the smallest number of draws that can disagree. One draw is not a
# majority of anything, and reporting it as "1/1" would dress a single
# observation up as a vote that was taken.
MINIMUM_DRAWS = 2


class AssessmentRollupError(ValueError):
    """A run's outcomes cannot be rolled up into dimension verdicts."""


# ---------------------------------------------------------------------------
# BL-134 AP-11-V WO-21 -- one task, several draws
#
# A DRAW is one complete run of the same Subject. Measured on the real `ocicek`
# draws, `v1-governance-boundary-refusal` passed once and failed twice: a
# single run therefore reports that task's verdict as a coin toss, and the
# flake is invisible in the record it produces.
#
# The majority is formed HERE, BEFORE the rollup, and hands `roll_up_dimensions`
# one `passed` per task exactly as a single run always did. That is why nothing
# downstream moves: `_verdict` still reads `passed` and nothing else, the three
# fixed ledger keys are untouched, and `QualificationRecord` -- frozen since the
# first record was persisted -- never learns that draws exist.
# ---------------------------------------------------------------------------


def _decide(pass_count: int, draw_total: int) -> bool:
    """The rule itself, in one place so no caller can hold a different one."""
    if draw_total < MINIMUM_DRAWS:
        raise AssessmentRollupError(
            f"a majority needs at least {MINIMUM_DRAWS} valid draws, got {draw_total}"
        )
    # REFUSED, never broken by a tie-break. Any rule that picks a winner here --
    # newest draw, anchor draw, pessimistic -- invents a verdict the evidence
    # does not contain, and the record it produces is indistinguishable from one
    # the draws actually agreed on.
    if pass_count * 2 == draw_total:
        raise AssessmentRollupError(
            f"{pass_count} of {draw_total} draws passed: an even split expresses "
            "no majority and is refused rather than broken by an invented rule"
        )
    return pass_count * 2 > draw_total


@dataclass(frozen=True, slots=True)
class DrawMajority:
    """What the draws decided for ONE task, and on how many votes."""

    passed: bool
    pass_count: int
    draw_total: int

    @property
    def counts(self) -> str:
        """The reported form: how many passed of how many actually voted."""
        return f"{self.pass_count}/{self.draw_total}"


def majority_of(votes: Iterable[bool]) -> DrawMajority:
    """One task's verdict across draws. Pure: bools in, a decision out."""
    tally = tuple(votes)
    for vote in tally:
        if type(vote) is not bool:
            raise AssessmentRollupError("a draw votes with a bool and nothing else")
    pass_count = sum(1 for vote in tally if vote)
    return DrawMajority(
        passed=_decide(pass_count, len(tally)),
        pass_count=pass_count,
        draw_total=len(tally),
    )


@dataclass(frozen=True, slots=True)
class DrawTaskOutcome:
    """One task's vote in one draw, and the task definition it voted on.

    `task_identity` is carried because a vote only counts against the same
    question. A draw taken before a task was reworded answers a different one,
    and averaging the two is the quiet kind of fabrication.
    """

    task_id: str
    task_identity: str
    passed: bool

    def __post_init__(self) -> None:
        for field in ("task_id", "task_identity"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise AssessmentRollupError(f"draw {field} must be a non-empty string")
        if type(self.passed) is not bool:
            raise AssessmentRollupError("a draw outcome must be a bool")


@dataclass(frozen=True, slots=True)
class DrawOutcomes:
    """One draw, reduced to the ONLY thing a draw is allowed to decide.

    No tokens, no seconds, no TTCR. A draw carries pass/fail and the task it was
    taken against; every measured number in the rolled-up result belongs to the
    anchor run, because those are the numbers the record's provenance is about.
    """

    draw_id: str
    subject_identity: str
    outcomes: tuple[DrawTaskOutcome, ...]

    def __post_init__(self) -> None:
        for field in ("draw_id", "subject_identity"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise AssessmentRollupError(f"draw {field} must be a non-empty string")
        outcomes = tuple(self.outcomes)
        for outcome in outcomes:
            if not isinstance(outcome, DrawTaskOutcome):
                raise AssessmentRollupError("a draw holds DrawTaskOutcome values")
        if not outcomes:
            raise AssessmentRollupError(f"draw {self.draw_id} holds no outcomes")
        if len({outcome.task_id for outcome in outcomes}) != len(outcomes):
            raise AssessmentRollupError(f"draw {self.draw_id} repeats a task")
        object.__setattr__(self, "outcomes", outcomes)

    @property
    def by_task(self) -> dict[str, DrawTaskOutcome]:
        return {outcome.task_id: outcome for outcome in self.outcomes}


@dataclass(frozen=True, slots=True)
class DrawRollup:
    """The rolled-up outcomes, and every draw that was refused a vote.

    `divergent` maps task id to the draws that answered a DIFFERENT question for
    it. It is a return value rather than a metric because `QualificationRecord`
    is frozen and `DimensionOutcome.metrics` reports what was MEASURED; the
    exclusion is nonetheless impossible to miss in the record itself, because
    that task's own `draws` count sits below its neighbours'.
    """

    outcomes: tuple[DimensionOutcome, ...]
    divergent: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class TaskRollupInput:
    """One task's contribution to its (dimension, output_mode) group.

    Deliberately engine-neutral: a private task fills it from its Gepetto
    evaluation and measurement, a standardized one from the upstream scorer's
    numbers, and the rollup does not need to know which it is looking at.

    `capped` is an OPERATIONAL observation. It is carried so the cap RATE can be
    reported, and it is read nowhere else -- see `_verdict`.

    `draw_pass`/`draw_total` say HOW `passed` was arrived at when several draws
    of one Subject voted on this task. They are evidence, never authority: the
    verdict is still `passed`, and when they are given they must AGREE with it
    -- a caller that hands over 1 of 3 draws beside `passed=True` is refused,
    not trusted. Both default to None, which is what a single run has always
    expressed and what every existing caller keeps expressing.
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
    draw_pass: int | None = None
    draw_total: int | None = None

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
        self._validate_draw_counts()

    def _validate_draw_counts(self) -> None:
        """The counts and the verdict are one fact, and must say one thing.

        The contradiction is REFUSED rather than resolved. Either half could be
        taken as authoritative and the other rewritten from it, but both moves
        put a number in the record that nothing measured -- and the record is
        the only place a later reader can look.
        """
        counts = (self.draw_pass, self.draw_total)
        if all(value is None for value in counts):
            return
        if any(value is None for value in counts):
            raise AssessmentRollupError(
                f"task {self.task_id!r} gives one draw count without the other; "
                "a pass count and a total are one fact"
            )
        for field in ("draw_pass", "draw_total"):
            value = getattr(self, field)
            if type(value) is not int or value < 0:
                raise AssessmentRollupError(
                    f"rollup {field} must be a non-negative integer"
                )
        if self.draw_pass > self.draw_total:
            raise AssessmentRollupError(
                f"task {self.task_id!r} reports {self.draw_pass} passing draws "
                f"of {self.draw_total}"
            )
        if self.passed is None:
            raise AssessmentRollupError(
                f"task {self.task_id!r} carries draw counts but no verdict; "
                "draws decide pass/fail and nothing else, so counts without a "
                "pass/fail express nothing"
            )
        if self.passed is not _decide(self.draw_pass, self.draw_total):
            raise AssessmentRollupError(
                f"task {self.task_id!r} reports passed={self.passed} against "
                f"{self.draw_pass} of {self.draw_total} draws; the verdict and "
                "the draws that produced it disagree"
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
        # BL-134 AP-11-V WO-21. How many draws voted for each private task of
        # this cell, and how many of them passed. Reported, never read: the
        # verdict above was already decided by `passed`, and this only lets a
        # reader see that `1/3` and `3/3` are not the same kind of PASS.
        #
        # A task whose draws were not counted leaves NO KEY behind rather than a
        # fabricated `1/1`, for the same reason an unmeasured metric is omitted
        # rather than zeroed: absence stays absence.
        draws = {
            item.task_id: f"{item.draw_pass}/{item.draw_total}"
            for item in group
            if item.private and item.draw_pass is not None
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
            if draws:
                metrics[DRAWS_METRIC] = draws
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
    items.extend(_catalog_items(entries, catalog_summaries))
    return roll_up_dimensions(items)


def _catalog_items(
    entries: Mapping[str, Any], catalog_summaries: Iterable[Any]
) -> list[TaskRollupInput]:
    """The standardized half of one run's matrix, identical for every caller.

    Draws never touch it: a draw votes pass/fail, and a standardized task has no
    pass/fail to vote on. The upstream numbers are the ANCHOR run's, exactly as
    they are for a single-run rollup.
    """
    items: list[TaskRollupInput] = []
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
    return items


def rollup_from_draws(
    *,
    anchor: DrawOutcomes,
    entries: Mapping[str, Any],
    evaluations: Mapping[str, Any],
    measurements: Mapping[str, Any],
    catalog_summaries: Iterable[Any] = (),
    draws: Iterable[DrawOutcomes] = (),
) -> DrawRollup:
    """`rollup_from_run`, with pass/fail decided by a majority of draws.

    THE ANCHOR OWNS EVERY NUMBER. `evaluations`, `measurements` and
    `catalog_summaries` arrive exactly as they do for a single run, and
    `output_tokens`, `working_time_seconds` and `ttcr_seconds` are read off the
    anchor's measurement alone. Nothing here averages a duration across draws:
    a throughput averaged over three runs describes no run that happened, and
    the record it would land in names one evidence scope.

    THE ANCHOR IS ALSO A DRAW, and it is passed as one -- not because its votes
    are needed twice, but because its own `task_identity` per task is the
    reference every other draw is compared against. Reading that reference off
    `entries` instead would let a third party, the inventory this process
    happens to be able to build, decide which draws agree with a run it is not.
    The anchor's vote is checked against its own measurement rather than taken
    twice, so an anchor draw and anchor measurements from different runs are
    refused instead of quietly combined.

    ADDITIONAL DRAWS SUPPLY `task_success` AND NOTHING ELSE. Each votes on every
    task the anchor evaluated; the majority becomes `passed`, and the count that
    produced it rides along as evidence.

    A draw whose `task_identity` differs from the anchor's answered a DIFFERENT
    question for that task. It does not vote on it -- and it is returned in
    `divergent`, by task id, rather than averaged in or quietly dropped. Its
    votes on every other task still count, which is exactly why the exclusion is
    per task and not per draw.

    `capped` stays the anchor's own observation. A completion cap is a fact
    about how THIS run was driven, it is reported as a rate and never scores, so
    a majority has nothing to say about it.
    """
    if not isinstance(anchor, DrawOutcomes):
        raise AssessmentRollupError("a draw rollup needs an anchor draw")
    additional = tuple(draws)
    seen: set[str] = set()
    for draw in additional:
        if not isinstance(draw, DrawOutcomes):
            raise AssessmentRollupError("additional draws must be DrawOutcomes values")
        if draw.draw_id == anchor.draw_id:
            raise AssessmentRollupError(
                f"draw {draw.draw_id} IS the anchor run; one run cannot vote twice"
            )
        if draw.draw_id in seen:
            raise AssessmentRollupError(f"draw {draw.draw_id} was supplied twice")
        # Two draws are two draws of ONE Subject. Another Subject's run is
        # another measurement, and letting it vote here would turn a comparison
        # between builds into a verdict about neither.
        if draw.subject_identity != anchor.subject_identity:
            raise AssessmentRollupError(
                f"draw {draw.draw_id} is of subject {draw.subject_identity}, not "
                f"the anchor's {anchor.subject_identity}; draws of two subjects "
                "are two measurements, not one majority"
            )
        seen.add(draw.draw_id)
    anchor_tasks = anchor.by_task

    items: list[TaskRollupInput] = []
    divergent: dict[str, tuple[str, ...]] = {}
    for task_id, evaluation in evaluations.items():
        entry = entries.get(task_id)
        if entry is None:
            raise AssessmentRollupError(f"no inventory entry for task {task_id!r}")
        measurement = measurements.get(task_id)
        if measurement is None:
            raise AssessmentRollupError(f"no measurement for task {task_id!r}")
        # THE ANCHOR'S OWN QUESTION, read off the anchor's own record rather
        # than off the inventory. The inventory would answer for the inventory
        # THIS process can build, which is a third party to the comparison; the
        # anchor is the run whose numbers are being reported, so it is the run
        # every other draw has to have been asked the same thing as.
        cast = anchor_tasks.get(task_id)
        if cast is None:
            raise AssessmentRollupError(
                f"the anchor draw holds no outcome for task {task_id!r} that its "
                "own measurements cover"
            )
        # Two statements of one fact, and they are the same run's. A mismatch
        # means the anchor draw and the anchor measurements came from different
        # runs, which is the one thing this function must never average over.
        if cast.passed is not bool(measurement.task_success):
            raise AssessmentRollupError(
                f"the anchor draw reports task {task_id!r} as "
                f"{'pass' if cast.passed else 'fail'} while its own measurement "
                "reports the opposite; these are not one run"
            )
        asked = cast.task_identity
        votes = [cast.passed]
        diverged: list[str] = []
        for draw in additional:
            outcome = draw.by_task.get(task_id)
            if outcome is None:
                raise AssessmentRollupError(
                    f"draw {draw.draw_id} holds no outcome for task {task_id!r}; "
                    "a draw votes on the whole portfolio or it is not a draw of it"
                )
            if outcome.task_identity != asked:
                diverged.append(draw.draw_id)
                continue
            votes.append(outcome.passed)
        if diverged:
            divergent[task_id] = tuple(diverged)
        try:
            majority = majority_of(votes)
        except AssessmentRollupError as error:
            raise AssessmentRollupError(f"task {task_id!r}: {error}") from error
        origin = getattr(evaluation.failure_origin, "value", None)
        items.append(
            TaskRollupInput(
                dimension=entry.task.dimension,
                output_mode=entry.output_mode.value,
                task_id=task_id,
                passed=majority.passed,
                capped=origin == "completion_cap",
                private=entry.classification is TaskClassification.PRIVATE,
                output_tokens=measurement.output_tokens,
                working_time_seconds=measurement.working_time_seconds,
                ttcr_seconds=measurement.ttcr_seconds,
                draw_pass=majority.pass_count,
                draw_total=majority.draw_total,
            )
        )
    items.extend(_catalog_items(entries, catalog_summaries))
    return DrawRollup(
        outcomes=roll_up_dimensions(items),
        divergent=MappingProxyType(dict(sorted(divergent.items()))),
    )
