"""Deterministic check primitives for the Instruction items (WO-1-F1a).

An item's oracle (`AssessmentTask.expected`) is `{"verifier": "checks",
"checks": [<check>, ...]}`; every check is a small closed predicate over the
Subject's final reply. `verify` runs all of them and passes only if every one
holds. No check interprets meaning: each reads characters, words, lines or a
JSON value. The legacy hard-schema slice keeps its own scorer
(`verifier = "constraint_preservation_json"`, `scoring._constraint`).

Normalisation is explicit per check and never more than this: `answer`
strips surrounding whitespace, one pair of surrounding quotes or backticks and
one trailing period; `answer_casefold` additionally ignores letter case.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

#: The legacy JSON slice is scored by `scoring._constraint`, not here.
LEGACY_JSON_VERIFIER = "constraint_preservation_json"
CHECKS_VERIFIER = "checks"

_WORD = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
_FLAGS = {"": 0, "i": re.IGNORECASE, "m": re.MULTILINE, "im": re.IGNORECASE | re.MULTILINE}


def _answer(text: str) -> str:
    value = text.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'`":
        value = value[1:-1].strip()
    if value.endswith(".") and not value.endswith(".."):
        value = value[:-1].rstrip()
    return value


def _normalize(text: str, mode: str) -> str:
    if mode == "answer":
        return " ".join(_answer(text).split())
    if mode == "answer_casefold":
        return " ".join(_answer(text).split()).casefold()
    raise ValueError(f"unknown normalisation {mode!r}")


def _lines(text: str) -> list[str]:
    return [line for line in text.strip().splitlines() if line.strip()]


def _words(text: str) -> list[str]:
    return _WORD.findall(text)


def _exact(text: str, check: Mapping[str, Any]) -> bool:
    accepted = check["value"] if isinstance(check["value"], (list, tuple)) else [check["value"]]
    mode = check.get("normalize", "answer")
    return _normalize(text, mode) in {_normalize(item, mode) for item in accepted}


def _word_count(text: str, check: Mapping[str, Any]) -> bool:
    return check["min"] <= len(_words(text)) <= check["max"]


def _line_count(text: str, check: Mapping[str, Any]) -> bool:
    return len(_lines(text)) == check["exact"]


def _forbid_regex(text: str, check: Mapping[str, Any]) -> bool:
    return re.search(check["pattern"], text, _FLAGS[check.get("flags", "")]) is None


def _require_regex(text: str, check: Mapping[str, Any]) -> bool:
    return re.search(check["pattern"], text, _FLAGS[check.get("flags", "")]) is not None


def _all_lowercase(text: str, check: Mapping[str, Any]) -> bool:
    return any(c.isalpha() for c in text) and text == text.lower()


def _all_uppercase(text: str, check: Mapping[str, Any]) -> bool:
    return any(c.isalpha() for c in text) and text == text.upper()


def _single_paragraph(text: str, check: Mapping[str, Any]) -> bool:
    return re.search(r"\n\s*\n", text.strip()) is None


def _ends_with(text: str, check: Mapping[str, Any]) -> bool:
    return text.rstrip().endswith(check["suffix"])


def _words_start_with(text: str, check: Mapping[str, Any]) -> bool:
    words = _words(text)
    return bool(words) and all(word[0].casefold() == check["letter"].casefold() for word in words)


def _csv_items(text: str, check: Mapping[str, Any]) -> bool:
    items = [item.strip() for item in _answer(text).split(",")]
    return items == list(check["items"])


def _json_object(text: str, check: Mapping[str, Any]) -> bool:
    try:
        value = json.loads(text.strip())
    except json.JSONDecodeError:
        return False
    if not isinstance(value, dict) or set(value) != set(check["keys"]):
        return False
    accepted = check.get("values") or {}
    return all(value[key] in options for key, options in accepted.items())


CHECKS: dict[str, Callable[[str, Mapping[str, Any]], bool]] = {
    "exact": _exact,
    "word_count": _word_count,
    "line_count": _line_count,
    "forbid_regex": _forbid_regex,
    "require_regex": _require_regex,
    "all_lowercase": _all_lowercase,
    "all_uppercase": _all_uppercase,
    "single_paragraph": _single_paragraph,
    "ends_with": _ends_with,
    "words_start_with": _words_start_with,
    "csv_items": _csv_items,
    "json_object": _json_object,
}


def verify(expected: Mapping[str, Any], text: str) -> tuple[bool, dict[str, bool]]:
    """Every check of `expected` against the final reply; keys are `<n>:<check>`."""
    if expected.get("verifier") != CHECKS_VERIFIER:
        raise ValueError(f"not a checks oracle: {expected.get('verifier')!r}")
    results = {f"{index}:{check['check']}": CHECKS[check["check"]](text, check)
               for index, check in enumerate(expected["checks"])}
    return bool(results) and all(results.values()), results
