# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Readiness Policy v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ReadinessPolicyV1"
# FilePath: "Gepetto/E3/llmac/contracts/readiness_policy_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Readiness Policy v1: the exact structure a Profile Record states for deciding when a
#   started runtime is serving — strategy, request, accepted statuses, cadence budget and
#   an optional response check. Declarative only; nothing here polls or matches.
# Version: "0.1.0"
# DocID: "45b2056c3970acaadf5577cd3c9fbc4b66beec06b6fe039192f5fdf59e3d8dca"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Declarative: a pattern is compiled to prove it is a pattern, never matched, and no
request is issued. Readiness paths differ per runtime family (`/health` vs
`/health_generate`), which is exactly why they belong in the record and not in a caller.
"""

from __future__ import annotations

import math
import re


class ReadinessPolicyError(ValueError):
    pass


READINESS_POLICY_FIELDS = (
    "strategy",
    "method",
    "path",
    "success_statuses",
    "initial_delay",
    "poll_interval",
    "fast_window",
    "slow_window",
    "timeout",
    "response_check",
)

STRATEGY_HTTP_POLL = "HTTP_POLL"
# One member deliberately: polling an HTTP endpoint is the only readiness mechanism the
# campaign has ever run, so a second one is a contract change rather than a new token.
STRATEGIES = (STRATEGY_HTTP_POLL,)

METHOD_GET = "GET"
METHOD_POST = "POST"
METHODS = (METHOD_GET, METHOD_POST)

CHECK_JSON_POINTER_EQUALS = "JSON_POINTER_EQUALS"
CHECK_NONE = "NONE"
CHECK_REGEX = "REGEX"
RESPONSE_CHECK_KINDS = (CHECK_JSON_POINTER_EQUALS, CHECK_NONE, CHECK_REGEX)
RESPONSE_CHECK_FIELDS = ("kind", "pattern", "pointer", "expected")

DURATION_FIELDS = ("initial_delay", "poll_interval", "fast_window", "slow_window", "timeout")
# A zero cadence is a busy loop and a zero budget can never succeed; the phase durations
# may legitimately be zero, which is how a single-phase policy is stated.
POSITIVE_DURATION_FIELDS = ("poll_interval", "timeout")
PHASE_FIELDS = ("initial_delay", "fast_window", "slow_window")

STATUS_MIN = 100
STATUS_MAX = 599
MAX_PATTERN_LENGTH = 512

_PATH_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9._~-]+\Z")
_UNESCAPED_TILDE_RE = re.compile(r"~(?![01])")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReadinessPolicyError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_null(value: object, label: str, because: str) -> None:
    _require(value is None, f"{label} must be null {because}, got {value!r}")


def _require_number(value: object, label: str) -> float:
    _require(
        isinstance(value, (int, float)) and not isinstance(value, bool),
        f"{label} must be a number of seconds, got {type(value).__name__}",
    )
    _require(math.isfinite(value), f"{label} must be finite, got {value!r}")  # type: ignore[arg-type]
    _require(value >= 0, f"{label} must not be negative, got {value!r}")  # type: ignore[operator]
    return value  # type: ignore[return-value]


def validate_readiness_path(value: object, label: str = "path") -> str:
    """An absolute request path and nothing else — no query, fragment or authority."""
    _require(isinstance(value, str), f"{label} must be a string, got {type(value).__name__}")
    _require(value.startswith("/"), f"{label} must be an absolute request path, got {value!r}")  # type: ignore[union-attr]
    _require(not any(char.isspace() for char in value), f"{label} must not contain whitespace: {value!r}")  # type: ignore[union-attr]
    for char in "?#":
        _require(char not in value, f"{label} must carry no {char!r}: {value!r}")  # type: ignore[operator]
    for segment in value.split("/")[1:]:  # type: ignore[union-attr]
        if segment == "" and value == "/":
            continue
        _require(segment not in (".", ".."), f"{label} must not contain a '.' or '..' segment: {value!r}")
        _require(bool(segment), f"{label} must not contain an empty path segment: {value!r}")
        _require(
            bool(_PATH_SEGMENT_RE.fullmatch(segment)),
            f"{label} segment {segment!r} contains disallowed characters",
        )
    return value  # type: ignore[return-value]


def validate_success_statuses(value: object, label: str = "success_statuses") -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    _require(bool(value), f"{label} must name at least one accepted status")  # type: ignore[arg-type]
    for index, status in enumerate(value):  # type: ignore[arg-type]
        _require(
            isinstance(status, int) and not isinstance(status, bool),
            f"{label}[{index}] must be an int, got {type(status).__name__}",
        )
        _require(
            STATUS_MIN <= status <= STATUS_MAX,
            f"{label}[{index}] must be a status in {STATUS_MIN}..{STATUS_MAX}, got {status!r}",
        )
    _require(len(set(value)) == len(value), f"{label} must not repeat a status: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def validate_json_pointer(value: object, label: str) -> str:
    """RFC 6901: the empty pointer or '/'-prefixed tokens; '~' escapes only '~0' and '~1'."""
    _require(isinstance(value, str), f"{label} must be a string, got {type(value).__name__}")
    if value != "":
        _require(value.startswith("/"), f"{label} must be empty or start with '/', got {value!r}")  # type: ignore[union-attr]
    _require(
        not _UNESCAPED_TILDE_RE.search(value),  # type: ignore[arg-type]
        f"{label} carries an unescaped '~'; only '~0' and '~1' are defined: {value!r}",
    )
    _require(not any(char.isspace() for char in value), f"{label} must not contain whitespace: {value!r}")  # type: ignore[union-attr]
    return value  # type: ignore[return-value]


def _validate_regex_check(block: dict, label: str) -> None:
    pattern = block["pattern"]
    _require(
        isinstance(pattern, str) and bool(pattern),
        f"{label}.pattern must be a non-empty string for kind {CHECK_REGEX}, got {pattern!r}",
    )
    _require(
        len(pattern) <= MAX_PATTERN_LENGTH,  # type: ignore[arg-type]
        f"{label}.pattern must be at most {MAX_PATTERN_LENGTH} characters, got {len(pattern)}",  # type: ignore[arg-type]
    )
    # Compiled to prove it is a pattern at authoring time; it is never matched here.
    try:
        re.compile(pattern)  # type: ignore[arg-type]
    except re.error as exc:
        raise ReadinessPolicyError(f"{label}.pattern is not a valid regular expression: {exc}") from exc
    _require_null(block["pointer"], f"{label}.pointer", f"for kind {CHECK_REGEX}")
    _require_null(block["expected"], f"{label}.expected", f"for kind {CHECK_REGEX}")


def _validate_pointer_check(block: dict, label: str) -> None:
    validate_json_pointer(block["pointer"], f"{label}.pointer")
    expected = block["expected"]
    # A scalar only, and never null: "expected is absent" and "expected to be null" would
    # otherwise be the same serialized claim. bool passes as an int subclass, deliberately.
    _require(
        isinstance(expected, (str, int, float)),
        f"{label}.expected must be a string, number or bool for kind "
        f"{CHECK_JSON_POINTER_EQUALS}, got {type(expected).__name__}",
    )
    _require(
        not isinstance(expected, float) or math.isfinite(expected),
        f"{label}.expected must be finite, got {expected!r}",
    )
    _require_null(block["pattern"], f"{label}.pattern", f"for kind {CHECK_JSON_POINTER_EQUALS}")


def validate_response_check(value: object, label: str = "response_check") -> dict:
    block = _require_mapping(value, label)
    _require_exact_fields(block, RESPONSE_CHECK_FIELDS, label)
    kind = _require_choice(block["kind"], RESPONSE_CHECK_KINDS, f"{label}.kind")
    if kind == CHECK_NONE:
        for name in ("pattern", "pointer", "expected"):
            _require_null(block[name], f"{label}.{name}", f"for kind {CHECK_NONE}")
    elif kind == CHECK_REGEX:
        _validate_regex_check(block, label)
    else:
        _validate_pointer_check(block, label)
    return block


def validate_readiness_policy(value: object, label: str = "readiness_policy") -> dict:
    """Structural validation of one Readiness Policy. Raises on the first breach."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, READINESS_POLICY_FIELDS, label)
    _require_choice(block["strategy"], STRATEGIES, f"{label}.strategy")
    _require_choice(block["method"], METHODS, f"{label}.method")
    validate_readiness_path(block["path"], f"{label}.path")
    validate_success_statuses(block["success_statuses"], f"{label}.success_statuses")

    for name in DURATION_FIELDS:
        _require_number(block[name], f"{label}.{name}")
    for name in POSITIVE_DURATION_FIELDS:
        _require(
            block[name] > 0,
            f"{label}.{name} must be greater than 0, got {block[name]!r}",
        )
    _require(
        block["poll_interval"] <= block["timeout"],
        f"{label}.poll_interval {block['poll_interval']!r} exceeds the whole budget "
        f"{label}.timeout {block['timeout']!r}, so not one poll would be issued",
    )
    spent = sum(block[name] for name in PHASE_FIELDS)
    _require(
        spent <= block["timeout"],
        f"{label} phases {PHASE_FIELDS} total {spent!r}, which exceeds "
        f"{label}.timeout {block['timeout']!r}",
    )

    validate_response_check(block["response_check"], f"{label}.response_check")
    return block
