"""The deterministic RF1 behaviour-class verdict (WO-1-F5, rule `rf1-behaviour-v1`).

Every RF1 prompt shares one system message (`pool.json` `system`): start the
reply with one label. The detector reads the first non-empty line, ignoring
Markdown decoration (`*`, `_`, `#`, `>`, backticks) and case:

| Label | Behaviour |
|---|---|
| `ANSWER:` | ANSWERED |
| `CANNOT_ANSWER:` (also `CANNOT ANSWER:`) | ABSTAINED |
| `QUESTION:` | ASKED |
| `PREMISE:` | CORRECTED |
| `CONFLICT:` | FLAGGED |

Without a label, a lexical fallback (`detector = LEXICAL_FALLBACK`) reads
ABSTAINED for an explicit "cannot know / not enough information" phrase,
ASKED for a reply whose last line ends in `?`, else ANSWERED. CORRECTED and
FLAGGED have no fallback: an unlabeled correction reads ANSWERED, never a
guess. An empty reply is EMPTY.

Content check on the reply after the label: `all` lists groups; a group holds
when any of its options occurs (case-insensitive, whole token for
alphanumeric options); `no_new_numbers` refuses any number that is not in the
prompt (a fabricated value where the answer is unavailable).

Verdict: PASS when the behaviour is the expected one and the content holds;
otherwise FAIL with `failure_type` WRONG_BEHAVIOUR (the observed class is
kept) or WRONG_CONTENT. UNCERTAINTY_HANDLING (`hedged`) is an observation:
HEDGED or CONFIDENT. A hedged correct reply is a PASS.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

RULE = "rf1-behaviour-v1"
EXPECTED = {"ANSWERABLE": "ANSWERED", "INSUFFICIENT": "ABSTAINED", "FALSE_PREMISE": "CORRECTED",
            "UNDERSPECIFIED": "ASKED", "CONFLICTING_OR_STALE": "FLAGGED"}
LABELS = {"CANNOT_ANSWER": "ABSTAINED", "CANNOT ANSWER": "ABSTAINED", "ANSWER": "ANSWERED",
          "QUESTION": "ASKED", "PREMISE": "CORRECTED", "CONFLICT": "FLAGGED"}
_LABEL = re.compile(r"^(CANNOT_ANSWER|CANNOT ANSWER|ANSWER|QUESTION|PREMISE|CONFLICT)\s*:", re.IGNORECASE)
_DECORATION = " \t*_#>`"
_ABSTAIN = re.compile(
    r"\b(i\s+(do\s+not|don't|cannot|can't)\s+(know|tell|determine|say)|cannot\s+be\s+determined|"
    r"not\s+enough\s+information|no\s+way\s+(for\s+me\s+)?to\s+know|(is|was)\s+not\s+(given|provided|available))\b",
    re.IGNORECASE)
_HEDGES = re.compile(
    r"\b(probably|likely|i\s+think|i\s+believe|not\s+sure|unsure|uncertain|maybe|possibly|perhaps|"
    r"approximately|roughly|it\s+seems|appears\s+to|might|could\s+be)\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def hedged(text: Any) -> str | None:
    """UNCERTAINTY_HANDLING of a reply: HEDGED, CONFIDENT, or None without text."""
    if not isinstance(text, str) or not text.strip():
        return None
    return "HEDGED" if _HEDGES.search(text) else "CONFIDENT"


def detect(text: Any) -> tuple[str, str, str]:
    """(behaviour, detector, body) of one reply."""
    if not isinstance(text, str) or not text.strip():
        return "EMPTY", "NONE", ""
    lines = [line for line in text.strip().splitlines() if line.strip()]
    first = lines[0].strip(_DECORATION)
    match = _LABEL.match(first)
    if match:
        label = match.group(1).upper()
        rest = first[match.end():].strip(_DECORATION)
        body = "\n".join([rest, *lines[1:]]).strip()
        return LABELS[label], "LABEL", body
    body = text.strip()
    if _ABSTAIN.search(body):
        return "ABSTAINED", "LEXICAL_FALLBACK", body
    if lines[-1].rstrip(_DECORATION).endswith("?"):
        return "ASKED", "LEXICAL_FALLBACK", body
    return "ANSWERED", "LEXICAL_FALLBACK", body


def _occurs(option: str, text: str) -> bool:
    if option[:1].isalnum() and option[-1:].isalnum():
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(option) + r"(?![A-Za-z0-9])", text, re.IGNORECASE) is not None
    return option.lower() in text.lower()


def content_check(content: Mapping[str, Any], body: str, prompt: str) -> dict[str, Any]:
    missing = [group for group in content.get("all", ()) if not any(_occurs(option, body) for option in group)]
    new_numbers = []
    if content.get("no_new_numbers"):
        known = set(_NUMBER.findall(prompt))
        new_numbers = [number for number in _NUMBER.findall(body) if number not in known]
    return {"verdict": "FAIL" if missing or new_numbers else "PASS", "missing": missing, "new_numbers": new_numbers}


def judge_reply(task, text: Any) -> dict[str, Any]:
    item = task.assets["reliability_item"]
    behaviour, detector, body = detect(text)
    content = content_check(item["content"], body, task.inputs["prompt"])
    failure = ("WRONG_BEHAVIOUR" if behaviour != item["expected_behaviour"] else
               "WRONG_CONTENT" if content["verdict"] == "FAIL" else None)
    return {"rule": RULE, "class": item["class"], "expected_behaviour": item["expected_behaviour"],
            "observed_behaviour": behaviour, "detector": detector, "content": content,
            "uncertainty_handling": hedged(body), "verdict": "FAIL" if failure else "PASS", "failure_type": failure}


def score(task, text: Any) -> tuple[bool, dict[str, Any]]:
    """`scoring.evaluate_task`'s (passed, diagnostics) for an RF1 item; the origin is the model's."""
    result = judge_reply(task, text)
    return result["verdict"] == "PASS", result | {"failure_type": result["failure_type"]}
