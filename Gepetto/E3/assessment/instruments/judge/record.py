"""The frozen `judge_json` shape and its writer helper (nothing writes to the store yet).

    {identity, verdict, confidence, rationale, evidence_refs[], raw_ref, fault?}

`identity` is the whole `JudgeSubject.to_dict()` (every field plus the
derived `judge_identity`), so the row carries the Judge losslessly and
`JudgeSubject.from_dict` recomputes it. A response has no `fault` key; a
fault has `verdict`, `confidence` and `rationale` null, `evidence_refs` empty,
`raw_ref` null when no output was produced, and
`fault = {code, attribution, detail}`. The object is the value of
`assessment_db.Observation.judge` (`observations.judge_json`, bound by the
domain-v2 qualification identity).
"""
from __future__ import annotations

from typing import Any, Mapping

from ...contracts import ContractError, canonical_json
from .identity import JudgeSubject
from .outcome import FAULT_ATTRIBUTION, JudgeFault, JudgeResponse

JUDGE_JSON_KEYS = ("identity", "verdict", "confidence", "rationale", "evidence_refs", "raw_ref")
#: The summary-row keys the judge pass writes and copies into `result.json` (WO-1-E2):
#: the reference judgement and the adjudications.
RESULT_JUDGE_KEYS = ("judge", "judge_adjudications")


def judge_json(outcome: JudgeResponse | JudgeFault) -> dict[str, Any]:
    if isinstance(outcome, JudgeResponse):
        payload = {
            "identity": outcome.subject.to_dict(), "verdict": outcome.verdict,
            "confidence": outcome.confidence, "rationale": outcome.rationale,
            "evidence_refs": list(outcome.evidence_refs), "raw_ref": outcome.raw_ref,
        }
    elif isinstance(outcome, JudgeFault):
        payload = {
            "identity": outcome.subject.to_dict(), "verdict": None, "confidence": None,
            "rationale": None, "evidence_refs": [], "raw_ref": outcome.raw_ref,
            "fault": {"code": outcome.code, "attribution": outcome.attribution, "detail": outcome.detail},
        }
    else:
        raise ContractError("judge_json takes a JudgeResponse or a JudgeFault")
    return validate_judge_json(payload)


def validate_judge_json(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Refuse anything that is not the frozen shape; return a plain copy."""
    if not isinstance(payload, Mapping):
        raise ContractError("judge_json must be an object")
    keys = set(payload)
    fault = payload.get("fault")
    if keys not in ({*JUDGE_JSON_KEYS}, {*JUDGE_JSON_KEYS, "fault"}):
        raise ContractError(f"judge_json must hold exactly {JUDGE_JSON_KEYS} and an optional fault")
    JudgeSubject.from_dict(payload["identity"])
    refs = payload["evidence_refs"]
    if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref for ref in refs):
        raise ContractError("judge_json.evidence_refs must be a list of non-empty strings")
    if "fault" in keys:
        if (not isinstance(fault, Mapping) or set(fault) != {"code", "attribution", "detail"}
                or FAULT_ATTRIBUTION.get(fault["code"]) != fault["attribution"]
                or not isinstance(fault["detail"], str) or not fault["detail"]):
            raise ContractError("judge_json.fault must be {code, attribution, detail} of a known fault")
        if any(payload[key] is not None for key in ("verdict", "confidence", "rationale")) or refs:
            raise ContractError("a faulted judge_json carries no verdict")
    else:
        if not isinstance(payload["verdict"], str) or not isinstance(payload["rationale"], str):
            raise ContractError("judge_json.verdict and rationale must be strings")
        confidence = payload["confidence"]
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise ContractError("judge_json.confidence must be a number in [0, 1]")
        if not isinstance(payload["raw_ref"], str):
            raise ContractError("a judged judge_json carries its raw_ref")
    canonical_json(payload)
    return {key: (dict(value) if isinstance(value, Mapping) else list(value) if isinstance(value, list)
                  else value) for key, value in payload.items()}
