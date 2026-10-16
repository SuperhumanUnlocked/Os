"""Run every declared context band and report the usable one.

The VALUES a sweep produces -- `BandOutcome`, `BandResult` and
`ContextSweepObservation` -- live in `records.py`, because the qualification
record has to hold them. This module owns the procedure: the ladder, the
ordering, and what each band did.

A sweep is not a search. It does not look for a good setting, it walks a ladder
the operator declared and reports where the behaviour stops holding. That
distinction decides the result form: see `ContextSweepObservation` for why this
module does NOT emit a `CalibrationObservation`.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    canonical_json,
)
from .execution import AssessmentExecutionTarget, ExecutionDeadline, UnboundWorkerError
from .inventory import ContextScaleSpec, private_task_entries, scale_context_task
from .records import (
    BandOutcome,
    BandResult,
    ContextSweepObservation,
    EvaluationStatus,
)
from .scoring import evaluate_task

CONTEXT_TASK_ID = "v1-context-distributed-facts"
MAX_BANDS = 6
#: The default wall of ONE band behind the method process wall (BL-158 WO-1-F6). A band
#: that outlives it is stopped, its process tree killed, and it reads ERROR (the
#: deadline message), never a pass; the other bands still run.
BAND_DEADLINE_SECONDS = 900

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


def _prompt_tokens(result: AssessmentResult) -> int | None:
    """The prompt tokens this band was actually charged, or `None` if unmeasured.

    READ, NEVER DERIVED. The same field `measure_result` reads --
    `semantic_evidence.usage.input_tokens`, put there by the adapter from the
    provider's own usage -- so the sweep and the measurement store cannot report
    two different numbers for one run.

    It is read here rather than by calling `measure_result` so that a malformed
    usage payload cannot change what the BAND was: `measure_result` refuses an
    invalid metric, and routing that refusal through `_run_band`'s except clause
    would turn a band that passed into an ERROR band on the strength of a number
    nobody was gating on. Unreadable usage means no token count, and the band
    keeps the outcome its evaluation gave it.

    Anything that is not a positive int is absence. Zero included: a prompt that
    measured zero tokens did not measure a prompt, and letting a zero through
    would put a ceiling of nothing in the column this feeds.
    """
    semantic = result.observation.get("semantic_evidence")
    if not isinstance(semantic, Mapping):
        return None
    usage = semantic.get("usage")
    if not isinstance(usage, Mapping):
        return None
    tokens = usage.get("input_tokens")
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens <= 0:
        return None
    return tokens


def _run_band(
    *,
    band: ContextBand,
    base_task: AssessmentTask,
    subject: AssessmentSubject,
    target: AssessmentExecutionTarget,
    engine: Any,
    evidence_root: Path,
    deadline_seconds: float,
    clock,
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
        # Each band gets its own deadline: the method engine enforces it as a process wall.
        result = engine.execute(
            subject=subject,
            task=scaled,
            target=target,
            evidence_dir=evidence_dir,
            deadline=ExecutionDeadline(clock() + deadline_seconds, clock),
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
    except UnboundWorkerError:
        # BL-168 AP-4: a worker not bound to the parent's code is no band result; the sweep stops.
        raise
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
        prompt_tokens=_prompt_tokens(result),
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
    engine: Any = None,
    target: AssessmentExecutionTarget | None = None,
    band_deadline_seconds: float = BAND_DEADLINE_SECONDS,
    clock=time.monotonic,
) -> ContextSweepObservation:
    """Run EVERY declared band, then report what the ladder did.

    No early exit and no skipping: a band that fails does not end the sweep,
    because the shape of the whole ladder is the finding. Ceiling bands run
    last, so the cheap results exist before the expensive band is risked.

    The sweep is the MANDATORY producer of `context_ui_max` -- the largest
    context the ladder actually demonstrated, in the prompt tokens each band was
    measured at. It is a derived property of the returned observation and cannot
    be written by hand.

    It is NOT the producer of `context_max_technical`. That value is the bound
    runtime's own `max_model_len`, carried by whoever records the runtime (the
    V1 record that held it was retired in BL-157 AP-2); the sweep never supplies
    it, in any unit. What the sweep measures is where behaviour stops holding, which
    is at or below the technical ceiling and never above it.

    BL-158 WO-1-F6: by default every band runs through `MethodExecutionEngine`,
    in its own spawned process with its own `band_deadline_seconds` deadline (the
    method process wall). A band that hits it is killed and reads ERROR; the
    ladder, `usable_band`, `non_monotonic` and OOM/ERROR are unchanged. The
    method engine binds the served model inside the worker, so the sweep calls
    `preflight_target` only on an engine that offers one.
    """
    if not isinstance(subject, AssessmentSubject):
        raise AssessmentSweepError("a context sweep needs an AssessmentSubject")
    ladder = validate_bands(bands)
    if engine is None:
        from .execution import MethodExecutionEngine

        engine = MethodExecutionEngine()
    if not callable(getattr(engine, "execute", None)):
        raise AssessmentSweepError("engine must implement execute(subject, task, target, evidence_dir, deadline)")
    if isinstance(band_deadline_seconds, bool) or not isinstance(band_deadline_seconds, (int, float))             or band_deadline_seconds <= 0:
        raise AssessmentSweepError("a band deadline must be positive seconds")
    if target is None:
        target = AssessmentExecutionTarget(endpoint=endpoint, api_key=api_key)
        if callable(getattr(engine, "preflight_target", None)):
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
            deadline_seconds=band_deadline_seconds,
            clock=clock,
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
