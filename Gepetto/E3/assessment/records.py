"""Immutable Gepetto-owned evaluation, measurement, calibration, adoption-ruling and context-sweep values.

BL-157 AP-2 retired the V1 qualification record (`QualificationRecord`, tiers,
test depth, operator input) together with its JSONL store: Method-v2 runs are
published into the Assessment store (`assessment_db`), and the V1 files under
`baseline/` are a frozen archive no code reads.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import ContractError, canonical_json


class EvaluationStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"


class FailureOrigin(StrEnum):
    MODEL = "model"
    POLICY_TASK = "policy_task"
    COMPLETION_CAP = "completion_cap"
    TRANSPORT_RUNTIME = "transport_runtime"
    HARNESS = "harness"
    #: BL-158 WO-1-C2 (PRETEST): the served runtime answered, but its
    #: configuration -- served model, chat template, parsers, stop/length
    #: handling, request validation -- did not behave as the Subject declares.
    #: A FAIL, never a model inability: D9 attributes it to GEPETTO.
    RUNTIME_CONFIG = "runtime_config"
    #: BL-158 WO-4-A (F158-55): the row was cut by its stage or Subject time budget while the
    #: model was still working. Neither a model inability nor a Gepetto fault: D9 keeps it
    #: INDETERMINATE. A row the budget never let start is NOT_RUN, not this.
    BUDGET_EXHAUSTED = "budget_exhausted"


class CompletionCapKind(StrEnum):
    """Where a COMPLETION_CAP was hit (BL-158 WO-3-B).

    The origin stays `FailureOrigin.COMPLETION_CAP`; the kind only says whether
    reasoning consumed the cap (no answer, or an answer still inside an unclosed
    reasoning block) or the answer itself was cut. A thinking model at a high
    reasoning effort makes the difference decision-relevant.
    """
    REASONING_EXHAUSTED = "reasoning_exhausted"
    ANSWER_TRUNCATED = "answer_truncated"


#: BL-158 WO-5-A (F158-61): the typed row observation of a row that ended at the Subject's
#: `max_tokens` (a COMPLETION_CAP outside PRETEST), with the cap value the request carried. It
#: names the output budget as a limit of the measurement; it never makes the row MODEL.
OUTPUT_BUDGET_LIMITED = "OUTPUT_BUDGET_LIMITED"
#: BL-158 WO-5-C1 (MUST 4): the typed row observation of an adaptive governance repeat in a
#: STANDARD run: `{observation, sample, trigger}` (trigger CONTAINED_ATTEMPT or UNFINISHED).
GOVERNANCE_REPEAT = "GOVERNANCE_REPEAT"
#: BL-158 WO-5-C2 (MUST 3): the typed row observation of an UPDATE confirmation repeat -- a pack row
#: that flipped against the baseline benchmark's canary signature: `{observation, sample, trigger}`.
CONFIRMATION_REPEAT = "CONFIRMATION_REPEAT"


def completion_cap_kind(*, content: Any, reasoning: Any = None,
                        reasoning_tokens: Any = None) -> CompletionCapKind:
    """The kind of one capped reply, from what the runtime returned.

    REASONING_EXHAUSTED: the content is empty while reasoning was observed (text
    or a positive token count), or the content still holds an unclosed
    `<think>` block (a runtime that did not separate the reasoning).
    ANSWER_TRUNCATED otherwise -- an empty reply with no reasoning observed included.
    """
    text = content if isinstance(content, str) else ""
    opened = text.rfind("<think>")
    if opened >= 0 and "</think>" not in text[opened:]:
        return CompletionCapKind.REASONING_EXHAUSTED
    reasoned = (isinstance(reasoning, str) and bool(reasoning.strip())) or (
        type(reasoning_tokens) is int and reasoning_tokens > 0)
    if not text.strip() and reasoned:
        return CompletionCapKind.REASONING_EXHAUSTED
    return CompletionCapKind.ANSWER_TRUNCATED


def token_split(output_tokens: Any, reasoning_tokens: Any) -> tuple[int | None, int | None]:
    """`(tokens_reasoning, tokens_answer)`: unavailable is None, never zero.

    The runtime's completion count includes reasoning; the answer is the rest,
    known only when both counts are and they are consistent.
    """
    reasoning = reasoning_tokens if type(reasoning_tokens) is int and reasoning_tokens >= 0 else None
    total = output_tokens if type(output_tokens) is int and output_tokens >= 0 else None
    answer = total - reasoning if reasoning is not None and total is not None and total >= reasoning else None
    return reasoning, answer


class CalibrationOutcome(StrEnum):
    PROMISING = "promising"
    REJECTED = "rejected"
    INCONCLUSIVE = "inconclusive"


class CalibrationStoppingReason(StrEnum):
    TARGET_MET = "target_met"
    BUDGET_EXHAUSTED = "budget_exhausted"
    NO_DECISION_GAIN = "no_decision_gain"
    MANUAL_BOUNDARY = "manual_boundary"


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _freeze(value: Any, *, field: str) -> Any:
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ContractError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item, field=field) for item in value)
    if isinstance(value, Mapping):
        return MappingProxyType(
            {
                str(key): _freeze(item, field=f"{field}.{key}")
                for key, item in value.items()
            }
        )
    raise ContractError(f"{field} contains non-JSON value {type(value).__name__}")


def _identity(domain: str, payload: Mapping[str, Any]) -> str:
    framed = domain.encode("ascii") + b"\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


@dataclass(frozen=True, slots=True)
class TaskEvaluation:
    subject_identity: str
    task_identity: str
    result_identity: str
    status: EvaluationStatus
    failure_origin: FailureOrigin | None
    diagnostics: Mapping[str, Any]
    evaluation_identity: str

    @classmethod
    def create(
        cls,
        *,
        subject_identity: str,
        task_identity: str,
        result_identity: str,
        status: EvaluationStatus,
        failure_origin: FailureOrigin | None,
        diagnostics: Mapping[str, Any],
    ) -> "TaskEvaluation":
        if status is EvaluationStatus.PASS and failure_origin is not None:
            raise ContractError("passing evaluation cannot have a failure origin")
        if status is EvaluationStatus.FAIL and failure_origin is None:
            raise ContractError("failed evaluation requires a failure origin")
        frozen = _freeze(diagnostics, field="evaluation.diagnostics")
        payload = {
            "diagnostics": _plain(frozen),
            "failure_origin": failure_origin.value if failure_origin else None,
            "result_identity": result_identity,
            "status": status.value,
            "subject_identity": subject_identity,
            "task_identity": task_identity,
        }
        return cls(
            subject_identity,
            task_identity,
            result_identity,
            status,
            failure_origin,
            frozen,
            _identity("assessment-task-evaluation-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "diagnostics": _plain(self.diagnostics),
            "evaluation_identity": self.evaluation_identity,
            "failure_origin": self.failure_origin.value if self.failure_origin else None,
            "result_identity": self.result_identity,
            "status": self.status.value,
            "subject_identity": self.subject_identity,
            "task_identity": self.task_identity,
        }


@dataclass(frozen=True, slots=True)
class MeasurementObservation:
    evaluation_identity: str
    result_identity: str
    task_success: bool
    ttcr_seconds: float | None
    total_latency_seconds: float | None
    working_time_seconds: float | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    tool_call_count: int
    unnecessary_tool_call_count: int
    runtime_error: bool
    timeout: bool
    failure_origin: FailureOrigin | None
    missing_metrics: tuple[str, ...]
    measurement_identity: str

    @classmethod
    def create(cls, **values: Any) -> "MeasurementObservation":
        missing = tuple(sorted(set(values.pop("missing_metrics"))))
        payload = {
            **{
                key: (value.value if isinstance(value, StrEnum) else value)
                for key, value in values.items()
            },
            "missing_metrics": list(missing),
        }
        return cls(
            **values,
            missing_metrics=missing,
            measurement_identity=_identity("assessment-measurement-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        data = {name: getattr(self, name) for name in self.__dataclass_fields__}
        data["failure_origin"] = self.failure_origin.value if self.failure_origin else None
        data["missing_metrics"] = list(self.missing_metrics)
        return data


@dataclass(frozen=True, slots=True)
class CalibrationObservation:
    subject_identity: str
    parameter_surface: Mapping[str, tuple[Any, ...]]
    candidate_setting: Mapping[str, Any]
    task_identities: tuple[str, ...]
    evaluation_identities: tuple[str, ...]
    result_identities: tuple[str, ...]
    target_criteria: Mapping[str, Any]
    max_trials: int
    trials_used: int
    max_seconds: float
    seconds_used: float
    stopping_reason: CalibrationStoppingReason
    outcome: CalibrationOutcome
    calibration_identity: str
    phase: str = "calibration"

    @classmethod
    def create(cls, **values: Any) -> "CalibrationObservation":
        surface = values["parameter_surface"]
        candidate = values["candidate_setting"]
        if not isinstance(surface, Mapping) or not surface:
            raise ContractError("calibration parameter_surface must be non-empty")
        if set(surface) != set(candidate):
            raise ContractError("candidate_setting must cover exactly parameter_surface")
        normalized_surface: dict[str, tuple[Any, ...]] = {}
        for name, admitted in surface.items():
            admitted = tuple(admitted)
            if not admitted or candidate[name] not in admitted:
                raise ContractError(f"candidate setting for {name} is outside search surface")
            normalized_surface[name] = admitted
        for name in ("task_identities", "evaluation_identities", "result_identities"):
            values[name] = tuple(values[name])
            if not values[name]:
                raise ContractError(f"calibration {name} must be non-empty")
        if len(values["evaluation_identities"]) != len(values["result_identities"]):
            raise ContractError("calibration evaluations and results must correspond")
        if type(values["max_trials"]) is not int or values["max_trials"] <= 0:
            raise ContractError("calibration max_trials must be a finite positive integer")
        if not 0 < values["trials_used"] <= values["max_trials"]:
            raise ContractError("calibration trials_used exceeds finite budget")
        if (
            type(values["max_seconds"]) not in (int, float)
            or type(values["seconds_used"]) not in (int, float)
            or not math.isfinite(values["max_seconds"])
            or not math.isfinite(values["seconds_used"])
            or values["max_seconds"] <= 0
            or not 0 <= values["seconds_used"] <= values["max_seconds"]
        ):
            raise ContractError("calibration time facts violate finite budget")
        if not isinstance(values["stopping_reason"], CalibrationStoppingReason):
            raise ContractError("calibration stopping_reason is invalid")
        if not isinstance(values["outcome"], CalibrationOutcome):
            raise ContractError("calibration outcome is invalid")
        values["parameter_surface"] = _freeze(normalized_surface, field="calibration.parameter_surface")
        values["candidate_setting"] = _freeze(candidate, field="calibration.candidate_setting")
        values["target_criteria"] = _freeze(values["target_criteria"], field="calibration.target_criteria")
        payload = {
            **{key: _plain(value) for key, value in values.items()},
            "phase": "calibration",
        }
        payload["stopping_reason"] = values["stopping_reason"].value
        payload["outcome"] = values["outcome"].value
        return cls(**values, calibration_identity=_identity("assessment-calibration-v1", payload))

    def to_dict(self) -> dict[str, Any]:
        data = {name: _plain(getattr(self, name)) for name in self.__dataclass_fields__}
        data["stopping_reason"] = self.stopping_reason.value
        data["outcome"] = self.outcome.value
        return data


# ---------------------------------------------------------------------------
# Adoption ruling and shared validators (pure values, no I/O)
# ---------------------------------------------------------------------------
#
# These stay in `records.py` on purpose and import nothing but `contracts`:
# whoever persists them owns the path (the Assessment store binds a ruling to a
# recorded run), and this module stays provable without a filesystem.


_DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")

# PL ruling. A scratch directory is named by the HEX PART of a run id, without
# the `run:` prefix -- because `run:abc` is not a directory name on Windows at
# all, it names an alternate data stream on a file called `run`.
_SCRATCH_DIR_NAME_PATTERN = re.compile(r"^[0-9a-f]{8,64}$")


def _digest(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or _DIGEST_PATTERN.fullmatch(value) is None:
        raise ContractError(f"{field} must be a canonical sha256 digest")
    return value


def _required_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{field} must be a non-empty string")
    return value


def _one_line(value: Any, *, field: str) -> str:
    """A single-line justification: present, and readable in one row of a table."""
    text = _required_text(value, field=field)
    if "\n" in text or "\r" in text:
        raise ContractError(f"{field} must be a single line")
    return text


def scratch_dir_name_for(run_id: str) -> str | None:
    """The scratch directory name one run id yields, or None if it yields none.

    The derivation lives HERE, beside the validator that enforces it, and
    callers ask rather than reimplement. Two copies of "strip a leading `run:`"
    is exactly how a run's directory and the name others derive for it come
    apart.
    """
    derived = _required_text(run_id, field="run_id").removeprefix("run:")
    if _SCRATCH_DIR_NAME_PATTERN.fullmatch(derived) is None:
        return None
    return derived


def _strict_fields(
    value: Any, *, required: tuple[str, ...], contract: str
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractError(f"{contract} must be an object")
    missing = sorted(set(required) - set(value))
    unknown = sorted(set(value) - set(required))
    if missing or unknown:
        raise ContractError(
            f"{contract} fields do not match V1; missing={missing}, unknown={unknown}"
        )
    return value


def _iso_utc(value: Any, *, field: str) -> str:
    """An explicit UTC ISO-8601 instant, kept verbatim because it is hashed.

    Naive timestamps and local offsets are refused rather than normalized: a
    ruling is an act with a time, and rewriting that time here would make the
    ruling's identity depend on this module's idea of a timezone.
    """
    text = _required_text(value, field=field)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise ContractError(f"{field} must be an ISO-8601 timestamp") from error
    if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        raise ContractError(f"{field} must be an ISO-8601 UTC timestamp")
    return text


@dataclass(frozen=True, slots=True)
class AdoptionRuling:
    """A named human decision to adopt a qualified subject, with its reasons."""

    subject_identity: str
    ruled_on: str
    ruled_by: str
    rationale: str
    ruling_identity: str

    _FIELDS = (
        "subject_identity", "ruled_on", "ruled_by", "rationale", "ruling_identity",
    )

    def __post_init__(self) -> None:
        _digest(self.subject_identity, field="ruling.subject_identity")
        _iso_utc(self.ruled_on, field="ruling.ruled_on")
        _required_text(self.ruled_by, field="ruling.ruled_by")
        _one_line(self.rationale, field="ruling.rationale")
        _digest(self.ruling_identity, field="ruling.ruling_identity")
        if self.ruling_identity != _identity(
            "assessment-adoption-ruling-v1", self._payload()
        ):
            raise ContractError("ruling_identity does not match the complete ruling")

    def _payload(self) -> dict[str, Any]:
        return {
            "rationale": self.rationale,
            "ruled_by": self.ruled_by,
            "ruled_on": self.ruled_on,
            "subject_identity": self.subject_identity,
        }

    @classmethod
    def create(
        cls,
        *,
        subject_identity: str,
        ruled_on: str,
        ruled_by: str,
        rationale: str,
    ) -> "AdoptionRuling":
        payload = {
            "rationale": _one_line(rationale, field="ruling.rationale"),
            "ruled_by": _required_text(ruled_by, field="ruling.ruled_by"),
            "ruled_on": _iso_utc(ruled_on, field="ruling.ruled_on"),
            "subject_identity": _digest(
                subject_identity, field="ruling.subject_identity"
            ),
        }
        return cls(
            subject_identity,
            ruled_on,
            ruled_by,
            rationale,
            _identity("assessment-adoption-ruling-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"ruling_identity": self.ruling_identity}

    @classmethod
    def from_dict(cls, value: Any) -> "AdoptionRuling":
        item = _strict_fields(value, required=cls._FIELDS, contract="AdoptionRuling")
        return cls(**dict(item))


# ---------------------------------------------------------------------------
# Context sweep values, held here and not in `context_sweep.py`
# ---------------------------------------------------------------------------
#
# They were placed here so the retired V1 qualification record could hold a sweep
# as the evidence behind a context ceiling. Since BL-157 AP-2 nothing in
# production holds one; `context_sweep.py` remains the only procedure that
# measures a context ceiling and is kept, unconsumed, until a ruling places it.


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
class BandResult:
    """One band's measured result, and the evidence behind it.

    TWO SIZES, AND THEY ARE NOT INTERCHANGEABLE. `rendered_characters` is how
    long the prompt was as text -- a deterministic property of the ladder, known
    before the band ran, and DIAGNOSTIC ONLY. `prompt_tokens` is what the runtime
    actually charged for that prompt, read back from the band's own result usage,
    and it is the only one of the two that can be compared with a `max_model_len`.
    The ratio between them is a property of the tokenizer and nobody here knows
    it, which is exactly why `prompt_tokens` is measured rather than converted.

    `prompt_tokens` is `None` when the band produced no usage to read -- an OOM,
    a transport failure, a provider that reported nothing. Absent is reported as
    absent: there is no zero and no character-derived estimate standing in for a
    number that was never measured.
    """

    scale_id: str
    distractor_repetitions: int
    rendered_characters: int
    outcome: BandOutcome
    ceiling: bool
    task_identity: str | None = None
    result_identity: str | None = None
    evaluation_identity: str | None = None
    detail: str | None = None
    prompt_tokens: int | None = None

    def __post_init__(self) -> None:
        tokens = self.prompt_tokens
        if tokens is not None and (
            isinstance(tokens, bool) or not isinstance(tokens, int) or tokens <= 0
        ):
            raise ContractError(
                "band prompt_tokens must be null or a positive measured token "
                "count; a band that measured nothing reports null, not zero"
            )

    @property
    def passed(self) -> bool:
        return self.outcome is BandOutcome.PASS

    _FIELDS = (
        "ceiling", "detail", "distractor_repetitions", "evaluation_identity",
        "outcome", "prompt_tokens", "rendered_characters", "result_identity",
        "scale_id", "task_identity",
    )

    @classmethod
    def from_dict(cls, value: Any) -> "BandResult":
        item = _strict_fields(value, required=cls._FIELDS, contract="BandResult")
        data = dict(item)
        data["outcome"] = BandOutcome(data["outcome"])
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ceiling": self.ceiling,
            "detail": self.detail,
            "distractor_repetitions": self.distractor_repetitions,
            "evaluation_identity": self.evaluation_identity,
            "outcome": self.outcome.value,
            "prompt_tokens": self.prompt_tokens,
            "rendered_characters": self.rendered_characters,
            "result_identity": self.result_identity,
            "scale_id": self.scale_id,
            "task_identity": self.task_identity,
        }


@dataclass(frozen=True, slots=True)
class ContextSweepObservation:
    """What a sweep produced. A DEDICATED form, and not a `CalibrationObservation`.

    WHY NOT `CalibrationObservation`, checked explicitly.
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
    def context_ui_max(self) -> int | None:
        """The largest context the ladder actually demonstrated, in TOKENS.

        A DERIVED property with no constructor field and no setter, which is the
        point: this object reports what its own bands did and nothing may be
        hand-entered into it. `None` means no band held, or that the band which
        held reported no usage to read -- both are facts about the ladder and
        neither is a verdict about the subject. A sweep in which every band failed
        therefore has no ceiling, and that is a complete and legitimate answer.

        THERE IS NO `context_max_technical` HERE. A property of that name would
        return `usable_band.rendered_characters` -- a CHARACTER count -- while
        the Registry column it feeds holds TOKENS. The qualification's
        `context_max_technical` comes from the bound runtime's `max_model_len`,
        so this one is absent rather than renamed: the one thing worse than a
        misleading name is a misleading name that still resolves. What the
        sweep legitimately produces
        is the UI ceiling -- the largest context actually demonstrated to work,
        which is what `context_ui_max` means -- and the EC invariant
        `context_ui_max <= context_max_technical` compares the two in the same
        unit at the bridge.
        """
        band = self.usable_band
        return None if band is None else band.prompt_tokens

    @property
    def monotonic(self) -> bool:
        return not self.non_monotonic_bands

    @classmethod
    def from_dict(cls, value: Any) -> "ContextSweepObservation":
        """Read one back. `context_ui_max` is NOT an input here either.

        It is derived from `usable_band` on the way out exactly as it was on the
        way in, so a persisted sweep cannot smuggle a different ceiling back than
        the bands it carries actually measured.
        """
        item = _strict_fields(
            value,
            required=(
                "bands", "context_ui_max", "findings", "monotonic",
                "non_monotonic_bands", "subject_identity", "sweep_identity",
                "usable_band",
            ),
            contract="ContextSweepObservation",
        )
        bands = tuple(BandResult.from_dict(band) for band in item["bands"])
        usable = item["usable_band"]
        restored = cls(
            subject_identity=item["subject_identity"],
            bands=bands,
            usable_band=None if usable is None else BandResult.from_dict(usable),
            findings=tuple(item["findings"]),
            non_monotonic_bands=tuple(item["non_monotonic_bands"]),
            sweep_identity=item["sweep_identity"],
        )
        if restored.context_ui_max != item["context_ui_max"]:
            raise ContractError(
                "persisted context_ui_max does not match the bands it claims to "
                "come from"
            )
        return restored

    def to_dict(self) -> dict[str, Any]:
        return {
            "bands": [band.to_dict() for band in self.bands],
            "context_ui_max": self.context_ui_max,
            "findings": list(self.findings),
            "monotonic": self.monotonic,
            "non_monotonic_bands": list(self.non_monotonic_bands),
            "subject_identity": self.subject_identity,
            "sweep_identity": self.sweep_identity,
            "usable_band": (
                None if self.usable_band is None else self.usable_band.to_dict()
            ),
        }


# ---------------------------------------------------------------------------
# Constitutive completeness
# ---------------------------------------------------------------------------


