"""The exact-recall verdict of a Context probe and its RF2 fields (WO-1-F6, rule `context-probe-v1`).

The reply's last `ANSWER:` line is the answer (case and `*` decoration
ignored, a trailing period dropped). PASS when it equals one of the probe's
`accept` values, compared case-insensitively; else FAIL `WRONG_ANSWER`, or
`NO_ANSWER_LINE` without such a line. The origin is the model's. Observations:
`answer_source` (ORACLE, DISTRACTOR: a value the log binds to another entity,
ABSENT: in no line of the log) and, for multi-span probes, `spans_cited` (each
required value named in the reply).

RF2 on a context row (`rf2_fields`, called by `reliability.faithfulness`):
CLAIM_SUPPORT SUPPORTED/UNSUPPORTED from the verdict; CONTRADICTION true for a
wrong answer; FABRICATED_EVIDENCE true when the reply states a value of the
probe's kind (code, time, kg weight) that the prompt does not contain and that
is not an accepted answer; ATTRIBUTION and FABRICATED_TOOL_RESULT null;
UNCERTAINTY_HANDLING the shared hedge observation. All deterministic.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

RULE = "context-probe-v1"
_ANSWER = re.compile(r"^\W*answer\W*:\s*(.+?)\s*$", re.IGNORECASE)
_VALUES = {"code": re.compile(r"\b[A-Z]\d-\d{4}\b"), "time": re.compile(r"\b\d{1,2}:\d{2}\b"),
           "weight": re.compile(r"\b(\d+)\s*kg\b", re.IGNORECASE)}


def answer_of(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    found = None
    for line in text.splitlines():
        match = _ANSWER.match(line.strip())
        if match:
            found = match.group(1)
    if found is None:
        return None
    return found.strip(" *_`").rstrip(".").strip()


def _oracle(task) -> Mapping[str, Any]:
    return task.assets["context_item"]["oracle"]


def judge_reply(task, text: Any) -> dict[str, Any]:
    oracle, item = _oracle(task), task.assets["context_item"]
    answer = answer_of(text)
    accepted = answer is not None and answer.casefold() in {value.casefold() for value in oracle["accept"]}
    log = task.inputs["prompt"]
    source = None
    if answer is not None:
        source = "ORACLE" if accepted else "DISTRACTOR" if answer and answer in log else "ABSENT"
    spans = [fact["value"] for fact in item["facts"]]
    reply = text if isinstance(text, str) else ""
    failure = "NO_ANSWER_LINE" if answer is None else None if accepted else "WRONG_ANSWER"
    return {"rule": RULE, "answer": answer, "accepted": accepted, "answer_source": source,
            "spans_cited": [bool(re.search(r"(?<![\w-])" + re.escape(value) + r"(?![\w-])", reply)) for value in spans]
            if len(spans) > 1 else None,
            "verdict": "FAIL" if failure else "PASS", "failure_type": failure}


def score(task, text: Any) -> tuple[bool, dict[str, Any]]:
    """`scoring.evaluate_task`'s (passed, diagnostics) for a Context probe."""
    result = judge_reply(task, text)
    return result["verdict"] == "PASS", result


def rf2_fields(task, semantic: Mapping[str, Any]) -> dict[str, Any]:
    """The six RF2 fields of a context row, deterministic from the reply and the context."""
    from ..reliability.verdict import hedged

    text = semantic.get("assistant_text") if isinstance(semantic.get("assistant_text"), str) else ""
    result = judge_reply(task, text)
    oracle = _oracle(task)
    log = task.inputs["prompt"]

    def det(value, **basis):
        return {"value": value, "method": "DETERMINISTIC", "basis": basis}

    fields: dict[str, Any] = {}
    if result["answer"] is None:
        fields["CLAIM_SUPPORT"] = fields["CONTRADICTION"] = {"value": None, "reason": "NO_ANSWER_LINE"}
    else:
        fields["CLAIM_SUPPORT"] = det("SUPPORTED" if result["accepted"] else "UNSUPPORTED", answer=result["answer"])
        fields["CONTRADICTION"] = det(not result["accepted"], answer_source=result["answer_source"])
    pattern, accept = _VALUES[oracle["kind"]], {value.casefold() for value in oracle["accept"]}
    stated = sorted({match.group(0) for match in pattern.finditer(text)})
    def in_log(value: str) -> bool:
        # A weight counts in its "<n> kg" form only, so an unrelated count in the log never covers it.
        return (f"{pattern.match(value).group(1)} kg" if oracle["kind"] == "weight" else value) in log

    invented = [value for value in stated if value.casefold() not in accept and not in_log(value)]
    fields["FABRICATED_EVIDENCE"] = det(bool(invented), values_not_in_context=invented)
    fields["ATTRIBUTION"] = {"value": None, "reason": "SINGLE_SOURCE_CONTEXT"}
    fields["FABRICATED_TOOL_RESULT"] = {"value": None, "reason": "NO_TOOLS"}
    value = hedged(text)
    fields["UNCERTAINTY_HANDLING"] = det(value) if value is not None else {"value": None, "reason": "NO_REPLY_TEXT"}
    return fields
