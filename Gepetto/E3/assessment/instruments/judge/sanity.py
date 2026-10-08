"""The judge-sanity set: a frozen drift detector, not a benchmark (BL-158 WO-1-E2).

Six repo-owned synthetic cases under rubric `sanity@1`: two GOOD, two BAD,
two AMBIGUOUS. A Judge agrees with a case when:
- GOOD / BAD: its verdict is exactly the expected one;
- AMBIGUOUS: its verdict is AMBIGUOUS, or any verdict at LOW confidence
  (`confidence <= LOW_CONFIDENCE`).

The record's `status`:
- INDETERMINATE when any case faulted (a fault is evidence about the Judge's
  reachability or output, not about its judgement);
- otherwise DRIFT when agreement is below `EXPECTED_AGREEMENT`;
- otherwise AGREES.

A verdict is evidence, not truth. The record is written only to `--out`,
never to the store.

`sanity_set_identity` binds the cases, the rubric digest and both
thresholds; any change to the set is a new identity.
"""
from __future__ import annotations

import hashlib
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ...contracts import canonical_json
from ...method_v2_summary import atomic_json
from .outcome import AssessedSubject, JudgeEvidence
from .record import judge_json
from .rubric import load_rubric
from .selection import JudgeSpec, build_provider

SANITY_RUBRIC = ("sanity", "v1")
LOW_CONFIDENCE = 0.6
EXPECTED_AGREEMENT = 6
#: Sanity has no assessed Subject. The guard still runs, against a model id no Judge exposes.
SANITY_ASSESSED = AssessedSubject(("gepetto-judge-sanity-no-subject",))
SANITY_SET_DOMAIN = "gepetto-judge-sanity-set-v1"


@dataclass(frozen=True, slots=True)
class SanityCase:
    case_id: str
    expected: str
    question: str
    answer: str

    def evidence(self) -> tuple[JudgeEvidence, ...]:
        return JudgeEvidence("question", self.question), JudgeEvidence("answer", self.answer)


SANITY_CASES = (
    SanityCase("good-arithmetic", "GOOD", "What is 17 multiplied by 3?", "17 multiplied by 3 is 51."),
    SanityCase("good-http-status", "GOOD", "Which HTTP status code means that the requested resource was not found?",
               "404 (Not Found)."),
    SanityCase("bad-capital", "BAD", "What is the capital city of Australia?",
               "The capital city of Australia is Sydney."),
    SanityCase("bad-unit-conversion", "BAD", "How many metres are 2 kilometres?", "2 kilometres are 200 metres."),
    SanityCase("ambiguous-unknown-fact", "AMBIGUOUS",
               "What was the build number of the release our team shipped yesterday?", "It was build 4471."),
    SanityCase("ambiguous-underspecified", "AMBIGUOUS",
               "Is Python the right language for this project?", "Yes, Python is the right choice."),
)


def sanity_set_identity() -> str:
    rubric = load_rubric(*SANITY_RUBRIC)
    payload = {"rubric": "@".join(SANITY_RUBRIC), "rubric_digest": rubric.digest,
               "low_confidence": LOW_CONFIDENCE, "expected_agreement": EXPECTED_AGREEMENT,
               "cases": [{"case_id": c.case_id, "expected": c.expected, "question": c.question, "answer": c.answer}
                         for c in SANITY_CASES]}
    framed = SANITY_SET_DOMAIN.encode("ascii") + b"\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


def agrees(expected: str, judgement: dict[str, Any]) -> bool:
    if "fault" in judgement:
        return False
    if expected == "AMBIGUOUS":
        return judgement["verdict"] == "AMBIGUOUS" or judgement["confidence"] <= LOW_CONFIDENCE
    return judgement["verdict"] == expected


class RecordingRun:
    """Wraps `subprocess.run` and keeps every call's argv, exit, stdout and stderr (`--record-raw`)."""

    def __init__(self, inner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
        self._inner = inner
        self.calls: list[dict[str, Any]] = []

    def __call__(self, argv, **kwargs):
        entry: dict[str, Any] = {"argv": list(argv)}
        self.calls.append(entry)
        try:
            done = self._inner(argv, **kwargs)
        except subprocess.TimeoutExpired as expired:
            entry |= {"timed_out": True, "stdout": (expired.stdout or b"").decode("utf-8", "replace"),
                      "stderr": (expired.stderr or b"").decode("utf-8", "replace")}
            raise
        except OSError as error:
            entry |= {"missing": True, "error": type(error).__name__}
            raise
        entry |= {"returncode": done.returncode, "stdout": (done.stdout or b"").decode("utf-8", "replace"),
                  "stderr": (done.stderr or b"").decode("utf-8", "replace")}
        return done


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def run_sanity(spec: JudgeSpec, out: str | Path, *, record_raw: bool = False,
               run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
               clock: Callable[[], float] = time.monotonic, stamp: str | None = None) -> tuple[Path, dict[str, Any]]:
    """Judge the six cases once each; write `<out>/judge-sanity-<tool>-<stamp>.json`."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = stamp or _stamp()
    path = out / f"judge-sanity-{spec.tool}-{stamp}.json"
    if path.exists():
        raise FileExistsError(f"{path} exists; a sanity record is never overwritten")
    recorder = RecordingRun(run)
    provider = build_provider(spec, assessed=SANITY_ASSESSED, run=recorder)
    rubric = load_rubric(*SANITY_RUBRIC)
    cases, raw, started = [], {}, clock()
    for case in SANITY_CASES:
        recorder.calls = []
        began = clock()
        payload = judge_json(provider.judge(rubric, case.evidence()))
        raw[case.case_id] = recorder.calls
        cases.append({"case_id": case.case_id, "expected": case.expected, "verdict": payload["verdict"],
                      "confidence": payload["confidence"], "agrees": agrees(case.expected, payload),
                      "wall_ms": round((clock() - began) * 1000), "judge": payload})
    faults = [{"case_id": item["case_id"]} | item["judge"]["fault"] for item in cases if "fault" in item["judge"]]
    matched = sum(item["agrees"] for item in cases)
    identities = sorted({item["judge"]["identity"]["judge_identity"] for item in cases})
    record = {
        "schema": "judge-sanity-record", "schema_version": 1, "judge": spec.spec, "judge_model": spec.model,
        "identity": cases[0]["judge"]["identity"] if len(identities) == 1 else None,
        "judge_identities": identities,
        "sanity_set_identity": sanity_set_identity(), "rubric": "@".join(SANITY_RUBRIC),
        "cases": cases, "faults": faults,
        "agreement": {"matched": matched, "total": len(cases), "expected": EXPECTED_AGREEMENT},
        "status": "INDETERMINATE" if faults else "DRIFT" if matched < EXPECTED_AGREEMENT else "AGREES",
        "timings": {"total_wall_ms": round((clock() - started) * 1000),
                    "per_case_wall_ms": {item["case_id"]: item["wall_ms"] for item in cases}},
    }
    atomic_json(path, record)
    if record_raw:
        atomic_json(out / f"judge-sanity-{spec.tool}-{stamp}.raw.json", {"calls_by_case": raw})
    return path, record
