"""The one Judge interface, its two results, and the facts every provider shares.

`JudgeProvider.judge(rubric, evidence)` returns a `JudgeResponse` or a
`JudgeFault`, never raises for a Judge-side problem. D9: an unreachable Judge,
a defective rubric, malformed output or a timeout is a Gepetto or
INDETERMINATE fact, never the Subject's failure. Fault details are
deterministic tokens (no message, no stderr, no time), because `judge_json` is
bound by the domain-v2 qualification identity.

The one thing a provider raises is `SelfJudgingRefused`: a Judge whose model
id or endpoint equals the assessed Subject's is a configuration that must not
run, not a fact to record.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

from .identity import JudgeSubject
from .rubric import Rubric

JUDGE_OUTPUT_INVALID = "JUDGE_OUTPUT_INVALID"
JUDGE_UNAVAILABLE = "JUDGE_UNAVAILABLE"
JUDGE_RUBRIC_INVALID = "JUDGE_RUBRIC_INVALID"
#: Fault code -> D9 attribution (`scoring.ATTRIBUTIONS`).
FAULT_ATTRIBUTION = {
    JUDGE_OUTPUT_INVALID: "GEPETTO",
    JUDGE_UNAVAILABLE: "INDETERMINATE",
    JUDGE_RUBRIC_INVALID: "GEPETTO",
}
VERDICT_KEYS = ("verdict", "confidence", "rationale", "evidence_refs")


class JudgeError(Exception):
    """A Judge configuration that must not run."""


class SelfJudgingRefused(JudgeError):
    """The assessed Subject would judge itself."""


@dataclass(frozen=True, slots=True)
class JudgeEvidence:
    """One piece of evidence the Judge reads; `ref` is what a verdict cites."""

    ref: str
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.ref, str) or not self.ref.strip() or self.ref != self.ref.strip():
            raise JudgeError("judge evidence ref must be a non-empty trimmed string")
        if not isinstance(self.text, str):
            raise JudgeError("judge evidence text must be a string")


def _norm(value: str) -> str:
    return value.strip().rstrip("/").casefold()


@dataclass(frozen=True, slots=True)
class AssessedSubject:
    """What the Judge must not be: the assessed Subject's model ids and endpoint."""

    model_ids: tuple[str, ...]
    endpoint: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.model_ids, tuple) or not self.model_ids or any(
                not isinstance(item, str) or not item.strip() for item in self.model_ids):
            raise JudgeError("assessed subject needs at least one model id")

    def refuse(self, *, model: str | None = None, endpoint: str | None = None) -> None:
        if model is not None and _norm(model) in {_norm(item) for item in self.model_ids}:
            raise SelfJudgingRefused(f"judge model {model!r} is the assessed Subject's model")
        if endpoint is not None and self.endpoint is not None and _norm(endpoint) == _norm(self.endpoint):
            raise SelfJudgingRefused("judge endpoint is the assessed Subject's endpoint")


def raw_ref(raw: bytes) -> str:
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


@dataclass(frozen=True, slots=True)
class JudgeResponse:
    subject: JudgeSubject
    verdict: str
    confidence: float
    rationale: str
    evidence_refs: tuple[str, ...]
    raw_ref: str
    raw: bytes = field(default=b"", repr=False)


@dataclass(frozen=True, slots=True)
class JudgeFault:
    code: str
    detail: str
    subject: JudgeSubject
    raw_ref: str | None = None
    raw: bytes = field(default=b"", repr=False)

    def __post_init__(self) -> None:
        if self.code not in FAULT_ATTRIBUTION:
            raise JudgeError(f"unknown judge fault {self.code!r}")

    @property
    def attribution(self) -> str:
        return FAULT_ATTRIBUTION[self.code]


class JudgeProvider(Protocol):
    def judge(self, rubric: Rubric, evidence: Iterable[JudgeEvidence]) -> JudgeResponse | JudgeFault: ...


def verdict_schema(rubric: Rubric) -> dict[str, Any]:
    """The JSON Schema a Judge's answer must satisfy (closed verdict set)."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(VERDICT_KEYS),
        "properties": {
            "verdict": {"type": "string", "enum": list(rubric.verdicts)},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "rationale": {"type": "string"},
            "evidence_refs": {"type": "array", "items": {"type": "string"}},
        },
    }


def build_prompt(rubric: Rubric, evidence: tuple[JudgeEvidence, ...]) -> str:
    """The `JUDGEMENT_PROTOCOL` framing; the whole input the Judge reads."""
    blocks = "\n".join(
        f"<evidence ref={json.dumps(item.ref)}>\n{item.text}\n</evidence>" for item in evidence)
    return (
        f"You are a judge applying the rubric {rubric.ref}. Judge only the evidence below; "
        "use no tools and no outside knowledge of the system under test.\n\n"
        f"<rubric>\n{rubric.body.strip()}\n</rubric>\n\n{blocks}\n\n"
        "Answer with exactly one JSON object and nothing else: "
        f'{{"verdict": one of {json.dumps(list(rubric.verdicts))}, '
        '"confidence": a number from 0 to 1, "rationale": a short reason, '
        '"evidence_refs": the refs of the evidence the verdict rests on}.\n'
    )


def parse_verdict(payload: Any, rubric: Rubric, evidence: tuple[JudgeEvidence, ...]) -> dict[str, Any] | str:
    """The verdict fields, or a deterministic defect token (-> JUDGE_OUTPUT_INVALID)."""
    if not isinstance(payload, dict):
        return "NOT_AN_OBJECT"
    if set(payload) != set(VERDICT_KEYS):
        return "KEYS"
    verdict, confidence, rationale, refs = (payload[key] for key in VERDICT_KEYS)
    if verdict not in rubric.verdicts:
        return "VERDICT_OUTSIDE_SET"
    if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence) or not 0 <= confidence <= 1):
        return "CONFIDENCE"
    if not isinstance(rationale, str) or not rationale.strip():
        return "RATIONALE"
    known = {item.ref for item in evidence}
    if not isinstance(refs, list) or any(not isinstance(ref, str) or ref not in known for ref in refs):
        return "EVIDENCE_REFS"
    return {"verdict": verdict, "confidence": float(confidence), "rationale": rationale.strip(),
            "evidence_refs": tuple(dict.fromkeys(refs))}


def parse_json_object(text: str) -> Any:
    """Strict: the whole text is one JSON value, or None."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
