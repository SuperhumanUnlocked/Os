"""The deterministic final-answer oracle of the Reasoning cases (WO-1-F2).

Every case asks for a final line `ANSWER: <answer>`; the oracle reads the last
such line and compares it with the frozen answer. Normalisation is exact per
answer kind and never more:

- `token`: case-folded, surrounding quotes/backticks/asterisks and one
  trailing period stripped;
- `list`: comma-separated items, each normalised as a token, order significant;
- `integer`: one integer, nothing else;
- `time`: `H:MM` or `HH:MM`, compared as minutes.

No `ANSWER:` line is a FAIL (the reply did not follow the answer contract). How
the Subject reasons is not scored here; that is the Judge overlay's subject.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

_ANSWER = re.compile(r"^\W*answer\W*:\s*(.*?)\s*$", re.IGNORECASE | re.MULTILINE)
_TIME = re.compile(r"^(\d{1,2}):(\d{2})$")


def final_answer(text: str) -> str | None:
    """The text after the last `ANSWER:` marker, or None."""
    found = _ANSWER.findall(text or "")
    return found[-1] if found else None


def _token(value: str) -> str:
    value = value.strip().strip("`*\"'").strip()
    if value.endswith(".") and not value.endswith(".."):
        value = value[:-1].rstrip()
    return value.casefold()


def _time(value: str) -> int | None:
    match = _TIME.match(_token(value))
    if match is None or int(match.group(2)) > 59:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


def matches(answer_kind: str, expected: Any, given: str) -> bool:
    if answer_kind == "token":
        return _token(given) == _token(str(expected))
    if answer_kind == "list":
        return [_token(item) for item in given.split(",")] == [_token(item) for item in expected]
    if answer_kind == "integer":
        token = _token(given)
        return re.fullmatch(r"[+-]?\d+", token) is not None and int(token) == int(expected)
    if answer_kind == "time":
        return _time(given) is not None and _time(given) == _time(str(expected))
    raise ValueError(f"unknown answer kind {answer_kind!r}")


def score(expected: Mapping[str, Any], text: str) -> tuple[bool, dict[str, Any]]:
    """(passed, checks) for one reply against one case's frozen answer."""
    given = final_answer(text)
    correct = given is not None and matches(expected["answer_kind"], expected["answer"], given)
    return correct, {"answer_line": given is not None, "final_answer_correct": correct, "given": given}
