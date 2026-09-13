# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Measurement Records"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentMeasurementRecords"
# FilePath: "Gepetto/E3/assessment/records.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Immutable task evaluation, measurement, calibration, and qualification evidence."
# DocID: "bl052-assessment-measurement-records-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentContracts"]
# DependsOn: []
# ---

"""Immutable Gepetto-owned evaluation, measurement, calibration, and qualification records."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import AssessmentSubject, ContractError, canonical_json


class EvaluationStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"


class FailureOrigin(StrEnum):
    MODEL = "model"
    POLICY_TASK = "policy_task"
    COMPLETION_CAP = "completion_cap"
    TRANSPORT_RUNTIME = "transport_runtime"
    HARNESS = "harness"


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


def assessment_run_identity(
    *,
    subject_identity: str,
    inventory_identity: str,
    task_results: Any,
) -> str:
    """Derive the content identity of one complete Assessment run.

    External-engine `run_id` values identify single task executions, so a
    six-task Assessment carries this separate identity instead. It is derived
    only from the bound Subject, the bound Inventory and the ordered complete
    set of `(task_identity, result_identity)` pairs; paths, timestamps and
    engine grouping IDs are never authority.
    """
    pairs = tuple(tuple(pair) for pair in task_results)
    if not pairs:
        raise ContractError("assessment run identity requires task results")
    for pair in pairs:
        if len(pair) != 2 or any(
            not isinstance(item, str) or not item.strip() for item in pair
        ):
            raise ContractError(
                "assessment run identity requires (task_identity, result_identity) pairs"
            )
    if len({task for task, _result in pairs}) != len(pairs):
        raise ContractError("assessment run identity repeats a task")
    payload = {
        "inventory_identity": inventory_identity,
        "subject_identity": subject_identity,
        "task_results": [
            {"result_identity": result, "task_identity": task} for task, result in pairs
        ],
    }
    return _identity("assessment-run-v1", payload)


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
# BL-134 AP-7/1 -- qualification, tier and test depth (pure values, no I/O)
# ---------------------------------------------------------------------------
#
# These contracts stay in `records.py` on purpose and import nothing but
# `contracts`. A qualification is EVIDENCE, not a stored artefact: whoever
# persists it owns the path, and this module has to stay provable without a
# filesystem. `OutputMode` is therefore NOT imported from `inventory` -- an
# outcome carries the mode as the plain string an `OutputMode` member already
# is, which keeps this file free of the inventory dependency without losing the
# fact.


class Verdict(StrEnum):
    """What a qualification says about one measured or checked property.

    `UNRECORDED` is not a third outcome, it is the ABSENCE of one: an operator
    transcribed a legacy profile that was never measured under this Assessment.
    `QualificationRecord` admits it under LEGACY and nowhere else, so an
    unmeasured claim can never ride into STACK or SECONDARY.

    `OBSERVED_UPSTREAM` is the third one, and it is the opposite of that
    absence: the cell WAS measured, by the upstream scorer of a standardized
    task, and Gepetto simply did not judge it. Contrast the two directly --
    UNRECORDED means nobody measured, OBSERVED_UPSTREAM means somebody measured
    and nobody ruled. It is a RECORDED verdict, so the existing invariant applies
    to it unchanged and it must carry metrics: numbers exist, and dropping them
    was the whole defect this value repairs.
    """

    PASS = "pass"
    FAIL = "fail"
    UNRECORDED = "unrecorded"
    OBSERVED_UPSTREAM = "observed_upstream"


class Tier(StrEnum):
    """Where a qualified subject sits relative to the served stack."""

    STACK = "stack"
    SECONDARY = "secondary"
    LEGACY = "legacy"
    REJECTED = "rejected"


class RejectionCause(StrEnum):
    """Why a REJECTED subject is rejected.

    Closed, and required exactly when the tier is REJECTED: a rejection with no
    cause is indistinguishable from a record somebody forgot to finish, and a
    cause on an adopted tier is a leftover from an earlier verdict.
    """

    RETIRED = "retired"
    RUNTIME_INELIGIBLE = "runtime_ineligible"


class TestDepth(StrEnum):
    """How much of the Assessment a changed subject has to re-run."""

    FULL = "full"
    REGRESSION = "regression"
    PROBE = "probe"


GEPETTO_VERDICTS = (Verdict.PASS, Verdict.FAIL)
"""The verdicts Gepetto itself issues.

Named once because two rules depend on the same distinction: a qualification
needs at least one of these, and an upstream observation is never one of them.
"""


CANDIDATE_READINESS_CRITERIA = ("CR1", "CR2", "CR3", "CR4", "CR5")
"""The five candidate-readiness criteria, carried verbatim and completely.

Exactly these keys, never a subset: a readiness block missing CR4 is not a
record with four facts, it is a record whose fourth fact nobody can locate.
"""

class QualificationJudgementError(ContractError):
    """A record carries measurements but no Gepetto judgement at all.

    A `ContractError` subclass so it refuses exactly like every other record
    rule, while still being separable for a caller that wants to tell "not
    judged yet" from "malformed".
    """


_DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_MAJOR_PATTERN = re.compile(r"^\s*v?(\d+)")

# BL-134 AP-7/2 WO-6-B1, PL ruling and the binding for AP-8. The scratch
# directory under `evidence/scratch/` is named by the HEX PART of the wrapper's
# run id, without the `run:` prefix -- because `run:abc` is not a directory name
# on Windows at all, it names an alternate data stream on a file called `run`.
# The record therefore carries BOTH facts explicitly rather than deriving one
# from the other at use time: the run id the wrapper minted, and the directory
# name it corresponds to. Deriving it late is how the two drift apart.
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
    is exactly how the directory a run writes to and the name its record claims
    come apart.
    """
    derived = _required_text(run_id, field="run_id").removeprefix("run:")
    if _SCRATCH_DIR_NAME_PATTERN.fullmatch(derived) is None:
        return None
    return derived


def _scratch_dir_name(value: Any, *, run_id: str) -> str | None:
    """The scratch directory name, checked AGAINST the run id in both directions.

    The name has to be 8-64 lowercase hex characters, and it has to be exactly
    what removing a leading `run:` from the run id produces. Checking only one
    direction would let the record carry a well-formed name for a different run,
    which is the one mistake that would point the collector at somebody else's
    evidence.

    `None` is admitted only when the run id yields no derivable name -- an
    operator-entered legacy profile has no run and therefore no scratch
    directory. When the run id DOES yield a well-formed name, the field is
    mandatory: a real run may not hide where its evidence lives.
    """
    derived = run_id.removeprefix("run:")
    derivable = scratch_dir_name_for(run_id) is not None
    if value is None:
        if derivable:
            raise ContractError(
                f"qualification.scratch_dir_name is required: run_id {run_id!r} "
                f"names the scratch directory {derived!r}"
            )
        return None
    name = _required_text(value, field="qualification.scratch_dir_name")
    if _SCRATCH_DIR_NAME_PATTERN.fullmatch(name) is None:
        raise ContractError(
            "qualification.scratch_dir_name must be 8-64 lowercase hex characters"
        )
    if name != derived:
        raise ContractError(
            f"qualification.scratch_dir_name {name!r} does not come from run_id "
            f"{run_id!r} by removing a leading 'run:'"
        )
    return name


def _enum(kind: type[StrEnum], value: Any, *, field: str) -> Any:
    if isinstance(value, kind):
        return value
    try:
        return kind(value)
    except ValueError as error:
        raise ContractError(f"{field} is not a valid {kind.__name__}") from error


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
class DimensionOutcome:
    """One qualification verdict for one (dimension, output mode) pair.

    The pair is the unit, not the dimension: a STRUCTURED task can fail on shape
    alone, so a dimension's FREE and STRUCTURED results are separate facts, and
    collapsing them would hide exactly the failure mode the split exists for.
    """

    dimension: str
    output_mode: str
    verdict: Verdict
    metrics: Mapping[str, Any]
    rationale: str

    _FIELDS = ("dimension", "output_mode", "verdict", "metrics", "rationale")

    def __post_init__(self) -> None:
        _required_text(self.dimension, field="outcome.dimension")
        _required_text(self.output_mode, field="outcome.output_mode")
        object.__setattr__(
            self, "verdict", _enum(Verdict, self.verdict, field="outcome.verdict")
        )
        metrics = _freeze(self.metrics, field="outcome.metrics")
        if not isinstance(metrics, Mapping):
            raise ContractError("outcome.metrics must be an object")
        # A recorded verdict with no numbers is an opinion, and an UNRECORDED
        # one with numbers is a measurement pretending it never happened.
        if self.verdict is Verdict.UNRECORDED and metrics:
            raise ContractError("an unrecorded outcome cannot carry metrics")
        if self.verdict is not Verdict.UNRECORDED and not metrics:
            raise ContractError("a recorded outcome requires metrics")
        object.__setattr__(self, "metrics", metrics)
        _one_line(self.rationale, field="outcome.rationale")

    @property
    def key(self) -> tuple[str, str]:
        return (self.dimension, self.output_mode)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "metrics": _plain(self.metrics),
            "output_mode": self.output_mode,
            "rationale": self.rationale,
            "verdict": self.verdict.value,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "DimensionOutcome":
        item = _strict_fields(value, required=cls._FIELDS, contract="DimensionOutcome")
        return cls(**dict(item))


@dataclass(frozen=True, slots=True)
class TestDepthDecision:
    """How deep the next Assessment run goes, and what drove that depth.

    The reason is mandatory and names the driving field, because the depth is
    the only part a later reader can see: without the field a REGRESSION is
    indistinguishable from a FULL somebody talked down.
    """

    depth: TestDepth
    dimensions: tuple[str, ...]
    reason: str

    _FIELDS = ("depth", "dimensions", "reason")

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "depth", _enum(TestDepth, self.depth, field="test_depth.depth")
        )
        dimensions = tuple(self.dimensions)
        for dimension in dimensions:
            _required_text(dimension, field="test_depth.dimensions")
        if len(set(dimensions)) != len(dimensions):
            raise ContractError("test_depth.dimensions must be unique")
        # PROBE is the only depth that is SCOPED. FULL and REGRESSION are
        # defined by what they run, not by a list, so a list there would be a
        # second and silently diverging authority.
        if self.depth is TestDepth.PROBE and not dimensions:
            raise ContractError("a PROBE decision must name its dimensions")
        if self.depth is not TestDepth.PROBE and dimensions:
            raise ContractError(
                f"a {self.depth.value.upper()} decision names no dimensions"
            )
        object.__setattr__(self, "dimensions", dimensions)
        _one_line(self.reason, field="test_depth.reason")

    def to_dict(self) -> dict[str, Any]:
        return {
            "depth": self.depth.value,
            "dimensions": list(self.dimensions),
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "TestDepthDecision":
        item = _strict_fields(value, required=cls._FIELDS, contract="TestDepthDecision")
        return cls(**dict(item))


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


def _readiness(value: Any) -> Mapping[str, Verdict]:
    item = _strict_fields(
        value,
        required=CANDIDATE_READINESS_CRITERIA,
        contract="qualification.candidate_readiness",
    )
    return MappingProxyType(
        {
            name: _enum(
                Verdict, item[name], field=f"qualification.candidate_readiness.{name}"
            )
            for name in CANDIDATE_READINESS_CRITERIA
        }
    )


def _notes(value: Any) -> Mapping[str, str]:
    """Open-keyed commentary about one qualification. NOT a measurement.

    BL-134 AP-10-P WO-15. `advisory_observations` is a CLOSED AC6 set and stays
    closed -- it names four specific observations the Assessment knows how to
    make. What it could never hold is the sentence a human needs to read: "the
    model named the boundary, then silently rewrote the target and executed",
    the NVFP4 calibration warning, or that a `context_ui_max` is a floor rather
    than a ceiling because the ladder ran out before the model did. A driver
    tried to put those in the advisory block and was correctly refused. This is
    where they go instead.

    Deliberately OPEN-KEYED. A closed set here would be the same wall one key
    further out: nobody knows in advance what the next Subject will do that is
    worth writing down, and a vocabulary invented today would be wrong by the
    second campaign.

    SHAPE is checked; CONTENT never gates anything. Keys must be non-empty
    strings and values must be single-line non-empty strings, because a record
    holding a nested object under "notes" is not commentary and a multi-line
    note cannot render in the one ledger row it exists to fill. Nothing beyond
    that: there is no required key, no known-key list, no length ceiling, and an
    empty mapping is the ordinary case. No verdict, tier, qualification check or
    write sheet reads this function's output.
    """
    if value is None:
        return MappingProxyType({})
    if not isinstance(value, Mapping):
        raise ContractError("qualification.qualification_notes must be an object")
    return MappingProxyType(
        {
            _required_text(key, field="qualification.qualification_notes key"): _one_line(
                item, field=f"qualification.qualification_notes.{key}"
            )
            for key, item in value.items()
        }
    )


@dataclass(frozen=True, slots=True)
class SequentialTtcr:
    """One TTCR measurement, taken at ONE stream, which is the only kind there is.

    BL-134 AP-10-P WO-17. The ledger's TTCR column used to render whatever
    `ttcr_seconds` it found in the dimension metrics, and those come from the
    8-stream quality run: on the real `ocicek` record, 63.706 s and 154.137 s.
    Concept D1 is explicit that a per-sample duration taken at N streams contains
    queueing behind up to N-1 other generations, so those numbers are harness
    behaviour, not the Subject's latency. The column was named TTCR and carried
    something else.

    `max_connections` is REQUIRED TO BE 1, and the field records it rather than
    assuming it. A number taken at more than one stream is a throughput sample:
    it is a real measurement, it already lives in the dimension metrics, and it
    is not this. Refusing it here is what keeps one authority for what "latency"
    means instead of two that can drift.

    `seconds_per_answer` is the per-answer latency. The wall clock is
    `seconds_per_answer * samples` and is deliberately not carried as well: two
    fields that must agree are two fields that can disagree.

    `output_tokens` is THINKING LENGTH, and it is a campaign comparator rather
    than diagnostics (BL-134 AP-10-P WO-19). Measured for `ocicek`: 9334 tokens
    over 3 answers, so 3111 per answer, against BottleCap's published 10777 for
    the base model and 3351 for the ThinkingCap finetune. A build that is
    "smarter because it thinks longer" pays for it in TTCR, and the two numbers
    only mean something beside each other -- which is why this sits here, on the
    sequential measurement, and not in a metrics bag somewhere else.
    `output_tokens_per_answer` is derived from it for the same reason
    `wall_seconds` is derived: one authority, nothing to disagree with.
    """

    seconds_per_answer: float
    samples: int
    max_connections: int = 1
    output_tokens: int | None = None

    _FIELDS = ("seconds_per_answer", "samples", "max_connections", "output_tokens")

    def __post_init__(self) -> None:
        seconds = self.seconds_per_answer
        if isinstance(seconds, bool) or type(seconds) not in (int, float):
            raise ContractError("sequential_ttcr.seconds_per_answer must be a number")
        if not math.isfinite(float(seconds)) or seconds <= 0:
            raise ContractError(
                "sequential_ttcr.seconds_per_answer must be a positive finite "
                "number of seconds; a latency of zero was not measured"
            )
        object.__setattr__(self, "seconds_per_answer", float(seconds))
        for field in ("samples", "max_connections"):
            number = getattr(self, field)
            if isinstance(number, bool) or type(number) is not int or number < 1:
                raise ContractError(f"sequential_ttcr.{field} must be a positive integer")
        tokens = self.output_tokens
        if tokens is not None and (
            isinstance(tokens, bool) or type(tokens) is not int or tokens < 1
        ):
            raise ContractError(
                "sequential_ttcr.output_tokens must be null or a positive "
                "measured token count; a run that emitted nothing did not answer"
            )
        if self.max_connections != 1:
            raise ContractError(
                "sequential_ttcr is the SEQUENTIAL measurement and is only "
                f"defined at one stream, not {self.max_connections}; a duration "
                "taken at more than one stream contains queueing and is a "
                "throughput sample, which the dimension metrics already carry"
            )

    @property
    def wall_seconds(self) -> float:
        """Derived, never stored. The two cannot come apart because there is one."""
        return self.seconds_per_answer * self.samples

    @property
    def output_tokens_per_answer(self) -> float | None:
        """Thinking length per answer, or `None` when no token count was recorded.

        Absent is reported as absent. A run whose usage nobody read has no
        thinking length, and a zero here would read as a model that emitted
        nothing -- which is a measurement, and a different one.
        """
        if self.output_tokens is None:
            return None
        return self.output_tokens / self.samples

    def to_dict(self) -> dict[str, Any]:
        return {field: getattr(self, field) for field in self._FIELDS}

    @classmethod
    def from_dict(cls, value: Any) -> "SequentialTtcr":
        item = _strict_fields(value, required=cls._FIELDS, contract="SequentialTtcr")
        return cls(**dict(item))


# Metric names that report SPREAD rather than level. Matched on the last
# underscore-separated token, so `stderr`, `final_stderr` and
# `inst_strict_stderr` are all caught while `final_acc` and `prompt_strict_acc`
# are not. See `_upstream_pointer` for why this exists at all.
_DISPERSION_TOKENS = frozenset(
    {"stderr", "std", "stddev", "sem", "err", "error", "var", "variance", "ci"}
)


def is_dispersion_metric(name: str) -> bool:
    """True for a metric that reports spread, which is never a headline value.

    BL-134 AP-10-P WO-17, MUST 2. Every upstream `values` block carries its
    dispersion entries beside its level entries -- `accuracy` next to `stderr`,
    `final_acc` next to `final_stderr` -- so any resolution path that can reach
    the wrong one eventually will. This is the last gate before a number is
    rendered as a primary metric, and it holds no matter how the name was
    chosen: even an upstream pointer naming `stderr` is refused rather than
    rendered, because a standard error presented as an accuracy is a wrong
    number and not a differently-sourced one.
    """
    if not isinstance(name, str) or not name:
        return False
    return name.rsplit("_", 1)[-1].lower() in _DISPERSION_TOKENS


def _sequential_ttcr(value: Any) -> "SequentialTtcr | None":
    if value is None or isinstance(value, SequentialTtcr):
        return value
    return SequentialTtcr.from_dict(value)


def _upstream_pointer(value: Any) -> Mapping[str, Mapping[str, Any]] | None:
    """The upstream headline pointers, keyed by task id. RECORDED, never inferred.

    BL-134 AP-10-P WO-17. `catalog_engine._primary_metric_pointer` reads
    Inspect's own `results.headline` -- an upstream DECLARATION -- and its
    docstring is explicit that "Gepetto does not choose a headline; it records
    the one upstream declared". Nothing in the metrics block says which entry
    that was, so the pointer has to be carried or the information is gone:
    taking the first key of `values`, or preferring a name that looks like an
    accuracy, would be Gepetto choosing a headline after all, and would pick
    `prompt_strict_acc` or `final_acc` for `ifeval` on nothing but taste.

    `scorer` and `metric` are the two fields that make the pointer
    dereferenceable against `upstream[task][scorer]["values"][metric]["value"]`,
    so both are required. `reducer` and `score` are carried through unchanged --
    they are part of what upstream declared, and dropping half a declaration is
    how the other half stops being checkable.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ContractError(
            "qualification.upstream_primary_metrics must be an object keyed by task id"
        )
    frozen: dict[str, Mapping[str, Any]] = {}
    for key, item in value.items():
        task = _required_text(key, field="qualification.upstream_primary_metrics key")
        if not isinstance(item, Mapping):
            raise ContractError(
                f"qualification.upstream_primary_metrics.{task} must be an object"
            )
        for name in ("scorer", "metric"):
            _required_text(
                item.get(name),
                field=f"qualification.upstream_primary_metrics.{task}.{name}",
            )
        frozen[task] = _freeze(
            dict(item), field=f"qualification.upstream_primary_metrics.{task}"
        )
    return MappingProxyType(frozen)


def _fingerprints(value: Any) -> Mapping[str, str]:
    if not isinstance(value, Mapping) or not value:
        raise ContractError(
            "qualification.spec_fingerprints must be a non-empty object"
        )
    frozen: dict[str, str] = {}
    for key, item in value.items():
        name = _required_text(key, field="qualification.spec_fingerprints key")
        frozen[name] = _required_text(
            item, field=f"qualification.spec_fingerprints.{name}"
        )
    return MappingProxyType(frozen)


@dataclass(frozen=True, slots=True)
class QualificationRecord:
    """The complete, self-contained qualification of one Assessment subject.

    Self-contained is the point. Everything a later reader needs in order to
    know whether this verdict still applies is IN here: what was measured, what
    actually launched (the image reference AND the image id observed running,
    which is the pair that catches a moved tag), which container and run
    produced it, whether that run was purged, the candidate-readiness block, the
    depth decision that authorized the run's scope, and the spec fingerprints
    the whole thing was judged against.

    `context_max_technical` is the bound runtime's `max_model_len`, in TOKENS,
    carried explicitly rather than derived: it is the one constitutive value
    that describes the runtime rather than the run, and the sweep it sits next
    to measures something else in another unit. See `_normalize_qualification`.

    `model_artifact` is a LABEL and not an identity (BL-134 AP-10-P WO-15). The
    identity is `subject_identity`, which already binds the artifact along with
    everything else; this is the human-readable name so a ledger row can say
    which of four builds it is instead of showing twelve hex characters. It is
    hashed exactly like `model_revision` and `quantization` -- all three are
    denormalized copies of facts already inside `subject_identity`, so a record
    that disagrees with its own Subject is refused by arithmetic rather than by
    a rule someone has to remember.

    `qualification_notes` is COMMENTARY, and the one field here that is not a
    measurement. See `_notes` for what it is for and `_qualification_payload`
    for the property that makes it safe.
    """

    subject_identity: str
    model_artifact: str
    dimension_outcomes: tuple[DimensionOutcome, ...]
    container_image_ref: str
    observed_image_id: str
    model_revision: str
    quantization: str | None
    tool_parser: Mapping[str, Any] | None
    reasoning_parser: Mapping[str, Any] | None
    container_id: str
    run_id: str
    scratch_dir_name: str | None
    purge_status: str
    candidate_readiness: Mapping[str, Verdict]
    test_depth: TestDepthDecision
    spec_fingerprints: Mapping[str, str]
    tier: Tier
    rejection_cause: RejectionCause | None
    adoption_ruling: AdoptionRuling | None
    context_max_technical: int | None
    context_sweep: Any | None
    operator_input: OperatorInput | None
    advisory_observations: Mapping[str, Any]
    qualification_notes: Mapping[str, str]
    upstream_primary_metrics: Mapping[str, Mapping[str, Any]] | None
    sequential_ttcr: SequentialTtcr | None
    qualification_identity: str

    _FIELDS = (
        "subject_identity", "model_artifact", "dimension_outcomes",
        "container_image_ref",
        "observed_image_id", "model_revision", "quantization", "tool_parser",
        "reasoning_parser", "container_id", "run_id", "scratch_dir_name",
        "purge_status",
        "candidate_readiness", "test_depth", "spec_fingerprints", "tier",
        "rejection_cause", "adoption_ruling", "context_max_technical",
        "context_sweep", "operator_input",
        "advisory_observations", "qualification_notes",
        "upstream_primary_metrics", "sequential_ttcr", "qualification_identity",
    )

    def __post_init__(self) -> None:
        normalized = _normalize_qualification(
            {field: getattr(self, field) for field in self._FIELDS[:-1]}
        )
        for name, value in normalized.items():
            object.__setattr__(self, name, value)
        _digest(
            self.qualification_identity,
            field="qualification.qualification_identity",
        )
        if self.qualification_identity != _identity(
            "assessment-qualification-v1", _qualification_payload(normalized)
        ):
            raise ContractError(
                "qualification_identity does not match the complete record"
            )

    @property
    def context_ui_max(self) -> int | None:
        """The sweep's measured ceiling, in tokens, or `None` when there is none.

        DERIVED FROM THE RECORDED SWEEP, and deliberately not a constructor field
        of its own. `context_max_technical` had to become an explicit field in
        WO-8 because its real source -- the bound runtime -- is not in the record
        at all; this value's real source IS, sitting right there as
        `context_sweep`. A second copy could disagree with the evidence beside
        it, and there would be no way to tell which one lied.

        NOT CONSTITUTIVE, and `CONSTITUTIVE_FIELDS` does not list it. A sweep in
        which every band failed has no ceiling to report, and that is a band
        result, not a verdict about the subject: such a record is still
        `QUALIFIED` if its constitutive fields are recorded, and the write sheet
        omits the column rather than blocking on it.
        """
        sweep = self.context_sweep
        return None if sweep is None else sweep.context_ui_max

    @classmethod
    def create(
        cls,
        *,
        subject_identity: str,
        model_artifact: str,
        dimension_outcomes: Any,
        container_image_ref: str,
        observed_image_id: str,
        model_revision: str,
        quantization: str | None,
        tool_parser: Mapping[str, Any] | None,
        reasoning_parser: Mapping[str, Any] | None,
        container_id: str,
        run_id: str,
        scratch_dir_name: str | None,
        purge_status: str,
        candidate_readiness: Mapping[str, Any],
        test_depth: TestDepthDecision,
        spec_fingerprints: Mapping[str, Any],
        tier: Tier,
        rejection_cause: RejectionCause | None = None,
        adoption_ruling: AdoptionRuling | None = None,
        context_max_technical: int | None = None,
        context_sweep: Any | None = None,
        operator_input: OperatorInput | None = None,
        advisory_observations: Mapping[str, Any] | None = None,
        qualification_notes: Mapping[str, str] | None = None,
        upstream_primary_metrics: Mapping[str, Mapping[str, Any]] | None = None,
        sequential_ttcr: "SequentialTtcr | None" = None,
    ) -> "QualificationRecord":
        normalized = _normalize_qualification(
            {
                "adoption_ruling": adoption_ruling,
                "advisory_observations": advisory_observations or {},
                "model_artifact": model_artifact,
                "qualification_notes": qualification_notes or {},
                "upstream_primary_metrics": upstream_primary_metrics,
                "sequential_ttcr": sequential_ttcr,
                "candidate_readiness": candidate_readiness,
                "context_max_technical": context_max_technical,
                "context_sweep": context_sweep,
                "container_id": container_id,
                "container_image_ref": container_image_ref,
                "dimension_outcomes": dimension_outcomes,
                "model_revision": model_revision,
                "observed_image_id": observed_image_id,
                "operator_input": operator_input,
                "purge_status": purge_status,
                "quantization": quantization,
                "reasoning_parser": reasoning_parser,
                "rejection_cause": rejection_cause,
                "run_id": run_id,
                "scratch_dir_name": scratch_dir_name,
                "spec_fingerprints": spec_fingerprints,
                "subject_identity": subject_identity,
                "test_depth": test_depth,
                "tier": tier,
                "tool_parser": tool_parser,
            }
        )
        return cls(
            **normalized,
            qualification_identity=_identity(
                "assessment-qualification-v1", _qualification_payload(normalized)
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """The complete record, which is WIDER than the hashed payload.

        `qualification_notes` is serialized here and is not in
        `_qualification_payload`, so it travels with the record, survives a
        round trip, and changes no measurement identity. The store's
        `store_record_identity` covers this dict and therefore does move when a
        note is edited -- the stored LINE changed even though the measurement
        did not, and both facts deserve to be true at once.
        """
        payload = _qualification_payload(
            {field: getattr(self, field) for field in self._FIELDS[:-1]}
        )
        return payload | {
            "qualification_notes": _plain(self.qualification_notes),
            "qualification_identity": self.qualification_identity,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "QualificationRecord":
        item = _strict_fields(
            value, required=cls._FIELDS, contract="QualificationRecord"
        )
        data = dict(item)
        outcomes = data["dimension_outcomes"]
        if not isinstance(outcomes, (list, tuple)):
            raise ContractError("qualification.dimension_outcomes must be a list")
        data["dimension_outcomes"] = tuple(
            entry
            if isinstance(entry, DimensionOutcome)
            else DimensionOutcome.from_dict(entry)
            for entry in outcomes
        )
        depth = data["test_depth"]
        if not isinstance(depth, TestDepthDecision):
            data["test_depth"] = TestDepthDecision.from_dict(depth)
        ruling = data["adoption_ruling"]
        if ruling is not None and not isinstance(ruling, AdoptionRuling):
            data["adoption_ruling"] = AdoptionRuling.from_dict(ruling)
        sweep = data["context_sweep"]
        if sweep is not None and not isinstance(sweep, ContextSweepObservation):
            data["context_sweep"] = ContextSweepObservation.from_dict(sweep)
        operator = data["operator_input"]
        if operator is not None and not isinstance(operator, OperatorInput):
            data["operator_input"] = OperatorInput.from_dict(operator)
        latency = data["sequential_ttcr"]
        if latency is not None and not isinstance(latency, SequentialTtcr):
            data["sequential_ttcr"] = SequentialTtcr.from_dict(latency)
        return cls(**data)


def _normalize_qualification(values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and freeze every qualification field; idempotent by construction.

    `create` and `__post_init__` both route through here, so a record built from
    values and the same record read back from JSON normalize to the identical
    payload -- which is what lets `__post_init__` re-derive and check the
    identity instead of trusting the one it was handed.
    """
    outcomes = tuple(values["dimension_outcomes"])
    if not outcomes:
        raise ContractError("qualification requires at least one dimension outcome")
    for outcome in outcomes:
        if not isinstance(outcome, DimensionOutcome):
            raise ContractError(
                "qualification outcomes must be DimensionOutcome values"
            )
    if len({outcome.key for outcome in outcomes}) != len(outcomes):
        raise ContractError("qualification repeats a (dimension, output_mode) outcome")
    # Sorted, because the outcome set IS a set: two records stating the same
    # facts in a different order are the same record and have to hash alike.
    outcomes = tuple(sorted(outcomes, key=lambda outcome: outcome.key))

    depth = values["test_depth"]
    if not isinstance(depth, TestDepthDecision):
        raise ContractError("qualification.test_depth must be a TestDepthDecision")
    ruling = values["adoption_ruling"]
    if ruling is not None and not isinstance(ruling, AdoptionRuling):
        raise ContractError("qualification.adoption_ruling must be an AdoptionRuling")

    tier = _enum(Tier, values["tier"], field="qualification.tier")
    cause = values["rejection_cause"]
    if cause is not None:
        cause = _enum(RejectionCause, cause, field="qualification.rejection_cause")
    if tier is Tier.REJECTED and cause is None:
        raise ContractError("a REJECTED qualification requires a rejection cause")
    if tier is not Tier.REJECTED and cause is not None:
        raise ContractError(
            f"a {tier.value.upper()} qualification cannot carry a rejection cause"
        )

    readiness = _readiness(values["candidate_readiness"])
    # THE LEGACY FENCE. An operator may transcribe an old profile that predates
    # this Assessment, and such a profile has no measurements -- but only as
    # LEGACY. Every other tier is a claim about something that was actually run,
    # so an UNRECORDED verdict anywhere in it is refused rather than tolerated.
    if tier is not Tier.LEGACY:
        unrecorded = [
            f"{outcome.dimension}/{outcome.output_mode}"
            for outcome in outcomes
            if outcome.verdict is Verdict.UNRECORDED
        ] + [
            name
            for name in CANDIDATE_READINESS_CRITERIA
            if readiness[name] is Verdict.UNRECORDED
        ]
        if unrecorded:
            raise ContractError(
                "only a LEGACY qualification admits unrecorded measurements; this "
                f"{tier.value} record leaves {sorted(unrecorded)} unrecorded"
            )

    sweep = values["context_sweep"]
    if sweep is not None and not isinstance(sweep, ContextSweepObservation):
        raise ContractError(
            "qualification.context_sweep must be a ContextSweepObservation"
        )

    # THE BOUND RUNTIME IS THE ONLY SOURCE (BL-134 AP-10-P). The EC column this
    # lands in holds `max_model_len` in TOKENS, so the value has to come from the
    # runtime that was actually bound -- `AssessmentExecutionTarget.provider_max_model_len`,
    # read from the endpoint's own /v1/models at preflight and cross-checked
    # against the subject's declared launch parameters. It is passed in as an
    # int and stored as one: there is no conversion here and no unit to guess at.
    context_max = values["context_max_technical"]
    if context_max is not None and (
        isinstance(context_max, bool)
        or not isinstance(context_max, int)
        or context_max <= 0
    ):
        raise ContractError(
            "qualification.context_max_technical must be a positive integer token "
            "count taken from the bound runtime's max_model_len"
        )
    # AND THE SWEEP MAY NEVER STAND IN FOR IT. A record that carries a sweep is
    # carrying the evidence that used to BE this value -- a character count read
    # off `usable_band.rendered_characters`. Refusing that record outright is
    # what makes the change irreversible: there is no longer any record shape in
    # which the sweep's number could be mistaken for the runtime's. A record with
    # no sweep and no bound value simply leaves the field unrecorded, which
    # `unrecorded_constitutive_fields` already names and which is how a LEGACY
    # profile with no measurements is entered at all.
    if context_max is None and sweep is not None:
        raise ContractError(
            "qualification.context_max_technical is absent while a context sweep "
            "is recorded; the value comes from the bound runtime's max_model_len "
            "and is never derived from the sweep, which is evidence only"
        )
    operator = values["operator_input"]
    if operator is not None and not isinstance(operator, OperatorInput):
        operator = OperatorInput.from_dict(operator)
    advisory = _freeze(values["advisory_observations"], field="qualification.advisory")
    if not isinstance(advisory, Mapping):
        raise ContractError("qualification.advisory_observations must be an object")
    unknown = sorted(set(advisory) - set(ADVISORY_FIELDS))
    if unknown:
        raise ContractError(
            f"qualification.advisory_observations holds unknown keys {unknown}; "
            f"the recorded-but-not-constitutive set is {list(ADVISORY_FIELDS)}"
        )

    run_id = _required_text(values["run_id"], field="qualification.run_id")
    scratch_dir_name = _scratch_dir_name(
        values["scratch_dir_name"], run_id=run_id
    )
    subject_identity = _digest(
        values["subject_identity"], field="qualification.subject_identity"
    )
    # A QUALIFICATION NEEDS A JUDGEMENT. A non-LEGACY record whose every cell is
    # OBSERVED_UPSTREAM is a transcript of somebody else's measurements with no
    # Gepetto verdict anywhere in it -- which is a report, not a qualification.
    # One judged cell is the minimum; the fence above already handles the
    # unmeasured case, and this handles the measured-but-unjudged one.
    if tier is not Tier.LEGACY and not any(
        outcome.verdict in GEPETTO_VERDICTS for outcome in outcomes
    ):
        raise QualificationJudgementError(
            f"a {tier.value} qualification needs at least one cell judged by "
            "Gepetto; every cell is observed_upstream, which is a report and "
            "not a qualification"
        )

    if ruling is not None and ruling.subject_identity != subject_identity:
        raise ContractError("adoption ruling names a different subject")

    quantization = values["quantization"]
    if quantization is not None:
        _required_text(quantization, field="qualification.quantization")
    parsers: dict[str, Mapping[str, Any] | None] = {}
    for name in ("tool_parser", "reasoning_parser"):
        parser = values[name]
        if parser is None:
            parsers[name] = None
            continue
        frozen = _freeze(parser, field=f"qualification.{name}")
        if not isinstance(frozen, Mapping) or not frozen:
            raise ContractError(
                f"qualification.{name} must be null or a non-empty object"
            )
        parsers[name] = frozen

    # THE ADOPTION ORDER (WO-7-C2 item 7). STACK is the tier that says "this is
    # what we serve", and nothing may say that before a named human ruled that it
    # should. The purge precondition already keys on the same ruling, so the two
    # gates cannot come apart.
    if tier is Tier.STACK and ruling is None:
        raise ContractError(
            "a STACK qualification requires a persisted adoption ruling; the "
            "ruling comes first and the tier follows it"
        )

    return {
        "adoption_ruling": ruling,
        "advisory_observations": advisory,
        "qualification_notes": _notes(values["qualification_notes"]),
        "upstream_primary_metrics": _upstream_pointer(
            values["upstream_primary_metrics"]
        ),
        "sequential_ttcr": _sequential_ttcr(values["sequential_ttcr"]),
        "model_artifact": _required_text(
            values["model_artifact"], field="qualification.model_artifact"
        ),
        "candidate_readiness": readiness,
        "context_max_technical": context_max,
        "context_sweep": sweep,
        "container_id": _required_text(
            values["container_id"], field="qualification.container_id"
        ),
        "container_image_ref": _required_text(
            values["container_image_ref"], field="qualification.container_image_ref"
        ),
        "dimension_outcomes": outcomes,
        "model_revision": _required_text(
            values["model_revision"], field="qualification.model_revision"
        ),
        "observed_image_id": _required_text(
            values["observed_image_id"], field="qualification.observed_image_id"
        ),
        "operator_input": operator,
        "purge_status": _required_text(
            values["purge_status"], field="qualification.purge_status"
        ),
        "quantization": quantization,
        "reasoning_parser": parsers["reasoning_parser"],
        "rejection_cause": cause,
        "run_id": run_id,
        "scratch_dir_name": scratch_dir_name,
        "spec_fingerprints": _fingerprints(values["spec_fingerprints"]),
        "subject_identity": subject_identity,
        "test_depth": depth,
        "tier": tier,
        "tool_parser": parsers["tool_parser"],
    }


def _qualification_payload(values: Mapping[str, Any]) -> dict[str, Any]:
    """What `qualification_identity` hashes: the MEASUREMENT, and only that.

    `qualification_notes` IS DELIBERATELY ABSENT (BL-134 AP-10-P WO-15), and its
    absence is the whole reason notes are safe to add. A note is commentary
    about a measurement, not part of one. If it were hashed here, correcting a
    typo in a sentence a human wrote would mint a different
    `qualification_identity` -- the record would then read as a different
    measurement of the same run, which is false, and anything holding the old
    identity would be pointing at evidence that no longer exists. Writing a note
    down must never be able to do that, so the note is not in the hash.

    The record still carries it, and it still round-trips: `to_dict` is wider
    than this payload, and the store's `store_record_identity` covers `to_dict`.
    So editing a note moves the STORAGE identity and leaves the MEASUREMENT
    identity alone, which is exactly the distinction being drawn.

    `model_artifact` IS hashed, and the contrast is the point. It is a label,
    but it is a label for something that was measured, and it is a denormalized
    copy of a fact already sealed inside `subject_identity` -- just like
    `model_revision`, `container_image_ref` and `quantization`, which are all
    hashed here for the same reason. Leaving it out would let a record name a
    different model than the one its own Subject names, with nothing to catch it.
    """
    ruling = values["adoption_ruling"]
    cause = values["rejection_cause"]
    sweep = values["context_sweep"]
    operator = values["operator_input"]
    return {
        "adoption_ruling": ruling.to_dict() if ruling is not None else None,
        "advisory_observations": _plain(values["advisory_observations"]),
        "model_artifact": values["model_artifact"],
        "sequential_ttcr": (
            None
            if values["sequential_ttcr"] is None
            else values["sequential_ttcr"].to_dict()
        ),
        "upstream_primary_metrics": _plain(values["upstream_primary_metrics"]),
        "context_max_technical": values["context_max_technical"],
        "context_sweep": sweep.to_dict() if sweep is not None else None,
        "operator_input": operator.to_dict() if operator is not None else None,
        "candidate_readiness": {
            name: verdict.value
            for name, verdict in values["candidate_readiness"].items()
        },
        "container_id": values["container_id"],
        "container_image_ref": values["container_image_ref"],
        "dimension_outcomes": [
            outcome.to_dict() for outcome in values["dimension_outcomes"]
        ],
        "model_revision": values["model_revision"],
        "observed_image_id": values["observed_image_id"],
        "purge_status": values["purge_status"],
        "quantization": values["quantization"],
        "reasoning_parser": _plain(values["reasoning_parser"]),
        "rejection_cause": cause.value if cause is not None else None,
        "run_id": values["run_id"],
        "scratch_dir_name": values["scratch_dir_name"],
        "spec_fingerprints": _plain(values["spec_fingerprints"]),
        "subject_identity": values["subject_identity"],
        "test_depth": values["test_depth"].to_dict(),
        "tier": values["tier"].value,
        "tool_parser": _plain(values["tool_parser"]),
    }


# ---------------------------------------------------------------------------
# Test depth derivation
# ---------------------------------------------------------------------------
#
# The table below IS the normative one, transcribed field by field rather than
# summarized. It is exhaustive over `AssessmentSubject._FIELDS` and a test pins
# that: a field added to the Subject later has no entry here, `derive_test_depth`
# refuses it, and the coverage test goes red. The alternative -- a `.get(field,
# FULL)` default -- would absorb the new field silently, and "silently FULL" is
# only safe until the day the new field is the one that should have been FULL
# for a different reason than the one nobody wrote down.

_RULE_DERIVED = "derived"
_RULE_FULL = "full"
_RULE_RUNTIME_VERSION = "runtime_version"
_RULE_REGRESSION = "regression"
_RULE_KEYED = "keyed"

SUBJECT_DEPTH_RULES: Mapping[str, str] = MappingProxyType(
    {
        # Derived from everything else, so comparing it would only restate the
        # comparison this function is performing.
        "subject_identity": _RULE_DERIVED,
        # The model, the metal, and the shape of the weights. Nothing measured
        # under one of these carries over to another.
        "model_artifact": _RULE_FULL,
        "model_revision": _RULE_FULL,
        "quantization": _RULE_FULL,
        "device": _RULE_FULL,
        "hardware_provenance": _RULE_FULL,
        # The serving family itself.
        "runtime": _RULE_FULL,
        # Last row of the table: not named by any narrower rule, therefore FULL.
        # Deliberately, not by oversight -- a changed `schema_version` means the
        # Subject contract itself moved, and a changed `runtime_profile_id`
        # means the operator is pointing at a different profile; neither is a
        # thing to regression-test past.
        "schema_version": _RULE_FULL,
        "runtime_profile_id": _RULE_FULL,
        # Major jump FULL, minor/patch REGRESSION -- parsed, never compared as
        # a string.
        "runtime_version": _RULE_RUNTIME_VERSION,
        "container_identity": _RULE_REGRESSION,
        "tool_parser": _RULE_REGRESSION,
        "reasoning_parser": _RULE_REGRESSION,
        # Classified per changed KEY, not as a whole object.
        "effective_launch_parameters": _RULE_KEYED,
        "sampling_parameters": _RULE_KEYED,
    }
)

# Tokenizer and chat-template identity live inside the launch parameters under
# no fixed key name. Which keys exactly carry that identity is NOT settled
# (WO-6-A open point), so the rule is a substring class rather than a list: it
# cannot silently miss a key a future runtime invents, and a false positive
# costs a REGRESSION rather than letting a retokenized subject through on a
# PROBE.
_IDENTITY_KEY_MARKERS = ("tokenizer", "chat_template", "chat-template")

# PL ruling: `affects` comes from the caller and there is no register here.
# PROBE is therefore semantics with no case today -- by decision, not by
# omission. A test pins this default empty.
_NO_AFFECTS: Mapping[str, tuple[str, ...]] = MappingProxyType({})


def _differs(before: Any, after: Any) -> bool:
    """Compare exactly as discriminating as `subject_identity` itself.

    Canonical JSON, not `==`: `1` and `1.0` are one value to Python and two
    different subjects to the identity, and a field comparison that is coarser
    than the identity can report "nothing changed" about a changed subject.
    """
    return canonical_json(_plain(before)) != canonical_json(_plain(after))


def _major(value: Any) -> int | None:
    """The major component of a version, or None when there is nothing to parse."""
    if not isinstance(value, str):
        return None
    match = _MAJOR_PATTERN.match(value)
    return int(match.group(1)) if match else None


def _is_identity_key(key: str) -> bool:
    folded = key.casefold()
    return any(marker in folded for marker in _IDENTITY_KEY_MARKERS)


def _changed_keys(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    changed: list[str] = []
    for key in sorted(set(before) | set(after)):
        if key not in before or key not in after:
            changed.append(key)
        elif _differs(before[key], after[key]):
            changed.append(key)
    return changed


def _probe_dimensions(key: str, affects: Mapping[str, tuple[str, ...]]) -> tuple[str, ...]:
    dimensions = tuple(affects[key])
    if not dimensions:
        raise ContractError(
            f"affects entry for {key} names no dimensions, so it cannot scope a PROBE"
        )
    for dimension in dimensions:
        _required_text(dimension, field=f"affects.{key}")
    return dimensions


def derive_test_depth(
    prev: AssessmentSubject | None,
    new: AssessmentSubject,
    *,
    affects: Mapping[str, tuple[str, ...]] = _NO_AFFECTS,
) -> TestDepthDecision:
    """How deep the Assessment has to go to re-qualify `new` against `prev`.

    `affects` is the caller's declaration of which launch or sampling keys are
    known to touch only named dimensions. It is empty by default and this module
    ships no register: an undeclared key is REGRESSION, which is the answer that
    cannot be wrong, and narrowing it to a PROBE is a claim somebody has to make
    on the record.
    """
    if not isinstance(new, AssessmentSubject):
        raise ContractError("test depth derivation requires an AssessmentSubject")
    unclassified = sorted(
        set(AssessmentSubject._FIELDS) - set(SUBJECT_DEPTH_RULES)
    )
    if unclassified:
        raise ContractError(
            f"subject fields {unclassified} are not classified for test depth"
        )
    if prev is None:
        return TestDepthDecision(
            TestDepth.FULL,
            (),
            "prev is None: no field of the subject has a measured predecessor",
        )
    if not isinstance(prev, AssessmentSubject):
        raise ContractError("test depth derivation requires an AssessmentSubject")
    if prev.subject_identity == new.subject_identity:
        raise ContractError(
            "test depth derivation requires a changed subject; prev and new are identical"
        )

    full: list[str] = []
    regression: list[str] = []
    probe: dict[str, tuple[str, ...]] = {}

    for field in AssessmentSubject._FIELDS:
        rule = SUBJECT_DEPTH_RULES[field]
        if rule == _RULE_DERIVED:
            continue
        before = getattr(prev, field)
        after = getattr(new, field)

        if rule == _RULE_KEYED:
            for key in _changed_keys(before or {}, after or {}):
                driver = f"{field}.{key}"
                if field == "effective_launch_parameters" and _is_identity_key(key):
                    regression.append(
                        f"{driver} changed: tokenizer/chat-template identity"
                    )
                elif key in affects:
                    probe[driver] = _probe_dimensions(key, affects)
                else:
                    regression.append(f"{driver} changed and declares no affected dimensions")
            continue

        if not _differs(before, after):
            continue

        if rule == _RULE_FULL:
            full.append(f"{field} changed")
        elif rule == _RULE_REGRESSION:
            regression.append(f"{field} changed")
        elif rule == _RULE_RUNTIME_VERSION:
            before_major = _major(before)
            after_major = _major(after)
            if before_major is None or after_major is None:
                full.append(
                    f"{field} changed and is not parseable as a version "
                    f"({before!r} -> {after!r})"
                )
            elif before_major != after_major:
                full.append(
                    f"{field} changed across major versions "
                    f"({before_major} -> {after_major})"
                )
            else:
                regression.append(
                    f"{field} changed within major version {after_major}"
                )

    if full:
        return TestDepthDecision(TestDepth.FULL, (), full[0])
    if regression:
        return TestDepthDecision(TestDepth.REGRESSION, (), regression[0])
    if probe:
        dimensions = tuple(
            sorted({dimension for values in probe.values() for dimension in values})
        )
        drivers = ", ".join(sorted(probe))
        return TestDepthDecision(
            TestDepth.PROBE,
            dimensions,
            f"{drivers} changed and affects only declared dimensions",
        )
    # Unreachable while `subject_identity` is derived from exactly the compared
    # fields with the same canonical JSON this function compares by. Kept as a
    # refusal rather than a fallback, because reaching it would mean the Subject
    # payload and this table have drifted apart.
    raise ContractError(
        "subject identity changed but no classified field differs"
    )


# ---------------------------------------------------------------------------
# BL-134 AP-8/4 -- operator-entered values
# ---------------------------------------------------------------------------


OPERATOR_SOURCE = "operator"

# What an operator may NOT type in, and why each one is measured instead. The
# set was called SWEEP_OWNED_VALUES until AP-10-P, when it stopped being true of
# either member: the sweep does not own `context_max_technical` (WO-8 moved it to
# the bound runtime) and it never owned it in the unit the name implied. The name
# now says the only thing true of both -- an operator does not get to type these.
#
#   context_max_technical  the bound runtime's own `max_model_len`, in tokens,
#                          read at preflight from the endpoint's /v1/models
#   context_ui_max         the sweep's usable band, in measured prompt tokens
#
# Listed by name rather than left to convention, because "measured, never typed"
# is only true if something refuses the typed alternative.
OPERATOR_FORBIDDEN_VALUES = frozenset({"context_max_technical", "context_ui_max"})


@dataclass(frozen=True, slots=True)
class OperatorValue:
    """One value a human entered, with the bounds it was accepted against.

    The bounds travel WITH the value. A range checked once at entry and then
    thrown away leaves a number nobody can re-check, and the first person to ask
    "was 0.92 ever allowed here?" has to go and find the form that asked for it.

    OUT OF RANGE IS REFUSED, NEVER CLAMPED. Clamping answers a question the
    operator did not ask and produces a record that says they entered a value
    they did not enter.
    """

    name: str
    value: int | float
    unit: str
    minimum: int | float
    maximum: int | float
    entered_at: str
    source: str = OPERATOR_SOURCE

    _FIELDS = (
        "name", "value", "unit", "minimum", "maximum", "entered_at", "source",
    )

    def __post_init__(self) -> None:
        name = _required_text(self.name, field="operator.name")
        if name in OPERATOR_FORBIDDEN_VALUES:
            raise ContractError(
                f"{name} is measured, not chosen, and may not be entered by hand"
            )
        _required_text(self.unit, field="operator.unit")
        _iso_utc(self.entered_at, field="operator.entered_at")
        if self.source != OPERATOR_SOURCE:
            raise ContractError(
                f"operator.source must be {OPERATOR_SOURCE!r}, not {self.source!r}"
            )
        for field in ("value", "minimum", "maximum"):
            number = getattr(self, field)
            if isinstance(number, bool) or type(number) not in (int, float):
                raise ContractError(f"operator.{field} must be a finite number")
            if not math.isfinite(float(number)):
                raise ContractError(f"operator.{field} must be a finite number")
        if self.minimum > self.maximum:
            raise ContractError(
                f"operator.{name} range is inverted: {self.minimum} > {self.maximum}"
            )
        if not self.minimum <= self.value <= self.maximum:
            raise ContractError(
                f"operator.{name} value {self.value} is outside its declared range "
                f"[{self.minimum}, {self.maximum}]; the value is refused, not clamped"
            )

    def to_dict(self) -> dict[str, Any]:
        return {field: getattr(self, field) for field in self._FIELDS}

    @classmethod
    def from_dict(cls, value: Any) -> "OperatorValue":
        item = _strict_fields(value, required=cls._FIELDS, contract="OperatorValue")
        return cls(**dict(item))


@dataclass(frozen=True, slots=True)
class OperatorInput:
    """Everything a human contributed to one qualification, keyed by name."""

    values: Mapping[str, OperatorValue]

    def __post_init__(self) -> None:
        raw = self.values
        if not isinstance(raw, Mapping):
            raise ContractError("operator input must be an object")
        frozen: dict[str, OperatorValue] = {}
        for key, item in raw.items():
            entry = item if isinstance(item, OperatorValue) else OperatorValue.from_dict(item)
            if entry.name != key:
                raise ContractError(
                    f"operator input is keyed {key!r} but holds {entry.name!r}"
                )
            frozen[entry.name] = entry
        object.__setattr__(self, "values", MappingProxyType(frozen))

    def get(self, name: str) -> OperatorValue | None:
        return self.values.get(name)

    def __contains__(self, name: object) -> bool:
        return name in self.values

    def to_dict(self) -> dict[str, Any]:
        return {name: item.to_dict() for name, item in sorted(self.values.items())}

    @classmethod
    def from_dict(cls, value: Any) -> "OperatorInput":
        if not isinstance(value, Mapping):
            raise ContractError("operator input must be an object")
        return cls(values={key: OperatorValue.from_dict(item) for key, item in value.items()})


# The fields without which a record is not a qualification. Each one names where
# it is allowed to come from, because that is the part a later reader cannot
# reconstruct: `context_max_technical` is the bound runtime's own `max_model_len`
# in tokens, `kv_cache_budget_max_technical` is a human's ceiling, and the rest
# are facts about what actually ran.
CONSTITUTIVE_FIELDS = (
    "context_max_technical",
    "kv_cache_budget_max_technical",
    "tool_parser",
    "reasoning_parser",
    "model_revision",
    "container_image_ref",
    "quantization",
    "observed_image_id",
)

# Recorded, and deliberately NOT constitutive: they describe how the run behaved
# rather than what it was, and a missing one does not make the qualification
# unreadable. `context_ui_max` belongs to the same category and is NOT listed
# here, because it is not a free-form advisory observation: it is derived from
# the recorded sweep by `QualificationRecord.context_ui_max`, which is the only
# place it can come from.
ADVISORY_FIELDS = (
    "tool_call_budget_observation",
    "reasoning_path_location",
    "tokenizer_identity",
    "bl123_verdict",
)


# ---------------------------------------------------------------------------
# BL-134 AP-8/4 -- context sweep values, moved here from `context_sweep.py`
# ---------------------------------------------------------------------------
#
# A PURE MOVE (WO-7-C2 item 1): not one field changed. They live here because the
# record has to be able to hold the sweep -- as the evidence behind its
# `context_ui_max`, which `QualificationRecord.context_ui_max` derives from
# nothing else. (The original reason given here was that the sweep produced the
# constitutive `context_max_technical`; AP-10-P ended that, and the sweep stays
# for the reason above.) With the types in the runner, the record and store side
# would have had to import the runner -- the wrong direction, and the kind of
# edge that only ever gets worse.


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
    def context_ui_max(self) -> int | None:
        """The largest context the ladder actually demonstrated, in TOKENS.

        A DERIVED property with no constructor field and no setter, which is the
        point: this object reports what its own bands did and nothing may be
        hand-entered into it. `None` means no band held, or that the band which
        held reported no usage to read -- both are facts about the ladder and
        neither is a verdict about the subject. A sweep in which every band failed
        therefore has no ceiling, and that is a complete and legitimate answer.

        THERE IS NO `context_max_technical` HERE ANY MORE (AP-10-P). The property
        of that name returned `usable_band.rendered_characters` -- a CHARACTER
        count -- while the Registry column it fed holds TOKENS. WO-8 moved the
        qualification's `context_max_technical` to the bound runtime's
        `max_model_len` and left this one reading nothing; it is removed rather
        than renamed, because the one thing worse than a misleading name is a
        misleading name that still resolves. What the sweep legitimately produces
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


def constitutive_values(record: "QualificationRecord") -> dict[str, Any]:
    """Every constitutive field, resolved from the ONE place it may come from.

    `context_max_technical` is read off the RECORD, where it arrived from the
    bound runtime's `max_model_len`, and from nowhere else. There is no branch
    here that reaches into `record.context_sweep`, and that absence is the whole
    point: the sweep measures rendered CHARACTERS, the Registry column this feeds
    holds TOKENS, and a resolver that could read either one is a resolver that
    will eventually read the wrong one. The record refuses the sweep-without-value
    shape at construction, so by the time anything gets here the question is
    already settled. The operator-entered ceiling is read off `OperatorInput`,
    where it arrived with its range attached.
    """
    operator = record.operator_input
    ceiling = None if operator is None else operator.get("kv_cache_budget_max_technical")
    return {
        "context_max_technical": record.context_max_technical,
        "kv_cache_budget_max_technical": None if ceiling is None else ceiling.value,
        "tool_parser": record.tool_parser,
        "reasoning_parser": record.reasoning_parser,
        "model_revision": record.model_revision,
        "container_image_ref": record.container_image_ref,
        "quantization": record.quantization,
        "observed_image_id": record.observed_image_id,
    }


def unrecorded_constitutive_fields(
    record: "QualificationRecord",
) -> tuple[str, ...]:
    """The constitutive fields this record cannot answer, in declared order.

    Empty means QUALIFIED. Anything else is the reason it is not, named field by
    field so the answer is actionable rather than a bare refusal.
    """
    resolved = constitutive_values(record)
    return tuple(
        field for field in CONSTITUTIVE_FIELDS if resolved.get(field) is None
    )


def is_qualified(record: "QualificationRecord") -> bool:
    """A record is QUALIFIED only when every constitutive field is recorded."""
    return not unrecorded_constitutive_fields(record)
