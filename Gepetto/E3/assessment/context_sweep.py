# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Context Sweep"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentContextSweep"
# FilePath: "Gepetto/E3/assessment/context_sweep.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Runs every declared context band and reports the usable one, plus what the ladder did."
# DocID: "bl134-assessment-context-sweep-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentTaskInventory", "Gepetto.E3.AssessmentScoring"]
# DependsOn: []
# ---

"""Run every declared context band and report the usable one.

A sweep is not a search. It does not look for a good setting, it walks a ladder
the operator declared and reports where the behaviour stops holding. That
distinction decides the result form: see `ContextSweepObservation` for why this
module does NOT emit a `CalibrationObservation`.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    canonical_json,
)
from .execution import AssessmentExecutionEngine, AssessmentExecutionTarget
from .inventory import ContextScaleSpec, private_task_entries, scale_context_task
from .records import EvaluationStatus
from .scoring import evaluate_task

CONTEXT_TASK_ID = "v1-context-distributed-facts"
MAX_BANDS = 6

# An OOM is recognised from the text the runtime produced, because that is the
# only place it appears: no engine on this boundary raises a typed
# out-of-memory. Deliberately narrow -- anything this does not match stays
# ERROR, which is the answer that claims less.
_OOM_MARKERS = re.compile(
    r"out of memory|oom[-_ ]?kill|cuda out of memory|kv[- ]?cache.*(exhaust|insufficient)"
    r"|insufficient memory|no space in kv",
    re.IGNORECASE,
)


class AssessmentSweepError(RuntimeError):
    """A context sweep could not be run as declared."""


class BandOutcome(StrEnum):
    """What one band did. NONE of these is a statement about the subject.

    `OOM` is a BAND result and only ever a band result -- see
    `ContextSweepObservation`. `ERROR` is the band that could not be measured
    for a reason that is not an out-of-memory: it is separated from `OOM`
    because the two say different things about the ladder, and lumping them
    together would let a flaky transport look like a memory ceiling.
    """

    PASS = "pass"
    FAIL = "fail"
    OOM = "oom"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ContextBand:
    """One declared rung of the ladder. BANDS ARE INPUT, never invented here.

    `ceiling` marks a band that is expensive enough to be worth running last.
    It changes the EXECUTION order and nothing else: the ladder keeps the order
    it was declared in, because that is the order "from below" is measured in.
    """

    spec: ContextScaleSpec
    ceiling: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.spec, ContextScaleSpec):
            raise AssessmentSweepError("a context band needs a ContextScaleSpec")
        if type(self.ceiling) is not bool:
            raise AssessmentSweepError("a context band's ceiling flag must be a bool")

    @property
    def scale_id(self) -> str:
        return self.spec.scale_id

    @property
    def repetitions(self) -> int:
        return self.spec.distractor_repetitions


@dataclass(frozen=True, slots=True)
class BandResult:
    """One band's measured result, and the evidence behind it."""

    scale_id: str
    distractor_repetitions: int
    rendered_characters: int
    outcome: BandOutcome
    ceiling: bool
    task_identity: str | None = None
    result_identity: str | None = None
    evaluation_identity: str | None = None
    detail: str | None = None

    @property
    def passed(self) -> bool:
        return self.outcome is BandOutcome.PASS

    def to_dict(self) -> dict[str, Any]:
        return {
            "ceiling": self.ceiling,
            "detail": self.detail,
            "distractor_repetitions": self.distractor_repetitions,
            "evaluation_identity": self.evaluation_identity,
            "outcome": self.outcome.value,
            "rendered_characters": self.rendered_characters,
            "result_identity": self.result_identity,
            "scale_id": self.scale_id,
            "task_identity": self.task_identity,
        }


@dataclass(frozen=True, slots=True)
class ContextSweepObservation:
    """What a sweep produced. A DEDICATED form, and not a `CalibrationObservation`.

    WHY NOT `CalibrationObservation` (WO-7-C1 item 6, checked explicitly).
    That contract is built for a SEARCH and every one of its load-bearing fields
    would have to be filled with something a sweep did not do:

    * `parameter_surface` + `candidate_setting` -- a search's admitted values and
      the one point it chose. A sweep chooses nothing; it reports a boundary. And
      `candidate_setting` must name a member of the surface, so a sweep in which
      no band passed could only be recorded by inventing a setting.
    * `target_criteria` -- a sweep has no target. It measures where behaviour
      stops holding, which is the question, not the acceptance bar.
    * `max_trials` / `trials_used`, `max_seconds` / `seconds_used` -- budgets.
      The declared band list is an INPUT, not a budget, and calling it one would
      claim it could have been exhausted early. Item 1 says every declared band
      runs.
    * `stopping_reason` -- `TARGET_MET`, `BUDGET_EXHAUSTED`, `NO_DECISION_GAIN`,
      `MANUAL_BOUNDARY`. A sweep stops because the declared list ended. The
      nearest value, `BUDGET_EXHAUSTED`, is simply false.
    * `outcome` -- `PROMISING` / `REJECTED` / `INCONCLUSIVE`. A sweep's outcome is
      a usable band, not a promise or a rejection.

    And one objection that is not a matter of taste: `CalibrationObservation`
    requires `evaluation_identities` to be NON-EMPTY. A band that OOMs produces
    no evaluation, so a sweep whose every band OOMed -- a legitimate outcome that
    item 4 insists must stay a band result -- could not be recorded at all. The
    contract would refuse the very case the ruling exists to protect.

    NOTHING HERE IS A SUBJECT VERDICT. There is no tier, no rejection cause and
    no readiness field on this object, by construction. `RUNTIME_INELIGIBLE` is a
    CR2 readiness verdict and is never derived from a sweep: that the model
    starts was proven before the sweep ran, and an OOM at a band says something
    about the band.
    """

    subject_identity: str
    bands: tuple[BandResult, ...]
    usable_band: BandResult | None
    findings: tuple[str, ...]
    non_monotonic_bands: tuple[str, ...]
    sweep_identity: str

    @property
    def context_max_technical(self) -> int | None:
        """The largest context the ladder actually demonstrated, in characters.

        A DERIVED property with no constructor field and no setter, which is the
        point: the sweep is the mandatory producer of this value, so there is no
        way to hand-enter one into this object. `None` means no band held, which
        is a fact about the ladder and still not a verdict about the subject.
        """
        return None if self.usable_band is None else self.usable_band.rendered_characters

    @property
    def monotonic(self) -> bool:
        return not self.non_monotonic_bands

    def to_dict(self) -> dict[str, Any]:
        return {
            "bands": [band.to_dict() for band in self.bands],
            "context_max_technical": self.context_max_technical,
            "findings": list(self.findings),
            "monotonic": self.monotonic,
            "non_monotonic_bands": list(self.non_monotonic_bands),
            "subject_identity": self.subject_identity,
            "sweep_identity": self.sweep_identity,
            "usable_band": (
                None if self.usable_band is None else self.usable_band.to_dict()
            ),
        }


def _context_task() -> AssessmentTask:
    for entry in private_task_entries():
        if entry.task.task_id == CONTEXT_TASK_ID:
            return entry.task
    raise AssessmentSweepError(
        f"the inventory admits no {CONTEXT_TASK_ID!r} task to scale"
    )


def validate_bands(bands: Iterable[ContextBand]) -> tuple[ContextBand, ...]:
    """The declared ladder, checked but never reordered or extended.

    Strictly ascending by `distractor_repetitions`, because "from below" has to
    mean something: the usable band is read off this order, and a ladder whose
    rungs are not in size order has no bottom. Refused rather than sorted --
    silently reordering an operator's declaration is a small invention, and this
    function's whole job is to add nothing.
    """
    ladder = tuple(bands)
    if not ladder:
        raise AssessmentSweepError("a context sweep needs at least one declared band")
    if len(ladder) > MAX_BANDS:
        raise AssessmentSweepError(
            f"a context sweep runs at most {MAX_BANDS} bands, not {len(ladder)}"
        )
    for band in ladder:
        if not isinstance(band, ContextBand):
            raise AssessmentSweepError("declared bands must be ContextBand values")
    identifiers = [band.scale_id for band in ladder]
    if len(set(identifiers)) != len(identifiers):
        raise AssessmentSweepError("a context sweep repeats a band scale_id")
    repetitions = [band.repetitions for band in ladder]
    if repetitions != sorted(set(repetitions)):
        raise AssessmentSweepError(
            "declared bands must ascend strictly by distractor_repetitions so "
            f"the ladder has a bottom; got {repetitions}"
        )
    return ladder


def execution_order(bands: Sequence[ContextBand]) -> tuple[ContextBand, ...]:
    """Non-ceiling bands first, ceiling bands last, each in declared order.

    The cheap answers are on the table before the expensive band is risked, so a
    sweep that dies in the ceiling still leaves everything below it measured.
    This reorders EXECUTION only; the ladder keeps its declared order, which is
    what `usable_band` is read from.
    """
    return tuple(band for band in bands if not band.ceiling) + tuple(
        band for band in bands if band.ceiling
    )


def classify_failure(error: BaseException) -> BandOutcome:
    """OOM or ERROR, decided from the text the runtime actually produced.

    Walks the whole `__cause__` chain, because the runner wraps an engine error
    twice before it gets here and the memory message is at the bottom.
    """
    seen: list[str] = []
    current: BaseException | None = error
    while current is not None and len(seen) < 16:
        seen.append(f"{type(current).__name__}: {current}")
        current = current.__cause__ or current.__context__
    text = " | ".join(seen)
    return BandOutcome.OOM if _OOM_MARKERS.search(text) else BandOutcome.ERROR


def usable_band(bands: Sequence[BandResult]) -> BandResult | None:
    """The longest CONTIGUOUS pass run measured FROM BELOW.

    An isolated pass above a failure does not count and is not usable. A model
    that fails at one context and passes at a larger one has told us the ladder
    is not monotonic, not that the larger context is safe: the failure below it
    is still a failure anyone using the larger context would pass through.
    """
    usable: BandResult | None = None
    for band in bands:
        if not band.passed:
            break
        usable = band
    return usable


def non_monotonic(bands: Sequence[BandResult]) -> tuple[str, ...]:
    """Every band that passed ABOVE a band that did not. A finding, not an error."""
    broken = False
    flagged: list[str] = []
    for band in bands:
        if not band.passed:
            broken = True
        elif broken:
            flagged.append(band.scale_id)
    return tuple(flagged)


def _sweep_identity(subject_identity: str, bands: Sequence[BandResult]) -> str:
    payload = {
        "bands": [band.to_dict() for band in bands],
        "subject_identity": subject_identity,
    }
    digest = hashlib.sha256(
        b"assessment-context-sweep-v1\0" + canonical_json(payload)
    ).hexdigest()
    return f"sha256:{digest}"


def _run_band(
    *,
    band: ContextBand,
    base_task: AssessmentTask,
    subject: AssessmentSubject,
    target: AssessmentExecutionTarget,
    engine: AssessmentExecutionEngine,
    evidence_root: Path,
) -> BandResult:
    scaled = scale_context_task(base_task, band.spec)
    rendered = int(scaled.assets["context_scale"]["rendered_characters"])
    evidence_dir = (evidence_root / band.scale_id).resolve()
    evidence_dir.mkdir(parents=True, exist_ok=True)
    common = {
        "scale_id": band.scale_id,
        "distractor_repetitions": band.repetitions,
        "rendered_characters": rendered,
        "ceiling": band.ceiling,
        "task_identity": scaled.task_identity,
    }
    try:
        result = engine.execute(
            subject=subject,
            task=scaled,
            target=target,
            evidence_dir=evidence_dir,
        )
        if not isinstance(result, AssessmentResult):
            raise AssessmentSweepError(
                f"band {band.scale_id!r} returned a non-canonical result"
            )
        if result.subject_identity != subject.subject_identity:
            raise AssessmentSweepError(
                f"band {band.scale_id!r} result is bound to another subject"
            )
        if result.task_identity != scaled.task_identity:
            raise AssessmentSweepError(
                f"band {band.scale_id!r} result is bound to another task"
            )
        evaluation = evaluate_task(task=scaled, result=result)
    except Exception as error:  # noqa: BLE001 - every band failure IS a band result
        # A band that could not be measured is a rung of the ladder that did not
        # hold. It is never allowed to end the sweep: the bands below it are
        # already measured and the bands above it are still worth knowing about.
        return BandResult(
            **common,
            outcome=classify_failure(error),
            detail=f"{type(error).__name__}: {error}"[:400],
        )
    passed = evaluation.status is EvaluationStatus.PASS
    return BandResult(
        **common,
        outcome=BandOutcome.PASS if passed else BandOutcome.FAIL,
        result_identity=result.result_identity,
        evaluation_identity=evaluation.evaluation_identity,
        detail=None
        if passed
        else f"failure_origin={getattr(evaluation.failure_origin, 'value', None)}",
    )


def run_context_sweep(
    *,
    subject: AssessmentSubject,
    bands: Iterable[ContextBand],
    endpoint: str,
    evidence_root: str | Path,
    api_key: str | None = None,
    engine: AssessmentExecutionEngine | None = None,
    target: AssessmentExecutionTarget | None = None,
) -> ContextSweepObservation:
    """Run EVERY declared band, then report what the ladder did.

    No early exit and no skipping: a band that fails does not end the sweep,
    because the shape of the whole ladder is the finding. Ceiling bands run
    last, so the cheap results exist before the expensive band is risked.

    The sweep is the MANDATORY producer of `context_max_technical`; the value is
    a derived property of the returned observation and cannot be written by hand.
    """
    if not isinstance(subject, AssessmentSubject):
        raise AssessmentSweepError("a context sweep needs an AssessmentSubject")
    ladder = validate_bands(bands)
    if engine is None:
        from .inspect_adapter import InspectExecutionEngine

        engine = InspectExecutionEngine()
    if not isinstance(engine, AssessmentExecutionEngine):
        raise AssessmentSweepError(
            "engine must implement the AssessmentExecutionEngine boundary"
        )
    if target is None:
        target = AssessmentExecutionTarget(endpoint=endpoint, api_key=api_key)
        target = engine.preflight_target(subject=subject, target=target)

    base_task = _context_task()
    root = Path(evidence_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    measured: dict[str, BandResult] = {}
    for band in execution_order(ladder):
        measured[band.scale_id] = _run_band(
            band=band,
            base_task=base_task,
            subject=subject,
            target=target,
            engine=engine,
            evidence_root=root,
        )
    # Back into DECLARED order: execution ran the ceiling last, but the ladder is
    # read from below and its order is the operator's, not the scheduler's.
    results = tuple(measured[band.scale_id] for band in ladder)

    flagged = non_monotonic(results)
    usable = usable_band(results)
    findings: list[str] = []
    if flagged:
        findings.append(
            "non-monotonic ladder: "
            f"{', '.join(flagged)} passed above a band that did not; the usable "
            "band is still the contiguous run from below"
        )
    for band in results:
        if band.outcome is BandOutcome.OOM:
            findings.append(
                f"band {band.scale_id} ran out of memory; this is a band result "
                "and says nothing about the subject's readiness"
            )
        elif band.outcome is BandOutcome.ERROR:
            findings.append(
                f"band {band.scale_id} could not be measured: {band.detail}"
            )
    if usable is None:
        findings.append(
            "no band held from below, so the ladder demonstrates no usable "
            "context; this is a band finding, never a subject verdict"
        )

    return ContextSweepObservation(
        subject_identity=subject.subject_identity,
        bands=results,
        usable_band=usable,
        findings=tuple(findings),
        non_monotonic_bands=flagged,
        sweep_identity=_sweep_identity(subject.subject_identity, results),
    )


def context_bands(
    declarations: Iterable[Mapping[str, Any]],
) -> tuple[ContextBand, ...]:
    """Build the declared ladder from plain operator data, and validate it."""
    built: list[ContextBand] = []
    for item in declarations:
        if not isinstance(item, Mapping):
            raise AssessmentSweepError("a band declaration must be an object")
        try:
            spec = ContextScaleSpec.create(
                scale_id=item["scale_id"],
                distractor_repetitions=item["distractor_repetitions"],
            )
        except KeyError as error:
            raise AssessmentSweepError(
                f"a band declaration is missing {error}"
            ) from error
        except ValueError as error:
            raise AssessmentSweepError(f"invalid band declaration: {error}") from error
        built.append(ContextBand(spec=spec, ceiling=bool(item.get("ceiling", False))))
    return validate_bands(built)
